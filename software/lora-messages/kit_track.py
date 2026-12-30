"""People on the map: keeps the positions radios share, and shares the kit's own GPS position.

Every position is stored with the channel it arrived on, because the channel decides who may see it.
Positions the radio already had in its own list are not used: it does not say which channel they came from."""
from base64 import b64decode
from calendar import timegm
from contextlib import closing
import json
import logging
import math
import os
from pathlib import Path
from threading import Event
import time

from meshtastic.protobuf import channel_pb2, mesh_pb2, portnums_pb2
from pubsub import pub

log = logging.getLogger("kit-mesh.track")
FIX = Path(os.environ.get("KIT_GPS_POSITION", "/run/kit-gps/position.json"))
EXACT, ROUGH = 32, 14          # Meshtastic precision bits. 14 is within about 1.5 km
DAYS, ROWS = 7, 20000          # History kept
SAME = 10                      # Metres. A radio that stayed put does not fill the history
MOVED, SOONEST = 150, 120      # Share early after this many metres, but never more often than this many seconds
EVERY = (5, 15, 30, 60)
DIRECT = "dm"                  # Sent to the kit alone


def metres(a, b):
    north = (a[0] - b[0]) * 111195
    east = ((a[1] - b[1] + 180) % 360 - 180) * 111195 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(north, east)


