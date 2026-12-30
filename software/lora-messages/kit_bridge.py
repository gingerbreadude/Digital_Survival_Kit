"""Passes messages and places between a Meshtastic channel and a MeshCore channel. Nothing passes until the operator links two channels.

Everything passed on starts with [MT] or [MC], for the network it came from. Such messages are never passed on again,
so they cannot circle between the networks, even when another kit links the same channels."""
from collections import deque
import json
import logging
import re
import secrets
from threading import RLock
import time
from zlib import crc32

from kit_bot import MARK, split
from kit_track import metres

log = logging.getLogger("kit-mesh.bridge")
PASSED = re.compile(r"\s*\[M[TC]\]")
PIN = re.compile(r"m:(-?\d{1,3}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)\|([^|]*)\|")       # How MeshCore apps share a place
CODED = ("g:", "im3:", "im4:", "V1|")          # Pictures and the like, which only MeshCore apps understand
WINDOW = 600                                   # Seconds
MESSAGES, PLACES = {False: 30, True: 8}, {False: 20, True: 5}         # Most in one window, to a private or public channel
AGAIN, STILL = 900, 3600                       # A person's place is passed on this often, or less if they did not move
STALE = 300                                    # Do not pass on what waited longer than this


class Bridge:
    def __init__(self, radio, core, setting, set_setting, gap=4):
        self.radio, self.core, self.setting, self.set_setting, self.gap = radio, core, setting, set_setting, gap
        self.lock, self.queue, self.used, self.seen, self.writers, self.skipped = RLock(), deque(maxlen=100), {}, {}, {}, {}

    def links(self):
        return json.loads(self.setting("bridge", "[]"))

    def save(self, links):
        self.set_setting("bridge", json.dumps(links))

    # What to pass on ----------------------------------------------------------------
    def message(self, conv, name, text):
        """name is None when the text already starts with its author."""
        with self.lock:
            for link in self.links():
                if conv not in (link["tastic"], link["core"]):
                    continue
                if PASSED.match(text) or text.startswith(MARK):
                    return
                from_core = conv == link["core"]
                if from_core and name:
                    self.writers[link["id"], name] = time.time()
                    pin = PIN.search(text)
                    if pin:
                        if not PASSED.match(pin[3]):
                            self.place(conv, "pin:" + name + pin[3], pin[3].strip() or name, float(pin[1]), float(pin[2]))
                        return
                    if text.startswith(CODED):
                        return
                if link["messages"]:
                    self.add(link, from_core, "text", ((name or "")[:20], text))

    def place(self, conv, node, name, lat, lon, rough=False):
        with self.lock:
            for link in self.links():
                if conv in (link["tastic"], link["core"]) and link["places"] and abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon):
                    self.queue_place(link, conv == link["core"], node, name, lat, lon, rough)

    def announced(self, node, name, lat, lon):
        """MeshCore announces places to everyone, outside any channel. Pass on only those of people who wrote on a linked one."""
        with self.lock:
            for link in self.links():
                if link["places"] and time.time() - self.writers.get((link["id"], name), 0) < 86400:
                    self.queue_place(link, True, node, name, lat, lon, False)

    def queue_place(self, link, from_core, node, name, lat, lon, rough):
        key, now = (link["id"], node), time.time()
        before = self.seen.get(key)
        if before and now - before[0] < (AGAIN if metres(before[1], (lat, lon)) > 50 else STILL):
            return
        if len(self.seen) > 1000:
            self.seen = {k: v for k, v in self.seen.items() if now - v[0] < STILL}
        if self.add(link, from_core, "place", (node, name, lat, lon, rough)):
            self.seen[key] = (now, (lat, lon))

    def add(self, link, from_core, kind, what):
        to = link["tastic"] if from_core else link["core"]
        used, now = self.used.setdefault((link["id"], to, kind), deque()), time.time()
        while used and used[0] < now - WINDOW:
            used.popleft()
        if len(used) >= (MESSAGES if kind == "text" else PLACES)[to.startswith("pub:")]:
            self.skipped.setdefault(link["id"], deque(maxlen=999)).append(now)
            return False
        used.append(now)
        self.queue.append((now, link["id"], to, from_core, kind, what))
        return True

    # Sending -----------------------------------------------------------------------------
    def ready(self, to_core):
        return self.core.is_home() if to_core else self.radio.is_home()

    def step(self):
        """Pass on one waiting item. Returns True if something was sent."""
        with self.lock:
            now = time.time()
            for item in [i for i in self.queue if now - i[0] > STALE]:
                self.queue.remove(item)
                self.skipped.setdefault(item[1], deque(maxlen=999)).append(now)
            item = next((i for i in self.queue if self.ready(not i[3])), None)
            if item is None:
                return False
            self.queue.remove(item)
            _, link_id, to, from_core, kind, what = item
            link = next((x for x in self.links() if x["id"] == link_id), None)
            if link is None or not link["messages" if kind == "text" else "places"]:
                return False
        try:
            (self.send_text if kind == "text" else self.send_place)(to, from_core, *what)
        except Exception as error:
            log.warning("Not passed on: %s: %s", type(error).__name__, error)
            self.skipped.setdefault(link_id, deque(maxlen=999)).append(time.time())
        return True

    def send_text(self, to, from_core, name, text):
        head = ("[MC] " if from_core else "[MT] ") + (name + ": " if name else "")
        pieces = split(text, self.radio.limit(to) - len(head.encode()))
        most = 2 if to.startswith("pub:") else 4
        if len(pieces) > most:
            pieces = pieces[:most]
            pieces[-1] = split(pieces[-1], self.radio.limit(to) - len(head.encode()) - 4)[0] + " …"
        for number, piece in enumerate(pieces):
            if number:
                time.sleep(self.gap)
            self.radio.send(to, head + piece, "bridge")

    def send_place(self, to, from_core, node, name, lat, lon, rough):
        if to.startswith("pub:"):              # About 1 km
            lat, lon, rough = round(lat, 2), round(lon, 2), True
        name = re.sub(r"[|\x00-\x1f]", " ", name).strip()
        if from_core:
            label = ("[MC] " + name).encode()[:29].decode("utf-8", "ignore")
            self.radio.send_pin(to, crc32(f"{to}{node}".encode()) or 1, label, lat, lon, "MeshCore, " + ("approximate, " if rough else "") + "passed on by the kit")
        else:
            self.radio.send(to, f"m:{lat:.5f},{lon:.5f}|[MT] {name[:24]}{' (approx.)' if rough else ''}|poi", "bridge")

    def run(self):
        while True:
            try:
                sent = self.step()
            except Exception:
                log.exception("Bridge")
                sent = False
            time.sleep(self.gap if sent else 1)

    # Operator's choices ----------------------------------------------------------------------
    def link(self, tastic, core, messages, places, agreed):
        """agreed: the operator accepts that a private channel's messages go out on a public one."""
        with self.lock:
            here = {c["conv"]: c for c in self.radio.all_channels()}
            if here.get(tastic, {}).get("net") != "tastic" or here.get(core, {}).get("net") != "core":
                raise ValueError("Choose a channel from each network. Both radios must be connected.")
            links = self.links()
            if any(x["tastic"] == tastic or x["core"] == core for x in links):
                raise ValueError("One of those channels is already linked.")
            self.check(tastic, core, places)
            if self.mixed(tastic, core) and not agreed:
                raise ValueError("One of these channels is public, so everyone nearby could read the private one’s messages.")
            self.save(links + [{"id": secrets.token_hex(4), "tastic": tastic, "core": core, "messages": messages, "places": places}])

    @staticmethod
    def mixed(tastic, core):
        return tastic[:3] != core[:3]

    def check(self, tastic, core, places):
        if places and self.mixed(tastic, core):
            raise ValueError("Locations cannot pass between a private and a public channel.")

    def change(self, link_id, what, on):
        with self.lock:
            links = self.links()
            link = next((x for x in links if x["id"] == link_id), None)
            if link is None or what not in ("messages", "places"):
                raise ValueError("That link is gone.")
            if what == "places":
                self.check(link["tastic"], link["core"], on)
            link[what] = on
            self.save(links)

    def unlink(self, link_id):
        with self.lock:
            self.save([x for x in self.links() if x["id"] != link_id])

    def summary(self):
        here, now = {c["conv"] for c in self.radio.all_channels()}, time.time()
        return [{**x, "tastic_name": x["tastic"][4:], "core_name": x["core"][4:], "mixed": self.mixed(x["tastic"], x["core"]),
                 "ready": x["tastic"] in here and x["core"] in here and self.radio.is_home() and self.core.is_home(),
                 "skipped": sum(now - t < 3600 for t in self.skipped.get(x["id"], ()))} for x in self.links()]
