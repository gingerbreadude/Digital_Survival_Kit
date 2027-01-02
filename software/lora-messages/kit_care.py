"""Backups, updates and power: shows what the root helper (kit-care) did, and passes on an admin's choice."""
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Lock
import time

STATE = Path(os.environ.get("KIT_CARE_STATE", "/var/lib/kit-care/state.json"))
REQUEST = Path(os.environ.get("KIT_CARE_REQUEST", "/run/kit-mesh/care-request.json"))
START = os.environ.get("KIT_CARE_START", "systemctl start --no-ask-password --no-block kit-care.service").split()
BUSY = os.environ.get("KIT_CARE_BUSY", "systemctl is-active kit-care.service").split()
LSBLK = os.environ.get("KIT_CARE_LSBLK", "lsblk").split()
ACCEPTED = (".deb", ".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst")
LARGEST = 1000 << 20                                            # Of an upload. Larger files come on a USB drive
TITLES = {"update": "System updates", "backup": "Configuration backup", "installer": "Offline installer", "full": "Full backup", "flash": "Writing a drive for a new Pi", "clone": "Cloning the kit",
          "verify": "Checking the offline installer", "refresh": "Refreshing the offline installer", "bundle": "Saving updates to a file", "file": "Installing from a file", "restore": "Restoring a backup", "check": "Looking for updates"}
log = logging.getLogger("kit-mesh.care")


def drives():
    """What is on USB drives and cards: the parts that hold files."""
    return [{**p, "disk": d["path"]} for d in disks() for p in d["parts"]]


