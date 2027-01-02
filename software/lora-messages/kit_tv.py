"""Survival Kit TV: live channels from an HDHomeRun tuner or an M3U list, converted so that phones and browsers can play them.

Everyone who watches the same channel shares one conversion. It stops soon after the last one leaves, which frees the tuner."""
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
from threading import RLock, Thread
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import Flask, Response, abort, jsonify, request
from waitress import serve

import kit_guard

STATE = Path(os.environ.get("KIT_TV_STATE", "/var/lib/kit-tv")) / "tv.json"
LIVE = Path(os.environ.get("KIT_TV_LIVE", "/run/kit-tv/live"))
SOCKET = os.environ.get("KIT_TV_SOCKET", "/run/kit-tv/http.sock")
FFMPEG, FFPROBE = os.environ.get("KIT_TV_FFMPEG", "ffmpeg"), os.environ.get("KIT_TV_FFPROBE", "ffprobe")
GONE = 30                                      # Seconds after which a silent viewer has left
SLOW = float(os.environ.get("KIT_TV_SLOW", 25))                                      # Longest wait for the first picture
LARGEST_LIST = 5_000_000
MOST_CHANNELS = 3000
PROTOCOLS = "http,https,tcp,tls,crypto,hls,udp,rtp"                                  # Never files on the kit
log = logging.getLogger("kit-tv")
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8192


def words(value, most):
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", str(value or "")).split())[:most]


def fetch(url, most, seconds=8):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "SurvivalKit-TV"}), timeout=seconds) as answer:
            data = answer.read(most + 1)
    except (OSError, ValueError, urllib.error.URLError) as error:
        raise ValueError("The kit could not reach that address. Check it, and that the device is on and on the same network.") from error
    if len(data) > most:
        raise ValueError("That list is too large.")
    return data


def web(url):
    """The address if it is a plain web address, with nothing odd in it."""
    url = str(url or "").strip()
    try:
        parts = urllib.parse.urlsplit(url)
        good = parts.scheme in ("http", "https") and parts.hostname and not re.search(r"[\s\x00-\x1f\"'<>\\]", url) and len(url) <= 2000 and (parts.port or 1)
    except ValueError:
        good = False
    if not good:
        raise ValueError("That is not a web address. It starts with http:// or https://.")
    return url


