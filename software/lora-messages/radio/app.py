"""The radio page and its addresses. The kit's web server sends them here under /radio/ and says in headers who is asking."""
from datetime import datetime, timezone
import functools
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import unquote

from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory, session
from flask.sessions import SecureCookieSessionInterface
from werkzeug.exceptions import HTTPException

from engine import Engine
from receiver_config import MIN_HZ, NARROW_BANDWIDTHS, WIDE_BANDWIDTHS, number, settings
from recordings import label
from store import Saved, title
from weather import CHANNELS

ROOT = Path(os.environ.get("KIT_RADIO_ROOT", Path(__file__).resolve().parent))
LIMITS = Path(os.environ.get("KIT_LIMITS", "/run/kit-login/limits.json"))
TYPES = [("Weather radio", "fm"), ("FM broadcast", "wbfm"), ("Aviation AM", "am"), ("HF upper sideband", "usb"), ("HF lower sideband", "lsb")]
SENSITIVITY = {"strong": 18, "normal": 12, "weak": 8}            # dB above the noise that counts as a signal

engine = Engine(ROOT)
channels, types = Saved(ROOT / "data" / "channels.json"), Saved(ROOT / "data" / "signal_types.json")
app = Flask(__name__)


def session_key():
    path = ROOT / "data" / "session.key"
    try:
        key = path.read_bytes()
        if len(key) >= 32:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as handle:
        handle.write(key)
    return key


app.secret_key = session_key()
app.config.update(SESSION_COOKIE_NAME="survival_radio_admin", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=8192)


def encrypted():
    return request.headers.get("X-Kit-Scheme") == "https"


class Sessions(SecureCookieSessionInterface):
    """Only holds the token that proves a change came from the kit's own page. Kept apart for http and https."""
    def get_cookie_name(self, app):
        return app.config["SESSION_COOKIE_NAME"] + ("_s" if encrypted() else "")

    def get_cookie_secure(self, app):
        return encrypted()


app.session_interface = Sessions()


def host_name():
    try:
        return Path("/etc/kit-mesh/host").read_text().strip().lower() or None
    except OSError:
        return None


def access():
    """Who is asking, and what they may do. Nothing else on the network reaches this program, so the headers can be trusted."""
    def listed(name):
        return request.headers.get(name, "").split(",")
    here = request.remote_addr in ("127.0.0.1", "::1") or request.remote_addr == request.headers.get("X-Kit-Server")
    try:
        level = str(json.loads(LIMITS.read_text())["controls"]["radio"])
    except (OSError, ValueError, KeyError, TypeError):
        level = "accounts"
    return {"account": unquote(request.headers.get("X-Kit-Account", "")), "level": level, "locked": level != "everyone", "held": level == "held", "local": here, "is_admin": "radio" in listed("X-Kit-Rights"),
            "can_control": "radio" in listed("X-Kit-May") or level == "everyone" or level == "accounts" and here}


def refused():
    mine = access()
    if not mine["can_control"]:
        return jsonify(error="An admin is using the receiver for a critical service. You can still listen." if mine["held"] else "The radio controls are kept for some accounts. You can still listen."), 423
    return None


@app.before_request
def protect():
    host = re.sub(r":\d+$", "", request.host) if not request.host.endswith("]") else request.host
    host = host.strip("[]")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if host not in ("localhost", "survival-kit", "survival-kit.local", "survival-kit.home.arpa", host_name()):
            abort(403)
    if request.method == "POST":
        expected = session.get("csrf")
        if not expected or not secrets.compare_digest(request.headers.get("X-Control-Token", "").encode(), expected.encode()):
            return jsonify(error="This page was opened before a restart. Reload it and try again."), 403
        return refused()
    return None


def data():
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise ValueError("The request was not understood.")
    return body


def in_turn(work):
    """One change at a time, and still allowed when its turn comes: an override may have begun while it waited."""
    @functools.wraps(work)
    def run(*args, **kwargs):
        with engine.turn:
            return refused() or work(*args, **kwargs)
    return run


def admins(what):
    """For those who manage the radio only."""
    def wrap(work):
        @functools.wraps(work)
        def run(*args, **kwargs):
            if not access()["is_admin"]:
                return jsonify(error=f"Only an admin who manages the radio can {what}."), 403
            return work(*args, **kwargs)
        return run
    return wrap


