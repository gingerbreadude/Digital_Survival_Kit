"""Says in plain words what an admin changed, for the audit log. Only what is named here is written down: never a code, password, key, or the text of a message."""
import re

HIDDEN = {"care": ("measure", "find", "look", "drop"), "radio": ("scan", "cancel", "pin"), "apps": ("dismiss",), "flash": ("dismiss", "checked"), "remote": ("dismiss", "check", "look", "move-plan", "move-close")}      # Nothing changes
WORDS = {
    "care": {"check": "Looked for updates", "update": "Started a system update", "backup": "Started a configuration backup", "installer": "Started an offline installer", "full": "Started a full backup", "share": "Set up a network share for backups",
             "unshare": "Removed the network share for backups", "flash": "Started writing a drive for a new Pi", "clone": "Started cloning the kit", "install": "Started an installation from a file", "verify": "Checked the offline installer",
             "refresh": "Refreshed the offline installer", "settled": "Marked a warning as dealt with", "restart": "Restarted the kit", "shutdown": "Shut the kit down"},
    "network": {"set": "Changed who can open the kit on a network", "habits": "Changed what happens on new networks", "forget": "Removed a network’s rules", "keep": "Kept a network change"},
    "https": {"own": "Switched to the kit’s own certificate", "given": "Switched to the uploaded certificate", "off": "Turned HTTPS off", "name": "Changed the kit’s secure name", "upload": "Uploaded a certificate", "renew": "Renewed the certificate", "links": "Changed the rules for plain links"},
    "kits": {"create": "Made a link code for kits", "join": "Linked this kit to others", "leave": "Unlinked this kit", "name": "Changed the name for linked kits", "set": "Changed what linked kits share", "share": "Changed a channel shared with linked kits", "code": "Looked at the link code",
             "browse": "Looked at a linked kit’s files", "copy": "Copied a file from a linked kit"},
    "track": {"share": "Changed where the kit shares its location", "radio": "Changed which radio sends the location", "ask": "Changed which radios are asked for their location", "clear": "Cleared the location history"},
    "setup": {"give": "Gave a radio the kit’s channels", "save": "Changed a radio’s settings", "bring": "Brought channels from a radio", "drop": "Dropped waiting channels", "main": "Changed the main channel", "clock": "Changed the time zone for radios"},
    "remote": {}, "radio": {"connect": "Connected a radio", "disconnect": "Disconnected a radio", "auto": "Set a radio to connect by itself", "manual": "Set a radio to connect by hand", "forget": "Removed a radio from the kit", "air_wifi": "Turned on radios over Wi-Fi", "air_bt": "Turned on Bluetooth for radios",
               "air_off": "Turned off radios without a cable", "to_wifi": "Moved a radio to Wi-Fi", "from_wifi": "Took a radio off Wi-Fi", "pair": "Paired a Bluetooth radio"},
    "core": {"rename": "Renamed the MeshCore radio", "announce": "Announced the MeshCore radio", "home": "Made a MeshCore radio the kit’s own", "tune": "Changed the MeshCore radio’s frequency"},
    "bridge": {"link": "Linked two channels", "change": "Changed a channel link", "unlink": "Removed a channel link", "retry": "Tried an important message again", "stop": "Stopped an important message"},
    "flash": {"start": "Installed a radio’s firmware", "latest": "Downloaded radio firmware", "version": "Chose a radio firmware version", "remove": "Deleted stored radio firmware", "restore": "Restored a radio’s backup", "delete": "Deleted a radio’s backup"},
    "apps": {"choose": "Chose a phone app version", "delete": "Deleted a phone app", "latest": "Downloaded a phone app"},
    "add": {"begin": "Uploaded a file", "remove": "Deleted an uploaded file", "cancel": "Cancelled or refused an upload", "approve": "Added a file that a user sent in", "share": "Changed who can send in files"},
    "seen": {"forget": "Deleted a radio’s history"}}
SINGLE = {"power": "Changed low power mode", "clock": "Changed the clock settings", "look": "Changed the colors or themes", "pins": "Changed the fan, battery or pins", "care/upload": "Uploaded an update file", "code-show": "Looked at the Everything code", "code": "Made a new access code",
          "sending": "Paused or allowed guest sending", "option": "Changed a Messages setting", "alerts": "Changed the alerts or screen", "pair": "Paired the kit with its radio", "home": "Made a radio the kit’s own", "apps/upload": "Uploaded a phone app", "name": "Renamed a radio",
          "channel": "Created a private channel", "connect": "Opened the Quick connect codes", "send": "Sent a message", "survey": "Used the LoRa survey", "ask": "Asked a radio for its location", "listen": "Changed SDR listening", "sdr-link": "Changed an SDR link", "account": "Changed the channels of an account"}
FIELDS = {"care": ("where", "name"), "network": ("id", "mode", "new", "known"), "https": ("name",), "kits": ("name", "what", "conv", "on"), "track": ("conv", "every", "id"), "setup": ("id", "name", "place", "zone"), "radio": ("key",), "core": ("name", "mhz", "khz", "sf", "cr"),
          "bridge": ("tastic", "core", "what", "on", "messages", "places"), "flash": ("kind", "region", "name", "version"), "apps": ("package",), "add": ("kind", "title", "target"), "power": ("on",), "clock": ("source", "serve"), "look": ("action", "name"), "pins": ("action",), "code": ("conv",),
          "option": ("name",), "alerts": ("key", "value"), "name": ("id", "name"), "channel": ("name", "net"), "send": ("conv",), "survey": ("do",), "ask": ("node", "id"), "listen": ("action", "mode", "on"), "sdr-link": ("action", "source", "to"), "seen": ("node",), "remote": ("id",)}
OPTIONS = {"bot": "the kit bot", "bot_public": "the bot on the public channel", "bot_where": "the bot tells the kit’s location", "bot_tab": "the bot’s own list", "bot_new": "bot talk counts as new", "bot_alert": "bot talk alerts people", "radio_auto": "connect known radios by itself", "radio_new": "connect new radios by itself"}
NAMES = {"where": "to", "id": "", "name": "", "conv": "", "key": "", "title": "", "target": "", "action": "", "kind": "", "package": "", "node": "", "on": "", "serve": "time for other devices", "source": "source", "tastic": "", "core": "and", "every": "every", "mode": "", "what": "", "mhz": "MHz"}


def plain(name, value, known):
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, (int, float)):
        return f"{value:g}"
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        return ""
    value = known(value) or value
    if name == "where":
        return "a USB drive" if value.startswith("/dev/") else "a network share" if value == "share" else "the kit" if value == "kit" else ""
    return re.sub(r"^(prv|pub):", "", value)[:60]


def describe(path, data, known=lambda value: ""):
    """(what was done, the details), or None if it changes nothing. known: gives a radio's name for its number."""
    tail = path.partition("/manager/mesh/")[2].strip("/")
    if tail.startswith("delete/"):
        return "Deleted a message", ""
    if re.match(r"add/.", tail):                                # Pieces of an upload. Its start is in the log
        return None
    data = data if isinstance(data, dict) else {}
    action = data.get("action")
    action = action if isinstance(action, str) else ""
    if action in HIDDEN.get(tail, ()):
        return None
    what = WORDS.get(tail, {}).get(action) or SINGLE.get(tail) or "Changed something in Manage Messages"
    if tail == "option":
        return what, OPTIONS.get(str(data.get("name")), "")
    found = []
    for name in FIELDS.get(tail, ()):
        if name in data and (text := plain(name, data[name], known)):
            found.append(f"{NAMES.get(name, name)} {text}".strip())
    return what, ", ".join(found)[:118]
