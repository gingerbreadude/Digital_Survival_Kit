"""Shows new LoRa messages as popups on the kit's own screen, with a sound. Runs in the desktop session."""
import ctypes
import json
import os
import socket
import subprocess
from threading import Thread
import time
import unicodedata

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

SOCKET = os.environ.get("KIT_MESH_ALERTS", "/run/kit-mesh-desktop/alerts.sock")
SOUND = "/usr/share/sounds/freedesktop/stereo/message-new-instant.oga"
SITE = "http://127.0.0.1"
SECONDS, MOST = 15, 2
CSS = b"""
window.kit{background:transparent}
.card{background:#1d2830;border:2px solid #97d8b1;border-radius:14px;padding:12px}
.card label{color:#eef5f2;font-size:15px}.card .where{color:#97d8b1;font-weight:bold;font-size:13px}
.card .name{font-weight:bold;font-size:16px}
.card button{background:#101b23;color:#eef5f2;border:1px solid #41525c;border-radius:9px;padding:9px 12px;box-shadow:none;text-shadow:none}
.card button:hover{border-color:#97d8b1}
"""


def clean(text, longest):
    """Radio text comes from strangers: drop control and direction-changing characters."""
    text = "".join(c if c == "\n" or unicodedata.category(c)[0] != "C" else " " for c in str(text))
    return text.strip()[:longest]


class Popups:
    def __init__(self):
        self.link, self.last_sound, self.cards = None, 0, []
        style = Gtk.CssProvider()
        style.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.window = Gtk.Window(title="Survival Kit messages")
        self.window.get_style_context().add_class("kit")
        self.window.set_app_paintable(True)
        visual = self.window.get_screen().get_rgba_visual()
        if visual:
            self.window.set_visual(visual)
        # Overlay layer: above every app, and never takes the keyboard.
        shell = ctypes.CDLL("libgtk-layer-shell.so.0")
        window = ctypes.c_void_p(hash(self.window))
        shell.gtk_layer_init_for_window(window)
        shell.gtk_layer_set_namespace(window, b"kit-mesh")
        shell.gtk_layer_set_layer(window, 3)
        shell.gtk_layer_set_keyboard_mode(window, 0)
        for edge in (1, 2):                                   # Right, top
            shell.gtk_layer_set_anchor(window, edge, 1)
            shell.gtk_layer_set_margin(window, edge, 12)
        self.stack = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.window.add(self.stack)

    def close(self, card):
        if card in self.cards:
            self.cards.remove(card)
            card.destroy()
        if self.cards:
            self.window.resize(1, 1)
        else:
            self.window.hide()
        return False

    def tell(self, **request):
        try:
            self.link.sendall((json.dumps(request) + "\n").encode())
        except (OSError, AttributeError):
            pass

    def show(self, event):
        network = str(event.get("network", ""))               # A network question stays until it is answered, dismissed, or gone
        gone = event.get("gone") or network
        for card in [c for c in self.cards if gone and c.network == gone]:
            self.close(card)
        if "gone" in event:
            return False
        passing = [c for c in self.cards if not c.network]
        while not network and len(passing) >= MOST:
            self.close(passing.pop(0))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.network = network
        card.get_style_context().add_class("card")
        card.set_size_request(420, -1)

        def label(text, name, lines=1):
            item = Gtk.Label(label=text, xalign=0)            # Plain text only, never markup
            item.set_line_wrap(True)
            item.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            item.set_max_width_chars(42)
            item.set_lines(lines)
            item.set_ellipsize(Pango.EllipsizeMode.END)
            item.get_style_context().add_class(name)
            card.pack_start(item, False, False, 0)
        label(clean(event["where"], 40), "where")
        label(clean(event["name"], 40), "name")
        label(clean(event["body"], 240), "body", 5)
        row = Gtk.Box(spacing=8)

        def button(text, work):
            item = Gtk.Button(label=text)
            item.connect("clicked", lambda _: (work(), self.close(card)))
            row.pack_start(item, True, True, 0)
        if event["key"]:
            button("Open", lambda: subprocess.Popen(
                ["xdg-open", SITE + ("/mesh/" if event["public"] else "/manager/mesh/")], start_new_session=True))
            button("Mute 1 hour", lambda: self.tell(mute=60))
            button("Mute channel", lambda: self.tell(off=event["key"]))
        if network:
            button("Choose", lambda: (self.tell(dismiss=network), subprocess.Popen(["xdg-open", SITE + "/manager/network/"], start_new_session=True)))
            button("Not now", lambda: self.tell(dismiss=network))
        else:
            button("Close", lambda: None)
        card.pack_start(row, False, False, 0)
        self.stack.pack_start(card, False, False, 0)
        self.cards.append(card)
        self.window.show_all()
        if not network:
            GLib.timeout_add_seconds(SECONDS, self.close, card)
        if event["sound"] and time.monotonic() - self.last_sound > 3:
            self.last_sound = time.monotonic()
            Thread(target=subprocess.run, args=(["pw-play", SOUND],), kwargs={"timeout": 10}, daemon=True).start()
        return False

    def follow(self):
        while True:
            try:
                with socket.socket(socket.AF_UNIX) as link:
                    link.connect(SOCKET)
                    self.link = link
                    with link.makefile("r", encoding="utf-8") as lines:
                        for line in lines:
                            event = json.loads(line)
                            GLib.idle_add(self.show, event)
            except (OSError, ValueError):
                pass
            self.link = None
            time.sleep(3)                                     # The service restarted or is not up yet


if __name__ == "__main__":
    popups = Popups()
    Thread(target=popups.follow, daemon=True).start()
    Gtk.main()