def not_the_kit(url):
    """A stream address must not lead back into the kit's own services, which trust requests from the kit itself."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    if host in ("localhost", "survival-kit", "survival-kit.local") or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
        return not (address.is_loopback or address.is_unspecified or address.is_link_local)
    except ValueError:
        return True


# Reading channel lists ------------------------------------------------------------------------------------
def tuner_channels(device, lineup):
    lineup = [r for r in lineup if isinstance(r, dict)] if isinstance(lineup, list) else []
    found, measures = [], any(r.get("SignalQuality") for r in lineup)
    for row in lineup:
        number, url, tags = words(row.get("GuideNumber"), 12), str(row.get("URL") or ""), str(row.get("Tags") or "").lower()
        if not number or not not_the_kit(url) or not re.fullmatch(r"https?://[^\s]{1,300}", url):
            continue
        why = "copy-protected" if row.get("DRM") or "drm" in tags else "sound in a format the kit cannot play" if row.get("AudioCodec") == "AC4" else ""
        found.append({"id": "h" + device.lower() + "-" + re.sub(r"[^0-9A-Za-z]", "_", number), "number": number, "name": words(row.get("GuideName"), 60) or number, "group": "", "hd": bool(row.get("HD")),
                      "first": bool(row.get("Favorite")) or "favorite" in tags, "url": url, "video": words(row.get("VideoCodec"), 12), "why": why, "quiet": measures and not row.get("SignalQuality")})      # quiet: the tuner measured no signal
    return found


def list_channels(source, text):
    """An M3U list. Keeps web, UDP and RTP addresses only."""
    if "#EXTINF" not in text[:200_000] and "#EXTM3U" not in text[:1000]:
        raise ValueError("That is not an M3U channel list.")
    if "#EXT-X-" in text and "tvg-" not in text and "group-title" not in text:
        raise ValueError("That is one video stream, not a list of channels.")
    found, about = [], None
    for line in text.replace("\r", "\n").split("\n"):
        line = line.strip()
        if line.startswith("#EXTINF"):
            tags = dict(re.findall(r'([A-Za-z0-9-]+)="([^"]*)"', line))
            tail = re.sub(r'[A-Za-z0-9-]+="[^"]*"', "", line)
            about = {"name": words(tail.partition(",")[2] or tags.get("tvg-name"), 60), "number": words(tags.get("tvg-chno") or tags.get("channel-number"), 12), "group": words(tags.get("group-title"), 40)}
        elif line and not line.startswith("#"):
            row, about = about or {"name": "", "number": "", "group": ""}, None
            if len(line) > 2000 or not re.match(r"(https?|udp|rtp)://", line, re.I) or not not_the_kit(line):
                continue
            if row["number"] and row["name"].startswith(row["number"] + " "):
                row["name"] = row["name"][len(row["number"]) + 1:]
            found.append({"id": f"m{source}-{len(found) + 1}", "hd": False, "first": False, "url": line, "video": "", "why": "", **row, "name": row["name"] or f"Channel {len(found) + 1}"})
            if len(found) >= MOST_CHANNELS:
                break
    if not found:
        raise ValueError("The kit found no channels in that list that it can play. It needs http, https, udp, or rtp addresses.")
    return found


# One running conversion ------------------------------------------------------------------------------------
def recipe(channel, tall, look):
    """The ffmpeg command. look: what ffprobe said, or None for a broadcast channel."""
    video = next((s for s in (look or {}).get("streams", []) if s.get("codec_type") == "video"), {})
    sound = next((s for s in (look or {}).get("streams", []) if s.get("codec_type") == "audio"), {})
    as_is = (video.get("codec_name") == "h264" and video.get("pix_fmt") == "yuv420p" and video.get("field_order", "progressive") in ("progressive", "unknown") and 0 < (video.get("height") or 0) <= 1080)
    command = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "warning", "-y", "-protocol_whitelist", PROTOCOLS, "-analyzeduration", "3M", "-probesize", "5M", "-fflags", "+genpts+discardcorrupt"]
    if channel["url"].lower().startswith("http"):
        command += ["-rw_timeout", "15000000"]
    command += ["-i", channel["url"], "-map", "0:v:0?", "-map", "0:a:0?", "-sn", "-dn", "-map_metadata", "-1"]
    if as_is:
        command += ["-c:v", "copy"]
    else:
        command += ["-vf", f"yadif=deint=interlaced,scale=-2:min({tall}\\,ih),setsar=1", "-c:v", "libx264", "-preset", "superfast", "-tune", "zerolatency", "-crf", "24",
                    "-maxrate", "4M" if tall > 480 else "2M", "-bufsize", "8M" if tall > 480 else "4M", "-pix_fmt", "yuv420p", "-force_key_frames", "expr:gte(t,n_forced*2)"]
    command += ["-c:a", "copy", "-bsf:a", "aac_adtstoasc"] if as_is and sound.get("codec_name") == "aac" and sound.get("profile") == "LC" else ["-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "128k", "-af", "aresample=async=1000"]
    return command + ["-f", "hls", "-hls_time", "2", "-hls_list_size", "10", "-hls_delete_threshold", "3", "-hls_flags", "delete_segments+temp_file+independent_segments", "-hls_segment_type", "fmp4",
                      "-hls_fmp4_init_filename", "init.mp4", "-hls_segment_filename", "s%d.m4s", "i.m3u8"], as_is


class Stream:
    def __init__(self, tv, channel, tall):
        self.tv, self.channel, self.tall = tv, channel, tall
        self.id, self.viewers, self.said, self.state = secrets.token_hex(12), {}, "", "starting"
        self.work, self.ended, self.at, self.copies = None, False, time.time(), False
        self.folder = LIVE / self.id
        self.folder.mkdir(parents=True)
        Thread(target=self.run, daemon=True).start()

    def start(self, command, **more):
        with self.tv.lock:
            if self.ended:
                return None
            self.work = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True, **more)
            return self.work

    def look(self):
        """What a stream from a list holds. Broadcast channels say it themselves, and asking would tune twice."""
        if self.channel["video"].upper().startswith("MPEG"):
            return None
        work = self.start([FFPROBE, "-v", "error", "-protocol_whitelist", PROTOCOLS, "-analyzeduration", "3M", "-probesize", "5M", "-show_streams", "-of", "json", self.channel["url"]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if not work:
            return None
        try:
            return json.loads(work.communicate(timeout=SLOW)[0])
        except (ValueError, subprocess.TimeoutExpired):
            self.kill(work)
            return None

    @staticmethod
    def kill(work):
        if work and work.poll() is None:
            work.terminate()
            try:
                work.wait(4)
            except subprocess.TimeoutExpired:
                work.kill()
                work.wait(4)

    def run(self):
        try:
            tries = 0
            while not self.ended:
                began = time.time()
                command, self.copies = recipe(self.channel, self.tall, self.look())
                with open(self.folder / "log.txt", "wb") as out:
                    work = self.start(command, stdout=subprocess.DEVNULL, stderr=out, cwd=self.folder)
                    if not work:
                        break
                    last = 0
                    while work.poll() is None and not self.ended:
                        time.sleep(.25)
                        try:
                            last = (self.folder / "i.m3u8").stat().st_mtime
                        except OSError:
                            pass
                        if last > began and self.state == "starting":
                            self.state, self.said = "on", ""
                        if time.time() - max(began, last) > SLOW:                # Nothing new for too long
                            self.kill(work)
                if self.ended:
                    break
                error = (self.folder / "log.txt").read_text("utf-8", "replace")[-3000:]
                log.info("%s stopped: %s", self.channel["id"], self.tv.hide(error.strip().splitlines()[-1] if error.strip() else "no message")[:200])
                tries = tries + 1 if time.time() - began < 60 else 1
                if self.state == "starting" or tries > 3:                        # It never worked, or keeps breaking
                    self.fail(self.tv.reason(self.channel, error))
                    break
                self.state, self.said = "starting", "The signal stopped. Trying again…"
                for path in self.folder.glob("*.m*"):
                    path.unlink(missing_ok=True)
                self.id_changes()
        except Exception:
            log.exception("Stream")
            self.fail("The kit could not play this channel.")

    def id_changes(self):
        """A restarted stream counts its pieces from the start, so players must load it as a new one."""
        with self.tv.lock:
            new = secrets.token_hex(12)
            self.folder.rename(LIVE / new)
            self.id, self.folder = new, LIVE / new

    def fail(self, said):
        self.state, self.said, self.at = "failed", said, time.time()
        self.clear()

    def clear(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def stop(self):
        with self.tv.lock:
            self.ended = True
            work = self.work
        self.kill(work)
        self.clear()


class Refused(Exception):
    pass


class TV:
    def __init__(self):
        self.lock, self.streams = RLock(), {}
        try:
            self.saved = json.loads(STATE.read_text())
        except (OSError, ValueError):
            self.saved = {}
        self.saved = {"most": 1, "sources": [], "hidden": [], **self.saved}
        shutil.rmtree(LIVE, ignore_errors=True)
        LIVE.mkdir(parents=True, exist_ok=True)

    def save(self):
        draft = STATE.with_suffix(".new")
        with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:       # Addresses of lists can hold passwords
            json.dump(self.saved, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        draft.replace(STATE)

    def hide(self, text):
        return re.sub(r"(?i)\b(https?|udp|rtp)://\S+", "(address)", text)

    def channels(self):
        return [c for s in self.saved["sources"] for c in s["channels"]]

    # Watching -------------------------------------------------------------------------------------------
    def view(self):
        hidden = set(self.saved["hidden"])
        with self.lock:
            playing = [{"channel": s.channel["id"], "name": (s.channel["number"] + " " + s.channel["name"]).strip(), "viewers": len(s.viewers)} for s in self.streams.values() if s.state != "failed"]
        return {"channels": [{**{k: c[k] for k in ("id", "number", "name", "group", "hd", "first", "why")}, "quiet": bool(c.get("quiet"))} for c in self.channels() if c["id"] not in hidden], "playing": playing, "most": self.saved["most"], "set_up": bool(self.saved["sources"])}

    def watch(self, viewer, key, first=False):
        """first: this viewer has the override, so a channel that only others watch makes room."""
        with self.lock:
            channel = next((c for c in self.channels() if c["id"] == key and key not in self.saved["hidden"]), None)
            if not channel:
                raise Refused("That channel is not available any more. Reload this page.")
            if channel["why"]:
                raise Refused("The kit cannot show this channel: it is " + channel["why"] + "." if channel["why"].startswith("copy") else "The kit cannot show this channel: it has " + channel["why"] + ".")
            stream = self.streams.get(key)
            if not stream or stream.state == "failed":
                running = [s for k, s in self.streams.items() if s.state != "failed" and k != key]
                others = [s for s in running if set(s.viewers) - {viewer}]
                if first:
                    for stream in others[:max(0, len(others) - self.saved["most"] + 1)]:
                        stream.viewers.clear()
                elif len(others) >= self.saved["most"]:
                    on = " and ".join(f"{(s.channel['number'] + ' ' + s.channel['name']).strip()}" for s in others)
                    raise Refused(f"The kit is already showing {on} to someone else, and it can show {'one channel' if self.saved['most'] == 1 else 'two channels'} at a time. You can watch along, or try again later.")
            leaving = [s for k, s in self.streams.items() if k != key and viewer in s.viewers]
            for old in leaving:
                old.viewers.pop(viewer, None)
            ending = [self.streams.pop(k) for k, s in list(self.streams.items()) if k != key and not s.viewers]
        for old in ending:                                          # Frees the tuner before the next channel needs it
            old.stop()
        with self.lock:
            stream = self.streams.get(key)
            if stream and stream.state == "failed":
                self.streams.pop(key)
                stream = None
            if not stream:
                if sum(s.state != "failed" for s in self.streams.values()) >= self.saved["most"]:
                    raise Refused("Someone else just started another channel. Try again.")
                stream = self.streams[key] = Stream(self, channel, 720 if self.saved["most"] == 1 else 480)
            stream.viewers[viewer] = time.time()
        return self.here(viewer)

    def here(self, viewer):
        with self.lock:
            stream = next((s for s in self.streams.values() if viewer in s.viewers), None)
            if not stream:
                return {"state": "off"}
            stream.viewers[viewer] = time.time()
            return {"state": stream.state, "said": stream.said, "channel": stream.channel["id"], "viewers": len(stream.viewers), "stream": f"/tv/live/{stream.id}/i.m3u8" if stream.state == "on" else None}

    def leave(self, viewer):
        with self.lock:
            for stream in self.streams.values():
                stream.viewers.pop(viewer, None)
        self.tidy()

    def tidy(self):
        now = time.time()
        with self.lock:
            for stream in self.streams.values():
                for viewer in [v for v, at in stream.viewers.items() if now - at > GONE]:
                    del stream.viewers[viewer]
            ending = [self.streams.pop(k) for k, s in list(self.streams.items()) if not s.viewers]
        for stream in ending:
            stream.stop()

    def stop_all(self):
        with self.lock:
            ending, self.streams = list(self.streams.values()), {}
        for stream in ending:
            stream.stop()

    def reason(self, channel, error):
        base = channel["id"].startswith("h") and next((s["address"] for s in self.saved["sources"] if channel in s["channels"]), None)
        if base:
            try:
                tuners = json.loads(fetch(base + "/status.json", 100_000, 4))
                if tuners and all(t.get("VctNumber") or t.get("TargetIP") for t in tuners):
                    return "Every tuner in the HDHomeRun is in use by another device. Try again when one is free."
            except (ValueError, AttributeError):
                return "The HDHomeRun does not answer. Check that it is on and on the same network."
            return "No picture from this channel. The signal may be too weak: try another channel, or move the antenna."
        if re.search(r"\b(401|403)\b", error):
            return "The channel’s server refused the kit. The list may have expired, or it needs a sign-in."
        if re.search(r"\b404\b", error):
            return "This channel’s address no longer exists. Load the list again."
        return "No picture from this channel. It may be off the air, or the kit cannot reach it without internet."

    # Setting up -----------------------------------------------------------------------------------------
    def find(self, address="hdhomerun.local"):
        """An HDHomeRun and its channels."""
        address = re.sub(r"^https?://", "", str(address).strip()).strip("/") or "hdhomerun.local"
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,100}|\[[0-9a-fA-F:]{2,45}\]", address) or not not_the_kit("http://" + address):
            raise ValueError("Enter only the tuner’s address, for example 192.168.1.50.")
        try:
            about = json.loads(fetch(f"http://{address}/discover.json", 100_000, 5))
            device = str(about["DeviceID"])
            if not re.fullmatch(r"[0-9A-Fa-f]{8}", device):
                raise KeyError
        except (json.JSONDecodeError, KeyError, TypeError):
            raise ValueError("Something answers there, but it is not an HDHomeRun.") from None
        except ValueError:
            raise ValueError("The kit found no HDHomeRun there. Check that it is on and on the same network, or enter its address.") from None
        base = f"http://{address}" if address != "hdhomerun.local" else f"http://hdhr-{device.lower()}.local"
        try:
            lineup = json.loads(fetch(f"http://{address}/lineup.json", LARGEST_LIST))
        except json.JSONDecodeError:
            raise ValueError("The HDHomeRun sent a channel list that the kit cannot read.") from None
        if base != f"http://{address}":
            try:
                fetch(base + "/discover.json", 100_000, 4)
            except ValueError:
                base = f"http://{address}"
        channels = tuner_channels(device, lineup)
        if not channels:
            raise ValueError("The HDHomeRun has no channels yet. Open its own page, run a channel scan there, then try again.")
        return {"id": "h" + device.lower(), "kind": "hdhr", "name": words(about.get("FriendlyName"), 60) or "HDHomeRun", "address": base, "tuners": int(about.get("TunerCount") or 0), "channels": channels, "at": time.time()}

    def put(self, source):
        with self.lock:
            old = [s["id"] for s in self.saved["sources"]]
            if source["id"] in old:
                self.saved["sources"][old.index(source["id"])] = source
            elif len(old) >= 10:
                raise ValueError("Ten sources are the most the kit keeps. Remove one first.")
            else:
                self.saved["sources"].append(source)
            self.save()

    def add_list(self, name, url="", data=None, key=None):
        if data is None:
            data = fetch(web(url), LARGEST_LIST, 20)
        key = key or secrets.token_hex(3)
        self.put({"id": "m" + key, "kind": "m3u", "name": words(name, 60) or "Channel list", "address": url, "channels": list_channels(key, data.decode("utf-8", "replace")), "at": time.time()})

    def change(self, data):
        action, key = data.get("action"), str(data.get("id") or "")
        source = next((s for s in self.saved["sources"] if s["id"] == key), None)
        if action == "tuner":
            self.put(self.find(data.get("address") or "hdhomerun.local"))
        elif action == "list":
            if not not_the_kit(web(data.get("address"))):
                raise ValueError("That address is the kit itself.")
            self.add_list(data.get("name"), data["address"].strip())
        elif action in ("again", "remove") and not source:
            raise ValueError("That source is gone. Reload this page.")
        elif action == "again":
            if source["kind"] == "hdhr":
                self.put(self.find(source["address"]))
            elif source["address"]:
                self.add_list(source["name"], source["address"], key=key[1:])
            else:
                raise ValueError("This list came from a file. Add the new file, then remove the old list.")
        elif action == "remove":
            with self.lock:
                self.saved["sources"].remove(source)
                gone = {c["id"] for c in source["channels"]}
                self.saved["hidden"] = [h for h in self.saved["hidden"] if h not in gone]
                self.save()
                ending = [self.streams.pop(k) for k in list(self.streams) if k in gone]
            for stream in ending:
                stream.stop()
        elif action == "settings":
            if data.get("most") not in (1, 2) or isinstance(data.get("most"), bool):
                raise ValueError("Choose how many channels.")
            changed = self.saved["most"] != data["most"]
            self.saved["most"] = data["most"]
            self.save()
            if changed:
                self.stop_all()
        elif action == "hide":
            channel = str(data.get("channel"))
            if channel not in {c["id"] for c in self.channels()}:
                raise ValueError("That channel is gone. Reload this page.")
            with self.lock:
                self.saved["hidden"] = [h for h in self.saved["hidden"] if h != channel] + ([channel] if data.get("on") is False else [])
                self.save()
                stream = self.streams.pop(channel, None) if data.get("on") is False else None
            if stream:
                stream.stop()
        elif action == "stop":
            self.stop_all()
        else:
            raise ValueError("Unknown action.")

    def manage(self):
        hidden = set(self.saved["hidden"])
        return {**self.view(), "who": kit_guard.levels(True)["tv"] if level() == "held" else level(), "sources": [{"id": s["id"], "kind": s["kind"], "name": s["name"], "at": s["at"], "count": len(s["channels"]), "tuners": s.get("tuners"),
                 "address": urllib.parse.urlsplit(s["address"]).hostname or "", "file": not s["address"]} for s in self.saved["sources"]],
                "all": [{"id": c["id"], "number": c["number"], "name": c["name"], "group": c["group"], "on": c["id"] not in hidden, "why": c["why"]} for c in self.channels()]}

    def run(self):
        while True:
            try:
                self.tidy()
            except Exception:
                log.exception("TV")
            time.sleep(3)


# Pages ask here ---------------------------------------------------------------------------------------------
def level():
    """Who may watch. Chosen with the other controls, under Accounts & sign-ins."""
    old = tv.saved.get("who")
    if old:                                                   # A choice from before the kit kept them all in one place
        now = {"admins": "accounts"}.get(old, old)
        if not kit_guard.adopt("tv", now):
            return now
        tv.saved.pop("who", None)
        tv.save()
    return kit_guard.levels()["tv"]


def may_watch():
    """"all": any channel. "along": an admin's override is on, so only what is playing already. Empty: nothing."""
    now = level()
    if now == "everyone":
        return "all"
    found = kit_guard.who(request.headers.get("Cookie"), request.headers.get("X-Kit-Own") == "off")
    return "all" if "tv" in found["may"] else "along" if now == "held" and "tv" in found["normal"] else ""


