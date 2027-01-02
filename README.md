# Survival Kit

A Raspberry Pi 5 field computer housed in a portable case, with an offline reference library, the ability to save YouTube videos, offline maps, radio reception, GNSS time and position, and a local Wi-Fi network. With a small LoRa radio, it can also send text messages and show people on the map, without internet or cell service.

I originally built this kit as a personal project to explore how much useful information and functionality I could pack into a self-contained, portable system without relying on an internet connection. After sharing the build online, I received far more interest than I ever anticipated, so I decided to make the designs and software available for anyone interested in building their own.

Please keep in mind that this is a builder's project. I'm sharing my designs, print files, software, and documentation of how I built my kit. It is not a finished appliance or a comprehensive electrical assembly manual. I'm happy to answer questions where I can, but I can't guarantee the results of someone else's build.

![Survival Kit outdoors with its display, keyboard and antenna](photos/hardware/outdoor-open-kit-wide.jpg)

## What it can do

Everything below works from a browser on the kit's own Wi-Fi, without internet once it is set up. Items marked **add-on** need one more install step, and most of those need a LoRa radio.

| | |
| --- | --- |
| **Learn** | Offline Wikipedia and other library archives, saved videos, and a searchable guide to the kit |
| **Find your way** | Offline maps with the kit's live GPS position, printable USGS topo sheets, and a clock set by GPS |
| **Listen** | A shared radio receiver with a waterfall, presets, and recordings |
| **Leave a note** | A message board for everyone on the kit's Wi-Fi |
| **Text by radio** (add-on) | Public and private channels over Meshtastic or MeshCore, with an access code for each private channel |
| **See people on the map** (add-on) | Radios that share their location, with trails, distance, and search |
| **Link two radio networks** (add-on) | Pass messages and locations between Meshtastic and MeshCore |
| **Set up a blank radio** (add-on) | Install Meshtastic or MeshCore on a Heltec V4, and hand out the phone apps, all offline |
| **Get alerts** (add-on) | Popups and sound on the kit's screen, and alerts on phones |
| **Stay in touch on every page** (add-on) | Read and answer messages, and keep listening to the radio, while you use other pages |
| **Manage other radios** (add-on) | Change the settings of other Meshtastic radios over LoRa. Off for each radio until you allow it |
| **Share the kit safely** (add-on) | Accounts with permissions, an audit log of who changed what, a choice of which networks can open the kit, Quick connect codes, and HTTPS |
| **Keep the time** (add-on) | Full-screen clock, an admin's choice of clock source, and time for other devices over NTP |
| **Watch and hand out files** (add-on) | TV from an HDHomeRun tuner or a channel list, and uploads of videos, maps, archives, and files |
| **Link kits together** (add-on, experimental) | Share messages, the board, places, and files between kits on one network |
| **Look after the kit** (add-on) | Backups, restore, updates, clones, low power mode, fan and battery pins, and color themes |
| **Listen to LoRa with the SDR** (add-on) | Read Meshtastic or MeshCore with the RTL-SDR receiver, with a live waterfall |

**Do not rely on radio messages in an emergency.** LoRa delivery is never guaranteed.

## What is included

- `hardware/cad/`: Five editable Blender designs, provided as geometry-only copies with personal file paths and unrelated scene data removed.
- `hardware/stl/`: Eleven original print exports and two newly exported fuse-holder objects. Import at one unit per millimeter. See [printable parts](docs/printable-parts.md) for known mesh issues.
- `hardware/wiring/`: Six color-coded wiring diagrams, editable WireViz YAML / Graphviz DOT sources, and a renderer. See [wiring documentation](hardware/wiring/README.md).
- `inventory/parts-inventory.xlsx`: Parts inventory and estimated build costs. Individual prices are blank, and the totals reflect my original planning estimates rather than verified receipts or current prices.
- `photos/`: Photographs of the build and screenshots of the software interface. Some were taken at different stages of assembly.
- `docs/`: Additional fabrication notes, documentation, and known limitations.
- `software/lora-messages/`: Optional [Messages add-on](software/lora-messages/README.md). It also brings accounts, backups, TV, a new radio page, the homepage, administration pages, and kit guide.
- `software/sdr-lora/`: Optional [SDR listening add-on](software/sdr-lora/README.md), for receiving LoRa messages with the RTL-SDR.
- `software/bootstrap/`: Checksummed installer source, required notices, pinned map-tool runtime source, and the tested ARM64 map-tool build.

The base software has been tested through a fresh USB installation and offline validation on a Raspberry Pi 5 running Raspberry Pi OS Trixie ARM64. The add-ons are used on my own kit, and their installers were rehearsed on a copy of the base software, but not on a freshly installed kit. There are still limitations worth reviewing before starting your own build.

See [software setup](docs/software-setup.md) and [validation status](docs/validation-status.md) for more information.

## Software screenshots

| Dashboard | Video library | Clock and time sources |
| --- | --- | --- |
| ![Dashboard home screen](photos/screenshots/dashboard-home.jpg) | ![Offline video-library interface](photos/screenshots/offline-video-library.jpg) | ![Clock and time-source interface](photos/screenshots/clock-and-time-sources.jpg) |
| Home screen with links to kit services. | Saved-video list with topic and search filters. | Clock, timers, and GNSS/PPS source status at capture time. |

