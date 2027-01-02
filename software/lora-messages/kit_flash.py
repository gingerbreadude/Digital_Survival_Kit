"""Puts Meshtastic or MeshCore on a Heltec V4 that is plugged into the kit by USB. Works offline."""
import asyncio
from base64 import b64decode
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Lock, Thread, Timer
import time

from kit_firmware import FILES

log = logging.getLogger("kit-mesh.flash")
SIZE = 16 * 1024 * 1024
COPIES = 5                 # Saved copies kept for each radio
KINDS = {"meshtastic": "Meshtastic", "meshcore": "MeshCore for a phone", "meshcore_usb": "MeshCore for this kit or a computer", "meshcore_repeater": "MeshCore repeater"}
# (name, Meshtastic region, MeshCore's suggested MHz, kHz, spreading factor, coding rate, path hash mode: 1 is 2-byte)
REGIONS = {
    "us": ("United States", "US", 910.525, 62.5, 7, 5, 1),
    "ca": ("Canada", "US", 910.525, 62.5, 7, 5, 2),
    "eu": ("Europe and UK (868 MHz)", "EU_868", 869.618, 62.5, 8, 8, None),
    "au": ("Australia", "ANZ", 916.575, 62.5, 7, 7, 1),
    "nz": ("New Zealand", "ANZ", 917.375, 62.5, 7, 5, 1),
}


def region_number(region):
    from meshtastic.protobuf import config_pb2
    return config_pb2.Config.LoRaConfig.RegionCode.Value(REGIONS[region][1])


NOT_V4 = "This does not look like a Heltec V4, so the kit left it alone."