def state():
    return jsonify(**engine.snapshot(), access=access())


def asks_first(body):
    """Others hear the same station, so whoever changes it has to know what they interrupt."""
    if engine.status not in ("starting", "listening", "seeking"):
        return None
    if body.get("confirm_interrupt") is not True:
        return jsonify(error="This changes what everyone listening hears. Confirm it first."), 409
    if "expected_settings" in body and body["expected_settings"] != engine.config:
        return jsonify(error="The station changed in the meantime. Look at it, and try again."), 409
    return None


@app.after_request
def headers(response):
    response.headers.setdefault("Cache-Control", "no-store")
    response.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                             "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self'; connect-src 'self'; frame-ancestors 'none'"})
    return response


@app.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@app.errorhandler(FileNotFoundError)
def gone(_):
    return jsonify(error="That recording no longer exists."), 404


@app.errorhandler(HTTPException)
def other(error):
    return jsonify(error=error.description), error.code


# Looking ------------------------------------------------------------------
@app.get("/")
def index():
    return render_template("index.html", token=session.setdefault("csrf", secrets.token_urlsafe(32)), narrow=NARROW_BANDWIDTHS, wide=WIDE_BANDWIDTHS, weather=CHANNELS,
                           looks=sorted(p.name for p in (Path(__file__).parent / "static").glob("*.css") if p.name not in ("style.css", "home-button.css")))      # The colors of this kit, if it has its own


@app.get("/api/status")
def status():
    return state()


@app.get("/api/waterfall")
def waterfall():
    after, span, bins = (round(number(request.args.get(k, d), 0, top, what)) for k, d, top, what in (("after", 0, 4e9, "The row"), ("span", 0, 4e6, "The span"), ("bins", 256, 1024, "The detail")))
    tap = engine.tap
    if engine.status == "idle" and engine.dongle.lora():      # Messages has the receiver: show what it hears
        tap = engine.lora_tap
        tap.look()
    return Response(tap.packed(after, span, max(32, bins)), mimetype="application/octet-stream")


@app.get("/api/sweep")
def sweep():
    return jsonify(engine.sweep or {})


@app.get("/audio.mp3")
def audio():
    try:
        stream = engine.listen()
    except OverflowError:
        return jsonify(error="Too many devices are listening at the same time."), 429
    if stream is None:
        return jsonify(error="No station is on."), 409
    return Response(stream, mimetype="audio/mpeg", headers={"X-Accel-Buffering": "no"})


# The receiver -----------------------------------------------------------------
@app.post("/api/tune")
@in_turn
def tune():
    body = data()
    config = settings(body)
    if engine.status == "listening" and not engine.job and config == engine.config:
        return state()
    if asked := asks_first(body):
        return asked
    engine.start(config)
    return state()


@app.post("/api/stop")
def stop():
    engine.stop()                             # Never waits for its turn
    return state()


@app.post("/api/sweep")
@in_turn
def sweep_start():
    body = data()
    if asked := asks_first(body):
        return asked
    engine.sweep_band(body.get("low"), body.get("high"))
    return state()


@app.post("/api/scanner")
@in_turn
def scanner():
    body = data()
    ids, stay, level = body.get("stations"), body.get("stay", 0), body.get("sensitivity", "normal")
    if not isinstance(ids, list) or not isinstance(level, str) or level not in SENSITIVITY:
        raise ValueError("Choose which stations to scan.")
    if asked := asks_first(body):
        return asked
    engine.seek([c for c in channels.read() if c["id"] in ids], round(number(stay, 0, 3600, "The time to stay")), SENSITIVITY[level])
    return state()


@app.post("/api/scanner/<what>")
@in_turn
def scanner_press(what):
    if what == "stay":
        engine.stay()
    elif what == "skip":
        if not hasattr(engine.job, "skipping") or not engine.job.now:
            raise ValueError("The scanner is not on a station now.")
        engine.job.skipping = True
    else:
        abort(404)
    return state()


# Saved stations and signal types --------------------------------------------------
@app.get("/api/channels")
def channel_list():
    return jsonify(channels.read())


@app.post("/api/channels")
def channel_save():
    body = data()
    if body.get("id") and not access()["is_admin"]:
        return jsonify(error="Only an admin who manages the radio can change a saved station. You can save it as a new one."), 403
    return jsonify(channels.save(body))


