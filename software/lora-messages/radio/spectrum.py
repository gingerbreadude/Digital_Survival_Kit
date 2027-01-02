"""What the antenna hears around a frequency: the live waterfall, how strong a station is, and wide sweeps."""
from collections import deque
import os
from pathlib import Path
import select
import socket
import stat
import struct
import subprocess
import sys
import threading
import time

import numpy as np

from receiver_config import native_rate

BINS = 2048


def spectrum(raw, size=2 * BINS):
    """Average power per bin, lowest frequency first, from the dongle's unsigned 8-bit samples."""
    samples = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 127.5
    iq = samples[0::2] + 1j * samples[1::2]
    iq = iq[:len(iq) // size * size].reshape(-1, size)
    iq = iq - iq.mean(axis=1, keepdims=True)
    window = np.hanning(size).astype(np.float32)
    power = (np.abs(np.fft.fftshift(np.fft.fft(iq * window, axis=1), axes=1)) ** 2).mean(axis=0) / (127.5 * window.sum()) ** 2
    return power.reshape(BINS, -1).mean(axis=1)


HISS = 1.0          # What clearness() measures there without any station


def decibels(power):
    return 10 * np.log10(np.maximum(power, 1e-12))


def strength(power, rate, center, config):
    """How far a station stands out above the noise around it, in dB. About 0 when nothing is there."""
    width = min(native_rate(config), 150000 if config["mode"] == "wbfm" else 16000)
    shift = {"usb": 1500, "lsb": -1500}.get(config["mode"], 0)
    at = (np.arange(len(power)) + .5) * rate / len(power) - rate / 2 + center - config["frequency"] - shift
    inside = np.abs(at) <= max(width / 2 if config["mode"] not in ("usb", "lsb") else 1500, rate / len(power))
    around = ~inside & (np.abs(at + config["frequency"] + shift - center) > 4 * rate / len(power))      # Not the spike in the middle that every such receiver has
    if not inside.any() or around.sum() < 32:
        return None
    return round(float(10 * np.log10(max(power[inside].mean(), 1e-12) / max(float(np.median(power[around])), 1e-12))), 1)


def clearness(raw, rate, places):
    """How clearly FM voice stations come in, in dB, from the dongle's samples. `places` are their distances from the middle.
    An FM station silences the hiss above the voice. Interference does not, however strong it is. About 0 when nothing is there."""
    samples = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 127.5
    iq = samples[0::2] + 1j * samples[1::2]
    count = len(iq)
    half = round(8000 * count / rate)
    everything, out = np.fft.fft(iq - iq.mean()), []
    for away in places:
        middle = round(away * count / rate)
        part = everything[np.arange(middle - half, middle + half) % count]
        wave = np.fft.ifft(np.fft.ifftshift(part))          # This station alone, at 16,000 samples a second
        turn = np.angle(wave[1:] * np.conj(wave[:-1]))
        power = np.abs(np.fft.rfft((turn - turn.mean()) * np.hanning(len(turn)))) ** 2
        hiss = power[int(len(power) * .69):int(len(power) * .97)].mean() / len(turn)     # 5.5 to 7.8 kHz
        out.append(round(float(10 * np.log10(HISS / max(float(hiss), 1e-9))), 1))
    return out


class Tap:
    """Takes the samples that the receiving program hands out ten times a second, without ever holding it up."""
    def __init__(self, path):
        self.path, self.lock = Path(path), threading.RLock()
        self.rows, self.sequence = deque(maxlen=150), 0
        self.socket = self.thread = self.config = None
        self.level, self.level_at, self.smooth = None, 0, None

    def start(self):
        if self.socket:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            if not stat.S_ISSOCK(self.path.stat().st_mode):
                raise ValueError("Another file is in the way of the waterfall: " + self.path.name)
            self.path.unlink()
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.bind(str(self.path))
        os.chmod(self.path, 0o600)
        self.socket.settimeout(.5)
        self.thread = threading.Thread(target=self.run, args=(self.socket,), daemon=True)
        self.thread.start()

    def aim(self, config):
        """Another station: forget what was measured on the last one."""
        with self.lock:
            self.config, self.level, self.smooth = config, None, None
            self.rows.clear()

    def stop(self):
        link, self.socket = self.socket, None
        if link:
            link.close()
            self.thread.join(timeout=2)
            self.path.unlink(missing_ok=True)
        self.aim(None)

    def wanted(self):
        return True

    def run(self, link):
        while self.socket is link and self.wanted():
            try:
                packet = link.recv(9000)
            except TimeoutError:
                continue
            except OSError:
                break
            if len(packet) != 8200:
                continue
            rate, center = struct.unpack("<II", packet[:8])
            if 200_000 <= rate <= 3_200_000 and 500_000 <= center <= 1_800_000_000:
                self.add(rate, center, spectrum(packet[8:]))

    def add(self, rate, center, power):
        with self.lock:
            self.sequence += 1
            self.rows.append((self.sequence, rate, center, power))
            config = self.config
            if not config or abs(center - config["frequency"]) > rate / 2:      # Still the last station
                return
            same = self.smooth is not None and self.smooth[:2] == (rate, center)
            self.smooth = (rate, center, self.smooth[2] * .7 + power * .3 if same else power)
            self.level, self.level_at = strength(self.smooth[2], rate, center, config), time.monotonic()

    def signal(self):
        with self.lock:
            return self.level if self.level is not None and time.monotonic() - self.level_at < 2 else None

    def packed(self, after, span, bins):
        """Waterfall rows for one viewer: only the part and the detail on their screen, one byte per point, five rows a second."""
        with self.lock:
            after = after if after <= self.sequence else 0        # That viewer counted on another tap, or before a restart
            latest, rows = self.sequence, [row for row in self.rows if row[0] > after][-50:]
            config = self.config
        out = []
        for pair in (rows[i:i + 2] for i in range(0, len(rows) - 1, 2)):
            _, rate, center, power = pair[-1]
            if pair[0][1:3] == (rate, center):
                power = (pair[0][3] + power) / 2
            middle = config["frequency"] if config else center
            wide = min(span or rate, rate)
            low = min(max(middle - wide / 2, center - rate / 2), center + rate / 2 - wide)
            first = int((low - center + rate / 2) / rate * BINS)
            part = power[first:first + max(8, round(wide / rate * BINS))]
            edges = np.linspace(0, len(part), bins + 1)
            part = np.maximum.reduceat(part, np.minimum(edges[:-1].astype(int), len(part) - 1)) if bins < len(part) else part[np.minimum(edges[:-1].astype(int), len(part) - 1)]
            out.append(struct.pack("<II", round(low), round(wide)) + np.clip((decibels(part) + 127.5) * 2, 0, 255).astype(np.uint8).tobytes())
        if len(rows) % 2:
            latest = rows[-2][0] if len(rows) > 1 else after      # The odd one comes with the next
        return struct.pack("<IHH", latest, len(out), bins) + b"".join(out)


class LoraTap(Tap):
    """The same from the program that listens for LoRa, while it goes on listening. Only open while somebody looks."""
    ADDRESS, LINGER = "\0" + os.environ.get("KIT_IQ_SOCKET", "kit-iq"), 10

    def __init__(self):
        super().__init__("")
        self.gate, self.asked = threading.Lock(), 0

    def look(self):
        with self.gate:
            self.asked = time.monotonic()
            if self.socket:
                return
            link = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            try:
                link.bind(self.ADDRESS)
            except OSError:
                link.close()
                return
            link.settimeout(.5)
            with self.lock:
                self.rows.clear()
            self.socket = link
            threading.Thread(target=self.run, args=(link,), daemon=True).start()

    def wanted(self):
        return time.monotonic() - self.asked < self.LINGER

    def run(self, link):
        try:
            super().run(link)
        finally:
            with self.gate:
                self.socket = None
                link.close()


class Sweeper:
    """Looks at one band after another through sweep_receiver.py. Use as a context manager."""
    RATE, SETTLE, LOOK = 2_048_000, .06, .08

    def __init__(self, ppm=0):
        program = str(Path(__file__).with_name("sweep_receiver.py"))
        self.process = subprocess.Popen([sys.executable, "-B", program, str(self.RATE), str(ppm)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.said = deque(maxlen=12)
        self.reader = threading.Thread(target=self.notes, daemon=True)
        self.reader.start()
        try:
            self.read(4, 6)
        except ValueError as error:
            self.close()
            raise ValueError(trouble(" ".join(self.said)) if self.process.returncode != -9 else str(error)) from None

    def notes(self):
        for line in self.process.stderr:
            self.said.append(line.decode("utf-8", "replace").strip())

    def read(self, count, patience=3):
        """Exactly this much, without waiting forever for a dongle that hangs."""
        data, until, source = bytearray(), time.monotonic() + patience, self.process.stdout
        while len(data) < count:
            part = b""
            if select.select([source], [], [], max(0, until - time.monotonic()))[0]:
                part = source.read(min(count - len(data), 1 << 18))
            if not part:
                raise ValueError("The receiver stopped. Is it still plugged in?")
            data += part
        return bytes(data)

    def samples(self, center, seconds):
        """The dongle's samples around a frequency, without those from before the change."""
        count = int(self.RATE * seconds) * 2
        try:
            self.process.stdin.write(b"%d %d %d\n" % (round(center), int(self.RATE * self.SETTLE) * 2, count))
        except OSError:
            raise ValueError("The receiver stopped. Is it still plugged in?") from None
        return self.read(count, seconds + 3)

    def look(self, center):
        """Power per bin around a frequency, RATE wide."""
        return spectrum(self.samples(center, self.LOOK))

    def close(self):
        end(self.process)
        self.reader.join(1)
        for pipe in (self.process.stdin, self.process.stdout):
            pipe.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def end(process):
    """End a program of ours, and return once it has let go of the dongle."""
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()          # Stuck, for example on a dongle that hangs
            try:
                process.wait(3)
            except subprocess.TimeoutExpired:
                pass                # It ends when the dongle is unplugged


def trouble(text):
    """What a program said went wrong, in plain words."""
    if "No supported devices" in text or "no RTL-SDR" in text or "No matching devices" in text:
        return "No receiver found. Check that the SDR dongle is plugged in."
    if "usb_open error -3" in text:
        return "The receiver is plugged in, but the kit is not allowed to use it."
    if "usb_claim_interface" in text or "Resource busy" in text:
        return "Another program is using the receiver. Stop that first."
    return "The receiver did not start." + (" It said: " + text[-300:] if text else "")
