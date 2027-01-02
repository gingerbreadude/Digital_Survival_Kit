# Messages add-on

Adds a **Messages** page to the Survival Kit website, so anyone on the kit's network can text over a [Meshtastic](https://meshtastic.org/) or [MeshCore](https://github.com/meshcore-dev/MeshCore) LoRa radio without internet. It also brings the kit's newer homepage, administration pages, radio page, accounts, backups, and guide.

**Messages**

- Public and private channels, and encrypted direct messages
- Access codes: one for everything, plus one for each private channel. The kit's own screen never needs a code
- QR codes that add a private channel to the phone app
- A small bot that answers `?` (its list of commands), `wiki <topic>`, `more`, `board`, `ping` and, if you allow it, `where`. Its talk has a list of its own, so it does not hide messages from people. It ignores the public channel unless you allow it
- Popups with sound on the kit's screen, alerts in the browser, and phone alerts through [ntfy](https://ntfy.sh/)
- Messages and the radio stay at hand on every page, so you can answer or keep listening while you read a map
- The message board for the kit's Wi-Fi is part of the same page. Admins can pin posts

**Radios**

- Connect by USB, over the kit's Wi-Fi, or by Bluetooth, with controls for each radio, including its name
- Use a Meshtastic and a MeshCore radio at the same time, and link channels to pass messages and locations between them. Nothing passes until an admin links channels
- **Set up a new radio**: install Meshtastic or MeshCore on a Heltec V4 that is plugged in, without internet
- **Manage radios from the kit**: change the settings of other Meshtastic radios over LoRa. Off for each radio until you allow it
- Hand out the Android apps from the kit, with checksums. Admins can add newer versions

**Map**

- Radios that share their location appear on the offline map, with a switch for each channel, trails, search, and distance from the kit. The kit can share its own GPS position by radio, even if the radio has no GPS

**The kit itself**

- **Accounts**: a sign-in for each person, with the permissions you choose, a lockout after wrong passwords, and a searchable audit log of who changed what
- **Radio**: a new page for the RTL-SDR, with a scanner, recordings, and weather radio alerts. It replaces the one from the bootstrap and keeps your stations
- **Clock**: choose the time source, and let other devices take the time from the kit (NTP)
- **Backup, updates & power**: backups, a clone of the drive, low power mode, restart, and shutdown
- **Uploads** of videos, maps, library archives, and files, and a page to share them. An admin can let other people send in files too; that is off at first
- **TV** from an HDHomeRun tuner or an M3U list, color themes, and settings for the fan, battery meter, and GPS pins
- **Linked kits** and OpenMANET (experimental): share the board, places, and files between kits
- A homepage and administration page grouped by task, with a search for settings
- A guide with a part for everyone and a part for admins
- **Networks**: choose whether to serve the kit's pages on each network it joins, or only use the connection. New networks start closed
- **Quick connect**: codes for the kit's Wi-Fi and address, to print or show on screen
- **HTTPS**: with the kit's own certificate, or one from outside

**Do not rely on this for emergencies.** LoRa delivery is never guaranteed.

## What you need

- A kit installed with [the bootstrap](../bootstrap/README.md) (Raspberry Pi 5, Raspberry Pi OS Trixie ARM64)
- For messages, a LoRa radio running Meshtastic 2.7 or MeshCore, set to **your** region. Tested only with the Heltec V4. The kit can install either one on a blank Heltec V4
- The radio's antenna. **Attach it before you power the radio**
- About 2 GB of free space

Everything except messages works without a LoRa radio.

## Install

While the kit has internet, copy this folder to the kit and run these from inside it:

```sh
bash get-files.sh
sudo bash install.sh
```

`get-files.sh` downloads about 700 MB: the Python packages, the ntfy server, the Android apps, and the radio firmware. It checks each file against a fixed checksum. After that, `install.sh` works offline. It backs up every website file it changes, checks them all before changing any, and puts them back if something fails. If you changed those pages yourself, it may stop with "not as expected" and change nothing.

To update from an earlier version, run the same two commands again. Turn the radio receiver off first, or the radio page is left as it was. If you use [SDR listening](../sdr-lora/README.md), run its two commands afterwards.

Sign in with the administrator name and password from the bootstrap. Then add other people under **Administration → Accounts & sign-ins**.

The installer also lets devices take the time from the kit over NTP. To turn that off, use **Clock settings** on the clock page.

**Networks:** the ones the kit is on during installation stay served. Any network it joins later starts closed, and the kit's screen asks what to do. If you cannot reach the kit, use its own screen, its hotspot, or run `sudo kit-network serve` in a terminal on the kit.

Then open **Administration → Channels & access codes** on the kit to create the access code and a private channel.

To remove the add-on: `sudo bash uninstall.sh`. If you use [SDR listening](../sdr-lora/README.md), remove that first. Your messages stay in `/var/lib/kit-mesh`.

## Connecting the radio

| | USB | Kit's Wi-Fi | Bluetooth |
| --- | --- | --- | --- |
| Setup | Plug it in | **Set up over Wi-Fi**, then enter the PIN | **Connect over Bluetooth**, then enter the PIN |
| 2.4 GHz hotspot | Stays on | Off for a minute or two during setup | Off while in use |
| The radio's own Bluetooth | Works | Off | Used by the kit |
| Giving a radio the private channels | Yes | No | No |

The Pi's Wi-Fi and Bluetooth share one antenna. On the builder's kit, a 2.4 GHz hotspot stopped Bluetooth from connecting, so the kit moves the hotspot to 5 GHz channel 36 while Bluetooth is in use. Devices without 5 GHz lose the kit until it moves back. Set the Pi's Wi-Fi country first (`sudo raspi-config`), or 5 GHz may not start.

