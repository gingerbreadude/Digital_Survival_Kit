import hashlib
import sys
sys.path.insert(0, "/usr/local/lib/kit-gps")
import kit_job_context as context
from kit_job_queue import queue_for, control_http
from pathlib import Path
import re
import shutil
import subprocess
import threading
from html.parser import HTMLParser
from functools import lru_cache
import time
from xml.etree import ElementTree

from flask import Blueprint, jsonify, request

downloads = Blueprint("downloads", __name__)
managed = Path("/srv/kiwix/zim/managed")
partial = managed / ".download.zim.part"
guard = threading.Lock()
status = {"state": "Idle", "detail": "Choose a Kiwix archive."}
queue = queue_for("library")


class CatalogLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.add(dict(attrs).get("href", ""))


@lru_cache(maxsize=12)
def catalog(category, hour):
    url = "https://download.kiwix.org/zim/" + (category + "/" if category else "")
    page = subprocess.check_output(
        ["/usr/bin/curl", "-fsSL", "--max-time", "25", "--max-filesize", "15000000", url],
        text=True, timeout=30
    )
    parser = CatalogLinks()
    parser.feed(page)
    if not category:
        return sorted(link[:-1] for link in parser.links if re.fullmatch(r"[a-z0-9_-]{1,40}/", link))
    return sorted(link for link in parser.links if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,155}\.zim", link))


@downloads.get("/catalog")
def get_catalog():
    category = request.args.get("category", "")
    if category and not re.fullmatch(r"[a-z0-9_-]{1,40}", category):
        return jsonify(error="Invalid category."), 400
    try:
        entries = catalog(category, int(time.time() // 3600))
        installed = {p.name for directory in (managed, managed.parent) for p in directory.glob("*.zim")}
        return jsonify(entries=entries, installed=sorted(installed), free=shutil.disk_usage(managed).free)
    except (OSError, subprocess.SubprocessError):
        return jsonify(error="The online Kiwix catalog is unavailable. Check the kit’s internet connection."), 503


def install_archive(category, filename):
    partial = context.work(managed) / ".download.zim.part"
    url = f"https://download.kiwix.org/zim/{category}/{filename}"
    ns = {"m": "urn:ietf:params:xml:ns:metalink"}
    try:
        payload = subprocess.check_output(
            ["/usr/bin/curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
             "--max-time", "40", "--max-filesize", "25000000", url + ".meta4"]
        )
        metadata = ElementTree.fromstring(payload).find("m:file", ns)
        if metadata is None or metadata.get("name") != filename:
            raise ValueError("Unexpected Kiwix archive metadata.")
        size = int(metadata.findtext("m:size", namespaces=ns))
        digest = metadata.findtext("m:hash[@type='sha-256']", namespaces=ns)
        if not digest or not re.fullmatch(r"[0-9a-fA-F]{64}", digest) or size <= 0:
            raise ValueError("Kiwix did not provide a valid checksum and size.")
        original_digest = context.remember("sha256", digest)
        if original_digest != digest:
            partial.unlink(missing_ok=True)
            raise ValueError("The source checksum changed. Start a new download from the catalog.")
        remaining = max(0, size - (partial.stat().st_size if partial.exists() else 0))
        if shutil.disk_usage(managed).free < remaining + 5_000_000_000:
            raise ValueError("Insufficient free space for this archive.")
        context.run(
            ["/usr/bin/curl", "-fSL", "--proto", "=https", "--proto-redir", "=https",
             "--retry", "5", "--speed-limit", "1024", "--speed-time", "120",
             "--continue-at", "-", "--max-filesize", str(size), "-o", str(partial), url],
            paths=[partial], total=size, detail="Downloading " + filename,
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if partial.stat().st_size != size:
            raise ValueError("Archive size did not match the catalog.")
        context.report("Verifying the library checksum…")
        with partial.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != digest.lower():
            partial.unlink(missing_ok=True)
            raise ValueError("Archive checksum did not match the catalog.")
        partial.replace(managed / filename)
        result = {"state": "Ready", "detail": f"{filename} verified. Open installed archives to activate it."}
    except (ValueError, OSError, ElementTree.ParseError, subprocess.SubprocessError) as error:
        result = {"state": "Failed", "detail": str(error)}
    with guard:
        status.update(result)


@downloads.post("/download")
def start_download():
    if request.headers.get("X-Kit-Library-Update") != "1":
        return "Use the admin dashboard to start a download.", 403
    if request.content_length is None or request.content_length > 512:
        return "Invalid request.", 400
    category = request.form.get("category", "")
    filename = request.form.get("filename", "")
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", category) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,155}\.zim", filename):
        return "Enter a valid category and exact .zim filename.", 400
    if any((directory / filename).exists() for directory in (managed, managed.parent)):
        return "That archive is already installed.", 409
    try:
        queue.enqueue("library", {"category": category, "filename": filename}, filename)
    except ValueError as error:
        return str(error), 400
    return "Download queued. View progress in Downloads.", 202


@downloads.get("/download-status")
def download_status():
    return jsonify(queue.latest())


@downloads.route("/jobs", methods=["GET", "POST"])
def jobs():
    if request.method == "POST" and request.headers.get("X-Kit-Job-Control") != "1":
        return "Invalid job request.", 403
    try:
        return jsonify(control_http(queue, request.method, request.get_json(silent=True)))
    except (ValueError, AttributeError, TypeError) as error:
        return str(error), 400

