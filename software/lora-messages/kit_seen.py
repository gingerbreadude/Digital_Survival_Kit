"""Which radios are around, how often, and when a known one comes on the air.

A radio is "known" once the kit hears it on a private channel, because only people with that channel's key can use it.
Who may see a radio's history follows the same rule as messages: the visitor needs a channel it was heard on."""
from contextlib import closing
import json
import logging
from threading import Event, RLock
import time

from pubsub import pub

log = logging.getLogger("kit-mesh.seen")
DAYS = 30                       # History kept
FRESH = 600                     # Older packets, delivered late, count as seen but do not alert anyone
TOGETHER = 45                   # Seconds to wait for others, so several arrivals make one popup
AWAY = (30, 60, 120, 360, 720)  # Minutes of silence before a radio counts as gone
MODES = ("private", "chosen", "off")
NAMES = 200                     # Choices kept


class Seen:
    def __init__(self, radio, core, connect, setting, set_setting):
        self.radio, self.core, self.connect, self.setting, self.set_setting = radio, core, connect, setting, set_setting
        self.lock, self.wake, self.arrivals, self.first_at = RLock(), Event(), [], 0
        self.counted, self.core_heard = {}, {}
        with closing(connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS seen (node TEXT PRIMARY KEY, name TEXT NOT NULL, first REAL NOT NULL, last REAL NOT NULL, since REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS seen_on (node TEXT NOT NULL, conv TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(node, conv));
                CREATE TABLE IF NOT EXISTS seen_hours (node TEXT NOT NULL, hour INTEGER NOT NULL, packets INTEGER NOT NULL, PRIMARY KEY(node, hour));
                CREATE TABLE IF NOT EXISTS seen_events (id INTEGER PRIMARY KEY AUTOINCREMENT, node TEXT NOT NULL, at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS seen_by_node ON seen_events(node, at);
            """)
        pub.subscribe(self.on_packet, "meshtastic.receive")

    # Hearing ----------------------------------------------------------------------
    def on_packet(self, packet, interface):
        try:
            if not interface.myInfo or packet["from"] in (0, interface.myInfo.my_node_num):
                return
            node, conv = packet.get("fromId") or f"!{packet['from']:08x}", None
            if "decoded" in packet and not packet.get("pkiEncrypted"):
                index = packet.get("channel", 0)
                conv = next((c["conv"] for c in self.radio.channels() if c["index"] == index), None)
            self.saw(node, self.radio.node_name(node), conv, packet.get("rxTime") or time.time())
        except Exception:
            log.exception("Could not note a radio")

    def own(self, node):
        if node == self.setting("home"):
            return True
        with self.radio.lock:
            return bool(self.radio.iface) and node == self.radio.my_id()

    def saw(self, node, name, conv, at=None):
        if not node.startswith(("!", "core:")) or node.startswith("core:~") or self.own(node):
            return                                    # "core:~" is a name nobody proved
        now = time.time()
        at = at if at and now - DAYS * 86400 < at <= now else now
        with self.lock, closing(self.connect()) as db, db:
            hour = int(at // 3600)
            row = db.execute("SELECT * FROM seen WHERE node=?", (node,)).fetchone()
            last, back = row["last"] if row else 0, False
            if at - last > self.away() * 60:
                back = True
            if name.startswith("!") and row:          # Its name is not known at this moment
                name = row["name"]
            db.execute("INSERT INTO seen VALUES(?,?,?,?,?) ON CONFLICT(node) DO UPDATE SET name=excluded.name, last=MAX(last, excluded.last), since=CASE WHEN ? THEN excluded.since ELSE since END",
                       (node, name[:40], at, at, at, back))
            if conv and conv.startswith(("prv:", "pub:")):
                db.execute("INSERT INTO seen_on VALUES(?,?,?) ON CONFLICT(node, conv) DO UPDATE SET at=MAX(at, excluded.at)", (node, conv, at))
            db.execute("INSERT INTO seen_hours VALUES(?,?,1) ON CONFLICT(node, hour) DO UPDATE SET packets=packets+1", (node, hour))
            if back:
                db.execute("INSERT INTO seen_events(node, at) VALUES(?,?)", (node, at))
            # A radio may be heard on the public channel first and prove itself on a private one moments later
            if now - at < FRESH and (back or conv and conv.startswith("prv:")):
                since = at if back else row["since"]
                if now - since < FRESH and (node, since) not in self.arrivals:
                    self.arrivals.append((node, since))
                    self.first_at = self.first_at or time.monotonic()
                    self.arrivals = self.arrivals[-500:]

    def away(self):
        return self.choices()["away"]

    # Choices for the kit's own screen and phone alerts -------------------------------
    def choices(self):
        saved = json.loads(self.setting("seen", "{}") or "{}")
        return {"mode": saved.get("mode", "private"), "chosen": saved.get("chosen", []), "never": saved.get("never", []), "away": saved.get("away", 120)}

    def change(self, key, value, node=""):
        with self.lock:
            saved = self.choices()
            if key == "mode" and value in MODES:
                saved["mode"] = value
            elif key == "away" and type(value) is int and value in AWAY:
                saved["away"] = value
            elif key == "alert" and type(value) is bool and node.startswith(("!", "core:")) and len(node) < 60:
                # In "chosen" mode a tick adds the radio. Otherwise removing a tick silences it.
                for name, on in (("chosen", value), ("never", not value)):
                    saved[name] = [n for n in saved[name] if n != node] + ([node] if on else [])
                    saved[name] = saved[name][-NAMES:]
            else:
                raise ValueError("Unknown choice.")
            self.set_setting("seen", json.dumps(saved))

    @staticmethod
    def wanted(choices, node, known):
        return choices["mode"] == "chosen" and node in choices["chosen"] or choices["mode"] == "private" and known and node not in choices["never"]

    # Alerting ------------------------------------------------------------------------
    def known(self, db, node):
        return db.execute("SELECT conv FROM seen_on WHERE node=? AND conv LIKE 'prv:%' ORDER BY at DESC", (node,)).fetchone()

    def flush(self):
        with self.lock:
            if not self.arrivals or time.monotonic() - self.first_at < TOGETHER:
                return
            batch, self.arrivals, self.first_at = self.arrivals, [], 0
            choices, found = self.choices(), {}
            with closing(self.connect()) as db:
                for node, since in batch:
                    if self.counted.get(node) == since:              # Already told
                        continue
                    where = self.known(db, node)
                    if self.wanted(choices, node, bool(where)):
                        row = db.execute("SELECT name FROM seen WHERE node=?", (node,)).fetchone()
                        found[node] = (row["name"] if row else node, where["conv"][4:] if where else "")
                        self.counted[node] = since
            if len(self.counted) > 1000:
                self.counted = dict(list(self.counted.items())[-500:])
        if not found:
            return
        people = list(found.values())
        if len(people) == 1:
            title, body = people[0][0], "Is on the network now" + (f", heard on {people[0][1]}." if people[0][1] else ".")
        else:
            names = [name for name, _ in people]
            title = f"{len(people)} known radios are on the network"
            body = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
        self.radio.alerts.seen(title, body, len(people))
        self.radio.push.seen(title, body)

    def watch_core(self):
        """MeshCore radios announce themselves. Their channel messages arrive through the message store."""
        for node in self.core.nodes():
            if node["heard"] and self.core_heard.get(node["id"]) != node["heard"]:
                self.core_heard[node["id"]] = node["heard"]
                self.saw(node["id"], node["name"], None, node["heard"])

    def tidy(self):
        edge = time.time() - DAYS * 86400
        with self.lock, closing(self.connect()) as db, db:
            db.execute("DELETE FROM seen_hours WHERE hour < ?", (int(edge // 3600),))
            db.execute("DELETE FROM seen_events WHERE at < ?", (edge,))
            db.execute("DELETE FROM seen_on WHERE at < ?", (edge,))
            db.execute("DELETE FROM seen WHERE last < ?", (edge,))

    def run(self):
        tidied = 0
        while True:
            try:
                self.watch_core()
                self.flush()
                if time.monotonic() - tidied > 3600 or not tidied:
                    tidied = time.monotonic()
                    self.tidy()
            except Exception:
                log.exception("Known radios")
            self.wake.wait(5)
            self.wake.clear()

    # What the pages show ---------------------------------------------------------------
    def visible(self, db, full, allowed):
        """{node: [channels this visitor may know about]}. Someone without full access only sees radios from their own channels."""
        found = {}
        for row in db.execute("SELECT node, conv FROM seen_on ORDER BY at DESC"):
            if full or row["conv"].startswith("prv:") and allowed(row["conv"]):
                found.setdefault(row["node"], []).append(row["conv"])
        return found

    def recent(self, full, allowed):
        """Arrivals of the last minutes, for popups on the pages."""
        now = time.time()
        with closing(self.connect()) as db:
            rows = db.execute("SELECT e.id, e.node, e.at, s.name FROM seen_events e JOIN seen s USING(node) WHERE e.at > ? ORDER BY e.id DESC LIMIT 60", (now - FRESH,)).fetchall()
            if not rows:
                return []
            channels = self.visible(db, full, allowed)
        return [{"id": r["id"], "node": r["node"], "name": r["name"], "at": r["at"], "known": any(c.startswith("prv:") for c in channels.get(r["node"], []))}
                for r in reversed(rows) if full or r["node"] in channels]

    def view(self, full, allowed):
        now, today = time.time(), int(time.time() // 3600)
        with closing(self.connect()) as db:
            channels = self.visible(db, full, allowed)
            rows = [r for r in db.execute("SELECT * FROM seen ORDER BY last DESC") if full or r["node"] in channels][:300]
            hours, times = {}, {}
            for r in db.execute("SELECT node, hour, packets FROM seen_hours WHERE hour > ?", (today - DAYS * 24,)):
                hours.setdefault(r["node"], []).append((today - r["hour"], r["packets"]))
            for r in db.execute("SELECT node, COUNT(*) AS n FROM seen_events GROUP BY node"):
                times[r["node"]] = r["n"]
        here = {n["id"]: n for n in self.radio.everyone()}
        found = []
        for r in rows:
            mine, live = hours.get(r["node"], []), here.get(r["node"], {})
            days = [0] * 14                                    # Hours it was heard in, for each of the last 14 days
            for ago, _ in mine:
                if ago < 14 * 24:
                    days[13 - ago // 24] += 1
            convs = channels.get(r["node"], [])
            found.append({"id": r["node"], "name": live.get("name") or r["name"], "net": "core" if r["node"].startswith("core:") else "tastic", "first": r["first"], "last": r["last"],
                          "since": r["since"], "on": now - r["last"] < self.away() * 60, "times": times.get(r["node"], 0), "packets": sum(p for _, p in mine),
                          "hours": len(mine), "days": days, "channels": convs, "known": any(c.startswith("prv:") for c in convs), "hops": live.get("hops"), "battery": live.get("battery")})
        return found

    def forget(self, node):
        with self.lock, closing(self.connect()) as db, db:
            for table in ("seen", "seen_on", "seen_hours", "seen_events"):
                db.execute(f"DELETE FROM {table} WHERE ? IN ('', node)", (node,))
