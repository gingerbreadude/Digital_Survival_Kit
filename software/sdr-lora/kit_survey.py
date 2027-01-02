"""Finds which LoRa network is used most around the kit. The SDR listens to each usual setting in turn, a minute at a time.

Only counts are kept: no messages, names or radio IDs. It hears that a private packet exists, not what is in it."""
import json
import logging
import math
import struct
import time
from threading import RLock

log = logging.getLogger("kit-mesh.survey")
SLICE, KEEP, WARMUP = 60, 6, 2                         # Seconds per turn, surveys kept, seconds before the dongle really hears
LENGTHS = (1, 3, 10)                                   # Minutes for each setting
BUSY = .25                                             # Meshtastic calls a channel crowded from here on


def alike(a, b):
    return bool(a and b) and all(abs(a[k] - b[k]) < .002 for k in ("mhz", "khz", "sf")) and (a.get("net") == "core") == (b.get("net") == "core")


def airtime(size, tune, rate):
    """Seconds one packet takes on the air. rate: 5 for coding rate 4/5, 8 for 4/8."""
    sf, symbol = tune["sf"], 2 ** tune["sf"] / tune["khz"] / 1000
    slow = 1 if symbol > .016 else 0
    return (20.25 + 8 + max(0, math.ceil((8 * size - 4 * sf + 44) / (4 * (sf - 2 * slow))) * rate)) * symbol


def advise(rows, region_known=True):
    """What the numbers mean, in words: {"best": row number or None, "title", "text"}."""
    heard = [i for i, r in enumerate(rows) if r["packets"]]
    if not heard:
        listened = min((r["seconds"] for r in rows), default=0)
        return {"best": None, "title": "No LoRa network heard",
                "text": ("Radios send only now and then, so a longer survey may still find some. " if listened < 540 else "") +
                "A higher spot, or an antenna made for this frequency, also helps. If nobody is around, any setting works for your own group: LongFast reaches farthest of the common ones and is what new Meshtastic radios use."}
    best = max(heard, key=lambda i: (rows[i]["radios"], rows[i]["packets"]))
    row, others = rows[best], [i for i in heard if i != best]
    text = [f"The most radios were heard there: {row['radios'] or 'an unknown number'}" + (f", {row['direct']} of them directly." if row["direct"] else ", none of them directly." if row["radios"] else ".")]
    if row["mine"]:
        text.append("The kit already uses this setting.")
    elif row["net"] == "core":
        text.append("To join, use a MeshCore radio with this frequency and speed. The kit can set one up.")
    else:
        text.append("To join, set this LoRa speed on your radios, under Settings of the connected radio in Manage Messages or in the Meshtastic app. Every radio in your group needs the same one.")
    if row["busy"] >= BUSY:
        text.append("It is crowded, so messages may get lost. For your own group only, a setting where nothing was heard leaves more room.")
    if row["packets"] < 5 or others and rows[max(others, key=lambda i: rows[i]["radios"])]["radios"] >= .7 * row["radios"]:
        text.append("The difference is small. A longer survey, or one at another time of day, gives a surer answer.")
    return {"best": best, "title": f"Best fit here: {row['name']}", "text": " ".join(text)}


