"""Passes messages and places between a Meshtastic channel and a MeshCore channel. Nothing passes until the operator links two channels.

Everything passed on starts with [MT] or [MC], for the network it came from. Such messages are never passed on again,
so they cannot circle between the networks, even when another kit links the same channels.

Ordinary messages get one try and wait in memory only, to keep the air clear. Important ones, which start with !!, are saved and tried again."""
from collections import deque
from contextlib import closing
import json
import logging
import re
import secrets
import sqlite3
from threading import RLock
import time
from zlib import crc32

from kit_bot import MARK, split
from kit_core import TAG
from kit_track import metres

log = logging.getLogger("kit-mesh.bridge")
PASSED = re.compile(r"\s*\[M[TC]\]")
PIN = re.compile(r"m:(-?\d{1,3}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)\|([^|]*)\|")       # How MeshCore apps share a place
CODED = ("g:", "im3:", "im4:", "V1|")          # Pictures and the like, which only MeshCore apps understand
WINDOW = 600                                   # Seconds
MESSAGES, PLACES = {False: 30, True: 8}, {False: 20, True: 5}         # Most in one window, to a private or public channel
AGAIN, STILL = 900, 3600                       # A person's place is passed on this often, or less if they did not move
STALE = 300                                    # Do not pass on what waited longer than this
IMPORTANT = re.compile(r"\s*(?:[^:\n]{1,20}: )?!!\s*[^\s!]")               # "!! need help", also after the name that the kit's pages write first
URGENT = {False: 12, True: 4}                  # Most important sendings in one window, to a private or public channel
KEEP, SHOWN = 6 * 3600, 86400                  # Give up on an important message after this. Show it this long after it ended
WAITING, WAITING_EACH = 20, 5                  # Most important messages at once, from everyone and from one person
TRIES, WAITS, ANSWER = 3, (60, 300), 180       # Send at most this often when nobody confirms it, with these pauses. An answer takes less than this
ERRORS = (30, 60, 300, 900, 1800)              # Pauses when the radio refuses it


