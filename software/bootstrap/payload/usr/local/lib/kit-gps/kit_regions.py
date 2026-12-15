"""Regional offline map and USGS topo jobs, shared with the existing map manager."""
from datetime import datetime, timedelta, timezone
import html
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import threading
import uuid
import fcntl
from contextlib import contextmanager
import kit_job_context as context
from kit_job_queue import queue_for
from urllib.parse import urlencode, urlparse

ROOT = Path("/var/cache/kit-map-public/regions")
ROOT.mkdir(exist_ok=True, mode=0o755)
guard = threading.Lock()
job = {"state": "Idle", "detail": "Choose an area on the map."}
TOOL = "/usr/local/lib/kit-gps/pmtiles"


@contextmanager
def catalog_lock():
    with guard, (ROOT / ".catalog.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def atomic(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data))
    temporary.chmod(0o644)
    os.replace(temporary, path)


def catalog():
    entries = []
    for file in ROOT.glob("*/region.json"):
        if len(file.parent.name) != 32 or any(c not in "0123456789abcdef" for c in file.parent.name):
            continue
        try:
            data = json.loads(file.read_text())
            data["id"] = file.parent.name
            entries.append(data)
        except (OSError, ValueError):
            continue
    try:
        active = json.loads((ROOT / "catalog.json").read_text()).get("active")
    except (OSError, ValueError):
        active = None
    return {"regions": sorted(entries, key=lambda item: item["created"], reverse=True), "active": active}


def publish_catalog(active=None):
    data = catalog()
    if active is not None:
        data["active"] = active
    atomic(ROOT / "catalog.json", data)


if not (ROOT / "catalog.json").exists():
    publish_catalog()


def bounds(values):
    if not isinstance(values, list) or len(values) != 4 or not all(
        isinstance(v, (int, float)) and math.isfinite(v) for v in values
    ):
        raise ValueError("Choose a valid map rectangle.")
    west, south, east, north = values
    if not (-180 <= west < east <= 180 and -85 <= south < north <= 85):
        raise ValueError("Choose an area inside the map that does not cross the date line.")
    if east - west > 12 or north - south > 12:
        raise ValueError("Zoom in. Detailed local downloads support areas up to 12 degrees across.")
    return values


def fetch(url):
    return subprocess.check_output(
        ["/usr/bin/curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
         "--max-time", "40", "--max-filesize", "25000000", url], timeout=45
    )


def topo_catalog(box):
    query = urlencode({"datasets": "US Topo", "bbox": ",".join(map(str, bounds(box))), "max": 500})
    data = json.loads(fetch("https://tnmaccess.nationalmap.gov/api/v1/products?" + query))
    if data.get("total", 0) > 500:
        raise ValueError("Too many topo sheets cover this area. Zoom in and search again.")
    latest = {}
    for item in data.get("items", []):
        url = item.get("downloadURL", "")
        host = urlparse(url)
        title = item.get("title", "")
        if host.scheme != "https" or not (
            host.hostname and (host.hostname.endswith(".usgs.gov") or host.hostname == "prd-tnm.s3.amazonaws.com")
        ) or not host.path.endswith(".pdf") or not title:
            continue
        date = item.get("dateCreated") or item.get("lastUpdated") or ""
        if title not in latest or date > latest[title]["date"]:
            latest[title] = {"title": title, "date": date, "url": url,
                             "key": item.get("sourceId") or url}
    return sorted(latest.values(), key=lambda item: item["title"])


def set_job(**values):
    with guard:
        job.update(values)
    if values.get("detail"):
        context.report(values["detail"])


def extract(url, box, destination, zoom):
    if destination.exists():
        verified = subprocess.run([TOOL, "verify", str(destination)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        if verified:
            return
        destination.unlink()
    command = [TOOL, "extract", url, str(destination),
               "--bbox=" + ",".join(map(str, box)), "--maxzoom=" + str(zoom)]
    context.run(command, paths=[destination], detail="Extracting map data; completed stages are retained.",
                check=True, timeout=7200, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([TOOL, "verify", str(destination)], check=True, timeout=180)
    destination.chmod(0o644)


def create_region(data):
    key = os.environ.get("KIT_JOB_ID") or uuid.uuid4().hex
    temp = ROOT / (".pending-" + key)
    result = {"state": "Failed", "detail": "The area could not be downloaded."}
    try:
        if (ROOT / key / "region.json").exists():
            result = {"state": "Ready", "detail": data["name"] + " is already installed.", "region": key}
            return
        temp.mkdir(mode=0o700, exist_ok=True)
        box = bounds(data["bbox"])
        if shutil.disk_usage(ROOT).free < 10_000_000_000:
            raise ValueError("At least 10 GB free is required before downloading an area.")
        stamp = context.remember("build")
        for age in range(0 if stamp else 8):
            candidate = (datetime.now(timezone.utc).date() - timedelta(days=age)).strftime("%Y%m%d")
            probe = subprocess.run(["curl", "-fsSI", "--max-time", "10",
                                    "https://build.protomaps.com/" + candidate + ".pmtiles"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if probe.returncode == 0:
                stamp = candidate
                break
        if stamp is None:
            raise ValueError("No recent basemap build could be reached.")
        context.remember("build", stamp)
        set_job(detail="Downloading detailed streets, trails, and places…")
        extract("https://build.protomaps.com/" + stamp + ".pmtiles", box, temp / "map.pmtiles", 15)
        if data.get("terrain"):
            set_job(detail="Downloading terrain shading…")
            extract("https://download.mapterhorn.com/planet.pmtiles", box, temp / "terrain.pmtiles", 12)
        atomic(temp / "region.json", {
            "name": data["name"], "bbox": box, "build": stamp, "terrain": bool(data.get("terrain")),
            "created": datetime.now(timezone.utc).isoformat(), "topos": []
        })
        temp.chmod(0o755)
        with catalog_lock():
            os.replace(temp, ROOT / key)
            publish_catalog(key if data.get("activate") else None)
        result = {"state": "Ready", "detail": data["name"] + " is installed.", "region": key}
    except Exception as error:
        result = {"state": "Failed", "detail": str(error)}
    finally:
        if temp.exists() and not context.ROOT:
            shutil.rmtree(temp)
        set_job(**result)


def download_topos(data):
    temp = ROOT / (".topo-" + (os.environ.get("KIT_JOB_ID") or uuid.uuid4().hex))
    result = {"state": "Failed", "detail": "Topo download failed."}
    try:
        folder = region_folder(data["id"])
        metadata = json.loads((folder / "region.json").read_text())
        wanted = set(data["sheets"])
        sheets = [item for item in topo_catalog(metadata["bbox"]) if item["key"] in wanted]
        if len(sheets) != len(wanted) or not 1 <= len(sheets) <= 40:
            raise ValueError("Select between 1 and 40 current topo sheets, then try again.")
        if shutil.disk_usage(ROOT).free < len(sheets) * 100_000_000 + 2_000_000_000:
            raise ValueError("Not enough free space for these topo sheets.")
        temp.mkdir(mode=0o700, exist_ok=True)
        records = []
        import hashlib
        for index, sheet in enumerate(sheets, 1):
            set_job(detail=f"Downloading topo sheet {index} of {len(sheets)}…")
            name = hashlib.sha256(sheet["url"].encode()).hexdigest()[:24] + ".pdf"
            output = temp / name
            if not output.exists() and (folder / name).exists():
                os.link(folder / name, output)
            if not output.exists():
                partial = output.with_suffix(".part")
                context.run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                             "--retry", "3", "--max-time", "180", "--max-filesize", "100000000",
                             "--continue-at", "-", "-o", str(partial), sheet["url"]],
                            paths=[partial], detail=f"Downloading topo sheet {index} of {len(sheets)}",
                            check=True, timeout=600)
                os.replace(partial, output)
            with output.open("rb") as stream:
                if stream.read(5) != b"%PDF-":
                    output.unlink(missing_ok=True)
                    raise ValueError("The topo provider did not return a PDF.")
            output.chmod(0o644)
            records.append({"title": sheet["title"], "date": sheet["date"], "file": name})
        with catalog_lock():
            for output in temp.glob("*.pdf"):
                os.replace(output, folder / output.name)
            metadata = json.loads((folder / "region.json").read_text())
            existing = {item["file"]: item for item in metadata.get("topos", [])}
            existing.update({item["file"]: item for item in records})
            metadata["topos"] = list(existing.values())
            links = "".join('<li><a href="' + item["file"] + '">' + html.escape(item["title"]) +
                            '</a> · ' + html.escape(item["date"][:10]) + '</li>' for item in metadata["topos"])
            (temp / "topo.html").write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Topo sheets</title><link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/home-button.css"><main class="shell"><a class="kit-home-button" href="/">Kit Home</a> <a href="/maps/">Back to maps</a><h1>' + html.escape(metadata["name"]) + ' topo sheets</h1><p>USGS printable maps saved on the kit.</p><ul>' + links + '</ul></main></html>')
            (temp / "topo.html").chmod(0o644)
            os.replace(temp / "topo.html", folder / "topo.html")
            atomic(folder / "region.json", metadata)
            publish_catalog()
        result = {"state": "Ready", "detail": f"Saved {len(sheets)} topo sheets."}
    except Exception as error:
        result = {"state": "Failed", "detail": str(error)}
    finally:
        if temp.exists() and not context.ROOT:
            shutil.rmtree(temp)
        set_job(**result)


def region_folder(key):
    if not isinstance(key, str) or len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Choose an installed local area.")
    folder = ROOT / key
    if not (folder / "region.json").is_file():
        raise ValueError("That local area is unavailable.")
    return folder


def handle(handler):
    path = handler.path
    if not path.startswith("/regions"):
        return False
    try:
        if handler.command == "GET" and path == "/regions":
            with guard:
                data = {**catalog(), "job": queue_for("maps").latest({"region", "topos"}), "free": shutil.disk_usage(ROOT).free}
            handler.reply(json.dumps(data), "application/json")
            return True
        if handler.command != "POST" or handler.headers.get("X-Kit-Map-Update") != "1":
            handler.send_error(403)
            return True
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= 20000:
            raise ValueError("Invalid request size.")
        data = json.loads(handler.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("Invalid request.")
        if path == "/regions/topos":
            folder = region_folder(data.get("id"))
            metadata = json.loads((folder / "region.json").read_text())
            sheets = topo_catalog(metadata["bbox"])
            handler.reply(json.dumps({"sheets": sheets}), "application/json")
        elif path == "/regions/active":
            if data.get("id") is not None:
                region_folder(data.get("id"))
            with catalog_lock():
                current = catalog()
                current["active"] = data.get("id")
                atomic(ROOT / "catalog.json", current)
            handler.reply("Default local area updated.", "text/plain")
        elif path in ("/regions/create", "/regions/download-topos"):
            if path.endswith("create"):
                bounds(data.get("bbox"))
                name = data.get("name", "")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                    raise ValueError("Give the area a name up to 60 characters.")
                data["name"] = name.strip()
                for field in ("terrain", "activate"):
                    if not isinstance(data.get(field), bool):
                        raise ValueError("Choose the area options.")
                task = create_region
            else:
                region_folder(data.get("id"))
                sheets = data.get("sheets")
                if not isinstance(sheets, list) or not 1 <= len(sheets) <= 40 or not all(isinstance(s, str) for s in sheets):
                    raise ValueError("Choose up to 40 topo sheets.")
                task = download_topos
            kind = "region" if task == create_region else "topos"
            title = data["name"] if kind == "region" else "Topo sheets · " + json.loads((region_folder(data["id"]) / "region.json").read_text())["name"]
            queue_for("maps").enqueue(kind, data, title)
            handler.reply("Download queued. View progress in Downloads.", "text/plain", 202)
        else:
            handler.send_error(404)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        handler.reply(str(error), "text/plain", 400)
    return True

