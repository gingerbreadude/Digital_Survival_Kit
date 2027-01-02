#!/bin/bash
# Adds "Listen with the SDR" to Messages. Works offline once get-files.sh has run.   Install: sudo bash install.sh   Take it out: sudo bash install.sh --undo
# Nothing is written unless every file is as expected. If anything fails afterwards, the files are put back.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
M=/opt/kit-mesh; R=$(systemctl show -p WorkingDirectory --value survival-kit-radio); W=/var/www/survival-kit
[[ -d $M/venv && -f $R/app.py ]] || { echo "Install the Messages add-on first (software/lora-messages). Nothing was changed."; exit 1; }
UNDO=""; [[ ${1:-} != --undo ]] || UNDO=--undo
if [[ -z $UNDO && ! -f $W/bar/bar.js ]]; then
  echo "Install the current Messages add-on first (software/lora-messages), then run this again. Nothing was changed."; exit 1; fi
if [[ -z $UNDO ]] && ! grep -q kit-radio-page "$R/templates/index.html"; then
  echo "The kit's radio page is an older one. Turn the receiver off, run the Messages installer again (software/lora-messages), then this one. Nothing was changed."; exit 1; fi
if [[ -z $UNDO && ! -f READY ]]; then echo "Run this first, while online: bash get-files.sh"; exit 1; fi
if curl -s -m 3 http://127.0.0.1:8092/api/status | grep -Eq '"status": *"(listening|starting|scanning)"'; then
  echo "Someone is using the radio page now. Stop the receiver there, then run this again. Nothing was changed."; exit 1; fi
python3 -B patch_sdr.py --mesh $M --check $UNDO >/dev/null
B=$(mktemp -d "/var/backups/kit-sdr-$(date +%Y%m%d-%H%M%S)-XXXX"); echo "Backup: $B"
for f in $M/kit-mesh.py $M/kit_core.py $M/kit_track.py $M/static/mesh.js $M/static/track.js; do cp -a --parents "$f" "$B"; done
for f in $M/kit_sdr.py $M/kit_relay.py $M/patch_sdr.py $M/kit_survey.py $M/bin /etc/udev/rules.d/98-kit-sdr.rules; do [[ ! -e $f ]] || cp -a --parents "$f" "$B"; done
NEW=""; [[ -e $M/kit_sdr.py ]] || NEW=1; HAD=""; [[ ! -e $M/kit_relay.py ]] || HAD=1; TOOL=""; [[ ! -e $M/patch_sdr.py ]] || TOOL=1
restore() {
  trap - ERR; echo "FAILED: putting the files back."; cp -a "$B"/. /
  [[ -n $HAD ]] || rm -f $M/kit_relay.py
  [[ -n $TOOL ]] || rm -f $M/patch_sdr.py
  [[ -z $NEW ]] || { rm -f $M/kit_sdr.py $M/kit_survey.py /etc/udev/rules.d/98-kit-sdr.rules; rm -rf $M/bin; }
  systemctl restart kit-mesh survival-kit-radio || true; exit 1
}
trap restore ERR
if [[ -z $UNDO ]]; then
  install -d -m 755 $M/bin; install -m 755 rtl_lora $M/bin/rtl_lora; install -m 644 rtl_lora-LICENSE.md rtl_lora-source.tar.gz $M/bin/; install -m 644 kit_sdr.py kit_relay.py kit_survey.py patch_sdr.py $M/      # The Messages installer runs this patch_sdr.py after an update
  install -m 644 98-kit-sdr.rules /etc/udev/rules.d/
else rm -f /etc/udev/rules.d/98-kit-sdr.rules; fi
udevadm control --reload
[[ -n $UNDO ]] || udevadm trigger --subsystem-match=usb --attr-match=idVendor=0bda --attr-match=idProduct=2838 --action=change; udevadm settle
python3 -B patch_sdr.py --mesh $M $UNDO
systemctl restart survival-kit-radio kit-mesh
ok=""; for i in $(seq 40); do
  if curl -sf -m 3 http://127.0.0.1/mesh/status.json >/dev/null && curl -sf -m 3 http://127.0.0.1:8092/api/status >/dev/null; then ok=1; break; fi; sleep 1; done
[[ -n $ok ]] || restore
systemctl is-active -q kit-mesh || restore
systemctl is-active -q survival-kit-radio || restore
trap - ERR
if [[ -n $UNDO ]]; then rm -f $M/kit_sdr.py $M/kit_relay.py $M/kit_survey.py $M/patch_sdr.py; rm -rf $M/bin; echo REMOVED; exit; fi
H=$(runuser -u kit-mesh -- $M/bin/rtl_lora -h 2>&1 || true); [[ $H == *"live LoRa"* ]] && echo "LoRa program: OK" || echo "LoRa program: does not start"
for d in /dev/bus/usb/*/*; do [[ $(udevadm info -q property -n "$d" | grep -c "ID_VENDOR_ID=0bda\|ID_MODEL_ID=2838") == 2 ]] && { runuser -u kit-mesh -- test -w "$d" && echo "Dongle: Messages may use it" || echo "Dongle: NOT allowed yet; unplug it and plug it back in"; }; done
echo "Messages: $(curl -s -m 3 http://127.0.0.1/mesh/status.json)"
echo "INSTALLED. Listening is as you left it, or off the first time. To link channels: Manage Messages, Radios, Listen with the SDR."
