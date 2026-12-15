import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from urllib.request import urlopen

web = Path("/var/www/survival-kit")
runtime = Path("/run/kit-health")


def json_file(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def stat_value(path, field):
    try:
        return getattr(path.stat(), field)
    except OSError:
        return None


def map_date(name):
    return stat_value(Path("/var/cache/kit-map-public") / name, "st_mtime") or stat_value(
        web / "maps" / name, "st_mtime"
    )


def summarize():
    now = time.time()
    fix = runtime.parent / "kit-gps/position.json"
    gps = json_file(fix)
    updated = stat_value(fix, "st_mtime")
    age = max(0, now - updated) if updated and gps.get("lat") is not None else None
    clock = json_file(runtime.parent / "kit-clock/status.json")
    selected = next((s["name"] for s in clock.get("sources", []) if s["state"] == "*"), None)
    if clock.get("leap") != "Normal" or abs(now - clock.get("time", 0) / 1000) > 15:
        selected = None
    try:
        with urlopen("http://127.0.0.1:8092/api/status", timeout=2) as response:
            radio = not json.load(response).get("error")
    except (OSError, ValueError):
        radio = False
    try:
        with urlopen("http://127.0.0.1:8081/", timeout=2) as response:
            from html import unescape
            import re
            match = re.search(r"Currently serving: <strong>([^<]+)", response.read(65536).decode())
            library = unescape(match[1]) if match else None
    except (OSError, ValueError):
        library = None
    disk = shutil.disk_usage(web)
    managed = Path("/srv/kiwix/zim/managed")
    areas = json_file(Path("/var/cache/kit-map-public/regions/catalog.json"))
    regions = areas.get("regions", [])
    selected_area = next((r for r in regions if r["id"] == areas.get("active")), None)
    if selected_area is None and gps.get("lat") is not None:
        matches = [r for r in regions if r["bbox"][0] <= gps["lon"] <= r["bbox"][2] and r["bbox"][1] <= gps["lat"] <= r["bbox"][3]]
        selected_area = min(matches, key=lambda r: (r["bbox"][2]-r["bbox"][0])*(r["bbox"][3]-r["bbox"][1]), default=None)

    return {
        "sample": now, "fix_age": age, "clock": selected, "radio": radio,
        "free": disk.free, "total": disk.total, "local_area": selected_area["name"] if selected_area else None, "area_count": len(regions),
        "world": map_date("world.pmtiles"),
        "library": library,
        "library_download": max((stat_value(p, "st_mtime") or 0 for p in managed.glob("*.zim")), default=0),
    }


while True:
    with tempfile.NamedTemporaryFile("w", dir=runtime, delete=False) as output:
        json.dump(summarize(), output)
        os.fchmod(output.fileno(), 0o644)
    os.replace(output.name, runtime / "status.json")
    time.sleep(3)

