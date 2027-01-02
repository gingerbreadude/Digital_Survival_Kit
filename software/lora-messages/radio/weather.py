"""Official weather and emergency alerts (SAME codes), as broadcast on weather radio in the United States and Canada.

Every alert starts with three bursts of data, each holding the same line, then a voice message, then three short end marks.
The sound is frequency-shift keying: 520.83 bits a second, 2083.3 Hz for a 1 and 1562.5 Hz for a 0, lowest bit first."""
from collections import Counter
from pathlib import Path
import re
import threading
import time

import numpy as np

from receiver_config import RATE
from store import read_json, title, write_json

CHANNELS = (162_400_000, 162_425_000, 162_450_000, 162_475_000, 162_500_000, 162_525_000, 162_550_000)
BIT = RATE / (3125 / 6)
HEADER = re.compile(r"ZCZC-([A-Z]{3})-([A-Z]{3})((?:-\d{6}){1,31})\+(\d{4})-(\d{7})-([ -~]{8})-")
TESTS = {"RWT": "Weekly test", "RMT": "Monthly test", "DMO": "Practice or demo", "NPT": "National test", "NIC": "National test", "NMN": "Network message", "TXB": "Transmitter notice", "TXF": "Transmitter notice", "TXO": "Transmitter notice", "TXP": "Transmitter notice"}
WARNINGS = {"TOR": "Tornado Warning", "SVR": "Severe Thunderstorm Warning", "FFW": "Flash Flood Warning", "FLW": "Flood Warning", "CFW": "Coastal Flood Warning", "EWW": "Extreme Wind Warning", "HUW": "Hurricane Warning", "TRW": "Tropical Storm Warning",
            "SSW": "Storm Surge Warning", "TSW": "Tsunami Warning", "WSW": "Winter Storm Warning", "BZW": "Blizzard Warning", "HWW": "High Wind Warning", "DSW": "Dust Storm Warning", "SQW": "Snow Squall Warning", "SMW": "Special Marine Warning",
            "FRW": "Fire Warning", "AVW": "Avalanche Warning", "EQW": "Earthquake Warning", "VOW": "Volcano Warning", "HMW": "Hazardous Materials Warning", "NUW": "Nuclear Power Plant Warning", "RHW": "Radiological Hazard Warning",
            "CDW": "Civil Danger Warning", "CEM": "Civil Emergency Message", "LEW": "Law Enforcement Warning", "LAE": "Local Area Emergency", "SPW": "Shelter in Place Warning", "EVI": "Evacuate Immediately", "TOE": "911 Telephone Outage",
            "CAE": "Child Abduction Emergency", "EAN": "National Emergency", "FZW": "Freeze Warning", "IFW": "Industrial Fire Warning", "BWW": "Boil Water Warning", "CHW": "Chemical Hazard Warning", "CWW": "Contaminated Water Warning",
            "DBW": "Dam Break Warning", "DEW": "Contagious Disease Warning", "FCW": "Food Contamination Warning", "IBW": "Iceberg Warning", "LSW": "Land Slide Warning", "POS": "Power Outage", "WFW": "Wild Fire Warning", "BHW": "Biological Hazard Warning"}
WATCHES = {"TOA": "Tornado Watch", "SVA": "Severe Thunderstorm Watch", "FFA": "Flash Flood Watch", "FLA": "Flood Watch", "CFA": "Coastal Flood Watch", "HUA": "Hurricane Watch", "TRA": "Tropical Storm Watch", "SSA": "Storm Surge Watch", "TSA": "Tsunami Watch",
           "WSA": "Winter Storm Watch", "HWA": "High Wind Watch", "AVA": "Avalanche Watch", "CDA": "Child Danger Watch", "DBA": "Dam Watch", "EVA": "Evacuation Watch", "WFA": "Wild Fire Watch", "HLS": "Hurricane Statement",
           "SVS": "Severe Weather Statement", "SPS": "Special Weather Statement", "FFS": "Flash Flood Statement", "FLS": "Flood Statement", "NAT": "National Audible Test", "ADR": "Administrative Message", "NSL": "National Silent Test"}
STATES = dict(zip("01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56 60 66 69 72 78".split(),
    "Alabama,Alaska,Arizona,Arkansas,California,Colorado,Connecticut,Delaware,District of Columbia,Florida,Georgia,Hawaii,Idaho,Illinois,Indiana,Iowa,Kansas,Kentucky,Louisiana,Maine,Maryland,Massachusetts,Michigan,Minnesota,Mississippi,Missouri,Montana,Nebraska,Nevada,New Hampshire,New Jersey,New Mexico,New York,North Carolina,North Dakota,Ohio,Oklahoma,Oregon,Pennsylvania,Rhode Island,South Carolina,South Dakota,Tennessee,Texas,Utah,Vermont,Virginia,Washington,West Virginia,Wisconsin,Wyoming,American Samoa,Guam,Northern Mariana Islands,Puerto Rico,Virgin Islands".split(",")))