With the Messages add-on (made-up people, radios, places, and signals):

| Homepage | Messages | People on the map |
| --- | --- | --- |
| ![Homepage with maps, messages, radio, and library links](photos/screenshots/homepage-with-messages.jpg) | ![Messages page with a private channel](photos/screenshots/lora-messages.jpg) | ![Offline map with four radios and a trail](photos/screenshots/people-on-the-map.jpg) |
| Grouped by what you want to do. | Private and public channels, the kit bot, and radios nearby. | Radios that share their location, with trails. |

| Radio | Clock and timers | Administration |
| --- | --- | --- |
| ![Radio page with a waterfall](photos/screenshots/radio-waterfall.jpg) | ![Clock with a dial, time zone, stopwatch, and countdown](photos/screenshots/clock-and-timers.jpg) | ![Kit Administration with grouped settings and a status line](photos/screenshots/kit-administration.jpg) |
| Stations, waterfall, scanner, and recordings. | Set by GPS, with a full-screen view. | Every setting in one place, with a search. |

| Backup and recovery | Audit log |
| --- | --- |
| ![Backup page with the kinds of backup and the last dates](photos/screenshots/backup-and-recovery.jpg) | ![Audit log with filters, counts, and a daily chart](photos/screenshots/audit-log.jpg) |
| Settings, a full backup, an offline installer, or a clone. | Who changed what, and who signed in. |

On a phone and at night:

| Homepage | Messages | Map | Night red theme |
| --- | --- | --- | --- |
| ![Homepage on a phone](photos/screenshots/phone-homepage.jpg) | ![Messages on a phone](photos/screenshots/phone-messages.jpg) | ![Map with four radios on a phone](photos/screenshots/phone-map.jpg) | ![Full-screen clock in red on black](photos/screenshots/night-red-clock.jpg) |
| The same pages, in any phone's browser. | Read and answer over LoRa. | See who shares their location. | Easier on your eyes in the dark. |

Saved-file playback has been tested; online YouTube downloading has not been validated for this release. See [validation status](docs/validation-status.md) for the test scope and limitations.

## Getting started

- [Parts inventory](inventory/parts-inventory.xlsx)
- [Printable parts](docs/printable-parts.md)
- [Mechanical notes](docs/mechanical-notes.md)
- [Wiring documentation](hardware/wiring/README.md)
- [Software setup](docs/software-setup.md)
- [Messages add-on](software/lora-messages/README.md)
- [SDR listening add-on](software/sdr-lora/README.md)
- [Validation report](docs/validation-status.md)
- [Plans for tests on real hardware](docs/validation/index.html)

## Building the enclosure

I recommend reading the [mechanical notes](docs/mechanical-notes.md) before printing anything or drilling into your case.

For my build, I used PLA at 100% infill, TPU supports, epoxy, and heat-set inserts. These are simply the materials and methods I chose for my kit, not independently validated strength or temperature specifications.

Make sure to check the parts in your slicer and verify fitment before modifying your case. Some of the original splits and dovetail joints were made directly in my slicer to accommodate my printer and are not reflected in the supplied CAD files.

I haven't documented every fastener size, insert size, or support placement, nor have I provided an exact drilling template. While I made an effort to retain the water resistance of the original case, the modified enclosure has not been formally tested or rated for water or dust ingress.

## Electrical and wiring

I've included [wiring diagrams](hardware/wiring/README.md) to help explain how I wired my kit. Keep in mind that the photographs were taken at various stages of the build and should not be used as a step-by-step wiring guide.

I'm not an electrical engineer, and the wiring diagrams are a representation of my own build. Wire gauges, connector and pad orientations, circuit protection, and component ratings have not been independently verified for reproduction.

Please do your own research and ensure that the electrical components, wiring, and protection are appropriate for your build.

## Content and privacy

For obvious reasons, I've excluded my personal map areas, live coordinates, Wi-Fi profiles, credentials, recordings, downloaded videos, and encyclopedia archives.

You'll need to obtain your own datasets and content in accordance with their respective license terms. I've done my best to make downloading and managing this content as easy as possible through the dashboard, but the availability of these resources and the methods used to download them may change over time.

I'm releasing this repository primarily to share what I've built and give others a starting point for their own projects. I don't currently plan to actively maintain the repository or provide ongoing software updates, but you're welcome to modify and build upon what I've provided.

## Reuse

If you reuse any of my original work, please credit **gingerbreadude**.

- Original software: MIT
- Hardware designs: CERN-OHL-P-2.0
- Original documentation and photographs: CC BY 4.0

Third-party components and content retain their respective license terms. See [licensing scope](LICENSING.txt) and the complete license texts in `LICENSES/`.

## Repository checks

You can run `python tools/verify-release.py` to verify the root/bootstrap checksum manifests, diagram files, and local documentation links.

The script uses the Python standard library and does not contact or modify a kit. The scope of hardware and clean-install validation is documented in [validation status](docs/validation-status.md).

## Final thoughts

I've really enjoyed building this kit, and I appreciate all the interest, feedback, and suggestions I've received from the community. A lot of time went into designing, building, and configuring it, and I hope sharing my work saves someone else a little of that time.

I'd love to see what others come up with, whether that's a reproduction of my kit or something entirely different inspired by it.
