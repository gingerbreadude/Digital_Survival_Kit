"""Passes on what the SDR dongle hears, one way: from a channel it can read to a channel of a connected radio.

Nothing passes until the operator links two channels. The rules are those of kit_bridge: everything passed on starts with [MT] or
[MC], for the network it came from, such messages are never passed on again, and little goes to public channels."""
from collections import deque
import json
import logging
import re
import secrets
import time
from zlib import crc32

from kit_bot import MARK
from kit_bridge import CODED, IMPORTANT, MESSAGES, PASSED, PIN, PLACES, WINDOW, Bridge
from kit_core import TAG

log = logging.getLogger("kit-mesh.relay")
MOST = 8                                       # Links


class Relay(Bridge):
    """A link is {"id", "source", "to", "net" of "to", "messages", "places"}."""
    owner = "relay"

    def __init__(self, bridge, sdr, *rest, **more):
        super().__init__(*rest, **more)
        self.bridge, self.sdr, self.urgent, self.on_fail = bridge, sdr, bridge.urgent, bridge.on_fail
        sdr.on_text, sdr.on_place, sdr.linked = self.message, self.place, self.summary
        sdr.attach(self.core)

    def links(self):
        return json.loads(self.setting("sdr_links", "[]"))

    def save(self, links):
        self.set_setting("sdr_links", json.dumps(links))

    def both_ways(self, source, to):
        """While the radio of the first channel is here, a two-way link passes its messages. Doing it here too would double them."""
        return self.ready(source.endswith(TAG)) and any({source, to} == {x["tastic"], x["core"]} for x in self.bridge.links())

    # What to pass on ----------------------------------------------------------------
    def message(self, conv, name, text):
        if PASSED.match(text) or text.startswith(MARK):
            return
        if conv.endswith(TAG):                 # MeshCore apps write places and pictures as text
            pin = PIN.search(text)
            if pin and not PASSED.match(pin[3]):
                self.place(conv, "pin:" + name + pin[3], pin[3].strip() or name, float(pin[1]), float(pin[2]))
            if pin or text.startswith(CODED):
                return
        with self.lock:
            for link in self.links():
                if link["source"] == conv and link["messages"] and not self.both_ways(conv, link["to"]):
                    if IMPORTANT.match(text):
                        self.urgent.add(self.owner, link["id"], conv, link["to"], conv.endswith(TAG), name[:20], text)
                    else:
                        self.add(link, None, "text", (name[:20], text))

    def place(self, conv, node, name, lat, lon, rough=False):
        if abs(lat) > 90 or abs(lon) > 180 or not (lat or lon):
            return
        with self.lock:
            for link in self.links():
                if link["source"] == conv and link["places"] and not self.mixed(conv, link["to"]) and not self.both_ways(conv, link["to"]):
                    self.queue_place(link, None, node, name, lat, lon, rough)

    def add(self, link, _, kind, what):
        """Like the two-way link, but all links to one channel share one allowance, and what the two-way link sent there counts too."""
        to, now = link["to"], time.time()
        used = self.used.setdefault((to, kind), deque())
        while used and used[0] < now - WINDOW:
            used.popleft()
        with self.bridge.lock:
            others = sum(at > now - WINDOW for key, sent in self.bridge.used.items() if key[1:] == (to, kind) for at in sent)
        if len(used) + others >= (MESSAGES if kind == "text" else PLACES)[to.startswith("pub:")]:
            self.skipped.setdefault(link["id"], deque(maxlen=999)).append(now)
            return False
        used.append(now)
        self.queue.append((now, link["id"], to, link["net"] == "tastic", kind, (link["source"].endswith(TAG), *what)))       # The fourth: goes to the Meshtastic radio
        return True

    # Sending -----------------------------------------------------------------------------
    def send_text(self, to, to_tastic, from_core, name, text):
        super().send_text(to, from_core, name, text)

    def send_place(self, to, to_tastic, from_core, node, name, lat, lon, rough):
        tag = "[MC] " if from_core else "[MT] "
        if to.startswith("pub:"):              # About 1 km
            lat, lon, rough = round(lat, 2), round(lon, 2), True
        name = re.sub(r"[|\x00-\x1f]", " ", name).strip()
        if not to_tastic:
            self.radio.send(to, f"m:{lat:.5f},{lon:.5f}|{tag}{name[:24]}{' (approx.)' if rough else ''}|poi", "bridge")
            return
        label = (tag + name).encode()[:29].decode("utf-8", "ignore")
        self.radio.send_pin(to, crc32(f"{to}{node}".encode()) or 1, label, lat, lon, ("Approximate, " if rough else "") + "passed on by the kit")

    # Operator's choices ----------------------------------------------------------------------
    def link(self, source, to, messages, places, agreed):
        """agreed: the operator accepts that a private and a public channel get mixed."""
        with self.lock:
            here = {c["conv"]: c for c in self.radio.all_channels()}
            if source not in [s["conv"] for s in self.sdr.sources()]:
                raise ValueError("Choose a channel the SDR can read. It must be listening.")
            if to not in here:
                raise ValueError("Choose a channel of a connected radio to pass messages to.")
            if source == to:
                raise ValueError("Choose two different channels.")
            links = self.links()
            if any(x["source"] == source and x["to"] == to for x in links):
                raise ValueError("Those channels are already linked.")
            if len(links) >= MOST:
                raise ValueError(f"The kit can keep {MOST} of these links. Remove one first.")
            self.check(source, to, places)
            if self.mixed(source, to) and not agreed:
                raise ValueError("Everyone nearby could read the private channel’s messages." if to.startswith("pub:")
                                 else "Strangers could write into the private channel.")
            self.save(links + [{"id": secrets.token_hex(4), "source": source, "to": to, "net": here[to]["net"], "messages": messages, "places": places}])

    def change(self, link_id, what, on):
        with self.lock:
            links = self.links()
            link = next((x for x in links if x["id"] == link_id), None)
            if link is None or what not in ("messages", "places"):
                raise ValueError("That link is gone.")
            if what == "places":
                self.check(link["source"], link["to"], on)
            link[what] = on
            self.save(links)

    def summary(self):
        here, now = {c["conv"] for c in self.radio.all_channels()}, time.time()
        return [{**x, "mixed": self.mixed(x["source"], x["to"]), "doubled": self.both_ways(x["source"], x["to"]),
                 "from": "core" if x["source"].endswith(TAG) else "tastic",
                 "ready": x["to"] in here and self.ready(x["net"] == "core"),
                 "skipped": sum(now - t < 3600 for t in self.skipped.get(x["id"], ()))} for x in self.links()]
