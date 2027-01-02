"""Makes the offline installer: everything to turn a blank Raspberry Pi into this kit without internet. Used by kit-care, as root.

It holds the system image, a program to write it, the system packages, and the kit's programs. No messages, keys, codes or passwords:
those are only in the configuration backup, which is locked with a password."""
import hashlib
import json
import lzma
import mmap
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from kit_drive import Watched

IMAGE = "2026-06-18-raspios-trixie-arm64.img.xz"               # The system this kit was built on. The packages are chosen to fit it
IMAGER = "https://github.com/raspberrypi/rpi-imager/releases/download/v2.1.0/"
FETCH = {      # name: address, SHA-256, size, folder
    IMAGE: ("https://downloads.raspberrypi.com/raspios_arm64/images/raspios_arm64-2026-06-19/" + IMAGE, "123287c05f27b0eebd8f65456f6369b8f6635fa50a3d440a4f9f6223bf58c8e2", 1344722248),
    "imager_2.1.0.exe": (IMAGER + "imager_2.1.0.exe", "4833209595c89ef260ab20b2d5d61a5d06db97c6da20b1bded893318f80bdf95", 23361456),
    "imager_2.1.0.dmg": (IMAGER + "imager_2.1.0.dmg", "3632c03a55bf31a3d061ce344a70f4bdd5a86104e01605fae4ec2e6a8001a8b8", 26551298),
    "imager_2.1.0_amd64.AppImage": (IMAGER + "imager_2.1.0_amd64.AppImage", "92d3abad09947ac7f65020c984725166ac609a44074be26bc5fff88b8a3e6234", 32123384),
}
PACKAGES = ("nginx apache2-utils avahi-daemon gpsd gpsd-tools chrony kiwix-tools ffmpeg python3-flask python3-qrcode python3-waitress python3-numpy python3-venv python3-smbus2 python3-gpiozero "
            "python3-rpi-lgpio python3-serial acl unzip curl ca-certificates zstd gnupg openssl nftables iw dnsmasq-base sqlite3 libfftw3-single3 mkvtoolnix chromium bind9-dnsutils tcpdump vim libusb-1.0-0 fonts-noto-color-emoji").split()
LOCAL = ("librtlsdr0_*.deb", "rtl-sdr_*.deb")                   # The build that knows the RTL-SDR Blog V4. Debian's own does not
UNITS = "survival-kit-radio kiwix kit-map-admin kit-downloads kit-video kit-board kit-clock kit-health kit-gps-position pi-fan-control".split()
BASE = [f"etc/systemd/system/{u}.service" for u in UNITS] + """etc/chrony/conf.d/kit-gnss.conf etc/default/gpsd etc/udev/rules.d/72-kit-gps-pps.rules etc/udev/rules.d/98-kit-sdr.rules etc/udev/rules.d/99-survival-radio.rules
 etc/nginx/sites-available/survival-kit etc/NetworkManager/dnsmasq-shared.d/survival-kit.conf usr/local/bin/kit_library_download.py usr/local/bin/kiwix-manager.py usr/local/bin/pi-fan-control.sh
 usr/local/sbin/kit-backup usr/local/sbin/kit-admin-reset-password usr/local/sbin/kit-refresh-guest-guide usr/local/lib/kit-gps opt/kit-clock opt/kit-video var/www/survival-kit
 opt/kit-mesh/bin opt/kit-mesh/kit_sdr.py opt/kit-mesh/kit_relay.py opt/kit-mesh/kit_survey.py opt/kit-mesh/patch_sdr.py""".split()
SKIP = re.compile(r"(^|/)__pycache__(/|$)|\.pmtiles$|\.zim$|/topo/[^/]*\.pdf$|\.(backup-|before-)|\.bak(-|$)|/SDR_Recordings/|/start/wifi\.svg$|/trust/info\.json$|/\.adding-")
RADIO_SKIP = re.compile(r"^(data|recordings|.*rollback.*|__pycache__|test_.*|.*\.before-.*)$")
KIT_SKIP = re.compile(r"^(__pycache__|dev\.py)$")
NO_CODE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 80"><text x="10" y="45" font-size="16" fill="#888">Not made yet: sudo kit-refresh-guest-guide</text></svg>'


