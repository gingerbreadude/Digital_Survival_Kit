"""Small atomic channel store. No settings are taken from filenames or commands."""
import json
import os
from pathlib import Path
import secrets
import threading
import shutil
from receiver_config import settings


class ChannelStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def read(self):
        with self.lock:
            if not self.path.exists():
                return []
            try:
                items = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(items, list):
                    raise ValueError()
                for item in items:
                    if not isinstance(item.get('id'), str) or not isinstance(item.get('name'), str):
                        raise ValueError()
                    item['settings'] = settings(item['settings'])
                return items
            except (ValueError, KeyError, TypeError, AttributeError):
                raise ValueError('Saved channels could not be read. The existing file has been preserved.')

    def save(self, data):
        if not isinstance(data, dict):
            raise ValueError('Channel details must be an object')
        name = data.get('name', '')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Channel name must contain 1–80 characters')
        name = name.strip()
        config = settings(data.get('settings') or {})
        with self.lock:
            items = self.read()
            channel_id = data.get('id')
            if channel_id:
                match = next((item for item in items if item['id'] == channel_id), None)
                if match is None:
                    raise ValueError('Saved channel no longer exists')
                match.update(name=name, settings=config)
            else:
                if len(items) >= 200:
                    raise ValueError('The channel library is limited to 200 entries')
                match = dict(id=secrets.token_hex(12), name=name, settings=config)
                items.append(match)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            with temporary.open('w', encoding='utf-8') as handle:
                json.dump(items, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            if self.path.exists():
                shutil.copy2(self.path, self.path.with_suffix('.json.bak'))
            os.replace(temporary, self.path)
            return match
