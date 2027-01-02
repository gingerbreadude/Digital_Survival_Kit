#!/bin/bash
# Installs Messages and the kit's newer pages. Works offline once get-files.sh has run. Undo with: sudo bash uninstall.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
[[ -f /etc/nginx/sites-available/survival-kit ]] || { echo "Install the Survival Kit software first (software/bootstrap)."; exit 1; }
[[ -f READY ]] || { echo "Run this first, while online: bash get-files.sh"; exit 1; }
LOW=0; if command -v kit-power >/dev/null && kit-power is-on; then LOW=1; echo "Low power mode: off during the update"; kit-power off >/dev/null || true; fi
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
if ! dpkg-query -W -f '${Status}' fonts-noto-color-emoji 2>/dev/null | grep -q "ok installed"; then      # Emojis on the kit's own screen
  echo "Emojis on the kit's screen: getting the font from Debian (about 10 MB)"
  E=(timeout 240 apt-get -y -q -o DPkg::Lock::Timeout=60 -o Acquire::Retries=3)
  if "${E[@]}" install --no-install-recommends fonts-noto-color-emoji >/dev/null 2>&1 < /dev/null \
    || { "${E[@]}" update >/dev/null 2>&1 < /dev/null; "${E[@]}" install --no-install-recommends fonts-noto-color-emoji >/dev/null 2>&1 < /dev/null; }; then echo "Emojis on the kit's screen: on. Restart the kit, or close and reopen its browser, to see them"
  else echo "Emojis on the kit's screen: the font could not be downloaded. Run this again when the kit is online. Everything else is unaffected"; fi
