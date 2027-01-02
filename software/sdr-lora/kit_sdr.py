"""Listens to Meshtastic or MeshCore with the SDR dongle, through the rtl_lora program. It only receives.

The dongle is shared with the radio page, which always comes first: that page connects to the socket below while it
uses the dongle, and listening stops until it lets go. If either side ends, the other can carry on.

What the kit's own radio also hears is left to the radio. A packet from the dongle waits a little before it is shown,
and the radio's copy replaces it even later than that, so nothing appears twice and the bot and alerts work as usual."""
from base64 import b64decode, b64encode
from collections import OrderedDict, deque
from contextlib import closing
from hashlib import sha256
import hmac
from http.client import HTTPConnection, HTTPException
import json
import logging
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
from threading import Condition, Event, RLock, Thread
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from google.protobuf.message import DecodeError
from meshtastic.protobuf import channel_pb2, config_pb2, mesh_pb2, portnums_pb2
from meshtastic.util import DEFAULT_KEY

import kit_guard
from kit_bridge import PASSED, PIN
from kit_core import ADVERTS, PUBLIC, TAG
from kit_survey import Survey, alike
from kit_track import kit_fix

log = logging.getLogger("kit-mesh.sdr")
PROGRAM = os.environ.get("KIT_SDR_PROGRAM", str(Path(__file__).with_name("bin") / "rtl_lora"))
SOCKET = "\0" + os.environ.get("KIT_SDR_SOCKET", "kit-sdr")          # Not a file, so no folder permissions are involved
WATERFALL = os.environ.get("KIT_IQ_SOCKET", "kit-iq")                # The radio page shows what this hears, while somebody looks
RADIO_PAGE = os.environ.get("KIT_SDR_RADIO", "127.0.0.1:8092")
SETTLE = float(os.environ.get("KIT_SDR_SETTLE", "25"))                # Seconds without a LoRa radio before listening by itself, so a restarting radio does not count
HOLD = float(os.environ.get("KIT_SDR_HOLD", "12"))                    # Seconds to wait for the kit's own radio
SAVING = Path(os.environ.get("KIT_POWER_OFF", "/var/lib/kit-power/off")) / "sdr"
EVERYONE, REMEMBER, NAMES = 0xFFFFFFFF, 3600, 2000
LORA = config_pb2.Config.LoRaConfig
# Spreading factor and bandwidth (kHz) of each preset
PRESETS = {"LONG_FAST": (11, 250), "LONG_SLOW": (12, 125), "LONG_MODERATE": (11, 125), "LONG_TURBO": (11, 500), "MEDIUM_SLOW": (10, 250),
           "MEDIUM_FAST": (9, 250), "SHORT_SLOW": (8, 250), "SHORT_FAST": (7, 250), "SHORT_TURBO": (7, 500)}
# First and last MHz
REGIONS = {"US": (902, 928), "EU_868": (869.4, 869.65), "EU_433": (433, 434), "CN": (470, 510), "ANZ": (915, 928), "KR": (920, 923),
           "TW": (920, 925), "IN": (865, 867), "NZ_865": (864, 868), "TH": (920, 925)}
ODD_WIDTHS = {31: 31.25, 62: 62.5, 200: 203.125, 400: 406.25, 800: 812.5, 1600: 1625}


def preset_name(preset):
    return "LongMod" if preset == "LONG_MODERATE" else shown_name(preset)


def shown_name(preset):
    """The name the Messages page uses for a channel without its own name."""
    return "".join(part.title() for part in preset.split("_"))


def tuning(lora, first_name):
    """{"mhz", "khz", "sf"} for a radio's settings, worked out the way its firmware does. first_name: its first channel."""
    if lora.use_preset:
        preset = LORA.ModemPreset.Name(lora.modem_preset)
        if preset not in PRESETS:
            raise ValueError("The SDR cannot follow the radio’s speed setting.")
        (sf, khz), first_name = PRESETS[preset], first_name or preset_name(preset)
    else:
        sf, khz, first_name = lora.spread_factor, ODD_WIDTHS.get(lora.bandwidth, lora.bandwidth), first_name or "Custom"
        if not 7 <= sf <= 12 or not 30 < khz <= 500:
            raise ValueError("The SDR cannot follow the radio’s speed setting.")
    if lora.override_frequency:
        mhz = lora.override_frequency
    else:
        region = LORA.RegionCode.Name(lora.region)
        if region not in REGIONS:
            raise ValueError("The SDR does not know the frequencies of the radio’s region.")
        low, high = REGIONS[region]
        number = 5381
        for byte in first_name.encode():
            number = (number * 33 + byte) & 0xFFFFFFFF
        slot = (lora.channel_num - 1 if lora.channel_num else number) % max(1, int((high - low) * 1000 / khz + 1e-6))
        mhz = low + khz / 2000 + slot * khz / 1000
    return {"mhz": round(mhz + lora.frequency_offset, 4), "khz": khz, "sf": sf}


