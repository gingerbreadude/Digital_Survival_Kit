"""The kit's clock: which source is chosen, and how other devices can get the time from the kit. A root helper (kit-time) does the work."""
import json
import os
from pathlib import Path
import socket
import time

from kit_network import HOTSPOT, hand

STATE = Path(os.environ.get("KIT_TIME_STATE", "/var/lib/kit-time/state.json"))
REQUEST = Path(os.environ.get("KIT_TIME_REQUEST", "/run/kit-mesh/time-request.json"))
START = os.environ.get("KIT_TIME_START", "systemctl start --no-ask-password kit-time.service").split()
SOURCES = ("auto", "gps", "network")


class Clock:
    def __init__(self, network):
        self.network = network

    def view(self, visitor):
        """For everyone. Only the address on the visitor's own network, not every address the kit has."""
        try:
            state = json.loads(STATE.read_text())
        except (OSError, ValueError):
            state = {}
        nets = self.network.state()
        through = self.network.through(nets, visitor)
        net = next((n for n in nets["networks"] if n["id"] == through), None)
        here = net["address"] if net else HOTSPOT if nets["hotspot"] else next((n["address"] for n in nets["networks"] if n["mode"] == "serve"), "")
        return {"ready": bool(state), "source": state.get("source", "auto"), "serve": bool(state.get("serve")), "address": here, "name": socket.gethostname().split(".")[0] + ".local",
                "open": not net or net["mode"] == "serve" and not net["waits"], "now": round(time.time() * 1000, 1)}

    def choose(self, wanted):
        wanted = wanted if isinstance(wanted, dict) else {}
        request = {k: wanted[k] for k in ("source", "serve") if k in wanted}
        if not request or request.get("source", "auto") not in SOURCES or type(request.get("serve", True)) is not bool:
            raise ValueError("That choice is not valid.")
        hand(request, REQUEST, START, "The kit could not change its clock source.")