@app.post("/api/channels/delete")
@admins("delete saved stations")
def channel_delete():
    channels.delete(data().get("id"))
    return jsonify(channels.read())


@app.post("/api/channels/move")
@admins("sort the saved stations")
def channel_move():
    body = data()
    channels.move(body.get("id"), number(body.get("by"), -1, 1, "The direction"))
    return jsonify(channels.read())


def signal_types():
    with types.lock:
        if not types.path.exists():
            for name, mode in TYPES:
                types.save({"name": name, "settings": {"frequency": MIN_HZ, "mode": mode}})
        return [{**item, "settings": {k: v for k, v in item["settings"].items() if k != "frequency"}} for item in types.read()]


@app.get("/api/signal-types")
def type_list():
    return jsonify(signal_types())


@app.post("/api/signal-types")
@admins("save signal types")
def type_save():
    signal_types()
    body = data()
    if not isinstance(body.get("settings"), dict):
        raise ValueError("The settings are missing.")
    types.save({**body, "settings": {**body["settings"], "frequency": MIN_HZ}})
    return jsonify(signal_types())


@app.post("/api/signal-types/delete")
@admins("delete signal types")
def type_delete():
    types.delete(data().get("id"))
    return jsonify(signal_types())


# Recordings -------------------------------------------------------------------------
@app.post("/api/record/start")
@in_turn
def record_start():
    name = data().get("name")
    if not name:
        name = next((c["name"] for c in channels.read() if engine.config and (c["settings"]["frequency"], c["settings"]["mode"]) == (engine.config["frequency"], engine.config["mode"])), None)
    engine.record(title(name) if name else None)
    return state()


@app.post("/api/record/stop")
@in_turn
def record_stop():
    engine.finish()
    return state()


@app.get("/api/recordings")
def recording_list():
    return jsonify(recordings=engine.recordings.list(), free=engine.recordings.free())


@app.get("/recordings/<name>")
def recording(name):
    if not access()["can_control"]:
        abort(403, "Recordings are kept for those who may use the radio controls.")
    path = engine.recordings.path(name)
    about, save = engine.recordings.about(path), "save" in request.args
    nice = re.sub(r"[^\w .,()-]+", "", about["title"]).strip(" .") or "Recording"
    when = datetime.fromtimestamp(about["started"], timezone.utc).strftime("%Y-%m-%d %H%M UTC")
    return send_from_directory(engine.recordings.folder.resolve(), name, as_attachment=save, download_name=f"{nice} {when}{path.suffix}" if save else None, conditional=True)


@app.post("/api/recordings/rename")
def recording_rename():
    body = data()
    about = engine.recordings.about(engine.recordings.path(body.get("name")))
    if about["named"] and not access()["is_admin"]:
        return jsonify(error="This recording has a name already. Only an admin who manages the radio can change it."), 403
    engine.recordings.rename(body.get("name"), body.get("title"))
    return recording_list()


@app.post("/api/recordings/delete")
@admins("delete recordings")
def recording_delete():
    body = data()
    if body.get("confirm") is not True:
        raise ValueError("Confirm that you want to delete this recording.")
    engine.recordings.delete(body.get("name"))
    return recording_list()


# Weather alerts -------------------------------------------------------------------------
@app.get("/api/alerts")
def alerts():
    return jsonify(alerts=engine.weather.listed(round(number(request.args.get("after", 0), 0, 1e12, "The number"))), choices=engine.weather.choices)


@app.post("/api/weather")
@admins("change the weather alerts")
def weather():
    engine.weather.change(data())
    if engine.weather.choices["watch"]:
        engine.rest = 0                       # Chosen just now, so start as soon as the receiver is free
    return alerts()


@app.post("/api/weather/find")
@in_turn
def weather_find():
    body = data()
    if asked := asks_first(body):
        return asked
    engine.find_weather("listen" if body.get("listen") is True else "")
    return state()


@app.post("/api/weather/test")
@admins("test the weather alerts")
def weather_test():
    now = datetime.now(timezone.utc)
    places = engine.weather.choices["places"]
    engine.weather.add(f"ZCZC-CIV-DMO-{places[0]['code'] if places else '000000'}+0015-{now:%j%H%M}-KIT TEST-", engine.weather.choices["frequency"], True)
    return alerts()
