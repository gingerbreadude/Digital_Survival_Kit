"""Single-receiver analog radio console. Run only on loopback behind SSH."""
import atexit
import csv
import json
import math
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import threading
import time
import wave
import ipaddress
from datetime import datetime, timezone
from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory, session, g
from receiver_config import (MIN_HZ, MAX_HZ, MODES, NARROW_BANDWIDTHS,
                             WIDE_BANDWIDTHS, AUDIO_RATES, number, settings, radio_command, native_rate)
from channel_store import ChannelStore
from admin_store import AdminStore
from waterfall import WaterfallTap
from last_receiver_store import LastReceiverStore

ROOT = Path(__file__).resolve().parent
RECORDINGS = ROOT / "recordings"
channels = ChannelStore(ROOT / "data" / "channels.json")
signal_types = ChannelStore(ROOT / 'data' / 'signal_types.json')
app = Flask(__name__)
admin = AdminStore(ROOT / 'data')
app.secret_key = admin.session_key()
app.config.update(SESSION_COOKIE_NAME='survival_radio_admin', SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE='Strict', PERMANENT_SESSION_LIFETIME=43200)
app.config["MAX_CONTENT_LENGTH"] = 4096


def terminate(process):
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


class Receiver:
    def __init__(self):
        self.operation = threading.RLock()
        self.lock = threading.RLock()
        self.radio = self.encoder = self.resampler = None
        self.workers = []
        self.clients = set()
        self.config = None
        self.status = "idle"
        self.error = ""
        self.writer = None
        self.recording = None
        self.record_bytes = 0
        self.rate = 24000
        self.spectrum = None
        self.record_notice = ""
        self.squelch_status = None
        self.waterfall = WaterfallTap(ROOT/'data'/'radio-iq.sock')
        self.last_settings = LastReceiverStore(ROOT/'data'/'last_receiver.json')
        try:self.config=self.last_settings.read()
        except ValueError as exc:self.error=str(exc)

    def snapshot(self):
        with self.lock:
            return dict(status=self.status, error=self.error, settings=self.config,
                        recording=self.recording, recording_seconds=round(self.record_bytes / (2*self.rate), 1),
                        record_notice=self.record_notice, spectrum=self.spectrum,
                        audio_rate=self.rate, squelch=self.squelch_status)

    def finish_recording(self):
        with self.lock:
            if self.writer:
                self.writer.close()
                self.writer = None
                self.recording = None

    def stop(self):
        with self.operation:
            # End the source, then let the PCM worker finish before closing WAV.
            terminate(self.radio)
            self.waterfall.stop()
            terminate(self.resampler)
            terminate(self.encoder)
            for worker in self.workers:
                worker.join(timeout=4)
            self.finish_recording()
            with self.lock:
                for client in self.clients:
                    self.end_client(client)
                self.clients.clear()
                self.radio = self.encoder = self.resampler = None
                self.workers = []
                self.status = "idle"
                self.squelch_status = None

    @staticmethod
    def end_client(client):
        while True:
            try:
                client.get_nowait()
            except queue.Empty:
                break
        client.put_nowait(None)

    def start(self, config):
        with self.operation:
            self.stop()
            if not shutil.which("rtl_fm") or not shutil.which("ffmpeg"):
                raise ValueError("rtl_fm and FFmpeg must be installed")
            args, default_audio_rate = radio_command(config)
            input_rate = native_rate(config)
            self.rate = default_audio_rate if config.get("audio_rate", "default") == "default" else config["audio_rate"]
            with self.lock:
                self.config = config
                self.error = ""
                self.record_notice = ""
                self.status = "starting"
            try:
                tap_binary=ROOT/'bin'/'rtl_fm_waterfall'
                environment=None
                if tap_binary.is_file():
                    self.waterfall.start()
                    args[0]=str(tap_binary)
                    environment=dict(os.environ,SURVIVAL_IQ_SOCKET=str(self.waterfall.path))
                self.radio = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,env=environment)
                self.resampler = subprocess.Popen(
                    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(input_rate),
                     "-ac", "1", "-i", "pipe:0", "-ar", str(self.rate), "-ac", "1", "-f", "s16le", "pipe:1"],
                    stdin=self.radio.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.radio.stdout.close()
                self.encoder = subprocess.Popen(
                    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(self.rate),
                     "-ac", "1", "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "64k",
                     "-write_xing", "0", "-id3v2_version", "0", "-flush_packets", "1", "-f", "mp3", "pipe:1"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except OSError as exc:
                self.stop()
                raise ValueError(f"Could not launch receiver: {exc}")
            self.workers = [threading.Thread(target=fn, args=args, daemon=True) for fn, args in
                            [(self.pcm, (self.resampler, self.encoder)), (self.mp3, (self.encoder,)),
                             (self.errors, (self.radio, "receiver")), (self.errors, (self.encoder, "audio encoder")),
                             (self.errors, (self.resampler, "audio resampler"))]]
            for worker in self.workers:
                worker.start()
            time.sleep(0.4)
            if self.radio.poll() is not None or self.encoder.poll() is not None or self.resampler.poll() is not None:
                self.stop()
                raise ValueError(self.error or "Receiver failed to start; check device permissions")
            with self.lock:
                if self.status == "starting":
                    self.status = "listening"
            self.last_settings.save(config)

    def errors(self, process, label):
        lines = []
        for line in iter(process.stderr.readline, b""):
            text=line.decode("utf-8", "replace").strip()
            if label=='receiver' and text.startswith('SURVIVAL_SQUELCH '):
                try:
                    power,threshold,closed=map(int,text.split()[1:])
                    if not (0<=power<=32768 and 0<=threshold<=32768 and closed in (0,1)):continue
                except ValueError:continue
                with self.lock:
                    if self.radio is process:self.squelch_status=dict(power=power,threshold=threshold,closed=bool(closed))
                continue
            lines.append(text)
            lines = lines[-12:]
        if process.wait() not in (0, -15):
            with self.lock:
                detail = " / ".join(lines)
                if "usb_open error -3" in detail:
                    self.error = "The receiver is connected, but this app does not yet have permission to use it."
                elif "usb_claim_interface error" in detail or "Resource busy" in detail:
                    self.error = "The receiver is busy. Stop the other radio application and try again."
                else:
                    self.error = label + ": " + detail[-1800:]

    def pcm(self, radio, encoder):
        carry = b""
        try:
            while True:
                chunk = radio.stdout.read1(8192)
                if not chunk:
                    break
                chunk = carry + chunk
                carry = chunk[len(chunk)//2*2:]
                chunk = chunk[:len(chunk)//2*2]
                with self.lock:
                    if self.status == "starting":
                        self.status = "listening"
                    if self.writer:
                        if self.record_bytes >= self.rate*2*3600 or shutil.disk_usage(RECORDINGS).free < 128*1024*1024:
                            self.record_notice = "Recording stopped at the one-hour or free-space limit."
                            self.finish_recording()
                        else:
                            self.writer.writeframesraw(chunk)
                            self.record_bytes += len(chunk)
                encoder.stdin.write(chunk)
                encoder.stdin.flush()
        except (OSError, ValueError) as exc:
            with self.lock:
                self.error = f"Audio stream ended: {exc}"
        finally:
            self.finish_recording()
            try:
                encoder.stdin.close()
            except OSError:
                pass
            terminate(radio)
            if self.radio is not radio:
                terminate(self.radio)
            with self.lock:
                self.status = "idle"

    def mp3(self, encoder):
        try:
            while True:
                chunk = encoder.stdout.read1(4096)
                if not chunk:
                    break
                with self.lock:
                    for client in list(self.clients):
                        try:
                            client.put_nowait(chunk)
                        except queue.Full:
                            # Disconnect slow listeners rather than dropping arbitrary MP3 bytes.
                            self.end_client(client)
                            self.clients.remove(client)
        finally:
            with self.lock:
                for client in self.clients:
                    self.end_client(client)
                self.clients.clear()

    def stream(self, client):
        try:
            while True:
                try:
                    chunk = client.get(timeout=10)
                except queue.Empty:
                    break
                if chunk is None:
                    break
                yield chunk
        finally:
            with self.lock:
                self.clients.discard(client)

    def record(self):
        with self.operation, self.lock:
            if self.status != "listening" or self.radio is None or self.radio.poll() is not None:
                raise ValueError("Start listening before recording")
            if self.writer:
                raise ValueError("A recording is already running")
            RECORDINGS.mkdir(exist_ok=True)
            if shutil.disk_usage(RECORDINGS).free < 256*1024*1024:
                raise ValueError("Not enough free storage for recording")
            name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ") + f"_{self.config['frequency']}_{self.config['mode']}.wav"
            (RECORDINGS / name).touch(exist_ok=False)
            self.writer = wave.open(str(RECORDINGS / name), "wb")
            self.writer.setnchannels(1)
            self.writer.setsampwidth(2)
            self.writer.setframerate(self.rate)
            self.recording = name
            self.record_bytes = 0
            self.record_notice = ""
            (RECORDINGS / (name + ".json")).write_text(json.dumps(dict(settings=self.config, sample_rate=self.rate), indent=2))

    def scan(self, data):
        low = round(number(data.get("low"), MIN_HZ, MAX_HZ, "Scan start"))
        high = round(number(data.get("high"), MIN_HZ, MAX_HZ, "Scan end"))
        if high <= low or high-low > 20_000_000:
            raise ValueError("Scan end must be above start, with a span of at most 20 MHz")
        with self.operation:
            if self.writer:
                raise ValueError("Finish your recording before scanning")
            self.stop()
            with self.lock:
                self.status = "scanning"
                self.error = ""
            try:
                result = subprocess.run(["rtl_power", "-d", "0", "-f", f"{low}:{high}:10000", "-i", "1", "-1", "-"],
                                        capture_output=True, text=True, timeout=30)
                if result.returncode:
                    raise ValueError(result.stderr[-1800:] or "Spectrum scan failed")
                points = []
                for row in csv.reader(result.stdout.splitlines()):
                    if len(row) < 7:
                        continue
                    start, step = float(row[2]), float(row[4])
                    for index, power in enumerate(row[6:]):
                        power = float(power)
                        freq = start + (index+0.5)*step
                        if low <= freq <= high and math.isfinite(power):
                            points.append([freq, power])
                if not points:
                    raise ValueError("No spectrum samples returned")
                with self.lock:
                    self.spectrum = dict(points=sorted(points), captured=datetime.now(timezone.utc).isoformat())
            except subprocess.TimeoutExpired:
                raise ValueError("Spectrum scan timed out")
            finally:
                with self.lock:
                    self.status = "idle"


receiver = Receiver()
atexit.register(receiver.stop)


@app.before_request
def protect():
    # Accept the kit's names and literal IPs, while rejecting arbitrary DNS names.
    host = request.host.split(':', 1)[0]
    try:
        ipaddress.ip_address(host)
        valid_host = True
    except ValueError:
        valid_host = host in ('localhost', 'survival-kit', 'survival-kit.local', 'survival-kit.home.arpa')
    if not valid_host:
        abort(403)
    expected_token = session.get('csrf')
    if request.method == "POST" and (not expected_token or not secrets.compare_digest(request.headers.get("X-Control-Token", ""), expected_token)):
        return jsonify(error='This page has expired or was opened before a restart. Reload it and try again.'), 403
    if request.method == 'POST' and request.path not in ('/api/admin/login','/api/admin/logout','/api/admin/setup','/api/admin/reset'):
        receiver.operation.acquire()
        g.receiver_operation = True
        if admin.state()['locked'] and not signed_in_admin():
            return jsonify(error='Receiver controls are locked by the admin. You can still listen.'), 423


@app.teardown_request
def release_operation(error):
    if g.pop('receiver_operation', False):
        receiver.operation.release()


def signed_in_admin():
    return bool(session.get('admin')) and session.get('admin_generation') == admin.state().get('generation',0)


def access_state():
    state = admin.state()
    # Host validation already ran above. A loopback connection on the kit is
    # local even when its browser uses survival-kit.home.arpa rather than localhost.
    local = request.remote_addr in ('127.0.0.1','::1')
    return dict(configured=bool(state['password_hash']), locked=state['locked'],
                is_admin=signed_in_admin(), can_control=not state['locked'] or signed_in_admin(),
                can_setup=local, can_reset=local, can_login=True)


@app.get('/api/admin/status')
def admin_status():
    return jsonify(access_state())


@app.post('/api/admin/setup')
def admin_setup():
    if not access_state()['can_setup']:
        return jsonify(error='First-time admin setup is available only through localhost on the kit or SSH tunnel.'), 403
    admin.setup((request.get_json() or {}).get('password'))
    csrf = session.get('csrf')
    session.clear()
    session['csrf'] = csrf
    session['admin'] = True
    session['admin_generation'] = admin.state().get('generation',0)
    session.permanent = True
    return jsonify(access_state())


@app.post('/api/admin/login')
def admin_login():
    result = admin.authenticate((request.get_json() or {}).get('password'), request.remote_addr)
    if result == 'limited':
        return jsonify(error='Too many sign-in attempts. Try again in five minutes.'), 429
    if not result:
        return jsonify(error='Incorrect admin password'), 401
    csrf = session.get('csrf')
    session.clear()
    session['csrf'] = csrf
    session['admin'] = True
    session['admin_generation'] = result['generation']
    session.permanent = True
    return jsonify(access_state())


@app.post('/api/admin/logout')
def admin_logout():
    csrf = session.get('csrf')
    session.clear()
    session['csrf'] = csrf
    return jsonify(access_state())


@app.post('/api/admin/reset')
def admin_reset():
    if not access_state()['can_reset']:
        return jsonify(error='Password reset is available only through the local webpage on the kit.'), 403
    data=request.get_json() or {}
    if data.get('password')!=data.get('confirmation'):
        raise ValueError('The new passwords did not match. Nothing changed.')
    admin.reset_password(data.get('password'))
    csrf=session.get('csrf')
    session.clear()
    session['csrf']=csrf
    return jsonify(access_state())


@app.post('/api/admin/lock')
def admin_lock():
    if not signed_in_admin():
        return jsonify(error='Admin sign-in is required to change the lock'), 403
    admin.set_locked((request.get_json() or {}).get('locked'))
    return jsonify(access_state())


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self'; connect-src 'self'; frame-ancestors 'none'"
    return response


@app.errorhandler(ValueError)
def invalid(exc):
    return jsonify(error=str(exc)), 400


@app.get("/")
def index():
    token = session.setdefault('csrf', secrets.token_urlsafe(32))
    return render_template("index.html", token=token,
                           narrow_bandwidths=NARROW_BANDWIDTHS, wide_bandwidths=WIDE_BANDWIDTHS,
                           audio_rates=AUDIO_RATES)


@app.get("/api/channels")
def channel_list():
    return jsonify(channels.read())


@app.post("/api/channels")
def channel_save():
    return jsonify(channels.save(request.get_json() or {}))


def ensure_signal_types():
    with signal_types.lock:
        if signal_types.path.exists():
            return
        for name, mode in [('Weather radio','fm'),('FM broadcast','wbfm'),('Aviation AM','am'),('HF upper sideband','usb'),('HF lower sideband','lsb')]:
            signal_types.save(dict(name=name, settings=dict(frequency=MIN_HZ,mode=mode)))


@app.get('/api/signal-types')
def signal_type_list():
    ensure_signal_types()
    return jsonify([dict(id=item['id'],name=item['name'],settings={key:value for key,value in item['settings'].items() if key!='frequency'}) for item in signal_types.read()])


@app.post('/api/signal-types')
def signal_type_save():
    if not signed_in_admin():
        return jsonify(error='Admin sign-in is required to create or update signal types'), 403
    ensure_signal_types()
    data = request.get_json() or {}
    if not isinstance(data,dict) or not isinstance(data.get('settings'),dict):
        raise ValueError('Signal type settings must be an object')
    data['settings'] = dict(data['settings'],frequency=MIN_HZ)
    item = signal_types.save(data)
    return jsonify(dict(id=item['id'],name=item['name'],settings={key:value for key,value in item['settings'].items() if key!='frequency'}))


@app.get("/api/status")
def status():
    state = receiver.snapshot()
    state['access'] = access_state()
    return jsonify(state)


@app.get('/api/waterfall')
def live_waterfall():
    after=round(number(request.args.get('after',0),0,1e15,'Waterfall sequence'))
    return jsonify(receiver.waterfall.snapshot(after))


def confirm_receiver_interrupt(data):
    if admin.state()['locked']:
        return jsonify(error='Unlock receiver controls before changing the waterfall or running a survey.'), 423
    if receiver.status=='listening':
        current=receiver.config['frequency']
        if data.get('confirm_interrupt') is not True:
            return jsonify(error='Confirm that this will change or interrupt the station heard by all listeners.'), 409
        if data.get('expected_frequency')!=current:
            return jsonify(error='The tuned station changed since confirmation. Check it and confirm again.'), 409
    return None


@app.post('/api/waterfall/tune')
def waterfall_tune():
    data=request.get_json() or {}
    if not isinstance(data,dict):
        raise ValueError('Waterfall settings must be an object')
    frequency=round(number(data.get('frequency'),MIN_HZ,MAX_HZ,'Frequency (Hz)'))
    if receiver.status=='listening' and receiver.config['frequency']==frequency:
        return jsonify(receiver.snapshot())
    blocked=confirm_receiver_interrupt(data)
    if blocked is not None:
        return blocked
    if receiver.writer:
        raise ValueError('Finish the current recording before changing waterfall frequency')
    config=dict(receiver.config if receiver.status=='listening' else (data.get('settings') or {}))
    config['frequency']=frequency
    receiver.start(settings(config))
    return jsonify(receiver.snapshot())


@app.post("/api/tune")
def tune():
    data=request.get_json() or {}
    config=settings(data)
    with receiver.operation:
        if receiver.status in ('starting','listening'):
            if config==receiver.config:return jsonify(receiver.snapshot())
            if data.get('confirm_interrupt') is not True:
                return jsonify(error='Confirm that retuning will change the station or settings heard by all listeners.'),409
            if data.get('expected_settings')!=receiver.config:
                return jsonify(error='Receiver settings changed since confirmation. Check them and confirm again.'),409
        receiver.start(config)
        return jsonify(receiver.snapshot())


@app.post("/api/stop")
def stop():
    receiver.stop()
    return jsonify(receiver.snapshot())


@app.post("/api/record/start")
def record_start():
    receiver.record()
    return jsonify(receiver.snapshot())


@app.post("/api/record/stop")
def record_stop():
    with receiver.operation:
        receiver.finish_recording()
    return jsonify(receiver.snapshot())


@app.post("/api/spectrum")
def spectrum():
    data=request.get_json() or {}
    if not isinstance(data,dict):
        raise ValueError('Survey settings must be an object')
    blocked=confirm_receiver_interrupt(data)
    if blocked is not None:
        return blocked
    receiver.scan(data)
    return jsonify(receiver.snapshot())


@app.get("/audio.mp3")
def audio():
    with receiver.lock:
        if receiver.status != "listening":
            return jsonify(error="Receiver is not listening"), 409
        if len(receiver.clients) >= 32:
            return jsonify(error="The receiver already has 32 listeners connected"), 429
        client = queue.Queue(maxsize=64)
        receiver.clients.add(client)
    return Response(receiver.stream(client), mimetype="audio/mpeg", headers={"X-Accel-Buffering": "no"})


@app.get("/api/recordings")
def recordings():
    with receiver.lock:
        files = [dict(name=p.name, bytes=p.stat().st_size) for p in RECORDINGS.glob("*.wav")
                 if p.name != receiver.recording]
    return jsonify(sorted(files, key=lambda item: item["name"], reverse=True))


@app.get("/recordings/<name>")
def download(name):
    with receiver.lock:
        if name == receiver.recording or Path(name).name != name or not name.endswith(".wav"):
            abort(404)
        return send_from_directory(RECORDINGS, name, as_attachment=True)


@app.post('/api/recordings/delete')
def delete_recording():
    if not signed_in_admin():
        return jsonify(error='Admin sign-in is required to delete recordings'), 403
    data=request.get_json() or {}
    name=data.get('name')
    if not isinstance(name,str) or Path(name).name!=name or not name.endswith('.wav'):
        raise ValueError('Choose a valid WAV recording')
    if data.get('confirm') is not True:
        raise ValueError('Confirm the recording name before deleting')
    with receiver.lock:
        if name==receiver.recording:
            raise ValueError('Finish recording before deleting this file')
        path=RECORDINGS/name
        metadata=RECORDINGS/(name+'.json')
        if path.is_symlink() or not path.is_file():
            abort(404)
        if metadata.is_symlink():
            raise ValueError('Recording metadata is a link; deletion refused')
        if metadata.is_file():
            metadata.unlink()
        path.unlink()
    return jsonify(deleted=name)


if __name__ == "__main__":
    # One process owns the receiver. No debugger or reloader; no privileged operations.
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer, make_server
    class ThreadedServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True
    with make_server("0.0.0.0", 8092, app, server_class=ThreadedServer) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            receiver.stop()
