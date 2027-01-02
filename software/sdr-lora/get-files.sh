#!/bin/bash
# Gets the LoRa decoder's source at one exact version, while the kit is online, and builds it here.
# Run on the kit: bash get-files.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID != 0 ]] || { echo "Run without sudo. It asks for your password if packages are missing."; exit 1; }
COMMIT=e0d8a1b4765ce1dadcf906216f8e61f192213d63      # https://github.com/xdab/rxx_lora, 2026-11-21, GPL-3.0
MISSING=()
for p in build-essential git patch libfftw3-dev librtlsdr-dev acl; do [[ $(dpkg-query -W -f '${Status}' "$p" 2>/dev/null) == "install ok installed" ]] || MISSING+=("$p"); done
if (( ${#MISSING[@]} )); then echo "Installing: ${MISSING[*]}"; sudo apt-get update && sudo apt-get install -y --no-install-recommends "${MISSING[@]}"; fi
rm -f READY; T=$(mktemp -d); trap 'rm -rf "${T:?}"' EXIT
git init -q "$T/src"; git -C "$T/src" fetch -q --depth 1 https://github.com/xdab/rxx_lora.git "$COMMIT"; git -C "$T/src" checkout -q --detach FETCH_HEAD
[[ $(git -C "$T/src" rev-parse HEAD) == "$COMMIT" ]] || { echo "STOP: this is not the expected source."; exit 1; }
patch -s -d "$T/src" -p1 < rtl_lora-waterfall.patch      # Lets the radio page draw a waterfall while the kit listens on LoRa
rm -rf "$T/rxx_lora"; cp -a "$T/src" "$T/rxx_lora"; rm -rf "$T/rxx_lora/.git"; tar czf rtl_lora-source.tar.gz -C "$T" rxx_lora      # Kept next to the program, with the change, as its license asks
make -s -C "$T/src" rtl RTL=1 RSP=0 RTL_LIBS="-lrtlsdr -Wl,-rpath,/opt/survival-kit/rtl-sdr/lib"      # The driver that the bootstrap built, when it is there
install -m 755 "$T/src/bin/rtl_lora" rtl_lora; install -m 644 "$T/src/LICENSE.md" rtl_lora-LICENSE.md
[[ $(./rtl_lora -h 2>&1 || true) == *"live LoRa"* ]] || { echo "STOP: the program was built, but does not start."; exit 1; }
touch READY; echo "READY. Next: sudo bash install.sh"