def kit_fix():
    """The kit's own GPS fix, or None."""
    try:
        if abs(time.time() - FIX.stat().st_mtime) > 30:
            return None
        fix = json.loads(FIX.read_text())
        lat, lon = float(fix["lat"]), float(fix["lon"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return fix if -90 <= lat <= 90 and -180 <= lon <= 180 else None


class Tracker:
    def __init__(self, radio, connect, setting, set_setting):
        self.radio, self.connect, self.setting, self.set_setting = radio, connect, setting, set_setting
        self.on_place = lambda conv, node, name, lat, lon, rough: None        # The bridge listens here
        self.wake, self.note, self.sent_at, self.sent_from = Event(), "", 0, None
        with closing(connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, node TEXT NOT NULL, name TEXT NOT NULL, conv TEXT NOT NULL,
                    lat REAL NOT NULL, lon REAL NOT NULL, alt INTEGER, bits INTEGER, first REAL NOT NULL, at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS by_place ON positions(node, conv, at);
            """)
        pub.subscribe(self.on_position, "meshtastic.receive.position")

    # Receiving --------------------------------------------------------------
    def on_position(self, packet, interface):
        try:
            if not interface.myInfo:             # Still connecting, so the kit cannot tell its own position from others yet
                return
            mine = interface.myInfo.my_node_num
            if packet["from"] == mine:
                return
            place = packet["decoded"]["position"]
            lat, lon = place.get("latitude"), place.get("longitude")
            if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
                return
            if packet["to"] == mine:
                conv = DIRECT
            else:
                index = packet.get("channel", 0)
                conv = next((c["conv"] for c in self.radio.channels() if c["index"] == index), None)
                if conv is None:
                    return
            now, heard = time.time(), packet.get("rxTime") or 0
            at = heard if now - DAYS * 86400 < heard <= now else now       # A radio without a clock reports nonsense
            node = packet.get("fromId") or f"!{packet['from']:08x}"
            alt, bits = place.get("altitude"), place.get("precisionBits")
            self.keep(node, self.radio.node_name(node)[:40], conv, lat, lon, alt, bits, at)
            if conv != DIRECT and now - at < 600:
                self.on_place(conv, node, self.radio.node_name(node), lat, lon, bool(bits) and bits < 24)
        except Exception:
            log.exception("Could not store a position")

    def keep(self, node, name, conv, lat, lon, alt, bits, at):
        with closing(self.connect()) as db, db:
            last = db.execute("SELECT * FROM positions WHERE node=? AND conv=? ORDER BY at DESC, id DESC LIMIT 1", (node, conv)).fetchone()
            if last and last["bits"] == bits and metres((last["lat"], last["lon"]), (lat, lon)) < SAME:
                db.execute("UPDATE positions SET at=MAX(at,?), name=?, alt=? WHERE id=?", (at, name, alt, last["id"]))
            else:
                db.execute("INSERT INTO positions(node,name,conv,lat,lon,alt,bits,first,at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (node, name, conv, lat, lon, alt, bits, at, at))
            db.execute("DELETE FROM positions WHERE at < ? OR id <= (SELECT MAX(id) FROM positions) - ?", (time.time() - DAYS * 86400, ROWS))

    def view(self, allowed, hours, trails):
        """Latest place of each radio on each channel it was heard on. allowed(conv) decides what this visitor may see."""
        with closing(self.connect()) as db:
            rows = db.execute("SELECT * FROM positions WHERE at >= ? ORDER BY at, id", (time.time() - hours * 3600,)).fetchall()
        found, paths = {}, {}
        for row in rows:
            if allowed(row["conv"]):
                key = row["node"], row["conv"]
                found[key] = row
                paths.setdefault(key, []).append([row["lon"], row["lat"]])
        details = {n["id"]: n for n in self.radio.everyone()}
        people = []
        for key, row in sorted(found.items(), key=lambda item: item[1]["at"], reverse=True)[:400]:
            now = details.get(row["node"], {})
            person = {k: row[k] for k in ("conv", "lat", "lon", "alt", "bits", "at")}
            person.update(id=row["node"], name=now.get("name") or row["name"], battery=now.get("battery"))
            if trails:
                person["trail"] = paths[key][-200:]
            people.append(person)
        return people

    def clear(self):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM positions")

    # Sharing the kit's own position --------------------------------------------
    # A radio repeats its position by itself, on the first channel that allows it. So exactly one channel may
    # allow it at a time; otherwise a position meant for a private channel would also go out on the public one.
    def managed(self):
        """True for the kit's own radio, and for others the operator chose to share through."""
        return self.radio.is_home() or self.radio.my_id() in json.loads(self.setting("track_radios", "[]"))

    def target(self):
        """The channel to share on, if the connected radio really has it."""
        conv = self.setting("track_share")
        match = next((c for c in self.radio.channels() if c["conv"] == conv), None)
        if match and not match["public"] and not self.radio.is_home():      # Same name is not enough: compare the key
            settings = self.radio.iface.localNode.channels[match["index"]].settings
            if not any(c["name"] == settings.name and b64decode(c["psk"]) == settings.psk for c in self.radio.saved().get("channels", [])):
                return None
        return match

    def prepare(self, target):
        """Let only the target channel carry a position, or none. Closes the others first."""
        node = self.radio.iface.localNode
        wanted = {c.index: 0 for c in node.channels if c.role != channel_pb2.Channel.Role.DISABLED}
        if target:
            wanted[target["index"]] = ROUGH if target["public"] else EXACT
        for index, bits in sorted(wanted.items(), key=lambda item: item[1]):
            module = node.channels[index].settings.module_settings
            if module.position_precision != bits:
                before, module.position_precision = module.position_precision, bits
                try:
                    node.writeChannel(index)
                except BaseException:
                    module.position_precision = before       # Not written, so try again next time
                    raise
                time.sleep(1)

    def step(self):
        share = self.setting("track_share")
        if not share:                                        # Never set up: leave the radio as it is
            self.note = ""
            return
        with self.radio.lock:
            if not self.radio.iface:
                self.note = "" if share == "off" else "Waiting for the radio."
                return
            if not self.managed():
                self.note = "" if share == "off" else "Paused: this is not the kit’s own radio."
                return
            target = self.target() if share != "off" else None
            self.prepare(target)
            if share == "off":
                self.note = ""
                return
            if not target:
                self.note = "Paused: the connected radio does not have that channel."
                return
            fix = kit_fix()
            if not fix:
                self.note = "Waiting for the kit’s GPS."
                return
            self.note = ""
            here, waited = (fix["lat"], fix["lon"]), time.monotonic() - self.sent_at
            moved = self.sent_from is None or metres(here, self.sent_from) > MOVED
            if self.sent_at and waited < (SOONEST if moved else int(self.setting("track_every", "15")) * 60):
                return
            place = mesh_pb2.Position(latitude_i=round(here[0] * 1e7), longitude_i=round(here[1] * 1e7))
            if isinstance(fix.get("altMSL"), (int, float)):
                place.altitude = round(fix["altMSL"])
            try:
                place.time = timegm(time.strptime(fix["time"][:19], "%Y-%m-%dT%H:%M:%S"))
            except (KeyError, ValueError, TypeError):
                pass
            self.radio.iface.sendData(place, portNum=portnums_pb2.PortNum.POSITION_APP, channelIndex=target["index"])
            self.sent_at, self.sent_from = time.monotonic(), here
            self.set_setting("track_last", str(time.time()))
            self.on_place(target["conv"], "kit", self.setting("home_name") or "Survival Kit", *here, target["public"])

    def run(self):
        while True:
            try:
                self.step()
            except (Exception, SystemExit) as error:
                self.note = "The radio did not accept the location. Trying again."
                log.warning("Could not share the position: %s: %s", type(error).__name__, error)
            self.wake.wait(20)
            self.wake.clear()

    def choose(self, conv, every):
        if every not in EVERY:
            raise ValueError("Choose how often to share.")
        if conv != "off" and conv != self.setting("track_share") and conv not in [c["conv"] for c in self.radio.channels()]:
            raise ValueError("That channel is not on the connected radio.")
        self.set_setting("track_every", str(every))
        self.set_setting("track_share", conv)
        self.set_setting("track_last", "0")
        self.sent_at, self.sent_from, self.note = 0, None, "Starting…"
        self.wake.set()

    def use_radio(self, node):
        with self.radio.lock:
            if not self.radio.iface or self.radio.my_id() != node:
                raise ValueError("The connected radio changed. Check the page and try again.")
            chosen = json.loads(self.setting("track_radios", "[]"))
            self.set_setting("track_radios", json.dumps(sorted({*chosen, node})))
        self.sent_at = 0
        self.wake.set()

    def summary(self):
        with self.radio.lock:
            other = bool(self.radio.iface) and not self.managed()
        return {"share": self.setting("track_share") or "off", "every": int(self.setting("track_every", "15")), "note": self.note,
                "last": float(self.setting("track_last", "0")), "fix": bool(kit_fix()), "other": other}
