"""Writes whole drives: a fresh system for a new Raspberry Pi, or a copy of this kit. Used by kit-care, as root.

Only a drive that can be unplugged, and never one the kit runs from. Everything on it is erased."""
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from threading import Event, Thread
import time

SKIP = ("/proc/*", "/sys/*", "/dev/*", "/run/*", "/tmp/*", "/mnt/*", "/media/*", "/lost+found", "/var/tmp/*", "/var/swap", "/var/lib/kit-care/work/*", "/var/cache/apt/archives/*.deb", "/boot/firmware/*")


class Stop(Exception):
    """A reason a person can read."""


def part(disk, number):
    return f"{disk}p{number}" if disk[-1].isdigit() else f"{disk}{number}"


def must(run, why, *command, **more):
    done = run(*command, **more)
    if done.returncode:
        raise Stop(why)
    return done


def room(run, disk, start):
    """Sectors for the last part. This kind of drive map ends at 2 TB; what is beyond stays unused."""
    if run("blockdev", "--getss", disk).stdout.strip() != "512":
        raise Stop("A Raspberry Pi cannot start from that kind of drive. Use another one.")
    end = min(int(run("blockdev", "--getsz", disk).stdout), 2 ** 32 - 1)
    return (end - start) // 8192 * 8192


def let_go(run, disk, mounts):
    for place in mounts:
        if run("umount", place).returncode:
            raise Stop("That drive is in use. Close the windows that show its files, then try again.")
    run("wipefs", "-a", *[p for p in (disk,) if Path(p).exists()])


def settle(run, disk):
    run("partprobe", disk)
    run("udevadm", "settle")
    for _ in range(40):
        if Path(part(disk, 2)).exists():
            return
        time.sleep(.25)
    raise Stop("The kit cannot see the new parts of that drive. Unplug it, plug it in again, and start over.")


class Mounted:
    def __init__(self, run, device):
        self.run, self.device = run, device

    def __enter__(self):
        self.place = Path(tempfile.mkdtemp(prefix="kit-care-new-", dir="/run"))
        if self.run("mount", self.device, self.place).returncode:
            self.place.rmdir()
            raise Stop("The kit could not open the drive after writing it. The drive may be bad.")
        return self.place

    def __exit__(self, *_):
        for _ in range(60):
            if self.run("umount", self.place).returncode == 0:
                self.place.rmdir()
                return
            time.sleep(1)


def own_id(run, disk):
    """Every written drive gets its own ID. With the one from the system image, two of them on one kit would be mixed up."""
    old, new = must(run, "The drive could not be prepared.", "sfdisk", "--disk-id", disk).stdout.strip().removeprefix("0x"), secrets.token_hex(4)
    changed = 0
    for number, name in ((1, "cmdline.txt"), (2, "etc/fstab")):
        with Mounted(run, part(disk, number)) as top:
            text = (top / name).read_text()
            changed += text.count(f"PARTUUID={old}-")
            (top / name).write_text(text.replace(f"PARTUUID={old}-", f"PARTUUID={new}-"))
    if changed != 3:
        raise Stop("The system image is not as expected, so this drive would not start.")
    must(run, "The drive could not be prepared.", "sfdisk", "--no-reread", "--disk-id", disk, "0x" + new)
    settle(run, disk)


def amount(size):
    return f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB" if size >= 1e7 else f"{size / 1e6:.1f} MB"