class Stop(Exception):
    """A reason a person can read."""


def digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stream(old, new, tell):
    """Copies a large file and returns its SHA-256. The new file gets its name only when it is complete."""
    part, total, done = new.with_name(".part-" + new.name[-200:]), hashlib.sha256(), 0
    with open(old, "rb") as source, open(part, "wb") as target:
        while piece := source.read(8 << 20):
            total.update(piece)
            target.write(piece)
            done += len(piece)
            tell(done)
        target.flush()
        os.fsync(target.fileno())
    if part.stat().st_size != done:
        raise OSError("The copy is not complete.")
    about = old.stat()
    os.utime(part, (about.st_atime, about.st_mtime))
    part.replace(new)
    return total.hexdigest()


def about_size(store):
    """What the installer needs: the last one's real size, or a good guess."""
    try:
        return json.loads((store / "size.json").read_text())
    except (OSError, ValueError):
        return sum(size for _, _, size in FETCH.values()) + (900 << 20)


TRIES, WAIT = 6, 10                                             # In a row without one more byte; seconds between


def last_set(store):
    """The packages of the last installer that was complete: {file name: SHA-256}."""
    try:
        found = json.loads((store / "packages.json").read_text())
        return found if found and all((store / "packages" / n).is_file() and "/" not in n for n in found) else {}
    except (OSError, ValueError, TypeError):
        return {}


def offline(store):
    """Could the installer be made now, without internet?"""
    return bool(last_set(store)) and all((store / n).is_file() and (store / n).stat().st_size == size for n, (_, _, size) in FETCH.items())


def mark(path):
    about = path.stat()
    return [about.st_size, about.st_mtime_ns]


def parts(store):
    """Every stored file that the installer needs, with the checksum it must have: {path: (what it is, SHA-256 or nothing if none is known)}."""
    found = {store / n: ("the system image" if n == IMAGE else "the program that writes a drive", right) for n, (_, right, _) in FETCH.items()}
    try:
        kept = json.loads((store / "packages.json").read_text())
        found.update({store / "packages" / n: ("a system package", right) for n, right in kept.items() if "/" not in n})
    except (OSError, ValueError, AttributeError):
        kept = {}
    if not kept:
        found[store / "packages.json"] = ("the list of system packages", "")
    return found


def bootstrap(root):
    """Was this kit set up by software/bootstrap? Its base system is not the one this installer rebuilds."""
    return (Path(root) / "home/kit-admin/sdr-interface").is_dir()


def only_own(root):
    if bootstrap(root):
        raise Stop("This is not available on a kit that was set up with the public bootstrap. Use a clone or a configuration backup, and keep a copy of the bootstrap.")


def ready(store):
    """How far the offline installer can be trusted right now, without reading every file. stage: missing, stored (never checked, or changed since),
    checked (every checksum is right) or tested (the installation also passed a trial run)."""
    if bootstrap(os.environ.get("KIT_CARE_ROOT", "/")):            # There is none for it, so the page says nothing about it
        return None
    want, problems = parts(store), []
    for path, (what, _) in want.items():
        size = FETCH[path.name][2] if path.name in FETCH and path.parent == store else None
        if not path.is_file():
            problems.append({"name": path.name, "what": what, "why": "missing"})
        elif size is not None and path.stat().st_size != size:
            problems.append({"name": path.name, "what": what, "why": "not complete"})
    try:
        last = json.loads((store / "checked.json").read_text())
        same = {str(p.relative_to(store)): mark(p) for p in want if p.is_file()} == last["files"]
    except (OSError, ValueError, KeyError, TypeError):
        last, same = {}, False
    if same:
        problems += [p for p in last.get("problems", []) if p["name"] not in [q["name"] for q in problems]]
    stage = "missing" if problems else "stored" if not same else "tested" if last.get("trial") else "checked"
    return {"stage": stage, "at": last.get("at") if same else None, "problems": problems[:100], "count": len(want), "trial": bool(last.get("trial")) if same else None}


