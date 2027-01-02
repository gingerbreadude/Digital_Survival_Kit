"""Survival Kit Messages: LoRa text messaging through a Meshtastic radio on USB, Wi-Fi or Bluetooth, and a MeshCore radio on USB."""
from base64 import b64decode, b64encode, urlsafe_b64encode
from collections import defaultdict, deque
from contextlib import closing
from functools import wraps
from glob import glob
from hmac import compare_digest
from http.client import HTTPConnection, HTTPException as HTTPError
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import sys
from threading import Event, RLock, Thread
import time

from urllib.parse import unquote

from flask import has_request_context, Flask, Response, abort, g, jsonify, render_template_string, request, send_file, session
from flask.sessions import SecureCookieSessionInterface
from meshtastic.protobuf import apponly_pb2, channel_pb2, config_pb2, mesh_pb2, portnums_pb2
from meshtastic.serial_interface import SerialInterface
from pubsub import pub
from serial.tools.list_ports import comports
from waitress import serve
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from kit_alerts import Alerts
from kit_apps import LARGEST, Apps
from kit_bluetooth import Bluetooth, BluetoothInterface, NeedsPairing
from kit_bot import COMMANDS, MARK, Bot, from_bot
from kit_bridge import PIN, Bridge
from kit_core import ADVERTS, LOOSE, NUMBERED, TAG, Core
from kit_firmware import Firmware
from kit_flash import Flasher, REGIONS as FLASH_REGIONS
from kit_hotspot import Hotspot, NetworkInterface
from kit_add import Adding, MOST, PIECE, ROOM, SAFE, WHO
from kit_care import LARGEST as LARGEST_UPDATE, TITLES, Care
from kit_look import Look
from kit_pins import Pins
from kit_power import Power
from kit_time import Clock
from kit_network import Https, Network
from kit_peers import KITS, NOBODY, Peers
from kit_push import Push, tls
from kit_seen import AWAY, Seen
import kit_audit
import kit_guard
from kit_keys import Keys
import kit_names
import kit_setup
from kit_move import Move
from kit_remote import Remote
from kit_setup import EVERY, SCREEN, Setup
from kit_track import DIRECT, OWN, Tracker

STATE = Path(os.environ.get("KIT_MESH_STATE", "/var/lib/kit-mesh"))
PORTS = os.environ.get("KIT_MESH_PORTS", "/dev/kit-mesh:/dev/serial/by-id/usb-Espressif*").split(":")
MAX_BYTES = 200          # Safe text size for one LoRa packet
KEEP = 2000              # Stored messages
log = logging.getLogger("kit-mesh")

app = Flask(__name__, static_folder=str(Path(__file__).with_name("static")), static_url_path="/mesh/static")
secret_file = STATE / "session.key"
if not secret_file.exists():
    with secret_file.open("xb") as stream:
        stream.write(secrets.token_bytes(32))
