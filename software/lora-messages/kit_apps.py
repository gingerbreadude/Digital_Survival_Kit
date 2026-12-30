"""Phone apps that people can download from the kit without internet, and the checks that make them worth trusting."""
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

log = logging.getLogger("kit-mesh.apps")
FILES = Path(os.environ.get("KIT_APP_FILES", Path(__file__).with_name("apps")))
LARGEST = 600 * 1024 * 1024
SPARE = 2 * 1024 ** 3      # Disk space to leave free


class Apps:
    """The kit comes with a few apps. The operator can add other versions and choose which one people get."""
    def __init__(self, state, setting, set_setting):
        self.folder, self.setting, self.set_setting = Path(state) / "apps", setting, set_setting
        self.lock, self.job = Lock(), None
        self.folder.mkdir(mode=0o700, exist_ok=True)
        try:
            self.bundled = [{**a, "bundled": True, "path": str(FILES / a["file"])} for a in json.loads((FILES / "apps.json").read_text())]
        except (OSError, ValueError):
            self.bundled = []
        self.bundled = [a for a in self.bundled if Path(a["path"]).is_file()]

    def files(self):
        found = list(self.bundled)
        for path in sorted(self.folder.glob("*.json")):
            try:
                found.append({**json.loads(path.read_text()), "bundled": False, "path": str(path.with_suffix(".apk"))})
            except (OSError, ValueError):
                log.warning("Unreadable app record: %s", path.name)
        return found

    def choices(self):
        return json.loads(self.setting("apps", "{}"))

    def groups(self):
        """One entry for each app, with every version the kit holds."""
        chosen, groups = self.choices(), {}
        for file in self.files():
            groups.setdefault(file["package"], []).append(file)
        result = []
        for package, files in groups.items():
            own = next((f for f in files if f["bundled"]), None)
            for file in files:
                file["same_maker"] = file["signer"] == own["signer"] if own else None
            serve = chosen.get(package, own["id"] if own else "")
            result.append({"package": package, "name": own["name"] if own else package, "about": own["about"] if own else "",
                           "source": own["source"] if own else "", "latest": bool(own and own.get("repo")), "serve": serve if any(f["id"] == serve for f in files) else "",
                           "files": [{k: f[k] for k in ("id", "version", "size", "sha256", "bundled", "same_maker")} for f in files]})
        return result

    def offered(self):
        """What visitors see."""
        found = []
        for group in self.groups():
            file = next((f for f in group["files"] if f["id"] == group["serve"]), None)
            if file:
                found.append({**{k: group[k] for k in ("package", "name", "about", "source")}, **file})
        return found

    def path(self, file_id):
        """Only files that are being offered can be downloaded."""
        if not any(f["id"] == file_id for f in self.offered()):
            return None
        return next(f for f in self.files() if f["id"] == file_id)

    # Operator's choices ---------------------------------------------------------
    def choose(self, package, file_id):
        if file_id and not any(f["id"] == file_id and f["package"] == package for f in self.files()):
            raise ValueError("That app file is gone.")
        with self.lock:
            self.set_setting("apps", json.dumps({**self.choices(), package: file_id}))

    def delete(self, file_id):
        file = next((f for f in self.files() if f["id"] == file_id), None)
        if file is None or file["bundled"]:
            raise ValueError("Only files that were added can be deleted.")
        with self.lock:
            choices = self.choices()
            if choices.get(file["package"]) == file_id:
                del choices[file["package"]]           # Back to the kit's own copy
                self.set_setting("apps", json.dumps(choices))
            for end in (".json", ".apk"):
                (self.folder / (file_id + end)).unlink(missing_ok=True)

    def receive(self, stream, length, expected=""):
        """Save an uploaded file, check it, and offer it."""
        expected = re.sub(r"\s", "", expected).lower().removeprefix("sha256:")
        if expected and not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("A SHA-256 checksum has 64 letters and numbers.")
        if not length or length > LARGEST:
            raise ValueError("Choose an app file smaller than 600 MB.")
        self.room(length)
        with tempfile.TemporaryDirectory(dir=self.folder) as work:
            path = Path(work) / "app"
            with path.open("wb") as out:
                shutil.copyfileobj(stream, out, 1 << 20)
            if path.stat().st_size != length:
                raise ValueError("The upload was interrupted. Try again.")
            return self.add(path, expected)

    def room(self, length):
        if shutil.disk_usage(self.folder).free < length + SPARE:
            raise ValueError("The kit does not have enough free storage.")

    def add(self, path, expected="", like=None):
        info = inspect(path)
        if expected and info["sha256"] != expected:
            raise ValueError("The checksum does not match, so the kit did not keep this file. Download it again from the app’s makers.")
        if like and (info["package"] != like["package"] or info["signer"] != like["signer"]):
            raise ValueError("The new file is not signed by the same makers, so the kit did not keep it.")
        if not any(f["id"] == info["id"] for f in self.files()):
            shutil.move(path, self.folder / (info["id"] + ".apk"))
            (self.folder / (info["id"] + ".json")).write_text(json.dumps({**info, "at": time.time()}))
        self.choose(info["package"], info["id"])
        log.info("Offering %s %s", info["package"], info["version"])
        return info

    # Newest version, while the kit has internet ---------------------------------
    def get_latest(self, package):
        own = next((a for a in self.bundled if a["package"] == package and a.get("repo")), None)
        if own is None:
            raise ValueError("The kit does not know where to get that app.")
        with self.lock:
            if self.job and self.job["state"] == "working":
                raise ValueError("The kit is already getting an app.")
            self.job = {"package": package, "name": own["name"], "state": "working", "percent": None, "note": ""}

        def run():
            try:
                self.job = {**self.job, "state": "done", "note": self.fetch(own)}
            except Exception as error:
                log.warning("Getting an app failed: %s: %s", type(error).__name__, error)
                self.job = {**self.job, "state": "failed", "note": str(error) if isinstance(error, ValueError) else "The kit could not download it. Check that the kit has internet."}
        Thread(target=run, daemon=True).start()

    def fetch(self, own):
        def open_(address):
            return urlopen(Request(address, headers={"User-Agent": "survival-kit", "Accept": "*/*"}), timeout=30)
        with open_(f"https://api.github.com/repos/{own['repo']}/releases/latest") as answer:
            release = json.load(answer)
        asset = next((a for a in release["assets"] if re.search(own["asset"], a["name"])), None)
        if asset is None or not str(asset.get("digest", "")).startswith("sha256:") or asset["size"] > LARGEST:
            raise ValueError("The newest release has no file the kit can check. Add it yourself below.")
        digest = asset["digest"][7:]
        have = next((f for f in self.files() if f["sha256"] == digest), None)
        if have:
            self.choose(own["package"], have["id"])
            return f"{own['name']} {have['version']} is already the newest."
        self.room(asset["size"])
        with tempfile.TemporaryDirectory(dir=self.folder) as work:
            path, done = Path(work) / "app", 0
            with open_(asset["browser_download_url"]) as answer, path.open("wb") as out:
                while part := answer.read(1 << 20):
                    done += len(part)
                    if done > asset["size"]:
                        break
                    out.write(part)
                    self.job = {**self.job, "percent": done * 100 // asset["size"]}
            info = self.add(path, digest, own)
        return f"{own['name']} {info['version']} is ready."


# Reading Android app files ------------------------------------------------------
def inspect(path):
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.getinfo("AndroidManifest.xml").file_size > 8 << 20:
                raise ValueError
            package, version = manifest(archive.read("AndroidManifest.xml"))
    except (OSError, KeyError, ValueError, IndexError, struct.error, zipfile.BadZipFile, NotImplementedError, RuntimeError):
        raise ValueError("That is not an Android app file (.apk).") from None
    if not re.fullmatch(r"[A-Za-z][\w.]{2,150}", package or ""):
        raise ValueError("That is not an Android app file (.apk).")
    with open(path, "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    try:
        signer = signers(path)
    except (OSError, ValueError, IndexError, struct.error):
        signer = []
    if not signer:
        raise ValueError("That app has no modern Android signature, so phones could refuse it.")
    return {"id": digest[:16], "package": package, "version": str(version or "unknown")[:40], "size": os.path.getsize(path), "sha256": digest, "signer": signer}


def manifest(data):
    """(package, version) from Android's binary XML."""
    pool, at = [], 8
    while at < len(data):
        kind, head, size = struct.unpack_from("<HHI", data, at)
        if size < 8:
            raise ValueError
        if kind == 1:                                   # Text
            count, _, flags, start = struct.unpack_from("<IIII", data, at + 8)
            for offset in struct.unpack_from(f"<{min(count, 100000)}I", data, at + head):
                p = at + start + offset
                if flags & 0x100:                       # UTF-8: length in characters, then in bytes
                    p += 2 if data[p] & 0x80 else 1
                    n, p = (((data[p] & 0x7f) << 8) | data[p + 1], p + 2) if data[p] & 0x80 else (data[p], p + 1)
                    pool.append(data[p:p + n].decode("utf-8", "replace"))
                else:
                    n, = struct.unpack_from("<H", data, p)
                    pool.append(data[p + 2:p + 2 + n * 2].decode("utf-16le", "replace"))
        elif kind == 0x102:                             # First element: <manifest>
            begin, width, count = struct.unpack_from("<HHH", data, at + 16 + 8)
            found = {}
            for i in range(count):
                _, name, raw, _, _, sort, value = struct.unpack_from("<IIIHBBI", data, at + 16 + begin + i * width)
                found[pool[name]] = pool[value] if sort == 3 else pool[raw] if raw != 0xffffffff else str(value)
            return found.get("package"), found.get("versionName")
        at += size
    raise ValueError


def signers(path):
    """Fingerprints of the certificates in the APK signing block. Android itself checks the signature when the app is installed."""
    def pieces(blob):
        p = 0
        while p < len(blob):
            n, = struct.unpack_from("<I", blob, p)
            if p + 4 + n > len(blob):
                raise ValueError
            yield blob[p + 4:p + 4 + n]
            p += 4 + n
    with open(path, "rb") as stream:
        stream.seek(0, 2)
        stream.seek(max(0, stream.tell() - 65557))
        tail = stream.read()
        directory, = struct.unpack_from("<I", tail, tail.rindex(b"PK\5\6") + 16)
        stream.seek(directory - 24)
        size, magic = struct.unpack("<Q16s", stream.read(24))
        if magic != b"APK Sig Block 42" or size > 32 << 20:
            raise ValueError
        stream.seek(directory - size)
        block = stream.read(size - 24)
    found, p = set(), 0
    while p < len(block):
        n, scheme = struct.unpack_from("<QI", block, p)
        if scheme in (0x7109871a, 0xf05368c0, 0x1b93ad61):      # Signature schemes 2, 3 and 3.1
            for signer in pieces(next(pieces(block[p + 12:p + 8 + n]))):
                parts = list(pieces_until(next(pieces_until(signer, 1)), 2))
                found.add(hashlib.sha256(next(pieces(parts[1]))).hexdigest())
        p += 8 + n
    return sorted(found)


def pieces_until(blob, count):
    """The first few length-prefixed pieces. Other kinds of data can follow them."""
    p = 0
    for _ in range(count):
        n, = struct.unpack_from("<I", blob, p)
        yield blob[p + 4:p + 4 + n]
        p += 4 + n
