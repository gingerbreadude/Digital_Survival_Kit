"""Linked kits: kits that hold the same link code share messages, places, and files over any network they both are on.

That can be an OpenMANET node on the Ethernet port, a shared Wi-Fi, or one cable. Everything between kits is encrypted with the link code.
A radio channel is passed on only if it is chosen on both kits and both already have its key. Nothing from here goes out by radio."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
from threading import BoundedSemaphore, RLock, Thread
import time
import urllib.error
import urllib.request
import zlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import kit_add
from kit_bridge import IMPORTANT
from kit_core import LOOSE, NUMBERED, TAG
from kit_network import HOTSPOT, HOTSPOTS
from kit_track import SAME, kit_fix, metres

KITS = "prv:Between kits"                      # The conversation all linked kits share. Too long for a radio channel's name
PORT = int(os.environ.get("KIT_PEERS_PORT", 8470))
BIND = os.environ.get("KIT_PEERS_BIND", "0.0.0.0")
VIDEOS = Path(os.environ.get("KIT_VIDEO_MEDIA", "/srv/kit-videos"))
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
HELLO, TURN = b"KITLINK1", (10, 60)            # Seconds between visits to a kit that answers, and to one that does not
NOBODY = ("", "kit", "!00000000", "!ffffffff")  # Stands for a radio that a kit does not know
KEEP = 2000                                    # Messages
CHUNK, MOST = 1 << 20, 4 << 20
DAY = 86400
log = logging.getLogger("kit-mesh.kits")
words = kit_add.words


def tidy_code(text):
    code = re.sub(r"[^A-Z0-9]", "", str(text).upper())
    if len(code) != 28 or set(code) - set(LETTERS):
        raise ValueError("That is not a link code. It has 28 letters and numbers.")
    return code


def machine():
    """A fingerprint of this Pi and its drive, or "" if they cannot be read. It is never shown or sent."""
    try:
        drive = re.search(r"\broot=(\S+)", Path(os.environ.get("KIT_CMDLINE", "/proc/cmdline")).read_text())[1]
        return hashlib.sha256(Path(os.environ.get("KIT_SERIAL", "/proc/device-tree/serial-number")).read_bytes() + drive.encode()).hexdigest()[:16]
    except (OSError, TypeError):
        return ""


class Box:
    """Seals what goes between kits. `about` ties an answer to its question, so an old answer cannot be played back."""
    def __init__(self, code):
        self.key = hashlib.scrypt(code.encode(), salt=b"survival-kit-link-1", n=2 ** 14, r=8, p=1, dklen=32)
        self.lock = AESGCM(hmac.digest(self.key, b"seal", "sha256"))

    def seal(self, data, about):
        nonce = secrets.token_bytes(12)
        return nonce + self.lock.encrypt(nonce, data, about)

    def open(self, data, about):
        if len(data) < 28:
            raise InvalidTag
        return self.lock.decrypt(data[:12], data[12:], about)

    def pack(self, thing, about):
        return self.seal(zlib.compress(json.dumps(thing, ensure_ascii=False).encode()), about)

    def unpack(self, data, about):
        plain = zlib.decompressobj()
        text = plain.decompress(self.open(data, about), MOST)
        if plain.unconsumed_tail:
            raise ValueError("too large")
        thing = json.loads(text)
        if not isinstance(thing, dict):
            raise ValueError("not an answer")
        return thing

    def mark(self, base):
        """What a channel is called between kits. Only a kit with the channel's own key can work it out."""
        return hmac.new(self.key, b"channel" + bytes.fromhex(base), "sha256").hexdigest()[:32]