class Survey:
    def __init__(self, listener, plan, where):
        """plan(): the settings to try. where(): the kit's place, or None."""
        self.sdr, self.plan, self.where, self.lock = listener, plan, where, RLock()
        self.on, self.rows, self.index, self.minutes, self.began = False, [], 0, 0, 0
        self.paused, self.problem, self.ending, self.failures, self.last, self.turn, self.retry = "", "", "", 0, 0, 0, 0

    def start(self, minutes):
        if minutes not in LENGTHS:
            raise ValueError("Choose how long to listen.")
        rows = [{**tune, "seconds": 0, "packets": 0, "open": 0, "air": 0, "snr": None, "ids": set(), "near": set(), "seen": set()} for tune in self.plan()]
        with self.lock:
            if self.on:
                raise ValueError("A survey is already running.")
            self.rows, self.index, self.minutes, self.began = rows, 0, minutes, time.time()
            self.paused, self.problem, self.ending, self.failures, self.turn, self.retry, self.on = "", "", "", 0, 0, 0, True

    def stop(self):
        self.ending = self.ending or "stopped"

    # The listener calls this every second instead of its own work
    def step(self, now, saving):
        sdr = self.sdr
        if saving:
            self.problem, self.ending = "Low power mode turned the SDR off.", "stopped"
        if self.ending:
            self.finish()
            return
        row = self.rows[self.index]
        with sdr.free:
            if sdr.holders:
                self.paused = "The radio page is using the SDR. The survey goes on when it stops."
                return
            process = sdr.process
            if process and process.poll() is not None:
                time.sleep(.2)                         # Its last words
                state, problem = sdr.reason()
                sdr.process, self.retry = None, now + 5
                if state == "radio":
                    self.paused = "Something else is using the SDR. The survey goes on when it stops."
                    return
                self.failures += 1
                if state == "missing" or self.failures > 4:
                    self.problem = "The SDR dongle is not plugged in." if state == "missing" else "The SDR kept stopping."
                    self.ending = "stopped"
                return
        if process and alike(sdr.tuned, row):
            passed = time.time() - max(self.last, sdr.started + WARMUP)
            if passed > 0:
                passed = min(passed, 5)
                row["seconds"] += passed
                self.turn += passed
                self.last, self.paused, self.failures = time.time(), "", 0
            if self.turn >= SLICE or row["seconds"] >= self.minutes * 60:
                self.turn = 0
                left = [i for i in range(len(self.rows)) if self.rows[i]["seconds"] < self.minutes * 60 - 1]
                if not left:
                    self.ending = "done"
                    return
                self.index = next((i for i in left if i > self.index), left[0])
            else:
                return
        sdr.halt()
        if now >= self.retry:
            if sdr.radio_use():
                self.paused, self.retry = "The radio page is using the SDR. The survey goes on when it stops.", now + 5
            else:
                try:
                    sdr.begin({k: self.rows[self.index][k] for k in ("net", "mhz", "khz", "sf")})
                except OSError:
                    self.problem, self.ending = "The program that reads LoRa is missing.", "stopped"

    def finish(self):
        self.sdr.halt()
        with self.lock:
            self.on = False
            if sum(r["seconds"] for r in self.rows) >= 30:
                rows, place = self.public(), self.where()
                found = {"at": self.began, "minutes": self.minutes, "whole": self.ending == "done", "rows": rows, **({"place": place} if place else {})}
                self.sdr.set_setting("sdr_surveys", json.dumps(([found] + self.past())[:KEEP]))

    # What it hears ------------------------------------------------------------------
    def packet(self, tune, raw, snr):
        """Count a packet. Returns True if the setting is the kit's own, so the packet can also be shown as usual."""
        from kit_sdr import read, read_core
        with self.lock:
            row = next((r for r in self.rows if alike(r, tune)), None)
            if not self.on or not row:
                return False
            if row["net"] == "core":
                found = read_core(raw, row["keys"])
                if not found:
                    return row["mine"]
                mark, hops, what = found
                passed = [raw[i:i + 1].hex() for i in self.path(raw)] if hops is not None else []
                ids, opened = set(passed), bool(what)
                near = set(passed[-1:])
                if what and what[0] == "advert":
                    ids.add(what[1][:2])
                    near |= set() if passed else {what[1][:2]}
            else:
                found = read(raw, row["keys"])
                if not found:
                    return row["mine"]
                node, number, hops, opened = found
                if self.sdr.radio.iface and node == self.sdr.radio.my_id():        # The kit's own radio, right next to the dongle
                    return row["mine"]
                mark, ids, near, opened = (node, number), {node}, {node} if hops is not None and hops <= 0 else set(), bool(opened)
            row["air"] += airtime(len(raw), row, row["rate"])                       # Repeats fill the air too
            row["ids"] |= ids
            row["near"] |= near
            row["snr"] = snr if row["snr"] is None else max(snr, row["snr"])
            if mark not in row["seen"]:
                row["seen"].add(mark)
                row["packets"] += 1
                row["open"] += opened
            return row["mine"]

    @staticmethod
    def path(raw):
        """Where in a MeshCore packet the marks of the radios that repeated it are."""
        at = 1 if raw[0] & 3 == 1 else 5
        size = (raw[at] >> 6) + 1
        return [at + 1 + i * size for i in range(raw[at] & 63)]

    # For the page ---------------------------------------------------------------------
    def public(self):
        return [{"net": r["net"], "name": r["name"], "mhz": r["mhz"], "khz": r["khz"], "sf": r["sf"], "mine": r["mine"], "seconds": round(r["seconds"]),
                 "radios": len(r["ids"]), "direct": len(r["near"]), "packets": r["packets"], "open": r["open"], "snr": None if r["snr"] is None else round(r["snr"], 1),
                 "busy": round(min(1, r["air"] / r["seconds"]), 3) if r["seconds"] > 5 else 0} for r in self.rows]

    def past(self):
        try:
            return json.loads(self.sdr.setting("sdr_surveys", "[]"))
        except ValueError:
            return []

    def forget(self):
        self.sdr.set_setting("sdr_surveys", "[]")

    def view(self):
        with self.lock:
            now = None
            if self.on:
                whole = len(self.rows) * self.minutes * 60
                done = sum(min(r["seconds"], self.minutes * 60) for r in self.rows)
                now = {"rows": self.public(), "index": self.index, "paused": self.paused, "done": round(done / whole, 3), "left": round((whole - done) * 1.05)}
            past = self.past()
        return {"running": now, "problem": self.problem, "past": [{**p, "advice": advise(p["rows"])} for p in past]}
