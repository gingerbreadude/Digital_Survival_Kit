"""Radio settings, and private channels going to and from other radios.

A radio announces its location by itself only on the first channel that allows it, and answers requests on the others.
So the channel meant for location has to come before every other channel that allows it."""
from base64 import b64decode, b64encode
import json
import logging
import os
import time

from meshtastic.protobuf import admin_pb2, channel_pb2, config_pb2

log = logging.getLogger("kit-mesh.setup")
EXACT = 32
ROLE = channel_pb2.Channel.Role
GPS = config_pb2.Config.PositionConfig.GpsMode
JOBS = config_pb2.Config.DeviceConfig.Role
# What the settings page offers. Other values a radio already has are shown and kept.
# Not REPEATER and ROUTER_CLIENT: Meshtastic has retired them, and radios turn them into CLIENT.
ROLES = ("CLIENT", "CLIENT_BASE", "CLIENT_MUTE", "CLIENT_HIDDEN", "ROUTER", "ROUTER_LATE", "TRACKER", "SENSOR", "LOST_AND_FOUND", "TAK", "TAK_TRACKER")
SPEEDS = config_pb2.Config.LoRaConfig.ModemPreset
PRESETS = ("LONG_FAST", "LONG_MODERATE", "LONG_SLOW", "LONG_TURBO", "MEDIUM_FAST", "MEDIUM_SLOW", "SHORT_FAST", "SHORT_SLOW", "SHORT_TURBO")
WIDE = ("LONG_TURBO", "SHORT_TURBO")     # Wider than some regions allow
NARROW = ("EU_868",)
EVERY = (120, 300, 900, 1800, 3600, 10800)
SCREEN = (15, 30, 60, 300, 600)
ROOM = 3                             # Admin keys a radio can hold
KEEP = 24                            # People and channels waiting for the kit's own radio


LOCAL = "/etc/localtime"             # The kit's own time zone
ZONES = "/usr/share/zoneinfo"
UTC = ("", "UTC0", "GMT0")           # A radio without a time zone shows UTC


def zone(path=None):
    """A time zone in the short form radios use, such as MST7MDT,M3.2.0,M11.1.0. The kit's own by default. Empty if it cannot be read."""
    try:
        with open(path or LOCAL, "rb") as file:
            text = file.read().rsplit(b"\n", 2)[-2].decode("ascii")      # The last line of a time zone file is this rule
    except (OSError, IndexError, UnicodeDecodeError):
        return ""
    return text if 3 < len(text) < 65 and text.isprintable() else ""


def zone_name():
    return os.path.realpath(LOCAL).partition("zoneinfo/")[2]


def zones():
    """[(name, name with a description)] of the time zones to choose from. One for each set of clock rules in use."""
    try:
        with open(ZONES + "/zonenow.tab", encoding="utf-8") as file:
            rows = [line.rstrip("\n").split("\t") for line in file if line[0] != "#"]
    except OSError:
        return []
    return sorted((row[2], row[2].replace("_", " ") + (" – " + row[3] if len(row) > 3 else "")) for row in rows if len(row) > 2)


def rule(name):
    """The time zone for one choice: "kit", "utc", or a name from the list."""
    if name == "utc":
        return "UTC0"
    if name != "kit" and name not in dict(zones()):
        raise ValueError("Choose one of the listed time zones.")
    found = zone() if name == "kit" else zone(ZONES + "/" + name)
    if not found:
        raise ValueError("The kit cannot read that time zone.")
    return found


def key_of(user):
    """A public key from the library's records, which hold it as text."""
    value = user.get("publicKey") or b""
    try:
        return b64decode(value) if isinstance(value, str) else bytes(value)
    except ValueError:
        return b""


def card(num, user):
    """What another radio needs to know to send this one private messages."""
    return {"num": num, "id": user.get("id") or f"!{num:08x}", "long": user.get("longName", ""), "short": user.get("shortName", ""),
            "key": b64encode(key_of(user)).decode(), "hw": user.get("hwModel", ""), "licensed": bool(user.get("isLicensed"))}