# OpenMANET ------------------------------------------------------------------------------------------------
class Manet:
    """Reads the state of an OpenMANET node next to the kit. Changes nothing on it."""
    NET, PORT = ipaddress.ip_network(os.environ.get("KIT_MANET_NET", "10.41.0.0/16")), int(os.environ.get("KIT_MANET_PORT", 8087))

    def __init__(self, network):
        self.network, self.found, self.at, self.said = network, None, 0, ""

    def ask(self, address, service, method):
        question = urllib.request.Request(f"http://{address}:{self.PORT}/openmanet.service.v1.{service}/{method}", data=b"{}", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(question, timeout=4) as answer:
            data = json.loads(answer.read(500_000))
        if not isinstance(data, dict):
            raise ValueError
        return data

    def candidates(self, extra=""):
        nets = [n for n in self.network.state()["networks"] if any(ipaddress.ip_network(s).version == 4 and ipaddress.ip_network(s).overlaps(self.NET) for s in n["subnets"])]
        found, devices = [extra] if extra else [], {n["device"] for n in nets}
        try:
            for line in Path("/proc/net/route").read_text().splitlines()[1:]:
                part = line.split()
                if part[0] in devices and part[1] == "00000000":
                    found.append(socket.inet_ntoa(bytes.fromhex(part[2])[::-1]))
            for line in Path("/proc/net/arp").read_text().splitlines()[1:]:
                part = line.split()
                if part[5] in devices and part[0].endswith(".1") and part[2] != "0x0":
                    found.append(part[0])
        except (OSError, IndexError, ValueError):
            pass
        if nets:
            found.append("10.41.254.1")                         # A node that was never set up
        return list(dict.fromkeys(found))[:6]

    def look(self, extra=""):
        self.at, self.said = time.time(), ""
        for address in self.candidates(extra):
            try:
                nodes = self.ask(address, "NodeService", "ListNodes").get("nodes") or []
            except (OSError, ValueError, urllib.error.URLError):
                continue
            result = {"address": address, "nodes": [], "neighbors": [], "gateway": None}
            for node in nodes[:200]:
                try:
                    place = {k.lower(): float(v) for k, v in (node.get("position") or {}).items() if k.lower() in ("latitude", "longitude", "altitude")}
                    lat, lon = place.get("latitude"), place.get("longitude")
                    good = lat is not None and lon is not None and abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon)
                    result["nodes"].append({"mac": words(node.get("mac"), 20), "name": words(node.get("hostname"), 40) or "node", "address": words(node.get("ipaddr"), 40), "place": [lat, lon] if good else None, "alt": round(place.get("altitude", 0)) if good else None})
                except (AttributeError, TypeError, ValueError):
                    continue
            try:
                for one in (self.ask(address, "MeshNeighborService", "ListMeshNeighbors").get("neighbors") or [])[:100]:
                    signal = one.get("signal", one.get("signalStrength"))
                    result["neighbors"].append({"name": words(one.get("neighbor") or one.get("hardwareAddress"), 40), "signal": int(signal) if signal is not None else None})
                result["gateway"] = bool((self.ask(address, "StatusService", "GetServiceStatus").get("status") or {}).get("isMeshGateway"))
            except (OSError, ValueError, TypeError, AttributeError, urllib.error.URLError):
                self.said = "Part of the node’s state could not be read."
            self.found = result
            return
        self.found = None


