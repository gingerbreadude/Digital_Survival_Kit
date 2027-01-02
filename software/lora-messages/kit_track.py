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
OWN = "own"                    # The kit's own radio
DIRECT = "dm"                  # Sent to the kit alone
ASK_EVERY = (15, 30, 60, 120)  # Minutes between scheduled questions
ASK_MOST = 5                   # Radios to ask by itself. Each question and answer uses airtime
ASK_AGAIN = 185                # Seconds. A radio ignores questions that come sooner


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
        self.on_seen = lambda node, name, conv, at: None
        self.asked = {}                # {radio: (channel, when)}: the kit asked it for its location
        self.auto = {}                 # {radio: (when, unanswered questions in a row)}: asked by itself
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
                conv = self.answered(packet)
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

    def answered(self, packet):
        """An answer to the kit's question belongs to the channel the kit asked on. Anything else was sent to the kit alone."""
        node = packet.get("fromId") or f"!{packet['from']:08x}"
        conv, when = self.asked.get(node, ("", 0))
        used = next((c["conv"] for c in self.radio.channels() if c["index"] == packet.get("channel", 0)), None)
        return conv if conv and conv == used and time.time() - when < 300 else DIRECT

    def ask(self, node, allowed):
        """Ask a radio where it is, on a channel this visitor may use. It answers if it allows location there."""
        with self.radio.lock:
            if node.startswith("core:"):
                raise ValueError("MeshCore radios send their location only when they announce themselves, so the kit cannot ask.")
            if not self.radio.iface:
                raise ValueError("The kit’s Meshtastic radio is not connected.")
            with closing(self.connect()) as db:
                heard = [r["conv"] for r in db.execute("SELECT conv FROM seen_on WHERE node=? ORDER BY conv LIKE 'prv:%' DESC, at DESC", (node,))]
            here = {c["conv"]: c["index"] for c in self.radio.channels()}
            conv = next((c for c in heard if c in here and allowed(c)), None)
            if conv is None:
                raise ValueError("The kit has not heard that radio on a channel it can ask on.")
            now = time.time()
            for other, (_, when) in list(self.asked.items()):
                if now - when > 3600:
                    del self.asked[other]
            wait = ASK_AGAIN - (now - self.asked.get(node, ("", 0))[1])
            if wait > 0:
                raise ValueError(f"The kit just asked that radio. Radios answer once every 3 minutes, so try again in {max(1, round(wait / 60))} min.")
            self.radio.iface.sendData(mesh_pb2.Position(), destinationId=node, wantResponse=True, portNum=portnums_pb2.PortNum.POSITION_APP, channelIndex=here[conv])
            self.asked[node] = conv, now
            return conv

    # Busy networks make radios repeat their location hours apart. So the kit can ask chosen radios, on private channels only.
    def askable(self):
        """Meshtastic radios heard on a private channel, the latest first."""
        with closing(self.connect()) as db:
            rows = db.execute("SELECT s.node, s.name, MAX(o.at) AS at FROM seen s JOIN seen_on o ON o.node = s.node WHERE s.node LIKE '!%' AND o.conv LIKE 'prv:%' AND o.conv NOT LIKE '%(MeshCore)' GROUP BY s.node ORDER BY at DESC LIMIT 40").fetchall()
        own = {self.setting("home"), self.radio.my_id() if self.radio.iface else ""}
        return [{"id": r["node"], "name": r["name"]} for r in rows if r["node"] not in own]

    def ask_choose(self, nodes, every):
        if every not in ASK_EVERY:
            raise ValueError("Choose how often to ask.")
        nodes = list(dict.fromkeys(nodes))
        if len(nodes) > ASK_MOST:
            raise ValueError(f"Choose at most {ASK_MOST} radios. Each question and answer uses airtime.")
        if set(nodes) - {r["id"] for r in self.askable()} - set(self.ask_list()):
            raise ValueError("The kit has not heard that radio on a private channel.")
        self.set_setting("ask_radios", json.dumps(nodes))
        self.set_setting("ask_every", str(every))
        self.auto.clear()
        self.wake.set()

    def ask_drop(self, node):
        """This radio left the kit's network, so stop asking it."""
        self.set_setting("ask_radios", json.dumps([n for n in self.ask_list() if n != node]))

    def ask_list(self):
        return json.loads(self.setting("ask_radios", "[]"))

    def located(self, node):
        """When this radio last told a private channel where it is."""
        with closing(self.connect()) as db:
            return db.execute("SELECT MAX(at) FROM positions WHERE node=? AND conv LIKE 'prv:%'", (node,)).fetchone()[0] or 0

    def ask_due(self):
        """Ask one chosen radio whose location is older than the chosen time. A radio that stays silent is asked less and less often."""
        nodes = self.ask_list()
        if not nodes or not self.radio.is_home():
            return None
        every, now = int(self.setting("ask_every", "30")) * 60, time.time()
        for node in nodes:
            place, (when, silent) = self.located(node), self.auto.get(node, (0, 0))
            if place >= when - 2:               # Radio clocks count whole seconds
                silent = 0
            if now - place < every or now - when < every * min(2 ** max(0, silent - 1), 8):
                continue
            try:
                self.ask(node, lambda conv: conv.startswith("prv:"))
            except ValueError:                                   # Someone just asked it, or its channel is gone for now
                continue
            self.auto[node] = now, silent + 1
            return node                                          # The others follow in the next rounds
        return None

    def ask_summary(self):
        chosen, radios = self.ask_list(), self.askable()
        radios += [{"id": n, "name": self.radio.node_name(n)} for n in chosen if n not in {r["id"] for r in radios}]
        return {"every": int(self.setting("ask_every", "30")), "most": ASK_MOST, "radios": [
            {**r, "on": r["id"] in chosen, "asked": self.auto.get(r["id"], (0, 0))[0], "place": self.located(r["id"]) if r["id"] in chosen else 0} for r in radios]}

    def keep(self, node, name, conv, lat, lon, alt, bits, at):
        with closing(self.connect()) as db, db:
            last = db.execute("SELECT * FROM positions WHERE node=? AND conv=? ORDER BY at DESC, id DESC LIMIT 1", (node, conv)).fetchone()
            if last and last["bits"] == bits and metres((last["lat"], last["lon"]), (lat, lon)) < SAME:
                db.execute("UPDATE positions SET at=MAX(at,?), name=?, alt=? WHERE id=?", (at, name, alt, last["id"]))
            else:
                db.execute("INSERT INTO positions(node,name,conv,lat,lon,alt,bits,first,at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (node, name, conv, lat, lon, alt, bits, at, at))
            db.execute("DELETE FROM positions WHERE at < ? OR id <= (SELECT MAX(id) FROM positions) - ?", (time.time() - DAYS * 86400, ROWS))
        self.on_seen(node, name, conv, at)

    def own(self, full):
        """The kit's own radio while it is connected, where it says it is, or else where the kit is.
        Visitors see it only next to the kit, whose place the map shows anyway."""
        with self.radio.lock:
            iface = self.radio.iface
            if not iface or not iface.myInfo or not self.radio.is_home():
                return None
            node, fix = self.radio.my_id(), kit_fix()
            place = dict(((iface.nodes or {}).get(node) or {}).get("position") or {})
            name = self.radio.node_name(node)
        lat, lon = place.get("latitude"), place.get("longitude")
        if lat is None or lon is None or lat == 0 and lon == 0:
            if not fix:
                return None
            place, lat, lon = {"altitude": fix.get("altMSL")}, fix["lat"], fix["lon"]
        if not full and not (fix and metres((fix["lat"], fix["lon"]), (lat, lon)) < 200):
            return None
        now, at = time.time(), place.get("time") or 0
        alt = place.get("altitude")
        return {"id": node, "name": name, "conv": OWN, "lat": lat, "lon": lon, "alt": round(alt) if isinstance(alt, (int, float)) else None, "bits": None,
                "at": at if now - DAYS * 86400 < at <= now else now, "battery": None, "known": True, "via": ""}

    def view(self, allowed, hours, trails, until=None, always=(), ear=""):
        """Latest place of each radio on each channel it was heard on. allowed(conv) decides what this visitor may see.
        until: look at the hours before this moment. always: radios to include however old their place is.
        ear: only places that the kit's LoRa radio ("radio") or the SDR ("sdr") received."""
        end = until or time.time() + 60
        with closing(self.connect()) as db:
            rows = db.execute("SELECT * FROM positions WHERE at >= ? AND first <= ? ORDER BY at, id", ((until or time.time()) - hours * 3600, end)).fetchall()
            if always:
                have = {row["node"] for row in rows}
                late = [n for n in always if n not in have]
                rows = db.execute(f"SELECT * FROM positions WHERE node IN ({','.join('?' * len(late))}) AND first <= ? ORDER BY at, id", (*late, end)).fetchall() + rows
        found, paths = {}, {}
        for row in rows:
            if allowed(row["conv"]) and (not ear or "via" not in row.keys() or row["via"] in ("both", "sdr" if ear == "sdr" else "")):
                key = row["node"], row["conv"]
                found[key] = row
                paths.setdefault(key, []).append([row["lon"], row["lat"]])
        details = {n["id"]: n for n in self.radio.everyone()}
        with closing(self.connect()) as db:            # Heard on a private channel this visitor may see
            known = {row["node"] for row in db.execute("SELECT node, conv FROM seen_on WHERE conv LIKE 'prv:%'") if allowed(row["conv"])}
        people = []
        for key, row in sorted(found.items(), key=lambda item: item[1]["at"], reverse=True)[:400]:
            now = details.get(row["node"], {})
            person = {k: row[k] for k in ("conv", "lat", "lon", "alt", "bits", "at")}
            person["known"] = row["node"] in known
            person["at"] = min(person["at"], end)              # It stayed there past the moment being looked at
            person.update(id=row["node"], name=now.get("name") or row["name"], battery=now.get("battery"))
            if trails:
                person["trail"] = paths[key][-200:]
            people.append(person)
        return people

    def clear(self):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM positions")

    # Sharing the kit's own position --------------------------------------------
    # A radio repeats its position by itself, on the first channel that allows it. So only the channels the operator
    # chose may allow it; otherwise a position meant for a private channel would also go out on the public one.
    def managed(self):
        """True for the kit's own radio, and for others the operator chose to share through."""
        return self.radio.is_home() or self.radio.my_id() in json.loads(self.setting("track_radios", "[]"))

    def targets(self):
        """Every channel to share on that the connected radio really has, the main one first."""
        if self.setting("track_share") in ("", "off"):
            return []
        return [t for t in map(self.target, dict.fromkeys([self.setting("track_share"), *self.more()])) if t]

    def more(self):
        return json.loads(self.setting("track_more", "[]"))

    def target(self, conv):
        """A channel to share on, if the connected radio really has it."""
        match = next((c for c in self.radio.channels() if c["conv"] == conv), None)
        if match and not match["public"] and not self.radio.is_home():      # Same name is not enough: compare the key
            settings = self.radio.iface.localNode.channels[match["index"]].settings
            if not any(c["name"] == settings.name and b64decode(c["psk"]) == settings.psk for c in self.radio.saved().get("channels", [])):
                return None
        return match

    def prepare(self, targets):
        """Let only these channels carry a position, or none. Closes the others first."""
        node = self.radio.iface.localNode
        wanted = {c.index: 0 for c in node.channels if c.role != channel_pb2.Channel.Role.DISABLED}
        for target in targets:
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
            targets = self.targets()
            self.prepare(targets)
            if share == "off":
                self.note = ""
                return
            if not targets:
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
            for number, target in enumerate(targets):
                if number:
                    time.sleep(2)                                # Leaves the air free between them
                self.radio.iface.sendData(place, portNum=portnums_pb2.PortNum.POSITION_APP, channelIndex=target["index"])
                self.on_place(target["conv"], "kit", self.setting("home_name") or "Survival Kit", *here, target["public"])
            self.sent_at, self.sent_from = time.monotonic(), here
            self.set_setting("track_last", str(time.time()))

    def run(self):
        while True:
            try:
                self.step()
            except (Exception, SystemExit) as error:
                self.note = "The radio did not accept the location. Trying again."
                log.warning("Could not share the position: %s: %s", type(error).__name__, error)
            try:
                self.ask_due()
            except (Exception, SystemExit) as error:
                log.warning("Could not ask for a location: %s: %s", type(error).__name__, error)
            self.wake.wait(20)
            self.wake.clear()

    def choose(self, conv, every, more=()):
        if every not in EVERY:
            raise ValueError("Choose how often to share.")
        here, more = [c["conv"] for c in self.radio.channels()], [c for c in dict.fromkeys(more) if c != conv] if conv != "off" else []
        if conv != "off" and conv != self.setting("track_share") and conv not in here or any(c not in here and c not in self.more() for c in more):
            raise ValueError("That channel is not on the connected radio.")
        self.set_setting("track_more", json.dumps(more[:7]))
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
        return {"share": self.setting("track_share") or "off", "set": bool(self.setting("track_share")), "more": self.more(), "every": int(self.setting("track_every", "15")), "note": self.note,
                "last": float(self.setting("track_last", "0")), "fix": bool(kit_fix()), "other": other}
