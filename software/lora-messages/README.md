# LoRa messages add-on

Adds a **Messages** page to the Survival Kit website, so anyone on the kit's network can text over a [Meshtastic](https://meshtastic.org/) LoRa radio without internet.

- Public and private channels, and encrypted direct messages
- Access codes: one for everything, plus one for each private channel. The kit's own screen never needs a code
- QR codes that add a private channel to the Meshtastic app
- A small bot that answers `help`, `wiki <topic>`, `board`, `ping` and, if you allow it, `where`. It ignores the public channel unless you allow it
- Popups with sound on the kit's screen, alerts in the browser, and phone alerts through [ntfy](https://ntfy.sh/)
- The radio can connect by USB, over the kit's Wi-Fi, or by Bluetooth, with controls for each radio

**Do not rely on this for emergencies.** LoRa delivery is never guaranteed.

## What you need

- A kit installed with [the bootstrap](../bootstrap/README.md) (Raspberry Pi 5, Raspberry Pi OS Trixie ARM64)
- A radio running Meshtastic 2.7 firmware, already set to **your** region. Tested only with a Heltec V4
- The radio's antenna. **Attach it before you power the radio**

## Install

While the kit has internet, copy this folder to the kit and run these from inside it:

```sh
bash get-files.sh
sudo bash install.sh
```

`get-files.sh` downloads the Python packages, the ntfy server, and the ntfy Android app, and checks each one against a fixed checksum. After that, `install.sh` works offline. It backs up every website file it changes, checks them all before changing any, and puts them back if something fails. If you changed those pages yourself, it may stop with "not as expected" and change nothing.

Then open **Administration → Manage Messages** on the kit to create the access code and a private channel.

To remove the add-on: `sudo bash uninstall.sh`. Your messages stay in `/var/lib/kit-mesh`.

## Connecting the radio

| | USB | Kit's Wi-Fi | Bluetooth |
| --- | --- | --- | --- |
| Setup | Plug it in | **Set up over Wi-Fi**, then enter the PIN | **Connect over Bluetooth**, then enter the PIN |
| 2.4 GHz hotspot | Stays on | Off for a minute or two during setup | Off while in use |
| The radio's own Bluetooth | Works | Off | Used by the kit |
| Giving a radio the private channels | Yes | No | No |

The Pi's Wi-Fi and Bluetooth share one antenna. On the builder's kit, a 2.4 GHz hotspot stopped Bluetooth from connecting, so the kit moves the hotspot to 5 GHz channel 36 while Bluetooth is in use. Devices without 5 GHz lose the kit until it moves back. Set the Pi's Wi-Fi country first (`sudo raspi-config`), or 5 GHz may not start.

USB comes first, then Wi-Fi, then Bluetooth. The kit reconnects by itself to radios it knows. Turn that off for one radio, or for all of them, in Manage Messages.

## Security, in plain words

- **A Meshtastic radio has no password on Wi-Fi.** Anyone who can reach it can read its channel keys. The add-on blocks hotspot guests from the radio and from each other, but someone with the Wi-Fi password and the right tools could still record its traffic. Use USB or Bluetooth if that matters.
- Joining a radio to the hotspot gives it the hotspot's name and password. Anyone holding the radio may be able to read them.
- Without HTTPS, access codes cross the kit's Wi-Fi unencrypted by the website itself. The Wi-Fi password is what protects them.
- Anyone with a channel's QR code can read that channel. To remove someone, make a new channel.
- The service runs as its own user without administrator rights. A small helper, `kit-hotspot`, can only change the hotspot in a few fixed ways.

## HTTPS (optional)

You need a domain you own and a certificate for the name you will use, because phones do not trust homemade ones. `kit.example.net` is a placeholder.

```sh
echo kit.example.net | sudo tee /etc/kit-mesh/host
cat fullchain.pem privkey.pem | sudo kit-cert
```

The name must lead to the kit. On the kit's own hotspot, add this line to `/etc/survival-kit/hotspot-dns.conf` and restart `kit-hotspot-dns`:

```
host-record=kit.example.net,192.168.42.1
```

The certificate has to be renewed and installed again before it ends. Plain HTTP keeps working either way.

## If something is wrong

```sh
systemctl status kit-mesh
sudo journalctl -u kit-mesh -n 50
```

Logs can contain radio names and IDs. Read them before you share them.

- **The radio never joins the Wi-Fi:** the hotspot must offer WPA2. The add-on sets that when you set up a radio over Wi-Fi. Restart the radio once, or plug it in by USB and select **Turn off its Wi-Fi**.
- **Bluetooth cannot find the radio:** disconnect your phone from it first. The radio also needs a Bluetooth PIN turned on.

## What was tested

See [validation status](../../docs/validation-status.md).

## Credits and licenses

This add-on is MIT licensed, like the rest of the project's original software. `get-files.sh` downloads these from their own projects. They are not included here:

| Software | License |
| --- | --- |
| [Meshtastic Python](https://github.com/meshtastic/python) | GPL-3.0-only |
| [bleak](https://github.com/hbldh/bleak), [dbus-fast](https://github.com/Bluetooth-Devices/dbus-fast) | MIT |
| [PyPubSub](https://github.com/schollii/pypubsub) | BSD-2-Clause |
| [ntfy](https://github.com/binwiederhier/ntfy) and [its Android app](https://github.com/binwiederhier/ntfy-android) | See each project |

If you give someone a kit or an image with the add-on already installed, the GPL applies to the Meshtastic library and to the add-on as combined with it. Meshtastic is a trademark of Meshtastic LLC. This project is not affiliated with or endorsed by them.