def add_contact(node, person):
    """Teach a radio who someone is, so private messages work before the two have heard each other."""
    key = b64decode(person.get("key", ""))
    if len(key) != 32:
        return False
    message = admin_pb2.AdminMessage()
    contact = message.add_contact
    contact.node_num = person["num"]
    contact.user.id, contact.user.long_name, contact.user.short_name = person["id"], person["long"], person["short"]
    contact.user.public_key, contact.user.is_licensed = key, person.get("licensed", False)
    try:
        contact.user.hw_model = person.get("hw") or 0
    except (ValueError, TypeError):      # A model this library does not know
        pass
    node.ensureSessionKey()
    node._sendAdmin(message)
    return True


def used(node):
    return [c for c in node.channels if c.role != ROLE.DISABLED]


def private(channel):
    return channel.role != ROLE.DISABLED and len(channel.settings.psk) > 1


def place_channels(node, saved, names):
    """Put the kit's channels with these names on a radio, in memory only. Returns the indexes that changed."""
    changed = []
    for wanted in (c for c in saved if c["name"] in names):
        key = b64decode(wanted["psk"])
        same = [c for c in used(node) if c.settings.name == wanted["name"] and private(c)]
        if any(bytes(c.settings.psk) == key for c in same):
            continue
        if same:
            raise ValueError(f"This radio already has a different channel called {wanted['name']}. Remove it in the app first.")
        free = next((c for c in node.channels if c.role == ROLE.DISABLED), None)
        if free is None:
            raise ValueError("This radio has no room for that many channels. It holds eight, including the main one.")
        free.settings.Clear()
        free.settings.name, free.settings.psk = wanted["name"], key
        free.settings.module_settings.position_precision = 0
        free.role = ROLE.SECONDARY
        changed.append(free.index)
    return changed


def place_location(node, main, also):
    """Allow location on these private channels only, main first, in memory only. Channels are (name, key) pairs."""
    found = {(c.settings.name, bytes(c.settings.psk)): c for c in used(node) if private(c)}
    if main and main not in found or any(x not in found for x in also):
        raise ValueError("Location can only go to private channels that are on this radio.")
    before = {c.index: c.SerializeToString() for c in used(node)}
    allowed = [c for x in dict.fromkeys(([main] if main else []) + list(also)) for c in [found[x]]]
    if main:
        first, target = min(allowed, key=lambda c: c.index), found[main]
        if first.index < target.index:
            if first.role == ROLE.PRIMARY:
                raise ValueError(f"This radio’s main channel, {first.settings.name or 'the first one'}, always comes first. Choose it as the location channel, or leave it out.")
            swap = channel_pb2.ChannelSettings()
            swap.CopyFrom(first.settings)
            first.settings.CopyFrom(target.settings)
            target.settings.CopyFrom(swap)
            allowed = [c for c in used(node) if (c.settings.name, bytes(c.settings.psk)) in {main, *also}]
    open_to = {c.index for c in allowed}
    for channel in used(node):
        channel.settings.module_settings.position_precision = EXACT if channel.index in open_to else 0
    return [i for i, old in before.items() if node.channels[i].SerializeToString() != old]


def keys_on(node):
    return [bytes(k) for k in node.localConfig.security.admin_key if k]


def put_key(node, key):
    """Allow the holder of this key to manage the radio, in memory only. True if that is new."""
    security, have = node.localConfig.security, keys_on(node)
    if len(security.private_key) != 32 or len(security.public_key) != 32:      # Writing the rest back would lose the radio's own keys
        raise ValueError("This radio has no encryption keys yet. Set its region first, then try again.")
    if len(key) != 32:
        raise ValueError("Connect the kit’s own radio once first, so the kit knows its key.")
    if key in have:
        return False
    if len(have) >= ROOM:
        raise ValueError("This radio already has three admin keys, and that is the most it can hold. Remove one in the Meshtastic app first.")
    del security.admin_key[:]
    security.admin_key.extend([*have, key])
    return True


