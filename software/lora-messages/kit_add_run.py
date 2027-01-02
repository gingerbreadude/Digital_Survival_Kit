"""Checks one kind of uploaded file and adds it to the kit. Started as kit-add-<kind>.service.

Each kind runs under the account that owns that part of the kit, without network access, because it opens files from strangers.
The Messages service writes <id> (the file) and <id>.json (what was asked) to the inbox. The answer goes to the results folder."""
import csv
import hashlib
import html
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from xml.etree import ElementTree
import zipfile

KIND = sys.argv[1]
INBOX = Path(os.environ.get("KIT_ADD_INBOX", "/var/lib/kit-add")) / KIND
RESULTS = Path(os.environ.get("KIT_ADD_RESULTS", "/run/kit-add")) / KIND
VIDEOS = Path(os.environ.get("KIT_VIDEO_MEDIA", "/srv/kit-videos"))
VIDEO_DB = Path(os.environ.get("KIT_VIDEO_STATE", "/var/lib/kit-video")) / "library.sqlite3"
MAPS = Path(os.environ.get("KIT_MAPS", "/var/cache/kit-map-public"))
ZIMS = Path(os.environ.get("KIT_ZIMS", "/srv/kiwix/zim/managed"))
ZIM_CHOICE = Path(os.environ.get("KIT_ZIM_CHOICE", "/var/lib/kiwix-manager/selection.json"))
FILES = Path(os.environ.get("KIT_FILES", "/srv/kit-files"))
PMTILES = os.environ.get("KIT_PMTILES", "/usr/local/lib/kit-gps/pmtiles")
RESERVE = int(os.environ.get("KIT_ADD_RESERVE", 10_000_000_000))
IDS = re.compile(r"up-[0-9a-f]{16}")
POINTS = 60000                                                  # More than this makes phones struggle


class Refused(ValueError):
    """The person who uploaded it can read this."""


def write(path, data, mode=0o644):
    draft = path.with_name(path.name + ".new")
    draft.write_text(json.dumps(data, ensure_ascii=False))
    draft.chmod(mode)
    draft.replace(path)


def tell(key, state, said, percent=None):
    write(RESULTS / (key + ".json"), {"state": state, "said": said[:400], "percent": percent, "at": time.time()})


def room(folder, size):
    if shutil.disk_usage(folder).free < size + RESERVE:
        raise Refused("There is not enough free space on the kit. It always keeps 10 GB free.")


def fresh(folder, key):
    """An empty folder that nobody else sees yet."""
    temp = folder / (".adding-" + key)
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(mode=0o700)
    return temp


def publish(temp, final):
    for item in temp.iterdir():
        item.chmod(0o644)
    temp.chmod(0o755)
    shutil.rmtree(final, ignore_errors=True)
    temp.replace(final)


def copy(source, target, key, size, digest=None, skip=0):
    """Copies, and feeds a checksum on the way. The last `skip` bytes are not part of the checksum."""
    done, shown = 0, 0
    with source.open("rb") as old, target.open("wb") as new:
        while part := old.read(4 << 20):
            if digest:
                digest.update(part[:max(0, size - skip - done)])
            new.write(part)
            done += len(part)
            if time.monotonic() - shown > 1:
                shown = time.monotonic()
                tell(key, "working", "Copying and checking", int(done * 100 / size))
    if done != size:
        raise Refused("The file was cut off. Upload it again.")


# Videos

