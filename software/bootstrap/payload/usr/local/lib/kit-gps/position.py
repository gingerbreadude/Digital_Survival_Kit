import json
import math
import os
import socket
import tempfile
import time
from pathlib import Path

directory = Path("/run/kit-gps")
destination = directory / "position.json"


def publish(fix):
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
        json.dump(fix, output, allow_nan=False)
        os.fchmod(output.fileno(), 0o644)
    os.replace(output.name, destination)


def number(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


publish({})
fix, satellites = {}, []
fix_at = sky_at = 0
last_nmea_request = time.monotonic() - 25
visible, used = {}, {}
talkers = {"GP": 0, "GA": 2, "GB": 3, "BD": 3, "GQ": 5, "GL": 6, "GI": 7}
systems = {1: 0, 2: 6, 3: 2, 4: 3, 5: 5, 6: 7}
try:
    with socket.create_connection(("127.0.0.1", 2947), timeout=8) as connection:
        connection.sendall(b'?WATCH={"enable":true,"json":true,"raw":1};\n')
        with connection.makefile() as stream:
            for line in stream:
                now = time.monotonic()
                if line.startswith("$"):
                    fields = line.split("*", 1)[0].split(",")
                    talker, kind = fields[0][1:3], fields[0][3:]
                    gnss = talkers.get(talker)
                    if kind == "GSV" and gnss is not None and len(fields) > 3 and fields[3].isdigit():
                        visible[gnss] = (int(fields[3]), now)
                    elif kind == "GSA" and len(fields) >= 18:
                        system = fields[18] if len(fields) > 18 else ""
                        gnss = systems.get(int(system), gnss) if system.isdigit() else gnss
                        if gnss is not None:
                            used[gnss] = (sum(bool(svid) for svid in fields[3:15]), now)
                    continue
                if not line.startswith("{"):
                    continue
                report = json.loads(line)
                if report.get("class") == "TPV" and not satellites and now - last_nmea_request > 30:
                    connection.sendall(b'?DEVICE={"path":"/dev/ttyAMA0","native":0};\n')
                    last_nmea_request = now
                if report.get("class") == "TPV":
                    lat, lon = report.get("lat"), report.get("lon")
                    if report.get("mode", 0) >= 2 and number(lat) and number(lon):
                        fix = {"lat": lat, "lon": lon, "mode": report.get("mode")}
                        for field in ("altMSL", "epx", "epy"):
                            if number(report.get(field)):
                                fix[field] = report[field]
                        if isinstance(report.get("time"), str):
                            fix["time"] = report["time"]
                    else:
                        fix = {}
                    fix_at = now
                elif report.get("class") == "SKY" and "satellites" in report:
                    by_id = {}
                    for sat in report.get("satellites", []):
                        key = (sat.get("gnssid"), sat.get("svid", sat.get("PRN")))
                        if key not in by_id or sat.get("used"):
                            by_id[key] = {field: sat.get(field) for field in ("gnssid", "svid", "PRN", "ss", "az", "el")}
                            by_id[key]["used"] = bool(sat.get("used"))
                    satellites = list(by_id.values())
                    sky_at = now
                else:
                    continue
                current = dict(fix) if now - fix_at < 8 else {}
                current["satellites"] = satellites if now - sky_at < 15 else []
                current["constellations"] = [
                    {"gnssid": gnss, "visible": count, "used": used[gnss][0]
                     if gnss in used and now - used[gnss][1] < 15 else None}
                    for gnss, (count, seen_at) in visible.items() if now - seen_at < 15
                ]
                publish(current)
finally:
    publish({})

