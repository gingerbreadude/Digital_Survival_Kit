# Changelog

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
