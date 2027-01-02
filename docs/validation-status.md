# Release candidate validation

Status as of **2026-12-10**: software installation and offline validation completed for this builder preview. The tested distribution source is frozen review version 14. Post-validation edits update documentation and checksum manifests only; installer and application code match the tested version. The checksummed bootstrap is under `software/bootstrap/`.

## Completed local checks

- Python syntax and receiver-input validation passed. The simulated media guard accepts the matching USB fixture and rejects NVMe root, incorrect UUID, NVMe mounts/swap, and unsupported mapped roots. Installer shell syntax, internal checksums and missing-confirmation refusal passed.
- MapLibre GL JS/CSS match upstream 4.7.1 artifacts exactly. PMTiles browser code matches npm 3.2.1; its package integrity was verified. Required upstream and bundled-library notices are retained.
- The legacy PMTiles executable was replaced with a project build of the pinned dependency-update branch identified in `vendor/go-pmtiles/SOURCE.json`. This is not an official new upstream release. Go 1.27.4 was obtained with published checksum verification. Upstream package tests and Go module verification passed. Source and ARM64-binary scans reported zero reachable vulnerabilities; source scanning still reported uncalled imported/module advisories. These are dated checks, not a security guarantee.
- License/notice files and exact source locations were collected for all 101 selected runtime Go modules. Modified rtl-sdr source retains GPL-2.0-or-later notices and rebuild instructions; original project licensing does not replace those terms.
- Five ambiguous font ranges were replaced with pinned, licensed Noto Sans Regular glyphs. This is limited character coverage.
- Five native CAD files were rebuilt as editable geometry-only copies, removing unrelated scene/editor data and hidden file paths. Vertex coordinates and face topology were compared to the originals; object transform coefficients were checked within 0.0001. The originals remain unchanged outside the release tree.
- Eleven supplied STL triangle payloads are unchanged; identifying/free-form headers were replaced with generic attribution. Two additional fuse-holder objects were exported from the native design. No automatic mesh repair or physical print validation was performed.
- The inventory workbook's package relationships and metadata were inspected. Sheet content and formulas were preserved. No macro/embedded active content, external file relationships or tested private-identity markers were found. Historical cost allowances remain unverified planning estimates.
- Selected photographs had metadata and trailing image data stripped and were visually reviewed. Held photographs, private reports, credentials, personal map data and runtime catalogs are excluded.

## Hardware evidence and remaining scope

The preceding corrected USB installation passed service/application checks and exercised GNSS/PPS, the compatible radio receiver, fan relay behavior, hotspot DNS and desktop homepage startup. The corrected state involved retries after installer fixes; it was not an uninterrupted clean install of the final candidate.

Version 12 regression checks passed on that USB system before and after a normal reboot: all 42 application/authentication checks, the basic service checks, and actual browser video playback and map rendering. Browser external-request blocking was explicitly tested. The pre-reboot playback decoded 51 frames; the map rendered 53 features and made three partial-content requests. A separate command-line test extracted and verified a subset of the public Florence sample over HTTPS. These checks use a small sample map and generated four-second video, with software WebGL and muted audio; no screenshots or live position values were captured in their reports.

Those earlier regression checks are separate from the final fresh-install evidence below.

## Final fresh install and offline boot — 2026-12-10

The verified official base OS image was written to the approved Lexar USB drive and all 5,821,693,952 image bytes were read back with the expected SHA-256. No operational settings or personal datasets were restored. Frozen v14's archive and internal checksums passed before installation. The installer completed once, exit 0, without candidate edits or stage retries. Its completion marker was present and its progress marker removed. All 42 application/authentication checks passed before reboot.

The owner then booted with Ethernet physically unplugged. The one-time test recorded no IPv4 or IPv6 default routes, local hotspot/DNS and HTTP availability, GPS fix/PPS operation, saved sample-map/video availability, USB root, and read-only unmounted NVMe. Actual browser map rendering and generated-video decoding also passed during the offline boot, with external-request blocking explicitly tested. These use a small Florence sample and a four-second generated clip; they do not validate a full encyclopedia, worldwide map, physical audio output or arbitrary codecs.

The original offline harness reported **34 of 35 checks passed**. Its sole failed assertion concerned the fan service. Investigation found that the temporary oneshot test held the boot target that the fan service is ordered after. The fan started at 217.4 seconds while Ethernet remained unplugged; Ethernet carrier returned at 565.1 seconds. This independently confirms fan-service startup during the offline interval. The original failed harness result is retained rather than rewritten as a clean 35/35 pass.

After removing the temporary test service and progress page, a normal reboot started the fan service at 21.8 seconds. All basic service checks and all 42 application/authentication checks passed again; the desktop homepage app was running. Root and boot remained on USB throughout, and NVMe stayed read-only and unmounted. The test-ordering anomaly required no product-source change, reinstall or additional media wipe.

Private evidence retains installer output, original harness results, browser results, service checks, ordering timestamps and installed package versions. No credentials, owner position values or private reports are included in the release package.

Physical dimensions and fit, exact-export printability, fastener/insert choices, electrical reproduction details, extended thermal/endurance behavior, worldwide map coverage, arbitrary video codecs and online YouTube downloading are not established by these checks. The enclosure has no demonstrated ingress-protection rating. These limitations should remain visible with a builder-oriented release.


## Wiring and repository package — 2026-12-14

Six wiring diagrams and editable sources were added after the builder reviewed the prototype connections: GPS/PPS and relay control, shared 5 V fan return, touch controls, DC positive/negative paths and inline fuse ratings, and display/USB interfaces. Included topology uses a battery-negative shunt, 15 A charging-port fuse, 20 A battery-positive fuse, 7.5 A buck-input fuse, 15 A USB-C/A outlet fuse and no resettable breaker. Diagram colors identify function rather than installed insulation colors.

