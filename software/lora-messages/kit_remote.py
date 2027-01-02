"""Managing other Meshtastic radios over LoRa. Only radios that were told to allow it, by cable, listen to the kit.

A radio obeys whoever holds the private half of one of its admin keys. The kit's key is the one of its own radio.
Everyday changes are read back to prove them. RISKY ones can cut the radio off, and Meshtastic has no automatic undo, so they need the
radio's name typed in, and nothing is sent unless the radio answers first. The old LoRa settings are kept, to find the radio again."""
from base64 import b64decode, b64encode
import json
import logging
from threading import Condition, Lock, Thread
import time

from meshtastic.protobuf import admin_pb2, channel_pb2, config_pb2, portnums_pb2
from pubsub import pub

from kit_flash import REGIONS
from kit_setup import EVERY, GPS, JOBS, NARROW, PRESETS, SPEEDS, WIDE, card, keys_on, put_key, write

log = logging.getLogger("kit-mesh.remote")
ROLES = ("CLIENT", "CLIENT_BASE", "CLIENT_MUTE", "TRACKER", "ROUTER", "ROUTER_LATE")      # Not those that sleep, hide, or post the place publicly
WAIT, TRIES = 45, 2      # Seconds for one answer over several hops, and how often to ask
RESTART = 25             # A radio restarts to use new settings
RISKY = ("lora", "add", "drop", "retire", "erase")
FRESH = 100              # Seconds to keep using the pass from an answer. Radios take one for up to 5 minutes
AREAS = config_pb2.Config.LoRaConfig.RegionCode
PART = channel_pb2.Channel.Role
CONFIG = admin_pb2.AdminMessage.ConfigType
REFUSED = {
    "ADMIN_PUBLIC_KEY_UNAUTHORIZED": "It no longer allows this kit to manage it. Plug it into the kit to allow that again.",
    "NOT_AUTHORIZED": "It no longer allows this kit to manage it. Plug it into the kit to allow that again.",
    "ADMIN_BAD_SESSION_KEY": "It did not accept the request in time. Try again.",
    "NO_CHANNEL": "It could not read the request. Its keys may have changed. Plug it into the kit to allow this again.",
    "PKI_FAILED": "The encryption keys do not match. Plug it into the kit to allow this again.",
    "PKI_UNKNOWN_PUBKEY": "The encryption keys do not match. Plug it into the kit to allow this again.",
    "PKI_SEND_FAIL_PUBLIC_KEY": "The encryption keys do not match. Plug it into the kit to allow this again.",
    "DUTY_CYCLE_LIMIT": "The kit’s radio has used its allowed airtime. Try again later.",
    "RATE_LIMIT_EXCEEDED": "It is getting too many requests. Try again later.",
}


class Silent(ValueError):
    """No answer, so nobody knows whether the radio did it."""


