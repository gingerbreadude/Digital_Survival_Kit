#!/bin/bash
# Turns a Raspberry Pi with a fresh Raspberry Pi OS into a survival kit. No internet needed.
# Run:  sudo bash install.sh
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8
HERE=$(dirname "$(readlink -f "$0")"); cd "$HERE"
say() { printf '\n== %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
trap 'echo; echo "STOPPED at line $LINENO. What was done so far stays. Run it again to carry on. Details: /var/log/kit-new.log" >&2' ERR
[[ $EUID == 0 ]] || die "Run it with sudo:  sudo bash install.sh"
. ./kit.env      # KIT_USER, KIT_HOST, KIT_WIFI, KIT_MADE
(umask 077; touch /var/log/kit-new.log); exec > >(tee -a /var/log/kit-new.log) 2>&1

say "Checking this Pi"
. /etc/os-release
[[ ${VERSION_CODENAME:-} == trixie && $(dpkg --print-architecture) == arm64 ]] || die "This needs Raspberry Pi OS 13 (trixie), 64-bit. Write the system image from the folder 1-write-the-drive."
tr -d '\0' < /proc/device-tree/model 2>/dev/null | grep -q 'Raspberry Pi 5' || echo "Note: this is not a Raspberry Pi 5. The kit was only made for that one."
id "$KIT_USER" >/dev/null 2>&1 || die "This Pi has no user named $KIT_USER. The kit's programs need that name. Write the drive again and enter $KIT_USER as the user name at the first start, or add it now:  sudo adduser $KIT_USER && sudo usermod -aG sudo $KIT_USER"
[[ -e /var/lib/kit-new/started || ! -e /opt/kit-mesh/kit-mesh.py ]] || die "This Pi is already a kit. Nothing was changed."
[[ $(df --output=avail -B1 / | tail -1) -ge 6000000000 ]] || die "This needs 6 GB of free space."
echo "Checking the files. This takes a minute."
sha256sum --quiet -c SHA256SUMS || die "Some files are damaged. Copy the recovery folder again."
install -d -m 700 /var/lib/kit-new; touch /var/lib/kit-new/started
HOME_DIR=$(getent passwd "$KIT_USER" | cut -d: -f6); [[ $HOME_DIR == "/home/$KIT_USER" ]] || die "The home folder of $KIT_USER must be /home/$KIT_USER."

BACKUP=${KIT_BACKUP:-}; shopt -s nullglob
if [[ -z $BACKUP ]]; then for f in ../3-your-settings/survival-kit-critical-*.gpg; do BACKUP=$f; done; fi
if [[ -n $BACKUP ]]; then BACKUP=$(readlink -f "$BACKUP"); echo "Your settings will come from: $(basename "$BACKUP")"
else echo "No configuration backup found in 3-your-settings. The kit starts with fresh settings."; fi
if [[ ! -s /etc/nginx/.kiwix-users && ! -s /var/lib/kit-new/admin ]]; then
  if [[ -n $BACKUP ]]; then P=$(openssl rand -hex 16)      # Replaced by the one in the backup
  else
    echo "Choose the password for Kit Administration. The name is $KIT_USER."
    while :; do read -rsp "Password (10 or more characters): " P < /dev/tty; echo; read -rsp "Again: " Q < /dev/tty; echo
      [[ $P == "$Q" ]] || { echo "They are not the same."; continue; }; [[ ${#P} -ge 10 ]] && break; echo "That is too short."; done
  fi
  (umask 077; printf '%s:%s\n' "$KIT_USER" "$(openssl passwd -6 -stdin <<< "$P")" > /var/lib/kit-new/admin); unset P Q
fi

say "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get -y -q -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=/dev/null -o APT::Sandbox::User=root -o Dpkg::Options::=--force-confold install ./packages/*.deb < /dev/null

say "Putting the kit's programs in place"
for u in kit-map-admin kit-video; do id $u >/dev/null 2>&1 || useradd --system --user-group --no-create-home --shell /usr/sbin/nologin $u; done
id kit-board >/dev/null 2>&1 || useradd --system --no-create-home --gid www-data --shell /usr/sbin/nologin kit-board
id kit-mesh >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kit-mesh
tar --zstd -xf base.tar.zst -C / --no-same-owner --no-overwrite-dir
tar --zstd -xf kit.tar.zst -C "$HOME_DIR" --no-same-owner
R=$HOME_DIR/sdr-interface; install -d -m 700 "$R/data" "$R/recordings"
chown -R "$KIT_USER:" "$R" "$HOME_DIR/kit-mesh"; chmod 755 "$R"
install -d -m 755 -o kit-map-admin -g kit-map-admin /var/cache/kit-map-public /var/cache/kit-map-public/regions
install -d -m 755 -o kit-video -g kit-video /srv/kit-videos
install -d -m 755 /srv/kiwix/zim; install -d -m 755 -o "$KIT_USER" -g "$KIT_USER" /srv/kiwix/zim/managed /var/lib/kiwix-manager
[[ -s /etc/nginx/.kiwix-users ]] || install -m 640 -g www-data /var/lib/kit-new/admin /etc/nginx/.kiwix-users
usermod -aG dialout,plugdev "$KIT_USER"

say "Setting up the hotspot"
if ! nmcli -t -f NAME con show | grep -qxF "$KIT_WIFI"; then
  W=$({ tr -dc 'a-hjkmnp-z2-9' < /dev/urandom | head -c 12; } 2>/dev/null || true); (umask 077; printf 'Wi-Fi name: %s\nWi-Fi password: %s\n' "$KIT_WIFI" "$W" > /var/lib/kit-new/hotspot.txt)
  nmcli con add type wifi con-name "$KIT_WIFI" ifname wlan0 autoconnect yes ssid "$KIT_WIFI" 802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 802-11-wireless.ap-isolation yes \
    802-11-wireless-security.key-mgmt wpa-psk 802-11-wireless-security.proto rsn 802-11-wireless-security.pairwise ccmp 802-11-wireless-security.group ccmp 802-11-wireless-security.psk "$W" \
    ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled connection.autoconnect-priority 100 >/dev/null
fi

say "Starting the kit's services"
C=/boot/firmware/config.txt; if [[ -f $C ]]; then for l in dtoverlay=uart0 dtoverlay=pps-gpio,gpiopin=18; do grep -qxF "$l" $C || printf '\n[all]\n%s\n' "$l" >> $C; done; fi      # GPS, from the next start
ln -sfn /etc/nginx/sites-available/survival-kit /etc/nginx/sites-enabled/survival-kit; rm -f /etc/nginx/sites-enabled/default
for i in /etc/nginx/kit-admin.inc /etc/nginx/kit-admin-here.inc; do [[ -s $i ]] || printf 'auth_basic "Survival Kit Administration";\nauth_basic_user_file /etc/nginx/.kiwix-users;\n' > $i; done
grep -q survival-kit.home.arpa /etc/hosts || echo '127.0.0.1 survival-kit.home.arpa' >> /etc/hosts
if systemctl is-enabled -q NetworkManager; then for u in systemd-networkd-wait-online.service systemd-networkd.service systemd-networkd.socket; do systemctl disable -q --now $u 2>/dev/null || true; done; fi      # Not used, and it would hold back every start by two minutes
udevadm control --reload; systemctl daemon-reload; nginx -t
for s in nginx avahi-daemon chrony gpsd.socket kit-clock kit-health kit-map-admin kit-downloads kit-board kit-video kit-gps-position kiwix survival-kit-radio pi-fan-control; do
  systemctl enable -q "$s" || echo "$s: could not be set to start by itself"; [[ $s != chrony || -e /dev/gps-pps ]] || continue; systemctl restart "$s" || echo "$s: did not start yet"; done

say "Installing Messages and the kit's tools"
SUDO_USER=$KIT_USER bash "$HOME_DIR/kit-mesh/install.sh"

say "The kit's own screen"
if [[ -d /etc/lightdm ]]; then raspi-config nonint do_boot_behaviour B4 >/dev/null 2>&1 || true; sed -i "s/^#\?autologin-user=.*/autologin-user=$KIT_USER/" /etc/lightdm/lightdm.conf; fi
A=$HOME_DIR/.config/autostart; install -d -o "$KIT_USER" -g "$KIT_USER" "$HOME_DIR/.config" "$A" "$HOME_DIR/Desktop"
printf '[Desktop Entry]\nType=Application\nName=Survival Kit\nExec=/usr/bin/python3 /opt/kit-mesh/kit_home.py\nIcon=web-browser\nTerminal=false\n' | tee "$A/survival-kit.desktop" > "$HOME_DIR/Desktop/survival-kit.desktop"
chown "$KIT_USER:" "$A/survival-kit.desktop" "$HOME_DIR/Desktop/survival-kit.desktop"

if [[ -n $BACKUP ]]; then
  say "Putting your settings back"
  touch /var/lib/kit-care/new-kit      # Lets the restore also bring networks, the admin password and radio settings
  for try in 1 2 3; do echo "Type the password of your backup."; kit-care restore "$BACKUP" --yes < /dev/tty && { BACKUP=; break; }; done
  [[ -z $BACKUP ]] || echo "Your settings were NOT put back. The kit works, with fresh settings. Try again with:  sudo kit-care restore \"$BACKUP\""
fi
if [[ -f ../4-maps-videos-library/SHA256SUMS ]]; then
  say "Copying maps, videos and the library. This can take hours"
  kit-care content ../4-maps-videos-library || echo "Not everything was copied. Try again with:  sudo kit-care content \"$(readlink -f ../4-maps-videos-library)\""
fi
say "Checking"
BAD=0
for s in nginx kit-login kit-mesh kit-board kit-health kit-video kit-clock kit-map-admin kit-downloads kit-tv kiwix survival-kit-radio ntfy; do systemctl is-active -q $s || { echo "$s is not running"; BAD=1; }; done
for p in / /mesh/ /maps/ /health/ /board/ /radio/ /library/ /videos/ /tv/ /wiki/ /themes/ /files/; do c=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "http://127.0.0.1$p" || true); [[ $c == 200 ]] || { echo "Page $p answers $c"; BAD=1; }; done
c=$(curl -s -o /dev/null -m 10 -w '%{http_code}' http://127.0.0.1/manager/ || true); [[ $c == 401 ]] || { echo "Kit Administration is not asking for a sign-in ($c)"; BAD=1; }
if [[ $(hostname) != "$KIT_HOST" ]]; then raspi-config nonint do_hostname "$KIT_HOST" >/dev/null 2>&1 || hostnamectl set-hostname "$KIT_HOST" || true; fi
rm -rf /var/lib/kit-new/started /var/lib/kit-new/admin
[[ -e /dev/gps-pps ]] || echo "The clock service starts after the restart, together with the GPS."
[[ $BAD == 0 ]] && echo "All services run, and every page opens." || echo "Some parts are not running yet. A restart often fixes that."
[[ ! -f /var/lib/kit-new/hotspot.txt ]] || { echo; echo "The kit's Wi-Fi, unless your backup brought its own:"; cat /var/lib/kit-new/hotspot.txt; }
echo; echo "DONE. Restart the kit now:  sudo reboot"
