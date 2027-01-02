"""Themes that an admin shares with everyone, and the kit's default. A theme is only a name, five colors and up to two pictures."""
import base64
import binascii
import json
import re
from threading import Lock
import unicodedata

BUILT = ("kit", "contrast", "night", "day", "forest", "desert", "violet")
KEYS = ("bg", "panel", "text", "accent", "second")
LIMIT = {"logo": 200_000, "background": 600_000}
MAGIC = {"png": (b"\x89PNG\r\n\x1a\n",), "jpeg": (b"\xff\xd8\xff",), "webp": (b"RIFF",)}
MOST = 12


def light(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in parts)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + .05) / (low + .05)


def check(theme):
    """A clean copy, or a ValueError that can be shown."""
    if not isinstance(theme, dict):
        raise ValueError("This is not a kit theme.")
    name = "".join(c for c in str(theme.get("name", "")) if unicodedata.category(c)[0] != "C" and c not in "<>").strip()[:30]
    clean = {"name": name or "My theme"}
    for key in KEYS:
        if not isinstance(theme.get(key), str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", theme[key]):
            raise ValueError("This is not a kit theme: a color is missing or wrong.")
        clean[key] = theme[key].lower()
    for key, most in LIMIT.items():
        picture = theme.get(key)
        if not picture:
            continue
        kind = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]+=*)", picture) if isinstance(picture, str) and len(picture) <= most else None
        try:
            if not kind or not base64.b64decode(kind[2], validate=True).startswith(MAGIC[kind[1]]):
                raise ValueError
        except (ValueError, binascii.Error):
            raise ValueError("A picture in this theme is too large or not a PNG, JPEG, or WebP.") from None
        clean[key] = picture
    if min(contrast(clean["text"], clean["bg"]), contrast(clean["text"], clean["panel"])) < 4.5:
        raise ValueError("The text is hard to read on these colors, so the theme was not shared.")
    return clean


class Look:
    lock = Lock()

    def __init__(self, setting, set_setting):
        self.setting, self.set_setting = setting, set_setting

    def load(self):
        saved = json.loads(self.setting("look", "{}") or "{}")
        return {"default": saved.get("default", "kit"), "shared": saved.get("shared", {}), "next": saved.get("next", 1)}

    def view(self):
        saved = self.load()
        own = saved["shared"].get(saved["default"])
        return {"default": {"theme": own, "id": saved["default"]} if own else {"id": saved["default"] if saved["default"] in BUILT else "kit"},
                "shared": [{"id": key, "pictures": bool(theme.get("logo") or theme.get("background")), **{k: theme[k] for k in ("name", *KEYS)}} for key, theme in saved["shared"].items()]}

    def theme(self, key):
        return self.load()["shared"].get(key)

    def change(self, wanted):
        action, key = wanted.get("action"), wanted.get("id")
        with self.lock:
            saved = self.load()
            if action == "share":
                if len(saved["shared"]) >= MOST:
                    raise ValueError(f"The kit keeps up to {MOST} shared themes. Remove one first.")
                theme = check(wanted.get("theme"))
                if theme["name"].casefold() in {t["name"].casefold() for t in saved["shared"].values()}:
                    raise ValueError("A shared theme already has this name. Choose another name.")
                saved["shared"][f"s{saved['next']}"] = theme
                saved["next"] += 1
            elif action == "default" and isinstance(key, str) and (key in BUILT or key in saved["shared"]):
                saved["default"] = key
            elif action == "remove" and isinstance(key, str) and key in saved["shared"]:
                del saved["shared"][key]
                if saved["default"] == key:
                    saved["default"] = "kit"
            else:
                raise ValueError("Unknown choice.")
            self.set_setting("look", json.dumps(saved))
