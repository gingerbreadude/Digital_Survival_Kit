#!/bin/bash
source "$(dirname -- "$0")/common.sh"
packages=(nginx apache2-utils avahi-daemon gpsd gpsd-tools chrony kiwix-tools rtl-sdr
          ffmpeg python3-flask python3-qrcode python3-waitress python3-numpy python3-venv
          python3-dev build-essential pkg-config librtlsdr-dev libusb-1.0-0-dev acl
          unzip curl wget ca-certificates zstd cmake git chromium dnsmasq-base iw)
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${packages[@]}"
[[ -x /opt/kit-clock/bin/python ]] || python3 -m venv /opt/kit-clock
/opt/kit-clock/bin/pip install 'timezonefinder==9.2.0' 'timezonefinder-data==4.2026.6'
[[ -x /opt/kit-video/bin/python ]] || python3 -m venv /opt/kit-video
/opt/kit-video/bin/pip install 'yt-dlp[default]' flask waitress curl-cffi
install -d -m 700 /var/lib/survival-kit-bootstrap
dpkg-query -W -f='${binary:Package}\t${Version}\n' > /var/lib/survival-kit-bootstrap/packages.tsv
/opt/kit-clock/bin/pip freeze > /var/lib/survival-kit-bootstrap/clock-requirements.txt
/opt/kit-video/bin/pip freeze > /var/lib/survival-kit-bootstrap/video-requirements.txt
# No unverified latest-release Deno download. Online YouTube functionality is optional
# and remains outside the initial offline-service validation.
