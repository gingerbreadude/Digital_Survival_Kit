"""Survival Kit Messages: LoRa text messaging through a Meshtastic radio on USB, Wi-Fi or Bluetooth."""
from base64 import b64decode, b64encode, urlsafe_b64encode
from collections import defaultdict, deque
from contextlib import closing
from functools import wraps
from glob import glob
from hmac import compare_digest
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import sys
from threading import Event, RLock, Thread
import time

from flask import Flask, Response, abort, jsonify, render_template_string, request, session, send_from_directory
from meshtastic.protobuf import apponly_pb2, channel_pb2, config_pb2, portnums_pb2
from meshtastic.serial_interface import SerialInterface
from pubsub import pub
from serial.tools.list_ports import comports
from waitress import serve
from werkzeug.security import check_password_hash, generate_password_hash

from kit_alerts import Alerts
from kit_bluetooth import Bluetooth, BluetoothInterface, NeedsPairing
from kit_bot import Bot
from kit_hotspot import Hotspot, NetworkInterface
from kit_push import Push, tls

STATE = Path(os.environ.get("KIT_MESH_STATE", "/var/lib/kit-mesh"))
PORTS = os.environ.get("KIT_MESH_PORTS", "/dev/kit-mesh:/dev/serial/by-id/usb-Espressif*").split(":")
MAX_BYTES = 200          # Safe text size for one LoRa packet
KEEP = 2000              # Stored messages
SESSION_HOURS = 12
log = logging.getLogger("kit-mesh")

app = Flask(__name__, static_folder=str(Path(__file__).with_name("static")), static_url_path="/mesh/static")
secret_file = STATE / "session.key"
if not secret_file.exists():
    with secret_file.open("xb") as stream:
        stream.write(secrets.token_bytes(32))
