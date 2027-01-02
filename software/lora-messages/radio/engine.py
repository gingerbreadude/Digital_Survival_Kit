"""The one receiver: what it does, for whom, and how it changes from one thing to the next.

idle -> starting -> listening      a station that people chose
        seeking                    stepping through saved stations until one has a signal (then it is listening)
        scanning                   a picture of a wide band
        watching                   quietly on the weather station, waiting for alerts; gives way to everything else

Sound runs from rtl_fm through FFmpeg into one MP3 encoder that keeps running while stations change, so nobody's player has
to reconnect. Anything slow runs in the background and can be ended at any moment."""
from collections import deque
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time

from dongle import Dongle
from receiver_config import MAX_HZ, MIN_HZ, RATE, native_rate, number, radio_command, settings
from recordings import FRAME, Recording, Recordings, label
from spectrum import clearness, LoraTap, Sweeper, Tap, end, strength, trouble
from store import read_json, write_json
from weather import CHANNELS, Decoder, Weather

log = logging.getLogger("kit-radio")
LISTENERS = 32
GROUP = 4 * FRAME                       # About a seventh of a second of sound
SILENCE = bytes(RATE // 4 * 2)
PATIENCE = .6                           # Seconds without sound before silence goes in. Sound comes in bursts, so less than this chops it up
LIVE = ("starting", "listening", "seeking")      # People may be hearing this
VOICE = 180                             # Longest recording of an alert's voice message, in seconds
REST = 60                               # Seconds the weather watch leaves the receiver alone after someone stopped it, or LoRa used it


class Stopped(Exception):
    pass


class Engine:
    def __init__(self, root):
        self.root = Path(root)
        self.turn, self.lock = threading.RLock(), threading.RLock()      # turn: changing what the receiver does. lock: short looks at the state
        self.halt = threading.Event()
        self.status, self.error, self.notice, self.config, self.squelch = "idle", "", "", None, None
        self.radio = self.resampler = self.encoder = None
        self.sound, self.clients, self.recent = queue.Queue(maxsize=200), set(), deque(maxlen=6)
        self.recording = self.voice = None
        self.job = self.sweep = self.found = None
        self.tap, self.lora_tap, self.dongle = Tap(self.root / "data" / "radio-iq.sock"), LoraTap(), Dongle()
        self.recordings, self.weather = Recordings(self.root / "recordings"), Weather(self.root / "data")
        self.decoder, self.rest = None, 0
        self.last = self.root / "data" / "last_receiver.json"
        try:
            self.config = settings(read_json(self.last, None) or {"frequency": 162_475_000})
        except (OSError, ValueError):
            pass
        program = self.root / "bin" / "rtl_fm_waterfall"
        self.program = str(program) if program.is_file() else "rtl_fm"

    # What is going on -------------------------------------------------------
    def snapshot(self):
        with self.lock:
            recording, job = self.recording, self.job
            return {"status": self.status, "error": self.error, "settings": self.config, "recording": recording and recording.name, "recording_seconds": round(recording.seconds, 1) if recording else 0,
                    "record_notice": self.notice, "squelch": self.squelch, "signal": self.tap.signal() if self.status in ("listening", "watching") else None, "lora": self.dongle.lora(), "listeners": len(self.clients),
                    "scanner": job.summary() if isinstance(job, Seeker) else None, "sweep": {"part": job.part, "what": job.what} if isinstance(job, Job) and job.what in ("band", "weather") else None,
                    "swept": self.sweep and self.sweep["at"], "found": self.found,
                    "weather": {**{k: self.weather.choices[k] for k in ("watch", "frequency")}, "hearing": self.decoder is not None, "last": max([a["id"] for a in self.weather.alerts], default=0), "voice": bool(self.voice)}}

    # Sound --------------------------------------------------------------------
    def open_sound(self):
        if self.encoder and self.encoder.poll() is None:
            return
        self.close_sound()
        try:
            encoder = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0", "-fflags", "nobuffer", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "64k", "-reservoir", "0",
                                        "-write_xing", "0", "-id3v2_version", "0", "-flush_packets", "1", "-f", "mp3", "pipe:1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            raise ValueError("FFmpeg is missing from the kit.") from None
        self.encoder = encoder
        for work in (self.pump, self.share):
            threading.Thread(target=work, args=(encoder,), daemon=True).start()

    def close_sound(self):
        encoder, self.encoder = self.encoder, None
        if encoder:
            try:
                encoder.stdin.close()
            except OSError:
                pass
            end(encoder)
        with self.lock:
            for client in self.clients:
                self.dismiss(client)
            self.clients.clear()
            self.recent.clear()
        self.drain()

    def drain(self):
        while True:
            try:
                self.sound.get_nowait()
            except queue.Empty:
                return

    def pump(self, encoder):
        """Sound into the encoder. Silence while there is none, so that players stay connected between stations."""
        quiet = False
        while self.encoder is encoder:
            try:
                chunk = self.sound.get(timeout=len(SILENCE) / 2 / RATE if quiet else PATIENCE)
                quiet = False
            except queue.Empty:
                chunk = SILENCE if quiet else bytes(round(PATIENCE * RATE) * 2)       # As long as the wait was
                quiet = True
            decoder = self.decoder
            if decoder:
                try:
                    decoder.feed(chunk)
                except Exception:
                    log.exception("Weather decoder")
                    self.decoder = None
            try:
                encoder.stdin.write(chunk)
                encoder.stdin.flush()
            except (OSError, ValueError):
                return

    def share(self, encoder):
        """Finished MP3 frames to every listener and recording. Always whole frames, so any of them can be the first."""
        while True:
            frames = encoder.stdout.read(GROUP)
            if len(frames) < GROUP:
                return
            with self.lock:
                if self.encoder is not encoder:
                    return
                self.recent.append(frames)
                for client in list(self.clients):
                    try:
                        client.put_nowait(frames)
                    except queue.Full:                       # Too slow for live sound: that player reconnects
                        self.dismiss(client)
                        self.clients.discard(client)
                if self.recording and not self.recording.add(frames):
                    self.notice = self.recording.notice
                    self.finish()
                if self.voice and not self.voice[0].add(frames):
                    self.end_voice()

    @staticmethod
    def dismiss(client):
        while True:
            try:
                client.get_nowait()
            except queue.Empty:
                break
        client.put_nowait(None)

    def listen(self):
        with self.lock:
            if self.status not in LIVE or not self.encoder:
                return None
            if len(self.clients) >= LISTENERS:
                raise OverflowError
            client = queue.Queue(maxsize=70)
            for frames in self.recent:
                client.put_nowait(frames)
            self.clients.add(client)
        return self.stream(client)

    def stream(self, client):
        try:
            while True:
                try:
                    frames = client.get(timeout=12)
                except queue.Empty:
                    return
                if frames is None:
                    return
                yield frames
        finally:
            with self.lock:
                self.clients.discard(client)

    # The receiving program ------------------------------------------------------
    def quiet_radio(self):
        """End the receiving program. The dongle stays ours until dongle.give()."""
        with self.lock:
            radio, resampler, self.radio, self.resampler, self.squelch = self.radio, self.resampler, None, None, None
        end(radio)
        end(resampler)
        self.tap.stop()
        self.decoder = None

    def receive(self, config):
        """Start receiving, and return once there is sound."""
        config_rate = str(native_rate(config))
        self.quiet_radio()
        self.drain()
        self.tap.start()
        self.tap.aim(config)
        said, heard = deque(maxlen=12), threading.Event()
        try:
            radio = subprocess.Popen(radio_command(config, self.program), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, "SURVIVAL_IQ_SOCKET": str(self.tap.path)})
        except OSError:
            self.tap.stop()
            raise ValueError("The receiving program is missing from the kit.") from None
        try:
            resampler = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0", "-fflags", "nobuffer", "-f", "s16le", "-ar", config_rate, "-ac", "1", "-i", "pipe:0", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-flush_packets", "1", "pipe:1"],
                                         stdin=radio.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            end(radio)
            self.tap.stop()
            raise ValueError("FFmpeg is missing from the kit.") from None
        radio.stdout.close()
        with self.lock:
            self.radio, self.resampler = radio, resampler
        self.decoder = Decoder(self.alert, self.alert_over) if config["frequency"] in CHANNELS and config["mode"] == "fm" else None
        threading.Thread(target=self.notes, args=(radio, said), daemon=True).start()
        threading.Thread(target=self.carry, args=(radio, resampler, said, heard), daemon=True).start()
        until = time.monotonic() + 6
        while not heard.wait(.05):
            if self.halt.is_set():
                self.quiet_radio()
                raise Stopped
            if radio.poll() is not None or resampler.poll() is not None or time.monotonic() > until:
                time.sleep(.1)
                self.quiet_radio()
                raise ValueError(trouble(" ".join(said)))

    def notes(self, radio, said):
        for line in radio.stderr:
            text = line.decode("utf-8", "replace").strip()
            if text.startswith("SURVIVAL_SQUELCH "):
                try:
                    power, threshold, closed = map(int, text.split()[1:])
                except ValueError:
                    continue
                with self.lock:
                    if self.radio is radio:
                        self.squelch = {"power": power, "threshold": threshold, "closed": bool(closed)}
            else:
                said.append(text)

    def carry(self, radio, resampler, said, heard):
        odd = b""
        while True:
            chunk = resampler.stdout.read1(8192)
            if not chunk:
                break
            chunk = odd + chunk
            odd = chunk[len(chunk) // 2 * 2:]
            heard.set()
            if self.resampler is not resampler:
                break
            try:
                self.sound.put(chunk[:len(chunk) // 2 * 2], timeout=2)
            except queue.Full:
                pass
        if self.resampler is resampler and heard.is_set():      # It ended by itself
            with self.turn:
                if self.resampler is resampler:
                    end(radio)
                    self.to_idle()
                    self.error = trouble(" ".join(said)) if said else "The receiver stopped by itself. Is it still plugged in?"
                    self.rest = time.monotonic() + REST

    def to_idle(self):
        """Put everything down. Call with the turn."""
        job, self.job = self.job, None
        if job:
            job.over = True
        self.quiet_radio()
        self.finish()
        self.end_voice()
        self.close_sound()
        self.dongle.give()
        with self.lock:
            self.status = "idle"

    # What people ask for ------------------------------------------------------------
    def stop(self, rest=True):
        """At once, whatever is going on: everything slow looks at halt."""
        self.halt.set()
        with self.turn:
            self.halt.clear()
            self.to_idle()
            with self.lock:
                self.error = ""
            if rest:
                self.rest = time.monotonic() + REST

    def start(self, config, status="listening", keep_job=False):
        with self.turn:
            if status == "listening" and self.status == "watching" and config == self.config:      # It is on this station already
                with self.lock:
                    self.status, self.error = status, ""
                write_json(self.last, config)
                return
            if not keep_job and self.job:
                self.job.over, self.job = True, None
            self.finish()
            self.end_voice()
            with self.lock:
                self.status, self.error, self.notice = "starting" if status == "listening" else status, "", ""
            try:
                self.quiet_radio()
                self.dongle.take()
                self.open_sound()
                with self.lock:
                    self.config = config
                self.receive(config)
            except Stopped:
                self.to_idle()
                return
            except Exception as error:
                self.to_idle()
                if isinstance(error, ValueError):
                    with self.lock:
                        self.error = str(error)
                raise
            with self.lock:
                self.status = status
            if status == "listening" and not keep_job:
                write_json(self.last, config)

    def record(self, name):
        with self.turn, self.lock:
            if self.status != "listening" or self.job:
                raise ValueError("Stay on a station before recording.")
            if self.recording:
                raise ValueError("A recording is running already.")
            self.recording = Recording(self.recordings.folder, self.config, name or label(self.config))
            self.recordings.busy.add(self.recording.name)
            self.notice = ""
            return self.recording.name

    def finish(self):
        with self.lock:
            recording, self.recording = self.recording, None
            if recording:
                recording.close()
                self.recordings.busy.discard(recording.name)

    def begin(self, job, status, sound):
        """Hand the receiver to something that runs in the background."""
        with self.turn:
            if self.recording:
                raise ValueError("Finish the recording first.")
            if self.job:
                self.job.over, self.job = True, None
            with self.lock:
                self.status, self.error, self.notice = status, "", ""
            try:
                self.end_voice()
                self.quiet_radio()
                self.dongle.take()
                if sound:
                    self.open_sound()
                else:
                    self.close_sound()
            except Exception:
                self.to_idle()
                raise
            self.job = job
            threading.Thread(target=job.run, daemon=True).start()

    def sweep_band(self, low, high):
        low, high = round(number(low, MIN_HZ, MAX_HZ, "The start")), round(number(high, MIN_HZ, MAX_HZ, "The end"))
        if not 10_000 <= high - low <= 200_000_000:
            raise ValueError("The end must be above the start, and at most 200 MHz away.")
        self.begin(Band(self, low, high), "scanning", False)

    def find_weather(self, then):
        self.found = None
        self.begin(Strongest(self, then), "scanning", False)

    def seek(self, stations, stay, floor):
        if not stations:
            raise ValueError("Choose at least one saved station to scan.")
        self.begin(Seeker(self, stations, stay, floor), "seeking", True)

    def stay(self):
        """Keep the station that the scanner stopped on."""
        with self.turn:
            if not isinstance(self.job, Seeker) or self.status != "listening":
                raise ValueError("The scanner is not on a station now.")
            self.job.over, self.job = True, None
            write_json(self.last, self.config)

    # Weather ------------------------------------------------------------------------
    def alert(self, line, test=False):
        alert = self.weather.add(line, self.config["frequency"], test)
        if not alert:
            return
        log.info("Weather alert: %s, %s", alert["name"], alert["where"])
        if alert["level"] == "test":
            return
        try:
            with self.lock:
                self.end_voice()
                voice = Recording(self.recordings.folder, self.config, f"{alert['name']}, {alert['where']}"[:80], VOICE, True)
                self.recordings.busy.add(voice.name)
                self.voice = voice, alert["id"]
        except (OSError, ValueError) as error:
            log.warning("Alert not recorded: %s", error)

    def alert_over(self):
        with self.lock:
            if self.voice and self.voice[0].seconds > 1:
                self.end_voice()

    def end_voice(self):
        with self.lock:
            found, self.voice = self.voice, None
            if not found:
                return
            voice, alert_id = found
            voice.close()
            self.recordings.busy.discard(voice.name)
            self.weather.recorded(alert_id, voice.name)
            self.recordings.tidy()

    def watch(self):
        """Runs for good: back to the weather station whenever nothing else wants the receiver."""
        while True:
            time.sleep(2)
            try:
                self.watch_step()
            except ValueError as error:                       # Not plugged in, or busy
                with self.lock:
                    self.error = str(error)
                self.rest = time.monotonic() + REST
            except Exception:
                log.exception("Weather watch")
                self.rest = time.monotonic() + REST

    def watch_step(self):
        wanted = self.weather.choices
        if self.status == "watching":
            if not wanted["watch"] or self.config["frequency"] != wanted["frequency"]:
                with self.turn:
                    if self.status == "watching":
                        self.to_idle()
            return
        if not wanted["watch"] or self.status != "idle":
            return
        if self.dongle.lora():                                # LoRa listening was first, or somebody chose it
            self.rest = time.monotonic() + REST
        if time.monotonic() < self.rest:
            return
        with self.turn:
            if self.status == "idle" and self.weather.choices["watch"] and not self.dongle.lora():
                self.start(settings({"frequency": self.weather.choices["frequency"]}), "watching")


class Job:
    """Something slow. over is set by whoever takes the receiver away from it; it never touches the receiver after that."""
    what, part = "", 0.0

    def __init__(self, engine):
        self.engine, self.over = engine, False

    def ended(self):
        return self.over or self.engine.halt.is_set()

    def run(self):
        engine, problem = self.engine, ""
        try:
            self.work()
        except Stopped:
            pass
        except ValueError as error:
            problem = str(error)
        except Exception:
            log.exception("The receiver's background work")
            problem = "Something went wrong with the receiver. Try again."
        with engine.turn:
            if engine.job is self:
                engine.to_idle()
                with engine.lock:
                    engine.error = problem
                if not problem:
                    self.after()

    def after(self):
        pass

    def sweeper(self):
        """Opens the dongle for looking around. Only while it is still ours."""
        engine = self.engine
        with engine.turn:
            if self.ended() or engine.job is not self:
                raise Stopped
            return Guarded(self, Sweeper(engine.config["ppm"] if engine.config else 0))


class Guarded:
    """A sweeper that is closed before anyone else gets the dongle."""
    def __init__(self, job, sweeper):
        self.job, self.sweeper = job, sweeper
        job.engine.radio = sweeper.process                    # quiet_radio() ends it like any other receiving program

    def look(self, center):
        return self.ask(self.sweeper.look, center)

    def samples(self, center, seconds):
        return self.ask(self.sweeper.samples, center, seconds)

    def ask(self, what, *how):
        if self.job.ended():
            raise Stopped
        try:
            return what(*how)
        except ValueError:
            if self.job.ended():
                raise Stopped from None
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sweeper.close()
        with self.job.engine.lock:
            if self.job.engine.radio is self.sweeper.process:
                self.job.engine.radio = None


class Band(Job):
    what, POINTS = "band", 1600

    def __init__(self, engine, low, high):
        super().__init__(engine)
        self.low, self.high = low, high

    def work(self):
        import numpy as np
        rate, step = Sweeper.RATE, 1_500_000
        steps = max(1, -(-(self.high - self.low) // step))
        size = max((self.high - self.low) / self.POINTS, rate / 2048)
        best = np.full(int((self.high - self.low) / size) + 1, 1e-12)
        with self.sweeper() as sweeper:
            for i in range(steps):
                center = self.low + step * (i + .5) + 7000
                power = sweeper.look(min(max(center, MIN_HZ), MAX_HZ))
                power[1022:1026] = np.median(power)             # The receiver's own spike in the middle
                at = (np.arange(len(power)) + .5) * rate / len(power) - rate / 2 + center
                use = (np.abs(at - center) <= step / 2 + rate / len(power)) & (at >= self.low) & (at <= self.high)
                np.maximum.at(best, ((at[use] - self.low) / size).astype(int), power[use])
                self.part = (i + 1) / steps
        db, seen = 10 * np.log10(best), best > 1e-12
        points = [[round(self.low + (i + .5) * size), round(float(db[i]), 1)] for i in np.flatnonzero(seen)]
        self.engine.sweep = {"at": time.time(), "low": self.low, "high": self.high, "points": points, "peaks": self.peaks(points)}

    @staticmethod
    def peaks(points):
        """The strongest signals, each once."""
        levels = sorted(p[1] for p in points)
        if not levels:
            return []
        floor, found = levels[len(levels) // 2], []
        for hz, db in sorted(points, key=lambda p: -p[1]):
            if db < floor + 8 or len(found) >= 12:
                break
            if all(abs(hz - f) > (120_000 if 87.5e6 < hz < 108.5e6 else 20_000) for f, _ in found):
                found.append((hz, round(db - floor, 1)))
        return sorted(([hz, above] for hz, above in found), key=lambda p: -p[1])


class Strongest(Job):
    """Which weather station comes in best."""
    what, LOOKS, HEARD, GOOD = "weather", 12, 1, 6

    def __init__(self, engine, then):
        super().__init__(engine)
        self.then, self.best = then, None

    def work(self):
        levels, heard = {hz: [] for hz in CHANNELS}, []
        with self.sweeper() as sweeper:
            # Worked out afterwards: in the meantime, samples from the frequency before would pile up
            for i in range(self.LOOKS):
                center = 162_475_000 + (212_000, -212_000)[i % 2]
                heard.append((center, sweeper.samples(center, .25)))
                self.part = (i + 1) / self.LOOKS
        for center, raw in heard:
            if self.ended():
                raise Stopped
            for hz, db in zip(CHANNELS, clearness(raw, Sweeper.RATE, [hz - center for hz in CHANNELS])):
                levels[hz].append(db)
        # A weak station comes and goes, so its better half counts
        found = sorted(((round(sum(sorted(v)[len(v) // 2:]) / (len(v) - len(v) // 2), 1), hz) for hz, v in levels.items()), reverse=True)
        self.engine.found = {"at": time.time(), "weak": found[0][0] < self.GOOD, "stations": [{"frequency": hz, "signal": db} for db, hz in found]}
        if found[0][0] < self.HEARD:
            raise ValueError("No weather station comes in clearly enough here. Try another spot, or move the antenna.")
        self.best = found[0][1]

    def after(self):
        if self.then == "listen":
            self.engine.start(settings({"frequency": self.best}))


class Seeker(Job):
    what, QUIET = "stations", 3.0

    def __init__(self, engine, stations, stay, floor):
        super().__init__(engine)
        self.stations, self.longest, self.floor = stations, stay, floor
        self.now, self.skipping, self.rounds, self.skips = None, False, 0, {}

    def summary(self):
        return {"count": len(self.stations), "on": self.now and {"id": self.now["id"], "name": self.now["name"]}, "rounds": self.rounds}

    def groups(self):
        """Stations close together are looked at in one go."""
        out = []
        for s in sorted(self.stations, key=lambda s: s["settings"]["frequency"]):
            if out and s["settings"]["frequency"] - out[-1][0]["settings"]["frequency"] <= 1_200_000:
                out[-1].append(s)
            else:
                out.append([s])
        return out

    def center(self, group):
        """A middle that keeps every station of the group off the receiver's own spike."""
        places = [s["settings"]["frequency"] for s in group]
        middle, edge = (places[0] + places[-1]) / 2, lambda s: 100_000 if s["settings"]["mode"] == "wbfm" else 20_000
        for away in range(0, 300_000, 10_000):
            for center in (middle + away, middle - away):
                if all(abs(center - s["settings"]["frequency"]) > edge(s) for s in group):
                    return min(max(center, MIN_HZ), MAX_HZ)
        return middle

    def work(self):
        while True:
            hit = self.look_around()
            self.hold(hit)

    def look_around(self):
        groups = [(self.center(g), g) for g in self.groups()]
        with self.sweeper() as sweeper:
            while True:
                self.rounds += 1
                for center, group in groups:
                    power = sweeper.look(center)
                    now = time.monotonic()
                    for s in group:
                        level = strength(power, Sweeper.RATE, center, s["settings"])
                        if level is None or level < self.floor:
                            self.skips.pop(s["id"], None) if self.skips.get(s["id"], 0) < now else None
                            continue
                        if self.skips.get(s["id"], 0) >= now:
                            continue
                        again = strength(sweeper.look(center), Sweeper.RATE, center, s["settings"])
                        if again and again >= self.floor:
                            return s

    def hold(self, station):
        engine = self.engine
        with engine.turn:
            if self.ended() or engine.job is not self:
                raise Stopped
            self.now, self.skipping = station, False
            engine.start(station["settings"], keep_job=True)
        began = heard = time.monotonic()
        while not self.skipping:
            time.sleep(.2)
            if self.ended():
                raise Stopped
            level, now = engine.tap.signal(), time.monotonic()
            if level is not None and level >= self.floor - 3 or now - began < 2:
                heard = now
            if now - heard > self.QUIET or self.longest and now - began > self.longest:
                break
        # Not straight back to the one it just left because the time was up, or someone skipped it
        if self.skipping or self.longest and time.monotonic() - began > self.longest:
            self.skips[station["id"]] = time.monotonic() + (60 if self.skipping else 20)
        with engine.turn:
            if self.ended() or engine.job is not self:
                raise Stopped
            engine.quiet_radio()
            self.now = None
            with engine.lock:
                engine.status = "seeking"
