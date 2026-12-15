#!/bin/bash
source "$(dirname -- "$0")/common.sh"
nginx -t
services=(nginx avahi-daemon chrony kit-clock kit-health kit-map-admin kiwix survival-kit-radio kit-board kit-video kit-downloads)
if [[ $KIT_ENABLE_GNSS == 1 ]]; then services+=(gpsd.socket gpsd.service kit-gps-position); fi
if [[ $KIT_ENABLE_FANS == 1 ]]; then services+=(pi-fan-control); fi
if [[ $KIT_ENABLE_HOTSPOT == 1 ]]; then services+=(kit-hotspot kit-hotspot-dns); fi
for service in "${services[@]}"; do
    state=$(systemctl is-active "$service" || true)
    [[ $state == active ]] || die "$service is $state; expected active. Reboot first if hardware overlays were just enabled."
    printf 'active: %s\n' "$service"
done
for route in / /start/ /health/ /clock/ /maps/ /videos/ /board/; do
    curl --fail --silent --show-error --max-time 10 "http://127.0.0.1$route" -o /dev/null
done
[[ $(curl --silent -o /dev/null -w '%{http_code}' http://127.0.0.1/manager/) == 401 ]] || die 'Administrator route did not require authentication.'
echo 'Basic service checks passed. This is not a full reproducibility or hardware test.'
