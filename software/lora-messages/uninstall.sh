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
[[ -z $D || ! -e /opt/kit-mesh/kit_home.py ]] || runuser -u "$D" -- env HOME="$(getent passwd "$D" | cut -d: -f6)" python3 -B /opt/kit-mesh/kit_home.py undo || true
rm -f /etc/systemd/user/kit-mesh-notify.service /etc/xdg/autostart/kit-mesh-notify.desktop
rm -f /etc/nginx/kit-site/login.conf; rm -rf /var/www/survival-kit/login
rm -f /etc/nginx/kit-site/bar.conf /etc/nginx/kit-site/secure.conf /etc/nginx/conf.d/kit-secure.conf /etc/nginx/conf.d/kit-bar.conf /etc/nginx/conf.d/kit-library-tls.conf; rm -rf /var/www/survival-kit/bar /var/www/survival-kit/library /var/www/survival-kit/wiki/{style.css,wiki.js} /var/www/survival-kit/reference/{downloads.js,reference.css} /var/www/survival-kit/kit-admin/{admin.js,archives.html,archives.js,network.html,network.js,https.html,https.js,connect.html,connect.js}
rm -f /etc/nginx/conf.d/kit-ntfy-tls.conf /etc/nginx/kit-site/theme.conf /etc/NetworkManager/dnsmasq-shared.d/kit-host.conf /usr/local/sbin/kit-cert
V=$(systemctl show -p WorkingDirectory --value survival-kit-radio 2>/dev/null); O=$(cat /opt/kit-mesh/radio-before 2>/dev/null || true)
if [[ -n $V && -n $O && -f $O/app.py ]]; then      # The radio page from before. Recordings and saved stations stay
  (cd radio && find . -type f) | while IFS= read -r f; do rm -f "$V/$f"; done; cp -a "$O/." "$V/"; [[ ! -f $B$V/app.py ]] || cp -a "$B$V/app.py" "$V/"; systemctl restart survival-kit-radio; fi
