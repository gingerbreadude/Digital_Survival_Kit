# Survival Kit bootstrap — release candidate

This builder-preview installer is derived from the working project. Frozen review version 14 completed an uninterrupted fresh USB installation and offline validation on 2026-12-10. Post-validation changes update documentation and checksums only; installer and application code match that tested version. This is not a validated finished appliance. Original project code is MIT licensed with credit to gingerbreadude; third-party code retains the terms in THIRD_PARTY_NOTICES.txt and LICENSES/. See the project docs/validation-status.md for the exact test scope and limits.

## What changed for review

Original account names and private network examples have been removed. Service-owned data uses a generic `kit-admin` system account; it is not a human login. Web administrator name is configurable and its password is chosen interactively. Existing private backups, network profiles, media, and datasets are not included. Old wiring/recovery guides and the credential-reading Wi-Fi QR generator were excluded from the candidate. Candidate copies are separate from the unchanged original archive.

The receiver is built from the included modified source rather than using the archived executable. The old builder referenced a missing helper; it is not used. Online video dependencies still resolve at install time, with actual versions recorded: this is not a fully locked dependency set. The unverified `latest` Deno binary download was removed. Online YouTube execution needs separate runtime verification and is outside the first offline-service test.

## Target and media

Use a clean Raspberry Pi OS Trixie ARM64 installation on a Pi 5. This is a narrower target than arbitrary Debian ARM64 because the existing GNSS implementation requires the Raspberry Pi firmware/UART layout. SD or USB media is supported by the guard; actual USB boot behavior depends on the Pi's boot order and reader/data connection.

The installer does not image disks, repartition, update EEPROM, change boot order, or migrate NVMe boot. It changes the running test system's packages, services, and application/configuration files. It refuses a mounted NVMe and requires the running root UUID to match `config.local`. This guard is a check, not physical isolation against all possible OS/user writes. Do not run this on the operational installation. Review the separate USB test procedure first.

## Stages

1. Write and verify the separately approved test media using a verified official OS image. Use a fresh hostname such as `survival-kit-test` and locally chosen credentials, with no restored home network profiles.
2. Boot the test media and verify its root/boot devices. Keep all NVMe filesystems unmounted. Do not activate NVMe swap. Confirm root and boot are both on the approved media.
3. Copy this package to the test filesystem, then create local configuration:

   ```sh
   sudo install -m 600 -o root -g root config.example config.local
   lsblk -o NAME,TYPE,SIZE,TRAN,MOUNTPOINTS,UUID
   sudoedit config.local
   ```

   Set `KIT_EXPECTED_ROOT_UUID` to the verified test root UUID. Leave `KIT_ENABLE_GNSS=0` for the initial software-only test. Keep `config.local` and any installed version records private.
4. Run `sudo bash install.sh --confirm-test-media`. Stages perform preflight, dependencies, payload deployment/receiver build, and service configuration. Each stage repeats the media guard. Errors stop the process. A completed marker is written only after all service commands succeed. Repeated execution is intended for this review installation only; it is not an upgrade or rollback mechanism.
5. Run `sudo bash scripts/90-verify.sh`, then record behavior before and after a reboot. Passing its checks verifies only basic routes and service status, not the full project.
6. Acquire a small legitimate ZIM and a small map area independently, select them, disconnect upstream internet, and test browsing. Full encyclopedia and worldwide map archives can exceed the available test-media space before accounting for the OS and working space; choose content and storage capacity accordingly.

GNSS/PPS, enclosure fan control and the offline hotspot are opt-in. The builder's GNSS uses UART0 and BCM18 PPS; the enclosure relay uses BCM17 active-HIGH control. Confirm your hardware before enabling these options. The installer includes a desktop homepage launcher and optional NetworkManager hotspot with local DNS. It does not configure NVMe/PCIe boot or provide full recovery. For capable clients, 5 GHz channel36 is configurable; 2.4 GHz is the compatibility default. Do not start an extended enclosed test without an appropriate cooling arrangement.

## Version records and failures

Installed package versions and both virtual-environment dependency lists are saved under `/var/lib/survival-kit-bootstrap/`. They are local records, not proof that a later resolver produces the same environment. Dependency installation needs internet and may fail. No datasets are downloaded automatically. Whole-device imaging and firmware operations are absent from the installer stages; ordinary files on the running test filesystem are changed.

For failures, record the failing stage and exit status; inspect the named service with `systemctl status` on the test OS. Do not copy raw logs, identifiers, network settings, GNSS output, or credentials into public documentation. There is no automatic rollback. Preserve the operational NVMe and rebuild the approved test card if necessary.
