"""The kit's accounts, lockouts for wrong codes, and the access log.

The kit works without an account. nginx asks /check before every admin page, and this decides which account may open it. The password stays in nginx's own file, and nginx checks it.
This runs apart from Messages, so the admin pages keep working if Messages stops."""
from base64 import b64encode
from contextlib import closing
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
from threading import RLock, Thread
import time
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

from flask import Flask, abort, jsonify, make_response, redirect, render_template_string, request
from waitress import serve

import kit_guard

log = logging.getLogger("kit-login")
STATE = Path(os.environ.get("KIT_LOGIN_STATE", "/var/lib/kit-login"))
SOCKET = os.environ.get("KIT_LOGIN_SOCKET", "/run/kit-login/http.sock")
LIMITS = Path(os.environ.get("KIT_LOGIN_LIMITS", "/run/kit-login/limits.json"))
USERS = Path(os.environ.get("KIT_LOGIN_USERS", "/etc/nginx/.kiwix-users"))
ASK = os.environ.get("KIT_LOGIN_ASK", "http://127.0.0.1/_kit/password")
STAY = {15: "15 minutes", 60: "1 hour", 240: "4 hours", 720: "12 hours", 1440: "1 day", 10080: "7 days", 43200: "30 days"}
DAY = 86400
TRIES, WINDOW = 5, 600                       # Five wrong tries in ten minutes lock a device out
LOCKS, MEMORY = (900, 3600), 7 * DAY         # 15 minutes, then 1 hour. The third time in 7 days, an admin has to allow it
FLOOD, PAUSE = 40, 600                       # This many wrong codes from all devices together stop new codes for a while
PEOPLE, SHORT = 30, 12                       # Most extra admins, and the fewest characters in a password
PLACES = {                                   # What the access log calls the page a change was sent to. The first match counts
    "/manager/add/": "Upload to the kit", "/manager/care/": "Backup, updates & power",
    "/manager/network": "Networks", "/manager/https": "HTTPS & certificate", "/manager/tv": "Live TV", "/manager/videos": "Video library", "/manager/maps": "Maps", "/manager/library": "Library", "/manager/downloads": "Downloads",
    "/manager/board": "Message board", "/radio/api/recordings/delete": "Deleted a recording", "/radio/": "Radio", "/manager/clock": "Clock", "/manager/archives": "Library archives"}
# What an admin account can be allowed to do. The main account (the kit's owner) can do everything, and only it hands these out
AREAS = {
    "radio": ("Radio", "Delete recordings, change saved stations, and lock the controls."),
    "messages": ("Messages & board", "Read every message, manage access codes and alerts, and moderate the board."),
    "lora": ("LoRa radios & channels", "Connect and set up radios, change or erase other radios that allow it, create and link channels, and hand out phone apps. They can read every message too."),
    "tv": ("TV", "Add tuners and channel lists, and choose who can watch."),
    "videos": ("Videos", "Add, sync and delete videos."),
    "maps": ("Maps", "Add and remove maps, and set the satellite receiver."),
    "library": ("Library & files", "Add, switch and remove archives and shared files."),
    "look": ("Look & hardware", "Colors and themes, the fan, pins, and the battery monitor."),
    "network": ("Networks & HTTPS", "Where the kit is open, its Wi-Fi password, its certificate, its clock source, and linked kits."),
    "care": ("Backups, updates & power", "Back up, restore, install software, and turn the kit off."),
    "log": ("Audit log & lockouts", "See who did what and who signed in, let locked-out devices try again, and sign devices out.")}
POWERFUL = ("network", "care")               # With these, someone could take over the whole kit. The page says so
CONTENT, RADIOS = ("videos", "maps", "library"), ("messages", "lora")
# Which permission each admin address needs: one of those named, "admin" (any admin) or "account" (anyone signed in). A name that ends in / covers
# what is below it. The first match counts. An address that is not here is only for the owner and admins with every permission.
DOORS = [
    ("/manager/sign-in/", "account"), ("/manager/audit/", ("log",)),
    ("/manager/", "admin", "exact"), ("/manager/admin.js", "admin"), ("/manager/dashboard.js", "admin"), ("/manager/wiki/", "admin"), ("/manager/mesh/jobs.json", "admin"),
    ("/manager/downloads/", CONTENT), ("/manager/add/", CONTENT), ("/manager/mesh/add", CONTENT), ("/manager/mesh/add/", CONTENT), ("/manager/mesh/add.json", CONTENT),      # Messages checks the kind of file too
    ("/manager/archives/", ("library",)), ("/manager/library/", ("library",)), ("/manager/maps/", ("maps",)), ("/manager/videos/", ("videos",)), ("/manager/tv/", ("tv",)),
    ("/manager/board/", ("messages",)), ("/manager/pins/", ("look",)),
    ("/manager/network/", ("network",)), ("/manager/https/", ("network",)), ("/manager/connect/", ("network",)), ("/manager/kits/", ("network",)),
    ("/manager/care/", ("care",)), ("/manager/backups/", ("care",)),
    *((f"/manager/mesh/{name}", ("care",)) for name in ("care", "care.json", "care/upload", "power", "power.json")),
    *((f"/manager/mesh/{name}", ("network",)) for name in ("network", "network.json", "clock", "https", "connect", "kits", "kits.json")),
    *((f"/manager/mesh/{name}", ("look",)) for name in ("look", "look.json", "pins", "pins.json")),
    *((f"/manager/mesh/{name}", ("messages",)) for name in ("seen", "code", "code-show", "account", "sending", "delete/", "alerts")),
    *((f"/manager/mesh/{name}", ("lora",)) for name in ("setup", "remote", "radio", "pair", "home", "name", "core", "bridge", "track", "flash", "channel", "apps", "apps/upload", "sdr-link")),
    ("/manager/mesh/", RADIOS, "exact"), *((f"/manager/mesh/{name}", RADIOS) for name in ("state.json", "radios/", "radios.json", "survey/", "survey.json", "survey", "ask", "send", "option", "qr.svg", "listen", "listen.json"))]
PAGES = ["/manager/", "/manager/mesh/", "/manager/kits/", "/manager/tv/", "/manager/add/", "/manager/downloads/", "/manager/maps/", "/manager/videos/", "/manager/archives/", "/manager/library/", "/manager/connect/", "/manager/network/",
         "/manager/https/", "/manager/care/", "/manager/pins/", "/manager/wiki/", "/manager/sign-in/", "/manager/audit/"]
# Main controls that everyone may use until an admin with that permission, or the owner, says otherwise
CONTROLS = {"radio": "Radio: change the station and record", "tv": "TV: watch and change channels", "lora": "LoRa listening with the SDR"}
LEVELS = {"everyone": "Everyone", "accounts": "Accounts, and the kit’s own screen", "admins": "Only admins with this permission", "off": "Nobody"}
SHARED = {"radio": ("radio", "lora"), "lora": ("lora", "radio"), "tv": ("tv",)}      # Apps that cannot run side by side: an override of one closes the others
KINDS = {"admin": "Administration", "code": "Messages access code", "board": "Message board code"}
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
lock = RLock()


