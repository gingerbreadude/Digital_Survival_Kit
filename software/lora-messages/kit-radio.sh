#!/bin/bash
# The radio page: puts the kit's own version in place, and goes back to the last one if it does not start. Run by install.sh.
# Stations, recordings and choices stay where they are. "now" also replaces it while the receiver is in use.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
R=${KIT_RADIO_FOLDER:-$(systemctl show -p WorkingDirectory --value survival-kit-radio 2>/dev/null || true)}
[[ -n $R && -f $R/app.py ]] || exit 0
OLD="admin_store.py channel_store.py check_radio_after_reboot.py correct_noaa.py fix_hostname.py install_guide.py install_system.py last_receiver_store.py portal-index.html reset_admin_password.py verify_radio_live.py waterfall.py survival-kit-radio.service
 test_admin.py test_app.py test_channels.py test_last_receiver.py test_receiver_config.py test_squelch.py test_waterfall.py app.py.before-https-name serve.py.before-bar templates/index.html.before-theme static/home-button.css static/home-button.js"
NEW=$(cd radio && find . -type f -not -path '*/__pycache__/*' | sed 's#^\./##' | sort)
same=1; for f in $NEW; do cmp -s "radio/$f" "$R/$f" || same=0; done
[[ $same == 0 ]] || { echo "Radio page: up to date"; exit 0; }
if [[ ${1:-} != now ]] && curl -s -m 3 http://127.0.0.1:8092/api/status | grep -Eq '"recording": *"|"status": *"(listening|starting|scanning|seeking)"'; then
  echo "Radio page: in use, so it was NOT updated. Turn the receiver off on the radio page, then run this again."; exit 0; fi
if [[ ! -S /run/kit-login/http.sock ]]; then echo "Radio page: the sign-in service is not running, so it was not updated."; exit 0; fi
K=$(mktemp -d ${KIT_BACKUPS:-/var/backups}/kit-radio-before-XXXXXX); chmod 700 "$K"; U=$(stat -c %U:%G "$R/app.py")
(cd "$R" && for f in $NEW $OLD README.md; do [[ ! -f $f ]] || cp -a --parents "$f" "$K/"; done)
# A radio page from before the kit's accounts: a lock on it stays a lock
if ! grep -q "def kit_access\|def access()" "$R/app.py" && curl -s -m 3 http://127.0.0.1:8092/api/status | grep -Eq '"locked": *true'; then
  curl -s -m 5 -o /dev/null --unix-socket /run/kit-login/http.sock -H 'Content-Type: application/json' -d '{"app":"radio","level":"admins"}' http://x/adopt; fi
put() { for f in $NEW; do install -D -m 644 -o "${U%:*}" -g "${U#*:}" "radio/$f" "$R/$f" || return 1; done; chown "$U" "$R/static" "$R/templates"; }
works() { for _ in $(seq 24); do curl -sf -m 2 http://127.0.0.1:8092/ 2>/dev/null | grep -q "$1" && return 0; sleep .5; done; return 1; }
if put && { systemctl restart survival-kit-radio; works kit-radio-page && curl -s -m 3 http://127.0.0.1:8092/api/status | grep -q '"scanner"'; }; then
  for f in $OLD; do rm -f "$R/$f"; done      # Earlier parts that nothing uses now. They are in the backup
  [[ -e /opt/kit-mesh/radio-before ]] || echo "$K" > /opt/kit-mesh/radio-before      # For uninstall.sh
  echo "Radio page: updated. The one before is in $K"
else
  for f in $NEW; do [[ -f $K/$f ]] || rm -f "$R/$f"; done; cp -a "$K/." "$R/"; systemctl restart survival-kit-radio
  echo "Radio page: the new version did not start, so the one before is back."
fi
