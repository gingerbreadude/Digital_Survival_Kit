#!/bin/bash
source "$(dirname -- "$0")/common.sh"
for user in kit-admin kit-map-admin kit-video; do
    getent passwd "$user" >/dev/null || useradd --system --create-home --shell /usr/sbin/nologin "$user"
done
[[ $(getent passwd kit-admin | cut -d: -f6) == /home/kit-admin ]] || die 'Reserved kit-admin service account has an unexpected home.'
getent passwd kit-board >/dev/null || useradd --system --no-create-home --gid www-data --shell /usr/sbin/nologin kit-board
usermod -aG dialout,plugdev kit-admin
install -d -o kit-video -g kit-video -m 755 /srv/kit-videos
install -d -o kit-map-admin -g kit-map-admin -m 755 /var/cache/kit-map-public
install -d -o kit-admin -g kit-admin -m 755 /var/lib/kiwix-manager /srv/kiwix/zim/managed
install -d -m 755 /usr/share/doc/survival-kit
install -m 644 THIRD_PARTY_NOTICES.txt /usr/share/doc/survival-kit/THIRD_PARTY_NOTICES.txt
while IFS= read -r -d '' notice; do
    install -D -m 644 -- "$notice" "/usr/share/doc/survival-kit/${notice}"
done < <(find LICENSES -type f -print0)
while IFS= read -r -d '' file; do
    case "$file" in
        payload/usr/local/bin/pi-fan-control.sh|payload/etc/systemd/system/pi-fan-control.service)
            [[ $KIT_ENABLE_FANS == 1 ]] || continue ;;
        payload/etc/default/gpsd|payload/etc/chrony/conf.d/*|payload/etc/udev/rules.d/72-kit-gps-pps.rules|payload/usr/local/sbin/kit-chrony-refclocks|payload/etc/systemd/system/chrony.service.d/20-kit-gnss.conf)
            [[ $KIT_ENABLE_GNSS == 1 ]] || continue ;;
    esac
    mode=644
    case "$file" in
        */pmtiles|*/usr/local/sbin/*|*/usr/local/bin/*) mode=755 ;;
    esac
    install -D -m "$mode" -- "$file" "/${file#payload/}"
done < <(find payload -type f -print0)
if [[ $KIT_ENABLE_GNSS == 0 ]]; then
    # The legacy map unit probes/configures GNSS before starting. Suppress that
    # automatic hardware action during the software-only test.
    install -d /etc/systemd/system/kit-map-admin.service.d
    printf '[Service]\nExecStartPre=\n' > /etc/systemd/system/kit-map-admin.service.d/test-no-gnss.conf
else
    rm -f -- /etc/systemd/system/kit-map-admin.service.d/test-no-gnss.conf
fi
radio=/home/kit-admin/sdr-interface
# Debian's 2.0.2 library does not recognize the Blog V4L hardware.
# Keep the compatible driver isolated; do not replace system libraries.
driver_commit=797f8143266d983c56d8f35d2d442527529dd8a5
driver_work=$(mktemp -d)
trap 'rm -rf -- "$driver_work"' EXIT
git -C "$driver_work" init -q
git -C "$driver_work" remote add origin https://github.com/osmocom/rtl-sdr.git
git -C "$driver_work" fetch --depth 1 origin "$driver_commit"
git -C "$driver_work" checkout --detach FETCH_HEAD
[[ $(git -C "$driver_work" rev-parse HEAD) == "$driver_commit" ]]
cmake -S "$driver_work" -B "$driver_work/build" -DCMAKE_INSTALL_PREFIX=/opt/survival-kit/rtl-sdr -DINSTALL_UDEV_RULES=OFF -DDETACH_KERNEL_DRIVER=ON
cmake --build "$driver_work/build" -j2
cmake --install "$driver_work/build"
install -d -m 755 /etc/systemd/system/survival-kit-radio.service.d
printf '[Service]\nEnvironment=LD_LIBRARY_PATH=/opt/survival-kit/rtl-sdr/lib\n' > /etc/systemd/system/survival-kit-radio.service.d/20-v4l-driver.conf
printf '%s\n' "$driver_commit" > /var/lib/survival-kit-bootstrap/rtl-sdr-commit.txt
install -d -m 755 "$radio/bin"
flags=$(pkg-config --cflags --libs librtlsdr libusb-1.0)
# Build from the supplied modified GPL source; no opaque receiver binary is used.
# pkg-config deliberately supplies a compiler argument list.
# shellcheck disable=SC2086
gcc -O2 -pthread -o "$radio/bin/rtl_fm_waterfall" "$radio/vendor/rtl-sdr/src/rtl_fm.c" "$radio/vendor/rtl-sdr/src/convenience/convenience.c" $flags -lm
chown -R kit-admin:kit-admin "$radio"
install -d -o kit-admin -g kit-admin -m 700 "$radio/data" "$radio/recordings"
if [[ ! -e "$radio/data/channels.json" ]]; then install -o kit-admin -g kit-admin -m 600 noaa-channels.json "$radio/data/channels.json"; fi
if [[ ! -s /etc/nginx/.kiwix-users ]]; then
    htpasswd -Bc /etc/nginx/.kiwix-users "$KIT_WEB_USER"
    chown root:www-data /etc/nginx/.kiwix-users
    chmod 640 /etc/nginx/.kiwix-users
fi
install -d -m 755 /etc/survival-kit
printf '%s\n' "$KIT_WEB_USER" > /etc/survival-kit/web-user