def known(event):
    for names, level in ((TESTS, "test"), (WARNINGS, "warning"), (WATCHES, "watch")):
        if event in names:
            return names[event], level
    # An event this list does not know: its last letter says how serious it is. Never hide one.
    return {"W": "Warning", "E": "Emergency", "A": "Watch", "S": "Statement"}.get(event[2], "Alert") + f" ({event})", "watch" if event[2] in "AS" else "warning"


class Decoder:
    """Feed it sound as it comes in; it calls back with each complete line, and with each end mark."""
    def __init__(self, header, ended):
        self.header, self.ended = header, ended
        size = round(BIT)
        at = np.arange(size) / RATE
        self.size, self.tail = size, np.zeros(size - 1, np.float32)
        self.tones = [np.exp(-2j * np.pi * f * at).astype(np.complex64) for f in (6250 / 3, 1562.5)]
        self.left, self.next = np.zeros(0, np.float32), BIT
        self.bits, self.count, self.text, self.bursts, self.last, self.clock = 0, None, "", [], 0.0, 0.0
        self.done = {}

    def feed(self, pcm):
        """16-bit mono at RATE."""
        sound = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        self.clock += len(sound) / RATE
        whole = np.concatenate((self.tail, sound))
        if len(whole) < 4 * self.size:
            self.tail = whole if len(whole) else self.tail
            return
        self.tail = whole[-(self.size - 1):]
        # How much more of the "1" tone than of the "0" tone there is in the last bit's worth of sound, at every moment
        mark, space = (np.abs(self.correlate(whole, tone)) for tone in self.tones)
        level = np.concatenate((self.left, (mark - space) / (mark + space + 1)))
        at, half = self.next, BIT / 2
        while at + half + 1 < len(level):
            now = level[int(at)] > 0
            # Where the tone last changed shows whether these moments are early or late
            before = int(at - BIT)
            if before >= 0 and (level[before] > 0) != now:
                part = level[before:int(at) + 1]
                change = int(np.argmax((part > 0) == now))
                at += max(-4.0, min(4.0, (change - len(part) / 2) * .12))
            self.bit(int(now))
            at += BIT
        keep = max(0, int(at - 2 * BIT))
        self.left, self.next = level[keep:], at - keep
        if self.bursts and self.clock - self.last > 4:
            self.decide(True)

    @staticmethod
    def correlate(sound, tone):
        size = 1
        while size < len(sound) + len(tone):
            size *= 2
        found = np.fft.ifft(np.fft.fft(sound, size) * np.fft.fft(tone, size))
        return found[len(tone) - 1:len(sound)]

    def bit(self, value):
        self.bits = (self.bits >> 1 | value << 15) & 0xFFFF
        if self.count is None:
            if self.bits == 0xABAB:                       # The run-in before every burst
                self.count, self.text = 0, ""
            return
        self.count += 1
        if self.count < 8:
            return
        self.count, byte = 0, self.bits >> 8
        if byte == 0xAB and not self.text:
            return
        letter = chr(byte) if 32 <= byte < 127 else ""
        if not letter or len(self.text) >= 268 or len(self.text) < 4 and not any(w.startswith(self.text + letter) for w in ("ZCZC", "NNNN")):
            return self.burst()
        self.text += letter
        if self.text == "NNNN" or HEADER.fullmatch(self.text):
            self.burst()

    def burst(self):
        text, self.text, self.count, self.bits = self.text, "", None, 0
        if text.startswith("NNNN"):
            self.ended()
        elif len(text) > 30:
            self.bursts.append(text)
            self.last = self.clock
            self.decide(len(self.bursts) >= 3)

    def decide(self, final):
        """Two equal bursts are enough. Damaged ones are put together letter by letter from all three."""
        text = next((t for t, n in Counter(self.bursts).items() if n > 1 and HEADER.match(t)), None)
        if not text and final:
            longest = Counter(map(len, self.bursts)).most_common(1)[0][0]
            alike = [t for t in self.bursts if len(t) == longest]
            text = next((t for t in ["".join(Counter(c).most_common(1)[0][0] for c in zip(*alike))] + self.bursts if HEADER.match(t)), None)
        if text:
            line = HEADER.match(text)[0]
            self.done = {k: at for k, at in self.done.items() if self.clock - at < 30}
            if line not in self.done:                     # Not the third burst of one that was already told
                self.header(line)
            self.done[line] = self.clock
        if text or final:
            self.bursts = []


