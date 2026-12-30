"""Publishes received messages to the kit's own ntfy server, for phones on the kit's Wi-Fi.

Each channel gets a topic whose name is a long random-looking code. Knowing the name is what lets someone
subscribe, so private names are only shown after the access code, and they change when the code changes."""
from base64 import b64encode
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
from queue import Full, Queue
import secrets
from threading import RLock
import time
from urllib.request import Request, urlopen

log = logging.getLogger("kit-mesh.push")
LOGIN = Path(os.environ.get("KIT_MESH_NTFY", "/var/lib/kit-mesh/ntfy.json"))      # {"url", "user", "password"}
TLS = Path(os.environ.get("KIT_MESH_TLS", "/etc/nginx/kit-tls/info.json"))        # {"host", "expires"}
PORT, TLS_PORT = 8093, 8443


def tls():
    """The kit's HTTPS name and certificate end date, or None when HTTPS is not set up or has run out."""
    try:
        info = json.loads(TLS.read_text())
        return {"host": str(info["host"]), "expires": int(info["expires"])} if info["expires"] > time.time() and info.get("kind") != "own" else None      # Phone apps refuse the kit's own certificate
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Push:
    def __init__(self, setting, set_setting):
        self.setting, self.set_setting, self.lock = setting, set_setting, RLock()
        self.queue, self.failed = Queue(maxsize=50), False

    def ready(self):
        return LOGIN.exists() and not self.failed

    def shared(self, conv):
        """The topic for people who only hold this channel's own code. It changes with that code."""
        code = json.loads(self.setting("channel_codes", "{}")).get(conv)
        return self.topic(conv, "channel:" + code["id"]) if code else None

    def topic(self, conv, salt=None):
        with self.lock:
            secret = self.setting("push_secret")
            if not secret:
                secret = secrets.token_hex(32)
                self.set_setting("push_secret", secret)
        key = "dm" if conv.startswith("dm:") else conv
        if salt is None:
            salt = "" if key.startswith("pub:") else self.setting("code_id")
        return "kit" + hmac.new(bytes.fromhex(secret), f"{salt}|{key}".encode(), hashlib.sha256).hexdigest()[:24]

    def topics(self, channels, full):
        found = [{"conv": c["conv"], "name": c["name"], "public": c["public"],
                  "topic": self.topic(c["conv"]) if full or c["public"] else self.shared(c["conv"])} for c in channels]
        if full:
            found.append({"conv": "dm", "name": "Direct messages", "public": False, "topic": self.topic("dm:")})
        info = tls()
        return {"ready": self.ready(), "topics": found, "host": info and info["host"], "port": TLS_PORT if info else PORT,
                "app": (Path(__file__).parent / "apps/ntfy.apk").exists()}

    def message(self, conv, name, body):
        where = "Direct message" if conv.startswith("dm:") else conv[4:]
        for topic in (self.topic(conv), self.shared(conv)):
            if topic:
                try:
                    self.queue.put_nowait({"topic": topic, "title": f"{name} · {where}"[:120], "message": body})
                except Full:
                    log.warning("Phone alerts are backed up; one was skipped")

    def run(self):
        while True:
            event = self.queue.get()
            if not LOGIN.exists():
                continue
            try:
                login = json.loads(LOGIN.read_text())
                pair = b64encode(f"{login['user']}:{login['password']}".encode()).decode()
                with urlopen(Request(login["url"], json.dumps(event).encode(),
                                     {"Authorization": "Basic " + pair, "Content-Type": "application/json"}), timeout=8):
                    self.failed = False
            except Exception as error:
                self.failed = True
                log.warning("Phone alert not sent: %s", error)