class Urgent:
    """Messages that start with !! are important. They are saved before anything is sent, so they survive a restart, and tried again for a while.
    Everything about them is limited: how many wait, how often they are sent, and for how long. Whatever does not get through is reported."""

    def __init__(self, connect):
        self.connect, self.lock, self.items, self.told, self.offset = connect, RLock(), {}, deque(maxlen=50), time.time() - time.monotonic()
        if connect:
            with closing(connect()) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS urgent (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL)")
                self.items = {row["id"]: self.read(row) for row in db.execute("SELECT * FROM urgent ORDER BY id")}

    @staticmethod
    def read(row):
        """One damaged entry must not stop the service, and must not disappear either."""
        try:
            item = json.loads(row["data"])
            if item["state"] == "waiting" or item["ended"]:
                item["parts"], item["until"], item["source"], item["to"], item["text"], item["next"], item["errors"], item["link"], item["owner"], item["at"], item["why"]
                return item
        except (ValueError, KeyError, TypeError):
            pass
        text = re.search(r'"text": "([^"\\]{1,200})', str(row["data"]))
        source = re.search(r'"source": "((?:pub|prv):[^"\\]{1,60})"', str(row["data"]))
        log.error("Important message %s could not be read from the drive", row["id"])
        now = time.time()
        return {"id": row["id"], "owner": "", "link": "", "source": source[1] if source else "", "to": "", "from_core": False, "name": "", "text": text[1] if text else "(not readable)", "at": now, "until": now, "parts": None, "errors": 0, "next": 0,
                "state": "failed", "why": "The kit's drive damaged it, so it was not passed on.", "ended": now, "reported": False}

    def save(self, item):
        """If the drive is full or failing, the message stays in memory and goes out all the same. It is saved as soon as that works again."""
        before, number = item.get("id", 0), None
        try:
            with closing(self.connect()) as db, db:
                number = before if before > 0 else db.execute("INSERT INTO urgent(data) VALUES('{}')").lastrowid
                db.execute("UPDATE urgent SET data=? WHERE id=?", (json.dumps({**item, "id": number}), number))
        except sqlite3.Error as error:
            log.warning("An important message could not be saved: %s", error)
            number = before or min([0, *self.items]) - 1
        if before and before != number:
            self.items.pop(before, None)
        item["id"] = number
        self.items[number] = item

    def reports(self):
        """What did not get through and was not told yet. It is saved with the message, so a restart does not hide it."""
        return [i for i in list(self.items.values()) if i["state"] in ("failed", "unconfirmed") and i.get("reported") is False]

    def clock(self):
        """Without internet or GPS the kit can start with the wrong time. When its clock is set later, waiting messages keep the time that they had left."""
        offset = time.time() - time.monotonic()
        moved, self.offset = offset - self.offset, offset
        if abs(moved) < 60:
            return
        with self.lock:
            for item in self.waiting():
                item.update(at=item["at"] + moved, until=item["until"] + moved, next=item["next"] and item["next"] + moved)
                for part in item["parts"] or ():
                    part["times"] = [at + moved for at in part["times"]]
                self.save(item)

    def expire(self):
        """Nobody takes care of these any more, for example because the part of the kit that passed them on was removed."""
        for item in self.waiting():
            if time.time() > item["until"] + 600:
                self.finish(item, "failed", item["why"] or "The kit could not pass it on in time.")

    def drop(self, ids):
        with self.lock, closing(self.connect()) as db, db:
            for number in list(ids):
                self.items.pop(number, None)
                db.execute("DELETE FROM urgent WHERE id=?", (number,))

    def waiting(self, owner=None):
        return [i for i in list(self.items.values()) if i["state"] == "waiting" and owner in (None, i["owner"])]

    def add(self, owner, link, source, to, from_core, name, text):
        with self.lock:
            now = time.time()
            self.drop([i["id"] for i in self.items.values() if i["state"] != "waiting" and now - i["ended"] > SHOWN])
            item = {"owner": owner, "link": link, "source": source, "to": to, "from_core": from_core, "name": name, "text": text, "at": now, "until": now + KEEP,
                    "parts": None, "errors": 0, "next": 0, "state": "waiting", "why": ""}
            waiting = self.waiting()
            full = len(waiting) >= WAITING or sum((i["source"], i["name"]) == (source, name) for i in waiting) >= WAITING_EACH
            if full and sum(i["state"] == "failed" for i in self.items.values()) >= 50:      # Someone is flooding. Do not fill the drive with it, but count it where it can be seen
                last = max((i for i in self.items.values() if i["state"] == "failed"), key=lambda i: (i["source"] == source, i["ended"]))
                last["more"] = last.get("more", 0) + 1
                self.save(last)
                log.warning("Too many important messages: one more was not passed on")
                return
            self.save(item)
            if full:
                self.finish(item, "failed", "Too many important messages are waiting already.")

    def finish(self, item, state, why=""):
        with self.lock:
            if item["state"] != "waiting" or item["id"] not in self.items:
                return
            parts = item["parts"] or []
            out = sum(bool(p["tries"]) for p in parts)
            if state == "failed" and out:                       # Never say that nothing went out when some of it did
                if out == len(parts):
                    state, why = "unconfirmed", "It was sent, but no radio confirmed all of it in time."
                else:
                    why = f"{why} Only {out} of its {len(parts)} parts went out.".strip()
            item.update(state=state, why=why, ended=time.time(), reported=state not in ("failed", "unconfirmed"))
            self.save(item)

    def status(self, message):
        with closing(self.connect()) as db:
            row = db.execute("SELECT status FROM messages WHERE id=?", (message,)).fetchone()
        return row["status"] if row else "deleted"     # By an admin. Do not send it again

    def room(self, to):
        """Important messages have their own small allowance, so ordinary talk cannot use it up and they cannot flood a channel either."""
        now = time.time()
        return sum(at > now - WINDOW for i in self.items.values() if i["to"] == to for part in i["parts"] or () for at in part["times"]) < URGENT[to.startswith("pub:")]

    def retry(self, number):
        with self.lock:
            item = self.items.get(number)
            if not item or item["state"] not in ("failed", "unconfirmed", "stopped"):
                raise ValueError("That message is not waiting for another try.")
            for part in item["parts"] or ():
                if part["done"] not in ("confirmed", "sent"):
                    part.update(done="", message=None, tries=0)
            item.update(state="waiting", why="", errors=0, next=0, until=time.time() + KEEP)
            self.save(item)

    def stop(self, number):
        with self.lock:
            item = self.items.get(number)
            if not item or item["state"] != "waiting":
                raise ValueError("That message is not waiting any more.")
            self.finish(item, "stopped", "Stopped by an admin.")

    def forget(self, body):
        """An admin deleted a message. Keep no copy of it here, unless it is still on its way."""
        self.drop([i["id"] for i in list(self.items.values()) if i["state"] != "waiting" and (i["text"] in body or body in i["text"])])

    def summary(self, may_see):
        """may_see(conv): the channels this visitor can open."""
        return [{"id": i["id"], "at": i["at"], "name": i["name"] or "", "text": i["text"], "conv": i["source"], "to": i["to"][4:] if may_see(i["to"]) else "a linked channel",
                 "state": i["state"], "why": i["why"] + (f" {i['more']} more were not passed on after this one." if i.get("more") else ""), "tries": max([len(p["times"]) for p in i["parts"] or ()] or [0]), "until": i["until"]}
                for i in sorted(list(self.items.values()), key=lambda i: i["id"]) if may_see(i["source"]) and (i["state"] == "waiting" or time.time() - i["ended"] < SHOWN)][-20:]


