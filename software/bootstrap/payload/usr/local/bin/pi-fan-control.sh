#!/bin/bash
set -euo pipefail
# Confirmed enclosure relay: BCM17, active HIGH; separate from Pi cooler.
GPIO=17
TEMP_ON=60000
TEMP_OFF=50000
TEMP_FILE=/sys/class/thermal/thermal_zone0/temp
set_on() { pinctrl set "$GPIO" op dh; }
cleanup() { set_on || true; }
trap cleanup EXIT
trap 'exit 0' INT TERM
set_on
state=on
while true; do
    temperature=$(cat "$TEMP_FILE" 2>/dev/null) || temperature=
    if [[ ! $temperature =~ ^[0-9]{1,6}$ ]]; then
        set_on
        state=on
    elif (( temperature >= TEMP_ON )) && [[ $state == off ]]; then
        set_on
        state=on
        echo 'Enclosure fans ON: temperature threshold reached.'
    elif (( temperature <= TEMP_OFF )) && [[ $state == on ]]; then
        pinctrl set "$GPIO" op dl
        state=off
        echo 'Enclosure fans OFF: temperature below lower threshold.'
    fi
    sleep 5
done