class Weather:
    """Keeps the alerts and the choices for them."""
    def __init__(self, folder):
        self.choices_path, self.alerts_path, self.lock = Path(folder) / "weather.json", Path(folder) / "alerts.json", threading.RLock()
        try:
            saved = read_json(self.choices_path, {})
            self.choices = {"watch": bool(saved.get("watch")), "frequency": saved.get("frequency") if saved.get("frequency") in CHANNELS else None, "watches": bool(saved.get("watches", True)),
                            "places": [{"code": str(p["code"]), "name": str(p["name"])} for p in saved.get("places", [])]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.choices = {"watch": False, "frequency": None, "watches": True, "places": []}
        try:
            self.alerts = [a for a in read_json(self.alerts_path, []) if isinstance(a["id"], int) and a["at"] + 0 and a["name"]]
        except (OSError, ValueError, KeyError, TypeError):
            self.alerts = []
        self.heard = None                                  # The newest header's id while its voice message runs

    def change(self, data):
        with self.lock:
            new = dict(self.choices)
            for key in ("watch", "watches"):
                if key in data:
                    if not isinstance(data[key], bool):
                        raise ValueError("Choose on or off.")
                    new[key] = data[key]
            if "frequency" in data:
                if data["frequency"] not in CHANNELS:
                    raise ValueError("Choose one of the seven weather frequencies.")
                new["frequency"] = data["frequency"]
            if "places" in data:
                if not isinstance(data["places"], list) or len(data["places"]) > 40:
                    raise ValueError("List up to 40 places.")
                new["places"] = []
                for place in data["places"]:
                    code = str(place.get("code", "")) if isinstance(place, dict) else ""
                    if not re.fullmatch(r"\d{5,6}", code):
                        raise ValueError("Each place needs its 6-digit SAME code, such as 048201.")
                    new["places"].append({"code": code.zfill(6), "name": title(place.get("name") or code, "place’s name", 40)})
            if new["watch"] and not new["frequency"]:
                raise ValueError("Find or choose your weather frequency first.")
            write_json(self.choices_path, new)
            self.choices = new

    def where(self, codes):
        names, mine = [], {p["code"][1:]: p["name"] for p in self.choices["places"]}
        for code in codes:
            name = mine.get(code[1:]) or "Everywhere" * (code[1:] == "00000") or ("All of " if code[3:] == "000" else "") + STATES.get(code[1:3], "area " + code) + ("" if code[3:] == "000" or code[1:3] not in STATES else ", area " + code)
            if name not in names:
                names.append(name)
        return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")

    def mine(self, codes):
        """Is one of these places on the list? Without a list, everywhere counts."""
        wanted = {p["code"][1:] for p in self.choices["places"]}
        return not wanted or any(c[1:] in wanted or c[1:] == "00000" or c[3:] == "000" and any(w[:2] == c[1:3] for w in wanted) or any(w[2:] == "000" and w[:2] == c[1:3] for w in wanted) for c in codes)

    def add(self, line, frequency, test=False):
        found = HEADER.match(line)
        if not found:
            return None
        event, codes, lasts = found[2], found[3][1:].split("-"), found[4]
        name, level = known(event)
        now = time.time()
        with self.lock:
            # The same alert again, from a repeat or a second transmitter
            if any(a.get("line", "")[:-9] == line[:-9] and now - a["at"] < 21600 for a in self.alerts) and not test:
                return None
            tell = test or level != "test" and (level == "warning" or self.choices["watches"]) and self.mine(codes)
            alert = {"id": max([a["id"] for a in self.alerts], default=0) + 1, "at": now, "event": event, "name": "Test of the kit’s weather alerts" if test else name, "level": "test" if test else level, "where": self.where(codes), "line": line, "tell": tell,
                     "until": now + int(lasts[:2]) * 3600 + int(lasts[2:]) * 60, "frequency": frequency, "recording": None}
            self.alerts = (self.alerts + [alert])[-60:]
            write_json(self.alerts_path, self.alerts)
            return alert

    def recorded(self, alert_id, name):
        with self.lock:
            for alert in self.alerts:
                if alert["id"] == alert_id:
                    alert["recording"] = name
            write_json(self.alerts_path, self.alerts)

    def listed(self, after=0):
        with self.lock:
            return [{k: v for k, v in a.items() if k != "line"} for a in self.alerts if a["id"] > after]
