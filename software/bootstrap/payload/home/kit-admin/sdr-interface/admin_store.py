"""Persistent receiver lock with hashed password and bounded login attempts."""
import json
import os
from pathlib import Path
import secrets
import threading
import time
import fcntl
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash


class AdminStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / 'admin.json'
        self.lock = threading.RLock()
        self.attempts = {}

    @contextmanager
    def file_lock(self):
        self.directory.mkdir(parents=True,exist_ok=True)
        descriptor=os.open(self.directory/'admin.lock',os.O_RDWR|os.O_CREAT,0o600)
        with os.fdopen(descriptor,'a+') as handle:
            fcntl.flock(handle,fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle,fcntl.LOCK_UN)

    def session_key(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / 'session.key'
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return path.read_bytes()
        with os.fdopen(descriptor, 'wb') as handle:
            key = secrets.token_bytes(32)
            handle.write(key)
        return key

    def state(self):
        with self.lock:
            if not self.path.exists():
                return dict(password_hash=None, locked=False)
            try:
                data = json.loads(self.path.read_text())
                if not isinstance(data['password_hash'], str) or type(data['locked']) is not bool:
                    raise ValueError()
                return data
            except (ValueError, KeyError, TypeError):
                raise ValueError('Admin settings could not be read. Control is disabled until the file is repaired.')

    def write(self, data):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path.with_suffix('.tmp')
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, 'w') as handle:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(path, self.path)

    def setup(self, password):
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError('Use an admin password of 12–256 characters')
        with self.lock, self.file_lock():
            if self.state()['password_hash']:
                raise ValueError('An admin password is already configured')
            self.write(dict(password_hash=generate_password_hash(password), locked=False, generation=secrets.token_hex(16)))

    def reset_password(self, password):
        if not isinstance(password,str) or not 12<=len(password)<=256:
            raise ValueError('Use an admin password of 12–256 characters')
        with self.lock, self.file_lock():
            state=self.state()
            state.update(password_hash=generate_password_hash(password),generation=secrets.token_hex(16))
            self.write(state)

    def authenticate(self, password, address):
        with self.lock:
            now = time.monotonic()
            history = [stamp for stamp in self.attempts.get(address, []) if now-stamp < 300]
            if len(history) >= 5:
                return 'limited'
            if len(self.attempts) >= 1024 and address not in self.attempts:
                self.attempts.clear()
            history.append(now)
            self.attempts[address] = history
            state = self.state()
            stored = state['password_hash']
            valid = isinstance(password, str) and len(password) <= 256 and stored and check_password_hash(stored, password)
            if valid:
                self.attempts.pop(address, None)
            return dict(generation=state.get('generation',0)) if valid else False

    def set_locked(self, locked):
        if type(locked) is not bool:
            raise ValueError('Lock state must be true or false')
        with self.lock, self.file_lock():
            data = self.state()
            if not data['password_hash']:
                raise ValueError('Set up the admin password on the kit or through localhost first')
            data['locked'] = locked
            self.write(data)
