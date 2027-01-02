# Software setup on separate test media

The current installer targets **Raspberry Pi 5 with Raspberry Pi OS Trixie ARM64**. It is a review installer for an SD or USB system, not an installer for an existing operational NVMe system. Internet access is needed to install packages and obtain content. Provisioned local services and saved content can then work offline.

## Prepare and identify the system

1. Write an official Raspberry Pi OS image to separate SD or USB media with Raspberry Pi Imager, and let its verification finish. Writing erases the selected device. Identify that device by its model and capacity, not its drive letter alone.
2. Boot that media and complete the operating-system setup with your own account and password. Enable SSH only if you need remote access. Use Ethernet for initial setup, especially if enabling the kit's Wi-Fi hotspot.
3. Check the running disks before installing:

   ```sh
   findmnt -nro SOURCE /
   findmnt -nro SOURCE /boot/firmware
   lsblk -o NAME,TYPE,SIZE,RO,MOUNTPOINTS
   ```

   Root and boot must be partitions on the same SD/USB disk. Keep operational NVMe filesystems unmounted and out of swap. The installer refuses an NVMe root, a mismatched root UUID, and detected NVMe mounts or swap. These checks do not physically isolate another disk from the operating system.

The installer does not write an OS image, repartition disks, migrate an operational installation, change EEPROM boot order, or perform a firmware update. USB boot depends on the Pi's bootloader configuration and a suitable USB connection; configure and verify that separately.

## Configure the bootstrap

From `software/bootstrap/` in the extracted project:

```sh
sha256sum -c SHA256SUMS
sudo install -m 600 config.example config.local
sudo blkid -s UUID -o value "$(findmnt -nro SOURCE /)"
sudoedit config.local
```

Set `KIT_EXPECTED_ROOT_UUID` to the UUID just printed for the running test system. Do not use the operational NVMe UUID. Set `KIT_DESKTOP_USER` to your desktop login account if automatic detection is unsuitable. `kit-admin` is a service account, not a desktop login or the web administrator.

GNSS, enclosure fans and the hotspot are opt-in. Defaults leave them disabled:

| Setting | Purpose |
| --- | --- |
| `KIT_ENABLE_GNSS=1` | Enable the kit's reviewed UART/GNSS/PPS configuration. Hardware overlays need a reboot. |
| `KIT_ENABLE_FANS=1` | Enable enclosure control for the builder's BCM17 active-HIGH relay arrangement. Confirm your wiring before enabling it. |
| `KIT_ENABLE_HOTSPOT=1` | Configure an offline local Wi-Fi network on the selected adapter. Use Ethernet or another adapter for management. |
| `KIT_HOTSPOT_BAND=bg`, channel `6` | Compatibility-oriented 2.4 GHz hotspot. |
| `KIT_HOTSPOT_BAND=a`, channel `36` | 5 GHz option for compatible hardware and clients, subject to local radio rules. |

Use your own SSID and credentials. A hotspot password is requested interactively; it is not shipped in the repository. A single adapter cannot simultaneously provide the existing Wi-Fi connection and this hotspot configuration. The installer checks for conflicting use and overlapping network ranges.

## Install and verify

```sh
sudo bash install.sh --confirm-test-media
sudo reboot
```

The installer asks for a web-administrator password when creating its password file. `KIT_WEB_USER` determines the administrator name (default `operator`). Keep that password locally. It is separate from your operating-system login.

After reboot, from the bootstrap directory:

```sh
sudo bash scripts/90-verify.sh
```

For additional read-only checks, run `python3 tests/service-checks.py` from the project root. Adding `--admin-user operator` checks authenticated pages and requests the password from the terminal. That option works only before you install the Messages add-on, which replaces the browser's password prompt with its own sign-in page. Reports may contain local device information; review them before sharing.

If installation fails, preserve the error output. An interrupted run on the approved media can resume using its protected progress marker. Do not remove guards to install over an unrelated kit. Dependency packages and some Python dependencies are resolved at install time; installed versions are recorded in `/var/lib/survival-kit-bootstrap/`. This is not a completely locked operating-system image.

## Add Messages and the new pages (optional)

Install the [Messages add-on](../software/lora-messages/README.md) after the steps above. With a Meshtastic or MeshCore radio, the kit can send and receive text messages without internet.

It is also worth installing without a LoRa radio. It adds:

- a homepage and administration page grouped by task, and the full kit guide with a part for everyone and a part for admins
- accounts with permissions, a new radio page, backups, uploads, TV, low power mode, and a clock that other devices can follow
- a choice for each network the kit joins: serve the kit's pages there, or only use the connection
- Quick connect codes to print, and HTTPS with the kit's own certificate or yours
- a fix for the **Downloads** page. In the base software, that page misses two files, so it cannot show progress

To receive LoRa messages with the RTL-SDR as well, install the [SDR listening add-on](../software/sdr-lora/README.md) last.

## Use and load content

The desktop launcher opens the local homepage after login. On an enabled hotspot, join the configured network, choose to stay connected if warned that it has no internet, and open **http://survival-kit.home.arpa/**. **http://192.168.42.1/** is the direct-address fallback. The default hotspot provides local access without internet sharing; it is not an internet router or an automatic captive-portal popup.

The administrator area uses the web credentials chosen during installation. Obtain encyclopedia archives, map areas and videos separately. The release includes no personal map area, downloaded encyclopedia, or saved video collection. A map requires saved data covering the desired area; downloading an area requires a name and an online connection. Only five Noto glyph ranges are bundled, so not every writing system is covered.

Radio reception needs a supported receiver, a connected antenna, and appropriate tuning. For a normal FM broadcast station, choose wide/broadcast FM. Receiving broadcast radio does not provide two-way communications. Video downloading depends on the source service and is separate from playback of already saved files. Online YouTube downloading has not been validated for this candidate; saved-file playback is tested separately.

Before relying on the kit away from an internet connection, test a normal shutdown and boot without its upstream connection, then check the homepage, local network, saved map, saved video, reference library and any enabled hardware. See the release validation report for what was actually tested on this version.
