"""Recordings: the live stream's own MP3 frames, saved as they come, so recording costs next to nothing and plays in any browser."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time

from store import read_json, title, write_json

FRAME = 288                       # Bytes of one MP3 frame at 32 kHz and 64 kbit/s
FRAME_SECONDS = 1152 / 32000
LONGEST, KEEP_FREE, AUTOMATIC = 6 * 3600, 256 << 20, 20
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,150}\.(mp3|wav)")


def label(config):
    return f"{config['frequency'] / 1e6:.4f}".rstrip("0").rstrip(".") + " MHz"


class Recording:
    """One file being written."""
    def __init__(self, folder, config, name, longest=LONGEST, automatic=False):
        folder.mkdir(exist_ok=True)
        if shutil.disk_usage(folder).free < KEEP_FREE + (64 << 20):
            raise ValueError("Not enough free storage to record.")
        now = datetime.now(timezone.utc)
        self.folder, self.longest, self.seconds, self.notice = folder, longest, 0.0, ""
        self.name = now.strftime("%Y%m%dT%H%M%SZ") + f"_{config['frequency']}_{config['mode']}_{secrets.token_hex(2)}.mp3"
        self.about = {"title": name, "named": False, "settings": config, "started": now.timestamp(), "automatic": automatic}
        self.file = open(folder / self.name, "xb")
        write_json(folder / (self.name + ".json"), self.about)

    def add(self, frames):
        """False once it has ended by itself."""
        try:
            if self.seconds >= self.longest:
                self.notice = "The recording reached its longest time and was saved."
            elif int(self.seconds) % 10 == 0 and shutil.disk_usage(self.folder).free < KEEP_FREE:
                self.notice = "Storage is nearly full, so the recording was ended and saved."
            else:
                self.file.write(frames)
                self.seconds += len(frames) / FRAME * FRAME_SECONDS
                return True
        except OSError:
            self.notice = "The recording could not be written any further. What was there is saved."
        self.close()
        return False

    def close(self):
        if not self.file.closed:
            try:
                self.file.flush()
                os.fsync(self.file.fileno())
            except OSError:
                pass
            self.file.close()
            write_json(self.folder / (self.name + ".json"), {**self.about, "seconds": round(self.seconds, 1)})


class Recordings:
    """The saved ones."""
    def __init__(self, folder):
        self.folder, self.lock, self.busy = Path(folder), threading.RLock(), set()

    def path(self, name):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("Choose a recording from the list.")
        path = self.folder / name
        if name in self.busy:
            raise ValueError("Finish this recording first.")
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(name)
        return path

    def about(self, path):
        size = path.stat().st_size
        try:
            saved = read_json(path.with_name(path.name + ".json"), {})
            saved = saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            saved = {}
        config = saved.get("settings") if isinstance(saved.get("settings"), dict) else {}
        parts = path.stem.split("_")
        if "frequency" not in config and parts[-2:-1] and parts[-2].isdigit():
            config = {"frequency": int(parts[-2]), "mode": parts[-1]}
        started, seconds = saved.get("started"), saved.get("seconds")
        if not isinstance(started, (int, float)):
            try:
                started = datetime.strptime(parts[0], "%Y%m%dT%H%M%S" + ("Z" if parts[0].endswith("Z") else "")).replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                started = path.stat().st_mtime
        if not isinstance(seconds, (int, float)):
            rate = saved.get("sample_rate")
            seconds = size / FRAME * FRAME_SECONDS if path.suffix == ".mp3" else max(0, size - 44) / 2 / (rate if isinstance(rate, int) and rate > 0 else 24000)
        return {"name": path.name, "title": str(saved.get("title") or (label(config) if config.get("frequency") else path.stem)), "named": bool(saved.get("named")), "automatic": bool(saved.get("automatic")),
                "frequency": config.get("frequency"), "mode": config.get("mode"), "started": started, "seconds": round(seconds, 1), "bytes": size}

    def list(self):
        with self.lock:
            found = [self.about(p) for p in self.folder.glob("*.*") if NAME.fullmatch(p.name) and p.name not in self.busy and p.is_file() and not p.is_symlink()] if self.folder.is_dir() else []
        return sorted(found, key=lambda r: -r["started"])

    def free(self):
        return shutil.disk_usage(self.folder if self.folder.is_dir() else self.folder.parent).free

    def rename(self, name, new):
        with self.lock:
            path = self.path(name)
            about = self.about(path)
            about.update(title=title(new), named=True, settings={"frequency": about.pop("frequency"), "mode": about.pop("mode")})
            about.pop("name"), about.pop("bytes")
            write_json(path.with_name(name + ".json"), about)

    def delete(self, name):
        with self.lock:
            path = self.path(name)
            path.unlink()
            path.with_name(name + ".json").unlink(missing_ok=True)

    def tidy(self):
        """Keep the newest recordings that the kit made by itself. Named ones, and everyone else's, stay."""
        with self.lock:
            for old in [r for r in self.list() if r["automatic"] and not r["named"]][AUTOMATIC:]:
                self.delete(old["name"])
