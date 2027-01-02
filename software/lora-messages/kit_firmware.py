"""Radio firmware the kit holds: what it came with, and newer versions downloaded while it has internet.

A download counts only if GitHub's published SHA-256 matches, it is made for the Heltec V4's chip, and its parts fit the radio's memory."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from threading import Lock, Thread
import time
from urllib.request import Request, urlopen
import zipfile

log = logging.getLogger("kit-mesh.firmware")
FILES = Path(os.environ.get("KIT_FLASH_FILES", Path(__file__).with_name("firmware")))
SITE = "https://api.github.com/repos/"
MAKERS = {"meshtastic": ("Meshtastic", "meshtastic/firmware"), "meshcore": ("MeshCore", "meshcore-dev/MeshCore")}
CORE = {"meshcore_usb": ("companion", "companion_radio_usb", True), "meshcore": ("companion", "companion_radio_ble", False), "meshcore_repeater": ("repeater", "repeater", True)}
LARGEST, SPARE, SIZE = 1024 ** 3, 2 * 1024 ** 3, 16 * 1024 * 1024
APP = 0x10000                                          # Where a radio's program starts
S3 = 9                                                 # Espressif's number for the ESP32-S3
KEEP = 3                                               # Downloaded versions for each maker


def open_(address):
    return urlopen(Request(address, headers={"User-Agent": "survival-kit", "Accept": "*/*"}), timeout=30)


def digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def layout(image):
    """{name: (offset, size)} from the memory table inside a complete image."""
    found = {}
    for at in range(0x8000, 0x8C00, 32):
        if image[at:at + 2] != b"\xaa\x50":
            break
        kind, sub, offset, size = struct.unpack_from("<BBII", image, at + 2)
        found[{(0, 0x10): "app0", (0, 0x11): "app1", (1, 0x82): "spiffs"}.get((kind, sub), f"{kind}-{sub}")] = offset, size
    return found


def program(data):
    """True for a program for this chip."""
    return len(data) > 4096 and data[0] == 0xE9 and struct.unpack_from("<H", data, 12)[0] == S3


def whole(path):
    """The memory table of a complete image, after checking that it can start on this board."""
    data = Path(path).read_bytes()
    table = layout(data)
    if not program(data) or table.get("app0", (0,))[0] != APP or not program(data[APP:]) or len(data) - APP > table["app0"][1] or any(sum(p) > SIZE for p in table.values()):
        raise ValueError("The new firmware does not fit this radio, so the kit did not keep it.")
    return table


class Firmware:
    def __init__(self, state, setting, set_setting):
        self.folder, self.setting, self.set_setting = Path(state) / "firmware", setting, set_setting
        self.lock, self.job = Lock(), None
        self.folder.mkdir(mode=0o700, exist_ok=True)
        try:
            self.bundled = json.loads((FILES / "manifest.json").read_text())
        except (OSError, ValueError):
            self.bundled = {}

    # What the kit holds ----------------------------------------------------------
    def added(self):
        found = []
        for path in self.folder.glob("*/manifest.json"):
            try:
                found.append({**json.loads(path.read_text()), "id": path.parent.name})
            except (OSError, ValueError):
                log.warning("Unreadable firmware record: %s", path.parent.name)
        return sorted(found, key=lambda f: f["at"], reverse=True)

    def chosen(self, maker):
        wanted = json.loads(self.setting("firmware", "{}")).get(maker, "")
        return next((f for f in self.added() if f["id"] == wanted and f["maker"] == maker), None)

    def files(self):
        """{kind: {"version", board: [[offset, file, SHA-256], ...]}}, with the versions the admin chose."""
        found = dict(self.bundled)
        for maker in MAKERS:
            pick = self.chosen(maker)
            for kind, entry in (pick["kinds"] if pick else {}).items():
                found[kind] = {**entry, "folder": str(self.folder / pick["id"])}
        return found

    def own(self, maker):
        return {k: v["version"] for k, v in self.bundled.items() if k.startswith(maker)}

    def summary(self):
        makers = []
        for maker, (name, _) in MAKERS.items():
            own, pick = self.own(maker), self.chosen(maker)
            if own:
                makers.append({"maker": maker, "name": name, "use": pick["id"] if pick else "",
                               "versions": [{"id": "", "version": max(own.values())}] + [{"id": f["id"], "version": f["version"]} for f in self.added() if f["maker"] == maker]})
        return {"makers": makers, "job": self.job}

    # Operator's choices ------------------------------------------------------------
    def choose(self, maker, pick):
        if maker not in MAKERS or pick and not any(f["id"] == pick and f["maker"] == maker for f in self.added()):
            raise ValueError("That version is gone.")
        self.set_setting("firmware", json.dumps({**json.loads(self.setting("firmware", "{}")), maker: pick}))

    def delete(self, pick):
        found = next((f for f in self.added() if f["id"] == pick), None)
        if found is None:
            raise ValueError("That version is gone.")
        if json.loads(self.setting("firmware", "{}")).get(found["maker"]) == pick:
            self.choose(found["maker"], "")
        shutil.rmtree(self.folder / found["id"])

    def dismiss(self):
        with self.lock:
            if self.job and self.job["state"] != "working":
                self.job = None

    def get_latest(self, maker):
        if maker not in MAKERS:
            raise ValueError("Choose Meshtastic or MeshCore.")
        with self.lock:
            if self.job and self.job["state"] == "working":
                raise ValueError("The kit is already getting firmware.")
            self.job = {"name": MAKERS[maker][0], "state": "working", "percent": None, "note": ""}

        def run():
            try:
                self.job = {**self.job, "state": "done", "note": self.fetch(maker), "percent": None}
            except Exception as error:
                log.warning("Getting firmware failed: %s: %s", type(error).__name__, error)
                self.job = {**self.job, "state": "failed", "percent": None,
                            "note": str(error) if type(error) is ValueError else "The kit could not download it. Check that the kit has internet."}
        Thread(target=run, daemon=True).start()

    # Getting the newest --------------------------------------------------------------
    def fetch(self, maker):
        name, repo = MAKERS[maker]
        with tempfile.TemporaryDirectory(dir=self.folder) as work:
            work = Path(work)
            kinds = (self.meshtastic if maker == "meshtastic" else self.meshcore)(repo, work)
            versions = {k: v["version"] for k, v in kinds.items()}
            if not kinds:
                return f"{name} {max(self.own(maker).values())} is already the newest."
            version = max(versions.values())
            pick = f"{maker}-{version}"
            if any(f["id"] == pick for f in self.added()):
                self.choose(maker, pick)
                return f"{name} {version} is already the newest."
            (work / "manifest.json").write_text(json.dumps({"maker": maker, "version": version, "at": time.time(), "kinds": kinds}))
            keep = {f for kind in kinds.values() for board in ("v4", "r8") for _, f, _ in kind[board]} | {"manifest.json"}
            for path in work.iterdir():
                if path.name not in keep:
                    path.unlink()
            ready = self.folder / (".new-" + pick)
            shutil.rmtree(ready, ignore_errors=True)
            shutil.copytree(work, ready)
            shutil.rmtree(self.folder / pick, ignore_errors=True)
            ready.rename(self.folder / pick)
        self.choose(maker, pick)
        for old in [f for f in self.added() if f["maker"] == maker][KEEP:]:
            self.delete(old["id"])
        return f"{name} {version} is ready. New radios get this version. The version that came with the kit is still here."

    def download(self, asset, work):
        """One file from a release, checked against the SHA-256 GitHub publishes for it."""
        if not str(asset.get("digest", "")).startswith("sha256:") or not 0 < asset["size"] <= LARGEST or not re.fullmatch(r"[\w.-]+", asset["name"]):
            raise ValueError("The newest release has no file the kit can check.")
        if shutil.disk_usage(self.folder).free < asset["size"] + SPARE:
            raise ValueError("The kit does not have enough free storage.")
        path, done, check = work / asset["name"], 0, hashlib.sha256()
        with open_(asset["browser_download_url"]) as answer, path.open("wb") as out:
            while part := answer.read(1 << 20):
                done += len(part)
                if done > asset["size"]:
                    break
                out.write(part)
                check.update(part)
                self.job = {**self.job, "percent": done * 100 // asset["size"]}
        if check.hexdigest() != asset["digest"][7:]:
            raise ValueError("The download was damaged or changed, so the kit did not keep it. Try again.")
        return path

    def meshtastic(self, repo, work):
        with open_(SITE + repo + "/releases/latest") as answer:            # Never a test version
            release = json.load(answer)
        full = release["tag_name"].removeprefix("v")
        version = ".".join(full.split(".")[:3])
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("The kit does not understand the newest version number.")
        if version == self.own("meshtastic").get("meshtastic"):
            return {}
        asset = next((a for a in release["assets"] if a["name"] == f"firmware-esp32s3-{full}.zip"), None)
        if asset is None:
            raise ValueError("The newest release has no file for the Heltec V4.")
        entry = {"version": version}
        with zipfile.ZipFile(self.download(asset, work)) as archive:
            for board, target in (("v4", "heltec-v4"), ("r8", "heltec-v4-r8-oled")):
                parts = [("", f"firmware-{target}-{full}.factory.bin"), ("app1", "mt-esp32s3-ota.bin"), ("spiffs", f"littlefs-{target}-{full}.bin")]
                table, entry[board] = {}, []
                for part, file in parts:
                    try:
                        if archive.getinfo(file).file_size > SIZE:
                            raise ValueError("The new firmware does not fit this radio, so the kit did not keep it.")
                        (work / file).write_bytes(archive.read(file))      # A fixed name, so nothing in the archive decides where it goes
                    except KeyError:
                        raise ValueError("The newest release has no file for the Heltec V4.") from None
                    if not part:
                        table = whole(work / file)
                    elif part not in table or (work / file).stat().st_size > table[part][1]:
                        raise ValueError("The new firmware does not fit this radio, so the kit did not keep it.")
                    entry[board].append([hex(table[part][0]) if part else "0x0", file, digest(work / file)])
        return {"meshtastic": entry}

    def meshcore(self, repo, work):
        with open_(SITE + repo + "/releases?per_page=50") as answer:
            releases = [r for r in json.load(answer) if not r["prerelease"] and not r["draft"]]
        kinds, own = {}, self.own("meshcore")
        for kind, (family, middle, merged) in CORE.items():
            release = next((r for r in releases if re.fullmatch(family + r"-v\d+\.\d+\.\d+", r["tag_name"])), None)
            if release is None:
                raise ValueError("The kit did not find a MeshCore release.")
            kinds[kind] = {"version": release["tag_name"].rpartition("-v")[2], "release": release}
        if all(own.get(k) == v["version"] for k, v in kinds.items()):
            return {}
        for kind, (family, middle, merged) in CORE.items():
            release = kinds[kind].pop("release")
            for board, start in (("v4", "heltec_v4_"), ("r8", "heltec_v4_r8_")):
                shape = re.escape(start + middle) + r"-v[\d.]+-[0-9a-f]+" + ("-merged" if merged else "") + r"\.bin"
                asset = next((a for a in release["assets"] if re.fullmatch(shape, a["name"])), None)
                if asset is None:
                    raise ValueError("The newest release has no file for the Heltec V4.")
                path = self.download(asset, work)
                if merged:
                    whole(path)
                elif not program(path.read_bytes()) or path.stat().st_size > 0x640000:
                    raise ValueError("The new firmware does not fit this radio, so the kit did not keep it.")
                kinds[kind][board] = [["0x0" if merged else hex(APP), asset["name"], asset["digest"][7:]]]
        return kinds
