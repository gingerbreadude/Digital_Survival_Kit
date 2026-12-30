#!/bin/bash
# Installs Messages and the new layout. Works offline once get-files.sh has run. Undo with: sudo bash uninstall.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
[[ -f /etc/nginx/sites-available/survival-kit ]] || { echo "Install the Survival Kit software first (software/bootstrap)."; exit 1; }
[[ -f READY ]] || { echo "Run this first, while online: bash get-files.sh"; exit 1; }
if [[ ! -e /opt/kit-mesh/backup ]]; then
  B=/var/backups/kit-mesh-$(date +%Y%m%d-%H%M%S)
  install -d -m 700 "$B"
  python3 patch_site.py / --list | while IFS= read -r f; do install -d "$B/$(dirname "$f")"; cp -a "/$f" "$B/$f"; done
  install -d -m 755 /opt/kit-mesh; echo "$B" > /opt/kit-mesh/backup
fi
B=$(cat /opt/kit-mesh/backup); echo "Backup: $B"
S=$(mktemp -d /var/backups/kit-mesh-before-update-XXXXXX)      # The site exactly as it was before this run
while IFS= read -r f; do
  install -d "$S/$(dirname "$f")" "$B/$(dirname "$f")"; cp -a "/$f" "$S/$f"; [[ -e $B/$f ]] || cp -a "/$f" "$B/$f"
