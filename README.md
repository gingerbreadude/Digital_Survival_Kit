# Survival Kit

A Raspberry Pi 5 field computer in a portable case, with an offline reference library, saved videos, maps, radio reception, GNSS time and position, and a local Wi-Fi network.

Created by **gingerbreadude**. This repository is a builder's project: editable designs, print exports, software, and an account of the build. It is not a finished appliance or a complete electrical assembly manual.

![Survival Kit outdoors with its display, keyboard and antenna](photos/hardware/outdoor-open-kit-wide.jpg)

## What is included

- `hardware/cad/`: five editable Blender designs, prepared as geometry-only copies with hidden file paths and unrelated scene data removed.
- `hardware/stl/`: eleven owner-supplied exports and two newly exported fuse-holder objects. Import at one unit per millimeter. See [printable parts](docs/printable-parts.md) for known mesh findings.
- `hardware/wiring/`: six color-coded wiring diagrams, editable WireViz YAML / Graphviz DOT sources, and a renderer. See [wiring documentation](hardware/wiring/README.md).
- `inventory/parts-inventory.xlsx`: parts inventory and planning estimates. Individual prices are blank; totals are historical planning allowances, not verified receipts or current quotes.
- `photos/`: selected photographs and interface captures. Some show different assembly states. They illustrate the build rather than specify wiring or assembly order.
- `docs/`: fabrication notes and limitations.
- `software/bootstrap/`: checksummed installer source, required notices, pinned map-tool runtime source, and the tested ARM64 map-tool build.

The software completed a fresh USB installation and offline validation on Raspberry Pi 5 with Raspberry Pi OS Trixie ARM64. This is an initial builder preview with the fabrication and testing limits documented below. See [software setup](docs/software-setup.md) and [validation status](docs/validation-status.md).

## Building the enclosure

Read [mechanical notes](docs/mechanical-notes.md) before printing or drilling. The original build used PLA at 100% infill, with TPU supports, epoxy, and heat-set inserts. These are the builder's choices; they are not validated strength or temperature specifications.

Check parts in your slicer and establish fit before modifying a case. Some original printer-specific splits and dovetail joints were made in the slicer and are absent from the supplied CAD. Exact fastener sizes, insert sizes, support placement, and a drilling template are not established here. The modified case has no demonstrated waterproof or ingress-protection rating.

The newly exported fuse-holder objects retain the native object names `Cylinder` and `Cylinder.002`. Their roles, installed quantities and exact-export printability have not been physically verified. No automatic mesh repair was applied to the supplied exports.

## Content and privacy

Personal map areas, live coordinates, Wi-Fi profiles, credentials, recordings and downloaded videos or encyclopedia archives are excluded. Each builder obtains their own content and follows its license terms. A working map or library requires a separately downloaded dataset.

Use the [wiring diagrams](hardware/wiring/README.md) for the documented prototype topology; photographs show several assembly states. Wire gauges, exact connector/pad orientation, protection coordination and component ratings are not independently verified for a reproduction build.

## Reuse

Credit **gingerbreadude** when reusing original project material. Original software uses MIT, hardware designs use CERN-OHL-P-2.0, and original documentation and photographic contributions use CC BY 4.0. Third-party components and content retain their own terms. See [licensing scope](LICENSING.txt) and the complete texts in `LICENSES/`.


## Repository checks

Run `python tools/verify-release.py` to verify the root/bootstrap checksum manifests, diagram files and local documentation links. The check uses the Python standard library and does not contact or modify a kit. Hardware and clean-install validation scope is recorded in [validation status](docs/validation-status.md).