def not_interrupting():
    """Another admin's setup would stop what an override is for."""
    if level() == "held" and may_watch() != "all":
        abort(403, "An admin is using TV for a critical service. You can change this when the override ends.")


@app.before_request
def gate():
    if request.path.startswith("/manager/") and request.headers.get("X-Kit-Tv-Admin") != "1":
        abort(403)
    if request.method == "POST" and request.headers.get("X-Kit-Mesh-Request") != "1":      # Other websites cannot add this
        abort(403, "Reload the page and try again.")


@app.after_request
def headers(response):
    response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    return response


for _code in (400, 403, 404, 413):
    app.register_error_handler(_code, lambda e: (jsonify(error=e.description), e.code))


def asked():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def viewer():
    key = asked().get("viewer")
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16,40}", key):
        abort(400, "Reload the page and try again.")
    if not may_watch():
        tv.leave(key)
        abort(403, "TV is off." if level() == "off" else "TV is kept for some accounts on this kit. Sign in with one that may watch.")
    return key


@app.get("/tv/api/view")
def view():
    if not may_watch():
        return jsonify(who=level(), closed=True, set_up=bool(tv.saved["sources"]), channels=[], playing=[], most=tv.saved["most"])
    return jsonify(tv.view())


@app.post("/tv/api/<what>")
def act(what):
    key = viewer()
    if what == "watch":
        try:
            channel, now = str(asked().get("channel"))[:60], may_watch()
            if now != "all" and channel not in [p["channel"] for p in tv.view()["playing"]]:
                raise Refused("An admin is using TV for a critical service, so nobody else can change the channel now. You can watch what is on.")
            return jsonify(tv.watch(key, channel, level() == "held" and now == "all"))
        except Refused as error:
            return jsonify(error=str(error)), 409
    if what == "here":
        return jsonify(tv.here(key))
    if what == "leave":
        tv.leave(key)
        return jsonify(ok=True)
    abort(404)


@app.get("/manager/tv/api/view")
def manage():
    return jsonify(tv.manage())


@app.post("/manager/tv/api/change")
def change():
    not_interrupting()
    try:
        tv.change(asked())
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


@app.post("/manager/tv/api/file")
def file():
    not_interrupting()
    request.max_content_length = LARGEST_LIST
    try:
        tv.add_list(urllib.parse.unquote(request.headers.get("X-Name", ""))[:80], data=request.get_data())
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


tv = TV()
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    logging.getLogger("waitress").setLevel(logging.ERROR)
    Thread(target=tv.run, daemon=True).start()

    def bye(*_):
        tv.stop_all()
        os._exit(0)
    signal.signal(signal.SIGTERM, bye)
    serve(app, unix_socket=SOCKET, unix_socket_perms="660", threads=8)
