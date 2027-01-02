"""Lets the kit's services ask the sign-in service about wrong codes. Standard library only: the message board uses it too."""
import http.client
import json
import os
import socket

SOCKET = os.environ.get("KIT_LOGIN_SOCKET", "/run/kit-login/http.sock")
HTTPS = os.environ.get("KIT_HTTPS_INFO", "/etc/nginx/kit-tls/info.json")
LIMITS = os.environ.get("KIT_LOGIN_LIMITS", "/run/kit-login/limits.json")


class Line(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(3)
        self.sock.connect(SOCKET)


def talk(path, data=None, more=None):
    """None if the sign-in service does not answer. Callers then rely on their own limits."""
    line = Line("localhost")
    try:
        line.request("GET" if data is None else "POST", path, None if data is None else json.dumps(data), {"Content-Type": "application/json", **(more or {})})
        answer = line.getresponse()
        return True if answer.status == 204 else json.loads(answer.read()) if answer.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        line.close()


def blocked(client, kind, local=False):
    """What to tell a device that is locked out, or an empty text."""
    return "" if local else ((talk("/guard", {"client": client, "kind": kind}) or {}).get("blocked") or "")


def tried(client, kind, right, target="", device="", local=False):
    """Record one try. Never pass what was typed. Returns the text for a device that is locked out now."""
    return (talk("/guard", {"client": client, "kind": kind, "right": bool(right), "target": target, "device": device, "local": local}) or {}).get("blocked") or ""


def admin(cookies):
    """Is this browser signed in to Kit Administration? cookies: its Cookie header."""
    return "kit_admin" in (cookies or "") and any(talk("/check", more={"Cookie": cookies, "X-Kit-Scheme": scheme}) for scheme in ("http", "https"))


APPS = ("radio", "tv", "lora")


def levels(normal=False):
    """Who may use the main controls of each app: everyone, accounts (and the kit's own screen), admins, off, or held while an admin's override is on.
    normal: as it is without overrides. Careful when the kit cannot tell."""
    try:
        with open(LIMITS, encoding="utf-8") as file:
            found = json.load(file)["normal" if normal else "controls"]
        return {app: str(found[app]) for app in APPS}
    except (OSError, ValueError, KeyError, TypeError):
        return dict.fromkeys(APPS, "accounts")


def held(app):
    """The app whose override decides about this one now, or an empty text. The radio and LoRa listening share one receiver."""
    try:
        with open(LIMITS, encoding="utf-8") as file:
            found = json.load(file)
        if found["controls"][app] != "held":
            return ""
        return app if app in found["overrides"] else next(iter(set(found["overrides"]) - {"tv"}), "") if app != "tv" else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def people():
    """The accounts that the kit's owner added, or None if the kit cannot tell."""
    return talk("/people")


def noted(client, device, who, what, target):
    """Write an admin's change in the access log. client: empty for the kit's own screen."""
    talk("/noted", {"client": client, "device": device, "who": who, "what": what, "target": target})


def who(cookies, local=False, only=""):
    """The account of this browser, if it has one, and what it may use. cookies: its Cookie header. local: the kit's own screen.
    only: "http" or "https", to count just the sign-in for that kind of link."""
    best, here = None, {"X-Kit-Client": "127.0.0.1", "X-Kit-Server": "127.0.0.1"} if local else {}
    for scheme in (only,) if only else ("http", "https") if "kit_admin" in (cookies or "") else ("http",):
        found = talk("/who", more={"Cookie": cookies or "", "X-Kit-Scheme": scheme, **here})
        if isinstance(found, dict):
            best = found
            if found["name"]:
                break
    allowed = lambda now: [app for app in APPS if now[app] == "everyone" or local and now[app] == "accounts"]
    return best or {"name": "", "id": "", "admin": False, "rights": [], "levels": levels(), "may": allowed(levels()), "normal": allowed(levels(True))}


def adopt(app, level):
    """Hand over a lock that this app kept by itself before. True when that is done."""
    return bool(talk("/adopt", {"app": app, "level": level}))


def plain_rule(server=""):
    """What private things need on an unencrypted link: "https" (they stay closed), "admin" (the admin sign-in) or "codes" (a code is enough).
    server: the kit's address that the visitor used."""
    try:
        with open(HTTPS, encoding="utf-8") as file:
            info = json.load(file)
        if info.get("hotspot") == "trust" and server in ("10.42.0.1", "192.168.42.1") or info.get("private") == "codes":
            return "codes"
        return "admin" if info["kind"] == "off" or info.get("private") == "admin" else "https"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "admin"


def minutes(default=720):
    """How long a sign-in lasts without being used."""
    try:
        with open(LIMITS, encoding="utf-8") as file:
            return int(json.load(file)["minutes"])
    except (OSError, ValueError, KeyError, TypeError):
        return default