def full_key(psk):
    """A channel key as it is used on the air. Empty: not encrypted."""
    if len(psk) == 1:
        return DEFAULT_KEY[:-1] + bytes([(DEFAULT_KEY[-1] + psk[0] - 1) & 255]) if psk[0] else b""
    return psk.ljust(16 if len(psk) <= 16 else 32, b"\0") if psk else b""


def name_hash(name, key):
    found = 0
    for byte in name.encode() + key:
        found ^= byte
    return found


def read(raw, keys):
    """(sender, packet id, hops, (conversation, Data) or None) of one packet from the air, or None if it is not Meshtastic."""
    if len(raw) < 17:
        return None
    to, sender, packet = struct.unpack_from("<III", raw)
    flags, channel = raw[12], raw[13]
    if not sender or sender == EVERYONE or not packet:
        return None
    hops, opened = (flags >> 5) - (flags & 7) if flags >> 5 else None, None
    if to == EVERYONE:                                 # Messages between two other people are not the kit's business
        for conv, name, key in keys:
            if name_hash(name, key) != channel:
                continue
            body = raw[16:]
            if key:
                body = Cipher(algorithms.AES(key), modes.CTR(struct.pack("<QI", packet, sender) + bytes(4))).decryptor().update(body)
            data = mesh_pb2.Data()
            try:
                data.ParseFromString(body)
            except DecodeError:
                continue                               # Another channel with the same one-byte number
            if data.portnum in portnums_pb2.PortNum.values() and data.portnum and (not data.source or data.source == sender):
                opened = conv, data
                break
    return f"!{sender:08x}", packet, hops, opened


# MeshCore. A repeated packet has the same type and content but another path.
CORE_FIRST = {1: (910.525, 62.5, 7), 3: (869.618, 62.5, 8)}            # Usual MHz, kHz and speed where the kit's radio is set to US or EU_868


def core_hash(kind, content):
    return sha256(bytes([kind]) + content).hexdigest()[:24]


def read_core(raw, keys):
    """(hash, hops or None, what), or None if it is no MeshCore packet. what: ("text", conv, time, text), ("advert", key, name, type, place) or None."""
    if len(raw) < 3 or raw[0] >> 6:
        return None
    route, kind, at = raw[0] & 3, raw[0] >> 2 & 15, 1 if raw[0] & 3 in (1, 2) else 5
    if len(raw) <= at or raw[at] >> 6 == 3:
        return None
    hops, size = raw[at] & 63, (raw[at] >> 6) + 1
    content = raw[at + 1 + hops * size:]
    if len(raw) < at + 1 + hops * size or not content or hops * size > 64 or 11 < kind < 15:
        return None
    what = core_text(content, keys) if kind == 5 else core_advert(content) if kind == 4 else None
    return core_hash(kind, content), hops if route in (0, 1) else None, what


def core_text(content, keys):
    mac, sealed = content[1:3], content[3:]
    if not sealed or len(sealed) % 16:
        return None
    for conv, _, key in keys:
        if sha256(key).digest()[0] == content[0] and hmac.digest(key, sealed, "sha256")[:2] == mac:
            plain = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
            plain = plain.update(sealed) + plain.finalize()
            try:
                text = plain[5:].rstrip(b"\0").decode()
            except UnicodeDecodeError:
                continue
            if not plain[4] >> 2 and text.strip():             # Plain text only
                return "text", conv, int.from_bytes(plain[:4], "little"), text
    return None


def core_advert(content):
    """Only if the signature is right: an announcement proves which radio it is from."""
    if len(content) < 101:
        return None
    key, stamp, signature, rest = content[:32], content[32:36], content[36:100], content[100:]
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, key + stamp + rest)
    except (InvalidSignature, ValueError):
        return None
    flags, at, place = rest[0], 1, None
    if flags & 0x10:
        if len(rest) < 9:
            return None
        place, at = tuple(int.from_bytes(rest[i:i + 4], "little", signed=True) / 1e6 for i in (1, 5)), 9
    at += 2 * bool(flags & 0x20) + 2 * bool(flags & 0x40)
    name = "".join(c for c in rest[at:].decode("utf-8", "ignore") if c.isprintable()).strip()[:40] if flags & 0x80 else ""
    return "advert", key.hex(), name, flags & 15, place