class Remote:
    def __init__(self, radio, setup, setting, set_setting):
        self.radio, self.setup, self.setting, self.set_setting = radio, setup, setting, set_setting
        self.lock, self.job = Lock(), None
        self.proof = None                        # Whether the radio on the cable kept the last change
        self.heard, self.waiting = Condition(), None
        self.path = {}                           # How each radio's last answer got here
        self.retired = lambda radio_id: None     # It is no longer on the kit's network
        pub.subscribe(self.on_answer, "meshtastic.receive.admin")
        pub.subscribe(self.on_answer, "meshtastic.receive.routing")

    # The list -------------------------------------------------------------------
    def known(self):
        return json.loads(self.setting("remote_radios", "{}") or "{}")

    def keep(self, radio_id, **values):
        with self.lock:
            known = self.known()
            known[radio_id] = {**known.get(radio_id, {}), **values}
            self.set_setting("remote_radios", json.dumps(known))

    def forget(self, radio_id):
        with self.lock:
            known = self.known()
            if known.pop(radio_id, None) is None:
                raise ValueError("That radio is not in the list.")
            self.set_setting("remote_radios", json.dumps(known))

    def my_key(self):
        """The key of the kit's own radio, which is what other radios have to allow."""
        return b64decode((self.setup.me() or {}).get("key", ""))

    def remember(self, iface):
        """A radio that allows the kit, seen on a cable, so its own key is certain."""
        user = (iface.getMyNodeInfo() or {}).get("user", {})
        person = card(iface.myInfo.my_node_num, user)
        person["key"] = b64encode(bytes(iface.localNode.localConfig.security.public_key)).decode()
        self.setup.wait_for(people=[person])
        self.keep(person["id"], name=person["long"][:40] or person["id"], key=person["key"], admin=b64encode(self.my_key()).decode(), added=time.time(), moved=None, erased=None)

    # The radio on the cable -------------------------------------------------------
    def cabled(self, radio_id):
        node = self.setup.node(radio_id)
        if self.radio.is_home():
            raise ValueError("This is the kit’s own radio. Change it under Settings of the connected radio.")
        if not (self.radio.link or "").startswith("usb:"):
            raise ValueError("Plug this radio into the kit by USB. Only someone who holds the radio should decide this.")
        return node

    def pending(self):
        return json.loads(self.setting("remote_pending", "{}") or "{}")

    def expect(self, radio_id, value):
        """What a radio should say once it has restarted. None: nothing any more."""
        with self.lock:
            waiting = self.pending()
            waiting.pop(radio_id, None)
            if value:
                waiting[radio_id] = value
            self.set_setting("remote_pending", json.dumps(waiting))

    def tell_proof(self, radio_id, state, note):
        self.proof = {"id": radio_id, "state": state, "note": note, "at": time.time()}
        log.info("Managing %s by radio: %s", radio_id, note)

    def promise(self, radio_id, want, tries=1, off=False):
        """A change was sent. Only what the radio says after a restart counts."""
        name = self.radio.summary()["name"] or radio_id
        self.expect(radio_id, {"want": want, "tries": tries, "off": off, "name": name})
        self.tell_proof(radio_id, "working", f"{name} is restarting, so the kit can check that it kept the change. Keep it plugged in for about half a minute.")
        self.radio.restart()

    def put(self, node):
        key = self.my_key()

        def work():
            new = put_key(node, key)
            if new:
                write(node, configs=["security"], person=self.setup.me())
            return new
        return self.setup.change(node, work)

    def allow(self, radio_id):
        with self.radio.lock:
            new = self.put(self.cabled(radio_id))
            if new:
                self.promise(radio_id, True)
            elif radio_id not in self.pending():
                self.remember(self.radio.iface)
            return new

    def disallow(self, radio_id):
        """Takes the kit's key off the radio, and the key of a radio the kit used before."""
        with self.radio.lock:
            node = self.cabled(radio_id)
            ours = {self.my_key(), b64decode(self.known().get(radio_id, {}).get("admin", ""))}

            def work():
                have = keys_on(node)
                left = [k for k in have if k not in ours]
                if left == have:
                    return False
                security = node.localConfig.security
                if len(security.private_key) != 32:
                    raise ValueError("The kit could not read this radio’s keys. Connect it again.")
                del security.admin_key[:]
                security.admin_key.extend(left)
                write(node, configs=["security"])
                return True
            restart = self.setup.change(node, work)
            if restart:
                self.promise(radio_id, False)
        if radio_id in self.known():
            self.forget(radio_id)
        return restart

    def settle(self):
        """Another radio was connected: what it says itself is what counts."""
        with self.radio.lock:
            iface = self.radio.iface
            if not iface or self.radio.is_home() or not iface.localNode.channels:
                return
            me, allowed, usb = self.radio.my_id(), self.my_key() in keys_on(iface.localNode), (self.radio.link or "").startswith("usb:")
            name, asked, was = self.radio.summary()["name"] or me, self.pending().get(me) if usb else None, me in self.known()
            if allowed and usb:
                self.remember(iface)
            elif not allowed and was:
                self.forget(me)
            if not asked:
                if was and not allowed:
                    self.tell_proof(me, "failed", f"{name} says it does not let the kit manage it, so it is off the list. To allow it again, plug it in by USB and select “Let the kit manage it”.")
                return
            if asked["want"] and not allowed and asked["tries"] < 2:
                log.warning("%s did not keep the kit's key. Trying once more", me)
                try:
                    self.put(iface.localNode)
                    return self.promise(me, True, asked["tries"] + 1)
                except Exception as error:
                    log.warning("The second try failed: %s", error)
            self.expect(me, None)
            left = asked["off"] and self.mine(iface.localNode.channels)
            if asked["want"]:
                self.tell_proof(me, *(("done", f"{name} kept the change and lets the kit manage it. Connect the kit’s own radio again to use that.") if allowed else
                                      ("failed", f"{name} did not keep the kit’s key, so the kit cannot manage it. Unplug it, restart it with its own button, and try again. If that fails too, its firmware may be damaged.")))
            elif allowed or left:
                self.tell_proof(me, "failed", f"{name} did not keep the change. It still " + " and ".join([*(["lets the kit manage it"] if allowed else []), *(["has " + ", ".join(c.settings.name for c in left)] if left else [])]) + ". Try again.")
            else:
                self.tell_proof(me, "done", f"{name} kept the change. " + ("It is off the kit’s network." if asked["off"] else "The kit can no longer manage it."))

    # Asking over the air ------------------------------------------------------------
    def on_answer(self, packet, interface):
        """Takes only what the radio itself encrypted for the kit. Anyone can pretend to be another radio without that."""
        try:
            decoded = packet["decoded"]
            with self.heard:
                wait = self.waiting
                if not wait or interface is not wait["iface"] or decoded.get("requestId") != wait["id"] or wait["answer"] or wait["error"]:
                    return
                if "routing" in decoded:
                    reason = decoded["routing"].get("errorReason", "NONE")
                    if packet["from"] not in (wait["num"], interface.myInfo.my_node_num):
                        return
                    if reason != "NONE":
                        wait["error"] = reason
                    elif packet["from"] == wait["num"]:
                        wait["got"] = True
                elif "admin" in decoded:
                    raw = packet["raw"]
                    if packet["from"] != wait["num"] or not raw.pki_encrypted or bytes(raw.public_key) != wait["key"]:
                        log.warning("Ignored an admin answer that was not from the radio")
                        return
                    wait["answer"] = decoded["admin"]["raw"]
                    first = getattr(raw, "hop_start", 0)         # Old firmware does not say
                    self.path[f"!{wait['num']:08x}"] = {"hops": max(0, first - raw.hop_limit) if first else None, "snr": getattr(raw, "rx_snr", None)}
                self.heard.notify_all()
        except Exception:
            log.exception("Could not read an admin answer")

    def talk(self, radio_id, message, answer):
        """Send one message. answer: wait for the radio's reply, else only for its receipt."""
        entry = self.known().get(radio_id)
        if not entry:
            raise ValueError("That radio is not in the list any more.")
        with self.radio.lock:
            if not self.radio.iface or not self.radio.is_home():
                raise ValueError("The kit’s own radio is not connected.")
            iface, key = self.radio.iface, b64decode(entry["key"])
            with self.heard:                         # Held while sending, so an early answer waits
                packet = iface.sendData(message, destinationId=radio_id, portNum=portnums_pb2.PortNum.ADMIN_APP, wantAck=True, wantResponse=answer,
                                        pkiEncrypted=True, publicKey=key)
                wait = self.waiting = {"iface": iface, "id": packet.id, "num": int(radio_id[1:], 16), "key": key, "answer": None, "error": "", "got": False}
        end = time.monotonic() + WAIT
        with self.heard:
            while not (wait["answer"] or wait["error"] or wait["got"] and not answer) and time.monotonic() < end:
                self.heard.wait(1)
            self.waiting = None
        if wait["error"] and wait["error"] not in ("MAX_RETRANSMIT", "TIMEOUT", "NO_RESPONSE"):
            raise ValueError(REFUSED.get(wait["error"], "It refused: " + wait["error"].replace("_", " ").lower() + "."))
        if not (wait["answer"] or wait["got"] and not answer):
            raise Silent("It did not answer. It may be off, out of range, or busy.")
        return wait["answer"]

    def ask(self, radio_id, tries=TRIES, **question):
        for left in reversed(range(tries)):
            try:
                return self.talk(radio_id, admin_pb2.AdminMessage(**question), True)
            except Silent:
                if not left:
                    raise

    def tell(self, radio_id, answer, **order):
        """An order carries the pass from the radio's last answer, so it cannot be replayed later. Sent once: only reading it back proves it."""
        try:
            self.talk(radio_id, admin_pb2.AdminMessage(session_passkey=answer.session_passkey, **order), False)
            return True
        except Silent:
            return False

    def read_place(self, radio_id, tries=TRIES):
        answer = self.ask(radio_id, tries, get_config_request=CONFIG.POSITION_CONFIG)
        return answer, answer.get_config_response.position

    def read_device(self, radio_id, tries=TRIES):
        answer = self.ask(radio_id, tries, get_config_request=CONFIG.DEVICE_CONFIG)
        return answer, answer.get_config_response.device

    def read_lora(self, radio_id, tries=TRIES):
        answer = self.ask(radio_id, tries, get_config_request=CONFIG.LORA_CONFIG)
        return answer, answer.get_config_response.lora

    def read_owner(self, radio_id, tries=TRIES):
        answer = self.ask(radio_id, tries, get_owner_request=True)
        return answer, answer.get_owner_response

    @staticmethod
    def place_view(place):
        return {"gps": place.gps_mode == GPS.ENABLED, "missing": place.gps_mode == GPS.NOT_PRESENT, "every": place.position_broadcast_secs or 900, "smart": place.position_broadcast_smart_enabled}

    @staticmethod
    def lora_view(lora):
        return {"preset": SPEEDS.Name(lora.modem_preset) if lora.use_preset and lora.modem_preset in SPEEDS.values() else "CUSTOM",
                "region": AREAS.Name(lora.region) if lora.region in AREAS.values() else str(lora.region)}

    @staticmethod
    def role_name(number):
        return JOBS.Name(number) if number in JOBS.values() else str(number)

    # What an admin can do ---------------------------------------------------------
    def check(self, radio_id):
        self.step("Asking for its version and role")
        about = self.ask(radio_id, get_device_metadata_request=True).get_device_metadata_response
        self.step("Asking for its location settings")
        _, place = self.read_place(radio_id)
        self.step("Asking for its LoRa settings")
        _, lora = self.read_lora(radio_id)
        self.keep(radio_id, moved=None, erased=None, info={**self.lora_view(lora), "version": about.firmware_version[:30], "role": self.role_name(about.role), **self.place_view(place)}, checked=time.time())
        return "It answered. What it reported is below."

    def restart(self, radio_id):
        self.step("Asking it to restart")
        answer = self.ask(radio_id, get_owner_request=True)
        self.talk(radio_id, admin_pb2.AdminMessage(session_passkey=answer.session_passkey, reboot_seconds=5), False)
        return "It got the message and is restarting. That takes about half a minute."

    def save(self, radio_id, wanted):
        """Each group: read what the radio has, change only what was asked, send it, then read it back."""
        done, parts = [], []
        if "name" in wanted:
            parts.append(("name", self.read_owner, lambda o: setattr(o, "long_name", wanted["name"]), lambda o: o.long_name == wanted["name"], "set_owner", 4))
        if "role" in wanted:
            number = JOBS.Value(wanted["role"])
            parts.append(("role", self.read_device, lambda d: setattr(d, "role", number), lambda d: d.role == number, "device", RESTART))
        spot = {k: wanted[k] for k in ("gps", "every", "smart") if k in wanted}
        if spot:
            def edit(place):
                if "gps" in spot:
                    place.gps_mode = GPS.ENABLED if spot["gps"] else GPS.DISABLED
                place.position_broadcast_secs, place.position_broadcast_smart_enabled = spot.get("every", place.position_broadcast_secs), spot.get("smart", place.position_broadcast_smart_enabled)
            parts.append(("location settings", self.read_place, edit, lambda p: all(self.place_view(p)[k] == v for k, v in spot.items()), "position", RESTART))
        for title, read, edit, right, kind, pause in parts:
            so_far = (" Already changed: " + ", ".join(done) + ".") if done else ""
            try:
                self.step(f"Reading its {title}")
                answer, now = read(radio_id)
                if not right(now):
                    edit(now)
                    self.step(f"Changing its {title}")
                    self.tell(radio_id, answer, **({"set_owner": now} if kind == "set_owner" else {"set_config": config_pb2.Config(**{kind: now})}))
                    self.step("Waiting, then checking that it kept the change")
                    time.sleep(pause)
                    try:
                        _, now = read(radio_id, 3)
                    except Silent:
                        raise ValueError(f"The new {title} was sent, but the radio did not confirm it. Select Check in a few minutes to see.") from None
                    if not right(now):
                        raise ValueError(f"The radio kept its old {title}.")
            except ValueError as error:
                raise type(error)(str(error) + so_far) from None
            done.append(title)
            info = self.known().get(radio_id, {}).get("info", {})
            self.keep(radio_id, **({"name": wanted["name"]} if title == "name" else {"info": {**info, **({"role": wanted["role"]} if title == "role" else self.place_view(now))}}))
        return "Done. The radio confirmed its new " + " and ".join([", ".join(done[:-1]), done[-1]] if len(done) > 1 else done) + "."

    # What can cut it off ------------------------------------------------------------
    def change_lora(self, radio_id, region, preset):
        self.step("Making sure it answers")
        answer, lora = self.read_lora(radio_id)
        was = self.lora_view(lora)
        if was == {"region": region, "preset": preset}:
            raise ValueError("It already uses these settings. Nothing was sent.")
        self.keep(radio_id, before={**was, "at": time.time()})       # Where to look for it if this goes wrong
        lora.region = AREAS.Value(region)
        if preset != was["preset"]:                                   # The frequency then follows from the speed, as on every other radio
            lora.use_preset, lora.modem_preset, lora.channel_num = True, SPEEDS.Value(preset), 0
        self.step("Sending the new LoRa settings")
        sure = self.tell(radio_id, answer, set_config=config_pb2.Config(lora=lora))
        self.keep(radio_id, moved={"region": region, "preset": preset, "sure": sure, "at": time.time()})
        if sure:
            return "It got the new LoRa settings and is restarting with them. The kit cannot hear it until the kit’s own radio uses the same ones."
        raise ValueError("The new LoRa settings were sent, but the radio did not confirm them. It is now either on the old settings or on the new ones. Select Check in a minute: if it answers, it kept the old ones.")

    def read_channels(self, radio_id):
        """Every channel, with its key. Only for this module: the page gets the names."""
        found, answer = [], None
        for index in range(8):
            self.step(f"Reading its channels, {index + 1} of 8")
            answer = self.ask(radio_id, get_channel_request=index + 1)
            got = answer.get_channel_response
            if got.index != index:
                raise ValueError("It sent a different channel than the kit asked for. Try again.")
            found.append(got)
        self.keep_channels(radio_id, found)
        return found, answer, time.monotonic()

    def keep_channels(self, radio_id, found):
        ours = {(c["name"], c["psk"]) for c in self.setup.saved()}
        self.keep(radio_id, channels=[{"index": c.index, "name": c.settings.name or ("The public channel" if len(c.settings.psk) < 2 else "Unnamed channel"), "main": c.role == PART.PRIMARY,
                                       "kit": (c.settings.name, b64encode(c.settings.psk).decode()) in ours} for c in found if c.role != PART.DISABLED], channels_at=time.time())

    def look(self, radio_id):
        self.read_channels(radio_id)
        return "It answered. Its channels are below."

    def put_channels(self, radio_id, found, new, answer, at):
        """Write the channels that differ, one at a time, and read each one back. The main channel is never touched: it can decide the frequency."""
        for old, want in zip(found, new):
            if want.SerializeToString() == old.SerializeToString() or want.role == old.role == PART.DISABLED:
                continue
            assert want.index and old.role != PART.PRIMARY and want.role != PART.PRIMARY
            for attempt in range(2):
                self.step(f"Changing channel {want.index + 1}")
                if time.monotonic() - at > FRESH:
                    answer, at = self.ask(radio_id, get_channel_request=want.index + 1), time.monotonic()
                self.tell(radio_id, answer, set_channel=want)
                answer, at = self.ask(radio_id, 3, get_channel_request=want.index + 1), time.monotonic()
                now = answer.get_channel_response
                if want.role == now.role == PART.DISABLED or (now.role, now.settings.name, now.settings.psk) == (want.role, want.settings.name, want.settings.psk):
                    break
            else:
                raise ValueError("The radio did not keep the change. Read its channels again to see what it has now.")

    def add_channel(self, radio_id, name):
        self.step("Making sure it answers")
        found, answer, at = self.read_channels(radio_id)
        wanted = next((c for c in self.setup.saved() if c["name"] == name), None)
        if wanted is None:
            raise ValueError("That channel is not one of the kit’s private channels any more. Nothing was sent.")
        key, used = b64decode(wanted["psk"]), [c for c in found if c.role != PART.DISABLED]
        if any((c.settings.name, bytes(c.settings.psk)) == (name, key) for c in used):
            raise ValueError("It already has that channel. Nothing was sent.")
        if any(c.settings.name == name for c in used):
            raise ValueError("It has a different channel with that name. Nothing was sent.")
        free = next((c.index for c in found if c.index and c.role == PART.DISABLED), None)
        if free is None:
            raise ValueError("It has no room for another channel. Nothing was sent.")
        new = [self.copy(c) for c in found]
        new[free].settings.Clear()
        new[free].settings.name, new[free].settings.psk, new[free].role = name, key, PART.SECONDARY
        new[free].settings.module_settings.position_precision = 0        # Its location stays off this channel
        self.put_channels(radio_id, found, new, answer, at)
        self.keep_channels(radio_id, new)
        return f"Done. The radio confirmed that it has {name}. It does not share its location there."

    def drop_channel(self, radio_id, index, name):
        """The ones behind it move up, because apps expect no gaps."""
        self.step("Making sure it answers")
        found, answer, at = self.read_channels(radio_id)
        shown = next((c["name"] for c in self.known()[radio_id]["channels"] if c["index"] == index and not c["main"]), None)
        if shown is None or shown != name:
            raise ValueError("Its channels changed since the kit last read them. Nothing was sent. Look at the list again.")
        new = self.without(found, [index])
        self.put_channels(radio_id, found, new, answer, at)
        self.keep_channels(radio_id, new)
        return f"Done. The radio confirmed that {name} is gone from it."

    def without(self, found, gone):
        """The same channels without these, closed up. A copy."""
        new, rest = [self.copy(c) for c in found], [c for c in found if c.role != PART.DISABLED and c.index not in gone]
        for place, channel in enumerate(new):
            channel.Clear()
            if rest:
                channel.CopyFrom(rest.pop(0))
            channel.index = place
        return new

    def mine(self, channels):
        keys = {(c["name"], b64decode(c["psk"])) for c in self.setup.saved()}
        return [c for c in channels if c.role != PART.DISABLED and (c.settings.name, bytes(c.settings.psk)) in keys]

    def ours(self, channels):
        """Which of these are private channels of the kit. The main one can only go by erasing the radio."""
        mine = self.mine(channels)
        if any(c.role == PART.PRIMARY for c in mine):
            raise ValueError("Its main channel is one of the kit’s private channels, and a radio cannot be without a main one. Erase the radio instead. Nothing was changed.")
        return mine

    def retire(self, radio_id):
        """Takes a radio off the kit's network by radio. It stays in the list, because only a cable can take the kit's key off it."""
        self.step("Making sure it answers")
        found, answer, at = self.read_channels(radio_id)
        mine = self.ours(found)
        if not mine:
            raise ValueError("It has none of the kit’s private channels. Nothing was sent.")
        new = self.without(found, [c.index for c in mine])
        self.put_channels(radio_id, found, new, answer, at)
        self.keep_channels(radio_id, new)
        self.retired(radio_id)
        return "Done. The radio confirmed that " + ", ".join(c.settings.name for c in mine) + (" is" if len(mine) == 1 else " are") + " gone from it. The kit can still manage it until you end that by cable."

    def retire_here(self, radio_id):
        """The same by cable, and the kit's key goes too, all in one change."""
        with self.radio.lock:
            node = self.cabled(radio_id)
            mine, entry = self.ours(node.channels), self.known().get(radio_id, {})
            ours, have = {self.my_key(), b64decode(entry.get("admin", ""))}, keys_on(node)
            left = [k for k in have if k not in ours]
            if not mine and left == have:
                raise ValueError("It has nothing from the kit. Nothing was changed.")
            security = node.localConfig.security
            if left != have and len(security.private_key) != 32:
                raise ValueError("The kit could not read this radio’s keys. Connect it again.")

            def work():
                changed = []
                for channel, new in zip(node.channels, self.without(list(node.channels), [c.index for c in mine])):
                    if channel.SerializeToString() != new.SerializeToString():
                        channel.CopyFrom(new)
                        changed.append(new.index)
                if left != have:
                    del security.admin_key[:]
                    security.admin_key.extend(left)
                write(node, changed, ["security"] if left != have else [])
            self.setup.change(node, work)
            self.promise(radio_id, False, off=True)
        if entry:
            self.forget(radio_id)
        self.retired(radio_id)
        return True

    @staticmethod
    def copy(channel):
        new = channel_pb2.Channel()
        new.CopyFrom(channel)
        return new

    def erase(self, radio_id):
        self.step("Making sure it answers")
        answer = self.ask(radio_id, get_owner_request=True)
        self.step("Telling it to erase itself")
        sure = self.tell(radio_id, answer, factory_reset_device=1)
        self.keep(radio_id, erased={"sure": sure, "at": time.time()})
        if sure:
            return "It got the order and is erasing its settings, channels and keys. The kit cannot reach it any more. To use it again, set it up by cable."
        raise ValueError("The order was sent, but the radio did not confirm it. Select Check in a few minutes: if it answers, it was not erased.")

    def start(self, radio_id, what, data=None):
        entry = self.known().get(radio_id)
        if not entry:
            raise ValueError("That radio is not in the list.")
        if b64decode(entry["admin"]) != self.my_key():
            raise ValueError("This radio allows the radio the kit used before. Plug it into the kit to allow the new one.")
        if not self.radio.is_home():
            raise ValueError("Connect the kit’s own radio first. Other radios only listen to that one.")
        data = data or {}
        if what in RISKY and " ".join(str(data.get("typed", "")).split()).casefold() != entry["name"].casefold():
            raise ValueError("Type the radio’s name exactly as it is shown to confirm this.")
        if what == "lora":
            region, preset, info = data.get("region"), data.get("preset"), entry.get("info") or {}
            if "preset" not in info:
                raise ValueError("Select Check first, so the kit knows what the radio has now.")
            if region != info["region"] and region not in {r[1] for r in REGIONS.values()} or preset != info["preset"] and preset not in PRESETS or region in NARROW and preset in WIDE:
                raise ValueError("Choose one of the listed values.")
            work = lambda: self.change_lora(radio_id, region, preset)
        elif what == "look":
            work = lambda: self.look(radio_id)
        elif what == "add":
            name = data.get("channel")
            if name not in [c["name"] for c in self.setup.saved()]:
                raise ValueError("Choose one of the kit’s private channels.")
            work = lambda: self.add_channel(radio_id, name)
        elif what == "drop":
            index, name = data.get("index"), data.get("channel")
            if type(index) is not int or not any(c["index"] == index and c["name"] == name and not c["main"] for c in entry.get("channels", [])):
                raise ValueError("Choose one of its channels. The main one cannot be removed by radio.")
            work = lambda: self.drop_channel(radio_id, index, name)
        elif what == "retire":
            work = lambda: self.retire(radio_id)
        elif what == "erase":
            work = lambda: self.erase(radio_id)
        elif what == "check":
            work = lambda: self.check(radio_id)
        elif what == "restart":
            work = lambda: self.restart(radio_id)
        elif what == "save":
            wanted = self.valid(entry, data)
            work = lambda: self.save(radio_id, wanted)
        else:
            raise ValueError("Unknown action.")
        self.launch({"id": radio_id, "what": what}, work)

    def launch(self, job, work, failed=lambda note: None):
        """One at a time, in the background."""
        with self.lock:
            if self.busy():
                raise ValueError("The kit is already talking to a radio. Wait until it is done.")
            self.job = {**job, "state": "working", "step": "Starting", "note": "", "at": time.time()}

        def run():
            try:
                self.job = {**self.job, "note": work(), "state": "done"}
                return
            except ValueError as error:
                note = str(error)
            except Exception:
                log.exception("Remote %s", job["what"])
                note = "The kit’s radio stopped responding. Check its connection."
            failed(note)
            self.job = {**self.job, "note": note, "state": "failed"}
        Thread(target=run, daemon=True).start()

    @staticmethod
    def valid(entry, data):
        """Only the values the page offers, and only those that are different from what the radio last said."""
        info, wanted = entry.get("info"), {}
        if not info:
            raise ValueError("Select Check first, so the kit knows what the radio has now.")
        name = data.get("name", entry["name"])
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not name or len(name.encode()) > 23 or not name.isprintable():
            raise ValueError("Use a name of up to 23 plain characters. Accents and emoji take more room.")
        if name != entry["name"]:
            wanted["name"] = name
        for key, fits in (("role", lambda v: v in ROLES), ("every", lambda v: type(v) is int and v in EVERY), ("gps", lambda v: type(v) is bool), ("smart", lambda v: type(v) is bool)):
            value = data.get(key, info[key])
            if value == info[key] and type(value) is type(info[key]):
                continue
            if not fits(value):
                raise ValueError("Choose one of the listed values.")
            wanted[key] = value
        if not wanted:
            raise ValueError("Nothing was changed.")
        return wanted

    def busy(self):
        return bool(self.job and self.job["state"] == "working")

    def step(self, text):
        self.job = {**self.job, "step": text}

    def dismiss(self):
        with self.lock:
            if not self.busy():
                self.job = None
            if self.proof and self.proof["state"] != "working":
                self.proof = None

    def summary(self):
        key, here, proof = b64encode(self.my_key()).decode(), None, self.proof
        if proof and proof["state"] == "working" and time.time() - proof["at"] > 120:
            self.proof = proof = {**proof, "state": "failed", "note": "The radio did not come back, so the kit could not check the change. Plug it into the kit again, and the kit checks it then."}
        with self.radio.lock:
            iface = self.radio.iface
            if iface and not self.radio.is_home() and iface.localNode.channels:
                keys = {(c["name"], b64decode(c["psk"])) for c in self.setup.saved()}
                here = {"id": self.radio.my_id(), "channels": [c.settings.name for c in iface.localNode.channels if c.role != PART.DISABLED and (c.settings.name, bytes(c.settings.psk)) in keys], "allowed": bool(key) and b64decode(key) in keys_on(iface.localNode), "usb": (self.radio.link or "").startswith("usb:")}
            near = {n["id"]: n for n in self.radio.nodes()} if iface else {}
        return {"ready": bool(key), "home": self.radio.is_home(), "here": here, "job": self.job, "proof": proof, "roles": ROLES, "presets": PRESETS, "wide": WIDE, "narrow": NARROW, "regions": [[r[1], r[0]] for r in {r[1]: r for r in reversed(REGIONS.values())}.values()],
                "radios": [{"id": i, "name": e["name"], "checked": e.get("checked"), "info": e.get("info"), **{k: e.get(k) for k in ("before", "moved", "erased", "channels", "channels_at")}, "old": e["admin"] != key,
                            "heard": near.get(i, {}).get("heard"), "battery": near.get(i, {}).get("battery")} for i, e in sorted(self.known().items(), key=lambda x: x[1]["name"].lower())]}
