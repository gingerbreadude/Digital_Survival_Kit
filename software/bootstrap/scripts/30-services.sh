#!/bin/bash
source "$(dirname -- "$0")/common.sh"
if [[ $KIT_ENABLE_GNSS == 1 ]]; then
    [[ -f /boot/firmware/overlays/uart0.dtbo ]] || die 'UART0 overlay unavailable.'
    for overlay in 'dtoverlay=uart0' 'dtoverlay=pps-gpio,gpiopin=18'; do
        grep -qxF "$overlay" /boot/firmware/config.txt || printf '\n[all]\n%s\n' "$overlay" >> /boot/firmware/config.txt
    done
fi
ln -sfn /etc/nginx/sites-available/survival-kit /etc/nginx/sites-enabled/survival-kit
if [[ -L /etc/nginx/sites-enabled/default && $(readlink /etc/nginx/sites-enabled/default) == /etc/nginx/sites-available/default ]]; then
    unlink /etc/nginx/sites-enabled/default
fi
nginx -t
systemctl daemon-reload
services=(nginx avahi-daemon chrony kit-clock kit-health kit-map-admin kiwix survival-kit-radio kit-board kit-video kit-downloads)
systemctl enable "${services[@]}"
systemctl restart "${services[@]}"
if [[ $KIT_ENABLE_GNSS == 1 ]]; then systemctl enable --now gpsd.socket kit-gps-position; fi
if [[ $KIT_ENABLE_FANS == 1 ]]; then systemctl enable --now pi-fan-control.service; fi
install -d -m 700 /var/lib/survival-kit-bootstrap
printf '%s\n' 'Core services configured; desktop/hotspot setup and hardware checks follow.'