USB comes first, then Wi-Fi, then Bluetooth. The kit reconnects by itself to radios it knows. Turn that off for one radio, or for all of them, in Manage Messages.

### MeshCore

A MeshCore radio connects by USB. Meshtastic and MeshCore cannot hear each other, so a link needs one radio of each, both connected to the kit. Use a powered USB hub for two radios. Linking a private channel to a public one makes its messages public, so the kit asks first. Messages the kit passes on start with `[MT]` or `[MC]`.

### Setting up a new radio

This **erases the radio**. It works for the Heltec V4 only, in both of its versions. Choose the region where you are, because the allowed frequencies differ by country.

## Security, in plain words

- **A Meshtastic radio has no password on Wi-Fi.** Anyone who can reach it can read its channel keys. The add-on blocks hotspot guests from the radio and from each other, but someone with the Wi-Fi password and the right tools could still record its traffic. Use USB or Bluetooth if that matters.
- Joining a radio to the hotspot gives it the hotspot's name and password. Anyone holding the radio may be able to read them.
- Without HTTPS, access codes cross the kit's Wi-Fi unencrypted by the website itself. The Wi-Fi password is what protects them.
- Anyone with a channel's QR code can read that channel. To remove someone, make a new channel.
- The service runs as its own user without administrator rights. Small helpers, such as `kit-hotspot`, `kit-network`, `kit-https`, `kit-time`, and `kit-care`, can only change those settings in a few fixed ways.
- A backup holds your passwords, channel keys, and messages. Keep it somewhere safe.
- **Managing radios by radio:** whoever holds the kit's own radio, or an account with the LoRa permission, can manage the radios that allow it. Changes that could cut a radio off cannot be undone from a distance.
- Changes that affect security or privacy ask for confirmation, and say why.
- Anyone can check a phone app from the kit against its checksum. For apps an admin added, the checksum only shows that the file did not change since then.

## Locations on the map

- Positions from public channels are visible to everyone on the kit's network. Positions from a private channel need its access code. They are kept for 7 days, and **Clear location history** in Manage Messages deletes them.
- The kit does not send its own location until you choose a channel under **Kit location** in Manage Messages. A private channel gets the exact place. The public channel gets an approximate one.
- A Meshtastic radio repeats its position by itself, on the first channel that allows it. So when you set up kit sharing, the add-on turns location off on that radio's other channels. It does this only to the kit's own radio, unless you approve another one.
- Joining a channel with the kit's QR code does not turn on location sharing. Each person turns it on in the Meshtastic app.

## HTTPS (optional)

HTTPS encrypts what people send to the kit. Browsers also need it to show alerts. Open **Administration → HTTPS certificate** and choose one:

- **The kit's own certificate.** Works without internet and renews itself. Browsers show a warning until each person installs it once. The kit has a page that explains how, at `/trust/`.
- **A certificate from outside.** No warnings. You need a domain you own, and a certificate for the name you will use. If it ends while the kit is offline, the kit uses its own until a new one arrives.

Set the kit's name on the same page. On the kit's own hotspot, the name then works by itself. Other networks need a DNS entry that leads to the kit.

You can also hand over a certificate in a terminal:

```sh
cat fullchain.pem privkey.pem | sudo kit-cert
```

Plain HTTP keeps working either way.

## If something is wrong

```sh
kit-help
systemctl status kit-mesh
sudo journalctl -u kit-mesh -n 50
```

`kit-help` shows the parts of the guide that help when the website is down. Logs can contain radio names and IDs. Read them before you share them.

- **The radio never joins the Wi-Fi:** the hotspot must offer WPA2. The add-on sets that when you set up a radio over Wi-Fi. Restart the radio once, or plug it in by USB and select **Turn off its Wi-Fi**.
- **A full backup, or an installer for a blank drive, stops with a message** on a kit that was set up with the bootstrap. Both rebuild a different base system. Use a clone or a configuration backup, and keep a copy of this repository.
- **Bluetooth cannot find the radio:** disconnect your phone from it first. The radio also needs a Bluetooth PIN turned on.

## What was tested

See [validation status](../../docs/validation-status.md).

## Credits and licenses

This add-on is MIT licensed, like the rest of the project's original software. `get-files.sh` downloads these from their own projects. They are not included here:

| Software | License |
| --- | --- |
| [Meshtastic Python](https://github.com/meshtastic/python) | GPL-3.0-only |
| [meshcore](https://github.com/meshcore-dev/meshcore_py), [bleak](https://github.com/hbldh/bleak), [dbus-fast](https://github.com/Bluetooth-Devices/dbus-fast) | MIT |
| [PyPubSub](https://github.com/schollii/pypubsub) | BSD-2-Clause |
| [esptool](https://github.com/espressif/esptool) | GPL-2.0-or-later |
| [Meshtastic firmware](https://github.com/meshtastic/firmware) and [Android app](https://github.com/meshtastic/Meshtastic-Android) | GPL-3.0 |
| [MeshCore firmware](https://github.com/meshcore-dev/MeshCore) and [MeshCore Open app](https://github.com/zjs81/meshcore-open) | MIT |
| [ntfy](https://github.com/binwiederhier/ntfy) and [its Android app](https://github.com/binwiederhier/ntfy-android) | See each project |

If you give someone a kit or an image with the add-on already installed, the GPL applies to the Meshtastic library and to the add-on as combined with it. The kit also hands out the firmware and apps, so follow their licenses too. `requirements.txt` lists every Python package.

Meshtastic is a trademark of Meshtastic LLC. This project is not affiliated with or endorsed by Meshtastic, MeshCore, Heltec, or ntfy.