fi
install -m 644 kit-mesh.py kit_audit.py kit_keys.py kit_bot.py kit_alerts.py kit_notify.py kit_push.py kit_bluetooth.py kit_hotspot.py kit_track.py kit_flash.py kit_firmware.py kit_apps.py kit_core.py kit_bridge.py kit_network.py kit_setup.py kit_remote.py kit_move.py kit_seen.py kit_screen.py kit_home.py kit_guard.py kit_names.py kit_login.py kit_care.py kit_rescue.py kit_drive.py kit_power.py kit_time.py kit_pins.py kit_look.py kit_add.py kit_add_run.py kit_tv.py kit_peers.py kit-update.json /opt/kit-mesh/; install -m 644 static/* /opt/kit-mesh/static/
if [[ -f /opt/kit-mesh/kit_sdr.py ]]; then      # "Listen with the SDR" is a separate add-on that edits these files: renew it and put its edits back
  E=../sdr-lora; K=$(mktemp -d /var/backups/kit-sdr-before-XXXXXX); cp -a /opt/kit-mesh/kit_sdr.py /opt/kit-mesh/kit_relay.py /opt/kit-mesh/kit_survey.py /opt/kit-mesh/patch_sdr.py "$K/" 2>/dev/null || true
  if [[ -f $E/patch_sdr.py ]] && python3 -B $E/patch_sdr.py --mesh /opt/kit-mesh >/dev/null; then
    install -m 644 $E/kit_sdr.py $E/kit_relay.py $E/kit_survey.py $E/patch_sdr.py /opt/kit-mesh/; echo "Listen with the SDR: kept and updated. Run its installer too for the LoRa waterfall"
  else echo "Listen with the SDR: off until you run its new installer (software/sdr-lora)."; fi
fi
rm -rf /opt/kit-mesh/firmware /opt/kit-mesh/apps; install -d -m 755 /opt/kit-mesh/firmware /opt/kit-mesh/apps      # Radio firmware and phone apps to hand out
install -m 644 firmware/* manifest.json /opt/kit-mesh/firmware/; install -m 644 apps/* apps.json /opt/kit-mesh/apps/; rm -f /opt/kit-mesh/static/ntfy.apk
python3 -m venv --system-site-packages /opt/kit-mesh/venv
/opt/kit-mesh/venv/bin/pip -q install --no-index --find-links wheels meshtastic==2.7.11 esptool==5.7.0 meshcore==2.3.25
chmod -R a+rX /opt/kit-mesh
case $PWD in /home/*|/root/*|/srv/*|/opt/*) pwd > /opt/kit-mesh/source;; esac      # Backups take this installer along
D=${SUDO_USER:-root}; id -u "$D" > /opt/kit-mesh/desktop-user; chmod 644 /opt/kit-mesh/desktop-user
[[ $D == root ]] || runuser -u "$D" -- env HOME="$(getent passwd "$D" | cut -d: -f6)" python3 -B /opt/kit-mesh/kit_home.py adopt || echo "Home page on this screen: its start could not be changed"
install -m 644 kit-mesh-notify.service /etc/systemd/user/; install -m 644 kit-mesh-notify.desktop /etc/xdg/autostart/
install -m 644 99-kit-mesh.rules /etc/udev/rules.d/; udevadm control --reload; udevadm trigger --subsystem-match=tty --action=change; udevadm settle
install -d -m 755 /etc/kit-mesh; install -m 755 kit-hotspot /usr/local/sbin/kit-hotspot      # Lets the service move the hotspot
install -m 644 kit-hotspot@.service kit-hotspot-guard.service /etc/systemd/system/; install -m 644 50-kit-hotspot.rules /etc/polkit-1/rules.d/
install -m 755 kit-network /usr/local/sbin/kit-network; install -d -m 700 /var/lib/kit-network      # Who can open the kit on each network
install -m 644 kit-network.service kit-https.service kit-https-set.service kit-https.timer /etc/systemd/system/; install -m 644 51-kit-network.rules /etc/polkit-1/rules.d/
if kit-network adopt; then install -m 755 50-kit-network /etc/NetworkManager/dispatcher.d/50-kit-network; echo "Networks: the ones the kit is on now stay served"; kit-network
else nft delete table inet kit_serve 2>/dev/null || true; echo "Networks: the choice could NOT be turned on. Every network is served, as before."; fi
[[ -e /usr/local/sbin/kit-backup ]] || install -m 755 kit-backup /usr/local/sbin/
install -m 755 kit-care /usr/local/sbin/; install -m 644 kit-care.service kit-care-start.service kit-care-recover.service /etc/systemd/system/; systemctl enable -q kit-care-start kit-care-recover      # Backups, updates and power
kit-care >/dev/null || echo "Backups and updates: could NOT be set up"
install -m 755 kit-power /usr/local/sbin/; install -m 644 kit-power.service kit-power-start.service /etc/systemd/system/; systemctl enable -q kit-power-start      # Low power mode
install -m 755 kit-time /usr/local/sbin/; install -m 644 kit-time.service /etc/systemd/system/; install -d /etc/systemd/system/chrony.service.d; install -m 644 kit-time-chrony.conf /etc/systemd/system/chrony.service.d/kit-time.conf      # Clock source, and time for other devices
systemctl daemon-reload; if [[ -e /var/lib/kit-time/state.json ]]; then kit-time apply; else kit-time serve on; fi && echo "Clock: $(kit-time | tr '\n' '.' | sed 's/\.$//; s/\./. /')" || echo "Clock: the choice of source could NOT be set up. The clock works as before."
install -m 755 kit-pins /usr/local/sbin/; install -m 644 kit-fan.service kit-battery.service kit-pins.service kit-pins-start.service /etc/systemd/system/; systemctl daemon-reload; systemctl enable -q kit-pins-start      # Fan and pins
getent group kit-add >/dev/null || groupadd --system kit-add      # Uploads: this service stores them, each owner adds its own kind
id kit-files >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kit-files
install -d -o kit-mesh -g kit-add -m 2750 /var/lib/kit-add /var/lib/kit-add/{video,maps,library,files}; install -d -o kit-files -g kit-files -m 755 /srv/kit-files
[[ -e /srv/kit-files/list.json ]] || { echo '[]' > /srv/kit-files/list.json; chown kit-files: /srv/kit-files/list.json; }
if id kit-map-admin >/dev/null 2>&1 && [[ -d /var/cache/kit-map-public ]]; then
  install -d -o kit-map-admin -g kit-map-admin -m 755 /var/cache/kit-map-public/shared
  [[ -e /var/cache/kit-map-public/shared/list.json ]] || { echo '[]' > /var/cache/kit-map-public/shared/list.json; chown kit-map-admin: /var/cache/kit-map-public/shared/list.json; }
fi
for k in video maps library files; do install -m 644 "kit-add-$k.service" /etc/systemd/system/; done
L=$(systemctl show -p User --value kiwix 2>/dev/null || true); sed -i "s/@LIBRARY@/${L:-root}/" /etc/systemd/system/kit-add-library.service
id kit-tv >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kit-tv      # TV
install -m 644 kit-tv.service /etc/systemd/system/; systemctl daemon-reload; systemctl enable -q kit-tv; systemctl restart kit-tv || echo "TV: could NOT start"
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
chown root:www-data /etc/nginx/.kiwix-users 2>/dev/null && chmod 640 /etc/nginx/.kiwix-users || true      # Only the web server and the sign-in read it
bash kit-login.sh prepare || restore
bash bar.sh || restore
python3 patch_site.py / || restore
python3 split_guide.py / || echo "Kit guide: NOT split into two. The whole guide stays open to everyone."
install -m 755 kit-help /usr/local/bin/
nginx -t || restore
kit-power start || echo "Low power mode: could NOT be set up"
install -d /etc/systemd/system/kit-health.service.d; printf '[Service]\nSupplementaryGroups=video\n' > /etc/systemd/system/kit-health.service.d/kit-power.conf      # So it may ask the board how much power it uses
systemctl daemon-reload; systemctl restart kit-health
kit-pins adopt || echo "Fan and pins: could NOT be set up"
kit-https check || echo "HTTPS: the check did NOT finish. The certificate was left as it was."
systemctl enable -q --now kit-https.timer; kit-https
systemctl reload nginx; systemctl restart kit-health kit-board; systemctl try-restart kit-gps-position
bash kit-login.sh use || true
bash kit-radio.sh
if [[ $LOW == 1 ]]; then kit-power on || true; fi
R=/run/user/$(id -u "$D")      # Start the popups now if this person is signed in to the desktop
if [[ -S $R/wayland-0 ]]; then
  runuser -u "$D" -- env XDG_RUNTIME_DIR="$R" systemctl --user daemon-reload && runuser -u "$D" -- env XDG_RUNTIME_DIR="$R" systemctl --user restart kit-mesh-notify \
    && echo "Popups: running" || echo "Popups: could not start now; they start at the next desktop login"
else echo "Popups: start at the next desktop login"; fi
for i in $(seq 25); do curl -sf -m 3 http://127.0.0.1/mesh/status.json | grep -q '"connected":true' && break; sleep 1; done
echo "Messages: $(curl -s -m 3 http://127.0.0.1/mesh/status.json)"
for p in / /mesh/ /mesh/radios/ /mesh/radios.json /mesh/survey/ /mesh/inbox.json /board/ /health/ /wiki/ /library/ /radio/ /bar/bar.js /bar/guard.js /bar/network.js; do echo "$p $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1$p")"; done
echo "/manager/archives/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/archives/) (401 is right here too)"
for p in /wiki/user.md /manager/wiki/ /manager/wiki/recovery.html /trust/ /trust/info.json; do echo "$p $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1$p")"; done
echo "/manager/care/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/care/) (401 is right here too)"
echo "/manager/pins/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/pins/) (401 is right here too)"
echo "/power/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/power/) state $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/power/state.json)"
echo "/files/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/files/) list $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/files/list.json) places $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/maps/shared/list.json)"
echo "/tv/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/tv/) service $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/tv/api/view), set up $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/tv/) (401 is right for set up)"
echo "/kits/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/kits/) list $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/mesh/kits.json), set up $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/kits/) (401 is right for set up)"
echo "/manager/add/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/add/) (401 is right here too)"
echo "/manager/https/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/https/) (401 is right here too)"
echo "/manager/connect/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/connect/) (401 is right here too)"
echo "/manager/network/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/network/) (401 is right here too)"
echo "/manager/mesh/ $(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1/manager/mesh/) (401 is right: it needs a sign-in)"
echo "Phone alerts: $(curl -s -m 3 http://127.0.0.1:8093/v1/health)"
echo INSTALLED