def write(node, channels=(), configs=(), person=None, name=None):
    """Send everything as one change, so the radio restarts once and never runs half of it."""
    node.beginSettingsTransaction()
    if name:
        node.setOwner(name)
    for index in sorted(set(channels)):
        node.writeChannel(index)
        time.sleep(.3)
    if person:
        add_contact(node, person)
    for name in configs:
        node.writeConfig(name)
        time.sleep(.3)
    node.commitSettingsTransaction()


def gps_on(node):
    place = node.localConfig.position
    place.gps_mode, place.position_broadcast_smart_enabled = GPS.ENABLED, True
    place.position_broadcast_secs = 900


class Setup:
    def __init__(self, radio, tracker, setting, set_setting):
        self.radio, self.tracker, self.setting, self.set_setting = radio, tracker, setting, set_setting
        self.note = ""
        self.allowed = lambda iface: None      # A radio lets the kit manage it: read back from the radio
        self.promised = lambda radio_id, want: None      # The key was sent, which proves nothing yet

    # The kit's own channels ---------------------------------------------------
    def saved(self):
        return self.radio.saved().get("channels", [])

    def main(self):
        """The channel that is ticked, and gets locations, unless the operator chooses otherwise."""
        names = [c["name"] for c in self.saved()]
        chosen = self.setting("main_channel")
        return chosen if chosen in names else names[0] if names else ""

    def set_main(self, name):
        if name not in [c["name"] for c in self.saved()]:
            raise ValueError("That channel is not one of the kit’s private channels.")
        self.set_setting("main_channel", name)

    def pick(self, names, place, also):
        """Checks what the page asked for. Returns (names, main, also) with keys."""
        saved = {c["name"]: b64decode(c["psk"]) for c in self.saved()}
        names, also = list(dict.fromkeys(names)), [n for n in dict.fromkeys(also) if n != place]
        if any(n not in saved for n in [*names, *also, *([place] if place else [])]):
            raise ValueError("The kit’s channels changed. Check the page and try again.")
        if also and not place:
            raise ValueError("Choose the main location channel first.")
        return names, (place, saved[place]) if place else None, [(n, saved[n]) for n in also]

    def prepare_new(self, node, names, gps, place, also, clock="default"):
        """For a radio that was just erased: match the kit's network, add channels, set location. In memory only."""
        saved = self.radio.saved()
        node.localConfig.position.gps_mode = GPS.DISABLED
        try:
            node.localConfig.device.tzdef = self.rule(clock or "default")
        except ValueError as error:                      # The radio works without it, and shows UTC
            log.warning("%s", error)
        if gps:
            gps_on(node)
        if not saved.get("main"):                # The kit has no radio of its own yet, so there is nothing to match
            return place_location(node, None, [])
        names, main, more = self.pick(names, place, also)
        lora, first = node.localConfig.lora, node.channels[0]
        lora.use_preset, lora.modem_preset, lora.channel_num = True, saved.get("preset", 0), saved.get("slot", 0)
        name, key = saved["main"][0], b64decode(saved["main"][1])
        changed = []
        # A private main channel is only handed over when it was ticked. Without it the two radios may use different frequencies.
        if (first.settings.name, bytes(first.settings.psk)) != (name, key):
            if len(key) > 1 and name not in names:
                raise ValueError("The kit’s radio uses a private main channel. Tick it too, or the new radio cannot hear the kit.")
            first.settings.name, first.settings.psk = name, key
            changed.append(0)
        changed += place_channels(node, saved["channels"], names)
        return changed + place_location(node, main, more)

    def ready(self, node, names, gps):
        """True when a new radio kept what prepare_new gave it."""
        have = {(c.settings.name, bytes(c.settings.psk)) for c in used(node)}
        return all((c["name"], b64decode(c["psk"])) in have for c in self.saved() if c["name"] in names) and (node.localConfig.position.gps_mode == GPS.ENABLED or not gps)

    def me(self):
        """The kit's own radio as a contact, so people can message it privately from the start."""
        return json.loads(self.setting("home_card", "null") or "null")

    def remember_me(self):
        """Called while the kit's own radio is connected."""
        iface = self.radio.iface
        mine = card(iface.myInfo.my_node_num, (iface.getMyNodeInfo() or {}).get("user", {}))
        if mine["key"]:
            self.set_setting("home_card", json.dumps(mine))

    # The connected radio --------------------------------------------------------
    def node(self, radio_id):
        if not self.radio.iface or self.radio.my_id() != radio_id:
            raise ValueError("The connected radio changed. Check the page and try again.")
        return self.radio.iface.localNode

    def undo(self, node, channels, config):
        for channel, old in zip(node.channels, channels):
            channel.CopyFrom(old)
        for name, old in config.items():
            getattr(node.localConfig, name).CopyFrom(old)

    def change(self, node, work):
        """Run work, which edits the copy in memory and then writes it. If anything fails, the copy goes back to what the radio has."""
        channels, config = [], {}
        for channel in node.channels:
            old = channel_pb2.Channel()
            old.CopyFrom(channel)
            channels.append(old)
        for name in ("lora", "position", "device", "display", "security"):
            now = getattr(node.localConfig, name)
            old = type(now)()
            old.CopyFrom(now)
            config[name] = old
        try:
            return work()
        except BaseException:
            self.undo(node, channels, config)
            raise

    def give(self, radio_id, names, gps, place, also, clock="", manage=False):
        """Put chosen channels on the connected radio, with the kit as a contact and location set as asked."""
        with self.radio.lock:
            node = self.node(radio_id)
            if self.radio.is_home():
                raise ValueError("This is the kit’s own radio. It already has these channels.")
            self.radio.check_match(node)
            names, main, more = self.pick(names, place, also)
            if not names:
                raise ValueError("Tick at least one channel.")
            if not (self.radio.link or "").startswith("usb:"):
                raise ValueError("Plug this radio in by USB to add channels. That keeps the private channel keys off the air.")

            wanted = self.rule(clock) if clock else ""        # Without a choice, its clock stays as it is

            def work():
                changed, configs = place_channels(node, self.saved(), names), []
                changed += place_location(node, main, more) if main or gps else []
                if gps:
                    gps_on(node)
                    configs.append("position")
                if wanted and node.localConfig.device.tzdef != wanted:
                    node.localConfig.device.tzdef = wanted
                    configs.append("device")
                if manage and put_key(node, b64decode((self.me() or {}).get("key", ""))):
                    configs.append("security")
                if node.localConfig.lora.region == 0:        # A new radio cannot transmit until its region is set
                    node.localConfig.lora.region = self.radio.saved()["region"]
                    configs.append("lora")
                write(node, changed, configs, self.me())
            self.change(node, work)
            if manage:
                self.promised(radio_id, True)
            if clock:
                self.keep_zone(radio_id, clock, wanted)
            self.wait_for(people=[card(self.radio.iface.myInfo.my_node_num, (self.radio.iface.getMyNodeInfo() or {}).get("user", {}))])

    # Settings -------------------------------------------------------------------
    def settings(self):
        with self.radio.lock:
            if not self.radio.iface or not self.radio.iface.localNode.channels:
                return None
            node = self.radio.iface.localNode
            config = node.localConfig
            place, role = config.position, JOBS.Name(config.device.role) if config.device.role in JOBS.values() else str(config.device.role)
            mine = [c for c in used(node) if private(c)]
            names = {c["conv"]: c["index"] for c in self.radio.channels()}
            open_to = [c for c in used(node) if c.settings.module_settings.position_precision]
            shown = {i: conv for conv, i in names.items()}
            clock, chosen = config.device.tzdef, self.zones_kept().get(self.radio.my_id(), ["default", ""])
            return {"zone": chosen[0] if clock and clock == chosen[1] else "default" if clock and clock == self.usual() else "kit" if clock and clock == zone() else "utc" if clock in UTC else next((n for n, _ in zones() if zone(ZONES + "/" + n) == clock), "other"),
                    "zone_name": zone_name() if zone() else "", "id": self.radio.my_id(), "gps": place.gps_mode == GPS.ENABLED, "missing": place.gps_mode == GPS.NOT_PRESENT,
                    "every": place.position_broadcast_secs or 900, "smart": place.position_broadcast_smart_enabled, "fixed": place.fixed_position,
                    "role": role, "roles": list(dict.fromkeys([*ROLES, role])), "hops": config.lora.hop_limit or 3,
                    **self.speeds(config.lora),
                    "screen": config.display.screen_on_secs, "managed": self.tracker.managed() and bool(self.setting("track_share")),
                    "channels": [shown[c.index] for c in mine], "place": shown[open_to[0].index] if open_to else "",
                    "also": [shown[c.index] for c in open_to[1:]], "public": any(not private(c) for c in open_to)}

    def speeds(self, lora):
        """The radio's LoRa preset, those it can use, and the one the kit's own radio has."""
        now = SPEEDS.Name(lora.modem_preset) if lora.use_preset and lora.modem_preset in SPEEDS.values() else "CUSTOM"
        region = config_pb2.Config.LoRaConfig.RegionCode.Name(lora.region) if lora.region in config_pb2.Config.LoRaConfig.RegionCode.values() else ""
        usual, kit = [p for p in PRESETS if region not in NARROW or p not in WIDE], self.radio.saved().get("preset")
        return {"preset": now, "presets": list(dict.fromkeys([*usual, now])), "kit_preset": SPEEDS.Name(kit) if kit in SPEEDS.values() else ""}

    def save(self, radio_id, data):
        """Change the connected radio's settings. Returns True if it has to restart."""
        with self.radio.lock:
            node = self.node(radio_id)
            now = self.settings()

            def number(name, allowed):
                value = data.get(name, now[name])
                if type(value) is not int or value != now[name] and value not in allowed:
                    raise ValueError("Choose one of the listed values.")
                return value
            every, hops, screen = number("every", EVERY), number("hops", range(1, 8)), number("screen", (0, *SCREEN))
            role, gps, smart = data.get("role", now["role"]), data.get("gps", now["gps"]), data.get("smart", now["smart"])
            if role != now["role"] and role not in ROLES or type(gps) is not bool or type(smart) is not bool:
                raise ValueError("Choose one of the listed values.")
            preset = data.get("preset", now["preset"])
            if preset not in now["presets"]:
                raise ValueError("Choose one of the listed values.")
            clock = data.get("zone", now["zone"])
            wanted = self.rule(clock) if clock != now["zone"] else ""
            tell = bool(wanted) and wanted != node.localConfig.device.tzdef          # Another choice with the same clock needs no restart
            place, also = data.get("place", now["place"]), data.get("also", now["also"])
            if not isinstance(place, str) or not isinstance(also, list) or len(also) > 8:
                raise ValueError("Choose one of the listed channels.")
            moved = not now["managed"] and ("place" in data or "also" in data)
            if moved and place and place not in now["channels"] or moved and any(c not in now["channels"] for c in also):
                raise ValueError("Location can only go to private channels that are on this radio.")
            if moved and also and not place:
                raise ValueError("Choose the main location channel first.")

            def work():
                config, configs, changed = node.localConfig, [], []
                if moved:
                    by_name = {c["conv"]: node.channels[c["index"]].settings for c in self.radio.channels()}
                    pair = lambda conv: (by_name[conv].name, bytes(by_name[conv].psk))
                    changed = place_location(node, pair(place) if place else None, [pair(c) for c in also if c != place])
                if (gps, every, smart) != (now["gps"], now["every"], now["smart"]):
                    if gps != now["gps"]:
                        config.position.gps_mode = GPS.ENABLED if gps else GPS.DISABLED
                    config.position.position_broadcast_secs, config.position.position_broadcast_smart_enabled = every, smart
                    configs.append("position")
                if role != now["role"]:
                    config.device.role = JOBS.Value(role)
                if tell:
                    config.device.tzdef = wanted
                if role != now["role"] or tell:
                    configs.append("device")
                if preset != now["preset"]:                # The frequency then follows from the preset, as on every other radio
                    config.lora.use_preset, config.lora.modem_preset, config.lora.channel_num = True, SPEEDS.Value(preset), 0
                if hops != now["hops"]:
                    config.lora.hop_limit = hops
                if (preset, hops) != (now["preset"], now["hops"]):
                    configs.append("lora")
                if screen != now["screen"]:
                    config.display.screen_on_secs = screen
                    configs.append("display")
                if changed or configs:
                    write(node, changed, configs)
                return bool(changed or configs)
            restart = self.change(node, work)
            if wanted:
                self.keep_zone(radio_id, clock, wanted)
            return restart

    # Channels from another radio ---------------------------------------------------
    def waiting(self):
        return {"channels": [], "people": [], **json.loads(self.setting("setup_waiting", "{}") or "{}")}

    def wait_for(self, channels=(), people=()):
        """Keep these until the kit's own radio is connected."""
        waiting = self.waiting()
        for item in channels:
            if item not in waiting["channels"]:
                waiting["channels"].append(item)
        for item in people:
            if item.get("key"):
                waiting["people"] = [p for p in waiting["people"] if p["num"] != item["num"]] + [item]
        self.set_setting("setup_waiting", json.dumps({k: v[-KEEP:] for k, v in waiting.items()}))

    def offered(self):
        """Private channels on the connected radio that the kit does not have."""
        with self.radio.lock:
            if not self.radio.iface or not self.radio.iface.localNode.channels or self.radio.is_home() or not self.setting("home"):
                return {"channels": [], "warning": "", "waiting": [c["name"] for c in self.waiting()["channels"]], "note": self.note}
            node, saved = self.radio.iface.localNode, self.saved()
            have, asked = {(c["name"], b64decode(c["psk"])) for c in saved}, {(c["name"], c["psk"]) for c in self.waiting()["channels"]}
            rows = []
            for c in used(node):
                name, key = c.settings.name, bytes(c.settings.psk)
                if not private(c) or (name, key) in have:
                    continue
                state = "waiting" if (name, b64encode(key).decode()) in asked else "taken" if name in [n for n, _ in have] else "new"
                rows.append({"index": c.index, "name": name or "Unnamed channel", "state": state})
            try:
                self.radio.check_match(node)
                warning = ""
            except ValueError as error:
                warning = str(error)
            return {"channels": rows, "warning": warning, "waiting": [n or "Unnamed channel" for n, _ in asked], "note": self.note}

    def bring(self, radio_id, indexes):
        """Take chosen channels from the connected radio. They go on the kit's own radio the next time it is connected."""
        with self.radio.lock:
            node = self.node(radio_id)
            rows = {r["index"]: r for r in self.offered()["channels"]}
            if not indexes or any(type(i) is not int or i not in rows for i in indexes):
                raise ValueError("Choose at least one channel from this radio.")
            if any(rows[i]["state"] == "taken" for i in indexes):
                raise ValueError("The kit already has a different channel with that name.")
            taken = len(self.saved()) + len([c for c in self.waiting()["channels"]]) + len([i for i in indexes if rows[i]["state"] == "new"])
            if taken > (8 if len(b64decode(self.radio.saved().get("main", ["", ""])[1])) > 1 else 7):
                raise ValueError("The kit’s radio has no room for that many channels. It holds eight, including the main one.")
            if any(node.channels[i].settings.name.endswith("(MeshCore)") for i in indexes):
                raise ValueError("The kit uses that name for MeshCore channels. Rename the channel on the radio first.")
            self.wait_for(channels=[{"name": node.channels[i].settings.name, "psk": b64encode(node.channels[i].settings.psk).decode()} for i in indexes],
                          people=[card(self.radio.iface.myInfo.my_node_num, (self.radio.iface.getMyNodeInfo() or {}).get("user", {}))])
            self.note = ""

    def drop_waiting(self):
        self.set_setting("setup_waiting", json.dumps({**self.waiting(), "channels": []}))
        self.note = ""

    # Clocks. Each radio has its own choice: {radio: [choice, the rule it was given]}
    def zone_default(self):
        """The choice for every radio without its own: "kit", "utc", or a name from the list."""
        chosen = self.setting("zone_default", "")
        if not chosen:                               # Before there was a default, following the kit was the default
            self.set_setting("zones", json.dumps({i: ["default" if c == "kit" else c, given] for i, (c, given) in self.zones_kept().items()}))
            self.set_setting("zone_default", "kit")
        return chosen or "kit"

    def rule(self, choice):
        return rule(self.zone_default() if choice == "default" else choice)

    def usual(self):
        try:
            return self.rule("default")
        except ValueError:
            return ""

    def set_zone_default(self, choice):
        """Returns True if the connected radio restarts to use it. Others change the next time they connect."""
        rule(choice)
        with self.radio.lock:
            self.zone_default()
            self.set_setting("zone_default", choice)
            if not self.radio.iface or not self.radio.iface.localNode.channels:
                return False
            node = self.radio.iface.localNode
            before = node.localConfig.device.tzdef
            self.update_zone(node)
            return node.localConfig.device.tzdef != before

    def zones_kept(self):
        return json.loads(self.setting("zones", "{}") or "{}")

    def keep_zone(self, radio_id, clock, wanted):
        kept = self.zones_kept()
        kept.pop(radio_id, None)
        kept[radio_id] = [clock, wanted]
        self.set_setting("zones", json.dumps(dict(list(kept.items())[-60:])))

    def update_zone(self, node):
        """Keep a radio on the time zone that was chosen for it here. The kit's own radio follows the default unless told otherwise.
        A time zone that was set in an app stays, and no rule is sent twice, so a radio that forgets it cannot restart forever."""
        self.zone_default()
        me, now = self.radio.my_id(), node.localConfig.device.tzdef
        clock, given = self.zones_kept().get(me, ["default" if self.radio.is_home() else "", ""])
        if not clock or now and now != given:
            return
        try:
            wanted = self.rule(clock)
            if wanted in (now, given):
                return

            def work():
                node.localConfig.device.tzdef = wanted
                write(node, configs=["device"])
            self.change(node, work)
            self.keep_zone(me, clock, wanted)
        except Exception as error:                   # The clock is not worth losing the connection for
            log.warning("The radio's time zone was not set: %s: %s", type(error).__name__, error)

    def settle(self):
        """The kit's own radio is connected: remember it, and give it what was waiting."""
        with self.radio.lock:
            if not self.radio.iface:
                return
            if not self.radio.is_home():
                return self.update_zone(self.radio.iface.localNode)
            self.remember_me()
            waiting, node = self.waiting(), self.radio.iface.localNode
            if waiting["people"]:
                for person in waiting["people"]:
                    if person["num"] != self.radio.iface.myInfo.my_node_num:
                        add_contact(node, person)
                self.set_setting("setup_waiting", json.dumps({**waiting, "people": []}))
                waiting["people"] = []
            if not waiting["channels"]:
                return self.update_zone(node)        # Restarts the radio, so not together with new channels
            left, problems = [], []
            for item in waiting["channels"]:
                try:
                    self.change(node, lambda: [node.writeChannel(i) for i in place_channels(node, [item], [item["name"]])])
                    time.sleep(.5)
                except ValueError as error:
                    left.append(item)
                    problems.append(f"{item['name'] or 'A channel'} could not be added: {error}")
            self.note = " ".join(problems).replace("This radio", "The kit’s radio")
            self.set_setting("setup_waiting", json.dumps({"channels": left, "people": []}))
        self.radio.remember()

    def summary(self):
        return {"main": self.main(), "names": [c["name"] for c in self.saved()], "settings": self.settings(), "zone_default": self.zone_default(), "offer": self.offered(), "contact": bool(self.me())}