def trial(work, source, debs, get):
    """Would these packages install on an empty system, without internet? apt works it out with the package list of the system image, and installs nothing."""
    state = work / f"trial-{time.monotonic_ns()}"
    for name in ("lists/partial", "archives/partial"):
        (state / name).mkdir(parents=True)
    (state / "status").write_bytes(lzma.decompress((source / "recovery/image.status.xz").read_bytes()))
    done = get("apt-get", "-s", "-q", "-o", "Debug::NoLocking=1", "-o", "Dir::Etc::sourcelist=/dev/null", "-o", "Dir::Etc::sourceparts=/dev/null", "-o", f"Dir::State={state}", "-o", f"Dir::State::lists={state}/lists",
               "-o", f"Dir::State::status={state}/status", "-o", f"Dir::Cache={state}", "-o", f"Dir::Cache::archives={state}/archives", "install", *debs)
    return done.returncode == 0


def verify(root, work, store, step, get):
    """Reads every stored file and compares its checksum, then makes the trial run. Writes down what it found."""
    only_own(root)
    want, problems, files, done = parts(store), [], {}, 0
    step("Reading the stored parts", 0)
    whole = sum(p.stat().st_size for p in want if p.is_file()) or 1
    for path, (what, right) in want.items():
        if not path.is_file():
            problems.append({"name": path.name, "what": what, "why": "missing"})
            continue
        files[str(path.relative_to(store))] = mark(path)
        try:
            fine = digest(path) == right
        except OSError:                                         # The drive cannot read it
            fine = False
        if not fine:
            problems.append({"name": path.name, "what": what, "why": "damaged"})
        done += path.stat().st_size
        step("Reading the stored parts", done * 100 // whole)
    passed = False
    try:
        source = Path((root / "opt/kit-mesh/source").read_text().strip())
        own = drivers(source, next((Path("/home") / p.name for p in Path("/home").glob("*") if (p / "sdr-interface").is_dir()), source))
    except (OSError, Stop):
        problems.append({"name": "rtl-sdr", "what": "the radio driver", "why": "missing"})
        own = []
    if not problems:
        step("Trying the installation")
        try:
            passed = trial(work, source, [p for p in want if p.parent.name == "packages"] + own, get)
        except (OSError, lzma.LZMAError):
            pass
    store.mkdir(mode=0o755, parents=True, exist_ok=True)
    draft = store / "checked.json.new"
    draft.write_text(json.dumps({"at": time.time(), "files": files, "problems": problems, "trial": passed}))
    draft.replace(store / "checked.json")
    return ready(store)


def discard_damaged(store, step):
    """Removes stored downloads whose checksum is wrong, so they are downloaded again. A damaged one is of no use."""
    step("Checking what is stored")
    for path, (_, right) in parts(store).items():
        if right and path.is_file() and path.parent.name == "packages":
            try:
                fine = digest(path) == right
            except OSError:
                fine = False
            if not fine:
                path.unlink()


def drivers(source, home):
    own = []
    for pattern in LOCAL:
        found = sorted([*(source / "pkgs").glob(pattern), *home.glob(pattern)])
        if not found:
            raise Stop("The radio driver's package is missing from the kit.")
        own.append(found[-1])
    return own + sorted((source / "pkgs").glob("ntfy.deb"))[-1:] + sorted([*(source / "pkgs").glob("sdrpp*.deb"), *(home / "Downloads").glob("sdrpp*.deb")])[:1]


def fetch(store, step, get):
    """The system image and the program that writes it, from their makers. Kept, so this needs the internet only once."""
    store.mkdir(mode=0o755, parents=True, exist_ok=True)
    for name, (address, right, size) in FETCH.items():
        there = store / name
        if there.exists() and there.stat().st_size == size and digest(there) == right:
            continue
        part = store / (name + ".part")
        if part.exists() and part.stat().st_size > size:
            part.unlink()
        got, fails = 0, 0                                        # Wi-Fi may change access points on the way. Each try continues where the last one stopped
        with Watched(step, "Downloading the system image" if name == IMAGE else "Downloading the program that writes it", size, lambda: part.stat().st_size if part.exists() else 0):
            while get("curl", "-fsSL", "--connect-timeout", "20", "--speed-limit", "1000", "--speed-time", "45", "-C", "-", "-o", part, address).returncode and not (part.exists() and part.stat().st_size == size):
                now = part.stat().st_size if part.exists() else 0
                fails, got = 1 if now > got else fails + 1, max(got, now)
                if fails >= TRIES:
                    raise Stop("The kit could not download what a blank drive needs. Check its internet connection, then try again: it continues where it stopped.")
                time.sleep(WAIT)
        step("Checking the download")
        if digest(part) != right:
            part.unlink()
            raise Stop(f"{name} does not match its published checksum, so it was deleted. Try again.")
        part.replace(there)


def packages(root, work, source, store, home, step, get):
    """The packages that a fresh system lacks, with everything they need, chosen by apt itself."""
    step("Collecting system packages")
    state = work / "apt"
    (state / "lists/partial").mkdir(parents=True)
    (state / "none/partial").mkdir(parents=True)
    keep = store / "packages"
    (keep / "partial").mkdir(parents=True, exist_ok=True)
    (state / "status").write_bytes(lzma.decompress((source / "recovery/image.status.xz").read_bytes()))
    for old in (root / "var/lib/apt/lists").glob("*_*"):
        if old.is_file():
            shutil.copy2(old, state / "lists")                  # With its date. Otherwise the servers say there is nothing newer
    own = drivers(source, home)
    apt = ["apt-get", "-y", "-q", "-o", "Debug::NoLocking=1", "-o", f"Dir::State={state}", "-o", f"Dir::State::lists={state}/lists", "-o", f"Dir::State::status={state}/status", "-o", f"Dir::Cache={state}",
           "-o", f"Dir::Cache::archives={keep}", "-o", "APT::Sandbox::User=" + ("root" if os.geteuid() == 0 else ""), "-o", "Acquire::Retries=5"]
    get(*apt, "update")                                         # Without internet, the lists from the last update do
    want = ["install", "--no-install-recommends", *PACKAGES, *own]
    def earlier(why):
        """Without internet, the packages of the last complete installer do. They are a little older, but they fit together."""
        kept = last_set(store)
        if not kept or any(digest(keep / n) != right for n, right in kept.items()):
            raise Stop(why)
        step("Using the packages from last time")
        return [keep / n for n in kept] + own
    said = get(*apt, "-o", f"Dir::Cache::archives={state}/none", "--print-uris", *want)      # An empty folder: apt does not name what it already has
    if said.returncode:
        return earlier("The packages for a new kit do not fit together right now. Look for updates, then try again. Details are in /var/log/kit-care.log.")
    names = [line.split()[1] for line in said.stdout.splitlines() if re.match(r"'https?:", line)]
    sizes = {found[1]: int(found[2]) for line in said.stdout.splitlines() if re.match(r"'https?:", line) and len(found := line.split()) > 2 and found[2].isdigit()}
    need = {n: size for n, size in sizes.items() if not (keep / n).exists()}
    have = lambda: sum(p.stat().st_size for n in need for p in (keep / n, keep / "partial" / n) if p.exists())
    if need:
        with Watched(step, "Downloading system packages", sum(need.values()), have):
            failed = get(*apt, "--download-only", *want).returncode
    else:
        failed = get(*apt, "--download-only", *want).returncode
    if failed:
        return earlier("The kit could not download the packages. Connect it to the internet and try again.")
    chosen = [keep / n for n in names]
    if not chosen:
        raise Stop("The packages for a new kit could not be listed. Try again. Details are in /var/log/kit-care.log.")
    if missing := [p.name for p in chosen if not p.exists()]:
        raise Stop(f"{len(missing)} packages are missing. Connect the kit to the internet and try again.")
    draft = store / "packages.json.new"
    draft.write_text(json.dumps({p.name: digest(p) for p in chosen}))
    draft.replace(store / "packages.json")
    for old in keep.glob("*.deb"):
        if old not in chosen:
            old.unlink()
    return chosen + own


def copy(source, target, skip):
    """A copy without what skip matches. Links stay links."""
    if source.is_symlink() or source.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
    elif source.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        shutil.copystat(source, target)
        for item in source.iterdir():
            if not skip(item):
                copy(item, target / item.name, skip)
    # Sockets and the like stay out


def secrets(root):
    """What must never be in the installer: passwords, keys and codes of this kit."""
    found = set()

    def dig(value, name=""):
        if isinstance(value, dict):
            for key, inner in value.items():
                dig(inner, str(key))
        elif isinstance(value, list):
            for inner in value:
                dig(inner, name)
        elif isinstance(value, str) and len(value) >= 8 and re.search(r"code|psk|pass|secret|key|token|auth", name, re.I) and not value.startswith(("http", "/")):
            found.add(value)
    for file in [*(root / "etc/NetworkManager/system-connections").glob("*")]:
        try:
            found |= {v for v in re.findall(r"^(?:psk|password)=(.{8,})$", file.read_text(), re.M)}
        except OSError:
            pass
    try:
        found |= {line.split(":", 1)[1].strip() for line in (root / "etc/nginx/.kiwix-users").read_text().splitlines() if ":" in line}
    except OSError:
        pass
    for folder in ("kit-mesh", "kit-login", "kit-tv", "kit-network"):
        for file in (root / "var/lib" / folder).glob("*.json"):
            try:
                dig(json.loads(file.read_text()))
            except (OSError, ValueError):
                pass
    for file in (root / "etc/nginx/kit-tls").rglob("key.pem"):
        try:
            found |= {line for line in file.read_text().splitlines() if len(line) > 40 and "-----" not in line}
        except OSError:
            pass
    return [s.encode() for s in found]


def clean(folder, words):
    for here, _, files in os.walk(folder):
        for name in files:
            path = Path(here, name)
            if path.is_symlink() or not path.stat().st_size:
                continue
            with open(path, "rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as text:
                if any(text.find(w) >= 0 for w in words) or (path.suffix in (".pem", ".key") and text.find(b"PRIVATE KEY") >= 0 and "certifi" not in str(path) and "/venv/" not in str(path)):
                    raise Stop(f"{path.relative_to(folder)} holds a private key or password, so no installer was made.")


def guide(source, kind, about=None):
    """How to use what was made. One page that opens on any computer."""
    about = about or {}
    title = {"blank": "Rebuild the survival kit", "settings": "Put your settings back", "full": "Move the kit to a new drive", "drive": "A drive for a new Pi", "clone": "A copy of this kit"}[kind]
    text = (source / "recovery/page.html").read_text().replace("@BODY@", (source / f"recovery/{kind}.html").read_text())
    for word, value in (("TITLE", title), ("MADE", time.strftime("%Y-%m-%d")), ("IMAGE", IMAGE), ("USER", about.get("user", "")), ("HOST", about.get("host", ""))):
        text = text.replace(f"@{word}@", value)
    return text


def build(root, work, store, place, step, get, about):
    """Fills place, a folder, with the installer. get runs a command; about is {"user", "host", "wifi"}."""
    source = Path((root / "opt/kit-mesh/source").read_text().strip())
    if not (source / "install.sh").is_file():
        raise Stop("The folder with the kit's own installer is gone, so no installer can be made.")
    home = Path("/home") / about["user"]
    only_own(root)
    fetch(store, step, get)
    debs = packages(root, work, source, store, home, step, get)
    step("Collecting the kit's programs")
    base, own = work / "base", work / "own"
    for name in BASE:
        if (root / name).exists():
            copy(root / name, base / name, lambda p: SKIP.search(str(p)))
        elif "pi-fan" not in name and "dnsmasq" not in name:
            raise Stop(f"/{name} is missing from this kit, so no installer was made.")
    (base / "var/www/survival-kit/start/wifi.svg").write_text(NO_CODE)
    copy(home / "sdr-interface", own / "sdr-interface", lambda p: (p.parent == home / "sdr-interface" and RADIO_SKIP.match(p.name)) or SKIP.search(str(p)))
    copy(source, own / "kit-mesh", lambda p: KIT_SKIP.match(p.name))
    step("Checking that nothing private is in it")
    words = secrets(root)
    for folder in (base, own):
        clean(folder, words)
    write, final, setup, yours = place / "1-write-the-drive", place / "2-install", place / "2-install.new", place / "3-your-settings"
    before = place / "2-install.previous"
    if final.is_dir() is False and before.is_dir():             # The last time was cut off between the two renames at the end
        before.rename(final)
    shutil.rmtree(setup, ignore_errors=True)
    for folder in (write, yours):
        folder.mkdir(parents=True, exist_ok=True)
    there = lambda n: (write / n).is_file() and (write / n).stat().st_size == FETCH[n][2] and digest(write / n) == FETCH[n][1]
    step("Checking what is already there")
    missing = [n for n in FETCH if not there(n)]                # A good copy stays as it is
    need = sum(p.stat().st_size for p in debs) + sum(p.lstat().st_size for f in (base, own) for p in f.rglob("*") if p.is_file() and not p.is_symlink()) + (50 << 20)
    need += sum(FETCH[n][2] for n in missing)
    free = lambda: (lambda s: s.f_bavail * s.f_frsize)(os.statvfs(place))
    if free() < need:                                           # Only then the older ones make room, the oldest first
        shutil.rmtree(before, ignore_errors=True)
    if free() < need and final.is_dir():
        raise Stop(f"There is not enough free space to make a new installer beside the one that is there. Free {(need - free()) / 1e9:.1f} GB, or use another drive. The installer there was not changed.")
    (setup / "packages").mkdir(parents=True)
    sizes = lambda *folders: sum(p.lstat().st_size for f in folders for p in f.rglob("*") if p.is_file() and not p.is_symlink())
    made_of = [write / (n + ".part") for n in missing] + [setup / "base.tar.zst", setup / "kit.tar.zst"]
    with Watched(step, "Writing the installer", sum(FETCH[n][2] for n in missing) + sum(p.stat().st_size for p in debs) + sizes(base, own),
                 lambda: sum(p.stat().st_size for p in [*made_of, *(setup / "packages").glob("*.deb")] if p.exists())):
        for name in missing:
            shutil.copyfile(store / name, write / (name + ".part"))
        for deb in debs:
            shutil.copyfile(deb, setup / "packages" / re.sub(r"%[0-9a-fA-F]{2}", "_", deb.name).replace(":", "_"))
        for name, folder in (("base", base), ("kit", own)):
            if get("tar", "--zstd", "--owner=0", "--group=0", "--numeric-owner", "-cf", setup / f"{name}.tar.zst", "-C", folder, ".").returncode:
                raise Stop("The installer could not be written. The drive may be full.")
    step("Checking what was written")
    shutil.copyfile(source / "recovery/install.sh", setup / "install.sh")
    made = time.strftime("%Y-%m-%d")
    (setup / "kit.env").write_text(f"KIT_USER={about['user']}\nKIT_HOST={about['host']}\nKIT_WIFI={about['wifi']}\nKIT_MADE={made}\n")
    (setup / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.relative_to(setup)}\n" for p in sorted(setup.rglob("*")) if p.is_file() and p.name != "SHA256SUMS"))
    bad = Stop("The copy does not match what was written. Try another drive." + (" The installer that was there is still good." if final.is_dir() else ""))
    for deb in debs:                                            # Read back from the drive
        if digest(setup / "packages" / re.sub(r"%[0-9a-fA-F]{2}", "_", deb.name).replace(":", "_")) != digest(deb):
            raise bad
    for name in ("base", "kit"):
        if get("tar", "--zstd", "-tf", setup / f"{name}.tar.zst").returncode:
            raise bad
    for name in missing:
        if digest(write / (name + ".part")) != FETCH[name][1]:
            raise bad
        (write / (name + ".part")).replace(write / name)
    (write / "SHA256SUMS").write_text("".join(f"{right}  {n}\n" for n, (_, right, _) in FETCH.items()))
    os.sync()
    if final.is_dir():                                          # The new one is complete and checked. Only now the old one steps aside
        shutil.rmtree(before, ignore_errors=True)
        final.rename(before)
    setup.rename(final)
    setup = final
    (place / "START-HERE.html").write_text(guide(source, "blank", about))
    (yours / "READ-ME.html").write_text(guide(source, "settings", about))
    size = sum(p.stat().st_size for folder in (write, setup) for p in folder.rglob("*") if p.is_file())
    (store / "size.json").write_text(json.dumps(size))
    return size