class Meter:
    """Says how much is done, how fast it goes, and how long it still takes, from what went through in the last seconds."""

    def __init__(self, whole):
        self.whole, self.past = max(whole, 1), []

    def part(self, have, top=99):
        return min(top, max(0, int(have * 100 // self.whole)))

    def say(self, have):
        now = time.monotonic()
        if self.past and have < self.past[-1][1]:
            self.past = []                                    # It started over
        self.past = [p for p in self.past if now - p[0] < 12] or self.past[-1:]
        self.past.append((now, have))
        words, took, went = [f"{amount(min(have, self.whole))} of {amount(self.whole)}"], now - self.past[0][0], have - self.past[0][1]
        if took >= 3 and went > 0:
            words += [amount(went * 1 / took) + " per second", self.left(max(0, self.whole - have) * took / went)]
        elif took >= 8:
            words.append("no data right now, it keeps trying")
        return " · ".join(words)

    @staticmethod
    def left(seconds):
        if seconds < 10:
            return "a few seconds left"
        if seconds < 90:
            return f"about {round(seconds / 10) * 10} seconds left"
        minutes = round(seconds / 60)
        if minutes < 60:
            return f"about {minutes} minute{'' if minutes == 1 else 's'} left"
        return f"about {minutes // 60} h {minutes % 60} min left"


class Watched:
    """While something else does the work, such as curl, look every second how much is there. size gives the bytes."""

    def __init__(self, step, text, whole, size):
        self.step, self.text, self.size, self.meter, self.stop = step, text, size, Meter(whole), Event()
        self.thread = Thread(target=self.follow, daemon=True)

    def look(self):
        try:
            have = self.size()
            self.step(self.text, self.meter.part(have), self.meter.say(have))
        except OSError:                                       # A file was renamed just now, or the page's file could not be written
            pass

    def follow(self):
        while not self.stop.wait(1):
            self.look()

    def __enter__(self):
        self.look()
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()                                    # Nothing of it may come after the next step


def flash(run, step, disk, mounts, image, user, password, installer, backup):
    """The official system, with the kit's user already made, and the offline installer already on it."""
    size = room(run, disk, 1064960)
    let_go(run, disk, mounts)
    step("Writing the system", 0)
    packed_size, done, total = os.stat(image).st_size, 0, hashlib.sha256()
    meter = Meter(packed_size)
    try:
        with open(image, "rb") as packed, lzma.open(packed) as source, open(disk, "r+b", buffering=0) as target:
            while piece := source.read(4 << 20):
                total.update(piece)
                view = memoryview(piece)
                while view:
                    view = view[target.write(view):]
                done += len(piece)
                step("Writing the system", meter.part(packed.tell()), meter.say(packed.tell()))
            os.fsync(target.fileno())
            os.posix_fadvise(target.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        step("Checking the drive")
        back, left = hashlib.sha256(), done
        with open(disk, "rb", buffering=0) as target:
            while left and (piece := target.read(min(4 << 20, left))):
                back.update(piece)
                left -= len(piece)
    except OSError:
        raise Stop("Writing stopped. The drive is bad, too small, or was unplugged.") from None
    if back.digest() != total.digest():
        raise Stop("The drive does not hold what was written to it. Use another one.")
    step("Making room on the drive")
    start = json.loads(must(run, "The drive could not be prepared.", "sfdisk", "-J", disk).stdout)["partitiontable"]["partitions"][1]["start"]
    must(run, "The drive could not be prepared.", "sfdisk", "--no-reread", "-N", "2", disk, input=f"{start}, {size + 1064960 - start}\n")
    settle(run, disk)
    root = part(disk, 2)
    if run("e2fsck", "-f", "-y", root).returncode > 1:
        raise Stop("The drive could not be prepared.")
    must(run, "The drive could not be prepared.", "resize2fs", root)
    hashed = must(run, "The drive could not be prepared.", "openssl", "passwd", "-6", "-stdin", input=password + "\n").stdout.strip()
    own_id(run, disk)
    with Mounted(run, part(disk, 1)) as boot:
        (boot / "userconf.txt").write_text(f"{user}:{hashed}\n")
    step("Putting the installer on it")
    with Mounted(run, root) as top:
        unused = top / "etc/systemd/system/systemd-networkd-wait-online.service"      # The first start would wait two minutes for it, and switches it back on unless it is blocked
        unused.unlink(missing_ok=True)
        unused.symlink_to("/dev/null")
        there = top / "opt/survival-kit-recovery"
        there.mkdir()
        installer(there)
        if backup:
            shutil.copyfile(backup, there / "3-your-settings" / Path(backup).name)
        shortcut = top / "usr/local/bin/install-survival-kit"
        shortcut.parent.mkdir(parents=True, exist_ok=True)
        shortcut.write_text('#!/bin/bash\nexec sudo bash /opt/survival-kit-recovery/2-install/install.sh\n')
        shortcut.chmod(0o755)
        shutil.rmtree(there / "1-write-the-drive", ignore_errors=True)


def used(run):
    return int(run("df", "-B1", "--output=used", "/").stdout.split()[-1]) + (1 << 30)


def clone(run, step, disk, mounts, size, stop, start):
    """This whole kit, on another drive. stop and start hold the kit's services for the last, short pass."""
    need = int(used(run) * 1.03) + (2 << 30)
    if size < need:
        raise Stop(f"That drive is too small. This kit needs {need / 1e9:.0f} GB.")
    start_files = Path("/boot/firmware/cmdline.txt")            # Looked at before anything is erased
    if not start_files.is_file() or len(re.findall(r"root=\S+", start_files.read_text())) != 1 or not all(re.search(rf"^[^#\s]\S*\s+{place}\s", Path("/etc/fstab").read_text(), re.M) for place in ("/", "/boot/firmware")):
        raise Stop("This kit does not start in the usual way, so a copy would not start either. Nothing was changed.")
    last = room(run, disk, 1064960)
    let_go(run, disk, mounts)
    step("Preparing the drive")
    must(run, "The drive could not be prepared.", "sfdisk", "--no-reread", "-w", "always", "-W", "always", disk, input=f"label: dos\nstart=16384, size=1048576, type=c\nstart=1064960, size={last}, type=83\n")
    settle(run, disk)
    must(run, "The drive could not be prepared.", "mkfs.vfat", "-F", "32", "-n", "bootfs", part(disk, 1))
    must(run, "The drive could not be prepared.", "mkfs.ext4", "-q", "-F", "-L", "rootfs", part(disk, 2))
    names = [run("blkid", "-s", "PARTUUID", "-o", "value", part(disk, n)).stdout.strip() for n in (1, 2)]
    if not all(names):
        raise Stop("The drive could not be prepared.")
    with Mounted(run, part(disk, 2)) as top:
        rsync = ["nice", "-n", "10", "rsync", "-aHAXx", "--delete", "--numeric-ids", *[f"--exclude={s}" for s in SKIP], "/", f"{top}/"]
        whole, work = used(run), subprocess.Popen(rsync, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        meter = Meter(whole)
        while work.poll() is None:
            have = int(run("df", "-B1", "--output=used", top).stdout.split()[-1])
            step("Copying the kit", meter.part(have, 98), meter.say(have))
            time.sleep(2)
        if work.returncode not in (0, 23, 24):                  # Files that changed or went away meanwhile: the second pass has them
            raise Stop("Copying stopped. The drive is bad, or was unplugged.")
        step("Copying what changed meanwhile")
        stop()
        try:
            final = run(*rsync, timeout=3600)
        finally:
            start()
        if final.returncode not in (0, 24):
            raise Stop("Some files could not be copied, so this drive is not a complete copy.")
        for name in ("proc", "sys", "dev", "run", "tmp", "mnt", "media", "boot/firmware"):
            (top / name).mkdir(parents=True, exist_ok=True)
        (top / "tmp").chmod(0o1777)
        about = top / "var/lib/kit-care/state.json"             # The copy is not in the middle of making a copy
        if about.is_file():
            about.write_text(json.dumps({**json.loads(about.read_text()), "job": None}))
        table = (top / "etc/fstab").read_text()
        lines = []
        for line in table.splitlines():
            field = line.split()
            if len(field) > 1 and not line.startswith("#") and field[1] in ("/", "/boot/firmware"):
                line = line.replace(field[0], "PARTUUID=" + names[field[1] == "/"], 1)
            lines.append(line)
        (top / "etc/fstab").write_text("\n".join(lines) + "\n")
        with Mounted(run, part(disk, 1)) as boot:
            must(run, "The start files could not be copied.", "rsync", "-rt", "--modify-window=2", "/boot/firmware/", f"{boot}/")
            command = (boot / "cmdline.txt").read_text()
            new, count = re.subn(r"root=\S+", "root=PARTUUID=" + names[1], command)
            if count != 1:
                raise Stop("The start settings are not as expected, so this drive would not start.")
            (boot / "cmdline.txt").write_text(new)
        os.sync()
    step("Checking the drive")
    if run("e2fsck", "-f", "-n", part(disk, 2)).returncode:
        raise Stop("The finished drive has errors. Use another one.")
