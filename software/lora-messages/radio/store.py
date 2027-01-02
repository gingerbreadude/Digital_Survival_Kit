"""Small files that survive a power cut: written beside the old one, then swapped in."""
import json
import os
from pathlib import Path
import secrets
import shutil
import threading

from receiver_config import settings


def write_json(path, value, backup=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        if backup and path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path, otherwise):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return otherwise


def title(value, what="name", longest=80):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= longest or any(ord(c) < 32 for c in value):
        raise ValueError(f"The {what} needs 1 to {longest} characters.")
    return value.strip()


class Saved:
    """A list of names with receiver settings: the saved stations, or the signal types."""
    LIMIT = 200

    def __init__(self, path):
        self.path, self.lock = Path(path), threading.RLock()

    def read(self):
        with self.lock:
            try:
                items = read_json(self.path, [])
                return [{"id": str(item["id"]), "name": str(item["name"]), "settings": settings(item["settings"])} for item in items]
            except (ValueError, KeyError, TypeError, AttributeError):
                raise ValueError("The saved list could not be read. Its file was left as it is.") from None

    def write(self, items):
        write_json(self.path, items, backup=True)

    @staticmethod
    def find(items, item_id):
        found = next((item for item in items if item["id"] == item_id), None) if isinstance(item_id, str) else None
        if found is None:
            raise ValueError("That entry no longer exists.")
        return found

    def save(self, data):
        name, config = title(data.get("name")), settings(data.get("settings") or {})
        with self.lock:
            items = self.read()
            if data.get("id"):
                item = self.find(items, data["id"])
                item.update(name=name, settings=config)
            else:
                if len(items) >= self.LIMIT:
                    raise ValueError(f"The list is full: it holds {self.LIMIT} entries.")
                item = {"id": secrets.token_hex(12), "name": name, "settings": config}
                items.append(item)
            self.write(items)
            return item

    def delete(self, item_id):
        with self.lock:
            items = self.read()
            items.remove(self.find(items, item_id))
            self.write(items)

    def move(self, item_id, by):
        with self.lock:
            items = self.read()
            item = self.find(items, item_id)
            at = items.index(item)
            items.insert(max(0, min(len(items) - 1, at + (1 if by > 0 else -1))), items.pop(at))
            self.write(items)
