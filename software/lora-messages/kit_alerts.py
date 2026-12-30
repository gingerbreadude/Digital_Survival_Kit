"""Decides which messages raise an alert, and hands them to the popup program on the kit's own screen."""
import json
import logging
import os
from pathlib import Path
import socket
import struct
from threading import Lock, Thread
import time

log = logging.getLogger("kit-mesh.alerts")
SOCKET = Path(os.environ.get("KIT_MESH_ALERTS", "/run/kit-mesh-desktop/alerts.sock"))
USER = Path(os.environ.get("KIT_MESH_DESKTOP_USER", "/opt/kit-mesh/desktop-user"))   # Holds one user id
FOREVER = -1


class Alerts:
    def __init__(self, setting, set_setting):
        self.setting, self.set_setting = setting, set_setting
        self.lock, self.clients = Lock(), []
        self.dismiss = lambda key: None      # A network popup was closed

    # Choices ---------------------------------------------------------------
    def choices(self):
        saved = json.loads(self.setting("alerts", "{}") or "{}")
        return {"on": saved.get("on", {}), "sound": saved.get("sound", True), "hide": saved.get("hide", False),
                "muted": saved.get("muted", 0)}

    def change(self, key, value):
        with self.lock:
            saved = self.choices()
            if key in ("sound", "hide"):
                saved[key] = bool(value)
            elif key == "mute":
                minutes = int(value)
                saved["muted"] = FOREVER if minutes < 0 else time.time() + min(minutes, 10080) * 60 if minutes else 0
            elif key == "dm" or key.startswith(("prv:", "pub:")):
                saved["on"][key] = bool(value)
                saved["on"] = dict(list(saved["on"].items())[-40:])
            else:
                raise ValueError("Unknown alert choice.")
            self.set_setting("alerts", json.dumps(saved))

    @staticmethod
    def key(conv):
        return "dm" if conv.startswith("dm:") else conv

    def wants(self, conv, saved=None):
        """Private channels and direct messages alert unless switched off; public channels only if switched on."""
        key = self.key(conv)
        return (saved or self.choices())["on"].get(key, not key.startswith("pub:"))

    @staticmethod
    def muted(saved):
        return saved["muted"] == FOREVER or saved["muted"] > time.time()

    def summary(self, channels):
        saved = self.choices()
        rows = [{"key": c["conv"], "name": c["name"], "public": c["public"], "on": self.wants(c["conv"], saved)}
                for c in channels]
        rows.append({"key": "dm", "name": "Direct messages", "public": False, "on": self.wants("dm:", saved)})
        return {"channels": rows, "sound": saved["sound"], "hide": saved["hide"], "ready": bool(self.clients),
                "muted": self.muted(saved), "until": saved["muted"] if saved["muted"] > 0 else None}

    # Delivery --------------------------------------------------------------
    def message(self, conv, name, body):
        saved = self.choices()
        if self.wants(conv, saved) and not self.muted(saved):
            self.push({"key": self.key(conv), "public": conv.startswith("pub:"),
                       "where": "Direct message" if conv.startswith("dm:") else conv[4:],
                       "name": name, "body": "New message" if saved["hide"] else body, "sound": saved["sound"]})

    def test(self):
        if not self.clients:
            raise ValueError("The kit’s screen is not connected. Sign in to the kit’s desktop first.")
        self.push({"key": "", "public": False, "where": "Test", "name": "Survival Kit",
                   "body": "Alerts are working.", "sound": self.choices()["sound"]})

    def push(self, event):
        line = (json.dumps(event) + "\n").encode()
        with self.lock:
            for client in self.clients[:]:
                try:
                    client.sendall(line)
                except OSError:
                    self.clients.remove(client)

    def allowed(self, client):
        uid = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
        try:
            return uid == int(USER.read_text())
        except (OSError, ValueError):
            return False

    def listen(self, client):
        """The popup's buttons send {"mute": minutes}, {"off": key} or {"dismiss": network}."""
        try:
            with client, client.makefile("r", encoding="utf-8") as lines:
                for line in lines:
                    try:
                        request = json.loads(line[:300])
                        if "mute" in request:
                            self.change("mute", request["mute"])
                        elif request.get("dismiss"):
                            self.dismiss(request["dismiss"])
                        elif request.get("off"):
                            self.change(str(request["off"]), False)
                    except (ValueError, TypeError, AttributeError):
                        pass
        except (OSError, ValueError):
            pass
        with self.lock:
            if client in self.clients:
                self.clients.remove(client)

    def run(self):
        try:
            SOCKET.unlink(missing_ok=True)
            os.chmod(SOCKET.parent, 0o711)
            server = socket.socket(socket.AF_UNIX)
            server.bind(str(SOCKET))
            os.chmod(SOCKET, 0o666)           # Who may use it is checked for each connection
            server.listen(4)
        except OSError as error:
            log.warning("Screen alerts are unavailable: %s", error)
            return
        while True:
            client, _ = server.accept()
            if not self.allowed(client):
                client.close()
                continue
            client.settimeout(None)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 2, 0))
            with self.lock:
                self.clients = self.clients[-3:] + [client]
            Thread(target=self.listen, args=(client,), daemon=True).start()
