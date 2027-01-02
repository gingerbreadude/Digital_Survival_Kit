#!/bin/bash
# Downloads what the installer needs, while the kit is online. Every file is checked against a fixed checksum.
# Run on the kit: bash get-files.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID != 0 ]] || { echo "Run without sudo. It asks for your password if packages are missing."; exit 1; }
[[ $(dpkg --print-architecture) == arm64 ]] || { echo "Needs a 64-bit Raspberry Pi OS."; exit 1; }
PACKAGES=(python3-flask python3-waitress python3-qrcode python3-cryptography python3-venv python3-gi gir1.2-gtk-3.0
          pipewire-bin sound-theme-freedesktop bluez nftables polkitd iw openssl curl usbutils
          ffmpeg python3-numpy python3-serial zstd gnupg sqlite3 mkvtoolnix fonts-noto-color-emoji)
MISSING=()
for p in "${PACKAGES[@]}"; do [[ $(dpkg-query -W -f '${Status}' "$p" 2>/dev/null) == "install ok installed" ]] || MISSING+=("$p"); done
if (( ${#MISSING[@]} )); then echo "Installing: ${MISSING[*]}"; sudo apt-get update && sudo apt-get install -y --no-install-recommends "${MISSING[@]}"; fi
get() {   # address, file, sha256
  if [[ -f $2 ]] && echo "$3  $2" | sha256sum --quiet -c - 2>/dev/null; then echo "Have $2"; return; fi
  curl -fL --proto '=https' --retry 3 -o "$2.part" "$1"
  echo "$3  $2.part" | sha256sum --quiet -c - || { rm -f "$2.part"; echo "STOP: $2 is not the expected file."; exit 1; }
  mv "$2.part" "$2"; echo "Got $2"
}
mkdir -p pkgs wheels firmware apps; rm -f READY
T=$(mktemp -d); trap 'rm -rf "${T:?}"' EXIT
rm -f wheels/*.whl; python3 -m venv "$T/venv"
"$T/venv/bin/pip" -q download --no-deps --only-binary :all: --require-hashes -r requirements.txt -d wheels; echo "Got wheels"
# Phone alerts: the ntfy server for the kit
get https://github.com/binwiederhier/ntfy/releases/download/v2.39.0/ntfy_2.39.0_linux_arm64.deb pkgs/ntfy.deb \
  01b9c600a3af5c20498ec6fd7ca82ecadf08b47ee2cb159a4e8ef810e1ce0f83
# Android apps the kit offers for download
get https://github.com/binwiederhier/ntfy-android/releases/download/v1.26.0/ntfy-1.26.0-fdroid-release.apk apps/ntfy.apk \
  86c3d896608696f7d5d563e36a3d3570bc2972a2a5fbb389092442e53702d275
get https://github.com/meshtastic/Meshtastic-Android/releases/download/v2.8.6/androidApp-foss-universal-release.apk apps/meshtastic.apk \
  d400f8b824ad92d9aef1ca791482144631499ddba513e8059f91aadc44308a86
get https://github.com/zjs81/meshcore-open/releases/download/BETA-99.0.6/app-release.apk apps/meshcore.apk \
  a7f68ca5ceb1f66403c0420f8964dff4122043d5be55797162f81902e4091b80
# Firmware for the Heltec V4. The lists of files and checksums are in manifest.json
M=https://github.com/meshcore-dev/MeshCore/releases/download
Z=firmware-esp32s3-2.7.26.54e0d8d.zip
listed() { python3 -c 'import json; print(*sorted({f"{n} {s}" for k in json.load(open("manifest.json")).values() for v in ("v4", "r8") for _, n, s in k[v]}), sep="\n")'; }
need=""
while read -r name sum; do
  if [[ $name == heltec_* ]]; then
    V=companion-v1.19.0; [[ $name != *repeater* ]] || V=repeater-v1.19.0; get "$M/$V/$name" "firmware/$name" "$sum"
  elif ! echo "$sum  firmware/$name" | sha256sum --quiet -c - >/dev/null 2>&1; then need+="$name "; fi
done < <(listed)
if [[ -n $need ]]; then
  get "https://github.com/meshtastic/firmware/releases/download/v2.7.26.54e0d8d/$Z" "$T/$Z" 339650ced8b8c859751f04be69c6af845fea96baca1327518f199afd2595a9d4
  python3 - "$T/$Z" $need <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    for name in sys.argv[2:]:
        found = [n for n in z.namelist() if n.rsplit("/", 1)[-1] == name]
        if len(found) != 1: sys.exit(f"STOP: {name} is not in the Meshtastic download.")
        open("firmware/" + name, "wb").write(z.read(found[0]))
PY
fi
listed | while read -r name sum; do echo "$sum  firmware/$name"; done | sha256sum --quiet -c - || { echo "STOP: a firmware file is not the expected one."; exit 1; }
echo "Got firmware"
touch READY; echo "READY. Next: sudo bash install.sh"
