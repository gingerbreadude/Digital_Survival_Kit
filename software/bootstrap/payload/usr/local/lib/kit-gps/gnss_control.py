"""ATGM336H receiver mode changes through its serial control interface."""
import json
import os
import socket
from pathlib import Path
import threading
import time


MODES = {"3": "GPS + BeiDou", "1": "GPS only", "2": "BeiDou only"}
STATE = Path("/var/lib/kit-map-admin/gnss-mode.json")
lock = threading.Lock()
status = {"busy": False, "detail": "GPS + BeiDou is the recommended mode."}


def write_mode(mode):
    if mode not in MODES:
        raise ValueError("Choose a supported receiver mode.")
    body = "PCAS04," + mode
    checksum = 0
    for character in body:
        checksum ^= ord(character)
    message = f"${body}*{checksum:02X}\r\n".encode()
    with socket.create_connection(("127.0.0.1", 2947), timeout=5) as connection:
        command = {"path": "/dev/ttyAMA0", "hexdata": message.hex()}
        connection.sendall(b'?DEVICE={"path":"/dev/ttyAMA0","native":0};\n')
        connection.sendall(("?DEVICE=" + json.dumps(command) + ";\n").encode())
        acknowledged = 0
        for line in connection.makefile():
            response = json.loads(line)
            if response.get("class") == "ERROR":
                raise ValueError(response.get("message", "Receiver command was rejected."))
            if response.get("class") == "DEVICE":
                acknowledged += 1
                if acknowledged >= 2:
                    return
        raise OSError("Receiver command was not acknowledged.")


def saved_mode():
    try:
        mode = json.loads(STATE.read_text())["mode"]
        return mode if mode in MODES else "3"
    except (OSError, ValueError, KeyError):
        return "3"


def apply(mode):
    old = saved_mode()
    success = False
    try:
        write_mode(mode)
        expected = {"1": {0}, "2": {3}, "3": {0, 3}}[mode]
        for _ in range(35):
            time.sleep(1)
            path = Path("/run/kit-gps/position.json")
            try:
                fix = json.loads(path.read_text())
                groups = {s["gnssid"] for s in fix.get("constellations", []) if s.get("visible", 0) > 0}
                if time.time() - path.stat().st_mtime < 5 and groups == expected and fix.get("mode", 0) >= 2:
                    temp = STATE.with_suffix(".tmp")
                    temp.write_text(json.dumps({"mode": mode}))
                    temp.chmod(0o644)
                    os.replace(temp, STATE)
                    success = True
                    break
            except (OSError, ValueError, KeyError):
                continue
        if not success:
            raise ValueError("The requested mode did not produce a confirmed fix. Restored the previous mode.")
        detail = MODES[mode] + " confirmed with a live fix."
    except Exception as error:
        try:
            write_mode(old)
        except OSError:
            pass
        detail = str(error)
    with lock:
        status.update(busy=False, detail=detail)


def handle(handler):
    if handler.path != "/gnss":
        return False
    if handler.command == "GET":
        with lock:
            data = {**status, "mode": saved_mode(), "modes": MODES}
        handler.reply(json.dumps(data), "application/json")
        return True
    if handler.headers.get("X-Kit-Map-Update") != "1":
        handler.send_error(403)
        return True
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length < 100:
            raise ValueError("Invalid request.")
        mode = json.loads(handler.rfile.read(length)).get("mode")
        if mode not in MODES:
            raise ValueError("Choose a supported receiver mode.")
        with lock:
            if status["busy"]:
                handler.reply("A receiver change is already running.", "text/plain", 409)
                return True
            status.update(busy=True, detail="Changing receiver mode and waiting for a fix…")
            threading.Thread(target=apply, args=(mode,), daemon=True).start()
        handler.reply("Receiver change started.", "text/plain", 202)
    except (ValueError, TypeError) as error:
        handler.reply(str(error), "text/plain", 400)
    return True


if __name__ == "__main__":
    write_mode(saved_mode())