def add_video(key, source, asked):
    formats = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,ogg,flv,asf"      # Never playlists: those can point at other files on the kit
    guard = ["-protocol_whitelist", "file", "-format_whitelist", formats]
    probe = subprocess.run(["ffprobe", "-v", "error", *guard, "-show_streams", "-show_format", "-of", "json", "file:" + str(source)], capture_output=True, text=True, timeout=120)
    try:
        about = json.loads(probe.stdout)
        streams = about["streams"]
        picture = next(s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic"))
    except (ValueError, KeyError, StopIteration):
        raise Refused("The kit found no video in this file. It may be damaged, copy-protected, or another type.") from None
    sound = next((s for s in streams if s["codec_type"] == "audio"), None)
    length = float(about.get("format", {}).get("duration") or 0)
    size = source.stat().st_size
    room(VIDEOS, size)
    keep = picture["codec_name"] == "h264" and picture.get("pix_fmt") in ("yuv420p", "yuvj420p") and picture.get("field_order", "progressive") in ("progressive", "unknown")
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", *guard, "-i", "file:" + str(source), "-map", f"0:{picture['index']}"]
    if keep:
        command += ["-c:v", "copy"]
    else:
        clean = "" if picture.get("field_order", "progressive") in ("progressive", "unknown") else "yadif,"
        command += ["-vf", clean + "scale=w='trunc(iw*min(1,720/min(iw,ih))*max(1,sar)/2)*2':h='trunc(ih*min(1,720/min(iw,ih))/max(1e-6,min(1,sar))/2)*2',setsar=1,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-threads", "3"]
    if sound:
        command += ["-map", f"0:{sound['index']}", *(["-c:a", "copy"] if sound["codec_name"] == "aac" and sound.get("channels", 2) <= 2 else ["-c:a", "aac", "-b:a", "128k", "-ac", "2"])]
    temp = fresh(VIDEOS, key)
    try:      # Phone videos often carry the place they were filmed: that is left out
        command += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", "-progress", "pipe:1", str(temp / "video.mp4")]
        said = "Preparing the video" if keep else "Converting the video so every browser can play it"
        tell(key, "working", said, 0)
        with (temp / "log").open("w+") as errors:
            job = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True)
            shown = 0
            for line in job.stdout:
                if line.startswith("out_time_us=") and length and time.monotonic() - shown > 1 and line[12:].strip().isdigit():
                    shown = time.monotonic()
                    tell(key, "working", said, min(99, int(int(line[12:]) / 10000 / length)))
                    if shutil.disk_usage(VIDEOS).free < RESERVE:
                        job.kill()
                        raise Refused("There is not enough free space on the kit. It always keeps 10 GB free.")
            if job.wait():
                errors.seek(0)
                print(errors.read()[-1500:], file=sys.stderr)
                raise Refused("This video could not be converted. The file may be damaged.")
        (temp / "log").unlink()
        made = (temp / "video.mp4").stat().st_size
        check = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(temp / "video.mp4")], capture_output=True, text=True, timeout=120).stdout.strip()
        if length and (not check or float(check) < length * .9 - 1):
            raise Refused("Part of this video is damaged, so the kit did not add it.")
        write(temp / "about.json", {"title": asked["title"], "topic": asked.get("topic", "")})      # For linked kits
        publish(temp, VIDEOS / key)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    db = sqlite3.connect(VIDEO_DB, timeout=30)
    with db:
        db.execute("INSERT OR REPLACE INTO videos VALUES(?,?,?,?,?,?,?)", (key, asked["title"], "Added by an admin", "", "", time.time(), made))
        if asked.get("topic"):
            db.execute("INSERT OR REPLACE INTO topics VALUES(?,?)", (key, asked["topic"]))
    db.close()
    return "The video is in the library."


# Maps

def pmtiles(*command, timeout=7200):
    return subprocess.run([PMTILES, *command], capture_output=True, text=True, timeout=timeout)


