#!/bin/bash
# Writes the state of the kit to a file once a minute, for the endurance plan. It only reads. Usage: bash kit-log.sh FILE [SECONDS] [HOW MANY]
out=${1:?Usage: bash kit-log.sh FILE [SECONDS] [HOW MANY]}; every=${2:-60}; most=${3:-0}; n=0
units="nginx kit-login kit-mesh kit-board kit-health kit-video kit-map-admin kiwix ntfy survival-kit-radio kit-gps-position"
[[ -s $out ]] || echo "time,uptime_s,cpu_c,throttled,load1,memory_used_mb,disk_used_mb,board_watts,battery_percent,clock,gps_age_s,radio_connected,radios_nearby,restarts,failed_units" > "$out"
while :; do
  state=$(curl -s -m 10 http://127.0.0.1/health/status.json | python3 -c '
import json, sys
try: d = json.load(sys.stdin)
except ValueError: d = {}
mesh, board, battery = d.get("mesh") or {}, d.get("board") or {}, d.get("battery")
age = d.get("fix_age")
print(board.get("watts", ""), battery.get("share", "") if isinstance(battery, dict) else "", d.get("clock", ""), "" if age is None else round(age, 1), mesh.get("connected", ""), mesh.get("nearby", ""), sep=",")')
  heat=$(awk '{printf "%.1f", $1 / 1000}' /sys/class/thermal/thermal_zone0/temp 2>/dev/null)
  slow=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)
  again=$(systemctl show -p NRestarts --value $units 2>/dev/null | awk '{s += $1} END {print s + 0}')
  bad=$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{printf "%s%s", (NR > 1 ? " " : ""), $1}')
  echo "$(date +%FT%T),$(cut -d. -f1 /proc/uptime),$heat,$slow,$(cut -d' ' -f1 /proc/loadavg),$(free -m | awk '/^Mem:/ {print $3}'),$(df -m --output=used / | tail -1 | tr -d ' '),$state,$again,$bad" >> "$out"
  n=$((n + 1)); [[ $most -gt 0 && $n -ge $most ]] && break
  sleep "$every"
done