app.secret_key = secret_file.read_bytes()
app.config.update(MAX_CONTENT_LENGTH=4096, SESSION_COOKIE_NAME="kit_mesh",
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")


class Sessions(SecureCookieSessionInterface):
    """Encrypted and plain links never share a sign-in, so one that was seen on a plain link opens nothing."""
    def encrypted(self):
        return has_request_context() and request.headers.get("X-Kit-Mesh-Scheme") == "https"

    def get_cookie_name(self, app):
        return "kit_mesh_s" if self.encrypted() else "kit_mesh"

    def get_cookie_secure(self, app):
        return self.encrypted()

    @property
    def salt(self):
        return "kit-mesh-encrypted" if self.encrypted() else "cookie-session"


app.session_interface = Sessions()


# ---------- storage ----------
def connect():
    db = sqlite3.connect(STATE / "mesh.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    return db


with closing(connect()) as _db, _db:
    _db.executescript("""
        CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT NOT NULL, outgoing INTEGER NOT NULL,
            node TEXT NOT NULL, name TEXT NOT NULL, body TEXT NOT NULL, at REAL NOT NULL,
            packet INTEGER, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS by_packet ON messages(packet);
    """)
    if "bot" not in [row["name"] for row in _db.execute("PRAGMA table_info(messages)")]:
        # bot: 1 for talk with the bot. peer: who talked with it
        _db.execute("ALTER TABLE messages ADD COLUMN bot INTEGER NOT NULL DEFAULT 0")
        _db.execute("ALTER TABLE messages ADD COLUMN peer TEXT NOT NULL DEFAULT ''")
        _last = {}                                               # Sort what is there already: a command, and the answer that came soon after it
        for _row in _db.execute("SELECT * FROM messages ORDER BY id").fetchall():
            _words = _row["body"].strip().lstrip("/!").split(None, 1)
            if not _row["outgoing"] and _words and _words[0].lower() in (*COMMANDS, "help") and (len(_words) == 1 or _words[0].lower() == "wiki"):
                _last[_row["conv"]] = _row
            elif from_bot(_row["body"]):
                _asked = _last.get(_row["conv"]) if _row["outgoing"] else None
                if _asked and _row["at"] - _asked["at"] < 120:
                    if _asked["body"].strip().lstrip("/!").lower() != "help":      # It may have been a person who needed help
                        _db.execute("UPDATE messages SET bot=1, peer=node WHERE id=?", (_asked["id"],))
                    _db.execute("UPDATE messages SET bot=1, peer=? WHERE id=?", (_asked["node"], _row["id"]))
                elif not _row["outgoing"]:
                    _db.execute("UPDATE messages SET bot=1, peer=node WHERE id=?", (_row["id"],))
    if "writer" not in [row["name"] for row in _db.execute("PRAGMA table_info(messages)")]:       # The radio that sent it, for messages of the kit itself
        _db.execute("ALTER TABLE messages ADD COLUMN writer TEXT NOT NULL DEFAULT ''")
    # A restart loses track of acknowledgements that were still pending.
    _db.execute("UPDATE messages SET status='unknown' WHERE status='sending'")


def setting(name, default=""):
    with closing(connect()) as db:
        row = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
    return row["value"] if row else default


def set_setting(name, value):
    with closing(connect()) as db, db:
        db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                   (name, value))


def stored(db, node, body, packet):
    """Is this message here already, from the same radio? One whose radio is unknown never is."""
    if packet >= NUMBERED:                                       # MeshCore: the number covers the sender's name, time and words
        return db.execute("SELECT id, status FROM messages WHERE packet=? AND body=? AND at>?", (packet, body, time.time() - 600 if packet >= LOOSE else 0)).fetchone()
    return None if node in NOBODY else db.execute("SELECT id, status FROM messages WHERE packet=? AND node=? AND body=? AND outgoing=0", (packet, node, body)).fetchone()


def store(conv, outgoing, node, name, body, packet, status, detail=""):
    with closing(connect()) as db, db:
        known = packet and not outgoing and stored(db, node, body, packet)
        if known:
            return False
        added = db.execute("INSERT INTO messages(conv,outgoing,node,name,body,at,packet,status,detail)"
                   " VALUES(?,?,?,?,?,?,?,?,?)",
                   (conv, outgoing, node, name, body, time.time(), packet, status, detail))
        if outgoing and packet and packet < NUMBERED and radio.iface:                   # Another radio may be connected later
            db.execute("UPDATE messages SET writer=? WHERE id=?", (radio.my_id(), added.lastrowid))
        if not outgoing and from_bot(body):
            db.execute("UPDATE messages SET bot=1, peer=node WHERE id=?", (added.lastrowid,))
        db.execute("DELETE FROM messages WHERE id <= (SELECT MAX(id) FROM messages) - ?", (KEEP,))
    if not outgoing and (status != "received" or node.startswith("core:")):      # The kit's own radio reports every packet itself, with its real time
        seen.saw(node, name, conv)
    return added.lastrowid


def for_bot(conv, node, text, kind):
    """The bot answers this message, which is stored already, by the kit's radio or the SDR."""
    with closing(connect()) as db, db:
        db.execute("UPDATE messages SET bot=?, peer=node WHERE id=(SELECT id FROM messages WHERE conv=? AND body=? AND outgoing=0 AND bot=0 AND at>? ORDER BY node=? DESC, id DESC LIMIT 1)",
                   (kind, conv, text, time.time() - 900, node))


def by_bot(message_id, node):
    if message_id:
        with closing(connect()) as db, db:
            db.execute("UPDATE messages SET bot=1, peer=? WHERE id=?", (node, message_id))


def bot_kind(row):
    """As for_bot writes it. A command that the SDR heard a moment before the kit's radio counts already."""
    return row["bot"] or (radio.bot.kind(row["conv"], row["body"]) if not row["outgoing"] and row["node"] != "web" and time.time() - row["at"] < 15 else 0)


def bot_view():
    """For each message: bot: it shows in the bot's list, not in its channel, quiet: it does not count as new, hush: no popup."""
    tab, new, alert = (radio.bot.choice(name) for name in ("tab", "new", "alert"))

    def view(row):
        talk = bool(bot_kind(row))
        return {"bot": talk and tab, "talk": talk, "quiet": talk and not new, "hush": talk and not alert}
    return view


def set_status(message_id, status):
    with closing(connect()) as db, db:
        db.execute("UPDATE messages SET status=? WHERE id=? AND status='sending'", (status, message_id))


# ---------- radio ----------
REST = 15      # Seconds for a radio to save, restart and start up


class Radio:
    def __init__(self):
        self.lock = RLock()       # Held while sending so an early ack cannot beat the database row
        self.iface = None
        self.ended = deque(maxlen=4)      # Interfaces that reported a lost connection
        self.resting, self.rest_until = None, 0      # A radio that restarts, and when to connect again
        self.wake = Event()
        self.problem = "Looking for the radio"
        # Which radio to use. Keys are "usb:<serial number>", "wifi:<node id>" and "bt:<address>".
        self.links_lock = RLock()
        self.link = self.trying = None    # Connected and connecting
        self.chosen = None                # Picked by the operator, so it goes first
        self.held = set()                 # Disconnected by the operator: USB until unplugged, others until Connect
        self.passed = set()               # Plugged in, but not to be preferred over Bluetooth right now
        self.fails, self.looks, self.next_look, self.stopping = defaultdict(int), 0, 0, False
        self.hotspot, self.changing, self.air_note, self.join_until, self.wifi = Hotspot(), "", "", 0, {}
        self.flashing = None              # USB radio that the flasher is using
        self.lent = None                  # USB radio that the MeshCore side is using
        self.on_message = lambda conv, name, text: None       # The bridge listens here
        self.bluetooth = Bluetooth()
        self.bluetooth.on_paired = self.on_paired
        self.bot = Bot(self.send, setting)
        self.bot.mark, self.bot.sent = for_bot, by_bot
        self.bot.ready = lambda conv: core.is_home() if on_core(conv) else bool(self.iface) and self.is_home()
        self.alerts = Alerts(setting, set_setting)
        self.push = Push(setting, set_setting)
        self.alerts.skip = self.push.skip = self.bot.silent
        pub.subscribe(self.on_text, "meshtastic.receive.text")
        pub.subscribe(self.on_routing, "meshtastic.receive.routing")
        pub.subscribe(self.on_lost, "meshtastic.connection.lost")

    # Remembered radios -------------------------------------------------------
    @staticmethod
    def known():
        """{key: {"name", "node", "auto", "last", "broken"}}"""
        return json.loads(setting("links", "{}"))

    def update(self, key, **values):
        with self.links_lock:
            links = self.known()
            links[key] = {"name": "", "node": "", "auto": True, "last": 0, "broken": False, **links.get(key, {}), **values}
            set_setting("links", json.dumps(links))

    @staticmethod
    def ports():
        """{key: port} for every Meshtastic radio plugged in now."""
        serials = {port.device: port.serial_number for port in comports()}
        found = {}
        for path in (match for pattern in PORTS for match in sorted(glob(pattern))):
            real = os.path.realpath(path)
            found.setdefault(f"usb:{serials.get(real) or os.path.basename(real)}", real)
        return found

    def ranked(self, keys, links):
        """The kit's own radio first, then the one used last."""
        home = setting("home")
        return sorted(keys, key=lambda k: (links.get(k, {}).get("node") != home or not home, -links.get(k, {}).get("last", 0)))

    def usb_ready(self, ports, links):
        """Plugged-in radios that may connect by themselves."""
        if setting("radio_auto", "1") != "1":
            return []
        new = setting("radio_new", "1") == "1"
        return self.ranked([k for k in ports if k not in self.held and k != self.lent and not links.get(k, {}).get("mesh") and (links[k]["auto"] if k in links else new)], links)

    def choose(self):
        """(key, port or address) of the radio to connect to now, or (None, "")."""
        ports, links = self.ports(), self.known()
        plugged = set(ports)
        for busy in (self.flashing, self.lent, *(k for k in ports if links.get(k, {}).get("mesh"))):
            ports.pop(busy, None)
        with self.links_lock:
            self.held = {k for k in self.held if k in plugged or not k.startswith("usb:")}
            self.passed &= plugged
            if self.chosen and (self.chosen not in ports if self.chosen.startswith("usb:") else self.chosen not in links):
                self.chosen = None
            chosen = self.chosen
        self.air_timeout()
        nearby = self.hotspot.radios([k[5:] for k in links if k.startswith("wifi:")])
        self.wifi = {"wifi:" + node: address for node, address in nearby.items()}
        if chosen and chosen in ports:
            return chosen, ports[chosen]
        if chosen and chosen.startswith("wifi:"):
            if chosen in self.wifi:
                return chosen, self.wifi[chosen]
            if time.time() > self.join_until:
                self.failed(chosen)
            return None, ""
        if chosen:
            if self.find([chosen], 10):
                return chosen, chosen[3:]
            self.failed(chosen)
            return None, ""
        usb = self.usb_ready(ports, links)
        fresh = [k for k in usb if k not in self.passed]
        if fresh:
            return fresh[0], ports[fresh[0]]
        joined = self.ranked([k for k in self.wifi if links[k]["auto"] and k not in self.held], links)
        if joined and setting("radio_auto", "1") == "1":
            return joined[0], self.wifi[joined[0]]
        wireless = [k for k, link in links.items() if self.bluetooth_allowed() and k.startswith("bt:") and link["auto"] and not link["broken"] and k not in self.held]
        if setting("radio_auto", "1") == "1" and wireless and time.monotonic() >= self.next_look:
            hit = self.find(self.ranked(wireless, links), 6)
            # Searching shares the antenna with the kit's Wi-Fi, so look less often when nothing answers.
            self.looks = 0 if hit else self.looks + 1
            self.next_look = time.monotonic() + (0 if hit else 10 if self.looks < 20 else 45)
            if hit:
                return hit, hit[3:]
        return (usb[0], ports[usb[0]]) if usb else (None, "")

    def find(self, keys, seconds):
        if self.bluetooth.busy() or not self.bluetooth_allowed():
            return None
        if self.chosen:
            self.trying = self.chosen
        before = (set(self.ports()), self.chosen)
        try:
            hit = self.bluetooth.look_for([k[3:] for k in keys], seconds,
                                          lambda: self.stopping or self.bluetooth.busy() or (set(self.ports()) - before[0]) or self.chosen != before[1])
            return "bt:" + hit if hit else None
        except Exception as error:
            log.info("Bluetooth search: %s: %s", type(error).__name__, error)
            return None
        finally:
            self.trying = None

    def lend(self, key):
        """Let the MeshCore side use a USB radio, unless this side is using it."""
        with self.links_lock:
            if key in (self.link, self.trying, self.flashing):
                return False
            self.lent = key
            return True

    def failed(self, key):
        with self.links_lock:
            self.fails[key] += 1
            if self.fails[key] >= 3:           # Give the other radios a turn
                self.fails[key] = 0
                if self.chosen == key:
                    self.chosen = None
                if key.startswith("usb:"):
                    self.passed.add(key)

    def should_leave(self, key):
        with self.links_lock:
            if self.stopping or key == self.resting or key in self.held or key == self.flashing or (self.chosen and self.chosen != key):
                return True
            if key.startswith("bt:") and not self.bluetooth_allowed():
                return True
            if not key.startswith("usb:") and [k for k in self.usb_ready(self.ports(), self.known()) if k not in self.passed and k != self.flashing]:
                self.chosen = None             # A radio was just plugged in: USB wins
                return True
        return False

    def restart(self):
        """Restart the connected radio and connect again, to read what it really saved. Over USB, many boards stay connected through a
        restart, so neither side would notice, and the copy in memory would still show what was only sent."""
        with self.lock:
            try:
                self.iface.localNode.reboot(3)
            except Exception as error:         # It restarts after a saved change anyway
                log.info("Could not ask the radio to restart: %s", error)
            self.rest_until = time.monotonic() + REST
            self.resting = self.link
        self.wake.set()

    def run(self):
        while not self.stopping:
            self.wake.clear()
            try:
                if self.resting:
                    self.problem = "The radio is restarting"
                    while not self.stopping and time.monotonic() < self.rest_until:
                        time.sleep(.5)
                    self.resting = None
                key, where = self.choose()
                if key:
                    self.session(key, where)
                    self.wake.wait(3)
                else:
                    self.problem = "Radio not connected"
                    self.wake.wait(2)
            except Exception:
                log.exception("Radio connection loop")
                time.sleep(5)

    def session(self, key, where):
        iface, wireless = None, not key.startswith("usb:")
        with self.links_lock:
            if key == self.lent:
                return
            self.problem, self.trying = "Starting the radio connection", key
        try:
            iface = (BluetoothInterface(self.bluetooth, where) if key.startswith("bt:") else NetworkInterface(where) if wireless
                     else SerialInterface(where, timeout=30))
            if key.startswith("wifi:") and f"!{iface.myInfo.my_node_num:08x}" != key[5:]:
                raise OSError("a different radio answered")
            if self.dead(iface):
                raise OSError("connection lost during startup")
            with self.lock:
                self.iface, self.link, self.trying, self.problem = iface, key, None, ""
            log.info("Radio connected on %s", {"bt": "Bluetooth", "wifi": "Wi-Fi"}.get(key.split(":")[0], where))
            self.fails[key] = self.looks = 0
            if wireless and not self.bluetooth.busy():
                self.bluetooth.pairing = None
            self.remember()
            setup.settle()
            remote.settle()
            if key not in self.held:           # Forgotten or disconnected while it was connecting
                self.update(key, name=(self.summary()["name"] or self.my_id())[:40], node=self.my_id(), last=time.time(), broken=False)
            self.air_connected(key)
            while not self.dead(iface) and (wireless or os.path.exists(where)) and not self.should_leave(key):
                self.wake.wait(1)
                self.wake.clear()
            log.warning("Radio connection ended")
        except NeedsPairing:
            log.warning("Bluetooth pairing is no longer valid")
            if key in self.known():
                self.update(key, broken=True)
            with self.links_lock:
                self.chosen = None if self.chosen == key else self.chosen
        except (Exception, SystemExit) as error:   # The library can raise either
            log.warning("Radio unavailable: %s: %s", type(error).__name__, error)
            self.failed(key)
        with self.lock:
            self.iface = self.link = self.trying = None
        self.next_look = 0
        self.problem = "Radio not responding"
        if iface:
            closer = Thread(target=self.quiet_close, args=(iface,), daemon=True)
            closer.start()
            closer.join(12)

    def dead(self, iface):
        return any(ended is iface for ended in list(self.ended))

    # Operator's choices ------------------------------------------------------
    def on_paired(self, address, name):
        key = "bt:" + address
        self.update(key, name=name, auto=True, broken=False)
        self.connect_to(key)

    def connect_to(self, key):
        ports, links = self.ports(), self.known()
        if key not in ports and (key.startswith("usb:") or key not in links):
            raise ValueError("That radio is not plugged in.")
        if key == self.flashing:
            raise ValueError("The kit is flashing that radio. Wait until it finishes.")
        if links.get(key, {}).get("mesh") == "meshcore":
            core.connect_to(key)
            return
        if links.get(key, {}).get("mesh"):
            raise ValueError("That radio runs neither Meshtastic nor MeshCore for USB, so the kit cannot use it for messages.")
        if key.startswith("bt:") and not self.bluetooth_allowed():
            raise ValueError("Bluetooth is off. Select “Connect over Bluetooth” first.")
        if links.get(key, {}).get("broken"):
            raise ValueError("Pair this radio by Bluetooth again first.")
        with self.links_lock:
            self.held.discard(key)
            self.chosen, self.fails[key] = key, 0
            self.passed = set(ports) - {key}
        self.wake.set()

    def disconnect_from(self, key):
        with self.links_lock:
            self.held.add(key)
            if self.chosen == key:
                self.chosen = None
            if core.chosen == key:
                core.chosen = None
        self.wake.set()
        core.wake.set()

    def set_auto(self, key, on):
        if key not in self.known():
            raise ValueError("That radio is no longer remembered.")
        if on and self.known()[key].get("mesh") not in (None, "", "meshcore"):
            raise ValueError("That radio runs neither Meshtastic nor MeshCore for USB, so the kit cannot use it for messages.")
        self.update(key, auto=on)
        if on:
            with self.links_lock:
                self.held.discard(key)
                self.next_look = 0
        self.wake.set()

    def forget(self, key):
        with self.links_lock:
            links = self.known()
            if links.pop(key, None) is None:
                raise ValueError("That radio is no longer remembered.")
            set_setting("links", json.dumps(links))
        self.disconnect_from(key)
        if key.startswith("wifi:"):
            self.drop_wifi(key)
        if key.startswith("bt:"):
            try:
                self.bluetooth.forget(key[3:])
            except Exception as error:
                log.warning("Could not remove the Bluetooth pairing: %s: %s", type(error).__name__, error)

    # Radios without a cable ---------------------------------------------------
    def bluetooth_allowed(self):
        """The Pi has one antenna for both: a 2.4 GHz hotspot drowns out its Bluetooth."""
        return not self.changing and self.hotspot.band() != "2.4"

    def air(self, mode):
        """Turn Bluetooth on, to stay ("bluetooth") or only to hand a radio over to the kit's Wi-Fi ("wifi")."""
        if self.changing:
            raise ValueError("The kit’s Wi-Fi is still changing. Wait a moment.")
        if mode == "wifi" and (not self.hotspot.band() or self.hotspot.band() == "5" and not self.hotspot.moved()):
            raise ValueError("LoRa radios can only join a 2.4 GHz hotspot, and the kit’s hotspot is off or uses 5 GHz.")
        set_setting("air_mode", mode)
        set_setting("air_until", str(time.time() + 600))
        self.air_note = ""
        if not self.bluetooth_allowed():
            self.change_hotspot("5ghz")

    def air_off(self, note=""):
        if self.changing:
            raise ValueError("The kit’s Wi-Fi is still changing. Wait a moment.")
        if self.bluetooth.busy():
            raise ValueError("Finish or cancel pairing first.")
        set_setting("air_mode", "")
        set_setting("air_until", "0")
        self.air_note = note
        if self.hotspot.moved():
            self.change_hotspot("2ghz")

    def change_hotspot(self, action):
        self.changing = action

        def work():
            time.sleep(3)                 # Lets the page answer, and Bluetooth say goodbye, before the network drops
            fine = self.hotspot.do(action)
            self.changing = ""
            if not fine:
                self.air_note = ("The hotspot could not move to 5 GHz, so Bluetooth stays off." if action == "5ghz"
                                 else "The hotspot could not return to 2.4 GHz. Restart the kit, then try again.")
                if action == "5ghz":
                    set_setting("air_mode", "")
                    set_setting("air_until", "0")
            self.wake.set()
        Thread(target=work, daemon=True).start()

    def air_timeout(self):
        """Do not leave the hotspot on 5 GHz when nobody finished connecting a radio."""
        until = float(setting("air_until", "0"))
        if until and time.time() > until and not self.changing and not self.bluetooth.busy():
            self.air_off("No radio was connected within 10 minutes, so the kit’s Wi-Fi is back on 2.4 GHz.")

    def air_connected(self, key):
        if key.startswith("bt:"):
            set_setting("air_until", "0")
            if setting("air_mode") == "wifi":
                Thread(target=self.hand_over, args=(key,), daemon=True).start()

    def hand_over(self, key):
        time.sleep(1)
        try:
            self.to_wifi(key)
        except Exception as error:
            log.warning("Move to Wi-Fi failed: %s: %s", type(error).__name__, error)
            self.air_note = str(error) if isinstance(error, ValueError) else "The radio did not accept the Wi-Fi settings. Try again."
            set_setting("air_until", str(time.time() + 600))

    def write_network(self, key, **values):
        with self.lock:
            if not self.iface or self.link != key:
                raise ValueError("Connect that radio first.")
            network = self.iface.localNode.localConfig.network
            for name, value in values.items():
                setattr(network, name, value)
            self.iface.localNode.writeConfig("network")
            return self.my_id(), self.summary()["name"] or self.my_id()

    def to_wifi(self, key):
        """Give the connected radio the hotspot's name and password. It restarts, and its own Bluetooth goes off."""
        if key.startswith("wifi:") or self.link != key:
            raise ValueError("Connect that radio by USB or Bluetooth first.")
        if self.changing:
            raise ValueError("The kit’s Wi-Fi is still changing. Wait a moment.")
        if self.hotspot.band() != "2.4" and not self.hotspot.moved():
            raise ValueError("LoRa radios can only join a 2.4 GHz hotspot, and the kit’s hotspot is off or uses 5 GHz.")
        name, password = self.hotspot.login()
        node, radio_name = self.write_network(key, wifi_enabled=True, wifi_ssid=name, wifi_psk=password)
        wifi = "wifi:" + node
        self.update(wifi, name=radio_name[:40], node=node, auto=True)
        time.sleep(2)                     # The settings must arrive before the link closes
        with self.links_lock:
            self.held.discard(wifi)
            self.fails[wifi], self.join_until = 0, time.time() + 240
            if key.startswith("bt:"):
                self.chosen = wifi
        set_setting("air_mode", "")
        set_setting("air_until", "0")
        self.air_note = "" if key.startswith("bt:") else f"{radio_name} is set up for Wi-Fi. Unplug it from the kit and power it separately; the kit then finds it."
        log.info("Moved %s to the kit's Wi-Fi", radio_name)
        self.change_hotspot("2ghz" if self.hotspot.moved() else "restart")

    def from_wifi(self, key):
        """Turn the radio's Wi-Fi off, which brings its Bluetooth back."""
        node, _ = self.write_network(key, wifi_enabled=False)
        time.sleep(1)
        self.drop_wifi("wifi:" + node)

    def drop_wifi(self, key):
        with self.links_lock:
            links = self.known()
            links.pop(key, None)
            set_setting("links", json.dumps(links))
        self.disconnect_from(key)
        if not any(k.startswith("wifi:") for k in links):
            Thread(target=self.hotspot.do, args=("unshare",), daemon=True).start()

    def air_state(self):
        waiting = self.chosen if self.chosen and self.chosen.startswith("wifi:") and self.chosen != self.link and time.time() < self.join_until else None
        return {"mode": setting("air_mode"), "changing": self.changing, "band": self.hotspot.band(), "moved": self.hotspot.moved(),
                "bluetooth": self.bluetooth_allowed(), "note": self.air_note, "waiting": self.known().get(waiting, {}).get("name") if waiting else None}

    def health(self):
        """How the connected Meshtastic radio is doing, from what it last reported about itself."""
        iface = self.iface
        if not iface or not iface.myInfo:
            return None
        me, mine, now = iface.getMyNodeInfo() or {}, iface.myInfo.my_node_num, time.time()
        got = {**me.get("localStats", {}), **me.get("deviceMetrics", {})}
        number = lambda key: got[key] if isinstance(got.get(key), (int, float)) and math.isfinite(got[key]) else None
        level, volts = number("batteryLevel"), number("voltage")
        heard = [n["lastHeard"] for n in list((iface.nodes or {}).values()) if n.get("num") != mine and n.get("lastHeard") and n["lastHeard"] <= now + 60]
        return {"net": "tastic", "name": me.get("user", {}).get("longName") or "Meshtastic radio", "via": (self.link or "").split(":")[0], "battery": level if level is not None and level <= 100 else None,
                "powered": bool(level and level > 100), "volts": round(volts, 2) if volts else None, "uptime": number("uptimeSeconds"), "busy": number("channelUtilization"), "sending": number("airUtilTx"), "heard": max(heard, default=None)}

    def links(self):
        ports, links, home = self.ports(), self.known(), setting("home")
        rows = []
        for key in {**links, **{k: None for k in ports}}:
            link, kind = links.get(key), key.split(":")[0]
            wireless = kind != "usb"
            state = ("flashing" if key == self.flashing else "connected" if key in (self.link, core.link) else "connecting" if key in (self.trying, core.trying)
                     else "broken" if link and link["broken"] else "held" if key in self.held and (wireless or key in ports)
                     else "away" if not wireless and key not in ports else "waiting")
            rows.append({"key": key, "kind": kind, "can_move": key == self.link and kind != "wifi",
                         "has_wifi": key == self.link and bool(self.iface) and self.iface.localNode.localConfig.network.wifi_enabled, "name": (link or {}).get("name") or "New radio", "known": bool(link), "mesh": (link or {}).get("mesh", ""),
                         "auto": bool(link and link["auto"]), "last": (link or {}).get("last", 0), "state": state,
                         "home": bool(link and home and link["node"] == home) or key == setting("core_home"), "silent": core.fails.get(key, 0) >= 3})
        return sorted(rows, key=lambda r: (not r["home"], r["name"].casefold(), r["key"]))

    def stop(self):
        self.stopping = True
        self.wake.set()
        iface = self.iface
        if iface:
            closer = Thread(target=self.quiet_close, args=(iface,), daemon=True)
            closer.start()
            closer.join(8)

    @staticmethod
    def quiet_close(iface):
        try:
            iface.close()
        except Exception as error:
            log.info("Close: %s", error)

    def on_lost(self, interface):
        self.ended.append(interface)
        self.wake.set()

    # Pairing ---------------------------------------------------------------
    # The kit keeps its private channels so it can put them on other radios.
    def my_id(self):
        return f"!{self.iface.myInfo.my_node_num:08x}"

    def is_home(self):
        with self.lock:
            return bool(self.iface) and setting("home") == self.my_id()

    @staticmethod
    def saved():
        return json.loads(setting("private", "{}") or "{}")

    def private_settings(self):
        return [c.settings for c in self.iface.localNode.channels
                if c.role != channel_pb2.Channel.Role.DISABLED and len(c.settings.psk) > 1]

    def remember(self):
        """On the kit's own radio, save its private channels. The first radio ever seen becomes the kit's own."""
        with self.lock:
            if not self.iface:
                return
            if not setting("home"):
                set_setting("home", self.my_id())
            if not self.is_home():
                log.warning("A different radio is connected: %s", self.my_id())
                return
            set_setting("home_name", (self.summary()["name"] or "")[:40])
            private = self.private_settings()
            if private:                    # Keep the saved copy if the radio was reset
                lora = self.iface.localNode.localConfig.lora
                main = self.iface.localNode.channels[0].settings
                set_setting("private", json.dumps({
                    "channels": [{"name": c.name, "psk": b64encode(c.psk).decode()} for c in private],
                    "region": lora.region, "preset": lora.modem_preset, "slot": lora.channel_num,
                    "main": [main.name, b64encode(main.psk).decode()]}))

    def paired(self):
        """True when the connected radio already has every private channel of the kit."""
        with self.lock:
            if not self.iface:
                return None
            if self.is_home():
                return True
            have = {(c.name, bytes(c.psk)) for c in self.private_settings()}
            return all((c["name"], b64decode(c["psk"])) in have for c in self.saved().get("channels", []))

    def check_match(self, node):
        """Two radios only hear each other with the same region, preset and main channel."""
        saved, lora, main = self.saved(), node.localConfig.lora, node.channels[0].settings
        if not saved.get("main"):
            return
        if not lora.use_preset or lora.modem_preset != saved["preset"] or \
                [main.name, b64encode(main.psk).decode()] != saved["main"] or lora.channel_num != saved["slot"]:
            raise ValueError("This radio uses a different main channel or radio preset, so it could not hear the kit. "
                             "Set it back to the Meshtastic defaults first.")
        if lora.region not in (0, saved["region"]):
            raise ValueError("This radio is set to a different region than the kit.")

    def pair(self):
        with self.lock:
            if not self.iface:
                raise ValueError("The radio is not connected.")
            saved = self.saved()
            if not saved.get("channels"):
                raise ValueError("Create a private channel on the kit's own radio first.")
            node = self.iface.localNode
            lora = node.localConfig.lora
            self.check_match(node)
            plan, used = [], set()
            for wanted in saved["channels"]:
                key = b64decode(wanted["psk"])
                same = next((c for c in node.channels if c.role == channel_pb2.Channel.Role.SECONDARY
                             and c.settings.name == wanted["name"]), None)
                if same is not None and bytes(same.settings.psk) == key:
                    continue
                if same is not None:
                    raise ValueError(f"This radio already has a different channel called {wanted['name']}. Remove it in the app first.")
                free = next((c for c in node.channels if c.role == channel_pb2.Channel.Role.DISABLED
                             and c.index not in used), None)
                if free is None:
                    raise ValueError("This radio has no room for another channel.")
                used.add(free.index)
                plan.append((free, wanted["name"], key))
            if (plan or lora.region == 0) and not (self.link or "").startswith("usb:"):
                raise ValueError("Plug this radio in by USB to pair it. That keeps the private channel keys off the air.")
            for channel, name, key in plan:
                channel.settings.Clear()
                channel.settings.name = name
                channel.settings.psk = key
                channel.settings.module_settings.position_precision = 0
                channel.role = channel_pb2.Channel.Role.SECONDARY
                node.writeChannel(channel.index)
                time.sleep(1)
            if lora.region == 0:           # A new radio cannot transmit until its region is set
                lora.region = saved["region"]
                node.writeConfig("lora")
            return len(plan)

    def rename(self, node, name, short):
        """Change the connected radio's own name. It saves it, announces it by radio and restarts."""
        name, short = " ".join(name.split()), short.strip()
        if not name or len(name.encode()) > 36 or not name.isprintable():
            raise ValueError("Use a name of 1 to 36 plain characters. Accents and emoji take more room.")
        if len(short.encode()) > 4 or not short.isprintable() or " " in short:
            raise ValueError("Use a short name of up to 4 plain characters, or one emoji.")
        with self.lock:
            if not self.iface or self.my_id() != node:
                raise ValueError("The connected radio changed. Check the page and try again.")
            user = (self.iface.getMyNodeInfo() or {}).get("user", {})
            short = short or user.get("shortName", "")
            if (name, short) == (user.get("longName"), user.get("shortName", "")):
                raise ValueError("The radio already has that name.")
            # Sent along because the radio would otherwise reset these two settings
            self.iface.localNode.setOwner(name, short or None, is_licensed=bool(user.get("isLicensed")),
                                          is_unmessagable=user.get("isUnmessagable"))
            user.update(longName=name, shortName=short)
            if self.is_home():
                set_setting("home_name", name[:40])
        for key, link in self.known().items():
            if link.get("node") == node:
                self.update(key, name=name[:40])
        log.info("Renamed the radio")

    def make_home(self):
        self.pair()
        with self.lock:
            set_setting("home", self.my_id())
        self.remember()

    # Channels --------------------------------------------------------------
    def channels(self):
        with self.lock:
            iface = self.iface
            if not iface or not iface.localNode.channels:
                return []
            preset = config_pb2.Config.LoRaConfig.ModemPreset.Name(iface.localNode.localConfig.lora.modem_preset)
            found = []
            for channel in iface.localNode.channels:
                if channel.role == channel_pb2.Channel.Role.DISABLED:
                    continue
                name = channel.settings.name or "".join(part.title() for part in preset.split("_"))
                public = len(channel.settings.psk) <= 1
                found.append({"index": channel.index, "name": name, "public": public,
                              "conv": ("pub:" if public else "prv:") + name})
            return sorted(found, key=lambda c: c["public"])     # Private channels first

    def all_channels(self):
        """Both networks. Private channels first."""
        return sorted([{**c, "net": "tastic", "max": MAX_BYTES} for c in self.channels()] + core.channels() + peers.channel(), key=lambda c: c["public"])

    def everyone(self):
        return self.nodes() + core.nodes()

    @staticmethod
    def limit(conv):
        return 1000 if conv == KITS else core.limit(conv) if on_core(conv) else MAX_BYTES

    def node_name(self, node_id):
        if node_id.startswith("core:"):
            return core.node_name(node_id)
        iface = self.iface
        user = ((iface.nodes or {}).get(node_id) or {}).get("user", {}) if iface else {}
        return user.get("longName") or node_id

    def nodes(self):
        iface = self.iface
        if not iface:
            return []
        mine, found = iface.myInfo.my_node_num, []
        for node_id, node in list((iface.nodes or {}).items()):
            if node.get("num") == mine:
                continue
            user = node.get("user", {})
            found.append({"id": node_id, "name": user.get("longName") or node_id, "short": user.get("shortName", ""),
                          "snr": node.get("snr"), "hops": node.get("hopsAway"), "heard": node.get("lastHeard"),
                          "battery": node.get("deviceMetrics", {}).get("batteryLevel"),
                          "secure": bool(user.get("publicKey"))})
        return sorted(found, key=lambda n: n["heard"] or 0, reverse=True)[:150]

    def summary(self):
        iface = self.iface
        if not iface:
            return {"connected": False, "via": "", "problem": self.problem, "name": None, "id": None, "home": None,
                    "home_name": setting("home_name")}
        me = iface.getMyNodeInfo() or {}
        return {"connected": True, "via": (self.link or "").split(":")[0], "problem": "", "name": me.get("user", {}).get("longName"), "short": me.get("user", {}).get("shortName", ""),
                "id": me.get("user", {}).get("id"), "home": self.is_home(), "home_name": setting("home_name")}

    # Receiving -------------------------------------------------------------
    def on_text(self, packet, interface):
        try:
            sender, mine = packet["from"], interface.myInfo.my_node_num
            if sender == mine:
                return
            node_id = packet.get("fromId") or f"!{sender:08x}"
            body = str(packet["decoded"].get("text", ""))[:500]
            if not body:
                return
            if packet["to"] == mine:
                conv = "dm:" + node_id
            else:
                index = packet.get("channel", 0)
                conv = next((c["conv"] for c in self.channels() if c["index"] == index), None)
                if conv is None:
                    return
            detail = []
            if packet.get("hopStart") is not None and packet.get("hopLimit") is not None:
                hops = packet["hopStart"] - packet["hopLimit"]
                detail.append("direct" if hops <= 0 else f"{hops} hop" + ("s" if hops > 1 else ""))
            if packet.get("rxSnr") is not None:
                detail.append(f"SNR {packet['rxSnr']:.1f} dB")
            signal, private = " · ".join(detail), conv.startswith("dm:") and bool(packet.get("pkiEncrypted"))
            if conv.startswith("dm:"):
                detail.append("encrypted" if private else "NOT encrypted")
            fresh = store(conv, False, node_id, self.node_name(node_id), body, packet.get("id"), "received",
                          " · ".join(detail))
            late = time.time() - packet.get("rxTime", time.time()) > 600
            if fresh:
                self.alerts.message(conv, self.node_name(node_id), body)
                self.push.message(conv, self.node_name(node_id), body)
            if fresh and not late and self.is_home() and not self.bot.offer(conv, node_id, body, signal.replace(" · ", ", "), private) \
                    and not conv.startswith("dm:"):
                self.on_message(conv, self.node_name(node_id), body)
        except Exception:
            log.exception("Could not store an incoming message")

    def on_routing(self, packet, interface):
        try:
            decoded = packet["decoded"]
            request_id = decoded.get("requestId")
            if not request_id:
                return
            reason = decoded.get("routing", {}).get("errorReason", "NONE")
            with self.lock, closing(connect()) as db, db:
                row = db.execute("SELECT id, conv, status FROM messages WHERE packet=? AND outgoing=1 AND writer IN ('',?) ORDER BY id DESC",
                                 (request_id, f"!{interface.myInfo.my_node_num:08x}")).fetchone()
                if not row:
                    return
                sender = packet.get("fromId") or f"!{packet['from']:08x}"
                if reason != "NONE":
                    if row["status"] != "sending":
                        return
                    status = "unconfirmed" if reason == "MAX_RETRANSMIT" else "failed"
                    detail = "" if status == "unconfirmed" else reason.replace("_", " ").lower()
                elif row["conv"] == "dm:" + sender:
                    status, detail = "delivered", ""
                elif row["status"] == "delivered":
                    return
                else:
                    status, detail = "relayed", ""
                db.execute("UPDATE messages SET status=?, detail=? WHERE id=?", (status, detail, row["id"]))
        except Exception:
            log.exception("Could not process an acknowledgement")

    # Sending ---------------------------------------------------------------
    def send(self, conv, text, source="kit"):
        if conv == KITS:
            return peers.send(conv, text, source, store)
        if on_core(conv):
            return core.send(conv, text, source)
        with self.lock:
            if not self.iface:
                raise ValueError("The radio is not connected.")
            if conv.startswith("dm:"):
                if not re.fullmatch(r"dm:![0-9a-f]{8}", conv):
                    raise ValueError("Choose a valid node.")
                user = ((self.iface.nodes or {}).get(conv[3:]) or {}).get("user", {})
                if not user.get("publicKey"):
                    raise ValueError("The kit has not received that radio's encryption key yet, so it cannot send a "
                                     "private message. Try again after the radio has announced itself.")
                packet = self.iface.sendData(text.encode(), destinationId=conv[3:], wantAck=True, pkiEncrypted=True,
                                             portNum=portnums_pb2.PortNum.TEXT_MESSAGE_APP)
            else:
                channel = next((c for c in self.channels() if c["conv"] == conv), None)
                if channel is None:
                    raise ValueError("That channel is no longer on the radio.")
                packet = self.iface.sendText(text, wantAck=True, channelIndex=channel["index"])
            return store(conv, True, source, "Survival Kit", text, packet.id, "sending")

    def send_pin(self, conv, pin_id, name, lat, lon, about):
        """Put someone from the other network on Meshtastic maps, as a waypoint. The same pin_id moves an earlier pin."""
        with self.lock:
            channel = next((c for c in self.channels() if c["conv"] == conv), None)
            if channel is None:
                raise ValueError("That channel is not on the connected radio.")
            pin = mesh_pb2.Waypoint(id=pin_id, latitude_i=round(lat * 1e7), longitude_i=round(lon * 1e7), expire=int(time.time()) + 7200,
                                    locked_to=self.iface.myInfo.my_node_num, name=name, description=about, icon=0x1F4CD)
            self.iface.sendData(pin, portNum=portnums_pb2.PortNum.WAYPOINT_APP, channelIndex=channel["index"])

    # Channel administration --------------------------------------------------
    def add_private(self, name):
        with self.lock:
            if not self.iface:
                raise ValueError("The radio is not connected.")
            if not self.is_home():
                raise ValueError("Connect the kit's own radio to create a channel.")
            if any(c["name"].casefold() == name.casefold() for c in self.channels()):
                raise ValueError("A channel with that name already exists.")
            node = self.iface.localNode
            channel = next((c for c in node.channels if c.role == channel_pb2.Channel.Role.DISABLED), None)
            if channel is None:
                raise ValueError("The radio already has eight channels.")
            channel.settings.Clear()
            channel.settings.name = name
            channel.settings.psk = secrets.token_bytes(32)
            channel.settings.module_settings.position_precision = 0
            channel.role = channel_pb2.Channel.Role.SECONDARY
            node.writeChannel(channel.index)
            self.remember()

    def share_link(self, conv):
        with self.lock:
            match = next((c for c in self.channels() if c["conv"] == conv), None)
            if match is None:
                raise ValueError("Connect the radio and choose one of its channels.")
            node = self.iface.localNode
            chosen = apponly_pb2.ChannelSet()
            chosen.settings.append(node.channels[match["index"]].settings)
            chosen.settings[0].module_settings.position_precision = 0     # Joining must not start sharing someone's location
            # No radio settings here: adding a channel must not change how someone else's radio is set up
            packed = urlsafe_b64encode(chosen.SerializeToString()).decode().rstrip("=")
            return "https://meshtastic.org/e/?add=true#" + packed


def on_core(conv):
    """True for conversations of the MeshCore radio."""
    return conv.startswith("dm:core:") or conv.endswith(TAG) and not conv.startswith("dm:")


def core_text(conv, name, text):
    pin = PIN.search(text)
    if pin and abs(float(pin[1])) <= 90 and abs(float(pin[2])) <= 180 and not re.match(r"\s*\[M[TC]\]", pin[3]):
        label = pin[3].strip()[:30]
        tracker.keep(f"pin:{name}:{label}", label if label and label != name else name, conv, float(pin[1]), float(pin[2]), None, None, time.time())
    bridge.message(conv, name, text)


def core_place(node, name, lat, lon):
    tracker.keep(node, name[:40], ADVERTS, lat, lon, None, None, time.time())
    if core.is_home():
        bridge.announced(node, name, lat, lon)


radio = Radio()
core = Core(radio, store, set_status, setting, set_setting)
tracker = Tracker(radio, connect, setting, set_setting)
bridge = Bridge(radio, core, setting, set_setting, connect=connect)


def not_passed(conv, text):
    """An important message did not get through. Tell whoever gets alerts for its channel."""
    radio.alerts.message(conv, "Survival Kit", text)
    radio.push.message(conv, "Survival Kit", text)


bridge.on_fail = not_passed
network = Network(radio.alerts)
https = Https()
care = Care(STATE)
power = Power()
clock = Clock(network)
pins = Pins()
look = Look(setting, set_setting)
adding = Adding()
peers = Peers(radio, core, tracker, network, adding, connect, setting, set_setting)
setup = Setup(radio, tracker, setting, set_setting)
remote = Remote(radio, setup, setting, set_setting)
setup.allowed, setup.promised = remote.remember, remote.promise
remote.retired = tracker.ask_drop
move = Move(remote)
seen = Seen(radio, core, connect, setting, set_setting)
tracker.on_seen = seen.saw
core.on_text, core.on_place = core_text, core_place
radio.on_message = bridge.message
tracker.on_place = lambda *place: radio.is_home() and bridge.place(*place)
apps = Apps(STATE, setting, set_setting)
flasher = Flasher(radio, core, STATE, lambda: {1: "us", 3: "eu", 6: "au"}.get(radio.saved().get("region"), "us"), Firmware(STATE, setting, set_setting))
flasher.setup = setup


# ---------- access ----------
rate_lock = RLock()
rates = defaultdict(deque)
code_lock = RLock()


def limit(bucket, count, seconds):
    now = time.monotonic()
    with rate_lock:
        for key in [k for k, q in rates.items() if not q or q[-1] < now - 600]:
            del rates[key]
        queue = rates[bucket]
        while queue and queue[0] <= now - seconds:
            queue.popleft()
        if len(queue) >= count:
            abort(429, "Too many attempts. Wait a minute and try again.")
        queue.append(now)


def visitor():
    return request.headers.get("X-Kit-Mesh-Client", "unknown")


def random_code():
    taken = {c["text"] for c in channel_codes().values()} | {setting("code_text")}
    while True:
        code = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
        if code not in taken:
            return code


def channel_codes():
    """{conversation: {"id", "text"}}: one access code for each private channel."""
    return json.loads(setting("channel_codes", "{}"))


def reset_channel_code(conv, only_missing=False):
    with code_lock:
        codes = channel_codes()
        if not (only_missing and conv in codes):
            codes[conv] = {"id": secrets.token_hex(8), "text": random_code()}
            set_setting("channel_codes", json.dumps(codes))


keys = Keys(setting, set_setting, channel_codes)


def make_code():
    code = random_code()
    set_setting("code", generate_password_hash(code))
    set_setting("code_text", code)                               # Readable, so the kit can always show it
    set_setting("code_id", secrets.token_hex(8))


def is_admin():
    return request.path.startswith("/manager/mesh/") and request.headers.get("X-Kit-Mesh-Admin") == "1"


def account():
    """The signed-in account, if there is one, and what it may use."""
    return kit_guard.who(request.headers.get("Cookie"), is_local())


def manages(area):
    """Does this admin manage that part of the kit? Without a name, the web server used its own password prompt, which only knows the owner."""
    found = account()
    return is_admin() and (not found["name"] or area in found["rights"])


def is_local():
    """True only for a browser running on the kit itself. nginx sets these headers, so visitors cannot fake them."""
    client, server = visitor(), request.headers.get("X-Kit-Mesh-Server", "")
    if not server or client != server:
        return False
    # Only under the kit's own names, so another website open on the kit cannot pose as it.
    host = request.headers.get("X-Kit-Mesh-Host", "").lower()
    names = {"localhost", "survival-kit", "survival-kit.local", "survival-kit.home.arpa", server, f"[{server}]"}
    try:
        names.add(Path("/etc/kit-mesh/host").read_text().strip().lower())
    except OSError:
        pass
    return bool(host) and host in names


def plain():
    """Another device on an unencrypted link. Access codes are not enough there: private things need the admin sign-in."""
    return request.headers.get("X-Kit-Mesh-Scheme") == "http" and not is_admin() and not is_local() and kit_guard.plain_rule(request.headers.get("X-Kit-Mesh-Server", "")) != "codes"


def signed():
    """The account this browser is signed in to, or None. Asked once for each request. An unencrypted link does not count, as with codes."""
    if "signed" not in g:
        found = None if plain() or "kit_admin" not in request.headers.get("Cookie", "") else kit_guard.who(request.headers.get("Cookie"), is_local(), "http" if request.headers.get("X-Kit-Mesh-Scheme") == "http" else "https")
        g.signed = found if found and found["name"] and found.get("id") else None
    return g.signed


def reads_all():
    """An admin account that manages messages or LoRa radios reads every channel under Manage Messages, so here too."""
    return bool(signed()) and bool({"messages", "lora"} & set(signed()["rights"]))


def unlocked():
    """Full access: every private channel and direct messages."""
    return is_admin() or is_local() or all_by_code() or reads_all() or bool(signed()) and keys.look(signed()["id"])[2]


def all_by_code():
    code_id = setting("code_id")
    return bool(not plain() and code_id and compare_digest(session.get("code_id", ""), code_id)
                and time.time() - session.get("at", 0) < kit_guard.minutes() * 60)


def opened():
    """The private channels that are open for this visitor: with a code in this browser, or through their account."""
    kept, given, _ = keys.look(signed()["id"]) if signed() else (set(), set(), False)
    return by_code() | kept | given


def by_code():
    """The private channels this browser has a code for."""
    codes, held, last = channel_codes(), {} if plain() else session.get("channels", {}), kit_guard.minutes() * 60
    return {conv for conv, (code_id, at) in held.items()
            if conv in codes and compare_digest(code_id, codes[conv]["id"]) and time.time() - at < last}


@app.before_request
def gate():
    if request.path.startswith("/manager/") and not is_admin():
        abort(403)
    app.permanent_session_lifetime = kit_guard.minutes() * 60
    if request.path.startswith("/mesh/") and request.path.endswith("/") and ("code_id" in session or session.get("channels")):      # Opening a page counts as use
        full, open_now = all_by_code(), by_code()
        session.permanent = True
        if full:
            session["at"] = time.time()
        session["channels"] = {conv: [code_id, time.time()] for conv, (code_id, at) in session.get("channels", {}).items() if conv in open_now}
    # Browsers cannot add this header from another site without permission.
    if request.method == "POST" and request.headers.get("X-Kit-Mesh-Request") != "1":
        abort(403, "Reload the page and try again.")


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self'; "
        "form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
    return response


for _code in (400, 403, 404, 413, 429):
    app.register_error_handler(_code, lambda e: (jsonify(error=e.description), e.code))


@app.after_request
def audit(response):
    """Every change by an admin goes into the audit log, with what was changed. Only requests that came through the admin sign-in, and the power buttons of the kit's own screen."""
    try:
        own = request.path == "/mesh/power" and is_local()
        if request.method != "POST" or not (is_admin() or own) or g.get("noted") and response.status_code < 400:
            return response
        data = request.get_json(silent=True) if request.is_json else {}
        if own:
            found = ({"restart": "Restarted the kit", "shutdown": "Shut the kit down", "low": "Turned on low power mode", "normal": "Turned off low power mode"}.get((data or {}).get("action"), "Used the power buttons"), "On the kit’s own screen")
        else:
            found = kit_audit.describe(request.path, data, radio_name)
        if found:
            what, more = found
            if response.status_code >= 400:
                why = (response.get_json(silent=True) or {}).get("error", "") if response.is_json else ""
                what, more = what + ": refused", " · ".join(filter(None, [more[:50], str(why)]))
            note_change(what, more)
    except Exception:                                            # The change itself is done. It must not look failed because of the log
        log.exception("Audit log")
    return response


def radio_name(value):
    """A radio's name for its number or connection, so the log can be read."""
    if re.fullmatch(r"![0-9a-f]{8}", value):
        name = radio.node_name(value)
        name = remote.known().get(value, {}).get("name", "") if name == value else name
        return f"{name} ({value})" if name else ""
    return (radio.known().get(value) or {}).get("name", "") if ":" in value and not value.startswith(("prv:", "pub:", "dm:")) else ""


def note_change(what, more):
    g.noted = True
    kit_guard.noted("" if is_local() else visitor(), request.headers.get("User-Agent", ""), (account() or {}).get("name", ""), what, more)


def admin_only(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin():
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def field(name, longest):
    data = request.get_json(silent=True)
    value = data.get(name, "") if isinstance(data, dict) else ""
    if not isinstance(value, str) or len(value) > longest:
        abort(400, "That entry is too long.")
    return value.strip()


# ---------- pages ----------
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{{ title }} · Survival Kit</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/mesh/static/mesh.css">
<link rel="stylesheet" href="/home-button.css"></head><body><main class="shell mesh-shell" data-admin="{{ '1' if admin else '' }}">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / LORA MESH</p><h1>{{ title }}</h1>
<p class="intro">Text people beyond Wi-Fi range by radio, or leave a note for everyone on the kit’s Wi-Fi. No internet needed.</p></div>
<div class="mesh-row"><span id="radio" class="badge" role="status">Checking…</span>
{% if admin %}<a href="/manager/">Kit Administration</a>{% else %}<a href="/maps/">Map</a><a href="/manager/mesh/">Manage</a>{% endif %}</div></header>
<p id="notice" class="panel" role="status" hidden></p><p id="wrong-radio" class="panel mesh-warn" role="status" hidden></p>
<div data-listen></div>
{% if admin %}<label class="mesh-find">Find a setting <input id="find-setting" type="search" placeholder="Try location, role, code, or alerts" autocomplete="off"></label><ul id="found-settings" class="mesh-found" aria-live="polite" hidden></ul>{% endif %}<nav id="sections" class="mesh-tabs" aria-label="Sections of this page"></nav><nav id="subsections" class="mesh-subtabs" aria-label="Parts of this section" hidden></nav><p id="section-empty" class="panel muted" hidden></p>
{% if admin %}
<section class="panel" id="overview"><h2>Right now</h2><ul id="overview-now" class="mesh-links"></ul><h3>Common tasks</h3>
<div class="mesh-row"><a class="mesh-button" href="#private">Invite someone to a private channel</a><a class="mesh-button" href="#codes">Get or change an access code</a><a class="mesh-button" href="#board">Post a notice</a><a class="mesh-button" href="#flash">Set up a new radio</a><a class="mesh-button" href="#ask-places">Keep a radio’s place up to date</a><a class="mesh-button" href="#screen-alerts">Mute the kit’s screen</a></div></section>
<section class="panel" id="radios"><h2>Radios</h2><p class="muted">The kit uses one Meshtastic radio and one MeshCore radio at the same time. MeshCore needs USB. For Meshtastic, a radio on USB comes first, then remembered radios on Wi-Fi, then Bluetooth.</p>
<ul id="links" class="mesh-links"></ul>
<form id="name-form" hidden><h3>Name of the connected Meshtastic radio</h3><p class="muted">Everyone in radio range can see it. The short name labels the radio on small screens.</p>
<div class="mesh-row"><label>Name <input id="radio-name" maxlength="36" autocomplete="off" spellcheck="false" required></label><label>Short name <input id="radio-short" maxlength="4" size="5" autocomplete="off" spellcheck="false"></label><button>Rename</button></div></form>
<form id="core-form" hidden><h3>Connected MeshCore radio</h3><p id="core-state" class="muted"></p>
<div class="mesh-row"><label>Name <input id="core-name" maxlength="23" autocomplete="off" spellcheck="false" required></label><button>Rename</button><button type="button" id="core-announce">Announce it</button><button type="button" id="core-home" hidden>Use as the kit’s MeshCore radio</button></div></form>
<form id="core-tune" hidden><h3>MeshCore frequency</h3><p class="muted">Only radios with exactly the same settings can hear each other.</p><div class="mesh-row"><label>Usual settings for <select id="tune-place"><option value="">Choose…</option>{% for key, name, mhz, khz, sf, cr in core_places %}<option value="{{ key }}" data-tune="{{ [mhz, khz, sf, cr]|tojson|forceescape }}">{{ name }}</option>{% endfor %}</select></label></div>
<div class="mesh-row"><label>MHz <input id="tune-mhz" type="number" step="0.001" min="410" max="928" required></label><label>Bandwidth <select id="tune-khz"><option value="62.5">62.5 kHz</option><option value="125">125 kHz</option><option value="250">250 kHz</option><option value="500">500 kHz</option></select></label><label>Spreading factor <select id="tune-sf">{% for n in range(7, 13) %}<option>{{ n }}</option>{% endfor %}</select></label><label>Coding rate <select id="tune-cr">{% for n in range(5, 9) %}<option value="{{ n }}">4/{{ n }}</option>{% endfor %}</select></label><button>Change frequency</button></div></form>
<div class="mesh-checks"><label><input type="checkbox" id="radio-auto"> Connect to remembered radios automatically</label>
<label><input type="checkbox" id="radio-new"> Connect to new radios when they are plugged in</label></div>
<details id="wireless"><summary>Use a radio without a cable</summary><p id="air-state" class="muted"></p>
<div class="mesh-row"><button id="air-wifi" class="primary">Set up over Wi-Fi</button><button id="air-bt">Connect over Bluetooth</button><button id="air-off" hidden>Turn Bluetooth off</button></div>
<div id="bt-box" hidden><h3>Find the radio</h3><p id="bt-state" class="muted"></p><ul id="bt-found" class="mesh-links"></ul>
<form id="bt-pin-form" class="mesh-row" hidden><label>PIN on the radio’s screen <input id="bt-pin" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="off" size="8" required></label><button class="primary">Pair</button></form>
<div class="mesh-row"><button id="bt-scan">Search for radios</button><button id="bt-cancel" hidden>Cancel</button></div></div></details></section>
<section class="panel" id="bridge"><h2>Link Meshtastic and MeshCore</h2><p class="muted">Passes messages between two channels, so people on one network can talk with people on the other. Nothing passes until you link channels. Passed messages show the sender and start with [MT] or [MC].</p><p class="muted">Ordinary messages get one try. A message that starts with <strong>!!</strong> is important: the kit saves it, tries again for up to 6 hours, and tells you if it did not get through.</p>
<p id="bridge-need" class="muted"></p><ul id="bridge-links" class="mesh-links"></ul>
<form id="bridge-form"><h3>Link two channels</h3><div class="mesh-row"><label>Meshtastic <select id="bridge-tastic"></select></label><label>MeshCore <select id="bridge-core"></select></label></div>
<div class="mesh-checks"><label><input type="checkbox" id="bridge-messages" checked> Pass messages</label><label><input type="checkbox" id="bridge-places"> Pass locations</label></div>
<p id="bridge-about" class="muted"></p><div class="mesh-row"><button class="primary">Link</button></div></form></section>
<section class="panel" id="flash"><h2>Set up a new radio</h2><p class="muted">Makes a new, blank or broken Heltec V4 work, or switches one between Meshtastic and MeshCore. No internet needed. The two networks cannot hear each other, but the kit can link them.</p>
<p id="flash-none" class="muted">Plug the radio into the kit by USB, with its antenna attached. If it does not appear here, unplug it, hold its PRG button while you plug it back in, then let go.</p>
<form id="flash-form" hidden><div class="mesh-row"><label>Radio <select id="flash-radio"></select></label><label>Install <select id="flash-kind"></select></label>
<label>Used in <select id="flash-region"></select></label><label>Name <input id="flash-name" maxlength="23" size="16" autocomplete="off" spellcheck="false" placeholder="Optional"></label></div>
<div class="mesh-row" id="flash-secret-row" hidden><label>Admin password for the repeater <input id="flash-secret" type="password" minlength="8" maxlength="15" autocomplete="new-password"></label><span class="muted">8 to 15 characters. Write it down: you need it to manage the repeater by radio.</span></div>
<p id="flash-about" class="muted"></p><div class="mesh-checks"><label><input type="checkbox" id="flash-backup" checked> Save a copy of the radio first, about 2 minutes. Not needed for a new radio</label></div>
<div id="new-options"><p id="new-none" class="muted">The kit has no private channel yet. Create one first if this radio should talk privately with the kit.</p>
<div id="new-channels"><p><strong>Put these private channels on it</strong></p><div id="new-names" class="mesh-checks"></div>
<div class="mesh-row"><label>Shares its location with <select id="new-place"></select></label></div>
<div id="new-rest"><p class="muted">Also allow location on these. Away from the kit, a radio announces its location only on the channel chosen above. On these it answers when someone asks.</p><div id="new-also" class="mesh-checks"></div></div></div>
<div class="mesh-checks"><label><input type="checkbox" id="new-gps" checked> Turn on its GPS. Needs a GPS module, and uses more battery</label></div><div class="mesh-row"><label>Clock on its screen <select id="new-zone"></select></label></div><div class="mesh-checks"><label><input type="checkbox" id="new-manage"> Let this kit manage it by radio later. Off unless you tick it</label></div></div>
<div class="mesh-row"><button class="primary">Install</button></div></form>
<div id="flash-job" hidden><p id="flash-state" role="status"></p><progress id="flash-bar" max="100" aria-label="Progress"></progress><div class="mesh-row"><button id="flash-ok" hidden>OK</button></div></div>
<div id="fw"><h3>Firmware versions</h3><p class="muted">What new radios get. With internet, the kit can get newer stable versions from their makers on GitHub. It checks each file before it keeps it.</p><p id="fw-state" role="status" hidden></p><ul id="fw-list" class="mesh-links"></ul></div>
<div id="flash-saved" hidden><h3>Saved copies</h3><p class="muted">A copy holds the radio’s names, settings and private channel keys. It only fits the radio it came from. The kit keeps the newest 5 for each radio.</p><ul id="flash-copies" class="mesh-links"></ul></div></section>
<section class="panel" id="codes"><h2>Access codes</h2><p id="code-state" class="muted"></p><dl id="all-codes" class="mesh-codes"></dl>
<div id="accounts-box" hidden><h3>Channels for accounts</h3><p class="muted">Accounts keep the codes they enter. You can also open a channel for an account without a code.</p><p id="accounts-none" class="muted"></p><div id="accounts-pick" class="mesh-row"><label>Account <select id="account-who"></select></label></div><div id="account-channels" class="mesh-checks"></div><p id="account-note" class="muted"></p></div>
<div class="mesh-row"><button id="toggle-send"></button></div><p id="locked-out" class="mesh-warn" hidden></p><p class="muted">Wrong tries are counted. <a href="/manager/sign-in/">Accounts &amp; sign-ins</a> shows them, and lets a locked-out device back in.</p></section>
<section class="panel" id="private"><h2>Private channels</h2><p class="muted">Members scan the QR code in the Meshtastic or MeshCore app. Anyone who has it can read and send on that channel, so share it carefully.</p>
<div class="mesh-row"><select id="share-channel" aria-label="Channel to share"></select><button id="share">Show QR code</button></div>
<div id="share-box" hidden><img id="share-qr" alt="QR code to join the channel"><p><button id="share-hide">Hide</button></p></div>
<form id="add-channel" class="mesh-row"><input id="channel-name" maxlength="11" placeholder="New channel name" aria-label="New channel name" required><select id="channel-net" aria-label="Network of the new channel"><option value="tastic">Meshtastic</option><option value="core">MeshCore</option></select><button>Create</button></form>
<form id="main-form" class="mesh-row" hidden><label>Main channel <select id="main-channel"></select></label><button>Save</button><span class="muted">New radios get this one, and share their location there, unless you choose otherwise.</span></form></section>
<section class="panel" id="give"><h2>Give a radio the private channels</h2><p id="pair-state" class="muted"></p>
<form id="give-form" hidden><div id="give-channels"><p><strong>Channels to put on it</strong></p><div id="give-names" class="mesh-checks"></div>
<div class="mesh-row"><label>Shares its location with <select id="give-place"></select></label></div>
<div id="give-rest"><p class="muted">Also allow location on these. Away from the kit, a radio announces its location only on the channel chosen above. On these it answers when someone asks.</p><div id="give-also" class="mesh-checks"></div></div></div>
<div class="mesh-checks"><label><input type="checkbox" id="give-gps" checked> Turn on its GPS. Needs a GPS module, and uses more battery</label></div><div class="mesh-row"><label>Clock on its screen <select id="give-zone"></select></label></div><div class="mesh-checks"><label><input type="checkbox" id="give-manage"> Let this kit manage it by radio later. Off unless you tick it</label></div>
<div class="mesh-row"><button class="primary">Set up this radio</button></div></form><div class="mesh-row"><button id="make-home" hidden>Use as the kit’s radio</button></div>
<div id="bring" hidden><h3>Add this radio’s channels to the kit</h3><form id="bring-form"><p id="bring-intro" class="muted">This radio has private channels that the kit does not. Tick the ones the kit should join.</p><p id="bring-warning" class="mesh-warn"></p>
<div id="bring-list" class="mesh-checks"></div><div class="mesh-row"><button id="bring-go">Add to the kit</button></div></form>
<div id="bring-waiting"><p id="bring-text" role="status"></p><div class="mesh-row"><button id="bring-drop">Do not add them</button></div></div></div></section>
<section class="panel" id="manage"><h2>Manage radios from the kit</h2><p class="muted">Check and change other Meshtastic radios by radio, without touching them. A radio only allows this if someone turned it on while it was plugged into the kit. Works through the kit’s own radio, and uses shared airtime.</p>
<div id="manage-here" class="mesh-box" hidden><p id="manage-here-text"></p><div class="mesh-row"><button id="manage-allow" class="primary">Let the kit manage it</button><button id="manage-stop">Stop letting the kit manage it</button><button id="manage-retire">Take it off the kit’s network</button></div></div>
<p id="manage-proof" role="status" hidden></p><p id="manage-job" role="status" hidden></p><div class="mesh-row"><button id="manage-job-ok" hidden>OK</button></div>
<p id="manage-none" class="muted">No radio allows it yet. Plug one into the kit by USB, or tick the box when you set up a new one.</p><div id="manage-pick" class="mesh-subtabs" role="group" aria-label="Radio to manage" hidden></div><div id="manage-list"></div></section>
<section class="panel" id="move"><h2>Move radios to another LoRa speed</h2><p class="muted">Changes the speed of several radios in the right order, with the kit’s own radio last. First the kit asks each radio how it is reached. Nothing changes until you confirm the plan. Slower speeds reach farther, faster ones carry more messages.</p>
<p id="move-none" class="muted">No radio lets the kit manage it yet. Turn that on under Manage by radio first.</p><p id="move-note" role="status" hidden></p>
<form id="move-form" hidden><p><strong>Radios to move</strong></p><div id="move-radios" class="mesh-checks"></div><div class="mesh-row"><label>New LoRa speed <select id="move-preset"></select></label><button class="primary">Find the best order</button></div></form>
<div id="move-plan" hidden><h3 id="move-title"></h3><ol id="move-order"></ol><div id="move-warn"></div>
<form id="move-confirm" hidden><div class="mesh-row"><label>Type MOVE to confirm <input id="move-typed" autocomplete="off" spellcheck="false" size="8" required></label><button class="danger">Move them</button></div></form>
<div id="move-buttons" class="mesh-row"></div></div></section>
<section class="panel" id="settings"><h2>Settings of the connected radio</h2><p id="set-none" class="muted">Connect a Meshtastic radio to change its settings.</p>
<template id="zone-list" data-kit="{{ zone_name }}">{% for name, text in zones %}<option value="{{ name }}">{{ text }}</option>{% endfor %}</template><form id="set-form" hidden><p><strong id="set-who"></strong></p><h3>Location</h3>
<div class="mesh-checks"><label><input type="checkbox" id="set-gps"> GPS on</label></div><p id="set-gps-note" class="muted"></p>
<p id="set-managed" class="muted">Which channels get its location is chosen under <a href="#location">Kit location</a>.</p><p id="set-public" class="mesh-warn">This radio shares its location on a public channel now. Saving turns that off.</p>
<div id="set-where"><div class="mesh-row"><label>Shares its location with <select id="set-place"></select></label></div>
<div id="set-rest"><p class="muted">Also allow location on these. Away from the kit, a radio announces its location only on the channel chosen above. On these it answers when someone asks.</p><div id="set-also" class="mesh-checks"></div></div></div>
<div class="mesh-row"><label>Sends it every <select id="set-every"></select></label></div><div class="mesh-checks"><label><input type="checkbox" id="set-smart"> Send sooner when it moves</label></div>
<h3>Radio</h3><div class="mesh-row"><label>Role <select id="set-role"></select></label><label>LoRa speed <select id="set-preset"></select></label></div><p id="set-role-about" class="muted"></p><p id="set-preset-about" class="muted"></p><div class="mesh-row"><label>Messages may be passed on <select id="set-hops"></select> times</label><label>Screen turns off after <select id="set-screen"></select></label><label>Clock on its screen <select id="set-zone"></select></label></div>
<div class="mesh-row"><button class="primary">Save settings</button></div></form><form id="zone-form"><h3>Clock for every radio</h3><div class="mesh-row"><label>Default time zone <select id="zone-default"></select></label><button>Save</button></div><p class="muted">Radios use this unless you choose another for one of them. A radio that is not connected changes the next time it connects to the kit.</p></form></section>
<section class="panel" id="kit-bot"><h2>Kit bot</h2><p class="muted">Send ? on a private channel to see what it can do. If someone writes “help”, that stays a normal message, and the bot says to send ? for its commands.</p><p id="bot-state"></p>
<div class="mesh-row"><button id="toggle-bot"></button><button id="toggle-public"></button><button id="toggle-where"></button></div>
<h3>Messages to and from the bot</h3><div class="mesh-checks" id="bot-show"><label><input type="checkbox" value="tab"> Show them in their own tab, Kit bot, instead of their channels</label><label><input type="checkbox" value="new"> Count them as new messages</label>
<label><input type="checkbox" value="alert"> Alert people about them: popups, sounds and phones</label></div><p class="muted">This applies to everyone who uses the kit, and to messages that are here already.</p></section>
<section class="panel" id="location"><h2>Kit location</h2><p class="muted">Shares the kit’s GPS position by radio, so people see the kit on their own map. The radio does not need GPS.</p>
<form id="track-form"><div class="mesh-row"><label>Share on <select id="track-conv"></select></label><label>Every <select id="track-every"><option value="5">5 minutes</option><option value="15">15 minutes</option><option value="30">30 minutes</option><option value="60">hour</option></select></label><button>Save</button></div>
<div id="track-rest" hidden><p class="muted">Also share on:</p><div id="track-also" class="mesh-checks"></div></div></form>
<p id="track-state" role="status"></p><div class="mesh-row"><button id="track-radio" hidden>Share through this radio</button><a class="mesh-button" href="/maps/">Open the map</a><button id="track-clear">Clear location history</button></div><p class="muted">The GPS and location of the radio itself are in <a href="#settings">Settings of the connected radio</a>.</p></section>
<section class="panel" id="ask-places"><h2>Ask radios for their location</h2><form id="ask-form"><p class="muted">On a busy network, radios that stay in one place may send their location only every few hours. The kit can ask the radios you choose, on their private channel, when their location is older than this. A radio answers only if it shares its location on that channel.</p>
<div id="ask-radios" class="mesh-checks"></div><p id="ask-none" class="muted" hidden>No radio has been heard on a private channel yet.</p>
<div class="mesh-row"><label>Ask after <select id="ask-every"><option value="15">15 minutes</option><option value="30">30 minutes</option><option value="60">1 hour</option><option value="120">2 hours</option></select></label><button>Save</button></div><p id="ask-state" role="status"></p></form></section>
<section class="panel" id="screen-alerts"><h2>Alerts on the kit’s screen</h2><p id="alert-state" class="muted"></p><div id="alert-list" class="mesh-checks"></div>
<div class="mesh-row"><button id="alert-hour">Mute 1 hour</button><button id="alert-mute"></button><button id="alert-test">Test</button></div>
<p><label>Turn the kit’s screen off when nobody touches it <select id="alert-rest"><option value="5">after 5 minutes</option><option value="10">after 10 minutes</option><option value="15">after 15 minutes</option><option value="30">after 30 minutes</option><option value="60">after 1 hour</option><option value="0">never</option></select></label></p><div id="alert-screen" class="mesh-checks"></div><p class="muted">A touch or a key always wakes it. Some browsers keep the screen on for a video by themselves. <a href="/manager/care/#low">Low power mode</a> has its own time.</p></section>
<section class="panel" id="app-choice"><h2>Phone apps people can download</h2><p class="muted">Offered on the Messages page, so a new radio is useful without internet. Android only.</p><ul id="app-files" class="mesh-links"></ul>
<div id="app-job" hidden><p id="app-job-state" role="status"></p><div class="mesh-row"><button id="app-job-ok">OK</button></div></div>
<details><summary>Add an app file</summary><form id="app-add"><div class="mesh-row"><label>File <input type="file" id="app-file" accept=".apk,application/vnd.android.package-archive" required></label>
<label>SHA-256 from its makers <input id="app-sum" autocomplete="off" spellcheck="false" placeholder="Optional, recommended"></label><button>Add</button></div><p id="app-add-state" class="muted" role="status"></p></form></details></section>
{% endif %}
<p id="pinned" class="panel mesh-pinned" hidden></p>
<section id="plain-box" class="panel" hidden><h2>Write and read private messages</h2><p id="plain-text"></p><p><a id="plain-go" href="/secure/?to=/mesh/">Open the secure address</a></p></section>
<section id="unlock-box" class="panel" hidden><h2 id="unlock-title">Enter an access code to send</h2><p class="muted">A code opens its private channel here. Ask the kit operator for one.</p>
<form id="unlock" class="mesh-row"><input id="code" maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" aria-label="Access code" required><button class="primary">Unlock</button></form><div id="held" class="mesh-row" hidden><span class="muted">This browser remembers your access codes.</span><button id="forget" type="button">Log out</button></div><div id="my-keys"></div></section>
<div class="mesh-layout" id="chat"><section class="panel mesh-chat"><div id="tabs" class="mesh-row" role="group" aria-label="Conversations"></div>
<p id="about" class="muted"></p><p id="bot-manage" hidden><a href="/manager/mesh/#kit-bot">Kit bot settings</a></p><div id="bot-people" class="mesh-row" role="group" aria-label="People who wrote to the bot" hidden></div><p id="quiet" class="mesh-warn" role="status" hidden></p><div id="quiet-do" class="mesh-row" hidden></div><div id="urgent" role="status"></div><div id="messages" class="mesh-messages" role="log" aria-live="polite" tabindex="0"></div>
<form id="compose" hidden><div class="mesh-row"><label>Your name <input id="author" maxlength="20" required></label><span id="count" class="muted"></span></div>
<textarea id="text" rows="2" aria-label="Message" placeholder="Write a short message" required></textarea>
<div class="mesh-checks" id="important-row" hidden><label><input type="checkbox" id="important"> Important: keep trying to pass this on to the linked channel, for up to 6 hours</label></div>
<div class="mesh-row"><button class="primary" id="send">Send by radio</button><span class="muted">Uses shared airtime. Keep it short.</span></div></form></section>
<aside class="panel"><h2>Nearby radios</h2><p id="node-note" class="muted"></p><p><a class="mesh-button" href="{{ '/manager' if admin else '' }}/mesh/radios/">Known radios and history</a></p><ul id="nodes" class="mesh-nodes"></ul></aside></div>
<section class="panel" id="board"><h2>Message board</h2><p class="muted">For everyone on the kit’s Wi-Fi. Posts stay on this kit and are not sent by radio.</p>
<p id="board-state" role="status">Loading…</p><p id="board-said" role="status" hidden></p>
{% if admin %}<div class="mesh-row"><button id="board-code">New posting code</button><button id="board-lock">Stop guest posts</button></div>
<p id="board-new" hidden>New posting code: <strong id="board-new-code"></strong><br><span class="muted">Write it down or share it now. The kit cannot show it again.</span></p>
<form id="board-notice"><h3>Post a notice</h3><textarea id="board-text" rows="3" maxlength="600" aria-label="Notice" placeholder="Everyone on the kit can read this" required></textarea>
<div class="mesh-checks"><label><input type="checkbox" id="board-pin" checked> Pin it, so it also shows above the messages</label></div><div class="mesh-row"><button class="primary">Post notice</button></div></form>
{% else %}<form id="board-form" hidden><h3>Write on the board</h3><div class="mesh-row"><label>Your name <input id="board-author" maxlength="32" autocomplete="nickname" required></label><label>About <select id="board-tag"></select></label>
<label>Posting code <input id="board-pass" maxlength="24" size="12" autocomplete="off" autocapitalize="characters" spellcheck="false" required></label></div>
<textarea id="board-text" rows="3" maxlength="600" aria-label="Post" placeholder="Everyone on the kit can read this" required></textarea><div class="mesh-row"><button class="primary">Post</button><span class="muted">Ask the kit operator for the posting code.</span></div></form>{% endif %}
<h3>Posts</h3><ul id="board-posts" class="mesh-links"></ul>{% if admin %}<div class="mesh-row" id="board-clear" hidden><button id="board-clear-all">Clear the whole board</button></div>{% endif %}</section>
<section id="kit-code" class="panel" hidden><h2>Access codes</h2><dl id="kit-codes" class="mesh-codes"></dl><p class="muted">Guests enter a code on their phone or laptop. A channel’s code opens only that channel. “Everything” opens all channels and direct messages. The kit itself never needs one.</p></section>
<section class="panel" id="device"><h2>Alerts on this device</h2><p id="device-state" class="muted"></p>
<p id="device-secure" hidden>For popups outside this page, <a href="#">open the secure page</a>.</p>
<div id="device-list" class="mesh-checks" hidden></div><div class="mesh-row"><button id="device-toggle" class="primary">Turn on alerts</button></div>
<div id="app-box" hidden><h3>When this page is closed</h3><p id="app-note" class="muted"></p><div class="mesh-row"><a id="app-get" class="mesh-button" href="/mesh/ntfy.apk">Get the ntfy app</a></div>
<div id="app-links" class="mesh-row" hidden></div><p id="app-desktop" class="muted" hidden>Open this page on the Android phone to see the subscribe buttons.</p></div></section>
<section class="panel" id="phone-apps" hidden><h2>Phone apps</h2><p class="muted">For Android phones, straight from this kit. After the download, open the file and allow your browser to install apps if Android asks. iPhones can only get apps from the App Store, so install those while you have internet.</p>
<ul id="phone-app-list" class="mesh-links"></ul></section>
<div id="toasts" role="status" aria-live="polite"></div>
</main><script src="/mesh/static/alerts.js"></script><script src="/mesh/static/mesh.js"></script>{% if admin %}<script src="/mesh/static/setup.js"></script><script src="/mesh/static/filter.js"></script><script src="/mesh/static/move.js"></script><script src="/mesh/static/remote.js"></script>{% endif %}<script src="/mesh/static/sections.js"></script><script src="/mesh/static/board.js"></script></body></html>"""


@app.get("/mesh/")
@app.get("/manager/mesh/")
def page():
    return render_template_string(PAGE, admin=is_admin(), title="Manage Messages" if is_admin() else "Messages",
                                  zones=kit_setup.zones() if is_admin() else [], core_places=[(k, *(r[i] for i in (0, 2, 3, 4, 5))) for k, r in FLASH_REGIONS.items()], zone_name=kit_setup.zone_name() if kit_setup.zone() else "")


@app.get("/mesh/sw.js")
def worker():
    return app.send_static_file("sw.js")


@app.get("/mesh/ntfy.apk")
@app.get("/mesh/apps/<file_id>.apk")
def phone_app(file_id=""):
    if not file_id:
        file_id = next((a["id"] for a in apps.offered() if a["package"] == "io.heckel.ntfy"), "")
    file = apps.path(file_id)
    if file is None:
        abort(404, "The kit is not offering that app now.")
    name = re.sub(r"[^A-Za-z0-9.]+", "-", f"{file.get('name') or file['package']}-{file['version']}").strip("-")
    return send_file(file["path"], as_attachment=True, download_name=name + ".apk", mimetype="application/vnd.android.package-archive")


@app.get("/mesh/network.json")
def network_question():
    """Only the kit's own screen is told about a new network here. Admins ask below."""
    return jsonify(ask=network.waiting()) if is_local() else jsonify(ask=None, stop=True)


@app.get("/manager/mesh/network.json")
@admin_only
def network_view():
    return jsonify(network.view(visitor()))


@app.post("/manager/mesh/network")
@admin_only
def network_choice():
    try:
        network.choose(visitor(), request.get_json(silent=True) or {})
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


def radio_channels():
    return [c for c in radio.all_channels() if c["net"] != "kits"]


def from_kit(conv, name, body):
    radio.alerts.message(conv, name, body)
    radio.push.message(conv, name, body)


peers.on_message = from_kit


@app.get("/mesh/kits.json")
def kits_around():
    return jsonify(on=peers.on(), kits=peers.around(), now=time.time())


@app.get("/manager/mesh/kits.json")
@admin_only
def kits():
    return jsonify(peers.summary(radio_channels()))


@app.post("/manager/mesh/kits")
@admin_only
def kits_change():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    try:
        if data.get("action") == "code":
            return jsonify(code=peers.saved["code"])
        if data.get("action") == "browse":
            return jsonify(files=peers.browse(str(data.get("id"))), kinds=list(adding.view()["kinds"]))
        if data.get("action") == "copy":
            return jsonify(job=peers.copy(str(data.get("id")), data.get("file")))
        peers.change(data, [c["conv"] for c in radio_channels()])
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/https")
@admin_only
def https_choice():
    request.max_content_length = 65536                               # A certificate chain with its key
    try:
        https.choose(request.get_json(silent=True) or {})
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.get("/manager/mesh/care.json")
@admin_only
def care_view():
    return jsonify(care.view())


@app.get("/manager/mesh/jobs.json")
@admin_only
def jobs_view():
    """What the kit is busy with, for the button on every page. Ended jobs stay a while, so nobody misses a failure."""
    rows, now = [], time.time()

    def add(key, title, page, state, text, percent=None, detail=""):
        rows.append({"key": key, "title": title, "page": page, "state": state, "text": text or "", "percent": percent, "detail": detail or ""})
    job = care.now()[2] or {}
    if job.get("what") in TITLES and (job.get("state") == "working" or job["what"] != "check" and now - job.get("ended", 0) < 1800):
        ended = job.get("state") != "working"
        add(f"care-{job.get('began', 0)}", TITLES[job["what"]], "/manager/care/", "failed" if job.get("state") == "failed" or job.get("worry") else job.get("state"),
            job.get("said") if ended else job.get("step"), None if ended else job.get("percent"), "" if ended else job.get("detail"))
    for job in adding.view()["jobs"]:
        ended = job["state"] in ("done", "failed")
        if "by" in job:                                         # Files from users show on the upload page only
            continue
        if job["state"] in ("uploading", "waiting", "working") or ended and now - (job.get("at") or 0) < 1800:
            text = job.get("said") or {"uploading": "Uploading", "waiting": "Waiting for its turn", "working": "Working", "done": "Done", "failed": "This did not work."}[job["state"]]
            add("add-" + str(job["id"]), ("Remove " if job.get("removing") else "") + str(job["title"]), "/manager/add/", job["state"] if ended else "working", text,
                (job["got"] * 100 // job["size"] if job.get("size") else None) if job["state"] == "uploading" else None if ended else job.get("percent"))
    for name, title, job in (("flash", "Setting up a radio", flasher.job), ("firmware", "Radio firmware", flasher.firmware.job), ("apps", "Phone app", apps.job)):
        if job and job["state"] == "working":
            add(name, title, "/manager/mesh/", "working", job.get("step") or "Downloading " + str(job.get("name", "")), job.get("percent"))
    return jsonify(jobs=rows)


@app.post("/manager/mesh/care")
@admin_only
def care_choice():
    """Backups, updates and power. The root helper does the work."""
    wanted = request.get_json(silent=True)
    wanted = wanted if isinstance(wanted, dict) else {}
    busy_with_radio(wanted.get("action"))
    try:
        care.ask(wanted)
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


def busy_with_radio(action):
    if action in ("restart", "shutdown", "update", "install") and flasher.job and flasher.job["state"] == "working":
        abort(400, "The kit is setting up a radio. Wait until that is done.")


@app.get("/manager/mesh/power.json")
@admin_only
def power_view():
    return jsonify(power.view())


@app.post("/manager/mesh/power")
@admin_only
def power_choice():
    wanted = request.get_json(silent=True)
    wanted = wanted if isinstance(wanted, dict) else {}
    try:
        power.set(wanted.get("on"), wanted.get("choices"))
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.get("/mesh/clock.json")
def clock_view():
    return jsonify(clock.view(visitor()))


@app.post("/manager/mesh/clock")
@admin_only
def clock_choice():
    try:
        clock.choose(request.get_json(silent=True))
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.get("/mesh/look.json")
def look_view():
    return jsonify(look.view())


@app.get("/mesh/look/<key>.json")
def look_theme(key):
    return jsonify(look.theme(key) or abort(404))


@app.get("/manager/mesh/look.json")
@admin_only
def look_admin():
    return jsonify(admin=True)


@app.post("/manager/mesh/look")
@admin_only
def look_change():
    request.max_content_length = 900_000                              # A theme with its pictures
    wanted = request.get_json(silent=True)
    try:
        look.change(wanted if isinstance(wanted, dict) else {})
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.get("/manager/mesh/pins.json")
@admin_only
def pins_view():
    return jsonify(pins.view())


@app.post("/manager/mesh/pins")
@admin_only
def pins_choice():
    wanted = request.get_json(silent=True)
    try:
        pins.ask(wanted if isinstance(wanted, dict) else {})
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/mesh/power")
def own_power():
    """The kit's own screen may turn it off without a sign-in: whoever stands there could pull the plug."""
    if not is_local():
        abort(403, "Only the kit’s own screen can do that here. Admins use Kit Administration.")
    action = field("action", 12)
    if action not in ("restart", "shutdown", "low", "normal"):
        abort(400, "Unknown action.")
    busy_with_radio(action)
    try:
        if action in ("low", "normal"):
            power.set(action == "low")
        else:
            care.ask({"action": action})
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/care/upload")
@admin_only
def care_upload():
    request.max_content_length = LARGEST_UPDATE
    try:
        name = care.receive(request.stream, request.content_length or 0, unquote(request.headers.get("X-File-Name", ""))[:300])
    except ValueError as error:
        abort(400, str(error))
    except OSError:
        log.exception("Update upload")
        abort(400, "The kit could not save that file.")
    return jsonify(ok=True, name=name)


ADD_AREAS = {"video": "videos", "maps": "maps", "library": "library", "files": "library"}


@app.get("/manager/mesh/add.json")
@admin_only
def add_view():
    shown = adding.view()
    mine = [kind for kind in shown["kinds"] if manages(ADD_AREAS.get(kind, ""))]
    return jsonify(shown | {"kinds": {kind: ends for kind, ends in shown["kinds"].items() if kind in mine}, "jobs": [job for job in shown["jobs"] if job["kind"] in mine],
                            **({"share": share_rules() | {"used": adding.from_users(), "whos": WHO, "mosts": MOST, "rooms": ROOM, "safe": SAFE}} if "files" in mine else {})})


@app.get("/manager/mesh/add/<key>/file")
@admin_only
def add_held(key):
    """A file that waits for an admin. Always saved, never opened in this site."""
    if not manages(ADD_AREAS.get(adding.kind(key), "")):
        abort(403, "Your account does not manage that part of the kit.")
    try:
        path, name = adding.held(key)
        return send_file(path, "application/octet-stream", as_attachment=True, download_name=name, max_age=0)
    except (ValueError, LookupError, OSError):
        abort(404)


def share_rules():
    """May people without an admin account send in files, and how much?"""
    number = lambda name, choices, usual: int(setting(name, str(usual))) if setting(name, str(usual)) in map(str, choices) else usual
    return {"who": setting("share_who", "off") if setting("share_who", "off") in WHO else "off", "check": setting("share_check", "1") != "0", "most": number("share_most", MOST, 100), "room": number("share_room", ROOM, 2)}


def share_choose(wanted):
    if wanted.get("who") not in WHO or type(wanted.get("check")) is not bool or type(wanted.get("most")) is not int or wanted["most"] not in MOST or type(wanted.get("room")) is not int or wanted["room"] not in ROOM:
        raise ValueError("That choice is not valid.")
    for name in ("who", "most", "room"):
        set_setting("share_" + name, str(wanted[name]))
    set_setting("share_check", "1" if wanted["check"] else "0")
    note_change("Changed who can send in files", f"{ {'off': 'only admins', 'accounts': 'people with an account', 'everyone': 'everyone'}[wanted['who']] }, {'an admin checks first' if wanted['check'] else 'shown without a check'}, up to {wanted['most']} MB each and {wanted['room']} GB in all")
    return share_rules()


def sender():
    """Who sends in a file, if they may. Otherwise None."""
    who, found = share_rules()["who"], account() or {}
    if who == "off" or who == "accounts" and not found.get("name") and not is_local():
        return None
    name = found.get("name") or ("The kit’s own screen" if is_local() else "")
    return {"key": "account:" + found["name"] if found.get("name") else "device:" + visitor(), "name": name or visitor()}


@app.get("/mesh/add.json")
def share_view():
    rules = share_rules()
    return jsonify(who=rules["who"], may=bool(sender()) and adding.ready(), check=rules["check"], most=rules["most"] * 1_000_000, kinds=SAFE, piece=PIECE)


@app.post("/mesh/add")
def share_choice():
    """Files from people without an admin account. The number of an upload is secret, so it also proves whose it is."""
    wanted = request.get_json(silent=True)
    wanted = wanted if isinstance(wanted, dict) else {}
    action, key = wanted.get("action"), wanted.get("id")
    if action == "look":
        ids = [i for i in wanted.get("ids") or [] if isinstance(i, str)][:40] if isinstance(wanted.get("ids"), list) else []
        return jsonify(jobs=[{k: v for k, v in job.items() if k != "by"} for job in adding.view()["jobs"] if job["id"] in ids and "by" in job])
    person = sender()
    if not person:
        abort(403, "Only admins can add files right now." if share_rules()["who"] == "off" else "Sign in to add files.")
    try:
        if action == "begin":
            limit("share:" + person["key"], 30, 600)
            return jsonify({k: v for k, v in adding.begin({**wanted, "kind": "files"}, person, share_rules()).items() if k != "by"})
        if action == "cancel" and isinstance(key, str) and adding.theirs(key):
            adding.cancel(key)
            return jsonify(ok=True)
    except (ValueError, LookupError) as error:
        abort(400, str(error))
    abort(400, "Unknown action.")


@app.post("/mesh/add/<key>")
def share_piece(key):
    if not sender() or not adding.theirs(key):
        abort(403, "The kit does not take this file any more.")
    request.max_content_length = PIECE
    try:
        job = adding.piece(key, request.args.get("at", -1, int), request.get_data(), share_rules()["check"])
    except LookupError as error:
        abort(404, str(error))
    except ValueError as error:
        abort(400, str(error))
    except OSError:
        log.exception("Upload")
        abort(400, "The kit could not save that. It may be out of space.")
    if job["got"] == job["size"] and request.content_length:
        kit_guard.noted("" if is_local() else visitor(), request.headers.get("User-Agent", ""), (account() or {}).get("name", ""), "Sent in a file", job["name"])
    return jsonify({k: v for k, v in job.items() if k != "by"})


@app.post("/manager/mesh/add")
@admin_only
def add_choice():
    """Uploads for videos, maps, the library and other files: start, remove, or cancel one."""
    wanted = request.get_json(silent=True)
    wanted = wanted if isinstance(wanted, dict) else {}
    try:
        if not manages("library" if wanted.get("action") == "share" else ADD_AREAS.get(adding.kind(wanted.get("id")) if wanted.get("action") in ("cancel", "approve") else wanted.get("kind"), "")):
            abort(403, "Your account does not manage that part of the kit.")
        if wanted.get("action") == "begin":
            return jsonify(adding.begin(wanted))
        if wanted.get("action") == "remove":
            return jsonify(adding.remove(wanted.get("kind"), wanted.get("target"), wanted.get("title")))
        if wanted.get("action") == "cancel":
            adding.cancel(wanted.get("id"))
            return jsonify(ok=True)
        if wanted.get("action") == "approve":
            job = adding.approve(wanted.get("id"))
            note_change("Added a file that a user sent in", f"{job['title']}, from {job['by']}")
            return jsonify(job)
        if wanted.get("action") == "share":
            return jsonify(share_choose(wanted))
    except (ValueError, LookupError) as error:
        abort(400, str(error))
    abort(400, "Unknown action.")


@app.post("/manager/mesh/add/<key>")
@admin_only
def add_piece(key):
    if not manages(ADD_AREAS.get(adding.kind(key), "")):
        abort(403, "Your account does not manage that part of the kit.")
    request.max_content_length = PIECE
    try:
        return jsonify(adding.piece(key, request.args.get("at", -1, int), request.get_data()))
    except LookupError as error:
        abort(404, str(error))
    except ValueError as error:
        abort(400, str(error))
    except OSError:
        log.exception("Upload")
        abort(400, "The kit could not save that. It may be out of space.")


@app.get("/mesh/status.json")
def status():
    recent = [n for n in radio.everyone() if n["heard"] and time.time() - n["heard"] < 7200]
    ear = globals().get("sdr")                                # Only when the SDR update is installed
    ear = ear.summary(False) if ear else {}
    return jsonify(connected=radio.summary()["connected"] or bool(core.link), problem=radio.summary()["problem"], nearby=len(recent),
                   radios=[found for found in (radio.health(), core.health()) if found], sdr={"state": ear["state"], "net": ear["net"]} if ear.get("ready") else None, now=time.time())


@app.get("/mesh/state.json")
@app.get("/manager/mesh/state.json")
def state():
    full = unlocked()
    quiet = unheard(full)
    mine = set() if full else opened()
    present = radio.all_channels()
    for channel in present:
        if not channel["public"]:
            reset_channel_code(channel["conv"], only_missing=True)
    channels = [c for c in present if full or c["public"] or c["conv"] in mine]
    where, args = ("", []) if full else (f"WHERE conv LIKE 'pub:%' OR conv IN ({','.join('?' * len(mine))})", sorted(mine))
    with closing(connect()) as db:
        rows = db.execute(f"SELECT * FROM messages {where} ORDER BY id DESC LIMIT 400", args).fetchall()
    view = bot_view()
    messages = [{**{k: row[k] for k in ("id", "conv", "outgoing", "name", "body", "at", "status", "detail", "peer")}, "web": row["node"] == "web", **view(row)}
                for row in reversed(rows)]
    names = {}
    if full:
        for message in messages:
            if message["conv"].startswith("dm:") and not message["bot"] and message["conv"] not in names:
                names[message["conv"]] = radio.node_name(message["conv"][3:])
    result = {"radio": radio.summary(), "channels": channels, "messages": messages, "dms": names,
              "core": core.summary(), "nodes": radio.everyone(), "unlocked": full or bool(mine), "held": bool(not is_admin() and not is_local() and (all_by_code() or by_code())), "full": full, "plain": plain(), "plain_rule": kit_guard.plain_rule(request.headers.get("X-Kit-Mesh-Server", "")), "configured": bool(setting("code_id")),
              "push": radio.push.topics(channels, full), "sending": setting("sending", "1") == "1", "bot": setting("bot", "1") == "1", "bot_tab": radio.bot.choice("tab"), "max": MAX_BYTES, "quiet": quiet, "notices": notices(full), "now": time.time(), "apps": apps.offered()}
    may_see = lambda conv: full or conv.startswith("pub:") or conv in mine
    if signed() and not is_admin() and not is_local():
        kept, given, every = keys.look(signed()["id"])
        names_now = {c["conv"]: c["name"] for c in present if not c["public"]}
        result["account"] = {"name": signed()["name"], "all": reads_all(), "everything": every, "kept": [{"conv": c, "name": names_now.get(c, c[4:])} for c in sorted(kept - given)],
                             "given": [{"conv": c, "name": names_now.get(c, c[4:])} for c in sorted(given)], "loose": bool(by_code() - kept - given or all_by_code() and not every)}
    if is_admin():
        result["rights"] = [area for area in ("messages", "lora") if manages(area)]
        if "messages" in result["rights"]:
            result["accounts"] = account_channels()
    result.update(urgent=bridge.urgent.summary(may_see), linked=[c for c in bridge.linked() if may_see(c)])
    if is_admin() or is_local():
        result.update(local=not is_admin(), code=bool(setting("code_text")), code_id=(setting("code_id") or "")[:6],      # The code itself only from show_code
                      channel_codes=[{"conv": c["conv"], "name": c["name"], "code": channel_codes()[c["conv"]]["text"]}
                                     for c in channels if not c["public"]])
    if is_admin():
        result["push"]["topics"].append({"conv": "guard", "name": "Lockouts for wrong codes", "public": False, "topic": radio.push.topic("guard")})
        result.update(bot_show={name: radio.bot.choice(name) for name in ("tab", "new", "alert")}, bot_public=setting("bot_public", "0") == "1", where=setting("bot_where", "0") == "1", paired=radio.paired(),
                      locked_out=lockouts["waiting"], saved=[c["name"] for c in radio.saved().get("channels", [])], setup=setup.summary(), seen=seen.choices(),
                      alerts=radio.alerts.summary(channels), tls=tls(), track=tracker.summary() | {"ask": tracker.ask_summary()}, flash=flasher.summary(), remote={**remote.summary(), "move": move.summary()}, app_files={"groups": apps.groups(), "job": apps.job}, bridge=bridge.summary(),
                      links=radio.links(), air=radio.air_state(), radio_auto=setting("radio_auto", "1") == "1", radio_new=setting("radio_new", "1") == "1",
                      bluetooth={"ready": radio.bluetooth.ready(), "scanning": radio.bluetooth.scanning, "pairing": radio.bluetooth.pairing,
                                 "found": [{**r, "known": "bt:" + r["address"] in radio.known()} for r in sorted(
                                     radio.bluetooth.found.values(), key=lambda r: r["signal"], reverse=True)]})
    return jsonify(result)


def unheard(full):
    """{channel: why} for each channel this visitor may read whose data cannot reach the kit now."""
    mine, live = opened(), {c["conv"] for c in radio.all_channels()}
    up = {"tastic": radio.summary()["connected"], "core": core.summary()["connected"]}
    ear = globals().get("sdr")                                # Only when the SDR update is installed
    listening = bool(ear) and ear.state == "listening"
    heard = {c["conv"] for c in ear.sources()} if listening else set()
    with closing(connect()) as db:
        past = [row["conv"] for row in db.execute("SELECT conv FROM (SELECT conv, at FROM messages UNION ALL SELECT conv, at FROM positions UNION ALL SELECT conv, at FROM seen_on) "
                                                    "WHERE at > ? AND (conv LIKE 'prv:%' OR conv LIKE 'pub:%') GROUP BY conv", (time.time() - 7 * 86400,))]
    found = {}
    for conv in dict.fromkeys(c for c in [*live, *("prv:" + c["name"] for c in radio.saved().get("channels", [])), *past] if c != KITS):
        net = "core" if conv.endswith(TAG) else "tastic"
        if conv in heard or not (full or conv.startswith("pub:") or conv in mine) or up[net] and (conv in live or net == "core" or radio.is_home()):
            continue
        if up[net]:
            found[conv] = "the kit’s own radio is not connected"
            continue
        kind = "MeshCore" if net == "core" else "Meshtastic"
        found[conv] = f"no {kind} radio is connected"
        if ear and listening and ear.net() == net:
            found[conv] = f"the SDR is listening to {kind} but does not have the key for it. Connect a {kind} radio that has this channel"
        elif ear and listening:
            found[conv] += f", and the SDR is listening to {'MeshCore' if ear.net() == 'core' else 'Meshtastic'} instead"
        elif ear and ear.state == "starting" and ear.net() == net:
            found[conv] += ", and the SDR is still starting"
        elif ear and ear.state in ("radio", "off", "waiting", "missing", "error"):
            found[conv] += {"radio": ", and the radio page is using the SDR", "missing": ", and no SDR is plugged in", "error": ", and the SDR has a problem"}.get(ear.state, ", and the SDR is not listening")
    return found


def only_heard(full):
    """Channels that reach the kit through the SDR alone, which cannot send."""
    ear, mine = globals().get("sdr"), opened()
    if not ear or ear.state != "listening" or (core if ear.net() == "core" else radio).summary()["connected"]:
        return []
    return [c["conv"] for c in ear.sources() if full or c["public"] or c["conv"] in mine]


def notices(full):
    """What a page says about channels whose data does not arrive, or that only the SDR hears.
    any: without names, for when nobody chose a channel. each: for the channels that someone did choose."""
    lost, alone = unheard(full), only_heard(full)
    any_ = []
    if alone:
        any_.append(f"The SDR is receiving LoRa. You can read but not send, because no {'MeshCore' if alone[0].endswith(TAG) else 'Meshtastic'} radio is connected.")
    if lost:
        any_.append("The kit cannot receive every LoRa channel now, so what you see may be old.")
    return {"any": " ".join(any_), "each": {**{c: {"name": c[4:], "why": why, "text": in_words({c: why})[0]} for c, why in lost.items()},
                                            **{c: {"name": c[4:], "why": "", "text": heard_words([c])[0]} for c in alone}}}


def heard_words(convs):
    """The notice for channels that only the SDR receives."""
    if not convs:
        return []
    names, kind = [c[4:] for c in convs], "MeshCore" if convs[0].endswith(TAG) else "Meshtastic"
    return [f"The SDR is receiving {', '.join(names[:-1])}{' and ' if names[1:] else ''}{names[-1]}. You can read there but not send, because no {kind} radio is connected."]


def in_words(found):
    """One sentence for each reason."""
    reasons = {}
    for conv, why in found.items():
        reasons.setdefault(why, []).append(conv[4:])
    return [f"The kit cannot receive {', '.join(names[:-1])}{' and ' if names[1:] else ''}{names[-1]} now: {why}. What you see may be old." for why, names in reasons.items()]


@app.get("/mesh/inbox.json")
def inbox():
    """The short version of the messages, for the bar on every page. Same access rules as state()."""
    full = unlocked()
    mine = set() if full else opened()
    up = {"tastic": radio.summary()["connected"], "core": core.summary()["connected"]}
    found = [{"conv": c["conv"], "name": c["name"], "public": c["public"], "live": bool(up["core" if c.get("net") == "core" else "tastic"])}
             for c in radio.all_channels() if full or c["public"] or c["conv"] in mine]
    quiet = unheard(full)
    found += [{"conv": conv, "name": conv[4:], "public": conv.startswith("pub:"), "live": False} for conv in quiet if conv not in {c["conv"] for c in found}]
    messages, view, tab = [], bot_view(), radio.bot.choice("tab")
    with closing(connect()) as db:
        if full:
            for row in db.execute(f"SELECT conv FROM messages WHERE conv LIKE 'dm:%' {'AND bot != 1' if tab else ''} GROUP BY conv ORDER BY MAX(id) DESC LIMIT 12").fetchall():
                found.append({"conv": row["conv"], "name": radio.node_name(row["conv"][3:]), "public": False,
                              "live": bool(up["core" if row["conv"].startswith("dm:core:") else "tastic"])})
        for item in found:
            messages += db.execute(f"SELECT * FROM messages WHERE conv = ? {'AND bot != 1' if tab else ''} ORDER BY id DESC LIMIT 40", (item["conv"],)).fetchall()
        may_see = {item["conv"] for item in found}               # Talk with the bot, from each of the same channels
        messages += [row for row in db.execute("SELECT * FROM messages WHERE bot = 1 ORDER BY id DESC LIMIT 200") if tab and (row["conv"] in may_see or full)][:40]
    alone = only_heard(full)
    found += [{"conv": conv, "name": conv[4:], "public": conv.startswith("pub:"), "live": False} for conv in alone if conv not in {c["conv"] for c in found}]
    for item in found:
        item["lost"] = ("core" if on_core(item["conv"]) else "tastic") if item["conv"] in quiet else ""
        item["quiet"] = heard_words([item["conv"]])[0] if item["conv"] in alone else in_words({item["conv"]: quiet[item["conv"]]})[0] if item["conv"] in quiet else ""
    ear = globals()["sdr"].summary(False) if "sdr" in globals() else {}
    return jsonify(seen=seen.recent(full, mine.__contains__), sdr={"state": ear["state"], "net": ear["net"]} if ear.get("ready") else None, list=found, unlocked=full or bool(mine), sending=setting("sending", "1") == "1", now=time.time(),
                   messages=[{**{k: row[k] for k in ("id", "conv", "outgoing", "name", "body", "at", "status")}, "web": row["node"] == "web", **view(row)}
                             for row in sorted(messages, key=lambda row: row["id"])])


@app.get("/mesh/positions.json")
def positions():
    """Radios on the map. A private channel's positions need that channel's access code, like its messages."""
    full, mine = unlocked(), opened()
    hours = min(max(request.args.get("hours", 24, type=float) or 24, .05), 168)
    until = request.args.get("until", 0, type=float)
    until = until if time.time() - 169 * 3600 < until < time.time() else None         # Also false for "nan"
    always = [n for n in request.args.get("always", "")[:2000].split(",") if n][:40]
    people = tracker.view(lambda conv: full or conv.startswith("pub:") or conv in mine, hours if hours == hours else 24, request.args.get("trails") == "1", until, always, request.args.get("ear", "")[:5])
    own = None if until or request.args.get("ear") else tracker.own(full)
    if own:
        people = [own, *(p for p in people if p["id"] != own["id"] or p["at"] > own["at"])]
    channels = {c["conv"]: {"conv": c["conv"], "name": c["name"], "public": c["public"]} for c in radio.all_channels()
                if full or c["public"] or c["conv"] in mine}
    for conv in dict.fromkeys(p["conv"] for p in people):           # Heard earlier, on a channel that is not here now
        channels.setdefault(conv, {"conv": conv, "name": "Sent only to the kit" if conv == DIRECT else "The kit’s own radio" if conv == OWN else conv[4:], "public": conv.startswith("pub:")})
    quiet = unheard(full)
    for conv in quiet:
        channels.setdefault(conv, {"conv": conv, "name": conv[4:], "public": conv.startswith("pub:")})
    for conv, channel in channels.items():
        channel["quiet"] = conv in quiet
    secure = {n["id"] for n in radio.everyone() if n["secure"]} if full else set()
    for person in people:
        person.update(dm=person["id"] in secure, ask=person["id"].startswith("!") and person["conv"] != OWN and (full or person["conv"] in mine), kit=person["id"] == setting("home"))
    return jsonify(now=time.time(), connected=radio.summary()["connected"] or bool(core.link), full=full, unlocked=full or bool(mine), sending=setting("sending", "1") == "1",
                   mine=[c["conv"] for c in radio.all_channels() if full or c["public"] or c["conv"] in mine], channels=list(channels.values()), people=people, ears=bool(globals().get("sdr")), notices=notices(full))


SURVEY = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>LoRa survey · Survival Kit</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/mesh/static/mesh.css">
<link rel="stylesheet" href="/home-button.css"></head><body><main class="shell mesh-shell" data-admin="{{ '1' if admin else '' }}">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / LORA MESH</p><h1>LoRa survey</h1>
<p class="intro">Finds the LoRa network that is used most around you.</p></div>
<div class="mesh-row"><a href="{{ '/manager/mesh/' if admin else '/mesh/' }}">{{ 'Manage Messages' if admin else 'Messages' }}</a><a href="/mesh/radios/">Known radios</a></div></header>
<p id="notice" class="panel" role="status" hidden></p><p id="none" class="panel" hidden>A survey needs the SDR dongle and its LoRa listening software.</p>
<section class="panel" id="controls" hidden><div id="begin"><h2>Start a survey</h2><p>The SDR listens to each usual Meshtastic and MeshCore setting in turn. It only receives. Meanwhile, the radio page and normal LoRa listening pause.</p>
<div class="mesh-row"><label>Length <select id="lengths"><option value="1" data-name="Quick"></option><option value="3" data-name="Normal" selected></option><option value="10" data-name="Thorough"></option></select></label><button type="button" id="start" class="primary">Start survey</button></div>
<p id="problem" class="mesh-warn" hidden></p></div>
<div id="going" hidden><h2>Survey running</h2><p id="state" role="status"></p><progress id="bar" max="1" aria-label="Survey progress"></progress><div class="mesh-row"><button type="button" id="stop">Stop and show results</button></div><div id="live"></div></div>
<p id="held" class="muted" hidden>An admin is using the receiver for a critical service. You can start a survey when that ends.</p><p id="locked" class="muted" hidden>LoRa listening is kept for some accounts. <a href="/login/?next=/mesh/survey/">Sign in</a> with one to start a survey.</p></section>
<div id="past"></div><div class="mesh-row"><button type="button" id="forget" hidden>Delete all results</button></div>
<section class="panel"><h2>Reading the results</h2><p class="muted">Many radios send only every 15 minutes or less often, so a short survey misses some. Groups with their own frequency do not show up. The SDR also hears less than a LoRa radio with a good antenna. The kit keeps the counts of the last six surveys, but no messages, names or radio IDs.</p></section>
</main><script src="/mesh/static/survey.js"></script></body></html>"""


def not_lora():
    return "An admin is using the receiver for a critical service, so nobody else can change this now. Try again when that ends." if kit_guard.held("lora") else "LoRa listening is kept for some accounts on this kit. Sign in with one that may use it."


@app.get("/mesh/survey/")
@app.get("/manager/mesh/survey/")
def survey_page():
    return render_template_string(SURVEY, admin=is_admin())


@app.get("/mesh/survey.json")
@app.get("/manager/mesh/survey.json")
def survey_view():
    ear = globals().get("sdr")                                # Only when the SDR update is installed
    if not ear or not ear.summary(False)["ready"]:
        return jsonify(ready=False, can=False, admin=is_admin(), settings=0, running=None, problem="", past=[])
    try:
        settings = len(ear.survey_plan())
    except ValueError:
        settings = 0
    return jsonify(ready=True, held=kit_guard.held("lora"), can="lora" in account()["may"], admin=is_admin(), settings=settings, **ear.survey.view())


@app.post("/mesh/survey")
@app.post("/manager/mesh/survey")
def survey_change():
    """Anyone may run a survey, like LoRa listening, unless an admin has locked it."""
    ear, what, data = globals().get("sdr"), field("do", 6), request.get_json(silent=True) or {}
    if not ear:
        abort(404)
    if what == "forget" and not manages("lora"):
        abort(403, "Only admins who manage the LoRa radios can delete results.")
    found = account()
    if what != "forget" and "lora" not in found["may"]:
        abort(403, not_lora())
    limit(("listen", visitor()), 8, 60)
    try:
        if what == "start":
            minutes = data.get("minutes")
            return jsonify(ok=True, **ear.start_survey(minutes if type(minutes) is int else 0, data.get("agreed") is True, found["may"]))
        if what == "stop":
            ear.survey.stop()
            ear.wake.set()
        elif what == "forget":
            ear.survey.forget()
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


RADIOS = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{{ title }} · Survival Kit</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/mesh/static/mesh.css">
<link rel="stylesheet" href="/home-button.css"></head><body><main class="shell mesh-shell" data-admin="{{ '1' if admin else '' }}">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / LORA MESH</p><h1>{{ title }}</h1>
<p class="intro">Who has been on the air, how often, and who should set off an alert.</p></div>
<div class="mesh-row"><a href="{{ '/manager/mesh/' if admin else '/mesh/' }}">{{ 'Manage Messages' if admin else 'Messages' }}</a><a href="/maps/">Map</a></div></header>
<div data-listen></div><p id="notice" class="panel" role="status" hidden></p><p id="locked" class="panel" hidden>Enter an access code on <a href="/mesh/">Messages</a> to see the radios on your channels.</p>
<section class="panel" id="alerts" hidden><h2>{{ "Alerts on the kit’s screen and phone app" if admin else "Alerts on this device" }}</h2>
<p class="muted">{{ "These choices are for popups on the kit’s own screen and for people who subscribed to Known radios in the ntfy app. Every phone and browser has its own choices on the Known radios page outside Administration." if admin else "A popup appears when a radio you know comes on the air. If several arrive together, you get one popup with the number of radios." }}</p>
<p id="alerts-off" class="mesh-warn" hidden></p>
<div class="mesh-row"><label>Alert me about <select id="mode"><option value="private">Everyone on my private channels</option><option value="chosen">Only radios I tick below</option><option value="off">Nobody</option></select></label>
{% if admin %}<label>Counts as gone after <select id="away"><option value="30">30 minutes</option><option value="60">1 hour</option><option value="120">2 hours</option><option value="360">6 hours</option><option value="720">12 hours</option></select></label>{% endif %}</div></section>
<section class="panel" id="list" hidden><h2>Radios</h2><p id="quiet" class="mesh-warn" role="status" hidden></p><p id="count" class="muted" role="status"></p>
<div class="mesh-row"><input id="find" type="search" maxlength="40" placeholder="Search by name or ID" aria-label="Search radios" autocomplete="off" spellcheck="false">
<select id="group" aria-label="Which radios"><option value="known">Known radios</option><option value="on">On the air now</option><option value="all">All radios heard</option></select>
<select id="order" aria-label="Order"><option value="last">Last heard first</option><option value="hours">Heard most often first</option><option value="name">By name</option></select></div>
<ul id="radios" class="mesh-links seen-list"></ul><p class="muted">Bars show how many hours of each of the last 14 days a radio was heard. The kit keeps this history for 30 days. A quiet radio may still be on: it can be out of range or have nothing to send.</p></section>
</main><script src="/mesh/static/radios.js"></script></body></html>"""


@app.get("/mesh/radios/")
@app.get("/manager/mesh/radios/")
def radios_page():
    return render_template_string(RADIOS, admin=is_admin(), title="Known radios")


@app.get("/mesh/radios.json")
@app.get("/manager/mesh/radios.json")
def radios_view():
    full, mine = unlocked(), opened()
    if not full and not mine:
        return jsonify(now=time.time(), locked=True, radios=[])
    names = {c["conv"]: c["name"] for c in radio.all_channels()}
    rows = seen.view(full, mine.__contains__)
    for row in rows:
        row["channels"] = [names.get(c, c[4:]) for c in row["channels"]]
    return jsonify(now=time.time(), locked=False, radios=rows, notices=notices(full), **({"choices": seen.choices(), "on": radio.alerts.wants("seen")} if is_admin() else {}))


@app.post("/manager/mesh/seen")
@admin_only
def seen_choice():
    data = request.get_json(silent=True) or {}
    try:
        if data.get("key") == "forget":
            seen.forget(field("node", 60))
        else:
            seen.change(field("key", 12), data.get("value"), field("node", 60))
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/mesh/ask")
@app.post("/manager/mesh/ask")
def ask_place():
    """Ask one radio for its location now. Uses airtime, so the same people who may send may do it."""
    full, mine = unlocked(), opened()
    if not full and not mine:
        abort(403, "Enter an access code on Messages first.")
    if setting("sending", "1") != "1" and not is_admin():
        abort(403, "The kit operator has paused sending.")
    limit(("ask", visitor()), 4, 60)
    limit(("ask", "all"), 10, 300)
    try:
        conv = tracker.ask(field("node", 60), lambda c: full or c in mine)
    except ValueError as error:
        abort(400, str(error))
    except HTTPException:
        raise
    except Exception:
        log.exception("Asking for a location")
        abort(400, "The radio did not accept that. Check its connection.")
    return jsonify(ok=True, channel=conv[4:], now=time.time())


def words(name, count=8):
    """A list of short texts from the page."""
    value = (request.get_json(silent=True) or {}).get(name, [])
    if not isinstance(value, list) or len(value) > count or any(not isinstance(v, str) or len(v) > 60 for v in value):
        abort(400, "That choice is not valid.")
    return value


@app.post("/manager/mesh/setup")
@admin_only
def set_up_radio():
    action, node, data = field("action", 12), field("id", 9), request.get_json(silent=True) or {}
    restart = False
    try:
        if action == "give":
            setup.give(node, words("names"), data.get("gps") is True, field("place", 40), words("also"), field("zone", 40) if data.get("zone") else "", data.get("manage") is True)
            restart = True
        elif action == "save":
            restart = setup.save(node, data)
        elif action == "bring":
            chosen = data.get("channels")
            setup.bring(node, chosen if isinstance(chosen, list) and len(chosen) <= 8 else [])
        elif action == "drop":
            setup.drop_waiting()
        elif action == "main":
            setup.set_main(field("name", 40))
        elif action == "clock":
            restart = setup.set_zone_default(field("zone", 40))
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    except HTTPException:
        raise
    except Exception:
        log.exception("Radio set-up %s", action)
        abort(400, "The radio did not accept that. Check its connection, then look at its settings again.")
    return jsonify(ok=True, restart=restart)


REMOTE = {"allow": "Let the kit manage a radio", "disallow": "Took the kit’s key off a radio", "forget": "Removed a radio from the list", "restart": "Restarted a radio by radio", "save": "Changed a radio by radio",
          "lora": "Changed a radio’s LoRa settings by radio", "add": "Put a channel on a radio by radio", "drop": "Removed a radio’s channel by radio", "erase": "Erased a radio by radio",
          "retire": "Took a radio off the kit’s network by radio", "retire-here": "Took a radio off the kit’s network", "move-start": "Moved radios to another LoRa speed", "move-go": "Continued moving radios", "move-skip": "Left a radio out of a move", "move-back": "Brought moved radios back", "move-find": "Looked for radios left behind"}
kit_audit.WORDS["remote"] = REMOTE


@app.post("/manager/mesh/remote")
@admin_only
def manage_radio():
    action, node, data = field("action", 12), field("id", 9), request.get_json(silent=True) or {}
    name, restart = remote.known().get(node, {}).get("name", ""), False
    try:
        if action == "allow":
            restart = remote.allow(node)
        elif action == "disallow":
            restart = remote.disallow(node)
        elif action == "retire-here":
            restart = remote.retire_here(node)
        elif action == "forget":
            remote.forget(node)
        elif action == "dismiss":
            remote.dismiss()
        elif action.startswith("move-"):
            move.start(action, data)
        else:
            remote.start(node, action, data)
    except ValueError as error:
        abort(400, str(error))
    except HTTPException:
        raise
    except Exception:
        log.exception("Managing a radio: %s", action)
        abort(400, "The radio did not accept that. Check its connection, then try again.")
    if action in REMOTE:
        note_change(REMOTE[action], name or remote.known().get(node, {}).get("name", "") or node or "Several radios")
    return jsonify(ok=True, restart=bool(restart))


def account_channels():
    """Each account that the owner added, and the channels it opens."""
    people = kit_guard.people()
    if people is None:
        return None
    keys.only({p["id"] for p in people})
    every, out = keys.all(), []
    for p in people:
        kept, given, everything = keys.look(p["id"], every)
        out.append({"id": p["id"], "name": p["name"], "all": bool({"messages", "lora"} & set(p["rights"])), "everything": everything, "kept": sorted(kept), "given": sorted(given)})
    return out


@app.post("/manager/mesh/account")
@admin_only
def account_channel():
    """Open a channel for an account without a code, or take it back."""
    if not manages("messages"):
        abort(403, "Your account does not manage messages.")
    who, conv, on = field("id", 80), field("conv", 60), (request.get_json(silent=True) or {}).get("on")
    found = next((p for p in kit_guard.people() or [] if p["id"] == who), None)
    if not found:
        abort(400, "That account is not there any more.")
    names_now = {c["conv"]: c["name"] for c in radio.all_channels() if not c["public"]}
    if type(on) is not bool or conv and conv not in names_now or not conv and on:
        abort(400, "That channel is not available.")
    if conv:
        reset_channel_code(conv, only_missing=True)
        keys.give(who, conv, on)
    else:                                                        # Only taken back: the Everything code is never handed out here
        keys.drop(who, "")
    note_change("Opened a channel for an account" if on else "Took a channel back from an account", f"{found['name']}: {names_now.get(conv, 'everything')}")
    return jsonify(ok=True)


@app.post("/mesh/keep")
def keep():
    """Move the codes in this browser to the signed-in account, or forget one that the account kept."""
    if not signed():
        abort(403, "Sign in first, at the kit’s secure address.")
    what, conv = field("do", 8), field("conv", 60)
    if what == "drop":
        keys.drop(signed()["id"], conv)
    elif what == "keep":
        for one in by_code():
            keys.keep(signed()["id"], one, channel_codes()[one]["id"])
        if all_by_code():
            keys.keep(signed()["id"], "", setting("code_id"))
        session.clear()
    else:
        abort(400, "Unknown action.")
    return jsonify(ok=True)


@app.post("/mesh/unlock")
def unlock():
    if plain():
        abort(403, "This link is not encrypted, so others could read your code. Open the kit’s secure address first.")
    limit(("unlock", visitor()), 5, 60)
    limit(("unlock", "all"), 30, 60)
    who, own, agent = visitor(), is_local(), request.headers.get("User-Agent", "")
    locked = kit_guard.blocked(who, "code", own)
    if locked:
        abort(429, locked)
    entered = field("code", 12).upper()
    session.permanent = True
    for conv, code in channel_codes().items():
        if compare_digest(code["text"].encode(), entered.encode()):
            if signed():                                         # The account keeps it, on every device. Logging out then closes it here
                keys.keep(signed()["id"], conv, code["id"])
            else:
                session["channels"] = {**session.get("channels", {}), conv: [code["id"], time.time()]}
            kit_guard.tried(who, "code", True, conv[4:], agent, own)
            return jsonify(ok=True)
    saved = setting("code")
    if not saved or not check_password_hash(saved, entered):
        locked = kit_guard.tried(who, "code", False, "", agent, own)
        abort(429 if locked else 403, locked or "That access code is incorrect.")
    kit_guard.tried(who, "code", True, "Every channel", agent, own)
    if not setting("code_text"):                                 # Codes made before the kit kept a readable copy
        set_setting("code_text", entered)
    if signed():
        keys.keep(signed()["id"], "", setting("code_id"))
    else:
        session.update(code_id=setting("code_id"), at=time.time())
    return jsonify(ok=True)


@app.get("/mesh/held.json")
def held():
    return jsonify(held=bool(not is_local() and (by_code() or all_by_code())))


@app.post("/mesh/forget")
def forget():
    """Log out: this browser needs the access codes again."""
    session.clear()
    return jsonify(ok=True)


@app.post("/mesh/send")
@app.post("/manager/mesh/send")
def send():
    full, mine = unlocked(), opened()
    if not full and not mine:
        abort(403, "Enter the access code first.")
    if setting("sending", "1") != "1" and not is_admin():
        abort(403, "The kit operator has paused sending.")
    author = " ".join(field("author", 20).split())
    body, conv = field("text", 400), field("conv", 60)
    if not full and not conv.startswith("pub:") and conv not in mine:
        abort(403, "Your access code does not open that conversation.")
    if not author or not body:
        abort(400, "Enter your name and a message.")
    if kit_names.reserved(author, [setting("home_name") or ""]) and not is_admin() and not kit_guard.admin(request.headers.get("Cookie")):
        abort(403, "That name is for the kit’s admin, or looks like it is. Choose another name, or sign in to Kit Administration.")
    text = f"{author}: {body}"
    if len(text.encode()) > radio.limit(conv):
        abort(400, "That message is too long for one radio packet.")
    limit(("send", visitor()), 6, 60)
    limit(("send", "all"), 15, 60)
    try:
        sent = radio.send(conv, text, "web")
    except ValueError as error:
        abort(400, str(error))
    except Exception:
        log.exception("Send failed")
        abort(400, "The radio did not accept the message. Check its connection.")
    # Radio messages alert people when they arrive; these came from the website, so alert everyone else here.
    radio.push.message(conv, author, body)
    if not conv.startswith("dm:"):
        bridge.message(conv, None, text)
    if not is_local():
        radio.alerts.message(conv, author, body)
    return jsonify(ok=True, id=sent)


@app.post("/mesh/code-show")
@app.post("/manager/mesh/code-show")
def show_code():
    """The Everything code, when someone selects Show. Pages do not get it otherwise."""
    if not is_admin() and not is_local():
        abort(403, "Only the kit’s own screen and admins can see this code.")
    return jsonify(code=setting("code_text"))


@app.post("/manager/mesh/code")
@admin_only
def new_code():
    conv = field("conv", 60)
    if not conv:
        make_code()
    elif conv in channel_codes():
        reset_channel_code(conv)
    else:
        abort(400, "That channel is not available.")
    return jsonify(ok=True)


@app.post("/manager/mesh/sending")
@admin_only
def toggle_sending():
    set_setting("sending", "0" if setting("sending", "1") == "1" else "1")
    return jsonify(ok=True)


@app.post("/manager/mesh/option")
@admin_only
def option():
    name = field("name", 12)
    if name in ("bot_tab", "bot_new", "bot_alert"):
        set_setting(name, "0" if radio.bot.choice(name[4:]) else "1")
        return jsonify(ok=True)
    if name not in ("bot", "bot_public", "bot_where", "radio_auto", "radio_new"):
        abort(400, "Unknown option.")
    current = setting(name, "1" if name in ("bot", "radio_auto", "radio_new") else "0")
    set_setting(name, "0" if current == "1" else "1")
    radio.wake.set()
    return jsonify(ok=True)


@app.post("/manager/mesh/radio")
@admin_only
def radio_action():
    action, key = field("action", 12), field("key", 80)
    try:
        if action == "connect":
            radio.connect_to(key)
        elif action == "disconnect":
            if key not in (radio.link, core.link) and key not in radio.known():
                raise ValueError("That radio is not connected.")
            radio.disconnect_from(key)
        elif action in ("auto", "manual"):
            radio.set_auto(key, action == "auto")
        elif action == "forget":
            radio.forget(key)
        elif action in ("air_wifi", "air_bt"):
            radio.air("wifi" if action == "air_wifi" else "bluetooth")
        elif action == "air_off":
            radio.air_off()
        elif action == "to_wifi":
            radio.to_wifi(key)
        elif action == "from_wifi":
            radio.from_wifi(key)
        elif action == "scan":
            if not radio.bluetooth_allowed():
                raise ValueError("Bluetooth is off. Select “Connect over Bluetooth” first.")
            if not radio.bluetooth.ready():
                raise ValueError("Bluetooth is off on the kit. Turn it on in the desktop’s Bluetooth menu.")
            radio.bluetooth.scan()
        elif action == "pair":
            radio.bluetooth.pair(key)
        elif action == "pin":
            radio.bluetooth.enter_pin(key)
        elif action == "cancel":
            radio.bluetooth.cancel()
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    except Exception:
        log.exception("Radio action %s", action)
        abort(400, "The radio did not respond. Check that it is on and nearby.")
    return jsonify(ok=True)


@app.post("/manager/mesh/alerts")
@admin_only
def alerts():
    key, value = field("key", 60), (request.get_json(silent=True) or {}).get("value")
    if type(value) not in (bool, int):
        abort(400, "Unknown alert choice.")
    try:
        if key == "test":
            radio.alerts.test()
        else:
            radio.alerts.change(key, value)
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/mesh/awake")
def awake():
    """A page on the kit's own screen that plays something or shows live data keeps that screen on."""
    if not is_local():
        abort(403, "Only for the kit’s own screen.")
    what = field("what", 8)
    if what not in ("video", "radio", "live"):
        abort(400, "Unknown choice.")
    radio.alerts.push({"awake": what})
    return jsonify(ok=True)


@app.post("/manager/mesh/pair")
@app.post("/manager/mesh/home")
@admin_only
def pair():
    # Naming the radio the operator saw guards against a swap between the page loading and the click.
    if field("id", 9) != radio.summary()["id"]:
        abort(400, "The connected radio changed. Check the page and try again.")
    try:
        if request.path.endswith("/home"):
            radio.make_home()
        else:
            radio.pair()
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/apps")
@admin_only
def app_files():
    action, package, key = field("action", 12), field("package", 160), field("key", 40)
    try:
        if action == "choose":
            apps.choose(package, key)
        elif action == "delete":
            apps.delete(key)
        elif action == "latest":
            apps.get_latest(package)
        elif action == "dismiss":
            if apps.job and apps.job["state"] != "working":
                apps.job = None
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/apps/upload")
@admin_only
def app_upload():
    request.max_content_length = LARGEST
    try:
        info = apps.receive(request.stream, request.content_length or 0, request.headers.get("X-Expected-Sha256", "")[:120])
    except ValueError as error:
        abort(400, str(error))
    except OSError:
        log.exception("App upload")
        abort(400, "The kit could not save that file.")
    return jsonify(ok=True, package=info["package"], version=info["version"], sha256=info["sha256"])


def clock_choice():
    """The time zone asked for a new radio. Checked before anything is erased."""
    chosen = field("zone", 40) if (request.get_json(silent=True) or {}).get("zone") else "default"
    if chosen not in ("default", "kit"):
        kit_setup.rule(chosen)
    return chosen


@app.post("/manager/mesh/flash")
@admin_only
def flash():
    action, key = field("action", 12), field("key", 80)
    try:
        if action == "start":
            flasher.start(key, field("kind", 20), field("region", 4), field("name", 80), (request.get_json(silent=True) or {}).get("backup") is not False,
                          {"names": words("names"), "gps": (request.get_json(silent=True) or {}).get("gps") is True, "place": field("place", 40), "also": words("also"), "zone": clock_choice(), "manage": (request.get_json(silent=True) or {}).get("manage") is True}, field("secret", 40))
        elif action in ("latest", "version", "remove", "checked"):
            {"latest": lambda: flasher.firmware.get_latest(key), "version": lambda: flasher.firmware.choose(key, field("version", 60)),
             "remove": lambda: flasher.drop_firmware(key), "checked": flasher.firmware.dismiss}[action]()
        elif action == "restore":
            flasher.restore(key)
        elif action == "delete":
            flasher.delete(key)
        elif action == "dismiss":
            flasher.dismiss()
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/name")
@admin_only
def rename():
    try:
        radio.rename(field("id", 9), field("name", 80), field("short", 8))
    except ValueError as error:
        abort(400, str(error))
    except Exception:
        log.exception("Rename failed")
        abort(400, "The radio did not accept the name. Check its connection.")
    return jsonify(ok=True)


@app.post("/manager/mesh/core")
@admin_only
def core_action():
    action = field("action", 12)
    try:
        if action == "rename":
            core.rename(field("name", 80))
        elif action == "announce":
            core.announce()
        elif action == "home":
            core.make_home(field("key", 80))
        elif action == "tune":
            data = request.get_json(silent=True) or {}
            core.tune(data.get("mhz"), data.get("khz"), data.get("sf"), data.get("cr"))
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/bridge")
@admin_only
def bridge_action():
    action, data = field("action", 12), request.get_json(silent=True) or {}
    try:
        if action == "link":
            tastic, other = field("tastic", 60), field("core", 60)
            if other == "new":
                if not tastic.startswith("prv:") or tastic not in [c["conv"] for c in radio.channels()] or tastic in [x["tastic"] for x in bridge.links()]:
                    raise ValueError("Choose a private Meshtastic channel that is not linked yet.")
                other = core.add_channel(tastic[4:])
            bridge.link(tastic, other, data.get("messages") is not False, data.get("places") is True, data.get("agreed") is True)
        elif action == "change":
            bridge.change(field("id", 8), field("what", 8), data.get("on") is True)
        elif action == "unlink":
            bridge.unlink(field("id", 8))
        elif action in ("retry", "stop"):
            if type(data.get("number")) is not int:
                raise ValueError("Choose a message.")
            (bridge.urgent.retry if action == "retry" else bridge.urgent.stop)(data["number"])
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/track")
@admin_only
def track():
    action = field("action", 12)
    try:
        if action == "share":
            every = (request.get_json(silent=True) or {}).get("every")
            tracker.choose(field("conv", 60) or "off", every if type(every) is int else 0, words("more"))
        elif action == "radio":
            tracker.use_radio(field("id", 9))
        elif action == "ask":
            every = (request.get_json(silent=True) or {}).get("every")
            tracker.ask_choose(words("nodes"), every if type(every) is int else 0)
        elif action == "clear":
            tracker.clear()
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/mesh/channel")
@admin_only
def add_channel():
    name = field("name", 11)
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,11}", name):
        abort(400, "Use 2 to 11 letters, numbers, dashes or underscores.")
    try:
        if field("net", 6) == "core":
            conv = core.add_channel(name)
        else:
            radio.add_private(name)
            conv = "prv:" + name
        reset_channel_code(conv)
        keys.new_channel(conv)
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


def qr(text):
    import qrcode
    import qrcode.image.svg
    output = io.BytesIO()
    qrcode.make(text, image_factory=qrcode.image.svg.SvgPathFillImage, border=3).save(output)
    return output.getvalue()


@app.post("/manager/mesh/connect")
@admin_only
def quick_connect():
    """The codes hold the Wi-Fi password, so this is a request with the admin sign-in, never a page that a cache could keep."""
    try:
        sheet = network.connect()
    except ValueError as error:
        abort(400, str(error))
    join = sheet.pop("join", None)
    if join:
        sheet.update(join=qr(join).decode(), open=qr(sheet["url"]).decode())
    for net in sheet["networks"]:
        net["open"] = qr(net["url"]).decode()
    return jsonify(sheet)


@app.get("/manager/mesh/qr.svg")
@admin_only
def share_qr():
    try:
        conv = request.args.get("conv", "")[:60]
        link = (core if on_core(conv) else radio).share_link(conv)
    except ValueError as error:
        abort(400, str(error))
    return Response(qr(link), mimetype="image/svg+xml")


@app.post("/manager/mesh/delete/<int:message_id>")
@admin_only
def delete(message_id):
    with closing(connect()) as db, db:
        gone = db.execute("SELECT body FROM messages WHERE id=?", (message_id,)).fetchone()
        db.execute("DELETE FROM messages WHERE id=?", (message_id,))
    if gone:
        bridge.urgent.forget(gone["body"])
    return jsonify(ok=True)


lockouts = {"waiting": 0}


def watch_lockouts():
    """Tell the admin when the sign-in service locks a device out."""
    while True:
        try:
            last = setting("guard_last", "-1")
            found = kit_guard.talk("/news?after=" + last)
            if found:
                lockouts["waiting"] = found["waiting"]
                for item in found["news"]:
                    title = f"{item['what']}: {item['client']}"
                    body = f"{item['kind']}{' · ' + item['device'] if item['device'] else ''}. Someone may be guessing."
                    radio.alerts.guard(title, body)
                    radio.push.guard(title, body)
                if str(found["last"]) != last:
                    set_setting("guard_last", str(found["last"]))
        except Exception as error:
            log.warning("Lockout alerts: %s: %s", type(error).__name__, error)
        time.sleep(5)


def watch_weather():
    """Pass on the official warnings that the radio page hears: on the kit's screen, and to phones."""
    while True:
        time.sleep(3)
        try:
            last, host = setting("weather_last", ""), HTTPConnection(os.environ.get("KIT_SDR_RADIO", "127.0.0.1:8092"), timeout=3)
            with closing(host):
                host.request("GET", "/api/alerts?after=" + (last or "0"))
                answer = host.getresponse()
                found = json.loads(answer.read())["alerts"] if answer.status == 200 else []
            for alert in found:
                if alert["tell"] and time.time() - alert["at"] < 900:      # Not old ones, after a restart
                    body = alert["where"] + (". This is only a test." if alert["level"] == "test" else ". Until " + time.strftime("%H:%M", time.localtime(alert["until"])) + ", on the kit’s clock. Listen on the radio page.")
                    radio.alerts.weather(alert["name"], body)
                    radio.push.weather(alert["name"], body)
                last = str(alert["id"])
            if found:
                set_setting("weather_last", last)
        except (OSError, HTTPError):
            pass                                       # The radio page is off
        except Exception as error:
            log.warning("Weather alerts: %s: %s", type(error).__name__, error)


def main():
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    log.setLevel(logging.INFO)
    Thread(target=radio.run, daemon=True).start()
    Thread(target=radio.bot.run, daemon=True).start()
    Thread(target=radio.alerts.run, daemon=True).start()
    Thread(target=pins.run, args=(radio.alerts,), daemon=True).start()
    Thread(target=network.run, daemon=True).start()
    Thread(target=radio.push.run, daemon=True).start()
    Thread(target=tracker.run, daemon=True).start()
    Thread(target=seen.run, daemon=True).start()
    Thread(target=watch_lockouts, daemon=True).start()
    Thread(target=watch_weather, daemon=True).start()
    Thread(target=core.run, daemon=True).start()
    Thread(target=bridge.run, daemon=True).start()
    Thread(target=peers.run, daemon=True).start()
    if not setting("code_id"):
        make_code()


if __name__ == "__main__":
    main()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    serve(app, unix_socket=os.environ.get("KIT_MESH_SOCKET", "/run/kit-mesh/http.sock"), unix_socket_perms="660", threads=6)
    radio.stop()           # Lets go of a Bluetooth radio, so a phone or the next start can use it
    os._exit(0)