def add_area(key, source, asked):
    size = source.stat().st_size
    room(MAPS, size * 2)
    regions = MAPS / "regions"
    final = hashlib.sha256(key.encode()).hexdigest()[:32]       # The map pages expect this shape
    temp = fresh(regions, final)
    os.environ["TMPDIR"] = str(temp)                            # Not in memory: maps can be many gigabytes
    try:
        target = temp / "map.pmtiles"
        with source.open("rb") as stream:
            start = stream.read(16)
        if start.startswith(b"SQLite format 3"):
            (temp / "in.mbtiles").symlink_to(source)
            tell(key, "working", "Converting the map")
            made = pmtiles("convert", "--tmpdir", str(temp), str(temp / "in.mbtiles"), str(target))
            (temp / "in.mbtiles").unlink()
            if made.returncode:
                print(made.stderr[-1500:], file=sys.stderr)
                raise Refused("This MBTiles map could not be converted. It may be damaged.")
        elif start.startswith(b"PMTiles\x03"):
            copy(source, target, key, size)
        else:
            raise Refused("This is not a PMTiles (version 3) or MBTiles map.")
        tell(key, "working", "Checking the map")
        if pmtiles("verify", str(target)).returncode:
            if pmtiles("cluster", str(target)).returncode or pmtiles("verify", str(target)).returncode:
                raise Refused("This map did not pass its check. It may be damaged.")
        try:
            about = json.loads(pmtiles("show", "--header-json", str(target)).stdout)
            more = json.loads(pmtiles("show", "--metadata", str(target)).stdout or "{}")
            box = [round(float(v), 5) for v in about["bounds"]]
            kind = about["tile_type"].lower()
        except (ValueError, KeyError, TypeError):
            raise Refused("The kit could not read what is in this map.") from None
        if len(box) != 4 or not (-180 <= box[0] < box[2] <= 180 and -90 <= box[1] < box[3] <= 90):
            raise Refused("This map does not say which area it covers.")
        if kind not in ("mvt", "png", "jpg", "jpeg", "webp", "avif"):
            raise Refused("The kit cannot show this type of map tiles.")
        layers = [str(v.get("id"))[:60] for v in more.get("vector_layers") or [] if isinstance(v, dict)][:60]
        own = kind == "mvt" and {"roads", "water", "places"} <= set(layers)      # Drawn like the kit's own maps
        entry = {"name": asked["title"], "bbox": box, "build": "added " + time.strftime("%Y-%m-%d"), "terrain": False, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "topos": [], "upload": True}
        if not own:
            entry["overlay"] = {"type": "vector" if kind == "mvt" else "raster", "layers": layers, "min": int(about.get("minzoom", 0)), "max": int(about.get("maxzoom", 22))}
        credit = re.sub(r"<[^>]*>", "", str(more.get("attribution") or ""))[:200]
        write(temp / "region.json", {**entry, "attribution": html.unescape(credit)})
        for item in temp.iterdir():
            if item.name not in ("map.pmtiles", "region.json"):
                shutil.rmtree(item) if item.is_dir() else item.unlink()
        with catalog() as areas:
            publish(temp, regions / final)
            areas.publish_catalog()
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return "The map area is ready. Choose it at the top of the Maps page."


class catalog:
    """The map manager's own list of areas, with its own lock."""
    def __enter__(self):
        sys.path.insert(0, str(Path(PMTILES).parent))
        os.environ["KIT_JOB_CHILD"] = "1"
        import kit_regions
        self.lock = kit_regions.catalog_lock()
        self.lock.__enter__()
        return kit_regions

    def __exit__(self, *problem):
        return self.lock.__exit__(*problem)


def text(value, most):
    """Plain words from whatever a file calls a name or description."""
    value = html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", value).split())[:most]


def place(lon, lat):
    lon, lat = float(lon), float(lat)
    if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
        raise Refused("This file has positions that are not latitude and longitude (WGS 84).")
    return [round(lon, 6), round(lat, 6)]


def shape(kind, points, name="", note=""):
    return {"type": "Feature", "properties": {"name": text(name, 120), "note": text(note, 600)}, "geometry": {"type": kind, "coordinates": points}}


def tree(data):
    if re.search(rb"<!(DOCTYPE|ENTITY)", data[:200000].replace(b"\0", b""), re.I):
        raise Refused("This file uses an XML feature the kit does not allow.")
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise Refused("This file is damaged, or is not what its name says.") from None
    for item in root.iter():
        item.tag = str(item.tag).rsplit("}", 1)[-1]
    return root


def from_gpx(data):
    root = tree(data)
    if root.tag != "gpx":
        raise Refused("This is not a GPX file.")
    point = lambda p: place(p.get("lon"), p.get("lat"))
    for p in root.findall("wpt"):
        yield shape("Point", point(p), p.findtext("name"), p.findtext("desc") or p.findtext("cmt"))
    for way in [*root.findall("rte"), *root.findall("trk")]:
        for part in [way.findall("rtept")] if way.tag == "rte" else [s.findall("trkpt") for s in way.findall("trkseg")]:
            if len(part) > 1:
                yield shape("LineString", [point(p) for p in part], way.findtext("name"), way.findtext("desc"))


