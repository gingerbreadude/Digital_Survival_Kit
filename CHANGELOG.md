# Changelog

## Radio sound fix — 2027-01-02

Messages add-on 2027.01.02.4:

- **Choppy sound on narrow channels is fixed.** NOAA weather, aircraft, marine, and repeater channels had short silences put into the sound, about one every ¾ of a second. Broadcast FM was not affected.
- **Weather alerts are read again.** The same silences reached the alert decoder, so it missed most alerts. If you installed the radio page of 2027-01-01, update it. Turn the receiver off first, because the installer leaves a radio page that is in use alone.
- The search box on the audit log page matches the rest of the page.

## New screenshots and corrected descriptions — 2027-01-02

- Screenshots of the current homepage, messages, and administration pages, and new ones of the map, radio, clock, backup, and audit log pages. Phone views and the Night red theme are there too. They show made-up data.
- The Messages add-on's page named an old bot command. The bot lists its commands when you send `?`.
- The main page now mentions remote radio settings, the audit log, and linked kits.

## Accounts, backups, a new radio page, and remote radio settings — 2027-01-01

Messages add-on:

- **Accounts.** Each person can have their own sign-in with the permissions you choose. New accounts start with the basic ones. There is a lockout after wrong passwords and a log of sign-ins. The administrator name and password from the bootstrap keep working.
- **New radio page**, with a scanner, recordings, weather radio alerts (SAME codes), a waterfall, and a button to switch the receiver between the radio page and LoRa. It replaces the page of the bootstrap. Your stations and recordings stay.
- **Manage other Meshtastic radios by radio**, without plugging them in: their name, role, location settings, channels and LoRa speed, moving several to a new speed together, and erasing one. This is off for each radio until you allow it. Changes that could cut a radio off ask you to type its name first, because Meshtastic cannot undo them by itself.
- **Backup, updates & power**: backups of the configuration to a USB drive or network share, a clone of the whole kit, updates with a way back, restart and shutdown.
- **Low power mode**, and settings for the fan, battery meter, and GPS pins.
- **Clock**: clearer pages, a full-screen clock, a choice of time source, and time for other devices over NTP.
- **Uploads**: videos, maps, library archives, and files. Shared files, places, and routes are open to everyone on the kit.
- **TV** from an HDHomeRun tuner or an M3U list, **linked kits** (experimental), map layers, and color themes.
- **Audit log**: who changed what, who signed in, and which codes were wrong, with filters, a chart, and a spreadsheet file. It never records codes, passwords, keys, or message text.
- **Files from other people.** An admin can let people send in files, and looks at each one before it is shared. This is off at first.
- **Recovery**: a restore that was cut off now leaves a clear warning with steps, the last restore can be undone, and the kit checks that its services came back. One earlier backup is kept when there is room.
- Kit Administration has a better search, foldable groups, and a short status summary.
- Equal packet numbers from two radios no longer hide a message, a new Wikipedia search forgets the last one, and important messages report more truthfully what became of them.
- **Linked kits** join two messages only with proof: the ID of the radio and the packet number, or for MeshCore the exact time, name, and words. A name alone proves nothing, so two people called John who both write "Safe" stay two. When a kit is not sure, it shows both. With an older version on one of the kits, some MeshCore messages can appear twice.
- A kit that starts from a copied drive, or from a backup on another Pi, gets its own identity for linked kits. Important messages always ring, also when many arrive at once after a time apart.
- Printable [plans for tests on real hardware](docs/validation/index.html): recovery, radios and several kits, endurance and power, with a worksheet.
- A restore refuses a backup with a damaged database before it changes anything, and names what it could not put back. Maps and videos from a full backup are not called complete when its list of checksums is damaged or cut short.
- One damaged important message on the drive no longer stops the others, and people are told about it.
- Radio health and history, a survey of LoRa activity, and search and subtabs in Manage Messages.
- The guide covers all of this, and how to trust the kit's certificate.

SDR listening add-on: a live waterfall of LoRa while the kit listens. The radio page shares the receiver by itself now.

The bootstrap installer is unchanged. See [validation status](docs/validation-status.md) for what was and was not tested.

## More radios, safer sharing, and a new layout — 2026-12-30

Messages add-on:

- MeshCore radios work next to Meshtastic, and an admin can link channels to pass messages and locations between the two networks.
- **Set up a new radio** installs Meshtastic or MeshCore on a Heltec V4 from the kit, offline. The kit also hands out the Android apps with their checksums, and an admin can add newer versions.
- Messages and the radio stay available on every page, and the message board moved into Messages. Admins can pin posts.
- New homepage and administration page, and a full kit guide in two parts: for everyone, and for admins. The guide replaces the placeholder pages of the bootstrap.
- For each network the kit joins, choose whether to serve its pages there, and to whom. **New networks start closed.** Networks the kit is on during installation stay served.
- Printable Quick connect codes for the kit's Wi-Fi and address.
- HTTPS can be set up in the browser, with the kit's own certificate or one from outside. If an outside certificate ends, the kit switches to its own.
- Changes that affect security or privacy ask for confirmation and say why.
- Fixes the Downloads page of the bootstrap, which misses two files.

New add-on, `software/sdr-lora/`: receive Meshtastic or MeshCore messages with the RTL-SDR. It cannot send.

The bootstrap installer is unchanged. See [validation status](docs/validation-status.md) for what was and was not tested.

## People on the map — 2026-12-29

- The LoRa messages add-on now shows radios that share their location on the offline map, with search, channel switches, trails, age, distance and direction.
- The kit can share its own GPS position on one channel. This is off until you choose a channel.
- Private channel positions need that channel's access code. QR codes no longer carry a location setting.
- The connected radio can be renamed from the management page.

## LoRa messages add-on — 2026-12-29

- New optional add-on in `software/lora-messages/`: send and receive Meshtastic messages from the kit's website, with a radio on USB, the kit's Wi-Fi, or Bluetooth.
- Private channels with their own access codes, QR codes to join, a kit bot, popups on the kit's screen, and phone alerts through ntfy.
- Optional HTTPS with your own certificate.
- The bootstrap installer is unchanged. See [validation status](docs/validation-status.md) for what was and was not tested.

## Initial builder preview — 2026-12-14

- Raspberry Pi5 bootstrap and payload matching the software validated on fresh USB media on2026-12-10.
- Editable enclosure CAD, STL exports, parts inventory and selected sanitized photos.
- Six final wiring diagrams with electrical-function colors, editable YAML/DOT and rebuild instructions.
- Scoped licenses, software dependency notices and explicit fabrication/testing limitations.

The wiring and repository documentation additions do not change the tested installer/application code. See [validation scope](docs/validation-status.md).
