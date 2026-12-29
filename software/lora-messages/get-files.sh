#!/bin/bash
# Downloads what the installer needs, while the kit is online. Every file is checked against a fixed checksum.
# Run on the kit: bash get-files.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID != 0 ]] || { echo "Run without sudo. It asks for your password if packages are missing."; exit 1; }
[[ $(dpkg --print-architecture) == arm64 ]] || { echo "Needs a 64-bit Raspberry Pi OS."; exit 1; }
PACKAGES=(python3-flask python3-waitress python3-qrcode python3-cryptography python3-venv python3-gi gir1.2-gtk-3.0
          pipewire-bin sound-theme-freedesktop bluez nftables polkitd iw openssl curl)
MISSING=()
for p in "${PACKAGES[@]}"; do [[ $(dpkg-query -W -f '${Status}' "$p" 2>/dev/null) == "install ok installed" ]] || MISSING+=("$p"); done
if (( ${#MISSING[@]} )); then echo "Installing: ${MISSING[*]}"; sudo apt-get update && sudo apt-get install -y --no-install-recommends "${MISSING[@]}"; fi
get() {   # address, file, sha256
  if [[ -f $2 ]] && echo "$3  $2" | sha256sum --quiet -c - 2>/dev/null; then echo "Have $2"; return; fi
  curl -fL --proto '=https' --retry 3 -o "$2.part" "$1"
  echo "$3  $2.part" | sha256sum --quiet -c - || { rm -f "$2.part"; echo "STOP: $2 is not the expected file."; exit 1; }
  mv "$2.part" "$2"; echo "Got $2"
}
mkdir -p pkgs wheels
T=$(mktemp -d); trap 'rm -rf "${T:?}"' EXIT
python3 -m venv "$T/venv"
"$T/venv/bin/pip" -q download --no-deps --only-binary :all: --require-hashes -r requirements.txt -d wheels; echo "Got wheels"
# Phone alerts: the ntfy server for the kit, and the Android app the kit offers for download
get https://github.com/binwiederhier/ntfy/releases/download/v2.39.0/ntfy_2.39.0_linux_arm64.deb pkgs/ntfy.deb \
  01b9c600a3af5c20498ec6fd7ca82ecadf08b47ee2cb159a4e8ef810e1ce0f83
get https://github.com/binwiederhier/ntfy-android/releases/download/v1.26.0/ntfy-1.26.0-fdroid-release.apk static/ntfy.apk \
  86c3d896608696f7d5d563e36a3d3570bc2972a2a5fbb389092442e53702d275
echo "READY. Next: sudo bash install.sh"