These additions document the build; they do not constitute independent electrical certification or fill unspecified wire gauges, connector/pad orientation or protection details. The installer and application bytes remain identical to the 2026-12-10 software-validated release. Repository integrity checks verify manifests, source syntax, diagram XML and local Markdown links without repeating hardware tests.

## LoRa messages add-on — 2026-12-29

The add-on was developed and used on the builder's own Pi 5 kit with a Heltec V4 radio running Meshtastic 2.7.26 (US region). On that kit, these worked on real hardware: messages both ways over USB and over the kit's Wi-Fi, Bluetooth pairing by PIN, moving a radio from Bluetooth to the kit's Wi-Fi, reconnecting after a kit restart, blocking a hotspot guest's phone from the radio, popups on the kit's screen, and ntfy alerts on a locked Android phone.

That kit's website differs from the one the bootstrap installs. For this repository, the website changes were checked against a copy of the bootstrap files, not by a complete fresh installation. Staying connected over Bluetooth for long periods, switching between USB and Wi-Fi, other radio models, other regions, and radio range were tested only in simulation or not at all.

## People on the map — 2026-12-29

Checked with a simulated radio and made-up positions: who can see which channel, history, which channel the kit's position is sent on, and the map page in a desktop browser at computer, 1024 × 600 and phone sizes. The website changes apply cleanly to a copy of the bootstrap files. On one kit, a phone's position sent by a real Heltec V4 on a private channel arrived over LoRa and appeared on the map. Other radios receiving the kit's own position has not been confirmed.

Renaming a radio from the management page was checked with a simulated radio only.

## More radios, safer sharing, and a new layout — 2026-12-30

**On the builder's kit, with real hardware:** installing Meshtastic and MeshCore on Heltec V4 radios, messages on both networks, passing messages between them, receiving both networks with an RTL-SDR, the choice for a new network, HTTPS with an outside certificate, and all pages after a restart. That kit's website differs from the one the bootstrap installs.

**For this repository:** `get-files.sh` of both add-ons ran in full, with every checksum matching. Both installers then ran from start to finish on a pretend kit made from the bootstrap files, in an isolated space on a Pi 5 with its own folders and network. System commands that need administrator rights were replaced with stand-ins. The pages of the add-ons were opened, installing twice changed nothing the second time, updating from the version of 2026-12-29 gave the same pages as a new installation, and removing the add-ons restored the original pages exactly. The automatic checks for messages, MeshCore, channel links, locations, renaming, radio setup, and SDR listening passed on these files with simulated radios. The check for adding newer phone apps was not repeated on these files; it passed on the same program code earlier.

**Not tested:**

- a complete installation of the add-ons on a freshly installed kit
- choosing who can open the kit, and the kit's HTTPS name, on the hotspot that the bootstrap sets up. Only the settings they write were checked
- scanning the printed Quick connect codes with a phone
- an outside certificate that ends and gets renewed
- the backup and rebuild steps in the kit guide
- radios other than the Heltec V4, and regions other than the United States

Two radios on one unpowered USB hub did not work reliably on the builder's kit. Use a powered hub, or connect one of them over Wi-Fi.

## Remote radio settings, clock, audit log, and recovery — 2027-01-02

**On the builder's kit, with real hardware:** changing the location interval of a second Heltec V4 over LoRa, the live LoRa waterfall with an RTL-SDR, the clock page, and time for other devices over NTP.

**With simulated radios, temporary databases, and made-up drives:**

- restores and backups that are cut off, damaged notes about a restore, going back to the data from before, services that do not start again, and services that were off and must stay off
- missing, damaged, and replaced parts of the offline installer
- equal packet numbers from two radios, several people who search Wikipedia at once, and important messages across a restart, a lost confirmation, a missing radio, a full queue, and a clock that jumps
- going back to the data from before, cut off at every step; a service that stops some time after a restore; damaged databases in a backup; damaged, empty, and cut-short lists of checksums; a drive that goes away during a full backup, or is replaced by another one
- a check of the offline installer that is cut off
- up to four linked kits with equal packet numbers, equal words from different people, two people with the same name, unknown senders, radios whose clock was never set, a replaced radio, a long absence, a copied kit, records of older versions, and kits with the two versions before this one
- that linked kits become quiet after an exchange, send nothing by radio because of it, ring once for one message, and keep their databases small
- the search in Kit Administration, with 167 checks of what it finds and in which order
- who can open the audit log, what it never records, its filters and limits, and its spreadsheet file
- files from people without an admin account: who may send them, which kinds, how large, and the check by an admin
- every administration address with every kind of account

**For this repository:** the installer was run on a copy of the bootstrap's files, and over the version published before. Each time it was installed again over itself and then removed. The same automatic checks ran on this copy.

**Not tested:** a complete installation on a freshly installed kit, a power cut during a real restore, restoring from a real backup drive, cloning to a real drive, and moving several real radios to another LoRa speed together.

**From reading source code only:** how MeshCore builds a channel message, and that an ESP32 radio whose clock was never set starts at the same date after each restart.

## Plans for tests on real hardware — 2027-01-02

[Validation plans](validation/index.html) describe recovery on real hardware, tests with several radios and kits, and endurance and power. They are plans: **none of their tests has been done yet**, and nothing in them counts as evidence until its line in the worksheet has a date, a name, and a result. To change them, edit `validation/plans.py` and run `build.py`.
