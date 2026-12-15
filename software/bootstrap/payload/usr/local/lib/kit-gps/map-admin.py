import gnss_control
import kit_regions
import kit_job_context as context
from kit_job_queue import queue_for, control_http
from datetime import date, timedelta, timezone, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from urllib.parse import parse_qs

MAPS = Path("/var/cache/kit-map-public")
MAPS.mkdir(mode=0o755, exist_ok=True)
os.chmod(MAPS, 0o755)
WORK = MAPS / ".work"
WORK.mkdir(mode=0o700, exist_ok=True)
status = {"state": "Idle", "detail": "Choose an archive and a Protomaps build date."}
lock = threading.Lock()
queue = queue_for("maps")


def update(name, stamp):
    archive = context.work(WORK) / (name + ".pmtiles")
    url = "https://build.protomaps.com/" + stamp + ".pmtiles"
    try:
        remembered = context.remember("build")
        if remembered:
            stamp = remembered
            url = "https://build.protomaps.com/" + stamp + ".pmtiles"
        if stamp == "latest":
            for age in range(8):
                candidate = (datetime.now(timezone.utc).date() - timedelta(days=age)).strftime("%Y%m%d")
                probe = subprocess.run(
                    ["/usr/bin/curl", "-fsSI", "--max-time", "10",
                     "https://build.protomaps.com/" + candidate + ".pmtiles"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                if probe.returncode == 0:
                    stamp = candidate
                    url = "https://build.protomaps.com/" + stamp + ".pmtiles"
                    break
            else:
                raise ValueError("No recent map build was found. Check internet access or choose a date.")
            with lock:
                status.update(detail=f"Downloading {name.title()} build {stamp}.")
        context.remember("build", stamp)
        headers = subprocess.check_output(
            ["/usr/bin/curl", "-fsSI", "--max-time", "20", url], text=True
        )
        lengths = re.findall(r"^content-length:\s*([0-9]+)", headers, re.I | re.M)
        if not lengths:
            raise ValueError("The map catalog did not report an archive size.")
        size = int(lengths[-1])
        needed = max(0, size - (archive.stat().st_size if archive.exists() else 0)) if name == "world" else 3_000_000_000
        if size <= 0 or shutil.disk_usage(WORK).free < needed + 5_000_000_000:
            raise ValueError("Insufficient free space for a verified replacement.")
        command = ["/usr/bin/wget", "-c", "--timeout=45", "--tries=8",
                   "--progress=dot:giga", "-O", str(archive), url]
        context.run(command, paths=[archive], total=size if name == "world" else None,
                    detail="Downloading " + name + " basemap", check=True)
        if name == "world" and archive.stat().st_size != size:
            raise ValueError("Download size does not match the source.")
        context.report("Verifying the map archive…")
        try:
            subprocess.run(["/usr/local/lib/kit-gps/pmtiles", "verify", str(archive)], check=True)
        except subprocess.CalledProcessError:
            archive.unlink(missing_ok=True)
            raise ValueError("Map verification failed. Retry will download a clean copy.")
        archive.chmod(0o644)
        os.replace(archive, MAPS / (name + ".pmtiles"))
        with lock:
            status.update(state="Ready", detail=f"{name.title()} build {stamp} published.")
    except Exception as error:
        with lock:
            status.update(state="Failed", detail=f"{type(error).__name__}: {error}")


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, mime, code=200):
        body = data.encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def map_busy(self):
        with lock:
            return status["state"] == "Updating"

    def do_GET(self):
        if self.path == "/jobs":
            self.reply(json.dumps(control_http(queue, "GET")), "application/json")
            return
        if gnss_control.handle(self):
            return
        if kit_regions.handle(self):
            return
        if self.path == "/status":
            snapshot = queue.latest({"map"})
            self.reply(json.dumps(snapshot), "application/json")
        elif self.path == "/":
            self.reply(Path("/usr/local/lib/kit-gps/map-admin.html").read_text(), "text/html; charset=utf-8")
        elif self.path == "/gnss-ui.js":
            self.reply(Path("/usr/local/lib/kit-gps/gnss-ui.js").read_text(), "text/javascript")
        elif self.path == "/area-ui.js":
            self.reply(Path("/usr/local/lib/kit-gps/area-ui.js").read_text(), "text/javascript")
        elif self.path == "/app.js":
            self.reply(Path("/usr/local/lib/kit-gps/map-admin.js").read_text(), "text/javascript")
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/jobs":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("X-Kit-Job-Control") != "1" or not 0 < length <= 512:
                    raise ValueError("Invalid job request.")
                result = control_http(queue, "POST", json.loads(self.rfile.read(length)))
                self.reply(json.dumps(result), "application/json")
            except (ValueError, TypeError, AttributeError) as error:
                self.reply(str(error), "text/plain", 400)
            return
        if gnss_control.handle(self):
            return
        if kit_regions.handle(self):
            return
        if self.path != "/update":
            self.send_error(404)
            return
        if self.headers.get("X-Kit-Map-Update") != "1":
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 256:
                raise ValueError()
            values = parse_qs(self.rfile.read(length).decode(), strict_parsing=True)
            name, stamp = values["map"][0], values["build"][0]
            if name != "world" or (stamp != "latest" and not re.fullmatch(r"[0-9]{8}", stamp)):
                raise ValueError()
            if stamp != "latest":
                date.fromisoformat(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")
        except (KeyError, UnicodeError, ValueError):
            self.send_error(400, "Choose a map and enter a build date as YYYYMMDD.")
            return
        try:
            queue.enqueue("map", {"map": name, "build": stamp}, "Basemap · " + name.title())
            self.reply("Map download queued. View progress in Downloads.", "text/plain", 202)
        except ValueError as error:
            self.reply(str(error), "text/plain", 400)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8083), Handler).serve_forever()