app.secret_key = secret_file.read_bytes()
app.config.update(MAX_CONTENT_LENGTH=4096, SESSION_COOKIE_NAME="kit_mesh",
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")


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


def store(conv, outgoing, node, name, body, packet, status, detail=""):
    with closing(connect()) as db, db:
        if packet and not outgoing and db.execute(
                "SELECT 1 FROM messages WHERE packet=? AND node=? AND outgoing=0", (packet, node)).fetchone():
            return False
        added = db.execute("INSERT INTO messages(conv,outgoing,node,name,body,at,packet,status,detail)"
                   " VALUES(?,?,?,?,?,?,?,?,?)",
                   (conv, outgoing, node, name, body, time.time(), packet, status, detail))
        db.execute("DELETE FROM messages WHERE id <= (SELECT MAX(id) FROM messages) - ?", (KEEP,))
    return added.lastrowid


# ---------- radio ----------
class Radio:
    def __init__(self):
        self.lock = RLock()       # Held while sending so an early ack cannot beat the database row
        self.iface = None
        self.ended = deque(maxlen=4)      # Interfaces that reported a lost connection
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
        self.bluetooth = Bluetooth()
        self.bluetooth.on_paired = self.on_paired
        self.bot = Bot(self.send, setting)
        self.alerts = Alerts(setting, set_setting)
        self.push = Push(setting, set_setting)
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
        return self.ranked([k for k in ports if k not in self.held and (links[k]["auto"] if k in links else new)], links)

    def choose(self):
        """(key, port or address) of the radio to connect to now, or (None, "")."""
        ports, links = self.ports(), self.known()
        with self.links_lock:
            self.held = {k for k in self.held if k in ports or not k.startswith("usb:")}
            self.passed &= set(ports)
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
            if self.stopping or key in self.held or (self.chosen and self.chosen != key):
                return True
            if key.startswith("bt:") and not self.bluetooth_allowed():
                return True
            if not key.startswith("usb:") and [k for k in self.usb_ready(self.ports(), self.known()) if k not in self.passed]:
                self.chosen = None             # A radio was just plugged in: USB wins
                return True
        return False

    def run(self):
        while not self.stopping:
            self.wake.clear()
            try:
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
        self.wake.set()

    def set_auto(self, key, on):
        if key not in self.known():
            raise ValueError("That radio is no longer remembered.")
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

    def links(self):
        ports, links, home = self.ports(), self.known(), setting("home")
        rows = []
        for key in {**links, **{k: None for k in ports}}:
            link, kind = links.get(key), key.split(":")[0]
            wireless = kind != "usb"
            state = ("connected" if key == self.link else "connecting" if key == self.trying
                     else "broken" if link and link["broken"] else "held" if key in self.held and (wireless or key in ports)
                     else "away" if not wireless and key not in ports else "waiting")
            rows.append({"key": key, "kind": kind, "can_move": key == self.link and kind != "wifi",
                         "has_wifi": key == self.link and bool(self.iface) and self.iface.localNode.localConfig.network.wifi_enabled, "name": (link or {}).get("name") or "New radio", "known": bool(link),
                         "auto": bool(link and link["auto"]), "last": (link or {}).get("last", 0), "state": state,
                         "home": bool(link and home and link["node"] == home)})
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
            have = {(c.name, bytes(c.psk)) for c in self.private_settings()}
            return all((c["name"], b64decode(c["psk"])) in have for c in self.saved().get("channels", []))

    def pair(self):
        with self.lock:
            if not self.iface:
                raise ValueError("The radio is not connected.")
            saved = self.saved()
            if not saved.get("channels"):
                raise ValueError("Create a private channel on the kit's own radio first.")
            node = self.iface.localNode
            lora, main = node.localConfig.lora, node.channels[0].settings
            if not lora.use_preset or lora.modem_preset != saved["preset"] or \
                    [main.name, b64encode(main.psk).decode()] != saved["main"] or lora.channel_num != saved["slot"]:
                raise ValueError("This radio uses a different main channel or radio preset, so it could not hear the kit. "
                                 "Set it back to the Meshtastic defaults first.")
            if lora.region not in (0, saved["region"]):
                raise ValueError("This radio is set to a different region than the kit.")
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

    def node_name(self, node_id):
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
        return {"connected": True, "via": (self.link or "").split(":")[0], "problem": "", "name": me.get("user", {}).get("longName"),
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
            if fresh and not late and self.is_home():
                self.bot.offer(conv, node_id, body, signal.replace(" · ", ", "), private)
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
                row = db.execute("SELECT id, conv, status FROM messages WHERE packet=? AND outgoing=1",
                                 (request_id,)).fetchone()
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
            # No radio settings here: adding a channel must not change how someone else's radio is set up
            packed = urlsafe_b64encode(chosen.SerializeToString()).decode().rstrip("=")
            return "https://meshtastic.org/e/?add=true#" + packed


radio = Radio()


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


def make_code():
    code = random_code()
    set_setting("code", generate_password_hash(code))
    set_setting("code_text", code)                               # Readable, so the kit can always show it
    set_setting("code_id", secrets.token_hex(8))


def is_admin():
    return request.path.startswith("/manager/mesh/") and request.headers.get("X-Kit-Mesh-Admin") == "1"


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


def unlocked():
    """Full access: every private channel and direct messages."""
    code_id = setting("code_id")
    return is_admin() or is_local() or bool(code_id and compare_digest(session.get("code_id", ""), code_id)
                              and time.time() - session.get("at", 0) < SESSION_HOURS * 3600)


def opened():
    """The private channels this visitor entered a code for."""
    codes, held = channel_codes(), session.get("channels", {})
    return {conv for conv, (code_id, at) in held.items()
            if conv in codes and compare_digest(code_id, codes[conv]["id"]) and time.time() - at < SESSION_HOURS * 3600}


@app.before_request
def gate():
    if request.path.startswith("/manager/") and not is_admin():
        abort(403)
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
<p class="intro">Text people beyond Wi-Fi range by radio. No internet or cell service needed.</p></div>
<div class="mesh-row"><span id="radio" class="badge" role="status">Checking…</span>
{% if admin %}<a href="/manager/">Kit Administration</a>{% else %}<a href="/manager/mesh/">Manage</a>{% endif %}</div></header>
<p id="notice" class="panel" role="status" hidden></p><p id="wrong-radio" class="panel mesh-warn" role="status" hidden></p>
{% if admin %}
<section class="panel"><h2>Radios</h2><p class="muted">The kit uses one radio at a time. A radio on USB comes first, then remembered radios on Wi-Fi, then Bluetooth.</p>
<ul id="links" class="mesh-links"></ul>
<div class="mesh-checks"><label><input type="checkbox" id="radio-auto"> Connect to remembered radios automatically</label>
<label><input type="checkbox" id="radio-new"> Connect to new radios when they are plugged in</label></div>
<h3>Use a radio without a cable</h3><p id="air-state" class="muted"></p>
<div class="mesh-row"><button id="air-wifi" class="primary">Set up over Wi-Fi</button><button id="air-bt">Connect over Bluetooth</button><button id="air-off" hidden>Turn Bluetooth off</button></div>
<div id="bt-box" hidden><h3>Find the radio</h3><p id="bt-state" class="muted"></p><ul id="bt-found" class="mesh-links"></ul>
<form id="bt-pin-form" class="mesh-row" hidden><label>PIN on the radio’s screen <input id="bt-pin" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="off" size="8" required></label><button class="primary">Pair</button></form>
<div class="mesh-row"><button id="bt-scan">Search for radios</button><button id="bt-cancel" hidden>Cancel</button></div></div></section>
<div class="mesh-admin"><section class="panel"><h2>Access codes</h2><p id="code-state" class="muted"></p><dl id="all-codes" class="mesh-codes"></dl>
<div class="mesh-row"><button id="toggle-send"></button></div></section>
<section class="panel"><h2>Private channels</h2><p class="muted">Members scan the QR code in the Meshtastic app. Anyone who has it can read and send on that channel, so share it carefully.</p>
<div class="mesh-row"><select id="share-channel" aria-label="Channel to share"></select><button id="share">Show QR code</button></div>
<div id="share-box" hidden><img id="share-qr" alt="QR code to join the channel"><p><button id="share-hide">Hide</button></p></div>
<form id="add-channel" class="mesh-row"><input id="channel-name" maxlength="11" placeholder="New channel name" aria-label="New channel name" required><button>Create</button></form></section>
<section class="panel"><h2>Give a radio the private channels</h2><p id="pair-state" class="muted"></p>
<div class="mesh-row"><button id="pair" class="primary" hidden>Pair this radio</button><button id="make-home" hidden>Use as the kit’s radio</button></div></section>
<section class="panel"><h2>Kit bot</h2><p class="muted">Send “help” on a private channel to see what it can do.</p><p id="bot-state"></p>
<div class="mesh-row"><button id="toggle-bot"></button><button id="toggle-public"></button><button id="toggle-where"></button></div></section>
<section class="panel"><h2>Alerts on the kit’s screen</h2><p id="alert-state" class="muted"></p><div id="alert-list" class="mesh-checks"></div>
<div class="mesh-row"><button id="alert-hour">Mute 1 hour</button><button id="alert-mute"></button><button id="alert-test">Test</button></div></section></div>
{% endif %}
<section id="kit-code" class="panel" hidden><h2>Access codes</h2><dl id="kit-codes" class="mesh-codes"></dl><p class="muted">Guests enter a code on their phone or laptop. A channel’s code opens only that channel. “Everything” opens all channels and direct messages. The kit itself never needs one.</p></section>
<section id="unlock-box" class="panel" hidden><h2 id="unlock-title">Enter an access code to send</h2><p class="muted">A code opens its private channel here. Ask the kit operator for one.</p>
<form id="unlock" class="mesh-row"><input id="code" maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" aria-label="Access code" required><button class="primary">Unlock</button></form></section>
<section class="panel"><h2>Alerts on this device</h2><p id="device-state" class="muted"></p>
<p id="device-secure" hidden>For popups outside this page, <a href="#">open the secure page</a>.</p>
<div id="device-list" class="mesh-checks" hidden></div><div class="mesh-row"><button id="device-toggle" class="primary">Turn on alerts</button></div>
<div id="app-box" hidden><h3>When this page is closed</h3><p id="app-note" class="muted"></p><div class="mesh-row"><a id="app-get" class="mesh-button" href="/mesh/ntfy.apk">Get the ntfy app</a></div>
<div id="app-links" class="mesh-row" hidden></div><p id="app-desktop" class="muted" hidden>Open this page on the Android phone to see the subscribe buttons.</p></div></section>
<div id="toasts" role="status" aria-live="polite"></div>
<div class="mesh-layout"><section class="panel mesh-chat"><div id="tabs" class="mesh-row" role="group" aria-label="Conversations"></div>
<p id="about" class="muted"></p><div id="messages" class="mesh-messages" role="log" aria-live="polite" tabindex="0"></div>
<form id="compose" hidden><div class="mesh-row"><label>Your name <input id="author" maxlength="20" required></label><span id="count" class="muted"></span></div>
<textarea id="text" rows="2" aria-label="Message" placeholder="Write a short message" required></textarea>
<div class="mesh-row"><button class="primary" id="send">Send by radio</button><span class="muted">Uses shared airtime. Keep it short.</span></div></form></section>
<aside class="panel"><h2>Nearby radios</h2><p id="node-note" class="muted"></p><ul id="nodes" class="mesh-nodes"></ul></aside></div>
</main><script src="/mesh/static/alerts.js"></script><script src="/mesh/static/mesh.js"></script></body></html>"""


@app.get("/mesh/")
@app.get("/manager/mesh/")
def page():
    return render_template_string(PAGE, admin=is_admin(), title="Manage Messages" if is_admin() else "Messages")


@app.get("/mesh/sw.js")
def worker():
    return app.send_static_file("sw.js")


@app.get("/mesh/ntfy.apk")
def phone_app():
    return send_from_directory(app.static_folder, "ntfy.apk", as_attachment=True,
                               mimetype="application/vnd.android.package-archive")


@app.get("/mesh/status.json")
def status():
    recent = [n for n in radio.nodes() if n["heard"] and time.time() - n["heard"] < 7200]
    return jsonify(connected=radio.summary()["connected"], problem=radio.summary()["problem"], nearby=len(recent))


@app.get("/mesh/state.json")
@app.get("/manager/mesh/state.json")
def state():
    full = unlocked()
    mine = set() if full else opened()
    present = radio.channels()
    for channel in present:
        if not channel["public"]:
            reset_channel_code(channel["conv"], only_missing=True)
    channels = [c for c in present if full or c["public"] or c["conv"] in mine]
    where, args = ("", []) if full else (f"WHERE conv LIKE 'pub:%' OR conv IN ({','.join('?' * len(mine))})", sorted(mine))
    with closing(connect()) as db:
        rows = db.execute(f"SELECT * FROM messages {where} ORDER BY id DESC LIMIT 400", args).fetchall()
    messages = [{**{k: row[k] for k in ("id", "conv", "outgoing", "name", "body", "at", "status", "detail")}, "web": row["node"] == "web"}
                for row in reversed(rows)]
    names = {}
    if full:
        for message in messages:
            if message["conv"].startswith("dm:") and message["conv"] not in names:
                names[message["conv"]] = radio.node_name(message["conv"][3:])
    result = {"radio": radio.summary(), "channels": channels, "messages": messages, "dms": names,
              "nodes": radio.nodes(), "unlocked": full or bool(mine), "full": full, "configured": bool(setting("code_id")),
              "push": radio.push.topics(channels, full), "sending": setting("sending", "1") == "1", "bot": setting("bot", "1") == "1", "max": MAX_BYTES, "now": time.time()}
    if is_admin() or is_local():
        result.update(local=not is_admin(), code=setting("code_text"),
                      channel_codes=[{"conv": c["conv"], "name": c["name"], "code": channel_codes()[c["conv"]]["text"]}
                                     for c in channels if not c["public"]])
    if is_admin():
        result.update(bot_public=setting("bot_public", "0") == "1", where=setting("bot_where", "0") == "1", paired=radio.paired(),
                      saved=[c["name"] for c in radio.saved().get("channels", [])],
                      alerts=radio.alerts.summary(channels), tls=tls(),
                      links=radio.links(), air=radio.air_state(), radio_auto=setting("radio_auto", "1") == "1", radio_new=setting("radio_new", "1") == "1",
                      bluetooth={"ready": radio.bluetooth.ready(), "scanning": radio.bluetooth.scanning, "pairing": radio.bluetooth.pairing,
                                 "found": [{**r, "known": "bt:" + r["address"] in radio.known()} for r in sorted(
                                     radio.bluetooth.found.values(), key=lambda r: r["signal"], reverse=True)]})
    return jsonify(result)


@app.post("/mesh/unlock")
def unlock():
    limit(("unlock", visitor()), 5, 60)
    limit(("unlock", "all"), 30, 60)
    entered = field("code", 12).upper()
    for conv, code in channel_codes().items():
        if compare_digest(code["text"].encode(), entered.encode()):
            session["channels"] = {**session.get("channels", {}), conv: [code["id"], time.time()]}
            return jsonify(ok=True)
    saved = setting("code")
    if not saved or not check_password_hash(saved, entered):
        abort(403, "That access code is incorrect.")
    if not setting("code_text"):                                 # Codes made before the kit kept a readable copy
        set_setting("code_text", entered)
    session.update(code_id=setting("code_id"), at=time.time())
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
    text = f"{author}: {body}"
    if len(text.encode()) > MAX_BYTES:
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
    if not is_local():
        radio.alerts.message(conv, author, body)
    return jsonify(ok=True, id=sent)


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
            if key != radio.link and key not in radio.known():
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
    key, value = field("key", 40), (request.get_json(silent=True) or {}).get("value")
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


@app.post("/manager/mesh/channel")
@admin_only
def add_channel():
    name = field("name", 11)
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,11}", name):
        abort(400, "Use 2 to 11 letters, numbers, dashes or underscores.")
    try:
        radio.add_private(name)
        reset_channel_code("prv:" + name)
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.get("/manager/mesh/qr.svg")
@admin_only
def share_qr():
    import qrcode
    import qrcode.image.svg
    try:
        link = radio.share_link(request.args.get("conv", "")[:60])
    except ValueError as error:
        abort(400, str(error))
    output = io.BytesIO()
    qrcode.make(link, image_factory=qrcode.image.svg.SvgPathFillImage, border=3).save(output)
    return Response(output.getvalue(), mimetype="image/svg+xml")


@app.post("/manager/mesh/delete/<int:message_id>")
@admin_only
def delete(message_id):
    with closing(connect()) as db, db:
        db.execute("DELETE FROM messages WHERE id=?", (message_id,))
    return jsonify(ok=True)


def main():
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    log.setLevel(logging.INFO)
    Thread(target=radio.run, daemon=True).start()
    Thread(target=radio.bot.run, daemon=True).start()
    Thread(target=radio.alerts.run, daemon=True).start()
    Thread(target=radio.push.run, daemon=True).start()
    if not setting("code_id"):
        make_code()


if __name__ == "__main__":
    main()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    serve(app, unix_socket=os.environ.get("KIT_MESH_SOCKET", "/run/kit-mesh/http.sock"), unix_socket_perms="660", threads=6)
    radio.stop()           # Lets go of a Bluetooth radio, so a phone or the next start can use it
    os._exit(0)
