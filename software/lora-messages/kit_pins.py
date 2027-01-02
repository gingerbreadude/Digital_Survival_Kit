"""The fan and the pins: shows what the root helper (kit-pins) wrote down, and passes on an admin's choice."""
import json
import os
from pathlib import Path
import subprocess
from threading import Lock
import time

HOME = Path(os.environ.get("KIT_PINS_HOME", "/var/lib/kit-pins"))
METER = Path(os.environ.get("KIT_PINS_METER", "/run/kit-pins/battery.json"))
FAN = Path(os.environ.get("KIT_PINS_FAN", "/run/kit-pins/fan.json"))
REQUEST = Path(os.environ.get("KIT_PINS_REQUEST", "/run/kit-mesh/pins-request.json"))
START = os.environ.get("KIT_PINS_START", "systemctl start --no-ask-password kit-pins.service").split()
FIELDS = {"fan": ("fan",), "gps": ("pps", "serial"), "test": (), "look": (), "battery": ("battery",), "full": ()}


def read(path):
    try:
        found = json.loads(path.read_text())
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


class Pins:
    asking = Lock()

    @staticmethod
    def view():
        view, now = read(HOME / "view.json"), read(FAN)
        return {**view, "ready": bool(view), "now": now if time.time() - now.get("at", 0) < 15 else None, "meter": Pins.meter()}

    @staticmethod
    def meter():
        now = read(METER)
        return now if time.time() - now.get("at", 0) < 30 else None

    def run(self, alerts):
        """Says once when the battery gets low, and again only after it was charged."""
        told = False
        while True:
            told = self.check(alerts, told)
            time.sleep(20)

    def check(self, alerts, told):
        now = self.meter()
        if not now or "low" not in now:
            return told
        if now["low"] and not told:
            left = "" if now["share"] is None else f"About {now['share']} % is left. "
            alerts.battery("The battery is low", left + "Charge the kit, or turn on low power mode.")
            return True
        return told and (now["low"] or now["amps"] > 0)

    def ask(self, wanted):
        action = wanted.get("action")
        if action not in FIELDS:
            raise ValueError("Unknown action.")
        with self.asking:
            draft, said = REQUEST.with_suffix(".new"), HOME / "said"
            draft.write_text(json.dumps({"action": action, **{k: wanted.get(k) for k in FIELDS[action]}}))
            draft.replace(REQUEST)
            began = time.time()
            try:
                done = subprocess.run(START, capture_output=True, text=True, timeout=80)
                if done.returncode:
                    why = said.read_text()[:300] if said.exists() and said.stat().st_mtime >= began - 1 else ""
                    raise ValueError(why or "The kit could not do that. An admin can look at: journalctl -u kit-pins -n 20")
            except (OSError, subprocess.SubprocessError):
                raise ValueError("The kit could not do that.") from None
            finally:
                REQUEST.unlink(missing_ok=True)