class Listener:
    def __init__(self, radio, tracker, connect, setting, set_setting, store):
        self.radio, self.tracker, self.connect, self.setting, self.set_setting, self.store = radio, tracker, connect, setting, set_setting, store
        self.wake, self.lock, self.free, self.stopping = Event(), RLock(), Condition(RLock()), False
        self.process, self.tuned, self.started, self.errors = None, None, 0, deque(maxlen=20)
        self.holders, self.retry, self.looked, self.problem, self.state = 0, 0, 0, "", "off"
        self.alone, self.want = time.monotonic(), self.mode() == "on"         # Since when no LoRa radio is connected
        self.tune, self.keys = None, []
        self.on_text = lambda conv, name, text: None                          # One-way links listen here (kit_relay)
        self.on_place = lambda conv, node, name, lat, lon, rough: None
        self.linked, self.core = lambda: [], None
        self.seen, self.claimed, self.waiting, self.both, self.heard = OrderedDict(), OrderedDict(), [], [], deque(maxlen=5000)
        self.survey = Survey(self, self.survey_plan, self.near)
        with closing(connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS sdr_names (node TEXT PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL)")
            self.names = {row["node"]: row["name"] for row in db.execute("SELECT * FROM sdr_names")}

    # What to listen for ---------------------------------------------------------
    def net(self):
        return "core" if self.core and self.setting("sdr_net", "tastic") == "core" else "tastic"

    def choose(self, net):
        if net not in ("tastic", "core"):
            raise ValueError("Choose Meshtastic or MeshCore.")
        self.set_setting("sdr_net", net)
        self.looked = 0
        self.wake.set()

    # When to listen ----------------------------------------------------------------
    def mode(self):
        """auto: only while the kit has no LoRa radio. Kits that already pass on what the SDR hears keep listening all the time."""
        return self.setting("sdr_mode") or ("on" if self.setting("sdr", "0") == "1" and self.setting("sdr_links", "[]") != "[]" else "auto")

    def locked(self):
        """Kept for some accounts. Then the radio page cannot take the dongle away either."""
        if self.setting("sdr_lock", "0") == "1":               # A lock from before the kit kept them all in one place
            if not kit_guard.adopt("lora", "admins"):
                return True
            self.set_setting("sdr_lock", "0")
        return kit_guard.levels()["lora"] != "everyone"

    def kept(self):
        """Does the radio page have to leave the dongle alone? An override decides first: for LoRa also between two steps of a survey, and for the radio never."""
        held = kit_guard.held("lora")
        return held == "lora" if held else bool(self.process) and self.locked()

    def set_mode(self, mode):
        if mode not in ("auto", "on", "off"):
            raise ValueError("Choose when to listen.")
        self.set_setting("sdr_mode", mode)
        self.looked = 0
        self.wake.set()

    def radio_here(self):
        return bool(self.radio.iface or self.radio.flashing or self.core and self.core.link)

    def wanted(self, now):
        if self.radio_here():
            self.alone = None
        elif self.alone is None:
            self.alone = now
        if SAVING.exists():                            # Low power mode, with the SDR turned off
            return False
        mode = self.mode()
        return mode == "on" or mode == "auto" and self.alone is not None and now - self.alone >= SETTLE

    def start(self, agreed, may=()):
        """Listen now. Returns what the radio page is doing instead, if it has the dongle and nobody agreed to stop it."""
        if self.survey.on:
            raise ValueError("A LoRa survey is running. Stop it first.")
        busy = self.free_radio(agreed, may)
        if busy:
            return busy
        if self.radio_here():
            self.set_mode("on")
        else:
            self.alone = time.monotonic() - SETTLE
            self.set_mode("auto")
        return {}

    def free_radio(self, agreed, may=()):
        """Make the radio page let go of the dongle, or say what that would stop. may: the apps that this account may control."""
        use = self.radio_use()
        if use:
            if use["locked"] and use["status"] != "watching" and "radio" not in may and kit_guard.held("radio") != "lora":
                raise ValueError("The radio is in use, and its controls are locked. Unlock them on the radio page first.")
            if not agreed and use["status"] != "watching":      # Waiting for weather alerts gives way by itself
                return {"busy": True, "recording": use["recording"]}
            self.stop_radio()
        return {}

    # Which network is used most around here -------------------------------------------
    def survey_plan(self):
        """Every usual setting for the radio's region, and the kit's own if it differs."""
        region = self.radio.saved().get("region", 1)
        try:
            region_name = LORA.RegionCode.Name(region)
        except ValueError:
            region_name = ""
        low, high = REGIONS.get(region_name, (0, 0))
        own, core, plan = json.loads(self.setting("sdr_tune", "null")), (json.loads(self.setting("sdr_core", "null")) or {}).get("tune"), []
        for preset, (sf, khz) in PRESETS.items():
            if khz <= (high - low) * 1000 + 1e-6:
                tune = {"net": "tastic", **tuning(LORA(use_preset=True, modem_preset=LORA.ModemPreset.Value(preset), region=region), "")}
                plan.append({**tune, "name": "Meshtastic " + shown_name(preset), "rate": 8 if preset in ("LONG_SLOW", "LONG_MODERATE") else 5, "keys": [("pub:", preset_name(preset), DEFAULT_KEY)]})
        if region in CORE_FIRST:
            plan.append({**dict(zip(("net", "mhz", "khz", "sf"), ("core", *CORE_FIRST[region]))), "name": "MeshCore", "rate": 5, "keys": [("pub:", "", PUBLIC)]})
        for tune, net, name in ((own, "tastic", "Meshtastic"), (core, "core", "MeshCore")):
            tune = tune and {"net": net, **{k: tune[k] for k in ("mhz", "khz", "sf")}}
            if tune and not any(alike(tune, p) for p in plan):
                plan.append({**tune, "name": name + ", the kit’s own setting", "rate": 5, "keys": []})
            for p in plan:
                p["mine"] = p.get("mine", False) or alike(tune, p)
        if not plan:
            raise ValueError("Connect the kit’s Meshtastic radio once, so the SDR knows the region.")
        plan.sort(key=lambda p: not p["mine"])                     # The kit's own first
        return plan

    @staticmethod
    def near():
        """Where the kit is, within about a kilometre, to tell surveys apart."""
        fix = kit_fix()
        return [round(fix["lat"], 2), round(fix["lon"], 2)] if fix else None

    def start_survey(self, minutes, agreed, may=()):
        if SAVING.exists():
            raise ValueError("Low power mode has turned the SDR off.")
        if not os.access(PROGRAM, os.X_OK):
            raise ValueError("The program that reads LoRa is missing.")
        if self.survey.on:
            raise ValueError("A survey is already running.")
        busy = self.free_radio(agreed, may)
        if not busy:
            self.survey.start(minutes)
            self.wake.set()
        return busy

    def attach(self, core):
        """The kit's MeshCore radio: its channels, and what it hears itself."""
        self.core, shown = core, core.on_place

        def place(node, *rest):
            self.claim(node, "place")
            shown(node, *rest)
        core.on_place, core.on_heard = place, self.core_heard

    def look_core(self):
        core, first = self.core, CORE_FIRST.get(self.radio.saved().get("region", 1))
        if core.is_home() and core.slots and core.info.get("radio_freq"):
            now = {"tune": {"net": "core", "mhz": core.info["radio_freq"], "khz": core.info["radio_bw"], "sf": core.info["radio_sf"]},
                   "channels": [{"conv": c["conv"], "key": b64encode(c["secret"]).decode()} for c in core.slots]}
            if json.dumps(now) != self.setting("sdr_core", ""):
                self.set_setting("sdr_core", json.dumps(now))
        saved = json.loads(self.setting("sdr_core", "null")) or {"channels": []}
        self.keys = [(c["conv"], "", b64decode(c["key"])) for c in saved["channels"]]
        if PUBLIC not in [k[2] for k in self.keys]:
            self.keys.append(("pub:Public" + TAG, "", PUBLIC))
        self.tune = saved.get("tune") or (first and dict(zip(("net", "mhz", "khz", "sf"), ("core", *first))))

    def look(self):
        """Take the frequency and channel keys from the kit's own radio, or the last known ones while it is away."""
        core = self.net() == "core"
        if self.tune and (self.tune.get("net") == "core") != core:
            self.tune, self.keys = None, []
        if core:
            self.look_core()
            return
        if self.radio.lock.acquire(timeout=2):
            try:
                iface = self.radio.iface
                if iface and iface.localNode.channels and self.radio.is_home():
                    channels = [c for c in iface.localNode.channels if c.role != channel_pb2.Channel.Role.DISABLED]
                    lora, first = iface.localNode.localConfig.lora, next(c.settings for c in channels if c.role == channel_pb2.Channel.Role.PRIMARY)
                    tune = {**tuning(lora, first.name), "preset": LORA.ModemPreset.Name(lora.modem_preset) if lora.use_preset else ""}
                    if tune != self.tune:
                        self.set_setting("sdr_tune", json.dumps(tune))
                    keys = []
                    for c in channels:
                        name = c.settings.name or (preset_name(tune["preset"]) if tune["preset"] else "Custom")
                        shown = c.settings.name or shown_name(LORA.ModemPreset.Name(lora.modem_preset))
                        key = full_key(c.settings.psk or (b"" if c.role == channel_pb2.Channel.Role.PRIMARY else first.psk))
                        keys.append((("pub:" if len(c.settings.psk) <= 1 else "prv:") + shown, name, key))
                    self.tune, self.keys = tune, self.with_public(keys)
                    return
            finally:
                self.radio.lock.release()
        if not self.tune:
            self.tune = json.loads(self.setting("sdr_tune", "null"))
        if self.tune and not self.keys:
            self.keys = self.with_public([("prv:" + c["name"], c["name"], full_key(b64decode(c["psk"]))) for c in self.radio.saved().get("channels", [])])

    def with_public(self, keys):
        """Add the public channel everyone starts with, even if the kit's radio does not have it."""
        name = preset_name(self.tune["preset"]) if self.tune and self.tune.get("preset") else ""
        if name and not any(k[1:] == (name, DEFAULT_KEY) for k in keys):
            keys = keys + [("pub:" + shown_name(self.tune["preset"]), name, DEFAULT_KEY)]
        return keys

    def sources(self):
        """The channels it can read now, private ones first."""
        found = {conv: {"conv": conv, "name": conv[4:], "public": conv.startswith("pub:")} for conv, _, _ in self.keys}
        return sorted(found.values(), key=lambda c: c["public"]) if self.want else []

    # Packets ----------------------------------------------------------------------
    def claim(self, node, packet):
        """The kit's own radio has this packet. Returns True if the dongle's copy was already shown."""
        if not packet:
            return False
        with self.lock:
            self.claimed[node, packet] = time.time()
            while len(self.claimed) > 2000:
                self.claimed.popitem(last=False)
            self.waiting = [w for w in self.waiting if w[1:3] != (node, packet)]
            return self.seen.get((node, packet)) == "shown"

    @staticmethod
    def words(data):
        try:
            text = data.payload.decode()[:500]
        except UnicodeDecodeError:
            return ""
        return text if text.strip() else ""

    @staticmethod
    def spot(data):
        """Latitude, longitude and the whole position, or None."""
        place = mesh_pb2.Position()
        try:
            place.ParseFromString(data.payload)
        except DecodeError:
            return None
        lat, lon = place.latitude_i * 1e-7, place.longitude_i * 1e-7
        return (lat, lon, place) if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon) else None

    def core_packet(self, raw, snr):
        found = read_core(raw, self.keys)
        if not found:
            return
        mark, hops, what = found
        now, passing = time.time(), None
        with self.lock:
            if ("core", mark) in self.seen:
                return
            self.seen["core", mark] = "heard"
            while len(self.seen) > 2000:
                self.seen.popitem(last=False)
            self.heard.append((now, what[1] if what and what[0] == "advert" else "", bool(what)))
            wait = now + (HOLD if self.core.link else 0)
            if what and what[0] == "advert":
                _, key, name, kind, place = what
                node = "core:" + key[:12]
                self.learn_name(node, name)
                if kind == 1 and place and any(place) and abs(place[0]) <= 90 and abs(place[1]) <= 180 and now - self.claimed.get((node, "place"), 0) > 60:
                    self.waiting.append((wait, node, "place", hops, snr, now, ADVERTS, (name or node[5:], *place)))
            elif what:
                _, conv, stamp, text = what
                name, found, body = text.partition(": ")
                name, body = (name, body) if found else ("Unknown", text)
                name, body = (re.sub(r"[\x00-\x1f]+", " ", name).strip() or "Unknown")[:40], body.strip("\0 \n")[:500]
                if not body or self.core.link and name == self.core.info.get("name"):          # The kit itself, repeated by another radio
                    return
                packet = self.core_id(conv, stamp, text)
                if ("core", packet) not in self.claimed:
                    self.waiting.append((wait, "core", packet, hops, snr, now, conv, (name, body)))
                passing = conv, name, body
        if passing:
            self.on_text(*passing)

    @staticmethod
    def core_id(conv, stamp, text):
        """Too large to be a Meshtastic packet number, so the two never mix."""
        return int.from_bytes(sha256(f"{conv}\n{stamp}\n".encode() + text.strip("\0 \n").encode()).digest()[:7], "big") | 1 << 56

    def core_heard(self, conv, stamp, text, detail):
        """The kit's MeshCore radio has this message. Returns True if the dongle's copy was already shown; it then becomes the radio's."""
        packet = self.core_id(conv, stamp, text)
        with self.lock:
            self.claim("core", packet)
            with closing(self.connect()) as db, db:
                return db.execute("UPDATE messages SET status='received', detail=? WHERE packet=? AND outgoing=0 AND status='sdr'", (detail, packet)).rowcount > 0

    def show_core(self, node, packet, hops, snr, at, conv, what):
        if packet == "place":
            self.tracker.keep(node, what[0], conv, what[1], what[2], None, None, at, "sdr")
            return
        name, body = what
        pin = PIN.search(body)
        if pin and abs(float(pin[1])) <= 90 and abs(float(pin[2])) <= 180 and not PASSED.match(pin[3]):
            label = pin[3].strip()[:30]
            self.tracker.keep(f"pin:{name}:{label}", label or name, conv, float(pin[1]), float(pin[2]), None, None, at, "sdr")
        if self.store(conv, False, self.core.id_of(name), name, body, packet, "sdr", self.signal(hops, snr)):
            self.radio.alerts.message(conv, name, body)
            self.radio.push.message(conv, name, body)

    @staticmethod
    def signal(hops, snr):
        return " · ".join(([] if hops is None else ["direct" if hops <= 0 else f"{hops} hop" + ("s" if hops > 1 else "")]) + [f"SNR {snr:.1f} dB"])

    def packet(self, raw, snr):
        if self.tune and self.tune.get("net") == "core":
            self.core_packet(raw, snr)
            return
        found = read(raw, self.keys)
        if not found:
            return
        node, packet, hops, opened = found
        with self.lock:
            mine = {self.radio.my_id()} if self.radio.iface else set()       # Not when it was handed out: then it is on the air like any other
            if node in mine or (node, packet) in self.seen:       # The kit itself, or repeated by another radio
                return
            self.heard.append((time.time(), node, bool(opened)))
            self.seen[node, packet] = "heard"
            while len(self.seen) > 2000:
                self.seen.popitem(last=False)
            if opened and (node, packet) not in self.claimed:
                port = opened[1].portnum
                if port == portnums_pb2.PortNum.NODEINFO_APP:
                    self.learn(node, opened[1].payload)
                elif port in (portnums_pb2.PortNum.TEXT_MESSAGE_APP, portnums_pb2.PortNum.POSITION_APP):
                    self.waiting.append((time.time() + (HOLD if self.radio.iface else 0), node, packet, hops, snr, time.time(), *opened))
            if opened and self.radio.iface and opened[1].portnum == portnums_pb2.PortNum.POSITION_APP:
                self.both.append((time.time() + HOLD + 3, node, opened[0]))
        if opened:                                                 # Links pass on what the dongle hears, also if the radio heard it too
            self.pass_on(node, *opened)

    def pass_on(self, node, conv, data):
        if data.portnum == portnums_pb2.PortNum.TEXT_MESSAGE_APP and self.words(data):
            self.on_text(conv, self.name(node), self.words(data))
        elif data.portnum == portnums_pb2.PortNum.POSITION_APP and self.spot(data):
            lat, lon, place = self.spot(data)
            self.on_place(conv, node, self.name(node), lat, lon, 0 < place.precision_bits < 24)

    def learn(self, node, payload):
        user = mesh_pb2.User()
        try:
            user.ParseFromString(payload)
        except DecodeError:
            return
        self.learn_name(node, "".join(c for c in user.long_name if c.isprintable()).strip()[:40])

    def learn_name(self, node, name):
        if name and self.names.get(node) != name:
            self.names[node] = name
            with closing(self.connect()) as db, db:
                db.execute("INSERT INTO sdr_names VALUES(?,?,?) ON CONFLICT(node) DO UPDATE SET name=excluded.name, at=excluded.at", (node, name, time.time()))
                db.execute("DELETE FROM sdr_names WHERE node NOT IN (SELECT node FROM sdr_names ORDER BY at DESC LIMIT ?)", (NAMES,))

    def name(self, node):
        known = self.radio.node_name(node)
        return known if known != node else self.names.get(node, node)

    def flush(self):
        """Show what the kit's own radio did not hear in time."""
        now = time.time()
        with self.lock:
            done, self.both = [b for b in self.both if b[0] <= now], [b for b in self.both if b[0] > now]
        if done:                                                   # Places that the kit's radio received too
            with closing(self.connect()) as db, db:
                db.executemany("UPDATE positions SET via='both' WHERE via='' AND at > ? AND id = (SELECT id FROM positions WHERE node=? AND conv=? ORDER BY at DESC, id DESC LIMIT 1)",
                               [(when - HOLD - 60, node, conv) for when, node, conv in done])
        with self.lock:
            ready, self.waiting = [w for w in self.waiting if w[0] <= now], [w for w in self.waiting if w[0] > now]
            for _, node, packet, hops, snr, at, conv, data in ready:
                try:
                    if conv.endswith(TAG):
                        self.show_core(node, packet, hops, snr, at, conv, data)
                    elif self.show(node, packet, hops, snr, at, conv, data):
                        self.seen[node, packet] = "shown"
                except Exception:
                    log.exception("Could not show a packet")

    def show(self, node, packet, hops, snr, at, conv, data):
        name = self.name(node)
        if data.portnum == portnums_pb2.PortNum.POSITION_APP:
            spot = self.spot(data)
            if not spot:
                return False
            lat, lon, place = spot
            self.tracker.keep(node, name[:40], conv, lat, lon, place.altitude or None, place.precision_bits or None, at, "sdr")
            return True
        body = self.words(data)
        if not body:
            return False
        if self.store(conv, False, node, name, body, packet, "sdr", self.signal(hops, snr)):
            self.radio.alerts.message(conv, name, body)
            self.radio.push.message(conv, name, body)
        return True

    # The program ----------------------------------------------------------------------
    def begin(self, tune=None):
        tune = tune or self.tune
        # No -w: at the slower speeds its sync word check rejects real packets. Checksums and channel keys sort them instead.
        command = [PROGRAM, "--center-freq", str(round(tune["mhz"] * 1e6)), "--bw", str(round(tune["khz"] * 1000)), "-s", str(tune["sf"])]
        if tune.get("net") == "core":                      # Here the check works, and keeps noise and Meshtastic out
            command += ["-w", "0x12"]
        with self.free:
            if self.holders or self.stopping:
                return
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", env={**os.environ, "KIT_IQ_SOCKET": WATERFALL})
            self.tuned, self.started = tune, time.time()
            self.errors.clear()
            Thread(target=self.lines, args=(self.process, tune), daemon=True).start()
            Thread(target=self.notes, args=(self.process,), daemon=True).start()

    def lines(self, process, tune):
        for line in process.stdout:
            try:
                frame = json.loads(line)
                if not frame["crc_valid"]:
                    continue
                if self.survey.on:
                    if process is not self.process or not self.survey.packet(tune, b64decode(frame["packet"]), float(frame["snr_db"])):
                        continue
                if alike(tune, self.tune):                     # Not another network that a survey just listened to
                    self.packet(b64decode(frame["packet"]), float(frame["snr_db"]))
            except (ValueError, KeyError, TypeError):
                continue
            except Exception:
                log.exception("Could not read a packet")

    def notes(self, process):
        for line in process.stderr:
            if process is self.process:
                self.errors.append(line.strip())

    def halt(self):
        """Stop the program, and return only once the dongle is free."""
        with self.free:
            process, self.process = self.process, None
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(3)

    def reason(self):
        text = " ".join(self.errors)
        if "no RTL-SDR devices" in text:
            return "missing", ""
        if "usb_claim_interface" in text or "Resource busy" in text:
            return "radio", ""
        if "usb_open error -3" in text:
            return "error", "The kit is not allowed to use the dongle. Install this update again."
        return "error", "The SDR stopped by itself. Trying again."

    @staticmethod
    def radio_use():
        """What the radio page is doing with the dongle, or nothing."""
        host = HTTPConnection(RADIO_PAGE, timeout=2)
        try:
            host.request("GET", "/api/status")
            state = json.loads(host.getresponse().read())
            if state.get("status", "idle") in ("idle", "error"):
                return None
            return {"status": state["status"], "recording": bool(state.get("recording")), "locked": bool(state.get("access", {}).get("locked"))}
        except (OSError, ValueError, HTTPException, AttributeError):
            return None                                # Not running, so it does not have the dongle
        finally:
            host.close()

    @staticmethod
    def stop_radio():
        """Press Turn off. free_radio() decided whether this account may."""
        host = HTTPConnection(RADIO_PAGE, timeout=15)
        try:
            host.request("GET", "/")
            answer = host.getresponse()
            page, cookie = answer.read().decode(errors="replace"), (answer.getheader("Set-Cookie") or "").split(";")[0]
            token = re.search(r'name="control-token" content="([^"]+)"', page)
            host.request("POST", "/api/stop", "{}", {"Content-Type": "application/json", "Cookie": cookie, "X-Control-Token": token[1] if token else "", "X-Kit-May": "radio"})
            answer = host.getresponse()
            answer.read()
            if answer.status != 200:
                raise ValueError("The radio controls are locked. Unlock them on the radio page first." if answer.status == 423 else "The radio page did not stop. Stop the receiver there.")
        except (OSError, HTTPException):
            raise ValueError("The radio page did not answer. Stop the receiver there.") from None
        finally:
            host.close()

    def step(self):
        self.flush()
        now = time.monotonic()
        if self.survey.on:
            self.want, self.state, self.problem = True, "survey", "The SDR is surveying the LoRa networks here."
            self.survey.step(now, SAVING.exists())
            if not self.survey.on:
                self.state, self.problem, self.retry = "starting", "", 0
            return
        self.want = self.wanted(now)
        if not self.want:
            self.halt()
            self.state, self.problem, self.retry = "off" if self.mode() == "off" else "waiting", "", 0
            if now >= self.looked:                     # Remember the frequency and channels for when the radio is gone
                self.looked = now + 30
                try:
                    self.look()
                except ValueError:
                    self.tune = None
            return
        with self.free:
            if self.process and self.process.poll() is not None:
                time.sleep(.2)                         # Its last words
                self.state, self.problem = self.reason()
                self.process, self.retry = None, now + (60 if self.state == "missing" and self.mode() == "auto" else 15)
        if now >= self.looked:
            self.looked = now + 5
            try:
                self.look()
            except ValueError as error:
                self.halt()
                self.tune, self.state, self.problem = None, "error", str(error)
                return
        if self.holders:
            self.state, self.problem = "radio", ""
        elif not self.tune:
            self.state, self.problem = "error", "Connect the kit’s Meshtastic radio once, so the SDR knows the frequency."
        elif self.process and self.tune == self.tuned:
            if time.time() - self.started > 2:
                self.state, self.problem = "listening", ""
        elif now >= self.retry:
            self.halt()
            if self.radio_use():
                self.state, self.problem, self.retry = "radio", "", now + 5
            else:
                if self.state != "missing":
                    self.state = "starting"
                try:
                    self.begin()
                except OSError:
                    self.state, self.problem, self.retry = "error", "The program that reads LoRa is missing.", now + 60

    def run(self):
        while not self.stopping:
            try:
                self.step()
            except Exception:
                log.exception("SDR")
            self.wake.wait(1)
            self.wake.clear()

    def stop(self):
        self.stopping = True
        self.halt()

    # Sharing with the radio page ----------------------------------------------------
    def share(self):
        """The radio page says "take" and keeps the connection for as long as it uses the dongle. "state" only asks."""
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(SOCKET)
            server.listen(8)
            while True:
                link, _ = server.accept()
                Thread(target=self.visitor, args=(link,), daemon=True).start()

    def visitor(self, link):
        with link:
            holding = False
            try:
                link.settimeout(5)
                word = link.recv(16).strip()
                if word == b"state":
                    link.sendall(b"locked\n" if self.kept() else b"listening\n" if self.process else b"idle\n")
                elif word == b"take":
                    with self.free:
                        if self.kept():                         # An admin keeps it on LoRa
                            link.sendall(b"locked\n")
                            return
                        self.holders, holding = self.holders + 1, True
                        self.halt()
                    self.state = "radio" if self.state != "off" else "off"
                    link.sendall(b"yours\n")
                    link.settimeout(None)
                    while link.recv(16):
                        pass
            except OSError:
                pass
            finally:
                if holding:
                    with self.free:
                        self.holders -= 1
                        self.retry = time.monotonic() + 4       # The page often changes station right away
                    self.wake.set()

    def mhz(self):
        """Where it listens, or will listen, for LoRa. The pages need it for the antenna tip."""
        core = self.net() == "core"
        if self.tune and (self.tune.get("net") == "core") == core:
            return self.tune["mhz"]
        saved = json.loads(self.setting("sdr_core" if core else "sdr_tune", "null")) or {}
        first = CORE_FIRST.get(self.radio.saved().get("region", 1)) if core else None
        return ((saved.get("tune") or {}) if core else saved).get("mhz") or (first and first[0])

    def summary(self, full):
        locked = self.locked()
        brief = {"on": self.want, "state": self.state, "net": self.net(), "mode": self.mode(), "locked": locked, "held": kit_guard.held("lora"), "can": full or not locked,
                 "ready": os.access(PROGRAM, os.X_OK), "problem": self.problem, "near": round((self.mhz() or 0) / 10) * 10}      # Rough: the exact frequency hints at a private channel's name
        if not full:
            return brief
        with self.lock:
            recent = [h for h in self.heard if h[0] > time.time() - REMEMBER and (h[1] == "" or len(h[1]) == 64) == (brief["net"] == "core")]
        return {**brief, "mhz": self.tune["mhz"] if self.tune else None,
                "packets": len(recent), "senders": len({h[1] for h in recent if h[1]}), "readable": sum(h[2] for h in recent), "last": recent[-1][0] if recent else 0,
                "sources": self.sources(), "links": self.linked()}