# ---------- storage ----------
def connect():
    db = sqlite3.connect(STATE / "login.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    return db


def prepare():
    with closing(connect()) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (key TEXT PRIMARY KEY, name TEXT NOT NULL, client TEXT NOT NULL, device TEXT NOT NULL,
                password TEXT NOT NULL, keep INTEGER NOT NULL, first REAL NOT NULL, last REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS locks (client TEXT PRIMARY KEY, wrong TEXT NOT NULL, times TEXT NOT NULL, until REAL NOT NULL, held INTEGER NOT NULL,
                kind TEXT NOT NULL, device TEXT NOT NULL, last REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, client TEXT NOT NULL, device TEXT NOT NULL,
                kind TEXT NOT NULL, what TEXT NOT NULL, target TEXT NOT NULL, alert INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS people (name TEXT PRIMARY KEY COLLATE NOCASE, password TEXT NOT NULL, added REAL NOT NULL, added_by TEXT NOT NULL, last REAL NOT NULL);
        """)
        if "who" not in [row["name"] for row in db.execute("PRAGMA table_info(log)")]:          # Which admin
            db.execute("ALTER TABLE log ADD COLUMN who TEXT NOT NULL DEFAULT ''")
        if "sort" not in [row["name"] for row in db.execute("PRAGMA table_info(log)")]:
            db.execute("ALTER TABLE log ADD COLUMN sort TEXT NOT NULL DEFAULT ''")
            for row in db.execute("SELECT id, kind, what, client, device, who FROM log").fetchall():
                db.execute("UPDATE log SET sort = ? WHERE id = ?", (sort_of(row["kind"], row["what"], row["client"], row["device"], row["who"]), row["id"]))
        db.execute("CREATE INDEX IF NOT EXISTS log_at ON log(at)")
        if "kind" not in [row["name"] for row in db.execute("PRAGMA table_info(people)")]:      # Accounts from before this were all full admins, and stay so
            db.execute("ALTER TABLE people ADD COLUMN kind TEXT NOT NULL DEFAULT 'admin'")
            db.execute("ALTER TABLE people ADD COLUMN rights TEXT NOT NULL DEFAULT '*'")
        db.execute("CREATE TABLE IF NOT EXISTS controls (app TEXT PRIMARY KEY, level TEXT NOT NULL, by TEXT NOT NULL, at REAL NOT NULL, held INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS overrides (app TEXT PRIMARY KEY, by TEXT NOT NULL, at REAL NOT NULL, until REAL NOT NULL)")      # until 0: no end
    tidy_overrides()
    share()


def stay():
    with closing(connect()) as db:
        row = db.execute("SELECT value FROM settings WHERE name = 'minutes'").fetchone()
    return int(row["value"]) if row else 10080


def share():
    """For the kit's other services: how long sign-ins last, and who may use the main controls."""
    with closing(connect()) as db:
        levels = {app: control(db, app)["level"] for app in CONTROLS}
        now = {app: "held" if holding(db, app) else level for app, level in levels.items()}      # "held": an admin's override. Only the sign-in service knows whose
        over = {row["app"]: row["until"] for row in overrides(db)}
    temp = LIMITS.with_suffix(".new")
    temp.write_text(json.dumps({"minutes": stay(), "controls": now, "normal": levels, "overrides": over}))
    os.chmod(temp, 0o644)
    os.replace(temp, LIMITS)


def note(db, client, device, kind, what, target="", alert=False, who=""):
    sort = sort_of(kind, what, client, device, who)
    db.execute("INSERT INTO log(at, client, device, kind, what, target, alert, who, sort) VALUES (?,?,?,?,?,?,?,?,?)",
               (time.time(), client[:60], device[:60], kind, what, target[:120], int(alert), who[:64], sort))
    for sorts, days, most in KEEP:                            # Each has its own limit, so nobody can push changes out of the log with many wrong codes
        if sort in sorts:
            marks = ",".join("?" * len(sorts))
            db.execute(f"DELETE FROM log WHERE sort IN ({marks}) AND (at < ? OR id <= (SELECT id FROM log WHERE sort IN ({marks}) ORDER BY id DESC LIMIT 1 OFFSET {most}))", (*sorts, time.time() - days * DAY, *sorts))


SORTS = {"change": "Changes", "account": "Accounts & access", "sign": "Sign-ins", "code": "Access codes used", "bad": "Wrong tries & lockouts", "kit": "The kit itself", "user": "Files sent in"}
KEEP = ((("change", "account", "kit"), 365, 20000), (("sign",), 90, 5000), (("code", "bad", "user"), 90, 5000))      # Days, and the most entries


def sort_of(kind, what, client, device, who):
    """Which part of the audit log an entry belongs to."""
    if what.startswith(("Wrong", "Locked", "New codes paused")):
        return "bad"
    if what in ("Signed in", "Logged out") or what.startswith("Signed out"):
        return "sign"
    if what == "Sent in a file":
        return "user"
    if what == "Opened":
        return "code"
    if what.startswith(("Added an admin", "Added a basic", "Changed what an account", "Set a new password", "Removed an account", "Changed their own", "Allowed by", "Changed who can use", "Changed how long", "Opened a channel for an account", "Took a channel back")) or "override" in what:
        return "account"
    return "kit" if client == "The kit itself" and not device and not who else "change"


# ---------- what an account may do ----------
def owner(name):
    return name in main_names()


def rights(db, name):
    """The areas this account manages. Nothing for a basic account, or one that is gone."""
    if owner(name):
        return list(AREAS)
    row = person(db, name)
    if not row or row["kind"] != "admin":
        return []
    return list(AREAS) if row["rights"] == "*" else [area for area in AREAS if area in row["rights"].split(",")]


def account_id(db, name):
    """Stays the same for one account, and is never used again after it is removed."""
    row = person(db, name) if name else None
    return f"{row['name'].casefold()}@{int(row['added'] * 1000)}" if row else "owner:" + name.casefold() if owner(name) else ""


def whole(db, name):
    """The owner, or an admin with every permission."""
    row = person(db, name)
    return owner(name) or bool(row) and row["kind"] == "admin" and row["rights"] == "*"


def is_admin(db, name):
    row = person(db, name)
    return owner(name) or bool(row) and row["kind"] == "admin"


def door(path):
    for rule in DOORS:
        if path == rule[0] or len(rule) < 3 and rule[0].endswith("/") and path.startswith(rule[0]):
            return rule[1]
    return None


def may_open(db, name, address):
    """Does this account reach this admin address? Anything unusual in the address is refused, so nobody gets past a rule by writing it differently."""
    if whole(db, name):
        return True
    path = unquote(address.split("?")[0].split("#")[0])
    if "%" in path or "\\" in path or ";" in path or "//" in path or "/./" in path or "/../" in path or path.endswith(("/.", "/..")) or not path.isprintable():
        return False
    need = door(path)
    if need == "account":
        return True
    return need == "admin" and is_admin(db, name) or isinstance(need, tuple) and any(area in need for area in rights(db, name))


def control(db, app):
    row = db.execute("SELECT * FROM controls WHERE app = ?", (app,)).fetchone()
    return dict(row) if row else {"app": app, "level": "everyone", "by": "", "at": 0, "held": 0}


def overrides(db):
    """Admins who said that they use something for a critical service."""
    return [row for row in db.execute("SELECT * FROM overrides ORDER BY at") if not row["until"] or row["until"] > time.time()]


def holding(db, app):
    """The override that decides about this app now, if there is one."""
    return next((row for row in overrides(db) if app in SHARED[row["app"]]), None)


def may_use(db, app, name, here):
    """The main controls of an app right now. During an override, only the admin who started it has them."""
    held = holding(db, app)
    if held:
        return bool(name) and held["by"] == name and held["app"] == app and app in rights(db, name)
    return may_normally(db, app, name, here)


def tidy_overrides():
    """Ends overrides whose time is up, or whose admin may not do this any more."""
    with lock, closing(connect()) as db, db:
        gone = [row for row in db.execute("SELECT * FROM overrides").fetchall() if row["until"] and row["until"] <= time.time() or row["app"] not in rights(db, row["by"])]
        for row in gone:
            db.execute("DELETE FROM overrides WHERE app = ?", (row["app"],))
            note(db, "The kit itself", "", "admin", "Ended an override", f"{title(row['app'])}: " + ("the time was up" if row["app"] in rights(db, row["by"]) else "the account lost this permission"), who=row["by"])
    return bool(gone)


def watch_overrides():
    while True:
        time.sleep(2)
        try:
            if tidy_overrides():
                share()
        except Exception:
            logging.getLogger("kit-login").exception("Overrides")


def title(app):
    return {"radio": "Radio", "tv": "TV", "lora": "LoRa listening"}[app]


def length(minutes):
    return "until it is turned off" if not minutes else f"{minutes} minutes" if minutes < 120 else f"{minutes / 60:g} hours"


def told(db, name):
    """The overrides, as pages show them. Only someone with an account learns whose they are."""
    found = []
    for row in overrides(db):
        mine = bool(name) and row["by"] == name
        found.append({"app": row["app"], "apps": SHARED[row["app"]], "by": row["by"] if name else "", "mine": mine, "left": max(0, round(row["until"] - time.time())) if row["until"] else None,
                      "take": bool(name) and not mine and row["app"] in rights(db, name) and (owner(name) or not owner(row["by"])), "end": mine or bool(name) and owner(name)})
    return found


def override(db, me, who, ask):
    """Hold an app for a critical service. Nobody else can interrupt it, until the time is up or it is ended. Returns an answer if someone else holds it."""
    app, minutes = ask.get("app"), ask.get("minutes")
    if not isinstance(app, str) or app not in CONTROLS or type(minutes) is not int or not 0 <= minutes <= 10080:
        abort(400, "Choose how long the override lasts.")
    if app not in rights(db, me):
        abort(403, "Your account does not manage this.")
    if control(db, app)["level"] == "off":
        abort(400, title(app) + " is off. Change that first, under Who can use the controls.")
    for other in SHARED[app]:
        if other != app and control(db, other)["level"] == "admins" and other not in rights(db, me):
            abort(403, f"{title(other)} uses the same receiver, and only its admins may use it now. Ask one of them, or the kit’s owner.")
    there = [row for row in overrides(db) if row["app"] in SHARED[app]]
    for row in there:
        if row["by"] == me:
            continue
        if owner(row["by"]) and not owner(me):
            abort(403, "The kit’s owner has an override on. Only they can end it.")
        if row["app"] not in rights(db, me):
            abort(403, f"{row['by']} has an override on for {title(row['app'])}, and your account does not manage that.")
        if ask.get("take") is not True:
            return jsonify(error=f"{row['by']} has an override on for {title(row['app'])}.", by=row["by"], app=row["app"], left=max(0, round(row["until"] - time.time())) if row["until"] else None), 409
    for row in there:
        db.execute("DELETE FROM overrides WHERE app = ?", (row["app"],))
    db.execute("REPLACE INTO overrides VALUES (?,?,?,?)", (app, me, time.time(), time.time() + minutes * 60 if minutes else 0))
    others = [row["by"] for row in there if row["by"] != me]
    note(db, who, device(), "admin", "Took over an override" if others else "Changed an override" if there else "Started an override", f"{title(app)}: {length(minutes)}" + (f". It was {others[0]}’s" if others else ""), who=me)


def release(db, me, who, ask):
    row = db.execute("SELECT * FROM overrides WHERE app = ?", (str(ask.get("app")),)).fetchone()
    if not row:
        return                                               # It ended by itself a moment ago
    if row["by"] != me and not owner(me):
        abort(403, "Only the admin who started it, or the kit’s owner, can end this.")
    db.execute("DELETE FROM overrides WHERE app = ?", (row["app"],))
    note(db, who, device(), "admin", "Ended an override", title(row["app"]) + ("" if row["by"] == me else f". It was {row['by']}’s"), who=me)


def may_normally(db, app, name, here):
    """The main controls of an app without an override. name: the account, or nothing. here: the kit's own screen."""
    level = control(db, app)["level"]
    return level == "everyone" or level == "accounts" and bool(name or here) or level == "admins" and bool(name) and app in rights(db, name)


# ---------- who is asking ----------
def one_device(address):
    """An IPv6 device can use any address in its /64, so those count as one."""
    try:
        found = ipaddress.ip_address(address)
        found = getattr(found, "ipv4_mapped", None) or found
        return str(ipaddress.ip_network(f"{found}/64", strict=False)) if found.version == 6 and not found.is_loopback else str(found)
    except ValueError:
        return "unknown"


def client():
    return one_device(request.headers.get("X-Kit-Client", ""))


def local():
    """A browser on the kit itself: its connection starts at the address it goes to. nginx sets both, so visitors cannot fake them."""
    here, there = request.headers.get("X-Kit-Client", ""), request.headers.get("X-Kit-Server", "")
    return bool(here) and here == there


def plain():
    """Another device on an unencrypted link. nginx sets these headers. Questions from the kit's own services have none."""
    return bool(request.headers.get("X-Kit-Client")) and request.headers.get("X-Kit-Scheme") != "https" and not local()


def refused():
    """No sign-in over a link that others can read, unless an admin allowed it or HTTPS is off. nginx already moves these; this is the second lock."""
    return plain() and kit_guard.plain_rule(request.headers.get("X-Kit-Server", "")) == "https"


def device(agent=None):
    """A few words such as "Chrome on Android", so people can recognize a device."""
    agent = request.headers.get("User-Agent", "") if agent is None else agent
    first = lambda pairs, other: next((name for mark, name in pairs if mark in agent), other)
    browser = first((("Edg", "Edge"), ("OPR", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"),
                     ("Chrome", "Chrome"), ("Safari", "Safari"), ("curl", "curl"), ("python", "a script"), ("Python", "a script")), "Unknown browser")
    system = first((("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("CrOS", "ChromeOS"), ("Linux", "Linux")), "")
    return browser + (" on " + system if system else "")


# ---------- wrong codes ----------
def lock_text(row):
    if row["held"]:
        return "This device is locked out after repeated wrong tries. Ask the kit’s admin to allow it."
    left = max(1, round((row["until"] - time.time()) / 60 + .49))
    return f"Too many wrong tries. This device can try again in {left} minute{'s' if left > 1 else ''}."


def blocked(db, who, kind):
    row = db.execute("SELECT * FROM locks WHERE client = ?", (who,)).fetchone()
    if row and (row["held"] or row["until"] > time.time()):
        return lock_text(row)
    if kind != "admin" and flooded(db) >= FLOOD:           # Admins can still sign in, so nobody can lock them out this way
        return "The kit is getting too many wrong codes, so it takes no new codes for a few minutes. People who are signed in are not affected."
    return ""


def flooded(db):
    return db.execute("SELECT COUNT(*) FROM log WHERE what = 'Wrong code' AND at > ?", (time.time() - PAUSE,)).fetchone()[0]


def wrong(db, who, kind, target, seen):
    now = time.time()
    row = db.execute("SELECT * FROM locks WHERE client = ?", (who,)).fetchone()
    tries = [t for t in json.loads(row["wrong"]) if t > now - WINDOW] if row else []
    times = [t for t in json.loads(row["times"]) if t > now - MEMORY] if row else []
    tries.append(now)
    note(db, who, seen, kind, "Wrong password" if kind == "admin" else "Wrong code", target)
    until, held = 0, 0
    if len(tries) >= TRIES:
        tries, times = [], [*times, now]
        if len(times) > len(LOCKS):
            held = 1
            note(db, who, seen, kind, "Locked out until an admin allows it", f"{len(times)} lockouts in 7 days", True)
        else:
            until = now + LOCKS[len(times) - 1]
            note(db, who, seen, kind, f"Locked out for {'1 hour' if len(times) > 1 else '15 minutes'}", f"{TRIES} wrong tries", True)
    db.execute("REPLACE INTO locks VALUES (?,?,?,?,?,?,?,?)", (who, json.dumps(tries), json.dumps(times), until, held, kind, seen, now))
    db.execute("DELETE FROM locks WHERE held = 0 AND last < ?", (now - MEMORY,))
    if kind != "admin" and flooded(db) == FLOOD:
        note(db, "Many devices", "", kind, "New codes paused for 10 minutes", f"{FLOOD} wrong codes in 10 minutes", True)
    row = db.execute("SELECT * FROM locks WHERE client = ?", (who,)).fetchone()
    return lock_text(row) if held or until else ""


@app.post("/guard")
def guard():
    """For the kit's own services. nginx never passes visitors here."""
    ask = request.get_json()
    who, kind = one_device(str(ask.get("client", ""))), ask.get("kind")
    if kind not in KINDS:
        abort(400)
    with lock, closing(connect()) as db, db:
        if "right" not in ask:
            return jsonify(blocked=blocked(db, who, kind))
        seen, target = device(str(ask.get("device", ""))), str(ask.get("target", ""))
        if ask["right"]:
            db.execute("UPDATE locks SET wrong = '[]' WHERE client = ? AND held = 0", (who,))
            note(db, who, seen, kind, "Opened", target)
            return jsonify(blocked="")
        if ask.get("local"):                                 # The kit's own screen is never locked out
            note(db, "The kit itself", seen, kind, "Wrong code", target)
            return jsonify(blocked="")
        return jsonify(blocked=wrong(db, who, kind, target, seen))


@app.get("/people")
def everybody():
    """For the kit's own services: the accounts that the owner added. nginx never passes visitors here."""
    with lock, closing(connect()) as db:
        return jsonify([{"id": account_id(db, row["name"]), "name": row["name"], "rights": rights(db, row["name"])} for row in db.execute("SELECT * FROM people ORDER BY name")])


@app.post("/noted")
def noted():
    """A change that another of the kit's services made for an admin. nginx never passes visitors here."""
    ask = {key: str(value) for key, value in request.get_json().items()}
    with lock, closing(connect()) as db, db:
        where, seen = one_device(ask["client"]) if ask["client"] else "The kit itself", device(ask["device"]) if ask["device"] else ""
        last = db.execute("SELECT at, what, target FROM log WHERE who = ? AND client = ? ORDER BY id DESC LIMIT 1", (ask["who"][:64], where)).fetchone()
        if not last or (last["what"], last["target"]) != (ask["what"][:80], ask["target"][:120]) or time.time() - last["at"] > 120:      # The same again within two minutes is one entry
            note(db, where, seen, "admin", ask["what"][:80], ask["target"], who=ask["who"])
    return jsonify(ok=True)


@app.get("/news")
def news():
    """Lockouts since the last question, for popups and phone alerts."""
    after = request.args.get("after", -1, type=int)
    with closing(connect()) as db:
        last = db.execute("SELECT COALESCE(MAX(id), 0) FROM log").fetchone()[0]
        rows = [] if after < 0 else db.execute("SELECT * FROM log WHERE id > ? AND alert = 1 ORDER BY id LIMIT 20", (after,)).fetchall()
        waiting = db.execute("SELECT COUNT(*) FROM locks WHERE held = 1").fetchone()[0]
    return jsonify(last=last, waiting=waiting, news=[{"client": r["client"], "device": r["device"], "kind": KINDS[r["kind"]], "what": r["what"]} for r in rows])


# ---------- sign-in ----------
def clear_ended(db):
    """Sign-ins past their time. Also before the limit changes, so a longer one does not bring them back."""
    now, limit = time.time(), stay() * 60
    db.execute("DELETE FROM sessions WHERE last < CASE keep WHEN 1 THEN ? ELSE ? END OR first < ?", (now - limit, now - min(limit, 3600), now - 90 * DAY))
    for row in db.execute("SELECT key, name, password FROM sessions").fetchall():
        if row["password"] != stamp(db, row["name"]):
            db.execute("DELETE FROM sessions WHERE key = ?", (row["key"],))


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_now():
    """Changes with the password file, so a new password signs everyone out."""
    try:
        return hashlib.sha256(USERS.read_bytes()).hexdigest()
    except OSError:
        return "unreadable"


def main_names():
    """The main account is in the website's own password file. Only the kit's own keyboard can reset it, so nobody can lock its owner out."""
    try:
        return [line.split(":")[0] for line in USERS.read_text().splitlines() if ":" in line]
    except OSError:
        return []


def person(db, name):
    return db.execute("SELECT * FROM people WHERE name = ?", (name,)).fetchone()


def stamp(db, name):
    """Changes with this account's password, or when the account is gone, so its sign-ins end."""
    row = person(db, name)
    return hashlib.sha256(("person " + row["password"]).encode()).hexdigest() if row else password_now() if name in main_names() else "gone"


def scramble(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def cookie_name():
    return "kit_admin_s" if request.headers.get("X-Kit-Scheme") == "https" else "kit_admin"


def session(db, touch=False):
    token = request.cookies.get(cookie_name(), "")
    row = db.execute("SELECT * FROM sessions WHERE key = ?", (digest(token),)).fetchone() if token else None
    if not row:
        return None
    if refused():                                            # It just crossed the network unencrypted, so it ends here
        db.execute("DELETE FROM sessions WHERE key = ?", (row["key"],))
        return None
    now, limit = time.time(), stay() * 60
    if row["password"] != stamp(db, row["name"]) or now - row["last"] > (limit if row["keep"] else min(limit, 3600)) or now - row["first"] > 90 * DAY:
        db.execute("DELETE FROM sessions WHERE key = ?", (row["key"],))
        return None
    if touch and now - row["last"] > 30:
        db.execute("UPDATE sessions SET last = ?, client = ? WHERE key = ?", (now, client(), row["key"]))
    return row


def same_site():
    """A page from somewhere else, or from another service on the kit, may not act with this sign-in."""
    origin = request.headers.get("Origin")
    return not origin or urlsplit(origin).netloc.lower() == request.headers.get("X-Kit-Host", "").lower()


@app.get("/check")
def check():
    if request.args.get("here") and local():                 # Pages that need no sign-in on the kit's own screen
        return "", 204
    method = request.headers.get("X-Kit-Method", "GET")
    if method not in ("GET", "HEAD") and not same_site():
        return "", 403
    used = method not in ("GET", "HEAD") or "text/html" in request.headers.get("Accept", "")      # Not pages that refresh themselves
    with lock, closing(connect()) as db, db:
        row, address = session(db, used), request.headers.get("X-Kit-Uri", "")
        if not row:
            return "", 401
        if not (may_open(db, row["name"], address) if address else is_admin(db, row["name"])):      # The kit's own services ask without an address
            return "", 403
        if method not in ("GET", "HEAD"):
            changed(db, row, address.split("?")[0])
        return "", 204


@app.get("/who")
def who_is_it():
    """For the web server and the kit's own services: the account behind this request, and what it may use. Always answers, also without an account."""
    with lock, closing(connect()) as db, db:
        sent, address = request.headers.get("X-Kit-Method", "GET") not in ("GET", "HEAD"), request.headers.get("X-Kit-Uri", "")
        row = session(db, sent) if not sent or same_site() else None
        name, here = row["name"] if row else "", local()
        if row and sent and address.startswith("/radio/api/") and may_use(db, "radio", name, here):
            changed(db, row, address.split("?")[0])
        found = {"name": name, "id": account_id(db, name), "admin": bool(name) and is_admin(db, name), "rights": rights(db, name) if name else [], "may": [app for app in CONTROLS if may_use(db, app, name, here)],
                 "normal": [app for app in CONTROLS if may_normally(db, app, name, here)],
                 "levels": {app: control(db, app)["level"] for app in CONTROLS}}
    answer = jsonify(found)
    answer.headers.update({"X-Kit-Account": quote(name), "X-Kit-Rights": ",".join(found["rights"]), "X-Kit-May": ",".join(found["may"])})
    return answer


@app.post("/adopt")
def adopt():
    """A lock that an app kept by itself before accounts had permissions. Only the first one counts. nginx never passes visitors here."""
    ask = request.get_json()
    if ask.get("app") not in CONTROLS or ask.get("level") not in LEVELS:
        abort(400)
    with lock, closing(connect()) as db, db:
        db.execute("INSERT OR IGNORE INTO controls VALUES (?,?,?,?,0)", (ask["app"], ask["level"], "", time.time()))
    share()
    return jsonify(ok=True)


def changed(db, row, path):
    """The access log names who changed something and on which page. Many requests in a row, such as an upload, make one entry."""
    if path.startswith(("/manager/sign-in/", "/manager/mesh/")):      # They write their own, more exact entries
        return
    place, where = next((name for start, name in PLACES.items() if path.startswith(start)), path), "The kit itself" if local() else client()
    last = db.execute("SELECT id, at FROM log WHERE what = 'Changed something' AND who = ? AND target = ? AND client = ? ORDER BY id DESC LIMIT 1", (row["name"], place, where)).fetchone()
    if not last or time.time() - last["at"] > 120:
        note(db, where, device(), "admin", "Changed something", place, who=row["name"])


@app.get("/wall")
def wall():
    """What someone sees instead of an admin page: the sign-in form, or an error if a page's script asked."""
    address = request.headers.get("X-Kit-Uri", "/manager/")
    if request.headers.get("X-Kit-Method", "GET") == "GET" and "text/html" in request.headers.get("Accept", ""):
        return redirect("/login/?next=" + quote(address, safe="/"))
    return jsonify(error="Your sign-in has ended. Reload this page to sign in again."), 401


REFUSED = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Not for this account</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/home-button.css"><link rel="stylesheet" href="/login/login.css"></head><body><main class="shell">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a></p><h1>Not for this account</h1><p class="intro">You are signed in as {{ name }}, and this account cannot open that page.</p></div></header>
<section class="panel"><p>The kit’s owner can change what your account may do. Everything else on the kit works as usual.</p><p>{% if admin %}<a href="/manager/">Kit Administration</a> · {% endif %}<a href="/manager/sign-in/">Your account</a> · <a href="/">Kit Home</a></p></section></main></body></html>"""


@app.get("/refused")
def refused_page():
    """What a signed-in account sees where it has no permission."""
    with lock, closing(connect()) as db, db:
        row = session(db)
        name, boss = (row["name"], is_admin(db, row["name"])) if row else ("", False)
        if row and may_open(db, name, request.headers.get("X-Kit-Uri", "")):      # Something else refused it, such as a request from another site
            row = None
    if row and request.headers.get("X-Kit-Method", "GET") == "GET" and "text/html" in request.headers.get("Accept", ""):
        return render_template_string(REFUSED, name=name, admin=boss), 403
    return jsonify(error=f"{name} does not have permission for this. The kit’s owner can allow it." if row else "That did not work. Reload the page and try again."), 403


def next_page(value):
    """Only pages of this kit."""
    good = value.startswith("/") and not value.startswith("/login") and "\\" not in value and "//" not in value and value.isprintable() and len(value) < 300
    return value if good else "/manager/"


def landing(db, name, target):
    """Someone without admin pages goes to the homepage instead of a page that refuses them."""
    return "/" if target.startswith("/manager/") and not may_open(db, name, target) and not is_admin(db, name) else target


FORM = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sign in · Survival Kit</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/home-button.css"><link rel="stylesheet" href="/login/login.css"></head><body><main class="shell">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / ACCOUNT</p><h1>Sign in</h1><p class="intro">You can use the kit without an account. Sign in to manage it, or to use controls that are kept for accounts.</p></div></header>
{% if plain %}<p class="panel sign-in-error" role="alert"><strong>This link is not encrypted.</strong> Others on this network can read your password. Sign in on the kit’s own screen if you can.</p>{% endif %}<form class="panel sign-in" method="post" action="/login/">{% if error %}<p class="sign-in-error" role="alert">{{ error }}</p>{% endif %}
<input type="hidden" name="next" value="{{ next }}">
<label>Username <input name="name" maxlength="64" autocomplete="username" autocapitalize="none" spellcheck="false" value="{{ name }}" required{% if not name %} autofocus{% endif %}></label>
<label>Password <input name="password" type="password" maxlength="256" autocomplete="current-password" required{% if name %} autofocus{% endif %}></label>
<label class="tick"><input type="checkbox" name="keep" value="1" checked> Keep me signed in on this device</label>
<p class="muted">You are signed out after {{ stay }} without use. Untick this on a device that other people use: then it ends when the browser closes, or after {{ short }} without use.</p>
<button class="primary">Sign in</button>
<details><summary>Forgot the password?</summary><p>At the kit itself, press Ctrl+Alt+F3, sign in, and run <code>sudo kit-admin-reset-password</code>.</p></details></form></main></body></html>"""


def form(error="", status=200, name="", target="/manager/"):
    limit = stay()
    page = make_response(render_template_string(FORM, plain=plain(), error=error, name=name, next=target, stay=STAY.get(limit, f"{limit} minutes"), short=STAY.get(min(limit, 60))), status)
    return page


def account(name, password):
    """The name of the account that this name and password belong to, or an empty text."""
    with closing(connect()) as db:
        row = person(db, name)
    if row and name not in main_names():
        return row["name"] if password and hmac.compare_digest(scramble(password, row["password"].split("$")[0]), row["password"]) else ""
    return name if password_right(name, password) else ""


def password_right(name, password):
    """nginx checks the main account's password against its own file."""
    if not name or ":" in name or not password:
        return False
    try:
        with urlopen(Request(ASK, headers={"Authorization": "Basic " + b64encode(f"{name}:{password}".encode()).decode()}), timeout=5) as answer:
            return answer.status == 204
    except HTTPError as error:
        if error.code == 401:
            return False
        raise


@app.get("/login/")
def show():
    if refused():
        return redirect("/secure/?to=/login/")
    target = next_page(request.args.get("next", ""))
    with lock, closing(connect()) as db, db:
        if row := session(db):
            return redirect(landing(db, row["name"], target))
        error = "" if local() else blocked(db, client(), "admin")
    return form(error, target=target)


@app.post("/login/")
def sign_in():
    if not same_site():
        abort(403)
    if refused():
        abort(403, "This link is not encrypted. Sign in at the kit’s https:// address.")
    name, target = request.form.get("name", "").strip()[:64], next_page(request.form.get("next", ""))
    who = "The kit itself" if local() else client()
    with lock:                                               # One at a time, so many tries at once cannot slip past the limit
        with closing(connect()) as db, db:
            error = "" if local() else blocked(db, who, "admin")
        if error:
            return form(error, 429, name, target)
        try:
            right = account(name, request.form.get("password", "")[:256])
        except OSError as problem:
            log.warning("The password could not be checked: %s", problem)
            return form("The kit could not check the password. Try again in a minute.", 503, name, target)
        with closing(connect()) as db, db:
            if not right:
                if local():
                    note(db, who, device(), "admin", "Wrong password", target, who=name)
                    error = ""
                else:
                    error = wrong(db, who, "admin", target, device())
                return form(error or "The username or password is not right.", 429 if error else 403, name, target)
            db.execute("UPDATE locks SET wrong = '[]' WHERE client = ? AND held = 0", (who,))
            token, keep, now = secrets.token_urlsafe(32), request.form.get("keep") == "1", time.time()
            clear_ended(db)
            db.execute("DELETE FROM sessions WHERE key = ?", (digest(request.cookies.get(cookie_name(), "")),))
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?)", (digest(token), right, who, device(), stamp(db, right), int(keep), now, now))
            db.execute("UPDATE people SET last = ? WHERE name = ?", (now, right))
            note(db, who, device(), "admin", "Signed in", "Stays signed in" if keep else "Until the browser closes", who=right)
            target = landing(db, right, target)
    answer = redirect(target, 303)
    answer.set_cookie(cookie_name(), token, max_age=90 * DAY if keep else None, httponly=True, samesite="Lax", secure=cookie_name() == "kit_admin_s", path="/")
    return answer


@app.post("/login/out")
def sign_out():
    if not same_site() or request.headers.get("X-Kit-Request") != "1":
        abort(403)
    with lock, closing(connect()) as db, db:
        row = session(db)
        if row:
            db.execute("DELETE FROM sessions WHERE key = ?", (row["key"],))
            note(db, "The kit itself" if local() else client(), device(), "admin", "Logged out", who=row["name"])
    answer = jsonify(ok=True)
    answer.delete_cookie(cookie_name(), path="/")
    return answer


@app.get("/login/state.json")
def signed_in():
    with lock, closing(connect()) as db, db:
        row = session(db)
        name = row["name"] if row else ""
        return jsonify({"in": bool(row), "name": name, "admin": bool(row) and is_admin(db, name), "owner": bool(row) and owner(name), "rights": rights(db, name) if row else [],
                        "closed": [page for page in PAGES if not (row and may_open(db, name, page))], "may": [app for app in CONTROLS if may_use(db, app, name, local())],
                        "levels": {app: control(db, app)["level"] for app in CONTROLS}, "overrides": told(db, name)})


# ---------- admin page ----------
@app.before_request
def gate():
    if request.path.startswith("/manager/"):
        if request.headers.get("X-Kit-Admin") != "1" or request.method == "POST" and (request.headers.get("X-Kit-Request") != "1" or not same_site()):
            abort(403)


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; media-src 'self'; img-src 'self'; frame-src 'self'; "
                                                   "form-action 'self'; base-uri 'none'; frame-ancestors 'self'")
    return response


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Accounts &amp; sign-ins</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/home-button.css"><link rel="stylesheet" href="/bar/nav.css"><link rel="stylesheet" href="/login/login.css"></head><body><main class="shell">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / <a href="/manager/">ADMINISTRATION</a></p><h1>Accounts &amp; sign-ins</h1><p class="intro">Who can manage the kit, who may use its controls, and who is signed in.</p></div>{% if sees %}<a class="sign-link" href="/manager/audit/">Audit log</a>{% endif %}</header>
<p id="said" class="panel" role="status" hidden></p>
<section class="panel" id="me-box"><h2>Your account</h2><p id="me-about"></p>
<form id="own" class="sign-row" hidden><label>Current password <input id="own-old" type="password" maxlength="256" autocomplete="current-password" required></label><label>New password <input id="own-new" type="password" minlength="12" maxlength="256" autocomplete="new-password" required></label><button>Change my password</button></form></section>
<section class="panel" id="people-box" hidden><h2>Accounts</h2><p class="muted">The kit works without an account. A <strong>Basic</strong> account only signs in: it can use controls that are kept for accounts. An <strong>Admin</strong> account manages what you choose below.</p><ul id="people" class="results sign-list"></ul>
<form id="person" class="sign-person"><h3 id="person-title">Add an account</h3><div class="sign-row"><label>Username <input id="person-name" maxlength="32" autocomplete="off" autocapitalize="none" spellcheck="false" required></label><label id="person-pass">Password <input id="person-password" type="password" minlength="12" maxlength="256" autocomplete="new-password" required></label></div>
<fieldset><legend>Account type</legend><label class="tick"><input type="radio" name="kind" value="basic" checked> <span><strong>Basic</strong><small>Signs in, and changes nothing on the kit.</small></span></label><label class="tick"><input type="radio" name="kind" value="admin"> <span><strong>Admin</strong><small>Manages the parts of the kit that you choose.</small></span></label></fieldset>
<fieldset id="person-rights" hidden><legend>What this admin may manage</legend><label class="tick"><input type="checkbox" id="right-all"> <span><strong>Everything except accounts</strong><small>Also what later updates add.</small></span></label>{% for key, (name, about) in areas.items() %}<label class="tick"><input type="checkbox" name="right" value="{{ key }}"> <span><strong>{{ name }}</strong><small>{{ about }}{% if key in powerful %} <b class="bad">With this, they could take over the whole kit.</b>{% endif %}</small></span></label>{% endfor %}</fieldset>
<div class="sign-row"><button class="primary" id="person-go">Add account</button><button type="button" id="person-stop" hidden>Cancel</button></div></form></section>
<section class="panel" id="controls-box" hidden><h2>Who can use the controls</h2><p class="muted" id="controls-about"></p><ul id="controls" class="results sign-list"></ul></section>
<section class="panel" data-log><h2>Locked-out devices</h2><p class="muted">Five wrong tries in 10 minutes lock a device out for 15 minutes, then for 1 hour. The third time in 7 days, it stays locked out until you allow it here. The kit’s own screen is never locked out.</p><ul id="locked" class="results sign-list"></ul></section>
<section class="panel" data-log><h2>How long sign-ins last</h2><form id="stay" class="sign-row"><label>Sign out after <select id="minutes">{% for value, text in stay.items() %}<option value="{{ value }}">{{ text }}</option>{% endfor %}</select> without use</label><button class="primary">Save</button></form>
<p class="muted">For accounts and Messages access codes.</p></section>
<section class="panel"><h2 id="devices-title">Signed-in devices</h2><ul id="devices" class="results sign-list"></ul><button id="all-out">Sign out every other device</button></section>
<section class="panel" data-log><h2>Audit log</h2><p>Who signed in, who changed what, and which codes were wrong.</p><p><a class="sign-link" href="/manager/audit/">Open the audit log</a></p></section>
</main><script src="/login/sign-in.js"></script></body></html>"""


@app.get("/manager/sign-in/")
def page():
    with lock, closing(connect()) as db, db:
        row = session(db)
        sees = bool(row) and "log" in rights(db, row["name"])
    return render_template_string(PAGE, stay=STAY, areas=AREAS, powerful=POWERFUL, sees=sees)


AUDIT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Audit log</title>
<link rel="stylesheet" href="/maps/maps-polished.css"><link rel="stylesheet" href="/home-button.css"><link rel="stylesheet" href="/bar/nav.css"><link rel="stylesheet" href="/login/login.css"></head><body><main class="shell">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / <a href="/manager/">ADMINISTRATION</a></p><h1>Audit log</h1><p class="intro">Who did what on this kit, and when.</p></div><a class="sign-link" href="/manager/sign-in/">Accounts &amp; sign-ins</a></header>
<p id="said" class="panel" role="status" hidden></p>
<form id="filters" class="panel audit-filters"><label>Period <select id="days"><option value="1">Last 24 hours</option><option value="7" selected>Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="365">Last year</option></select></label>
<label>Show <select id="sort"><option value="">Everything</option>{% for key, name in sorts.items() %}<option value="{{ key }}">{{ name }}</option>{% endfor %}</select></label>
<label>Account <select id="who"><option value="">Anyone</option></select></label>
<label class="audit-find">Search <input id="find" type="search" maxlength="60" placeholder="Backup, network, a device or an address" autocomplete="off"></label><button type="button" id="clear" hidden>Clear filters</button></form>
<section aria-label="Summary"><ul id="tiles" class="audit-tiles"></ul></section>
<section class="panel" id="look" hidden><h2>Worth a look</h2><ul id="look-list" class="results sign-list"></ul></section>
<section class="panel"><h2 id="chart-title">Entries each day</h2><div id="chart" class="audit-chart" role="group" aria-labelledby="chart-title"></div><p id="chart-tip" class="muted" role="status">Select a day to see only that day.</p></section>
<section class="panel"><h2>Accounts</h2><div class="sign-scroll"><table class="sign-log"><thead><tr><th>Account</th><th>Changes</th><th>Sign-ins</th><th>Last seen in this period</th></tr></thead><tbody id="people"></tbody></table></div></section>
<section class="panel"><h2>What happened</h2><p id="count" class="muted" role="status"></p><div class="sign-scroll"><table class="sign-log audit-log"><thead><tr><th>Time</th><th>Who</th><th>What happened</th><th>Device</th></tr></thead><tbody id="log"></tbody></table></div>
<div class="sign-row"><button id="older" hidden>Show older entries</button><a id="save" class="sign-link" href="/manager/audit/log.csv" download>Save as a spreadsheet file</a></div></section>
<section class="panel"><h2>About this log</h2><p>Changes, accounts and what the kit did itself are kept for a year. Sign-ins and codes are kept for 90 days. Nobody can edit or delete an entry on these pages. Someone with full control of the system could, for example in a terminal.</p>
<p>The kit never writes down codes, passwords, keys, or the text of messages. A device is known by its network address, so it can change. For TV, videos, maps and the library, the log names the page but not every detail.</p></section>
</main><script src="/login/audit.js"></script></body></html>"""


def audit_gate(db):
    mine = session(db)
    if not mine or "log" not in rights(db, mine["name"]):      # nginx already asked. This is the second lock
        abort(403, "Your account cannot see the audit log.")
    return mine


def audit_query():
    """The chosen filters as SQL: (conditions, values)."""
    ask, now = request.args, time.time()
    days = min(max(ask.get("days", 7, int), 1), 365)
    where, values = ["at >= ?"], [now - days * DAY]
    day = ask.get("day", 0, float)
    if day:
        where, values = ["at >= ?", "at < ?"], [day, day + DAY]
    if ask.get("sort") in SORTS:
        where.append("sort = ?")
        values.append(ask["sort"])
    if ask.get("who"):
        where.append("who = ?")
        values.append(ask["who"][:64])
    for word in ask.get("q", "")[:60].split()[:6]:
        where.append("(what || ' ' || target || ' ' || who || ' ' || client || ' ' || device) LIKE ? ESCAPE '\\'")
        values.append("%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    return " AND ".join(where), values


def entry(row):
    return {"id": row["id"], "at": row["at"], "client": row["client"], "device": row["device"], "kind": KINDS[row["kind"]], "what": row["what"], "target": row["target"], "alert": bool(row["alert"]), "who": row["who"], "sort": row["sort"]}


@app.get("/manager/audit/")
def audit_page():
    with lock, closing(connect()) as db, db:
        audit_gate(db)
    return render_template_string(AUDIT, sorts=SORTS)


@app.get("/manager/audit/data.json")
def audit_data():
    where, values = audit_query()
    before, zone = request.args.get("before", 0, int), request.args.get("zone", 0, int)      # zone: the browser's minutes from UTC, so days start at its midnight
    zone = zone * 60 if abs(zone) <= 900 else 0
    with lock, closing(connect()) as db, db:
        audit_gate(db)
        rows = db.execute(f"SELECT * FROM log WHERE {where}" + (" AND id < ?" if before else "") + " ORDER BY id DESC LIMIT 101", (*values, *([before] if before else []))).fetchall()
        found = {"rows": [entry(r) for r in rows[:100]], "more": len(rows) > 100}
        if not before:
            count = lambda by, more="": db.execute(f"SELECT {by} AS name, COUNT(*) AS n{more} FROM log WHERE {where} GROUP BY 1", values).fetchall()
            found.update(now=time.time(), total=db.execute(f"SELECT COUNT(*) FROM log WHERE {where}", values).fetchone()[0], sorts={r["name"]: r["n"] for r in count("sort")},
                         days=[{"at": r["name"] * DAY - zone, "n": r["n"]} for r in count(f"CAST((at + {zone}) / {DAY} AS INTEGER)")],
                         people=[{"name": r["name"], "changes": r["changes"], "signs": r["signs"], "last": r["last"]} for r in count("who", ", SUM(sort IN ('change','account')) AS changes, SUM(what = 'Signed in') AS signs, MAX(at) AS last") if r["name"]],
                         look=[{k: r[k] for k in ("what", "client", "who", "target", "at", "n")} for r in db.execute(f"SELECT what, client, who, target, MAX(at) AS at, COUNT(*) AS n FROM log WHERE {where} AND alert = 1 GROUP BY what, client, who ORDER BY at DESC LIMIT 8", values)],
                         everyone=sorted({r["who"] for r in db.execute("SELECT DISTINCT who FROM log WHERE who != ''")} | {r["name"] for r in db.execute("SELECT name FROM people")} | set(main_names()), key=str.casefold),
                         locked=db.execute("SELECT COUNT(*) FROM locks WHERE held = 1").fetchone()[0], since=db.execute("SELECT MIN(at) FROM log").fetchone()[0])
    return jsonify(found)


@app.get("/manager/audit/log.csv")
def audit_file():
    """The entries of the chosen filters, for a spreadsheet."""
    where, values = audit_query()
    with lock, closing(connect()) as db, db:
        mine = audit_gate(db)
        rows = db.execute(f"SELECT * FROM log WHERE {where} ORDER BY id DESC", values).fetchall()
        note(db, "The kit itself" if local() else client(), device(), "admin", "Saved the audit log to a file", f"{len(rows)} entries", who=mine["name"])
    safe = lambda text: "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text      # A spreadsheet would run these
    out = io.StringIO()
    sheet = csv.writer(out)
    sheet.writerow(["Time (UTC)", "Account", "What happened", "Details", "Part", "Address", "Device"])
    sheet.writerows([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(r["at"])), *(safe(t) for t in (r["who"], r["what"], r["target"], SORTS.get(r["sort"], ""), r["client"], r["device"]))] for r in rows)
    answer = make_response("\ufeff" + out.getvalue())
    answer.headers.update({"Content-Type": "text/csv; charset=utf-8", "Content-Disposition": f"attachment; filename=kit-audit-{time.strftime('%Y-%m-%d')}.csv"})
    return answer


@app.get("/manager/sign-in/state.json")
def state():
    now = time.time()
    with lock, closing(connect()) as db, db:
        mine = session(db)
        if not mine:
            abort(403, "Your sign-in has ended. Reload this page to sign in again.")
        clear_ended(db)
        me, own = mine["name"], rights(db, mine["name"])
        sees, boss = "log" in own, owner(me)
        locked = [{"client": r["client"], "device": r["device"], "kind": KINDS[r["kind"]], "held": bool(r["held"]), "until": r["until"], "times": len([t for t in json.loads(r["times"]) if t > now - MEMORY])}
                  for r in db.execute("SELECT * FROM locks WHERE held = 1 OR until > ? ORDER BY held DESC, last DESC LIMIT 200", (now,))]
        devices = [{"id": r["key"][:16], "client": r["client"], "device": r["device"], "name": r["name"], "last": r["last"], "keep": bool(r["keep"]), "me": r["key"] == mine["key"], "can": may_end(me, r)}
                   for r in db.execute("SELECT * FROM sessions ORDER BY last DESC") if sees or r["name"] == me]
        people = [{"name": r["name"], "kind": r["kind"], "all": r["rights"] == "*", "rights": rights(db, r["name"]), "added": r["added"], "by": r["added_by"], "last": r["last"]} for r in db.execute("SELECT * FROM people ORDER BY name")]
        controls = [{**control(db, app), "name": name, "can": boss or not control(db, app)["held"], "levels": {k: v for k, v in LEVELS.items() if k != "off" or app == "tv"}} for app, name in CONTROLS.items() if app in own]
        result = {"now": now, "me": me, "owner": boss, "admin": is_admin(db, me), "rights": own, "areas": {key: name for key, (name, _) in AREAS.items()}, "sees": sees, "devices": devices, "controls": controls, "overrides": told(db, me), "short": SHORT}
        if sees or boss:
            result.update(people=people, main=main_names())
        if sees:
            result.update(minutes=stay(), locked=locked)
    return jsonify(result)


def may_end(me, row):
    """Whose sign-ins someone may end. Nobody ends the owner's except the owner."""
    return owner(me) or not owner(row["name"])


def new_password(value):
    if not isinstance(value, str) or not SHORT <= len(value) <= 256 or not value.isprintable():
        abort(400, f"Use a password of at least {SHORT} characters.")
    return scramble(value)


def account_type(ask):
    """Basic unless someone chose admin, and an admin can do nothing that was not ticked."""
    kind, chosen = ask.get("kind", "basic"), ask.get("rights", [])
    if kind not in ("basic", "admin"):
        abort(400, "Choose Basic or Admin.")
    if kind == "basic":
        return "basic", ""
    if chosen == "*":
        return "admin", "*"
    if not isinstance(chosen, list) or not chosen or any(area not in AREAS for area in chosen):
        abort(400, "Choose at least one thing that this admin may manage.")
    return "admin", ",".join(area for area in AREAS if area in chosen)


def what_for(allowed):
    return " (everything)" if allowed == "*" else " (" + ", ".join(AREAS[area][0] for area in allowed.split(",")) + ")" if allowed else ""


def set_control(db, me, who, ask):
    """Lock or open an app's main controls. The owner can hold a choice, and then admins cannot change it."""
    app, level, boss = ask.get("app"), ask.get("level"), owner(me)
    if not isinstance(app, str) or not isinstance(level, str) or app not in CONTROLS or level not in LEVELS or level == "off" and app != "tv":
        abort(400, "Choose who can use the controls.")
    if app not in rights(db, me):
        abort(403, "Your account does not manage this.")
    now = control(db, app)
    if now["held"] and not boss:
        abort(403, "The kit’s owner decides this one.")
    held = int(boss and ask.get("held") is True)
    db.execute("REPLACE INTO controls VALUES (?,?,?,?,?)", (app, level, me, time.time(), held))
    note(db, who, device(), "admin", "Changed who can use the controls", f"{CONTROLS[app].split(':')[0]}: {LEVELS[level]}" + (". Only the owner can change it" if held else ""), who=me)


def accounts(db, mine, who, ask):
    """Adding, changing and removing accounts. Only the main account can, so an added admin cannot take the kit over."""
    do, name, seen = ask["do"], ask.get("name"), device()
    me = person(db, mine["name"])
    if do == "own":                                          # An added admin's own password
        if not me:
            abort(400, "The main account’s password is changed at the kit’s own keyboard.")
        address = "" if local() else client()
        if address and (stop := blocked(db, address, "admin")):
            abort(400, stop)
        if not hmac.compare_digest(scramble(str(ask.get("old", ""))[:256], me["password"].split("$")[0]), me["password"]):
            if address:
                wrong(db, address, "admin", "Changing a password", seen)
            return "Your current password is not right."
        db.execute("UPDATE people SET password = ? WHERE name = ?", (new_password(ask.get("password")), me["name"]))
        db.execute("DELETE FROM sessions WHERE name = ? AND key != ?", (me["name"], mine["key"]))
        db.execute("UPDATE sessions SET password = ? WHERE key = ?", (stamp(db, me["name"]), mine["key"]))
        note(db, who, seen, "admin", "Changed their own password", who=me["name"])
        return ""
    if me:
        abort(403, "Only the kit’s owner can change accounts.")
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if do == "person":
        if not 2 <= len(name) <= 32 or not name.isprintable() or ":" in name:
            abort(400, "Use a username of 2 to 32 characters, without a colon.")
        if person(db, name) or name.casefold() in [n.casefold() for n in main_names()]:
            abort(400, "That username is already used.")
        if db.execute("SELECT COUNT(*) FROM people").fetchone()[0] >= PEOPLE:
            abort(400, f"The kit keeps up to {PEOPLE} accounts.")
        kind, allowed = account_type(ask)
        db.execute("INSERT INTO people(name, password, added, added_by, last, kind, rights) VALUES (?,?,?,?,0,?,?)", (name, new_password(ask.get("password")), time.time(), mine["name"], kind, allowed))
        note(db, who, seen, "admin", "Added an admin" if kind == "admin" else "Added a basic account", name + what_for(allowed), kind == "admin", mine["name"])
        return ""
    row = person(db, name)
    if not row:
        abort(400, "That account is not there any more.")
    if do == "rights":                                       # Counts at once, also where they are signed in now
        kind, allowed = account_type(ask)
        db.execute("UPDATE people SET kind = ?, rights = ? WHERE name = ?", (kind, allowed, row["name"]))
        note(db, who, seen, "admin", "Changed what an account may do", f"{row['name']}: {'admin' if kind == 'admin' else 'basic'}{what_for(allowed)}", True, mine["name"])
        return ""
    if do == "reset":
        db.execute("UPDATE people SET password = ? WHERE name = ?", (new_password(ask.get("password")), row["name"]))
        note(db, who, seen, "admin", "Set a new password for an account", row["name"], who=mine["name"])
    else:
        db.execute("DELETE FROM people WHERE name = ?", (row["name"],))
        note(db, who, seen, "admin", "Removed an account", row["name"], who=mine["name"])
    db.execute("DELETE FROM sessions WHERE name = ?", (row["name"],))
    return ""


@app.post("/manager/sign-in/act")
def act():
    ask = request.get_json(silent=True) or {}
    do, value = ask.get("do"), ask.get("value")
    with lock, closing(connect()) as db, db:
        mine, who = session(db), "The kit itself" if local() else client()
        if not mine:                                         # nginx already asked. This is the second lock
            abort(403, "Your sign-in has ended. Reload this page to sign in again.")
        me, problem = mine["name"], ""
        if do in ("person", "reset", "remove", "rights", "own"):
            problem = accounts(db, mine, who, ask)
            return (jsonify(error=problem), 400) if problem else jsonify(ok=True)
        if do == "control":
            set_control(db, me, who, ask)
        elif do == "override":
            busy = override(db, me, who, ask)
            if busy:
                return busy
        elif do == "release":
            release(db, me, who, ask)
        elif do == "out" and isinstance(value, str) and len(value) == 16:
            row = db.execute("SELECT * FROM sessions WHERE substr(key, 1, 16) = ?", (value,)).fetchone()
            if row and not (row["name"] == me or "log" in rights(db, me) and may_end(me, row)):
                abort(403, "You cannot sign out that device.")
            db.execute("DELETE FROM sessions WHERE substr(key, 1, 16) = ?", (value,))
            note(db, who, device(), "admin", "Signed out a device", row["name"] if row else "", who=me)
        elif do == "others":
            for row in db.execute("SELECT key, name FROM sessions WHERE key != ?", (mine["key"],)).fetchall():
                if row["name"] == me or "log" in rights(db, me) and may_end(me, row):
                    db.execute("DELETE FROM sessions WHERE key = ?", (row["key"],))
            note(db, who, device(), "admin", "Signed out other devices", who=me)
        elif do in ("allow", "stay") and "log" not in rights(db, me):
            abort(403, "Your account does not manage this.")
        elif do == "allow" and isinstance(value, str):
            if not db.execute("DELETE FROM locks WHERE client = ?", (value,)).rowcount:
                abort(400, "That device is not locked out any more.")
            note(db, value, "", "admin", "Allowed by an admin", "From " + who, who=me)
        elif do == "stay" and type(value) is int and value in STAY:
            clear_ended(db)
            db.execute("REPLACE INTO settings VALUES ('minutes', ?)", (str(value),))
            note(db, who, device(), "admin", "Changed how long sign-ins last", STAY[value], who=me)
        else:
            abort(400, "That did not work. Reload the page and try again.")
    if do in ("stay", "control", "override", "release"):
        share()
    return jsonify(ok=True)


for _code in (400, 403, 404, 413):
    app.register_error_handler(_code, lambda e: (jsonify(error=e.description), e.code))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    prepare()
    Thread(target=watch_overrides, daemon=True).start()
    serve(app, unix_socket=SOCKET, unix_socket_perms="660", threads=8)
