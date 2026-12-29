#!/bin/bash
# Installs the Messages service. Works offline once get-files.sh has run. Undo with: sudo bash uninstall.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
[[ -f /etc/nginx/sites-available/survival-kit ]] || { echo "Install the Survival Kit software first (software/bootstrap)."; exit 1; }
ls wheels/meshtastic-*.whl >/dev/null 2>&1 || { echo "Run this first, while online: bash get-files.sh"; exit 1; }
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
restore() { echo "FAILED: putting the website files back."; (cd "$S" && find . -type f -exec cp -a --parents {} / \;); nginx -t && systemctl reload nginx; systemctl restart kit-health survival-kit-radio; exit 1; }
id kit-mesh >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kit-mesh
install -d -m 755 /opt/kit-mesh/static
install -m 644 kit-mesh.py kit_bot.py kit_alerts.py kit_notify.py kit_push.py kit_bluetooth.py kit_hotspot.py /opt/kit-mesh/; install -m 644 static/* /opt/kit-mesh/static/
python3 -m venv --system-site-packages /opt/kit-mesh/venv
/opt/kit-mesh/venv/bin/pip -q install --no-index --find-links wheels meshtastic==2.7.11
chmod -R a+rX /opt/kit-mesh
D=${SUDO_USER:-root}; id -u "$D" > /opt/kit-mesh/desktop-user; chmod 644 /opt/kit-mesh/desktop-user
install -m 644 kit-mesh-notify.service /etc/systemd/user/; install -m 644 kit-mesh-notify.desktop /etc/xdg/autostart/
install -m 644 99-kit-mesh.rules /etc/udev/rules.d/; udevadm control --reload; udevadm trigger --subsystem-match=tty --action=change; udevadm settle
install -d -m 755 /etc/kit-mesh; install -m 755 kit-hotspot /usr/local/sbin/kit-hotspot      # Lets the service move the hotspot
install -m 644 kit-hotspot@.service kit-hotspot-guard.service /etc/systemd/system/; install -m 644 50-kit-hotspot.rules /etc/polkit-1/rules.d/
install -m 644 kit-mesh.service /etc/systemd/system/; systemctl daemon-reload; systemctl enable -q kit-mesh kit-hotspot-guard; systemctl restart kit-mesh
install -d -m 755 /etc/nginx/kit-tls /etc/kit-mesh; install -m 755 kit-cert /usr/local/sbin/kit-cert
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
python3 patch_site.py / || restore
nginx -t || restore
systemctl reload nginx; systemctl restart kit-health survival-kit-radio
R=/run/user/$(id -u "$D")      # Start the popups now if this person is signed in to the desktop
if [[ -S $R/wayland-0 ]]; then
  runuser -u "$D" -- env XDG_RUNTIME_DIR="$R" systemctl --user daemon-reload && runuser -u "$D" -- env XDG_RUNTIME_DIR="$R" systemctl --user restart kit-mesh-notify \
    && echo "Popups: running" || echo "Popups: could not start now; they start at the next desktop login"
else echo "Popups: start at the next desktop login"; fi
for i in $(seq 25); do curl -sf -m 3 http://127.0.0.1/mesh/status.json | grep -q '"connected":true' && break; sleep 1; done
echo "Messages: $(curl -s -m 3 http://127.0.0.1/mesh/status.json)"
for p in / /mesh/ /board/ /health/ /wiki/; do echo "$p $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1$p")"; done
echo "/manager/mesh/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/mesh/) (401 is right: it asks for your login)"
echo "Phone alerts: $(curl -s -m 3 http://127.0.0.1:8093/v1/health)"
echo INSTALLED