# Linked kits ----------------------------------------------------------------------------------------------
class Peers:
    def __init__(self, radio, core, tracker, network, adding, connect, setting, set_setting):
        self.radio, self.core, self.tracker, self.network, self.adding = radio, core, tracker, network, adding
        self.connect, self.setting, self.set_setting = connect, setting, set_setting
        self.lock, self.run_id, self.server, self.box, self.box_code = RLock(), secrets.token_bytes(8), None, None, ""
        self.heard, self.live, self.busy, self.strangers, self.copies = {}, {}, set(), {}, {}
        self.manet, self.workers = Manet(network), ThreadPoolExecutor(4)
        self.on_message = lambda conv, name, body: None
        with closing(connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS kit_items (uid TEXT PRIMARY KEY, message INTEGER)")
            db.execute("CREATE INDEX IF NOT EXISTS by_message ON kit_items(message)")
            if "sender" not in [c["name"] for c in db.execute("PRAGMA table_info(kit_items)")]:
                db.execute("ALTER TABLE kit_items ADD COLUMN sender TEXT NOT NULL DEFAULT ''")      # The MeshCore radio that another kit sent it with
        self.saved = {"code": "", "id": secrets.token_hex(6), "name": "", "store": secrets.token_hex(6), "own": [], "machine": "", "share": [], "bases": {}, "places": True, "files": True, "self": False, "nodes": False, "peers": {}, "addresses": [], "node": "",
                      **json.loads(setting("kits", "{}"))}

        self.know_myself()

    def save(self):
        self.set_setting("kits", json.dumps(self.saved))

    def know_myself(self):
        """A kit that starts from a copied drive, or from a backup on another Pi, is another kit. Two kits with one identity would take each other's messages for their own."""
        here = machine()
        if here and self.saved["machine"] != here:
            if self.saved["machine"]:
                log.warning("This is another Pi or drive than before, so this kit has a new identity for linked kits")
                self.saved.update(id=secrets.token_hex(6), store=secrets.token_hex(6))
            self.saved["machine"] = here
            self.save()

    def on(self):
        return bool(self.saved["code"])

    def name(self):
        return self.saved["name"] or words(self.setting("home_name"), 30) or "Survival Kit"

    def seal(self):
        with self.lock:
            if self.box_code != self.saved["code"]:
                self.box, self.box_code = Box(self.saved["code"]), self.saved["code"]
            return self.box

    # Channels --------------------------------------------------------------------------------------------
    def channel(self):
        """The conversation between kits, in the form of a radio channel."""
        return [{"index": None, "name": KITS[4:], "public": False, "conv": KITS, "net": "kits", "max": 1000}] if self.on() else []

    def learn(self):
        """Remembers a fingerprint of each channel's key, so channels stay shared while a radio is away."""
        bases = {}
        self.own()
        with self.radio.lock:
            node = self.radio.iface and self.radio.iface.localNode
            for channel in self.radio.channels() if node else []:
                bases[channel["conv"]] = hashlib.sha256(b"tastic" + channel["conv"].encode() + bytes(node.channels[channel["index"]].settings.psk)).hexdigest()
        for slot in self.core.slots if self.core.link else []:
            bases[slot["conv"]] = hashlib.sha256(b"core" + slot["conv"].encode() + bytes(slot["secret"])).hexdigest()
        if any(self.saved["bases"].get(k) != v for k, v in bases.items()):
            with self.lock:
                self.saved["bases"].update(bases)
                self.save()

    def own(self):
        """The Meshtastic radios that were this kit's own."""
        mine = f"!{self.radio.iface.myInfo.my_node_num:08x}" if self.radio.iface and self.radio.iface.myInfo else ""
        if mine and mine not in self.saved["own"]:
            with self.lock:
                self.saved["own"] = [*self.saved["own"], mine][-20:]
                self.save()
        return self.saved["own"]

    def shared(self):
        """{name between kits: conversation here}"""
        box = self.seal()
        return {"kits": KITS, **{box.mark(self.saved["bases"][c]): c for c in self.saved["share"] if c in self.saved["bases"]}}

    def core_name(self):
        said = self.core.summary()
        return words(said["home_name"] or said["name"], 40)

    def sender(self, row):
        """The name of the MeshCore radio a message came from, or "" if that is not certain. MeshCore messages have no number to compare."""
        if row["outgoing"]:
            return self.core_name() if row["conv"].endswith(TAG) else ""
        return row["sender"] or (words(row["name"], 40) if row["node"].startswith("core:") and row["name"] != "Unknown" else "")

    # What this kit tells ----------------------------------------------------------------------------------
    def news(self, after, wanted):
        """Messages after this number, on the channels both kits share."""
        shared = {conv: mark for mark, conv in self.shared().items() if mark in wanted}
        own = self.own()
        with closing(self.connect()) as db, db:
            top = db.execute("SELECT MAX(id) FROM messages").fetchone()[0] or 0
            rows = db.execute(f"SELECT m.*, k.uid, COALESCE(k.sender,'') AS sender FROM messages m LEFT JOIN kit_items k ON k.message = m.id WHERE m.id > ? AND m.at > ? AND m.status != 'failed' AND m.conv IN ({','.join('?' * len(shared))}) ORDER BY m.id LIMIT 101",
                              (after, time.time() - 7 * DAY, *shared)).fetchall()
            items = []
            for row in rows[:100]:
                number = row["packet"] if NUMBERED <= (row["packet"] or 0) < LOOSE else None
                packet = row["packet"] if (row["packet"] or 0) < NUMBERED else None
                node = row["node"] if not row["outgoing"] else row["writer"] or (own[0] if packet and len(own) == 1 else "kit:" + self.saved["id"])
                uid = row["uid"] or (f"core/{number}" if number else f"{node}/{packet}" if packet and node not in NOBODY else f"{self.saved['id']}/{self.saved['store']}/{row['id']}-{row['at']:.3f}")      # The time: a copy of this kit, or a backup put back, counts its rows again
                if not row["uid"]:
                    db.execute("INSERT OR IGNORE INTO kit_items VALUES(?,?,?)", (uid, row["id"], ""))
                items.append({"uid": uid, "channel": shared[row["conv"]], "node": node, "name": self.name() if row["outgoing"] else row["name"], "body": row["body"], "at": row["at"], "packet": packet, "number": number, "sender": self.sender(row)})
        more = len(rows) > 100
        return items, rows[99]["id"] if more else top, more

    def place_mark(self, number):
        """Goes with the number of the last message another kit has. When a backup was put back here, the number belongs to another message. The mark then
        differs, and the other kit gets everything of the last days again. It skips what it has. Older versions only keep it and send it back."""
        with closing(self.connect()) as db:
            row = db.execute("SELECT conv, node, body FROM messages WHERE id=?", (number,)).fetchone()
        return self.saved["store"][:12] + hashlib.sha256(json.dumps(tuple(row) if row else number).encode()).hexdigest()[:8]

    def places(self, wanted):
        if not self.saved["places"]:
            return []
        shared = {conv: mark for mark, conv in self.shared().items() if mark in wanted}
        with closing(self.connect()) as db:
            rows = db.execute(f"SELECT node, name, conv, lat, lon, alt, bits, MAX(at) AS at FROM positions WHERE at > ? AND conv IN ({','.join('?' * len(shared))}) GROUP BY node, conv ORDER BY at DESC LIMIT 400", (time.time() - DAY, *shared)).fetchall()
        return [{"channel": shared[r["conv"]], **{k: r[k] for k in ("node", "name", "lat", "lon", "alt", "bits", "at")}} for r in rows]

    def serves(self, visitor):
        """Can that kit's people open this kit's pages?"""
        state = self.network.state()
        try:
            address = ipaddress.ip_address(visitor)
        except ValueError:
            return False
        for net in state["networks"]:
            if any(address in ipaddress.ip_network(s) for s in net["subnets"]):
                return net["mode"] == "serve" and not net["waits"] and (not net["only"] or any(address in ipaddress.ip_network(n) for n in net["only"]))
        return bool(state["hotspot"] and any(address in ipaddress.ip_network(n) for n in HOTSPOTS))

    def files(self):
        """What other kits may copy: only what every guest of this kit can already open. {(kind, id): row with its path}"""
        found = {}

        def put(kind, key, name, path, ending, topic=""):
            try:
                about = path.stat()
            except OSError:
                return
            found[kind, key] = {"kind": kind, "id": key, "name": words(name, 120) or key, "file": key + ending if ending != path.suffix or kind != "files" else path.name, "size": about.st_size, "stamp": int(about.st_mtime), "topic": words(topic, 60), "path": path}

        def read(path, fallback):
            try:
                return json.loads(path.read_text())
            except (OSError, ValueError):
                return fallback
        for row in read(kit_add.FILES / "list.json", []):
            path = kit_add.FILES / str(row["id"]) / str(row["file"])
            put("files", row["id"], row["name"], path, path.suffix, row.get("topic"))
        for row in read(kit_add.MAPS / "shared/list.json", []):
            path = kit_add.MAPS / "shared" / str(row["id"]) / str(row["file"])
            put("maps", row["id"], row["name"], path, path.suffix)
        for row in read(kit_add.MAPS / "regions/catalog.json", {}).get("regions", []):
            old = str(row.get("legacy") or "")
            put("maps", row["id"], row["name"], kit_add.MAPS / (old + ".pmtiles") if re.fullmatch(r"[a-z0-9-]+", old) else kit_add.MAPS / "regions" / str(row["id"]) / "map.pmtiles", ".pmtiles")
        for path in sorted({*kit_add.ZIMS.glob("*.zim"), *kit_add.ZIMS.parent.glob("*.zim")}):
            put("library", path.stem, path.stem.replace("_", " "), path, ".zim")
        for path in VIDEOS.glob("[!.]*/video.mp4"):
            put("video", path.parent.name, *self.title(path.parent)[:1], path, ".mp4", self.title(path.parent)[1])
        return found

    titles = {}

    def title(self, folder):
        if folder.name not in self.titles:
            name, topic = folder.name, ""
            for about in ("about.json", "video.info.json"):
                try:
                    data = json.loads((folder / about).read_text())
                    name, topic = data.get("title") or name, data.get("topic") or ""
                    break
                except (OSError, ValueError, AttributeError):
                    continue
            self.titles[folder.name] = (name, topic)
        return self.titles[folder.name]

    def answer(self, asked, visitor):
        """Answers a linked kit. The caller already proved that it holds the link code."""
        what = asked.get("what")
        if what == "news":
            wanted = [m for m in asked.get("channels", []) if isinstance(m, str)][:60]
            after = asked["after"] if type(asked.get("after")) is int and self.place_mark(asked["after"]) == asked.get("store") else 0
            items, cursor, more = self.news(after, wanted)
            places = self.places(wanted)
            mark = hashlib.sha256(json.dumps(places).encode()).hexdigest()[:16]
            return {"id": self.saved["id"], "name": self.name(), "now": time.time(), "store": self.place_mark(cursor), "after": cursor, "more": more, "items": items, "places": None if mark == asked.get("mark") else places, "mark": mark,
                    "serves": self.serves(visitor), "files": self.saved["files"], "both": len(set(wanted) & set(self.shared())) - 1}
        if what == "files" and self.saved["files"]:
            return {"files": [{k: v for k, v in row.items() if k != "path"} for row in self.files().values()][:3000]}
        return {"error": "This kit does not share files." if what in ("files", "file") else "This kit does not know that question."}

    def piece(self, asked):
        """One part of a file, or None."""
        row = self.files().get((asked.get("kind"), asked.get("id"))) if self.saved["files"] else None
        at = asked.get("at")
        if not row or type(at) is not int or not 0 <= at < row["size"] or asked.get("size") != row["size"] or asked.get("stamp") != row["stamp"]:
            return None
        with row["path"].open("rb") as stream:
            stream.seek(at)
            return stream.read(CHUNK)

    def listen(self):
        peers, slots = self, BoundedSemaphore(8)

        class Door(BaseHTTPRequestHandler):
            timeout, server_version, sys_version = 20, "kit", ""

            def log_message(self, *_):
                pass

            def end(self, code, data=b""):
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            def do_POST(self):
                if not slots.acquire(blocking=False):
                    return self.end(503)
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                    if self.path != "/kit" or not 28 <= size <= 65536 or not peers.on():
                        return self.end(404)
                    data, box = self.rfile.read(size), peers.seal()
                    try:
                        asked = box.unpack(data, b"ask")
                    except (InvalidTag, ValueError, zlib.error):
                        return self.end(403)
                    about = b"answer" + data[:12]
                    peers.meet(self.client_address[0], asked)
                    if asked.get("what") == "file":
                        part = peers.piece(asked)
                        return self.end(200, box.seal(b"1" + part if part is not None else b"0", about))
                    self.end(200, box.pack(peers.answer(asked, self.client_address[0]), about))
                except (OSError, ValueError, TypeError, KeyError) as error:
                    log.info("A linked kit's question failed: %s", type(error).__name__)
                finally:
                    slots.release()

        class Hall(ThreadingHTTPServer):
            daemon_threads, allow_reuse_address = True, True

            def handle_error(self, *_):
                pass
        server = Hall((BIND, PORT), Door)
        Thread(target=server.serve_forever, daemon=True).start()
        return server

    # What this kit asks -----------------------------------------------------------------------------------
    def ask(self, address, question, raw=False, seconds=8):
        box = self.seal()
        data = box.pack({**question, "from": self.saved["id"], "port": PORT}, b"ask")
        host = f"[{address}]" if ":" in address else address
        with urllib.request.urlopen(urllib.request.Request(f"http://{host}:{PORT}/kit", data=data, headers={"Content-Type": "application/octet-stream"}), timeout=seconds) as answer:
            sealed = answer.read(MOST + 100)
        return box.open(sealed, b"answer" + data[:12]) if raw else box.unpack(sealed, b"answer" + data[:12])

    def meet(self, address, said):
        """A kit called or spoke up, so visit it too."""
        if said.get("from") != self.saved["id"]:
            with self.lock:
                self.heard[address] = time.time()
                if len(self.heard) > 60:
                    self.heard.pop(min(self.heard, key=self.heard.get))

    def visit(self, address):
        try:
            peer = next((p for p in self.saved["peers"].values() if p["address"] == address), {})
            for _ in range(20):
                answer = self.ask(address, {"what": "news", "channels": list(self.shared()), "store": peer.get("store"), "after": peer.get("after", 0), "mark": self.live.get(peer.get("id"), {}).get("mark")})
                key = answer["id"]
                if not re.fullmatch(r"[0-9a-f]{12}", str(key)) or key == self.saved["id"]:
                    with self.lock:
                        self.heard.pop(address, None)
                    return
                old = self.saved["peers"].get(key, {})
                if old and old.get("address") != address and str(old.get("store"))[:12] == str(answer["store"])[:12] and peer.get("id") != key:
                    peer = {**old, "address": address}                   # The same kit at a new address: go on where it stopped
                    with self.lock:
                        self.saved["peers"][key] = peer
                    continue
                self.take(answer)
                peer = {"id": key, "name": words(answer.get("name"), 30) or "Survival Kit", "address": address, "store": str(answer["store"])[:20], "after": int(answer["after"]), "last": time.time()}
                with self.lock:
                    changed = {k: v for k, v in old.items() if k != "last"} != {k: v for k, v in peer.items() if k != "last"} or peer["last"] - old.get("last", 0) > 600
                    self.saved["peers"][key] = peer
                    self.live[key] = {"at": time.time(), "mark": answer.get("mark"), "serves": bool(answer.get("serves")), "files": bool(answer.get("files")), "both": max(0, int(answer.get("both") or 0)), "clock": round(answer["now"] - time.time())}
                    if changed:
                        self.save()
                if not answer.get("more"):
                    break
        except InvalidTag:
            pass
        except urllib.error.HTTPError as error:
            if error.code == 403:
                self.strangers[address] = time.time()
        except (OSError, ValueError, KeyError, TypeError, zlib.error, urllib.error.URLError) as error:
            log.debug("%s: %s", address, error)
        except Exception:
            log.exception("Linked kit")
        finally:
            with self.lock:
                self.busy.discard(address)

    def take(self, answer):
        """Stores what is new. Clocks can differ, so times are moved to this kit's clock."""
        shared, now = self.shared(), time.time()
        self.own()
        shift = now - float(answer["now"])
        shift = shift if abs(shift) > 60 else 0
        fresh, by = [], words(answer.get("name"), 30) or "another kit"
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")                        # Two kits may bring the same message at the same time
            for item in answer.get("items", [])[:100]:
                conv, uid, body = shared.get(item.get("channel")), str(item.get("uid"))[:120], str(item.get("body"))[:1000]
                if not conv or not body:
                    continue
                had = db.execute("SELECT m.body FROM kit_items k LEFT JOIN messages m ON m.id=k.message WHERE k.uid=?", (uid,)).fetchone()
                again = had and had["body"] not in (None, body)      # The number was used before, for other words: this is a new message
                if again:
                    uid = f"{uid[:100]}#{hashlib.sha256(body.encode()).hexdigest()[:12]}"
                    had = db.execute("SELECT 1 FROM kit_items WHERE uid=?", (uid,)).fetchone()
                if had:
                    continue
                at, node, name = min(float(item["at"]) + shift, now), words(item.get("node"), 40), words(item.get("name"), 40) or "Unknown"
                packet = next((n for n in (item.get("number"), item.get("packet")) if type(n) is int and 0 < n < LOOSE), None)
                sender = words(item.get("sender"), 40) or (name if node.startswith("core:") and name != "Unknown" else "")
                if conv == KITS:
                    same = None
                elif packet and packet >= NUMBERED:             # MeshCore. The number is a fingerprint of the sender's name, time and words
                    same = db.execute("SELECT id FROM messages WHERE packet=? AND conv=? AND body=?", (packet, conv, body)).fetchone()
                elif packet:                                    # This kit's own radio may have heard or sent it
                    same = self.same_packet(db, conv, packet, node, body)
                else:                                           # Nothing proves that it is the same as another one
                    same = None
                if same:
                    db.execute("INSERT OR IGNORE INTO kit_items VALUES(?,?,?)", (uid, same["id"], sender))
                    continue
                row = db.execute("INSERT INTO messages(conv,outgoing,node,name,body,at,packet,status,detail) VALUES(?,0,?,?,?,?,?,'received',?)", (conv, node or "kit", name, body, at, packet, "Through the kit “" + by + "”"))
                db.execute("INSERT INTO kit_items VALUES(?,?,?)", (uid, row.lastrowid, sender))
                if now - at < 900:
                    fresh.append((conv, name, body))
            last = db.execute("SELECT MAX(id) FROM messages").fetchone()[0] or 0
            db.execute("DELETE FROM messages WHERE id <= ?", (last - KEEP,))
            db.execute("DELETE FROM kit_items WHERE message <= ?", (last - 10 * KEEP,))      # Kept longer, so no kit brings an old message back
        for place in (answer.get("places") or [])[:400] if self.saved["places"] else []:
            conv, node = shared.get(place.get("channel")), words(place.get("node"), 60)
            lat, lon, at = float(place["lat"]), float(place["lon"]), min(float(place["at"]) + shift, now)
            if not conv or not node or node == "kit:" + self.saved["id"] or node == self.radio.summary()["id"] or not (abs(lat) <= 90 and abs(lon) <= 180) or at < now - DAY:
                continue
            with closing(self.connect()) as db:
                last = db.execute("SELECT MAX(at) FROM positions WHERE node=? AND conv=?", (node, conv)).fetchone()[0]
            if not last or at > last + 5:
                bits = place["bits"] if type(place.get("bits")) is int else None
                self.place(node, words(place.get("name"), 40) or node, conv, lat, lon, int(place["alt"]) if isinstance(place.get("alt"), (int, float)) else None, bits, at)
        for n, item in enumerate(fresh):                          # After a while apart, many come at once. Not all of them ring, but every important one does
            if n >= len(fresh) - 5 or IMPORTANT.match(item[2]):
                self.on_message(*item)

    def same_packet(self, db, conv, packet, node, body):
        """The same message by its packet number. Every radio counts its own packets, so two radios can use the same number, and one radio can use it again.
        So the text must match, and the ID of the radio that wrote it. A name proves nothing: two people may both be "John". Without an ID on both sides,
        both messages stay: a double is better than a missing person."""
        for row in db.execute("SELECT id, outgoing, node, body, writer FROM messages WHERE packet=? AND conv=? ORDER BY id DESC", (packet, conv)) if node not in NOBODY else ():
            wrote = row["node"] if not row["outgoing"] else row["writer"] or (node if node in self.saved["own"] else "")
            if row["body"] == body and wrote == node:
                return row
        return None

    def place(self, node, name, conv, lat, lon, alt, bits, at):
        """Like the tracker's own, but this does not count as a radio that this kit heard."""
        with closing(self.connect()) as db, db:
            last = db.execute("SELECT * FROM positions WHERE node=? AND conv=? ORDER BY at DESC, id DESC LIMIT 1", (node, conv)).fetchone()
            if last and last["bits"] == bits and metres((last["lat"], last["lon"]), (lat, lon)) < SAME:
                db.execute("UPDATE positions SET at=MAX(at,?), name=?, alt=? WHERE id=?", (at, name, alt, last["id"]))
            else:
                db.execute("INSERT INTO positions(node,name,conv,lat,lon,alt,bits,first,at) VALUES(?,?,?,?,?,?,?,?,?)", (node, name, conv, lat, lon, alt, bits, at, at))

    def send(self, conv, text, source, store):
        """People write to all linked kits. The others collect it when they can."""
        if not self.on():
            raise ValueError("This kit is not linked to other kits any more.")
        return store(conv, True, source, "Survival Kit", text, None, "sent", "Linked kits collect it")

    # Copying files ----------------------------------------------------------------------------------------
    def browse(self, key):
        peer = self.saved["peers"].get(key)
        if not peer:
            raise ValueError("That kit is not linked any more.")
        try:
            answer = self.ask(peer["address"], {"what": "files"}, seconds=20)
        except (OSError, ValueError, InvalidTag, zlib.error, urllib.error.URLError):
            raise ValueError("That kit does not answer now. Try again when it is in range.") from None
        if answer.get("error"):
            raise ValueError(words(answer["error"], 200))
        have = {(row["kind"], row["size"], row["name"]) for row in self.files().values()}
        rows = []
        for row in answer.get("files", [])[:3000]:
            if row.get("kind") in kit_add.KINDS and type(row.get("size")) is int and type(row.get("stamp")) is int:
                rows.append({"kind": row["kind"], "id": words(row.get("id"), 160), "name": words(row.get("name"), 120), "file": words(row.get("file"), 200), "size": row["size"], "stamp": row["stamp"], "topic": words(row.get("topic"), 60),
                             "have": (row["kind"], row["size"], words(row.get("name"), 120)) in have})
        return rows

    def copy(self, key, row):
        if key not in self.saved["peers"] or not isinstance(row, dict):
            raise ValueError("That kit is not linked any more.")
        job = self.adding.begin({"kind": row.get("kind"), "name": row.get("file"), "size": row.get("size"), "stamp": row.get("stamp"), "title": row.get("name"), "topic": row.get("topic")})
        with self.lock:
            if job["id"] not in self.copies:
                self.copies[job["id"]] = key
                Thread(target=self.fetch, args=(key, dict(row), job), daemon=True).start()
        return job

    def fetch(self, key, row, job):
        """Brings a file over in pieces, and goes on where it stopped when the other kit is back."""
        quiet = time.time()
        try:
            while job["state"] == "uploading":
                try:
                    address, parts, at = self.saved["peers"][key]["address"], [], job["got"]
                    while sum(map(len, parts)) < kit_add.PIECE and at < row["size"]:
                        data = self.ask(address, {"what": "file", "kind": row["kind"], "id": row["id"], "size": row["size"], "stamp": row["stamp"], "at": at}, raw=True, seconds=60)
                        if data[:1] != b"1" or len(data) < 2:
                            self.adding.fail(job["id"], "The other kit does not have this file any more, or it changed.")
                            return
                        parts.append(data[1:])
                        at += len(data) - 1
                    job = self.adding.piece(job["id"], job["got"], b"".join(parts))
                    quiet = time.time()
                except LookupError:
                    return                                      # Cancelled, or the kits are not linked any more
                except ValueError as error:                     # No room
                    self.adding.fail(job["id"], str(error))
                    return
                except (OSError, InvalidTag, urllib.error.URLError):
                    if time.time() - quiet > 6 * 3600:
                        self.adding.fail(job["id"], "The other kit was out of reach for six hours. Copy it again when it is back.")
                        return
                    time.sleep(10)
                    job = next((j for j in self.adding.view()["jobs"] if j["id"] == job["id"]), {"state": "gone"})
        except Exception:
            log.exception("Copying from a linked kit")
        finally:
            with self.lock:
                self.copies.pop(job.get("id"), None)

    # Finding each other -----------------------------------------------------------------------------------
    def places_to_call(self):
        state, found = self.network.state(), []
        for net in state["networks"]:
            if net.get("kits") and not net["waits"]:
                found += [str(ipaddress.ip_network(s).broadcast_address) for s in net["subnets"] if ipaddress.ip_network(s).version == 4 and ipaddress.ip_network(s).num_addresses > 2]
        return found + ([HOTSPOT.rsplit(".", 1)[0] + ".255"] if state["hotspot"] else [])

    def call(self, line):
        for address in self.places_to_call():
            try:
                line.sendto(HELLO + self.seal().pack({"from": self.saved["id"], "run": self.run_id.hex()}, b"hello"), (address, PORT))
            except OSError:
                pass

    def hear(self, line):
        for _ in range(50):
            try:
                data, (address, _) = line.recvfrom(2048)
            except OSError:
                return
            if not data.startswith(HELLO):
                continue
            try:
                said = self.seal().unpack(data[len(HELLO):], b"hello")
            except (InvalidTag, ValueError, zlib.error):
                self.strangers[address] = time.time()
                continue
            if said.get("from") == self.saved["id"] and said.get("run") != self.run_id.hex():      # A copy of this kit, for example from a backup
                with self.lock:
                    self.saved.update(id=secrets.token_hex(6), store=secrets.token_hex(6))
                    self.save()
            self.meet(address, said)

    def tick(self, line, now):
        self.learn()
        self.hear(line)
        if now - self.called >= 15:
            self.called = now
            self.call(line)
            if self.saved["self"]:
                fix = kit_fix()
                if fix:
                    self.place("kit:" + self.saved["id"], self.name(), KITS, float(fix["lat"]), float(fix["lon"]), None, None, time.time())
        with self.lock:
            self.heard = {a: at for a, at in self.heard.items() if time.time() - at < 600}
            self.strangers = {a: at for a, at in self.strangers.items() if time.time() - at < 600}
            everyone = {*self.heard, *self.saved["addresses"], *(p["address"] for p in self.saved["peers"].values())}
            good = {p["address"] for k, p in self.saved["peers"].items() if time.time() - self.live.get(k, {}).get("at", 0) < 45}
            for address in everyone:
                if address not in self.busy and now - self.visited.get(address, -999) >= TURN[address not in good and address not in self.heard]:
                    self.visited[address] = now
                    self.busy.add(address)
                    self.workers.submit(self.visit, address)

    called, visited = -999, {}

    def run(self):
        line = None
        while True:
            try:
                if self.on() and not self.server:
                    self.server, self.visited = self.listen(), {}
                    line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    line.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    line.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    line.bind((BIND, PORT))
                    line.setblocking(False)
                elif not self.on() and self.server:
                    self.server.shutdown()
                    self.server.server_close()
                    line.close()
                    self.server, self.heard, self.live, self.strangers = None, {}, {}, {}
                if self.on():
                    self.tick(line, time.monotonic())
                self.nodes()
            except Exception:
                log.exception("Linked kits")
                time.sleep(10)
            time.sleep(1)

    def nodes(self):
        """The OpenMANET node, once a minute, or more often while someone looks."""
        if time.time() - self.manet.at < (20 if self.manet.found and time.time() - self.seen_at < 60 else 60):
            return
        self.manet.look(self.saved["node"])
        if self.saved["nodes"] and self.manet.found:
            for node in self.manet.found["nodes"]:
                if node["place"] and node["mac"]:
                    self.place("manet:" + node["mac"], node["name"], KITS, *node["place"], node["alt"], None, time.time())

    seen_at = 0

    # The admin's choices ----------------------------------------------------------------------------------
    def change(self, data, radio_channels):
        action, saved = data.get("action"), self.saved
        if action in ("create", "join"):
            if self.on():
                raise ValueError("This kit is linked already. Unlink it first.")
            code = tidy_code(data.get("code")) if action == "join" else "".join(secrets.choice(LETTERS) for _ in range(28))
            with self.lock:
                saved.update(code=code, name=words(data.get("name"), 30), peers={}, addresses=[], store=secrets.token_hex(6))
                self.save()
        elif action == "leave":
            with self.lock:
                saved.update(code="", peers={}, addresses=[], share=[])
                self.save()
                self.copies.clear()
        elif action == "name":
            saved["name"] = words(data.get("name"), 30)
            self.save()
        elif action == "set":
            if data.get("what") not in ("places", "files", "self", "nodes"):
                raise ValueError("Unknown choice.")
            saved[data["what"]] = data.get("on") is True
            self.save()
            if data["what"] == "self" and not saved["self"]:
                self.gone("kit:" + saved["id"])
            if data["what"] == "nodes" and not saved["nodes"]:
                self.gone("manet:%")
        elif action == "share":
            conv = data.get("conv")
            if conv not in radio_channels and conv not in saved["share"]:
                raise ValueError("That channel is not on a connected radio.")
            saved["share"] = [c for c in saved["share"] if c != conv] + ([conv] if data.get("on") is True else [])
            self.save()
        elif action == "network":
            self.network.link(str(data.get("id"))[:40], data.get("on") is True)
        elif action == "address":
            address = str(data.get("address") or "").strip()
            try:
                address = str(ipaddress.ip_address(address))
            except ValueError:
                raise ValueError("Enter the other kit’s address, for example 10.41.88.231.") from None
            if data.get("on") is not False and len(saved["addresses"]) >= 20:
                raise ValueError("Twenty addresses are the most the kit keeps.")
            saved["addresses"] = [a for a in saved["addresses"] if a != address] + ([address] if data.get("on") is not False else [])
            self.visited.pop(address, None)
            self.save()
        elif action == "forget":
            with self.lock:
                peer = saved["peers"].pop(str(data.get("id")), None)
                if peer:
                    self.live.pop(peer["id"], None)
                    self.heard.pop(peer["address"], None)
                    saved["addresses"] = [a for a in saved["addresses"] if a != peer["address"]]
                self.save()
        elif action == "node":
            address = str(data.get("address") or "").strip()
            if address and not re.fullmatch(r"[A-Za-z0-9.-]{1,80}", address):
                raise ValueError("Enter only the node’s address, for example 10.41.88.1.")
            saved["node"] = address
            self.save()
            self.manet.look(address)
            if address and not self.manet.found:
                raise ValueError("No OpenMANET node answers there.")
        else:
            raise ValueError("Unknown action.")

    def gone(self, node):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM positions WHERE node LIKE ?", (node,))

    def around(self):
        """For everyone: the linked kits whose pages can be opened from here."""
        return [{"name": p["name"], "url": f"http://{p['address']}/" if self.live.get(k, {}).get("serves") else None, "last": self.live.get(k, {}).get("at") or p["last"], "here": time.time() - self.live.get(k, {}).get("at", 0) < 45} for k, p in self.saved["peers"].items()]

    def summary(self, radio_channels):
        self.seen_at, saved = time.time(), self.saved
        known = {p["address"] for p in saved["peers"].values()}
        return {"on": self.on(), "name": self.name(), "places": saved["places"], "files": saved["files"], "self": saved["self"], "nodes": saved["nodes"], "now": time.time(),
                "kits": [{**row, "id": k, "address": p["address"], **{w: self.live.get(k, {}).get(w) for w in ("files", "both", "clock")}} for (k, p), row in zip(saved["peers"].items(), self.around())],
                "waiting": [a for a in saved["addresses"] if a not in known], "strangers": sum(a not in known for a in self.strangers),
                "channels": [{"conv": c["conv"], "name": c["name"], "public": c["public"], "on": c["conv"] in saved["share"]} for c in radio_channels] + [{"conv": c, "name": c[4:], "public": c.startswith("pub:"), "on": True, "away": True} for c in saved["share"] if c not in [r["conv"] for r in radio_channels]],
                "networks": [{"id": n["id"], "name": n["name"], "address": n["address"], "on": bool(n.get("kits")), "waits": n["waits"], "mode": n["mode"]} for n in self.network.state()["networks"]], "hotspot": self.network.state()["hotspot"],
                "node": saved["node"], "manet": self.manet.found, "manet_said": self.manet.said}
