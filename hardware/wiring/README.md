# Wiring diagrams

Design and documentation: **gingerbreadude**.

The diagrams describe the prototype wiring. Pi pin numbers are physical 40-pin header positions. Other terminals are logical labels, not package pin numbers. Colors identify electrical function and do not necessarily match installed insulation colors.

| Diagram | Preview | Editable source |
|---|---|---|
| Power architecture | [PNG](generated/power-architecture.png) / [SVG](generated/power-architecture.svg) | [Graphviz DOT](power-architecture.dot) |
| DC power wiring | [PNG](generated/power-template.png) / [SVG](generated/power-template.svg) | [WireViz YAML](power-template.yml) |
| GPS and relay control | [PNG](generated/wiring.png) / [SVG](generated/wiring.svg) | [WireViz YAML](wiring.yml) |
| Enclosure fans | [PNG](generated/fans.png) / [SVG](generated/fans.svg) | [WireViz YAML](fans.yml) |
| Touch controls, repeat five times | [PNG](generated/touch-controls.png) / [SVG](generated/touch-controls.svg) | [WireViz YAML](touch-controls.yml) |
| Display and USB interfaces | [PNG](generated/interfaces-template.png) / [SVG](generated/interfaces-template.svg) | [WireViz YAML](interfaces-template.yml) |

Downloaded files can be viewed in a browser through [generated/index.html](generated/index.html). GitHub displays the linked PNG/SVG files directly; it does not run the HTML previews. Detailed fan/touch harness files accompany the compact overviews.

## Colors

Red: positive power. Black: ground/return. Blue: control. Green: UART. Violet: PPS. Orange: a complete interface cable or board link, potentially carrying power and data. Voltage and terminal labels distinguish rails; color alone does not specify voltage. Crossings are not junctions unless the endpoints share a labelled terminal.

## Power and signals

- Battery positive passes through a 20 A inline fuse to the positive three-terminal pigtail. Its charging branch has a 15 A inline fuse to the Anderson port. Its switched branch passes through the main rocker to the 12 V positive bus. Charging remains connected while the load bus is off.
- Battery negative passes through the monitor shunt to the negative pigtail and then the Anderson negative and bus return. The battery monitor sense lead branches from battery positive; sense-lead protection is unspecified.
- The buck input positive branch has a 7.5 A inline fuse. The 100 W USB-C/A outlet positive branch has a 15 A inline fuse. No resettable breaker or additional pigtail-to-rocker fuse is part of this build.
- Buck 5 V output pigtails feed Pi physical 2/4 positive and 6/39 return using two positive and two return conductors. Fan and relay ground share the supply return; there is no separate Pi-to-relay ground jumper. GPIO17 / physical 11 drives the H-trigger relay input.
- GPS uses 3.3 V on physical 1, ground 14, module TX to Pi RX 10, module RX from Pi TX 8, and PPS 12 / GPIO18.
- Each touch channel uses a TTP223, 1k series gate resistor, 100k gate pulldown and 2N7000. Logical G/S/D names do not specify TO-92 leg order. Each drain connects to its corresponding display button signal only.
- The display uses one Pi USB connection for power and touch, HDMI for video/audio, and OEM display-driven speakers. RTL-SDR, keyboard receiver, USB bulkheads and downstream USB WLAN use Pi USB power. The NVMe bottom board receives power through the Pi.

Wire gauges/lengths, exact USB port map, connector mating-face orientation, physical tap-pad locations and exact package pinouts are not specified. Verify component ratings and protection for a reproduction build; this documentation records the prototype rather than an independently certified electrical design.

## Rebuild

Python 3.10 or newer and Graphviz (`dot` on PATH) are required. Use a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python build.py
```

On Windows, use `py -m venv .venv`, then activate `.venv\Scripts\Activate.ps1` in PowerShell before installing dependencies and running the build. Graphviz and installed fonts can affect layout without changing the connections.

The YAML/DOT wiring designs use [CERN-OHL-P-2.0](../../LICENSES/CERN-OHL-P-2.0.txt); diagrams/documentation use [CC BY 4.0](../../LICENSES/CC-BY-4.0.txt); the original renderer uses [MIT](../../LICENSES/MIT.txt). Third-party WireViz/Graphviz keep their own terms. See [licensing scope](../../LICENSING.txt).
