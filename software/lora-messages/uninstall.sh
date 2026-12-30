#!/bin/bash
# Restores the website files saved at install time and removes the service.
# Website edits made after the install are kept as *.before-mesh-undo. Messages in /var/lib/kit-mesh are kept.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
B=$(cat /opt/kit-mesh/backup); [[ -d $B ]] || { echo "Backup missing"; exit 1; }
python3 patch_site.py / --list | while IFS= read -r f; do cp -a "/$f" "/$f.before-mesh-undo"; cp -a "$B/$f" "/$f"; done
nginx -t; systemctl reload nginx; systemctl restart kit-health kit-board survival-kit-radio
D=$(id -nu "$(cat /opt/kit-mesh/desktop-user)" 2>/dev/null || true)
[[ -z $D ]] || runuser -u "$D" -- env XDG_RUNTIME_DIR="/run/user/$(id -u "$D")" systemctl --user stop kit-mesh-notify || true
rm -f /etc/systemd/user/kit-mesh-notify.service /etc/xdg/autostart/kit-mesh-notify.desktop
rm -f /etc/nginx/kit-site/bar.conf /etc/nginx/conf.d/kit-bar.conf /etc/nginx/conf.d/kit-library-tls.conf; rm -rf /var/www/survival-kit/bar /var/www/survival-kit/library /var/www/survival-kit/wiki/{style.css,wiki.js} /var/www/survival-kit/reference/{downloads.js,reference.css} /var/www/survival-kit/kit-admin/{admin.js,archives.html,archives.js,network.html,network.js,https.html,https.js,connect.html,connect.js}
rm -f /etc/nginx/conf.d/kit-ntfy-tls.conf /etc/NetworkManager/dnsmasq-shared.d/kit-host.conf /usr/local/sbin/kit-cert
V=$(systemctl show -p WorkingDirectory --value survival-kit-radio 2>/dev/null)/serve.py; [[ ! -e $V.before-bar ]] || { mv "$V.before-bar" "$V"; systemctl restart survival-kit-radio; }
nginx -t && systemctl reload nginx; systemctl disable -q --now ntfy 2>/dev/null || true
H=/etc/survival-kit/hotspot-dns.conf; if [[ -f $H ]] && grep -q "^# The kit's HTTPS name$" $H; then sed -i "/^# The kit's HTTPS name$/,+1d" $H; systemctl try-restart kit-hotspot-dns || true; fi
systemctl disable -q --now kit-https.timer 2>/dev/null || true; rm -f /usr/local/sbin/kit-https /etc/systemd/system/kit-https.service /etc/systemd/system/kit-https-set.service /etc/systemd/system/kit-https.timer; rm -rf /var/www/survival-kit/trust /run/kit-https
rm -rf /var/www/survival-kit/kit-admin/wiki; rm -f /var/www/survival-kit/wiki/user.html /var/www/survival-kit/wiki/user.md /usr/local/bin/kit-help
rm -f /etc/NetworkManager/dispatcher.d/50-kit-network /usr/local/sbin/kit-network /etc/systemd/system/kit-network.service /etc/polkit-1/rules.d/51-kit-network.rules
nft delete table inet kit_serve 2>/dev/null || true; rm -rf /run/kit-network      # Every network is served again
systemctl disable -q --now kit-mesh; [[ ! -e /etc/kit-mesh/hotspot-2ghz ]] || kit-hotspot 2ghz || true
[[ ! -e /etc/kit-mesh/wifi-radio ]] || kit-hotspot unshare || true
systemctl disable -q kit-hotspot-guard 2>/dev/null || true; rm -f /usr/local/sbin/kit-hotspot /etc/systemd/system/kit-hotspot@.service /etc/systemd/system/kit-hotspot-guard.service /etc/polkit-1/rules.d/50-kit-hotspot.rules
rm -f /etc/systemd/system/kit-mesh.service /etc/udev/rules.d/99-kit-mesh.rules
systemctl daemon-reload; udevadm control --reload; rm -rf /opt/kit-mesh/venv /opt/kit-mesh/static /opt/kit-mesh/kit-mesh.py /opt/kit-mesh/kit_bot.py /opt/kit-mesh/kit_alerts.py /opt/kit-mesh/kit_push.py /opt/kit-mesh/kit_bluetooth.py /opt/kit-mesh/kit_hotspot.py /opt/kit-mesh/kit_notify.py /opt/kit-mesh/kit_track.py /opt/kit-mesh/kit_flash.py /opt/kit-mesh/kit_apps.py /opt/kit-mesh/kit_core.py /opt/kit-mesh/kit_bridge.py /opt/kit-mesh/kit_network.py /opt/kit-mesh/kit_sdr.py /opt/kit-mesh/kit_relay.py /opt/kit-mesh/patch_sdr.py /opt/kit-mesh/bin /opt/kit-mesh/firmware /opt/kit-mesh/apps /opt/kit-mesh/desktop-user /opt/kit-mesh/backup
echo "REMOVED. Backup kept at $B"
