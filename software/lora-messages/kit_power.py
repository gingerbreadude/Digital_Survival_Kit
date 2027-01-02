"""Low power mode: shows whether it is on, and passes a choice to the root helper (kit-power)."""
import json
import logging
import os
from pathlib import Path
import subprocess
from threading import Lock
import time

STATE = Path(os.environ.get("KIT_POWER_STATE", "/var/lib/kit-power/state.json"))
REQUEST = Path(os.environ.get("KIT_POWER_REQUEST", "/run/kit-mesh/power-request.json"))
START = os.environ.get("KIT_POWER_START", "systemctl start --no-ask-password kit-power.service").split()
HEALTH = Path(os.environ.get("KIT_POWER_HEALTH", "/run/kit-health/status.json"))
KINDS = {"tv": bool, "video": bool, "sdr": bool, "cpu": bool, "screen": int}
log = logging.getLogger("kit-mesh.power")


class Power:
    asking = Lock()

    @staticmethod
    def view():
        try:
            state = json.loads(STATE.read_text())
        except (OSError, ValueError):
            state = {}
        try:
            health = json.loads(HEALTH.read_text())
            board = health.get("board") if time.time() - health["sample"] < 30 else None
        except (OSError, ValueError, KeyError, TypeError):
            board = None
        return {"ready": bool(state), "on": bool(state.get("on")), "since": state.get("since"), "choices": state.get("choices"), "board": board, "now": time.time()}

    def set(self, on, choices=None):
        if type(on) is not bool or choices is not None and not (isinstance(choices, dict) and all(type(v) is KINDS.get(k) for k, v in choices.items())):
            raise ValueError("That choice is not valid.")
        with self.asking:
            draft = REQUEST.with_suffix(".new")
            draft.write_text(json.dumps({"on": on, "choices": choices}))
            draft.replace(REQUEST)
            try:
                done = subprocess.run(START, capture_output=True, text=True, timeout=80)
                if done.returncode:
                    log.warning("Low power mode: %s", done.stderr.strip()[:300])
                    raise ValueError("Not everything worked. An admin can look at: journalctl -u kit-power -n 20")
            except (OSError, subprocess.SubprocessError):
                raise ValueError("The kit could not do that.") from None
            finally:
                REQUEST.unlink(missing_ok=True)
