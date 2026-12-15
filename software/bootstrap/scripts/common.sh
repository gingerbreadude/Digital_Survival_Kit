#!/bin/bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$ROOT"
die() { printf '%s\n' "$*" >&2; exit 1; }
trap 'printf "Failed at %s:%s (status %s)\n" "${BASH_SOURCE[0]}" "$LINENO" "$?" >&2' ERR
[[ $EUID == 0 ]] || die 'Run with sudo.'
[[ -f config.local && ! -L config.local ]] || die 'Create config.local from config.example.'
[[ $(stat -c %u config.local) == 0 ]] || die 'config.local must be root-owned.'
[[ $(stat -c %a config.local) == 600 ]] || die 'config.local must have mode 600.'
# This is trusted root-owned local shell configuration, not supplied project data.
source config.local
[[ ${KIT_WEB_USER:-} =~ ^[a-z][a-z0-9_-]{0,31}$ ]] || die 'Invalid web administrator name.'
[[ ${KIT_ENABLE_GNSS:-} =~ ^[01]$ ]] || die 'KIT_ENABLE_GNSS must be 0 or 1.'
KIT_ENABLE_FANS=${KIT_ENABLE_FANS:-0}
[[ $KIT_ENABLE_FANS =~ ^[01]$ ]] || die 'KIT_ENABLE_FANS must be 0 or 1.'
KIT_ENABLE_HOTSPOT=${KIT_ENABLE_HOTSPOT:-0}
[[ $KIT_ENABLE_HOTSPOT =~ ^[01]$ ]] || die 'KIT_ENABLE_HOTSPOT must be 0 or 1.'
[[ ${KIT_EXPECTED_ROOT_UUID:-} =~ ^[a-fA-F0-9-]{8,64}$ ]] || die 'Set the test root filesystem UUID.'
guard_media() {
    local source_device parent_disk actual_uuid
    source_device=$(findmnt -nro SOURCE /)
    source_device=$(readlink -f -- "$source_device")
    [[ $source_device == /dev/sd[a-z][0-9]* || $source_device == /dev/mmcblk[0-9]p[0-9]* ]] || die 'Root is not a plain SD/USB partition.'
    actual_uuid=$(blkid -s UUID -o value "$source_device")
    [[ $actual_uuid == "$KIT_EXPECTED_ROOT_UUID" ]] || die 'Root UUID does not match approved test media.'
    parent_disk=$(lsblk -nro PKNAME "$source_device")
    [[ $parent_disk != nvme* && -n $parent_disk ]] || die 'Refusing an NVMe or unidentified root disk.'
    if findmnt -rn -o SOURCE | grep -qE '^/dev/nvme'; then die 'An NVMe filesystem is mounted; stop and review.'; fi
    if swapon --noheadings --raw --show=NAME | grep -qE '^/dev/nvme'; then die 'An NVMe device is used for swap; stop and review.'; fi
}
guard_media