class Bridge:
    owner = "bridge"

    def __init__(self, radio, core, setting, set_setting, gap=4, connect=None):
        self.radio, self.core, self.setting, self.set_setting, self.gap = radio, core, setting, set_setting, gap
        self.lock, self.queue, self.used, self.seen, self.writers, self.skipped = RLock(), deque(maxlen=100), {}, {}, {}, {}
        self.urgent, self.on_fail = Urgent(connect), lambda conv, text: None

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
                if link["messages"] and IMPORTANT.match(text):
                    self.urgent.add(self.owner, link["id"], conv, link["tastic"] if from_core else link["core"], from_core, (name or "")[:20], text)
                elif link["messages"]:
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
        """Pass on one waiting item, important ones first. Returns True if something was sent."""
        self.urgent.clock()
        self.urgent.expire()
        return self.report() or any(self.advance(item) for item in self.urgent.waiting(self.owner)) or self.ordinary()

    def report(self):
        """Tell the people on the channel it came from, by radio only where it is private, and not too often."""
        with self.urgent.lock:
            item = next((i for i in self.urgent.reports() if i["owner"] == self.owner or time.time() - i["ended"] > 600), None)
            if item is None:
                return False
            item["reported"] = True
        source, now = item["source"], time.time()
        text = f"Important message {'not confirmed' if item['state'] == 'unconfirmed' else 'NOT passed on'} to {'MeshCore' if item['to'].endswith(TAG) else 'Meshtastic'}: \"{item['text'][:40]}\". {item['why']}"
        try:
            self.on_fail(source, text)
        except Exception:
            log.exception("Could not show what became of an important message")
        with self.urgent.lock:
            if item["id"] in self.urgent.items:
                self.urgent.save(item)
        if not item["name"] or not source.startswith("prv:") or not self.ready(source.endswith(TAG)) or source not in [c["conv"] for c in self.radio.all_channels()] \
                or sum(at > now - WINDOW and conv == source for at, conv in self.urgent.told) >= 3:
            return False
        self.urgent.told.append((now, source))
        try:
            self.radio.send(source, split(MARK + text, self.radio.limit(source))[0], "bridge")
        except Exception as error:
            log.warning("Could not report by radio: %s", error)
        return True

    def advance(self, item):
        """Take one important message a step further. Returns True if something was sent."""
        now, urgent = time.time(), self.urgent
        with urgent.lock:
            if item["state"] != "waiting":
                return False
            link = next((x for x in self.links() if x["id"] == item["link"]), None)
            if link is None or not link["messages"]:
                urgent.finish(item, "failed", "Passing messages between these channels was turned off.")
                return False
            for part in item["parts"] or ():
                if part["done"] or not part["tries"]:
                    continue
                status = urgent.status(part["message"]) if part["message"] else "unknown"      # Without a number, the kit stopped while sending it
                if status == "sending" and now - part["times"][-1] < ANSWER:
                    continue
                if status in ("relayed", "delivered"):
                    part["done"] = "confirmed"
                elif status in ("sent", "deleted"):         # MeshCore channels never confirm
                    part["done"] = "sent"
                    if status == "deleted":
                        item["why"] = "An admin deleted it on the kit, so nobody knows if a radio confirmed it."
                elif part["tries"] >= TRIES:
                    part["done"] = "unconfirmed"
                elif part["message"] or not part.get("again"):
                    part.update(message=None, again=True)
                    item["next"] = max(item["next"], part["times"][-1] + WAITS[part["tries"] - 1])
                else:
                    continue
                urgent.save(item)
            if item["parts"] and all(p["done"] for p in item["parts"]):
                worst = next(s for s in ("unconfirmed", "sent", "confirmed") if any(p["done"] == s for p in item["parts"]))
                urgent.finish(item, worst, f"Sent {TRIES} times, but no radio confirmed it. Someone may still have received it." if worst == "unconfirmed" else item["why"] if worst == "sent" else "")
                return False
            if now > item["until"]:
                urgent.finish(item, "failed", item["why"] or "The radio for that channel was not connected in time.")
                return False
            if now < item["next"] or not self.ready(item["to"].endswith(TAG)) or not urgent.room(item["to"]):
                return False
            if item["parts"] is None:
                head = ("[MC] " if item["from_core"] else "[MT] ") + time.strftime("%H:%M ", time.localtime(item["at"])) + (item["name"] + ": " if item["name"] else "")
                item["parts"] = [{"text": head + piece, "times": [], "tries": 0, "message": None, "done": ""} for piece in split(item["text"], self.radio.limit(item["to"]) - len(head.encode()))[:4]]
            part = next((p for p in item["parts"] if not p["done"] and (not p["tries"] or p.get("again"))), None)
            if part is None:                   # Waiting for an answer
                return False
            part.update(message=None, again=False, tries=part["tries"] + 1, times=part["times"] + [now])
            urgent.save(item)                  # Before sending, so a restart at this moment is counted as a try
        try:
            message, why = self.radio.send(item["to"], part["text"], "bridge"), ""
        except Exception as error:
            log.warning("Important message not sent yet: %s: %s", type(error).__name__, error)
            message, why = None, str(error) if isinstance(error, ValueError) else "The radio did not accept it."
        with urgent.lock:
            if message:
                part["message"], item["why"], item["errors"] = message, "", 0
            else:                              # It never went out, so it does not count as sent
                part.update(tries=part["tries"] - 1, times=part["times"][:-1], again=part["tries"] > 1)
                item.update(errors=item["errors"] + 1, why=why, next=now + ERRORS[min(item["errors"], len(ERRORS) - 1)])
            if item["id"] in urgent.items:
                urgent.save(item)
            if item["errors"] > len(ERRORS):
                urgent.finish(item, "failed", why)
        return True

    def ordinary(self):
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

    def linked(self):
        """Channels whose messages go to another one."""
        return [x[side] for x in self.links() if x["messages"] for side in ("tastic", "core")]

    def summary(self):
        here, now = {c["conv"] for c in self.radio.all_channels()}, time.time()
        return [{**x, "tastic_name": x["tastic"][4:], "core_name": x["core"][4:], "mixed": self.mixed(x["tastic"], x["core"]),
                 "ready": x["tastic"] in here and x["core"] in here and self.radio.is_home() and self.core.is_home(),
                 "skipped": sum(now - t < 3600 for t in self.skipped.get(x["id"], ()))} for x in self.links()]
