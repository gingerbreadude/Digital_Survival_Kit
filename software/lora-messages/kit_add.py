"""Uploads for videos, maps, the library, and other files. Files arrive in small pieces, so a dropped connection goes on where it stopped.

This service only stores the pieces. Another account checks and adds the file: see kit_add_run.py."""
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from threading import RLock, Thread
import time

INBOX = Path(os.environ.get("KIT_ADD_INBOX", "/var/lib/kit-add"))
RESULTS = Path(os.environ.get("KIT_ADD_RESULTS", "/run/kit-add"))
SYSTEMCTL = os.environ.get("KIT_ADD_SYSTEMCTL", "systemctl").split()
MAPS = Path(os.environ.get("KIT_MAPS", "/var/cache/kit-map-public"))
ZIMS = Path(os.environ.get("KIT_ZIMS", "/srv/kiwix/zim/managed"))
FILES = Path(os.environ.get("KIT_FILES", "/srv/kit-files"))
RESERVE = int(os.environ.get("KIT_ADD_RESERVE", 10_000_000_000))
PIECE = 8 << 20
LARGEST = 250_000_000_000
KEEP = 7 * 86400                                                # How long an unfinished upload waits for the rest
KINDS = {
    "video": (".mp4", ".m4v", ".mov", ".mkv", ".webm", ".ogv", ".avi", ".mpg", ".mpeg", ".ts", ".m2ts", ".mts", ".3gp", ".flv", ".wmv"),
    "maps": (".pmtiles", ".mbtiles", ".gpx", ".kml", ".kmz", ".geojson", ".json", ".csv"),
    "library": (".zim",),
    "files": (".pdf", ".epub", ".txt", ".md", ".html", ".htm", ".odt", ".ods", ".odp", ".docx", ".xlsx", ".pptx", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".mp3", ".ogg", ".opus", ".m4a", ".flac", ".wav", ".zip", ".stl", ".csv", ".json"),
}
# What people without an admin account may send in: nothing that can hold a program, or run in a browser
SAFE = (".pdf", ".epub", ".txt", ".md", ".csv", ".odt", ".ods", ".odp", ".docx", ".xlsx", ".pptx", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp3", ".ogg", ".opus", ".m4a", ".flac", ".wav", ".stl")
WHO, MOST, ROOM = ("off", "accounts", "everyone"), (10, 50, 100, 500), (1, 2, 5, 20, 50)      # Megabytes for a file, and gigabytes for all of them
EACH, HELD, WAIT = 5, 40, 30 * 86400                            # Files one person can have under way, files that wait for an admin, and how long they wait
LIVE = ("uploading", "waiting", "working", "held")
log = logging.getLogger("kit-mesh.add")


def words(value, most):
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", str(value or "")).split())[:most]


class Adding:
    def __init__(self):
        self.lock, self.jobs, self.watching = RLock(), [], False
        try:
            self.jobs = json.loads((INBOX / "jobs.json").read_text())
        except (OSError, ValueError):
            pass
        if self.ready():
            self.tidy()
            self.watch()

    def ready(self):
        try:
            return all((INBOX / kind).is_dir() and os.access(INBOX / kind, os.W_OK) for kind in KINDS)
        except OSError:                                         # No right to look: uploads are off, all else goes on
            return False

    def save(self):
        draft = INBOX / "jobs.json.new"
        draft.write_text(json.dumps(self.jobs, ensure_ascii=False))
        draft.replace(INBOX / "jobs.json")

    def tidy(self):
        """Forgets old rows, and files that belong to no row."""
        with self.lock:
            now = time.time()
            for job in self.jobs:
                if job["state"] == "uploading" and now - job["at"] > KEEP:
                    job.update(state="failed", said="The upload was never finished.", at=now)
                if job["state"] == "held" and now - job["at"] > WAIT:
                    job.update(state="failed", said="No admin looked at it for 30 days, so the kit deleted it.", at=now)
            ended = [j for j in self.jobs if j["state"] in ("done", "failed", "cancelled")]
            old = {j["id"] for j in ended if now - j["at"] > KEEP} | {j["id"] for j in sorted(ended, key=lambda j: -j["at"])[30:]}
            self.jobs = [j for j in self.jobs if j["id"] not in old]
            live = {j["id"] for j in self.jobs if j["state"] in LIVE}
            for kind in KINDS:
                for path in (INBOX / kind).glob("up-*"):
                    if path.name.split(".")[0] not in live:
                        path.unlink(missing_ok=True)
            self.save()

    def kind(self, key):
        """Which kind of upload this is. Nothing if it is gone, and then only the owner gets to hear that."""
        with self.lock:
            return next((j["kind"] for j in self.jobs if j["id"] == key), "")

    def find(self, key):
        job = next((j for j in self.jobs if j["id"] == key), None)
        if not job:
            raise LookupError("The kit does not know this upload any more. Start it again.")
        return job

    def from_users(self, left=None):
        """Bytes that files from users take, with those under way."""
        try:
            there = sum(f["size"] for f in json.loads((FILES / "list.json").read_text()) if f.get("user"))
        except (OSError, ValueError, KeyError, TypeError):
            there = 0
        return there + sum(j["size"] for j in self.jobs if j.get("by") and j["state"] in LIVE)

    def begin(self, wanted, by=None, rules=None):
        """Starts an upload, or finds the unfinished one for the same file. by: the person, if it is not an admin. rules: what such people may do."""
        kind, name = wanted.get("kind"), words(str(wanted.get("name", "")).replace("\\", "/").rsplit("/", 1)[-1], 200)
        size, stamp = wanted.get("size"), wanted.get("stamp")
        ending = Path(name).suffix.lower()
        if kind not in KINDS:
            raise ValueError("Choose where to add this file.")
        if ending not in (SAFE if by else KINDS[kind]):
            raise ValueError("The kit accepts " + ", ".join(SAFE if by else KINDS[kind]) + " there.")
        if type(size) is not int or not 0 < size <= LARGEST or type(stamp) not in (int, float):
            raise ValueError("That file is empty." if size == 0 else "That file is too large.")
        if by and size > rules["most"] * 1_000_000:
            raise ValueError(f"That file is too large. Files can have up to {rules['most']} MB. An admin can add larger ones.")
        digest = re.sub(r"\s", "", str(wanted.get("sha256") or "")).lower()
        if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("A SHA-256 checksum has 64 letters and numbers.")
        with self.lock:
            if not self.ready():
                raise ValueError("Uploads are not set up on this kit yet.")
            for job in self.jobs:
                if job["state"] == "uploading" and (job.get("by") or {}).get("key") == (by or {}).get("key") and (job["kind"], job["name"], job["size"], job["stamp"]) == (kind, name, size, stamp):
                    job.update(title=words(wanted.get("title"), 120) or job["title"], topic=words(wanted.get("topic"), 60), sha256=digest, at=time.time())
                    return self.shown(job)
            live = [j for j in self.jobs if j["state"] in LIVE]
            if by:
                theirs = [j for j in live if j.get("by")]
                if sum(j["by"]["key"] == by["key"] for j in theirs) >= EACH:
                    raise ValueError(f"You have {EACH} files under way or waiting for an admin. Send more when those are done.")
                if len(theirs) >= HELD:
                    raise ValueError("Many files are waiting for an admin already. Try again later.")
                if self.from_users() + size > rules["room"] * 1_000_000_000:
                    raise ValueError("The space for files from users is full. Ask an admin of the kit.")
            elif sum(not j.get("by") for j in live) >= 40:
                raise ValueError("Forty files are waiting already. Let some finish first.")
            due = sum(j["size"] * 2 - j["got"] for j in live)
            if shutil.disk_usage(INBOX).free < due + size * 2 + RESERVE:
                raise ValueError("There is not enough free space. While it adds a file, the kit needs room for two copies, and it always keeps 10 GB free.")
            job = {"id": "up-" + secrets.token_hex(8), "kind": kind, "name": name, "size": size, "stamp": stamp, "got": 0, "title": words(wanted.get("title"), 120) or words(Path(name).stem.replace("_", " "), 120) or name,
                   "topic": words(wanted.get("topic"), 60), "sha256": digest, "ending": ending, "state": "uploading", "said": "", "percent": None, "tries": 0, "at": time.time(), **({"by": by} if by else {})}
            path = INBOX / kind / job["id"]
            path.touch()
            path.chmod(0o640)                                   # The account that adds it only reads it
            self.jobs.append(job)
            self.save()
            return self.shown(job)

    def theirs(self, key):
        """Is this an upload by someone who is not an admin?"""
        with self.lock:
            return any(j["id"] == key and j.get("by") for j in self.jobs)

    def held(self, key):
        """A file that waits for an admin: its path and name, to look at it first."""
        with self.lock:
            job = self.find(key)
            if job["state"] != "held":
                raise ValueError("That file does not wait for an admin any more.")
            return INBOX / job["kind"] / key, job["name"]

    def approve(self, key):
        with self.lock:
            self.held(key)
            job = self.find(key)
            job.update(state="waiting", at=time.time())
            self.hand_over(job, self.about(job))
            self.save()
            return self.shown(job)

    def about(self, job):
        return {k: job[k] for k in ("name", "title", "topic", "sha256", "ending")} | ({"user": True} if job.get("by") else {})

    def piece(self, key, at, data, check=False):
        """Adds the next piece. Says how much is there, so the sender knows where to go on. check: an admin has to look at the whole file first."""
        with self.lock:
            job = self.find(key)
            if job["state"] != "uploading":
                return self.shown(job)
            path = INBOX / job["kind"] / key
            if at != job["got"] or not data or at + len(data) > job["size"]:
                return self.shown(job)
            if shutil.disk_usage(INBOX).free < RESERVE // 2:
                raise ValueError("The kit is running out of space.")
            with path.open("r+b") as out:
                out.seek(at)
                out.write(data)
                out.truncate()
                if at + len(data) == job["size"]:
                    out.flush()
                    os.fsync(out.fileno())
            job.update(got=at + len(data), at=time.time())
            if job["got"] == job["size"]:
                job.update(state="held" if check else "waiting")
                if not check:
                    self.hand_over(job, self.about(job))
            if job["state"] != "uploading" or job["got"] % (PIECE * 16) == 0:
                self.save()
            return self.shown(job)

    def fail(self, key, said):
        """Something else brings this file, and could not."""
        with self.lock:
            job = next((j for j in self.jobs if j["id"] == key and j["state"] == "uploading"), None)
            if job:
                self.drop(job, "failed", said)

    def hand_over(self, job, asked):
        path = INBOX / job["kind"] / (job["id"] + ".json")
        draft = path.with_suffix(".new")
        draft.write_text(json.dumps(asked, ensure_ascii=False))
        draft.chmod(0o640)
        draft.replace(path)
        self.watch()

    def remove(self, kind, target, title):
        if kind not in KINDS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,160}", str(target)):
            raise ValueError("That is not there any more.")
        with self.lock:
            if not self.ready():
                raise ValueError("Uploads are not set up on this kit yet.")
            job = {"id": "up-" + secrets.token_hex(8), "kind": kind, "name": target, "size": 0, "stamp": 0, "got": 0, "title": words(title, 120) or target, "state": "waiting", "said": "", "percent": None, "tries": 0, "at": time.time(), "removing": True}
            self.jobs.append(job)
            self.save()
            self.hand_over(job, {"action": "remove", "target": target})
            return self.shown(job)

    def cancel(self, key):
        with self.lock:
            job = self.find(key)
            if job["state"] not in LIVE:
                self.jobs.remove(job)                           # Clears an ended row
                return self.save()
            started = job["state"] in ("waiting", "working")
            self.drop(job, "cancelled", "Cancelled. Nothing was added.")
        if started and self.result(job).get("state") == "working":
            self.systemctl("stop", job["kind"])                 # The next in line starts again by itself

    def drop(self, job, state, said):
        job.update(state=state, said=said, percent=None, at=time.time())
        for path in (INBOX / job["kind"] / (job["id"] + ".json"), INBOX / job["kind"] / job["id"]):
            path.unlink(missing_ok=True)
        self.save()

    def result(self, job):
        try:
            return json.loads((RESULTS / job["kind"] / (job["id"] + ".json")).read_text())
        except (OSError, ValueError):
            return {}

    def systemctl(self, verb, kind):
        try:
            done = subprocess.run([*SYSTEMCTL, verb, "--no-ask-password", *(["--no-block"] if verb == "start" else []), f"kit-add-{kind}.service"], capture_output=True, text=True, timeout=30)
            if done.returncode and verb != "is-active":
                log.warning("%s %s: %s", verb, kind, done.stderr.strip()[:200])
            return done.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    def look(self):
        """One round: takes in answers, and starts what should be running. True while something is under way."""
        with self.lock:
            busy = [j for j in self.jobs if j["state"] in ("waiting", "working")]
        for kind in {j["kind"] for j in busy}:
            running = self.systemctl("is-active", kind) in ("active", "activating", "deactivating")
            with self.lock:
                mine = [j for j in busy if j["kind"] == kind and j["state"] in ("waiting", "working")]
                for job in mine:
                    answer = self.result(job)
                    if answer.get("state") in ("done", "failed"):
                        self.drop(job, answer["state"], words(answer.get("said"), 400))
                    elif answer.get("state") == "working" and running:
                        job.update(state="working", said=words(answer.get("said"), 400), percent=answer.get("percent"))
                    elif not running and job["state"] == "working":      # It ended without an answer, for example out of memory
                        job.update(state="waiting", said="", percent=None, tries=job["tries"] + 1)
                        if job["tries"] >= 2:
                            self.drop(job, "failed", "The kit stopped twice while adding this file. It may be too large or damaged.")
                left = any(j["state"] in ("waiting", "working") for j in mine)
            if left and not running:
                self.systemctl("start", kind)
        return bool(busy)

    def watch(self):
        with self.lock:
            if self.watching:
                return
            self.watching = True
        Thread(target=self.follow, daemon=True).start()

    def follow(self):
        quiet = 0
        while quiet < 3:
            try:
                quiet = 0 if self.look() else quiet + 1
            except Exception:
                log.exception("Uploads")
            time.sleep(1)
        with self.lock:
            self.watching = False
            again = any(j["state"] in ("waiting", "working") for j in self.jobs)
        if again:
            self.watch()

    def shown(self, job):
        return {k: job.get(k) for k in ("id", "kind", "name", "title", "size", "got", "state", "said", "percent", "at", "removing")} | ({"by": job["by"]["name"]} if job.get("by") else {})

    def view(self):
        def read(path, fallback):
            try:
                return json.loads(path.read_text())
            except (OSError, ValueError):
                return fallback
        with self.lock:
            jobs = [self.shown(j) for j in reversed(self.jobs)]
        areas = [{"id": r["id"], "name": r["name"]} for r in read(MAPS / "regions/catalog.json", {}).get("regions", []) if r.get("upload")]
        try:
            zims = [{"id": p.name, "name": p.name, "size": p.stat().st_size} for p in sorted(ZIMS.glob("*.zim"))]
        except OSError:
            zims = []
        return {"ready": self.ready(), "jobs": jobs, "kinds": KINDS, "piece": PIECE, "free": max(0, shutil.disk_usage(INBOX if self.ready() else "/").free - RESERVE), "now": time.time(),
                "have": {"areas": areas, "places": [{"id": p["id"], "name": p["name"]} for p in read(MAPS / "shared/list.json", [])], "library": zims, "files": [{"id": f["id"], "name": f["name"], "size": f["size"]} for f in read(FILES / "list.json", [])]}}