done < <(python3 patch_site.py / --list)
restore() { echo "FAILED: putting the website files back."; (cd "$S" && find . -type f -exec cp -a --parents {} / \;); rm -f /etc/nginx/kit-site/bar.conf /etc/nginx/conf.d/kit-bar.conf /etc/nginx/conf.d/kit-library-tls.conf; nginx -t && systemctl reload nginx; systemctl restart kit-health kit-board survival-kit-radio; exit 1; }
id kit-mesh >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kit-mesh
install -d -m 755 /opt/kit-mesh/static
install -m 644 kit-mesh.py kit_bot.py kit_alerts.py kit_notify.py kit_push.py kit_bluetooth.py kit_hotspot.py kit_track.py kit_flash.py kit_apps.py kit_core.py kit_bridge.py kit_network.py /opt/kit-mesh/; install -m 644 static/* /opt/kit-mesh/static/
if [[ -f /opt/kit-mesh/kit_sdr.py ]]; then      # "Listen with the SDR" is a separate update that edits these files: put its edits back
  E=/opt/kit-mesh/patch_sdr.py      # The version that is installed
  [[ -f /opt/kit-mesh/kit_relay.py ]] && python3 -B "$E" --mesh /opt/kit-mesh >/dev/null && echo "Listen with the SDR: kept" || echo "Listen with the SDR: could NOT be kept. Run its installer again."
fi
rm -rf /opt/kit-mesh/firmware /opt/kit-mesh/apps; install -d -m 755 /opt/kit-mesh/firmware /opt/kit-mesh/apps      # Radio firmware and phone apps to hand out
install -m 644 firmware/* manifest.json /opt/kit-mesh/firmware/; install -m 644 apps/* apps.json /opt/kit-mesh/apps/; rm -f /opt/kit-mesh/static/ntfy.apk
python3 -m venv --system-site-packages /opt/kit-mesh/venv
/opt/kit-mesh/venv/bin/pip -q install --no-index --find-links wheels meshtastic==2.7.11 esptool==5.7.0 meshcore==2.3.25
chmod -R a+rX /opt/kit-mesh
D=${SUDO_USER:-root}; id -u "$D" > /opt/kit-mesh/desktop-user; chmod 644 /opt/kit-mesh/desktop-user
install -m 644 kit-mesh-notify.service /etc/systemd/user/; install -m 644 kit-mesh-notify.desktop /etc/xdg/autostart/
install -m 644 99-kit-mesh.rules /etc/udev/rules.d/; udevadm control --reload; udevadm trigger --subsystem-match=tty --action=change; udevadm settle
install -d -m 755 /etc/kit-mesh; install -m 755 kit-hotspot /usr/local/sbin/kit-hotspot      # Lets the service move the hotspot
install -m 644 kit-hotspot@.service kit-hotspot-guard.service /etc/systemd/system/; install -m 644 50-kit-hotspot.rules /etc/polkit-1/rules.d/
install -m 755 kit-network /usr/local/sbin/kit-network; install -d -m 700 /var/lib/kit-network      # Who can open the kit on each network
install -m 644 kit-network.service kit-https.service kit-https-set.service kit-https.timer /etc/systemd/system/; install -m 644 51-kit-network.rules /etc/polkit-1/rules.d/
if kit-network adopt; then install -m 755 50-kit-network /etc/NetworkManager/dispatcher.d/50-kit-network; echo "Networks: the ones the kit is on now stay served"; kit-network
else nft delete table inet kit_serve 2>/dev/null || true; echo "Networks: the choice could NOT be turned on. Every network is served, as before."; fi
install -m 644 kit-mesh.service /etc/systemd/system/; systemctl daemon-reload; systemctl enable -q kit-mesh kit-hotspot-guard; systemctl restart kit-mesh
install -d -m 755 /etc/nginx/kit-tls /etc/nginx/kit-site /etc/kit-mesh; install -m 755 kit-cert kit-https /usr/local/sbin/
if [[ -f pkgs/ntfy.deb ]]; then                                  # Phone alerts
  [[ $(dpkg-query -W -f '${Version}' ntfy 2>/dev/null) == "$(dpkg-deb -f pkgs/ntfy.deb Version)" ]] || dpkg --force-confold -i pkgs/ntfy.deb >/dev/null
  install -m 644 ntfy-server.yml /etc/ntfy/server.yml; install -d -o ntfy -g ntfy -m 700 /var/lib/ntfy
  systemctl enable -q ntfy; systemctl restart ntfy
  if [[ ! -e /var/lib/kit-mesh/ntfy.json ]]; then
    for i in $(seq 20); do [[ -e /var/lib/ntfy/user.db ]] && break; sleep .5; done
    NP=$(openssl rand -hex 24)
    NTFY_PASSWORD="$NP" runuser -u ntfy -- ntfy user add --role=admin --ignore-exists kitmesh >/dev/null 2>&1
    NTFY_PASSWORD="$NP" runuser -u ntfy -- ntfy user change-pass kitmesh >/dev/null 2>&1
    (umask 077; printf '{"url":"http://127.0.0.1:8093/","user":"kitmesh","password":"%s"}\n' "$NP" > /var/lib/kit-mesh/ntfy.json); chown kit-mesh: /var/lib/kit-mesh/ntfy.json
  fi
fi
bash bar.sh || restore
python3 patch_site.py / || restore
python3 split_guide.py / || echo "Kit guide: NOT split into two. The whole guide stays open to everyone."
install -m 755 kit-help /usr/local/bin/
nginx -t || restore
kit-https check || echo "HTTPS: the check did NOT finish. The certificate was left as it was."
systemctl enable -q --now kit-https.timer; kit-https
systemctl reload nginx; systemctl restart kit-health kit-board survival-kit-radio
R=/run/user/$(id -u "$D")      # Start the popups now if this person is signed in to the desktop
if [[ -S $R/wayland-0 ]]; then
  runuser -u "$D" -- env XDG_RUNTIME_DIR="$R" systemctl --user daemon-reload && runuser -u "$D" -- env XDG_RUNTIME_DIR="$R" systemctl --user restart kit-mesh-notify \
    && echo "Popups: running" || echo "Popups: could not start now; they start at the next desktop login"
else echo "Popups: start at the next desktop login"; fi
for i in $(seq 25); do curl -sf -m 3 http://127.0.0.1/mesh/status.json | grep -q '"connected":true' && break; sleep 1; done
echo "Messages: $(curl -s -m 3 http://127.0.0.1/mesh/status.json)"
for p in / /mesh/ /mesh/inbox.json /board/ /health/ /wiki/ /library/ /radio/ /bar/bar.js /bar/guard.js /bar/network.js; do echo "$p $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1$p")"; done
echo "/manager/archives/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/archives/) (401 is right here too)"
for p in /wiki/user.md /manager/wiki/ /manager/wiki/recovery.html /trust/ /trust/info.json; do echo "$p $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1$p")"; done
echo "/manager/https/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/https/) (401 is right here too)"
echo "/manager/connect/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/connect/) (401 is right here too)"
echo "/manager/network/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/network/) (401 is right here too)"
echo "/manager/mesh/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/mesh/) (401 is right: it asks for your login)"
echo "Phone alerts: $(curl -s -m 3 http://127.0.0.1:8093/v1/health)"
echo INSTALLED