def from_kml(data):
    root = tree(data)
    if root.tag != "kml":
        raise Refused("This is not a KML file.")
    row = lambda said: [place(*p.split(",")[:2]) for p in (said or "").split()]
    for mark in root.iter("Placemark"):
        name, note = mark.findtext("name"), mark.findtext("description")
        for item in mark.iter():
            if item.tag == "Point" and row(item.findtext("coordinates")):
                yield shape("Point", row(item.findtext("coordinates"))[0], name, note)
            elif item.tag == "LineString" and len(row(item.findtext("coordinates"))) > 1:
                yield shape("LineString", row(item.findtext("coordinates")), name, note)
            elif item.tag == "Track" and len(item.findall("coord")) > 1:
                yield shape("LineString", [place(*c.text.split()[:2]) for c in item.findall("coord")], name, note)
            elif item.tag == "Polygon":
                rings = [row(r.findtext(".//coordinates")) for r in [*item.findall("outerBoundaryIs"), *item.findall("innerBoundaryIs")]]
                if rings and len(rings[0]) > 3:
                    yield shape("Polygon", [r for r in rings if len(r) > 3], name, note)


def from_kmz(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            inside = sorted((i for i in pack.infolist() if i.filename.lower().endswith(".kml")), key=lambda i: (i.filename.lower() != "doc.kml", i.filename))
            if not inside:
                raise Refused("There is no KML inside this KMZ file.")
            with pack.open(inside[0]) as stream:
                inner = stream.read((60 << 20) + 1)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
        raise Refused("This KMZ file is damaged or locked.") from None
    if len(inner) > 60 << 20:
        raise Refused("This KMZ file is too large.")
    return from_kml(inner)


def from_geojson(data):
    try:
        root = json.loads(data)
        kind = root["type"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise Refused("This is not a GeoJSON file.") from None
    deep = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}

    def walk(points, level):
        if level == 0:
            return place(points[0], points[1])
        return [walk(p, level - 1) for p in points]

    def shapes(g, name, note):
        if g and g["type"] == "GeometryCollection":
            for part in g["geometries"]:
                yield from shapes(part, name, note)
        elif g and g["type"] in deep:
            points, level = walk(g["coordinates"], deep[g["type"]]), g["type"].removeprefix("Multi")
            for part in points if g["type"].startswith("Multi") else [points]:
                yield shape(level, part, name, note)
    try:
        for item in root["features"] if kind == "FeatureCollection" else [root]:
            own = item.get("properties") or {} if item["type"] == "Feature" else {}
            low = {str(k).lower(): v for k, v in own.items() if isinstance(v, (str, int, float))}
            yield from shapes(item["geometry"] if item["type"] == "Feature" else item, low.get("name") or low.get("title") or low.get("label"), low.get("description") or low.get("desc") or low.get("note") or low.get("notes"))
    except (KeyError, TypeError, IndexError, AttributeError):
        raise Refused("This GeoJSON file is damaged.") from None


def from_csv(data):
    said = data.decode("utf-8-sig", "replace")
    first = said.split("\n", 1)[0]
    rows = csv.reader(io.StringIO(said), delimiter=max(",;\t", key=first.count))
    head = [h.strip().lower() for h in next(rows, [])]
    find = lambda *names: next((head.index(n) for n in names if n in head), None)
    lat, lon = find("lat", "latitude", "y"), find("lon", "lng", "long", "longitude", "x")
    name, note = find("name", "title", "label", "waypoint"), find("description", "desc", "note", "notes", "comment")
    if lat is None or lon is None:
        raise Refused("The first line of a CSV file must name its columns, with one called lat and one called lon.")
    for row in rows:
        if any(c.strip() for c in row):
            cell = lambda i: row[i].strip() if i is not None and i < len(row) else ""
            yield shape("Point", place(cell(lon), cell(lat)), cell(name), cell(note))


def add_places(key, source, asked):
    size = source.stat().st_size
    if size > 40 << 20:
        raise Refused("Files with places and routes can be up to 40 MB.")
    room(MAPS, size * 3)
    data, ending = source.read_bytes(), asked["ending"]
    reader = {".gpx": from_gpx, ".kml": from_kml, ".kmz": from_kmz, ".geojson": from_geojson, ".json": from_geojson, ".csv": from_csv}[ending]
    found, count, box = [], 0, [180.0, 90.0, -180.0, -90.0]

    def spots(points):
        if isinstance(points[0], float):
            yield points
        else:
            for part in points:
                yield from spots(part)
    try:
        for item in reader(data):
            for lon, lat in spots(item["geometry"]["coordinates"]):
                count += 1
                box = [min(box[0], lon), min(box[1], lat), max(box[2], lon), max(box[3], lat)]
            if count > POINTS:
                raise Refused(f"This file has more than {POINTS} positions, too many for phones to draw. Split it into smaller files.")
            found.append(item)
    except Refused:
        raise
    except (TypeError, ValueError, IndexError, AttributeError):
        raise Refused("A position in this file could not be read.") from None
    if not found:
        raise Refused("The kit found no places or routes in this file.")
    shared = MAPS / "shared"
    shared.mkdir(mode=0o755, exist_ok=True)
    temp = fresh(shared, key)
    try:
        write(temp / "places.geojson", {"type": "FeatureCollection", "features": found})
        shutil.copyfile(source, temp / ("original" + ending))
        kinds = [f["geometry"]["type"] for f in found]
        write(temp / "about.json", {"id": key, "name": asked["title"], "added": time.time(), "bbox": box, "places": kinds.count("Point"), "routes": kinds.count("LineString"), "areas": kinds.count("Polygon"), "file": "original" + ending})
        publish(temp, shared / key)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    listing(shared, "about.json")
    return "It is on the Maps page, under Shared places and routes."


def listing(folder, name):
    """One list of what is there, for the pages."""
    rows = []
    for item in folder.glob("up-*/" + name):
        try:
            rows.append(json.loads(item.read_text()))
        except (OSError, ValueError):
            pass
    write(folder / "list.json", sorted(rows, key=lambda r: -r["added"]))


# Library archives

def add_library(key, source, asked):
    size = source.stat().st_size
    with source.open("rb") as stream:
        head = stream.read(80)
        if len(head) < 80 or head[:4] != b"ZIM\x04":
            raise Refused("This is not a ZIM file.")
        ends = int.from_bytes(head[72:80], "little")
        if ends != size - 16:
            raise Refused("This ZIM file is not complete. Files that come in parts (.zimaa, .zimab) must be joined first.")
        stream.seek(ends)
        wanted = stream.read(16)
    name = re.sub(r"[^A-Za-z0-9_.+-]", "_", asked["name"])
    name = (name if re.match(r"[A-Za-z0-9]", name) else "a" + name)[:-4][:150] + ".zim"
    if (ZIMS / name).exists() or (ZIMS.parent / name).exists():
        raise Refused("The library already has a file with this name.")
    room(ZIMS, size)
    temp = ZIMS / (".adding-" + key)
    digest = hashlib.md5(usedforsecurity=False)                 # The checksum the format itself carries, against damage
    try:
        copy(source, temp, key, size, digest, 16)
        if digest.digest() != wanted:
            raise Refused("This ZIM file is damaged: its checksum does not match.")
        temp.chmod(0o644)
        temp.replace(ZIMS / name)
    finally:
        temp.unlink(missing_ok=True)
    return "The archive is saved. Choose it under “Choose the library archive” to show it to everyone."


# Other files

def add_files(key, source, asked):
    size, ending = source.stat().st_size, asked["ending"]
    with source.open("rb") as stream:
        start = stream.read(1024)
    if ending == ".pdf" and b"%PDF-" not in start or ending in (".epub", ".odt", ".ods", ".odp", ".docx", ".xlsx", ".pptx", ".zip") and start[:2] != b"PK":
        raise Refused("This file is damaged, or is not what its name says.")
    room(FILES, size)
    temp = fresh(FILES, key)
    name = re.sub(r"[^\w.+() -]", "_", asked["name"], flags=re.A)[-120:].lstrip(". ") or "file" + ending
    try:
        copy(source, temp / name, key, size)
        write(temp / "about.json", {"id": key, "name": asked["title"], "file": name, "size": size, "topic": asked.get("topic", ""), "added": time.time(), **({"user": True} if asked.get("user") is True else {})})
        publish(temp, FILES / key)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    listing(FILES, "about.json")
    return "It is on the Files page."


def remove(asked):
    """Takes away something that was uploaded. Never the kit's own maps or archives."""
    target = asked["target"]
    if KIND == "library":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,155}\.zim", target) or not (ZIMS / target).is_file():
            raise Refused("That archive is not there any more.")
        try:
            chosen = json.loads(ZIM_CHOICE.read_text()).get("filename")
        except (OSError, ValueError):
            chosen = None
        if chosen == target:
            raise Refused("People see this archive now. Choose another one first.")
        (ZIMS / target).unlink()
    elif KIND == "maps" and re.fullmatch(r"[0-9a-f]{32}", target):
        folder = MAPS / "regions" / target
        try:
            uploaded = json.loads((folder / "region.json").read_text()).get("upload")
        except (OSError, ValueError):
            uploaded = False
        if not uploaded:
            raise Refused("Only uploaded areas can be removed here.")
        with catalog() as areas:
            now = areas.catalog()
            shutil.rmtree(folder)
            areas.atomic(areas.ROOT / "catalog.json", {"regions": [r for r in now["regions"] if r["id"] != target], "active": None if now["active"] == target else now["active"]})
    elif KIND in ("maps", "files") and IDS.fullmatch(target):
        folder = MAPS / "shared" if KIND == "maps" else FILES
        shutil.rmtree(folder / target, ignore_errors=True)
        listing(folder, "about.json")
    else:
        raise Refused("That is not there any more.")
    return "Removed."


