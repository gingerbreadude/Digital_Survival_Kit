#!/bin/bash
source "$(dirname -- "$0")/common.sh"
. /etc/os-release
[[ ${VERSION_CODENAME:-} == trixie && $(dpkg --print-architecture) == arm64 ]] || die 'Requires Debian 13 Trixie ARM64.'
grep -qa 'Raspberry Pi 5' /proc/device-tree/model || die 'Requires Raspberry Pi 5 for this validation.'
[[ -f /boot/firmware/config.txt ]] || die 'Raspberry Pi OS firmware layout is required.'
[[ $(findmnt -nro SOURCE /boot/firmware) == /dev/* ]] || die 'Cannot identify the boot filesystem.'
root_disk=$(lsblk -nro PKNAME "$(readlink -f "$(findmnt -nro SOURCE /)")")
boot_disk=$(lsblk -nro PKNAME "$(readlink -f "$(findmnt -nro SOURCE /boot/firmware)")")
[[ $root_disk == "$boot_disk" ]] || die 'Boot and root must reside on the same test media.'
progress=/var/lib/survival-kit-bootstrap/review-installing
resume=0
if [[ -f $progress && ! -L $progress && $(stat -c %u "$progress") == 0 && $(stat -c %a "$progress") == 600 ]]; then
    [[ $(cat "$progress") != "$KIT_EXPECTED_ROOT_UUID" ]] || resume=1
fi
[[ -f /var/lib/survival-kit-bootstrap/review-installed || $resume == 1 || ! -e /etc/nginx/sites-available/survival-kit ]] || die 'Existing kit detected; refusing overwrite.'
sha256sum --quiet -c SHA256SUMS
[[ $(df --output=avail -B1 / | tail -1) -ge 8000000000 ]] || die 'At least 8 GB free is required for dependencies and test data.'
install -d -m 700 /var/lib/survival-kit-bootstrap
[[ ! -L $progress ]] || die 'Unexpected symlink at install progress marker.'
(umask 077; printf '%s\n' "$KIT_EXPECTED_ROOT_UUID" > "$progress")
echo 'Preflight passed. No partitioning, firmware update or bootloader change will be performed.'
