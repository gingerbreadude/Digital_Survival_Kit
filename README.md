# Survival Kit

A Raspberry Pi 5 field computer housed in a portable case, with an offline reference library, the ability to save YouTube videos, offline maps, radio reception, GNSS time and position, and a local Wi-Fi network.

I originally built this kit as a personal project to explore how much useful information and functionality I could pack into a self-contained, portable system without relying on an internet connection. After sharing the build online, I received far more interest than I ever anticipated, so I decided to make the designs and software available for anyone interested in building their own.

Please keep in mind that this is a builder's project. I'm sharing my designs, print files, software, and documentation of how I built my kit. It is not a finished appliance or a comprehensive electrical assembly manual. I'm happy to answer questions where I can, but I can't guarantee the results of someone else's build.

![Survival Kit outdoors with its display, keyboard and antenna](photos/hardware/outdoor-open-kit-wide.jpg)

## What is included

- `hardware/cad/`: Five editable Blender designs, provided as geometry-only copies with personal file paths and unrelated scene data removed.
- `hardware/stl/`: Eleven original print exports and two newly exported fuse-holder objects. Import at one unit per millimeter. See [printable parts](docs/printable-parts.md) for known mesh issues.
- `hardware/wiring/`: Six color-coded wiring diagrams, editable WireViz YAML / Graphviz DOT sources, and a renderer. See [wiring documentation](hardware/wiring/README.md).
- `inventory/parts-inventory.xlsx`: Parts inventory and estimated build costs. Individual prices are blank, and the totals reflect my original planning estimates rather than verified receipts or current prices.
- `photos/`: Photographs of the build and screenshots of the software interface. Some were taken at different stages of assembly.
- `docs/`: Additional fabrication notes, documentation, and known limitations.
- `software/lora-messages/`: Optional [LoRa messaging add-on](software/lora-messages/README.md) for a Meshtastic radio over USB, Wi-Fi, or Bluetooth.
- `software/bootstrap/`: Checksummed installer source, required notices, pinned map-tool runtime source, and the tested ARM64 map-tool build.

The software has been tested through a fresh USB installation and offline validation on a Raspberry Pi 5 running Raspberry Pi OS Trixie ARM64. This is the initial public release of the project, and there are still limitations worth reviewing before starting your own build.

See [software setup](docs/software-setup.md) and [validation status](docs/validation-status.md) for more information.

## Software screenshots

| Dashboard | Video library | Clock and time sources |
| --- | --- | --- |
| ![Dashboard home screen](photos/screenshots/dashboard-home.jpg) | ![Offline video-library interface](photos/screenshots/offline-video-library.jpg) | ![Clock and time-source interface](photos/screenshots/clock-and-time-sources.jpg) |
| Home screen with links to kit services. | Saved-video list with topic and search filters. | Clock, timers, and GNSS/PPS source status at capture time. |

Saved-file playback has been tested; online YouTube downloading has not been validated for this release. See [validation status](docs/validation-status.md) for the test scope and limitations.

## Getting started

- [Parts inventory](inventory/parts-inventory.xlsx)
- [Printable parts](docs/printable-parts.md)
- [Mechanical notes](docs/mechanical-notes.md)
- [Wiring documentation](hardware/wiring/README.md)
- [Software setup](docs/software-setup.md)
- [LoRa messages add-on](software/lora-messages/README.md)
- [Validation report](docs/validation-status.md)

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