def handle(key, asked):
    if asked.get("action") == "remove":
        return remove(asked)
    source = INBOX / key
    if wanted := asked.get("sha256"):
        tell(key, "working", "Checking the checksum")
        with source.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != wanted:
                raise Refused("The checksum does not match. The file is not the one you expected, so it was not added.")
    if KIND == "maps":
        return (add_area if asked["ending"] in (".pmtiles", ".mbtiles") else add_places)(key, source, asked)
    return {"video": add_video, "library": add_library, "files": add_files}[KIND](key, source, asked)


def leftovers():
    """What a stopped run left behind."""
    for path in RESULTS.glob("up-*.json"):
        if not (INBOX / path.name).exists():
            path.unlink(missing_ok=True)
    for folder in {"video": [VIDEOS], "maps": [MAPS / "regions", MAPS / "shared"], "library": [ZIMS], "files": [FILES]}[KIND]:
        for item in folder.glob(".adding-*"):
            shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)


def main():
    os.umask(0o022)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    RESULTS.mkdir(parents=True, exist_ok=True)
    leftovers()
    while True:
        waiting = sorted((p for p in INBOX.glob("up-*.json") if IDS.fullmatch(p.stem)), key=lambda p: p.stat().st_mtime)
        for path in waiting:
            try:
                before = json.loads((RESULTS / path.name).read_text())["state"]
            except (OSError, ValueError, KeyError):
                before = None
            if before not in ("done", "failed"):
                break
        else:
            return
        key = path.stem
        try:
            asked = json.loads(path.read_text())
            tell(key, "working", "Checking the file")
            tell(key, "done", handle(key, asked))
        except Refused as error:
            tell(key, "failed", str(error))
        except FileNotFoundError:
            if path.exists():
                tell(key, "failed", "The kit could not find the uploaded file.")
        except Exception as error:
            print(type(error).__name__, error, file=sys.stderr)
            tell(key, "failed", "The kit could not add this file.")


if __name__ == "__main__":
    main()