def disks():
    """USB drives and cards that can be unplugged. Never a drive the kit itself runs from."""
    try:
        # NAME has to be there: without it lsblk does not put the parts of a drive, and where they are used, under that drive
        said = subprocess.run([*LSBLK, "-J", "-b", "-o", "NAME,PATH,TYPE,TRAN,RM,HOTPLUG,RO,FSTYPE,LABEL,SIZE,MOUNTPOINTS,MODEL,SERIAL"], capture_output=True, text=True, timeout=10).stdout
        listed = json.loads(said)["blockdevices"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return []
    found = []
    for disk in listed:
        parts = [disk, *disk.get("children", [])]
        mounts = [m for p in parts for m in p.get("mountpoints") or [] if m]
        if disk["type"] != "disk" or not (disk["hotplug"] or disk["rm"] or disk["tran"] == "usb") or any(not m.startswith(("/media/", "/run/media/", "/mnt/", "/run/kit-care-drive-")) for m in mounts):
            continue
        own_parts = []
        for part in parts:
            if part["fstype"] in ("vfat", "exfat", "ntfs", "ext4", "ext3", "ext2", "btrfs", "xfs", "f2fs") and re.fullmatch(r"/dev/[\w-]+", part["path"]):
                own = [m for m in part.get("mountpoints") or [] if m]
                own_parts.append({"path": part["path"], "name": (part["label"] or "USB drive")[:40], "size": int(part["size"]), "ro": bool(part["ro"]), "mount": own[0] if own else ""})
        if re.fullmatch(r"/dev/[\w-]+", disk["path"]) and int(disk["size"] or 0):
            model = " ".join((disk.get("model") or "").split())[:40]
            found.append({"path": disk["path"], "name": model or "USB drive", "labels": [p["name"] for p in own_parts if p["name"] != "USB drive"][:4], "size": int(disk["size"]), "ro": bool(disk["ro"]), "mounts": mounts, "parts": own_parts,
                          "id": f"{disk.get('serial') or ''}|{model}|{disk['size']}"})
    return found


class Care:
    def __init__(self, folder):
        self.uploads, self.asking = Path(folder) / "update", Lock()
        shutil.rmtree(self.uploads, ignore_errors=True)         # A restart ended any upload

    def busy(self):
        try:
            return subprocess.run(BUSY, capture_output=True, text=True, timeout=10).stdout.strip() in ("active", "activating", "deactivating")
        except (OSError, subprocess.SubprocessError):
            return False

    def now(self):
        """What the root helper last wrote, whether it runs, and its job."""
        try:
            state = json.loads(STATE.read_text())
        except (OSError, ValueError):
            state = {}
        busy, job = self.busy(), state.get("job")
        if job and job.get("state") == "working" and not busy and time.time() - job.get("began", 0) > 15:
            job = {**job, "state": "failed", "said": "This stopped before it was done. Try again."}
        return state, busy, job

    def view(self):
        state, busy, job = self.now()
        try:
            uptime = float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError):
            uptime = None
        return {"ready": STATE.parent.is_dir(), "busy": busy, "job": job, "now": time.time(), "uptime": uptime, "restart": bool(state.get("restart")), "recovery": state.get("ready"), "accepted": ACCEPTED, "largest": LARGEST,
                "drives": [{k: d[k] for k in ("path", "name", "size", "ro")} for d in drives()],
                "disks": [{k: d[k] for k in ("path", "name", "labels", "size", "ro", "id")} for d in disks()], **{k: state.get(k) for k in ("updates", "backups", "last_backup", "last_update", "file", "found", "installer", "last_installer", "last_full", "last_restore", "attention", "share", "room", "sizes")}}

    def ask(self, wanted):
        """Hands one request to the root helper, which checks everything again. The job goes on by itself."""
        action = wanted.get("action")
        fields = {"check": (), "update": (), "backup": ("where", "password"), "installer": ("where",), "full": ("where", "password"), "measure": ("where",), "share": ("address", "user", "password"), "unshare": (), "flash": ("where", "id", "password", "settings"), "clone": ("where", "id"), "find": ("where",), "look": ("where", "name", "sha256"), "install": ("id", "password"), "drop": (), "verify": (), "refresh": (), "settled": ("id",), "restart": (), "shutdown": ()}
        if action not in fields:
            raise ValueError("Unknown action.")
        request = {"action": action, **{f: wanted[f][:300] for f in fields[action] if isinstance(wanted.get(f), str)}}
        if action in ("backup", "full") and not 10 <= len(request.get("password", "")) <= 200:
            raise ValueError("Choose a backup password of at least 10 characters.")
        if action == "flash" and not 8 <= len(request.get("password", "")) <= 200:
            raise ValueError("Choose a password of at least 8 characters for the new Pi.")
        with self.asking:
            if self.busy():
                raise ValueError("The kit is still busy with another job. Wait until it is done.")
            draft = REQUEST.with_suffix(".new")
            draft.unlink(missing_ok=True)
            with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
                json.dump(request, stream)
            draft.replace(REQUEST)
            try:
                done = subprocess.run(START, capture_output=True, text=True, timeout=20)
                end = time.monotonic() + 15
                while done.returncode == 0 and REQUEST.exists() and time.monotonic() < end:
                    time.sleep(.1)
                if done.returncode or REQUEST.exists():
                    log.warning("Request not taken: %s", done.stderr.strip()[:200])
                    raise ValueError("The kit could not start that. Nothing was changed.")
            except (OSError, subprocess.SubprocessError):
                raise ValueError("The kit could not start that. Nothing was changed.") from None
            finally:
                REQUEST.unlink(missing_ok=True)                 # It may hold a password

    def receive(self, stream, length, name):
        """Saves an uploaded file. Only the root helper opens it."""
        name = re.sub(r"[^\w.+~ ()-]", "_", name.replace("\\", "/").rsplit("/", 1)[-1])[-120:].lstrip(". ")
        if not name.lower().endswith(ACCEPTED):
            raise ValueError("The kit accepts " + ", ".join(ACCEPTED) + ".")
        if not 0 < length <= LARGEST:
            raise ValueError("That file is empty." if length <= 0 else "That file is too large to upload. Put it on a USB drive instead.")
        if self.busy():
            raise ValueError("The kit is still busy with another job. Wait until it is done.")
        with self.asking:
            shutil.rmtree(self.uploads, ignore_errors=True)
            self.uploads.mkdir(mode=0o700)
            if shutil.disk_usage(self.uploads).free < length * 3 + (1 << 30):
                raise ValueError("The kit does not have enough free space.")
            path, done = self.uploads / name, 0
            with path.open("wb") as out:
                while part := stream.read(1 << 20):
                    done += len(part)
                    out.write(part)
            if done != length:
                path.unlink()
                raise ValueError("The upload was cut off. Try again.")
        return name