class Flasher:
    more = ""                            # Added to the note when a radio is ready

    def __init__(self, radio, core, state, default_region, firmware):
        self.firmware = firmware
        self.core = core
        self.radio, self.copies, self.default_region = radio, Path(state) / "radio-copies", default_region
        self.setup = None                 # Set by the service: the kit's channels for new radios
        self.lock, self.job = Lock(), None
        self.copies.mkdir(mode=0o700, exist_ok=True)

    @property
    def files(self):
        return self.firmware.files()

    # What the page shows ------------------------------------------------------
    def saved(self):
        found = []
        for path in self.copies.glob("*.json"):
            try:
                found.append(json.loads(path.read_text()))
            except (OSError, ValueError):
                log.warning("Unreadable saved copy: %s", path.name)
        return sorted(found, key=lambda c: c["at"], reverse=True)

    def summary(self):
        ports, links, files = self.radio.ports(), self.radio.known(), self.files
        return {"ready": bool(files), "job": self.job, "region": self.default_region(),
                "radios": [{"key": k, "name": links.get(k, {}).get("name") or "New radio", "id": k[-5:]} for k in ports],
                "kinds": [[k, KINDS[k], files[k]["version"]] for k in KINDS if k in files], "firmware": self.firmware.summary(),
                "regions": [[k, r[0]] for k, r in REGIONS.items()],
                "copies": [{**c, "here": c["key"] in ports} for c in self.saved()]}

    # Operator's choices ---------------------------------------------------------
    def start(self, key, kind, region, name, backup, give=None, secret=""):
        """give: {"names", "gps", "place", "also"} for Meshtastic, or None. secret: the admin password of a repeater."""
        if kind not in KINDS or kind not in self.files:
            raise ValueError("Choose what to put on the radio.")
        if region not in REGIONS:
            raise ValueError("Choose where the radio will be used.")
        name = " ".join(name.split())
        if len(name.encode()) > 23 or not name.isprintable():
            raise ValueError("Use a name of up to 23 plain characters. Accents and emoji take more room.")
        if kind == "meshcore_repeater":
            if set(name) & set("[]\\:,?*"):
                raise ValueError("A repeater’s name cannot contain any of these: [ ] \\ : , ? *")
            if not re.fullmatch(r"[!-~]{8,15}", secret) or secret == "password":
                raise ValueError("Choose an admin password of 8 to 15 letters, numbers or symbols, without spaces.")
        give = give if kind == "meshtastic" and self.setup else None
        if give and give.get("manage") and not (self.setup.me() or {}).get("key"):
            raise ValueError("Connect the kit’s own radio once before you let the kit manage others, so it knows its key.")
        if give and (give["names"] or give["place"]):
            _, main, more = self.setup.pick(give["names"], give["place"], give["also"])
            if any(n not in give["names"] for n in [give["place"], *give["also"]] if n):
                raise ValueError("Tick the channels that should get its location too.")
            home = self.radio.saved().get("region")
            if home and region_number(region) != home:
                raise ValueError("The kit’s channels only work in the region the kit’s own radio is set to.")
        self.begin(key, KINDS[kind], lambda: self.install(key, kind, region, name, backup, give, secret))

    def restore(self, copy_id):
        copy = next((c for c in self.saved() if c["id"] == copy_id), None)
        if copy is None:
            raise ValueError("That saved copy is gone.")
        self.begin(copy["key"], "Saved copy", lambda: self.put_back(copy))

    def delete(self, copy_id):
        if self.active():
            raise ValueError("Wait for the radio to finish.")
        if not any(c["id"] == copy_id for c in self.saved()):
            raise ValueError("That saved copy is gone.")
        self.drop(copy_id)

    def drop_firmware(self, pick):
        if self.active():
            raise ValueError("Wait for the radio to finish.")
        self.firmware.delete(pick)

    def dismiss(self):
        with self.lock:
            if not self.active():
                self.job = None

    def active(self):
        return bool(self.job and self.job["state"] == "working")

    def drop(self, copy_id):
        for end in (".json", ".bin.gz"):
            (self.copies / (copy_id + end)).unlink(missing_ok=True)

    def begin(self, key, what, work):
        with self.lock:
            if self.active():
                raise ValueError("The kit is already working on a radio.")
            if key not in self.radio.ports():
                raise ValueError("Plug that radio into the kit by USB first.")
            self.job = {"key": key, "what": what, "state": "working", "step": "Getting the radio ready", "percent": None, "wrote": False, "note": ""}
            self.radio.flashing = key
        self.radio.wake.set()
        self.core.wake.set()

        def run():
            try:
                self.more = ""
                note = work() + self.more
                self.job = {**self.job, "state": "done", "note": note, "percent": None}
                log.info("Flashing finished: %s", what)
            except Exception as error:
                log.warning("Flashing failed: %s: %s", type(error).__name__, error, exc_info=not isinstance(error, ValueError))
                why = str(error) if isinstance(error, ValueError) else "The radio stopped responding."
                more = " It will not work until you flash it again or put a saved copy back. Both are safe to repeat." if self.job["wrote"] else " Nothing on the radio was changed."
                self.job = {**self.job, "state": "failed", "note": why + more, "percent": None}
            finally:
                self.radio.flashing = None
                self.radio.wake.set()
        Thread(target=run, daemon=True).start()

    # Working with the radio -----------------------------------------------------
    def step(self, text):
        self.job = {**self.job, "step": text, "percent": None}

    def port(self, seconds=25):
        """The radio's port. It disappears for a moment whenever the radio restarts."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            port = self.radio.ports().get(self.job["key"])
            if port and os.access(port, os.R_OK | os.W_OK):
                return port
            time.sleep(.5)
        raise ValueError("The radio is no longer plugged in.")

    def tool(self, *command, after="no-reset", limit=300):
        """Run Espressif's esptool, following its progress."""
        process = subprocess.Popen([sys.executable, "-m", "esptool", "--chip", "esp32s3", "--port", self.port(), "--after", after, *map(str, command)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"})
        watchdog, output = Timer(limit, process.kill), b""
        watchdog.start()
        try:
            while part := os.read(process.stdout.fileno(), 4096):
                output += part
                shown = re.findall(rb"(\d{1,3})(?:\.\d+)? ?%", output[-400:])
                if shown:
                    self.job = {**self.job, "percent": min(int(shown[-1]), 100)}
            code = process.wait()
        finally:
            watchdog.cancel()
            process.stdout.close()
        text = output.decode(errors="replace")
        if code:
            log.warning("esptool %s: %s", command[0], " | ".join(text.replace("\r", "\n").splitlines()[-3:]))
            raise OSError("esptool failed")
        return text

    def release(self):
        """Wait until the Messages service lets go of the radio, then make sure it is a Heltec V4."""
        end = time.monotonic() + 100
        while self.job["key"] in (self.radio.link, self.radio.trying, self.radio.lent) and time.monotonic() < end:
            time.sleep(.3)
        self.step("Checking the radio")
        for attempt in range(4):
            time.sleep(2)
            try:
                text = self.tool("flash-id", limit=40)
                break
            except OSError:
                if attempt == 3:
                    raise ValueError("The radio did not answer. Unplug it, hold its PRG button while you plug it back in, let go, then try again.") from None
        memory = re.search(r"PSRAM (\d+)MB", text)
        if "ESP32-S3" not in text or not re.search(r"flash size: 16MB", text) or not memory or memory[1] not in ("2", "8"):
            raise ValueError(NOT_V4)
        return "v4" if memory[1] == "2" else "r8"

    def back_up(self):
        self.step("Saving a copy of the radio")
        key, link = self.job["key"], self.radio.known().get(self.job["key"], {})
        copy_id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        with tempfile.TemporaryDirectory(dir=self.copies) as work:
            image = Path(work) / "image"
            self.tool("read-flash", 0, hex(SIZE), image)
            data = image.read_bytes()
        if len(data) != SIZE:
            raise ValueError("The copy was incomplete.")
        kind = contents(data)
        if kind == "Blank":
            return
        try:
            with gzip.open(self.copies / (copy_id + ".bin.gz"), "wb", compresslevel=3) as out:
                out.write(data)
            (self.copies / (copy_id + ".json")).write_text(json.dumps({"id": copy_id, "key": key, "at": time.time(), "kind": kind,
                                                                       "name": link.get("name") or "New radio", "sha256": hashlib.sha256(data).hexdigest()}))
        except OSError:
            self.drop(copy_id)
            raise ValueError("The kit could not save the copy. Its storage may be full.") from None
        for old in [c for c in self.saved() if c["key"] == key][COPIES:]:
            self.drop(old["id"])

    def parts(self, kind, board):
        """[offset, file, ...] with every file checked first."""
        found = []
        entry = self.files[kind]
        folder = Path(entry.get("folder", FILES))
        for offset, name, digest in entry[board]:
            try:
                data = (folder / name).read_bytes()
            except OSError:
                data = b""
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("The kit’s firmware files are damaged.")
            found += [offset, folder / name]
        return found

    def install(self, key, kind, region, name, backup, give=None, secret=""):
        board = self.release()
        core, repeater = kind != "meshtastic", kind == "meshcore_repeater"
        first, second = self.parts("meshcore_usb" if kind == "meshcore" else kind, board), self.parts(kind, board) if kind == "meshcore" else None
        if backup:
            self.back_up()
        self.step("Erasing the radio")
        self.job = {**self.job, "wrote": True}
        self.tool("erase-flash")
        self.step(f"Writing {'MeshCore' if core else 'Meshtastic'}")
        self.tool("write-flash", *first, after="hard-reset")
        self.step("Setting it up")
        # MeshCore starts on European frequencies. The computer version is set up by USB first, and the phone version keeps those settings.
        node, shown = self.set_up_repeater(REGIONS[region], name, secret) if repeater else self.set_up_core(REGIONS[region], name) if core else self.set_up_meshtastic(REGIONS[region], name, give)
        if second:
            self.step("Writing the phone version")
            self.tool("write-flash", *second, after="hard-reset")
        self.radio.update(key, name=shown[:40], node=node, auto=not second and not repeater, broken=False, mesh="meshcore_repeater" if repeater else "meshcore_phone" if second else "meshcore" if core else "")
        self.core.fails.pop(key, None)
        self.core.later.pop(key, None)
        if not core and give and give["names"]:
            return f"{shown} is ready, with {', '.join(give['names'])}" + (f". Its GPS is on and it shares its location on {give['place']}" if give["gps"] and give["place"] else "") + ". You can unplug it and take it with you."
        if not core:
            return f"{shown} is ready. The kit now connects to it. To add the kit’s private channels, use “Give a radio the private channels”."
        if repeater:
            return (f"{shown} is ready and repeats MeshCore messages for everyone in range. Unplug it and place it as high as you can, with its antenna and power. "
                    "To manage it by radio, log in to it from the MeshCore phone app with the admin password you chose.")
        return f"{shown} is ready. " + ("Unplug it, then pair it in the MeshCore phone app with the PIN on its screen." if second
                                        else "The kit now connects to it. To talk with Meshtastic, use “Link Meshtastic and MeshCore”.")

    def put_back(self, copy):
        self.release()
        try:
            data = gzip.decompress((self.copies / (copy["id"] + ".bin.gz")).read_bytes())
        except (OSError, EOFError):
            data = b""
        if hashlib.sha256(data).hexdigest() != copy["sha256"]:
            raise ValueError("That saved copy is damaged.")
        self.step("Putting the saved copy back")
        self.job = {**self.job, "wrote": True}
        with tempfile.TemporaryDirectory(dir=self.copies) as work:
            image = Path(work) / "image"
            image.write_bytes(data)
            self.tool("write-flash", 0, image, after="hard-reset", limit=400)
        tastic = copy["kind"] == "Meshtastic"
        self.radio.update(copy["key"], name=copy["name"], auto=tastic or copy["kind"] == "MeshCore", broken=False, mesh="" if tastic else copy["kind"].lower().replace(" ", "_"))
        return f"{copy['name']} is back as it was when the copy was made."

    def tries(self, work):
        """A new radio needs a while for its first start."""
        for attempt in range(5):
            time.sleep(4)
            try:
                return work(self.port())
            except (Exception, SystemExit) as error:   # The Meshtastic library can raise either
                log.info("Set-up attempt %s: %s: %s", attempt + 1, type(error).__name__, error)
        raise ValueError("The firmware is on the radio, but setting it up failed.")

    def set_up_meshtastic(self, region, name, give=None):
        from meshtastic.protobuf import config_pb2
        from meshtastic.serial_interface import SerialInterface
        wanted = config_pb2.Config.LoRaConfig.RegionCode.Value(region[1])
        if give:
            from kit_setup import card, put_key, write

        def look(port, change):
            iface = SerialInterface(port, timeout=30)
            try:
                node, user = iface.localNode, iface.getMyNodeInfo()["user"]
                right = node.localConfig.lora.region == wanted and (not name or user["longName"] == name) and (not give or self.setup.ready(node, give["names"], give["gps"]))
                if change and not right and give:
                    changed = self.setup.prepare_new(node, give["names"], give["gps"], give["place"], give["also"], give.get("zone", "default"))
                    node.localConfig.lora.region = wanted
                    write(node, changed, ["position", "device", "lora"], self.setup.me(), name)
                    time.sleep(2)
                elif change and not right:
                    node.beginSettingsTransaction()
                    if name:
                        node.setOwner(name)
                    node.localConfig.lora.region = wanted
                    node.writeConfig("lora")
                    node.commitSettingsTransaction()
                    time.sleep(2)
                elif not right:
                    raise OSError("the settings were not kept")
                if give and not change:
                    self.setup.keep_zone(user["id"], give.get("zone") or "default", node.localConfig.device.tzdef)
                if give and give["names"] and not change:
                    self.setup.wait_for(people=[card(iface.myInfo.my_node_num, user)])
                return user["id"], user["longName"]
            finally:
                Thread(target=self.radio.quiet_close, args=(iface,), daemon=True).start()
                time.sleep(1)

        def allow(port, change):
            """Afterward, because a new radio only makes its own keys once it has a region."""
            iface = SerialInterface(port, timeout=30)
            try:
                key = b64decode(self.setup.me()["key"])
                if put_key(iface.localNode, key):
                    if not change:
                        raise OSError("the key was not kept")
                    write(iface.localNode, configs=["security"], person=self.setup.me())
                    time.sleep(1)
                    iface.localNode.reboot(2)          # Reading it back before a restart would only show what was sent
                    time.sleep(10)
                elif not change:
                    self.setup.allowed(iface)
            finally:
                Thread(target=self.radio.quiet_close, args=(iface,), daemon=True).start()
                time.sleep(1)
        self.tries(lambda port: look(port, True))
        ready = self.tries(lambda port: look(port, False))
        if give and give.get("manage"):
            self.step("Letting the kit manage it")
            try:
                self.tries(lambda port: allow(port, True))
                self.tries(lambda port: allow(port, False))
                self.more = " This kit can manage it by radio."
            except ValueError:                         # The radio itself is fine
                self.more = " It does not let the kit manage it yet. Plug it in again and allow that under “Manage radios from the kit”."
        return ready

    def set_up_repeater(self, region, name, secret):
        """A repeater is set up with typed commands. Nothing it answers is logged, because it repeats the password."""
        from serial import Serial
        _, _, mhz, khz, spread, rate, path = region

        def talk(port, change):
            with Serial(port, 115200, timeout=.2, write_timeout=5) as line:
                def ask(command, answers=True):
                    line.write(command.encode() + b"\r")
                    end, heard = time.monotonic() + 6, b""
                    while answers and time.monotonic() < end:
                        heard += line.read(256)
                        found = re.search(rb"  -> ([^\r\n]*)\r?\n", heard)
                        if found:
                            return found[1].decode(errors="replace").removeprefix("> ").strip()
                    if answers:
                        raise OSError("the repeater did not answer")

                def tell(command, wanted="OK"):
                    if not ask(command).startswith(wanted):
                        raise OSError("a setting was refused")
                line.write(b"\r")                       # Ends anything half typed
                time.sleep(.5)
                line.reset_input_buffer()
                if change:
                    if name:
                        tell(f"set name {name}")
                    if path:
                        tell(f"set path.hash.mode {path}")
                    if ask(f"password {secret}") != f"password now: {secret}":
                        raise OSError("the password was refused")
                    tell(f"set radio {mhz},{khz},{spread},{rate}")
                    ask("reboot", False)
                    time.sleep(1)
                    return None
                have = [float(x) for x in ask("get radio").split(",")]
                shown = ask("get name")
                if len(have) != 4 or abs(have[0] - mhz) > .002 or abs(have[1] - khz) > .1 or have[2] != spread or have[3] != rate or name and shown != name:
                    raise OSError("the settings were not kept")
                ask(f"time {int(time.time())}")
                return "core:" + ask("get public.key").lower()[:12], shown
        self.tries(lambda port: talk(port, True))
        return self.tries(lambda port: talk(port, False))

    def set_up_core(self, region, name):
        from meshcore import EventType, MeshCore
        _, _, mhz, khz, spread, rate, path = region

        async def work(port):
            core = await asyncio.wait_for(MeshCore.create_serial(port, 115200), 15)
            if core is None:
                raise OSError("no answer")
            try:
                steps = [core.commands.set_radio(mhz, khz, spread, rate)]
                steps += [core.commands.set_name(name)] if name else []
                steps += [core.commands.set_path_hash_mode(path)] if path else []
                for step in steps:
                    if (await step).type == EventType.ERROR:
                        raise OSError("a setting was refused")
                info = (await core.commands.send_appstart()).payload
                if abs(info["radio_freq"] - mhz) > .002 or info["radio_sf"] != spread or name and info["name"] != name:
                    raise OSError("the settings were not kept")
                return "core:" + info["public_key"][:12], info["name"]
            finally:
                await core.disconnect()
        return self.tries(lambda port: asyncio.run(asyncio.wait_for(work(port), 40)))


def contents(data):
    """What a copy of a radio's memory holds."""
    program = data[0x10000:0x650000]
    if not program[:0x40000].strip(b"\xff"):
        return "Blank"
    core, tastic = program.count(b"meshcore"), program.count(b"meshtastic")
    return "Other firmware" if core == tastic else "Meshtastic" if tastic > core else "MeshCore repeater" if b"Repeater ID: " in program else "MeshCore"
