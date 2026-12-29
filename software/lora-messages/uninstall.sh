#!/bin/bash
# Restores the website files saved at install time and removes the service.
# Website edits made after the install are kept as *.before-mesh-undo. Messages in /var/lib/kit-mesh are kept.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
B=$(cat /opt/kit-mesh/backup); [[ -d $B ]] || { echo "Backup missing"; exit 1; }
python3 patch_site.py / --list | while IFS= read -r f; do cp -a "/$f" "/$f.before-mesh-undo"; cp -a "$B/$f" "/$f"; done
nginx -t; systemctl reload nginx; systemctl restart kit-health survival-kit-radio
D=$(id -nu "$(cat /opt/kit-mesh/desktop-user)" 2>/dev/null || true)
[[ -z $D ]] || runuser -u "$D" -- env XDG_RUNTIME_DIR="/run/user/$(id -u "$D")" systemctl --user stop kit-mesh-notify || true
rm -f /etc/systemd/user/kit-mesh-notify.service /etc/xdg/autostart/kit-mesh-notify.desktop
rm -f /etc/nginx/conf.d/kit-ntfy-tls.conf /usr/local/sbin/kit-cert
nginx -t && systemctl reload nginx; systemctl disable -q --now ntfy 2>/dev/null || true
systemctl disable -q --now kit-mesh; [[ ! -e /etc/kit-mesh/hotspot-2ghz ]] || kit-hotspot 2ghz || true
[[ ! -e /etc/kit-mesh/wifi-radio ]] || kit-hotspot unshare || true
systemctl disable -q kit-hotspot-guard 2>/dev/null || true; rm -f /usr/local/sbin/kit-hotspot /etc/systemd/system/kit-hotspot@.service /etc/systemd/system/kit-hotspot-guard.service /etc/polkit-1/rules.d/50-kit-hotspot.rules
rm -f /etc/systemd/system/kit-mesh.service /etc/udev/rules.d/99-kit-mesh.rules
systemctl daemon-reload; udevadm control --reload; rm -rf /opt/kit-mesh/venv /opt/kit-mesh/static /opt/kit-mesh/kit-mesh.py /opt/kit-mesh/kit_bot.py /opt/kit-mesh/kit_alerts.py /opt/kit-mesh/kit_push.py /opt/kit-mesh/kit_bluetooth.py /opt/kit-mesh/kit_hotspot.py /opt/kit-mesh/kit_notify.py /opt/kit-mesh/desktop-user /opt/kit-mesh/backup
echo "REMOVED. Backup kept at $B"
