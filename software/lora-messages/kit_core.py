"""A MeshCore radio on USB, used next to the kit's Meshtastic radio."""
import asyncio
from collections import deque
from concurrent.futures import CancelledError
from hashlib import sha256
import logging
import os
import re
import secrets
from threading import Event
import time
from urllib.parse import quote

from kit_bot import split

NUMBERED = 1 << 56             # Marks the numbers that the kit works out for MeshCore messages
LOOSE = 1 << 57                # Also marks those that are sure for a few minutes only, and only on this kit
CLOCK_OFF = 3600               # Seconds. A MeshCore radio whose clock was never set starts at the same time again after each restart, so its times repeat
BANDS, WIDTHS = ((410, 525), (863, 870), (902, 928)), (62.5, 125, 250, 500)           # MHz and kHz MeshCore can be set to
log = logging.getLogger("kit-mesh.core")
TAG = " (MeshCore)"            # Ends the name of every MeshCore channel. Meshtastic names are too short to end like this
ADVERTS = "pub:Announced" + TAG      # Where the map shows places that MeshCore users announce to everyone
PUBLIC = bytes.fromhex("8b3387e9c5cdea6ac9e5edbaa115cd72")
LONGEST = 158                  # Bytes in one message. In a channel, the radio's name takes some of them


def is_open(name, secret):
    """Anyone can work out these keys: MeshCore's Public channel, and channels whose key comes from their name."""
    return secret == PUBLIC or name.startswith("#") or any(secret == sha256(n.encode()).digest()[:16] for n in (name, "#" + name))


