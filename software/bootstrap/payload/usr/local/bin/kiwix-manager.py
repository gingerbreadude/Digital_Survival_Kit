#!/usr/bin/env python3

import os
import re
import json
import time
import signal
import subprocess
import threading
from pathlib import Path
from datetime import datetime
from flask import Flask, request, redirect, render_template_string

ZIM_DIR = Path("/srv/kiwix/zim")
STATE_FILE = Path("/var/lib/kiwix-manager/selection.json")

KIWIX_BIN = "/usr/bin/kiwix-serve"
KIWIX_PORT = 8080
MANAGER_PORT = 8081

from kit_library_download import downloads

app = Flask(__name__)
app.register_blueprint(downloads)
lock = threading.RLock()
process = None
current_file = None


def get_zim_files():
    return sorted(
        [p for folder in (ZIM_DIR, ZIM_DIR / "managed") for p in folder.glob("*.zim") if p.is_file()],
        key=sort_key,
        reverse=True
    )


def sort_key(path):
    match = re.search(r"(20\d{2})-(\d{2})", path.name)

    if match:
        year, month = map(int, match.groups())
        if 1 <= month <= 12:
            return (year, month, path.stat().st_mtime)

    return (0, 0, path.stat().st_mtime)


def get_saved_selection():
    try:
        data = json.loads(STATE_FILE.read_text())
        return data.get("filename")
    except (OSError, ValueError):
        return None


def save_selection(filename):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps({"filename": filename}))
    temp.replace(STATE_FILE)


def stop_kiwix():
    global process

    if process is not None and process.poll() is None:
        process.terminate()

        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    process = None


def start_kiwix(path):
    global process, current_file

    with lock:
        stop_kiwix()

        process = subprocess.Popen([
            KIWIX_BIN,
            "--port", str(KIWIX_PORT),
            str(path)
        ])

        time.sleep(0.5)

        if process.poll() is not None:
            current_file = None
            raise RuntimeError("Kiwix failed to start")

        current_file = path.name


def select_initial_file():
    files = get_zim_files()

    if not files:
        print("No ZIM files found", flush=True)
        return

    saved = get_saved_selection()
    selected = next(
        (p for p in files if p.name == saved),
        files[0]
    )

    start_kiwix(selected)


PAGE = """
<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kiwix Library Manager</title>
<style>
body {
    font-family: system-ui, sans-serif;
    background: #15191f;
    color: #e9edf2;
    max-width: 700px;
    margin: 50px auto;
    padding: 20px;
}
h1 { color: #fff; }
.card {
    background: #242b35;
    padding: 18px;
    margin: 12px 0;
    border-radius: 10px;
}
button, a.button {
    background: #4779d6;
    color: white;
    padding: 10px 16px;
    border: none;
    border-radius: 6px;
    cursor: pointer;
    text-decoration: none;
    display: inline-block;
}
button:disabled {
    background: #526070;
    cursor: default;
}
small { color: #aab5c3; }
</style>
</head>
<body><link rel="stylesheet" href="/home-button.css"><nav class="kit-home-nav"><a class="kit-home-button" href="/">Kit Home</a></nav>
<h1>Offline Knowledge Library</h1>
<p><a href="/manager/">Kit Administration</a> · <a href="/manager/maps/">Map Data Updates</a></p>
<p>Currently serving: <strong>{{ current or "None" }}</strong></p>
<a class="button" href="http://{{ host }}:8080/">Open Wikipedia</a>
<h2>Available archives</h2>
{% for file in files %}
<div class="card">
<strong>{{ file.name }}</strong>
<p><small>{{ "%.2f"|format(file.stat().st_size / 1073741824) }} GiB</small></p>
<form method="post" action="/manager/library/select">
<input type="hidden" name="filename" value="{{ file.name }}">
<button type="submit" {% if file.name == current %}disabled{% endif %}>
{% if file.name == current %}Currently Active{% else %}Switch to This Archive{% endif %}
</button>
</form>
</div>
{% endfor %}
{% if not files %}
<p>No ZIM archives found in /srv/kiwix/zim.</p>
{% endif %}
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(
        PAGE,
        files=get_zim_files(),
        current=current_file,
        host=request.host.split(":")[0]
    )


@app.route("/select", methods=["POST"])
def select():
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return "Cross-site request blocked", 403
    filename = request.form.get("filename", "")
    files = get_zim_files()

    selected = next(
        (p for p in files if p.name == filename),
        None
    )

    if selected is None:
        return "Invalid archive selection", 400

    try:
        start_kiwix(selected)
        save_selection(selected.name)
    except Exception as exc:
        return f"Unable to start Kiwix: {exc}", 500

    return redirect("/manager/library/")


def shutdown(signum, frame):
    stop_kiwix()
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    select_initial_file()

    app.run(
        host="127.0.0.1",
        port=MANAGER_PORT,
        threaded=True,
        use_reloader=False
    )