V=$V/serve.py; [[ ! -e $V.before-bar ]] || { mv "$V.before-bar" "$V"; systemctl restart survival-kit-radio; }
nginx -t && systemctl reload nginx; systemctl disable -q --now ntfy 2>/dev/null || true
H=/etc/survival-kit/hotspot-dns.conf; if [[ -f $H ]] && grep -q "^# The kit's HTTPS name$" $H; then sed -i "/^# The kit's HTTPS name$/,+1d" $H; systemctl try-restart kit-hotspot-dns || true; fi
systemctl disable -q --now kit-https.timer 2>/dev/null || true; rm -f /usr/local/sbin/kit-https /etc/systemd/system/kit-https.service /etc/systemd/system/kit-https-set.service /etc/systemd/system/kit-https.timer; rm -rf /var/www/survival-kit/secure /var/www/survival-kit/trust /run/kit-https
rm -rf /var/www/survival-kit/kit-admin/wiki; rm -f /var/www/survival-kit/wiki/user.html /var/www/survival-kit/wiki/user.md /usr/local/bin/kit-help
rm -f /etc/NetworkManager/dispatcher.d/50-kit-network /usr/local/sbin/kit-network /etc/systemd/system/kit-network.service /etc/polkit-1/rules.d/51-kit-network.rules
rm -rf /etc/systemd/system/kit-health.service.d/kit-power.conf
kit-pins give-back 2>/dev/null || true; systemctl disable -q --now kit-pins-start kit-battery 2>/dev/null || true
rm -f /usr/local/sbin/kit-pins /etc/systemd/system/{kit-fan,kit-battery,kit-pins,kit-pins-start}.service /opt/kit-mesh/{kit_pins,kit_look}.py /var/www/survival-kit/themes/{index.html,themes.css,themes.js} /var/www/survival-kit/wiki/hardware/{kit-open,battery-and-fuses,screen-controls,power-wiring,charging-port}.jpg /var/www/survival-kit/wiki/hardware/{gps,fan,battery,power-architecture,touch-controls}.svg /var/www/survival-kit/kit-admin/{pins.html,pins.js}      # GPS pins stay as they are now
[[ ! -x /usr/local/sbin/kit-time ]] || { kit-time auto; kit-time serve off; } >/dev/null 2>&1 || true
rm -f /usr/local/sbin/kit-time /etc/systemd/system/kit-time.service /etc/systemd/system/chrony.service.d/kit-time.conf /opt/kit-mesh/kit_time.py /var/www/survival-kit/clock/clock.css; rm -rf /var/lib/kit-time
kit-power off >/dev/null 2>&1 || true; systemctl disable -q kit-power-start 2>/dev/null || true
rm -f /usr/local/sbin/kit-power /etc/systemd/system/kit-power.service /etc/systemd/system/kit-power-start.service /etc/systemd/system/{kit-tv,kit-video,survival-kit-radio}.service.d/50-kit-power.conf /etc/nginx/kit-site/power.conf /opt/kit-mesh/kit_power.py /var/www/survival-kit/kit-admin/low.js; rm -rf /var/www/survival-kit/power /var/lib/kit-power; rmdir --ignore-fail-on-non-empty /etc/systemd/system/{kit-tv,kit-video,survival-kit-radio}.service.d 2>/dev/null || true
systemctl disable -q kit-care-start kit-care-recover 2>/dev/null || true; ! cmp -s kit-backup /usr/local/sbin/kit-backup || rm -f /usr/local/sbin/kit-backup; rm -f /usr/local/sbin/kit-care /etc/systemd/system/kit-care.service /etc/systemd/system/kit-care-start.service /etc/systemd/system/kit-care-recover.service /var/www/survival-kit/kit-admin/care.html /var/www/survival-kit/kit-admin/care.js      # Backups in /var/lib/kit-care are kept
systemctl disable -q --now kit-tv 2>/dev/null || true; rm -f /etc/systemd/system/kit-tv.service /opt/kit-mesh/kit_tv.py /opt/kit-mesh/kit_peers.py /var/www/survival-kit/kit-admin/linkset.html /var/www/survival-kit/kit-admin/linkset.js /var/www/survival-kit/kit-admin/tvset.html /var/www/survival-kit/kit-admin/tvset.js; rm -rf /var/www/survival-kit/tv /var/www/survival-kit/kits      # The channel lists in /var/lib/kit-tv are kept
rm -f /etc/systemd/system/kit-add-*.service /var/www/survival-kit/kit-admin/add.html /var/www/survival-kit/kit-admin/add.js; rm -rf /var/www/survival-kit/files /var/lib/kit-add      # Files in /srv/kit-files, and places on the map, are kept
nft delete table inet kit_serve 2>/dev/null || true; rm -rf /run/kit-network      # Every network is served again
systemctl disable -q --now kit-login 2>/dev/null || true; rm -f /etc/systemd/system/kit-login.service /etc/nginx/kit-admin.inc /etc/nginx/kit-admin-here.inc /etc/nginx/kit-login-who.inc /etc/nginx/kit-login-ask.inc
systemctl disable -q --now kit-mesh; [[ ! -e /etc/kit-mesh/hotspot-2ghz ]] || kit-hotspot 2ghz || true
[[ ! -e /etc/kit-mesh/wifi-radio ]] || kit-hotspot unshare || true
systemctl disable -q kit-hotspot-guard 2>/dev/null || true; rm -f /usr/local/sbin/kit-hotspot /etc/systemd/system/kit-hotspot@.service /etc/systemd/system/kit-hotspot-guard.service /etc/polkit-1/rules.d/50-kit-hotspot.rules
rm -f /etc/systemd/system/kit-mesh.service /etc/udev/rules.d/99-kit-mesh.rules
systemctl daemon-reload; udevadm control --reload; rm -rf /opt/kit-mesh/venv /opt/kit-mesh/static /opt/kit-mesh/kit-mesh.py /opt/kit-mesh/kit_bot.py /opt/kit-mesh/kit_audit.py /opt/kit-mesh/kit_keys.py /opt/kit-mesh/kit_care.py /opt/kit-mesh/kit_rescue.py /opt/kit-mesh/kit_drive.py /opt/kit-mesh/kit_add.py /opt/kit-mesh/kit_add_run.py /opt/kit-mesh/kit-update.json /opt/kit-mesh/source /opt/kit-mesh/kit_alerts.py /opt/kit-mesh/kit_push.py /opt/kit-mesh/kit_bluetooth.py /opt/kit-mesh/kit_hotspot.py /opt/kit-mesh/kit_notify.py /opt/kit-mesh/kit_track.py /opt/kit-mesh/kit_flash.py /opt/kit-mesh/kit_firmware.py /opt/kit-mesh/kit_apps.py /opt/kit-mesh/kit_core.py /opt/kit-mesh/kit_bridge.py /opt/kit-mesh/kit_network.py /opt/kit-mesh/kit_setup.py /opt/kit-mesh/kit_remote.py /opt/kit-mesh/kit_move.py /opt/kit-mesh/kit_seen.py /opt/kit-mesh/kit_screen.py /opt/kit-mesh/kit_home.py /opt/kit-mesh/kit_guard.py /opt/kit-mesh/kit_names.py /opt/kit-mesh/kit_login.py /opt/kit-mesh/kit_sdr.py /opt/kit-mesh/kit_relay.py /opt/kit-mesh/kit_survey.py /opt/kit-mesh/patch_sdr.py /opt/kit-mesh/bin /opt/kit-mesh/firmware /opt/kit-mesh/apps /opt/kit-mesh/desktop-user /opt/kit-mesh/backup
rmdir --ignore-fail-on-non-empty /var/www/survival-kit/{themes,wiki/hardware} /etc/nginx/{kit-site,kit-tls} 2>/dev/null || true      # Empty ones only
echo "REMOVED. Backup kept at $B"