class Core:
    def __init__(self, radio, store, status, setting, set_setting):
        self.radio, self.store, self.status, self.setting, self.set_setting = radio, store, status, setting, set_setting
        self.wake, self.problem = Event(), ""
        self.link = self.trying = self.chosen = None
        self.fails, self.later, self.probed = {}, {}, set()
        self.stamp, self.own = 0, deque(maxlen=500)            # The fingerprints of what this kit sent, to know it when another radio repeats it
        self.loop = self.mc = None
        self.clear()
        self.on_text = lambda conv, name, text: None          # The bridge listens here
        self.on_place = lambda node, name, lat, lon: None
        self.on_heard = lambda conv, stamp, text, detail: False      # The SDR listener: True if its copy is already shown

    def clear(self):
        self.info, self.slots, self.people, self.heard, self.acks, self.late, self.fresh = {}, [], {}, {}, {}, True, set()
        self.vitals, self.unable = {}, set()                  # Battery and time since its start. What this radio cannot answer

    # Which radio ---------------------------------------------------------------
    def choose(self):
        ports, links = self.radio.ports(), self.radio.known()
        ports.pop(self.radio.flashing, None)
        self.probed &= set(ports)
        self.chosen = self.chosen if self.chosen in ports else None
        auto = self.setting("radio_auto", "1") == "1"
        ready = [k for k in ports if links.get(k, {}).get("mesh") == "meshcore" and k not in self.radio.held and (k == self.chosen or auto and links[k]["auto"])]
        ready.sort(key=lambda k: (k != self.chosen, k != self.setting("core_home"), -links[k]["last"]))
        # A new radio that Meshtastic got no answer from, or does not need: ask once whether it is a MeshCore one.
        if auto and self.setting("radio_new", "1") == "1":
            ready += [k for k in ports if k not in links and (k in self.radio.passed or self.radio.link) and k not in self.radio.held and k not in self.probed]
        now = time.monotonic()
        return next(((k, ports[k]) for k in ready if self.later.get(k, 0) <= now), (None, ""))

    def leave(self, key, port):
        return self.radio.stopping or key == self.radio.flashing or key in self.radio.held or not os.path.exists(port) or self.chosen not in (None, key)

    def run(self):
        while not self.radio.stopping:
            self.wake.clear()
            try:
                key, port = self.choose()
                if key and self.radio.lend(key):
                    try:
                        asyncio.run(self.session(key, port))
                    except Exception as error:
                        log.warning("MeshCore radio unavailable: %s: %s", type(error).__name__, error)
                        self.fails[key] = self.fails.get(key, 0) + 1
                        self.later[key] = time.monotonic() + min(120, 5 * 2 ** self.fails[key])
                        self.problem = "Not answering"
                        if self.fails[key] >= 3 and key == self.chosen:
                            self.chosen = None
                    finally:
                        self.probed.add(key)
                        self.link = self.trying = self.mc = self.loop = None
                        self.clear()
                        self.radio.lent = None
                        self.radio.wake.set()
            except Exception:
                log.exception("MeshCore connection loop")
            self.wake.wait(3)

    async def session(self, key, port):
        from meshcore import EventType, MeshCore
        from meshcore.serial_cx import SerialConnection
        self.trying, self.types, self.busy, self.mail, self.gone = key, EventType, asyncio.Lock(), asyncio.Event(), False
        mc = MeshCore(SerialConnection(port, 115200))
        try:
            if await asyncio.wait_for(mc.connect(), 20) is None:
                raise OSError("no answer")
            self.mc = mc
            await self.start(mc)
            if self.leave(key, port):
                return
            self.link, self.trying, self.loop, self.problem = key, None, asyncio.get_running_loop(), ""
            self.fails[key], self.later[key] = 0, 0
            if not self.setting("core_home"):
                self.set_setting("core_home", key)
            self.radio.update(key, name=self.info["name"][:40], node="core:" + self.info["public_key"][:12], mesh="meshcore", last=time.time(), broken=False)
            log.info("MeshCore radio connected")
            polled, silent, refreshed = 0, 0, time.monotonic()
            measured = refreshed - 115
            while not self.leave(key, port) and not self.gone:
                if self.mail.is_set() or time.monotonic() - polled > 30:
                    self.mail.clear()
                    silent = 0 if await self.collect() else silent + 1
                    if self.late:
                        await asyncio.sleep(.5)               # Lets the old messages arrive first
                    polled, self.late = time.monotonic(), False
                    if silent >= 3:
                        raise OSError("stopped answering")
                if time.monotonic() - measured > 120:
                    await self.measure()
                    measured = time.monotonic()
                if self.fresh and time.monotonic() - refreshed > 5:
                    refreshed = time.monotonic()
                    await self.contacts()
                try:
                    await asyncio.wait_for(self.mail.wait(), 1)
                except asyncio.TimeoutError:
                    pass
            log.info("MeshCore connection ended")
        finally:
            self.link = None
            try:
                await asyncio.wait_for(mc.disconnect(), 6)
            except Exception as error:
                log.info("Close: %s", error)

    async def ask(self, command, *values):
        """Send one command at a time, because MeshCore's answers do not say what they belong to."""
        async with self.busy:
            answer = await asyncio.wait_for(getattr(self.mc.commands, command)(*values), 15)
        if answer is None or answer.type == self.types.ERROR:
            raise OSError(f"{command} was refused")
        return answer

    async def measure(self):
        """For Kit health. Older firmware knows only the battery, or nothing."""
        for command, read in (("get_stats_core", lambda p: {"volts": p["battery_mv"] / 1000, "uptime": p["uptime_secs"]}), ("get_bat", lambda p: {"volts": p["level"] / 1000})):
            if command in self.unable:
                continue
            try:
                self.vitals = read((await self.ask(command)).payload)
                return
            except (OSError, KeyError, TypeError, asyncio.TimeoutError):
                self.unable.add(command)

    def health(self):
        if not self.link:
            return None
        volts = self.vitals.get("volts")
        return {"net": "core", "name": self.info.get("name") or "MeshCore radio", "via": "usb", "battery": None, "powered": False, "volts": round(volts, 2) if volts else None,
                "uptime": self.vitals.get("uptime"), "busy": None, "sending": None, "heard": max(self.heard.values(), default=None)}

    async def start(self, mc):
        T = self.types

        async def lost(event):
            self.gone = True
            self.mail.set()

        async def waiting(event):
            self.mail.set()

        async def advert(event):
            self.heard[event.payload["public_key"]] = time.time()
            self.fresh.add(event.payload["public_key"])
        mc.subscribe(T.DISCONNECTED, lost)
        mc.subscribe(T.MESSAGES_WAITING, waiting)
        mc.subscribe(T.ADVERTISEMENT, advert)
        mc.subscribe(T.NEW_CONTACT, advert)
        mc.subscribe(T.CHANNEL_MSG_RECV, self.channel_text)
        mc.subscribe(T.CONTACT_MSG_RECV, self.direct_text)
        mc.subscribe(T.ACK, self.acknowledged)
        self.info = dict((await self.ask("send_appstart")).payload)
        self.count = (await self.ask("send_device_query")).payload.get("max_channels", 8)
        if time.time() > 1.7e9:
            try:
                await self.ask("set_time", int(time.time()))
            except OSError:                    # Refused when its own clock is ahead
                pass
        await self.read_channels()
        await self.contacts()

    async def read_channels(self):
        found, names = [], set()
        for index in range(self.count):
            slot = (await self.ask("get_channel", index)).payload
            name, secret = slot["channel_name"].strip(), bytes(slot["channel_secret"])
            if not name or not any(secret):
                continue
            shown = name if name not in names else f"{name[:26]} {index}"
            names.add(shown)
            public = is_open(name, secret)
            found.append({"index": index, "name": shown + TAG, "plain": name, "secret": secret, "public": public,
                          "conv": ("pub:" if public else "prv:") + shown + TAG})
        self.slots = sorted(found, key=lambda c: c["public"])

    async def contacts(self):
        fresh, self.fresh = self.fresh, set()
        self.people = dict((await self.ask("get_contacts")).payload)
        for key in fresh:                      # Only places announced now. Older ones may be out of date
            person = self.people.get(key)
            if person and person["type"] == 1 and (person["adv_lat"] or person["adv_lon"]) and abs(person["adv_lat"]) <= 90 and abs(person["adv_lon"]) <= 180:
                self.on_place("core:" + key[:12], person["adv_name"] or key[:12], person["adv_lat"], person["adv_lon"])

    async def collect(self):
        """Fetch waiting messages. They arrive as events. Returns False if the radio did not answer."""
        for _ in range(300):
            try:
                if (await self.ask("get_msg")).type == self.types.NO_MORE_MSGS:
                    return True
            except (OSError, asyncio.TimeoutError):
                return False
        return True

    # Receiving -------------------------------------------------------------------
    async def channel_text(self, event):
        try:
            slot = next((c for c in self.slots if c["index"] == event.payload["channel_idx"]), None)
            if slot is None or event.payload.get("txt_type"):
                return
            name, found, body = event.payload["text"].partition(": ")      # The sender's radio writes its name first
            if not found:
                name, body = "Unknown", event.payload["text"]
            await self.deliver(slot["conv"], self.id_of(name), name, body, event.payload, False)
        except Exception:
            log.exception("Could not store a MeshCore message")

    async def direct_text(self, event):
        try:
            if event.payload.get("txt_type") not in (0, None):
                return
            node = "core:" + event.payload["pubkey_prefix"]
            await self.deliver("dm:" + node, node, self.node_name(node), event.payload["text"], event.payload, True)
        except Exception:
            log.exception("Could not store a MeshCore message")

    async def deliver(self, conv, node, name, body, payload, direct):
        name, body = (re.sub(r"[\x00-\x1f]+", " ", name).strip() or "Unknown")[:40], body.strip("\0 \n")[:500]
        if not body:
            return
        detail = []
        if payload.get("path_len", -1) >= 0:
            hops = payload["path_len"]
            detail.append("direct" if hops == 0 else f"{hops} hop" + ("s" if hops > 1 else ""))
        if payload.get("SNR") is not None:
            detail.append(f"SNR {payload['SNR']:.1f} dB")
        signal = ", ".join(detail)
        if direct:
            detail.append("encrypted")
        late = self.late
        await asyncio.get_running_loop().run_in_executor(None, self.keep, conv, node, name, body, " · ".join(detail), signal, direct, late,
                                                           None if direct else (payload.get("sender_timestamp", 0), payload["text"]))

    @staticmethod
    def number(conv, stamp, text):
        """MeshCore messages have no number of their own, and name their sender without proof. The time, the name and the text that the sender's radio
        wrote make a fingerprint that every kit finds. Too large to be a Meshtastic packet number, so the two never mix."""
        return int.from_bytes(sha256(f"{conv}\n{stamp}\n".encode() + text.strip("\0 \n").encode()).digest()[:7], "big") | NUMBERED | (LOOSE if abs(time.time() - stamp) > CLOCK_OFF else 0)

    def keep(self, conv, node, name, body, detail, signal, direct, late, heard=None):
        if not heard or not self.on_heard(conv, *heard, detail):
            if not self.store(conv, False, node, name, body, self.number(conv, *heard) if heard else None, "received", detail):
                return                                               # The radio handed it over twice
            self.radio.alerts.message(conv, name, body)
            self.radio.push.message(conv, name, body)
        if late or not self.is_home():
            return
        if not self.radio.bot.offer(conv, node, body, signal, direct) and not direct:
            self.on_text(conv, name, body)

    async def acknowledged(self, event):
        message = self.acks.pop(event.payload.get("code"), None)
        if message:
            self.status(message, "delivered")

    # What the pages show -----------------------------------------------------------
    def id_of(self, name):
        """A channel message names its sender but does not prove who it is."""
        match = [k for k, p in list(self.people.items()) if p["adv_name"] == name]
        return "core:" + match[0][:12] if len(match) == 1 else "core:~" + name[:40]

    def node_name(self, node):
        return next((p["adv_name"] for k, p in list(self.people.items()) if "core:" + k[:12] == node and p["adv_name"]), node[5:].lstrip("~"))

    def channels(self):
        if not self.link:
            return []
        return [{**{k: c[k] for k in ("index", "name", "public", "conv")}, "net": "core", "max": self.limit(c["conv"])} for c in self.slots]

    def nodes(self):
        found, now = [], time.time()
        for key, person in list(self.people.items()) if self.link else []:
            heard = self.heard.get(key) or (person["last_advert"] if now - 30 * 86400 < person["last_advert"] <= now else None)
            found.append({"id": "core:" + key[:12], "name": person["adv_name"] or key[:12], "short": "", "snr": None, "heard": heard, "battery": None,
                          "hops": person["out_path_len"] if person["out_path_len"] >= 0 else None, "secure": person["type"] == 1, "net": "core"})
        return sorted(found, key=lambda n: n["heard"] or 0, reverse=True)[:100]

    def is_home(self):
        return bool(self.link) and self.setting("core_home") == self.link

    def limit(self, conv):
        return LONGEST if conv.startswith("dm:") else LONGEST - len(self.info.get("name", "").encode()) - 2

    def summary(self):
        links = self.radio.known()
        return {"connected": bool(self.link), "name": self.info.get("name") if self.link else None, "id": self.link, "home": self.is_home(),
                "home_name": links.get(self.setting("core_home"), {}).get("name", ""), "mhz": self.info.get("radio_freq") if self.link else None,
                "tune": [self.info.get(k) for k in ("radio_freq", "radio_bw", "radio_sf", "radio_cr")] if self.link else None,
                "known": bool(self.setting("core_home")), "problem": self.problem}

    # Sending -------------------------------------------------------------------------
    def call(self, work, seconds=40):
        """Run something on the radio's own thread."""
        loop = self.loop
        if not self.link or loop is None:
            work.close()
            raise ValueError("The MeshCore radio is not connected.")
        future = asyncio.run_coroutine_threadsafe(work, loop)
        try:
            return future.result(seconds)
        except (OSError, TimeoutError, CancelledError, asyncio.CancelledError) as error:
            future.cancel()
            log.warning("MeshCore command failed: %s: %s", type(error).__name__, error)
            raise ValueError("The MeshCore radio did not accept that. Check its connection.") from None

    def send(self, conv, text, source="kit"):
        size, first = self.limit(conv), None
        pieces = [text] if len(text.encode()) <= size else split(text, size)
        if len(pieces) > 4:
            raise ValueError("That message is too long.")
        for piece in pieces:
            sent = self.call(self.transmit(conv, piece, source))
            first = first or sent
        return first

    async def transmit(self, conv, text, source):
        if conv.startswith("dm:"):
            person = next((k for k, p in self.people.items() if "dm:core:" + k[:12] == conv and p["type"] == 1), None)
            if person is None:
                raise ValueError("The kit has not heard that radio announce itself yet, so it cannot send a private message.")
            answer = (await self.ask("send_msg", person, text)).payload
            message = self.store(conv, True, source, "Survival Kit", text, None, "sending")
            code = answer["expected_ack"].hex()
            self.acks[code] = message
            asyncio.get_running_loop().call_later(max(15, answer["suggested_timeout"] / 800), self.expired, code)
            return message
        slot = next((c for c in self.slots if c["conv"] == conv), None)
        if slot is None:
            raise ValueError("That channel is no longer on the radio.")
        self.stamp = max(int(time.time()), self.stamp + 1)           # Never the same twice: the mesh drops a message that equals the last one
        number = self.number(conv, self.stamp, f"{self.info.get('name', '')}: {text}")
        self.own.append(number)
        await self.ask("send_chan_msg", slot["index"], text, self.stamp)
        return self.store(conv, True, source, "Survival Kit", text, number, "sent")

    def expired(self, code):
        message = self.acks.pop(code, None)
        if message:
            self.status(message, "unconfirmed")

    # Operator's choices ------------------------------------------------------------------
    def connect_to(self, key):
        self.radio.held.discard(key)
        self.chosen, self.fails[key], self.later[key] = key, 0, 0
        self.wake.set()

    def make_home(self, key):
        if not self.link or key != self.link:
            raise ValueError("The connected radio changed. Check the page and try again.")
        self.set_setting("core_home", key)

    def rename(self, name):
        name = " ".join(name.split())
        if not name or len(name.encode()) > 23 or not name.isprintable() or ":" in name:
            raise ValueError("Use a name of 1 to 23 plain characters, without a colon. Accents and emoji take more room.")

        async def work():
            await self.ask("set_name", name)
            self.info["name"] = name
        self.call(work())
        self.radio.update(self.link, name=name)

    def tune(self, mhz, khz, spread, rate):
        """Another frequency or speed. Only radios with exactly the same settings can hear it."""
        try:
            mhz, khz = float(mhz), float(khz)
        except (TypeError, ValueError):
            raise ValueError("Enter the frequency as a number, such as 910.525.") from None
        if not any(low <= mhz <= high for low, high in BANDS):
            raise ValueError("Enter a frequency in a LoRa band, such as 902 to 928 MHz in the Americas or 863 to 870 MHz in Europe.")
        if khz not in WIDTHS or type(spread) is not int or not 7 <= spread <= 12 or type(rate) is not int or not 5 <= rate <= 8:
            raise ValueError("Choose one of the listed values.")

        async def work():
            await self.ask("set_radio", mhz, khz, spread, rate)
            self.info.update(radio_freq=mhz, radio_bw=khz, radio_sf=spread, radio_cr=rate)
        self.call(work())

    def announce(self):
        """Tell others who this radio is. MeshCore needs this before anyone can send it a private message."""
        self.call(self.ask("send_advert", True))

    def add_channel(self, name):
        """A new private channel. Returns its conversation."""
        if any(c["plain"].casefold() == name.casefold() for c in self.slots):
            raise ValueError("The MeshCore radio already has a channel with that name.")

        async def work():
            taken = {c["index"] for c in self.slots}
            index = next((i for i in range(self.count) if i not in taken), None)
            if index is None:
                raise ValueError("The MeshCore radio has no room for another channel.")
            await self.ask("set_channel", index, name, secrets.token_bytes(16))
            await self.read_channels()
            made = next((c for c in self.slots if c["index"] == index), None)
            if made is None:
                raise OSError("the channel was not kept")
            return made["conv"]
        return self.call(work())

    def share_link(self, conv):
        slot = next((c for c in self.slots if c["conv"] == conv), None) if self.link else None
        if slot is None:
            raise ValueError("Connect the radio and choose one of its channels.")
        return f"meshcore://channel/add?name={quote(slot['plain'])}&secret={slot['secret'].hex()}"
