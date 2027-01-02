"""Shows new LoRa messages as popups on the kit's own screen, with a sound. Runs in the desktop session."""
import ctypes
import json
import os
import shutil
import socket
import subprocess
from threading import Lock, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import time
import unicodedata

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import kit_screen

SOCKET = os.environ.get("KIT_MESH_ALERTS", "/run/kit-mesh-desktop/alerts.sock")
SOUND = "/usr/share/sounds/freedesktop/stereo/message-new-instant.oga"
SITE = "http://127.0.0.1"
SECONDS, MOST = 15, 2
UNIT = int(os.environ.get("KIT_POWER_MINUTE", "60"))        # Seconds in a minute, shorter in tests
WAIT = int(os.environ.get("KIT_POWER_WAIT", "20"))         # Seconds to wait for an admin's choices at the start
HELD = int(os.environ.get("KIT_POWER_HELD", "50"))         # Seconds a page keeps the screen on. It asks again every 20
CSS = b"""
window.kit{background:transparent}
.card{background:#1d2830;border:2px solid #97d8b1;border-radius:14px;padding:12px}
.card label{color:#eef5f2;font-size:15px}.card .where{color:#97d8b1;font-weight:bold;font-size:13px}
.card .name{font-weight:bold;font-size:16px}
.card button{background:#101b23;color:#eef5f2;border:1px solid #41525c;border-radius:9px;padding:9px 12px;box-shadow:none;text-shadow:none}
.card button:hover{border-color:#97d8b1}
.edge{background:rgba(29,40,48,.82);color:#97d8b1;border:1px solid #41525c;border-left:0;border-radius:0 10px 10px 0;padding:20px 5px;min-width:0;font-size:15px;box-shadow:none;text-shadow:none}
"""


def clean(text, longest):
    """Radio text comes from strangers: drop control and direction-changing characters."""
    text = "".join(c if c in "\n\u200d" or unicodedata.category(c)[0] != "C" else " " for c in str(text))
    return text.strip()[:longest]


def overlay(title, edges, margin):
    """A window above every app, also in full screen, that never takes the keyboard."""
    window = Gtk.Window(title=title)
    window.get_style_context().add_class("kit")
    window.set_app_paintable(True)
    visual = window.get_screen().get_rgba_visual()
    if visual:
        window.set_visual(visual)
    shell = ctypes.CDLL("libgtk-layer-shell.so.0")
    pointer = ctypes.c_void_p(hash(window))
    shell.gtk_layer_init_for_window(pointer)
    shell.gtk_layer_set_namespace(pointer, b"kit-mesh")
    shell.gtk_layer_set_layer(pointer, 3)
    shell.gtk_layer_set_keyboard_mode(pointer, 0)
    for edge in edges:                                        # 0 left, 1 right, 2 top
        shell.gtk_layer_set_anchor(pointer, edge, 1)
        shell.gtk_layer_set_margin(pointer, edge, margin)
    return window


OSK = "sm.puri.OSK0"                                          # The on-screen keyboard


class Saver:
    """Lets the kit's own screen sleep when nobody touches it. A touch, a key or a new message wakes it. Low power mode has its own time."""
    PLACE = os.environ.get("KIT_POWER_STATE", "/var/lib/kit-power/state.json")

    def __init__(self):
        self.lock, self.wait, self.child = Lock(), 0, None
        self.choices, self.once = None, False                # What an admin chose, once the service says so
        self.rest, self.held = 0, {}                         # Minutes outside low power mode, and until when a page keeps the screen on
        if shutil.which("wlopm"):
            Thread(target=self.watch, daemon=True).start()

    @classmethod
    def state(cls):
        try:
            with open(cls.PLACE, encoding="utf-8") as file:
                state = json.load(file)
            return {"on": state["on"] is True, "screen": int(state["choices"]["screen"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {"on": False, "screen": 0}

    @staticmethod
    def light():
        """Turns the screen on. True once every screen says it is on."""
        try:
            subprocess.run(["wlopm", "--on", "*"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            said = subprocess.run(["wlopm"], capture_output=True, text=True, timeout=10).stdout.split("\n")
        except (OSError, subprocess.SubprocessError):
            return False
        return any(line.strip() for line in said) and all(line.split()[-1] == "on" for line in said if line.strip())

    def begin(self, minutes):
        """Starts counting again with this many minutes, or stops with 0."""
        self.once = False
        if self.child:
            self.child.terminate()
            self.child.wait()
            self.child = None
            self.light()
        self.wait = minutes
        if minutes:
            self.child = subprocess.Popen(["swayidle", "-w", "timeout", str(minutes * UNIT), "wlopm --off '*'", "resume", "wlopm --on '*'"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def watch(self):
        begun = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "kit-saver-started")      # Gone after a restart of the kit
        for _ in range(0 if os.path.exists(begun) else WAIT):
            if self.choices is not None:
                break
            time.sleep(1)
        dark = not os.path.exists(begun) and self.choices is not None and not self.choices.get("start", True) and shutil.which("swayidle")
        for _ in range(0 if dark else 30):                    # The screen comes on, whatever it was before
            if self.light():
                break
            time.sleep(2)
        try:
            open(begun, "w").close()
            if dark:                                          # Dark until the first touch, which ends this and starts the usual count
                with self.lock:
                    self.once = True
                    self.child = subprocess.Popen(["swayidle", "-w", "timeout", "3", "wlopm --off '*'", "resume", "wlopm --on '*'; kill $PPID"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            print("Screen sleep:", error)
        while shutil.which("swayidle"):
            state = self.state()
            minutes = state["screen"] if state["on"] else self.rest
            if any(until > time.monotonic() for what, until in self.held.items() if (self.choices or {}).get(what, True) and (what == "video" or not state["on"])):
                minutes = 0                                   # To save power, only a video that is playing counts
            try:
                with self.lock:
                    ended = self.child and self.child.poll() is not None
                    if ended or minutes != self.wait and not self.once:
                        self.begin(minutes)
            except (OSError, subprocess.SubprocessError) as error:
                print("Screen sleep:", error)
            time.sleep(3)

    def wake(self):
        """Something new to read."""
        with self.lock:
            if self.child and (self.choices or {}).get("wake", True):
                self.begin(self.wait)


class Screen:
    """Opens the kit's page full screen when the desktop starts, and keeps a small tab at the left edge while that page
    is in front. The tab works over anything the browser shows, such as a PDF or an error page."""

    def __init__(self):
        self.started = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "kit-screen-started")      # Gone after signing out or a restart
        self.full, self.asks, self.buttons = None, [], {}
        self.sees = False                                     # Whether the desktop lets this program change windows
        self.back, self.hidden = None, 0                      # The page to make full screen again once the on-screen keyboard is gone
        try:
            self.keyboard = Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, OSK, "/" + OSK.replace(".", "/"), OSK, None)
        except GLib.Error:
            self.keyboard = None
        self.window = overlay("Survival Kit screen", (0,), 0)
        box = Gtk.Box(spacing=0)
        self.window.add(box)
        self.tab = Gtk.Button(label="❯")
        self.tab.get_accessible().set_name("Kit Home and full screen")
        self.tab.get_style_context().add_class("edge")
        self.tab.connect("clicked", lambda _: self.open(True))
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.card.get_style_context().add_class("card")
        for name, work in (("home", "Kit Home"), ("keys", "Keyboard"), ("size", ""), ("power", "Power"), ("shut", "Close")):
            button = Gtk.Button(label=work)
            button.connect("clicked", lambda _, n=name: self.press(n))
            self.card.pack_start(button, False, False, 0)
            self.buttons[name] = button
        self.buttons["keys"].set_no_show_all(not (self.keyboard and shutil.which("squeekboard")))
        self.ask = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.ask.get_style_context().add_class("card")
        self.words = Gtk.Label(xalign=0)
        self.words.set_line_wrap(True)
        self.words.set_max_width_chars(26)
        self.ask.pack_start(self.words, False, False, 0)
        self.choices = [Gtk.Button(label=text) for text in ("Low power mode", "Shut down", "Restart", "Cancel")]
        for button, work in zip(self.choices, ("low", "shutdown", "restart", "")):
            button.connect("clicked", lambda _, w=work: self.power("normal" if w == "low" and Saver.state()["on"] else w))
            self.ask.pack_start(button, False, False, 0)
        box.pack_start(self.tab, False, False, 0)
        box.pack_start(self.card, False, False, 0)
        box.pack_start(self.ask, False, False, 0)
        box.show_all()
        self.ask.hide()
        self.closing = 0
        self.open(False)
        Thread(target=self.watch, daemon=True).start()

    def open(self, on):
        self.tab.set_visible(not on)
        self.card.set_visible(on)
        self.ask.hide()
        self.window.resize(1, 1)
        self.later(12 if on else 0)
        return False

    def later(self, seconds):
        """Closes the card by itself, counted from the last touch."""
        if self.closing:
            GLib.source_remove(self.closing)
        self.closing = GLib.timeout_add_seconds(seconds, self.over) if seconds else 0

    def over(self):
        self.closing = 0
        return self.open(False)

    def power(self, what):
        """The second touch. Cancel, a wait, or a touch elsewhere changes nothing."""
        if not what:
            self.open(False)
            return
        self.tell({"restart": "Restarting…", "low": "Saving power…", "normal": "Back to normal…"}.get(what, "Shutting down. Unplug the kit when its light is red or off."), 60)

        def send():
            try:
                urlopen(Request(SITE + "/mesh/power", json.dumps({"action": what}).encode(), {"Content-Type": "application/json", "X-Kit-Mesh-Request": "1"}), timeout=90).close()
                if what in ("low", "normal"):
                    GLib.idle_add(self.tell, "Low power mode is on. Messages, maps, and Wi-Fi keep working." if what == "low" else "Low power mode is off.", 6)
            except HTTPError as error:
                try:
                    why = clean(json.loads(error.read(4000))["error"], 200)
                except (ValueError, KeyError, TypeError):
                    why = "The kit could not do that."
                GLib.idle_add(self.tell, why, 15)
            except (OSError, ValueError):
                GLib.idle_add(self.tell, "The kit did not answer. Try again.", 15)
        Thread(target=send, daemon=True).start()

    def tell(self, text, seconds):
        self.words.set_text(text)
        for button in self.choices:
            button.hide()
        self.window.resize(1, 1)
        self.later(seconds)
        return False

    def press(self, name):
        if name == "power":
            self.card.hide()
            self.words.set_text("Low power mode is " + ("on" if Saver.state()["on"] else "off") + ".\n\nRestart and shut down cut everyone off. Shut the kit down before you unplug it.")
            self.choices[0].set_label("Turn low power off" if Saver.state()["on"] else "Turn low power on")
            for button in self.choices:
                button.show()
            self.ask.show()
            self.window.resize(1, 1)
            self.later(20)
            return
        self.open(False)
        if name != "shut":
            self.asks.append(name)

    def draw(self, front, wide):
        self.buttons["size"].set_label("Leave full screen" if wide else "Full screen")
        self.window.show() if front else self.window.hide()
        return False

    def typing(self):
        """True while the on-screen keyboard shows. The desktop would hide it behind a full-screen window."""
        shown = self.keyboard and self.keyboard.get_name_owner() and self.keyboard.get_cached_property("Visible")
        return bool(shown and shown.get_boolean())

    def visit(self, path):
        """A page that a popup points to."""
        if self.sees:
            self.asks.append(path)
        else:
            subprocess.Popen(kit_screen.opener(path=path), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def keys(self):
        """Show or hide the on-screen keyboard, starting it if needed."""
        show = not self.typing()
        if not self.keyboard.get_name_owner():
            subprocess.Popen(["squeekboard"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(20):
                time.sleep(.25)
                if self.keyboard.get_name_owner():
                    break
        try:
            self.keyboard.call_sync("SetVisible", GLib.Variant("(b)", (show,)), Gio.DBusCallFlags.NONE, 3000, None)
        except GLib.Error as error:
            print("On-screen keyboard:", error.message)

    def home(self, desk, page):
        """Open the kit's first page. An installed page opens in a new window, which then replaces the old one."""
        kit = [w for w, other in desk.windows.items() if other.get("kit") and w != page]
        if kit and not desk.windows[page].get("kit"):          # The kit's page is still open behind this window
            desk.change(kit[0], kit_screen.ACTIVATE)
            return
        self.page(desk, page, "/", True)

    def page(self, desk, page, path, replace):
        """Open a page of the kit in a new window, as large as the one in front."""
        old, about = set(desk.windows), dict(desk.windows[page]) if page else {"app": "chromium", "states": ()}
        subprocess.Popen(kit_screen.opener(about["app"], path), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            time.sleep(.25)
            desk.wait()
            new = [w for w, other in desk.windows.items() if w not in old and other["app"].lower().startswith(kit_screen.BROWSERS)]
            if new:
                if 3 in about["states"]:
                    desk.change(new[0], kit_screen.FULL)
                desk.change(new[0], kit_screen.ACTIVATE)
                if replace and page in desk.windows:
                    desk.change(page, kit_screen.CLOSE)
                return

    def watch(self):
        end = time.monotonic() + 240                          # A page opened by hand later keeps its size
        while True:
            desk = None
            try:
                desk = kit_screen.Windows()
                self.sees = True
                while True:
                    desk.wait()
                    page = desk.page()                        # Or a browser window that the page opened, such as a PDF
                    page = page and next((w for w, about in desk.windows.items() if 2 in about["states"] and about["app"].lower().startswith(kit_screen.BROWSERS)), page)
                    states = desk.windows[page]["states"] if page else ()
                    if self.full is not None and not os.path.exists(self.started) and (page or time.monotonic() > end):
                        if page and self.full:
                            time.sleep(1)                     # Let it finish opening
                            desk.change(page, kit_screen.FULL)
                        open(self.started, "w").close()
                        continue
                    if self.asks:
                        ask = self.asks.pop(0)
                        if ask == "keys":
                            self.keys()
                        elif ask.startswith("/"):
                            self.page(desk, page, ask, False)
                        elif page and ask == "home":
                            self.home(desk, page)
                        elif self.back:
                            self.back = None                  # Out of full screen for the keyboard already: stay out
                        elif page:
                            desk.change(page, kit_screen.WINDOW if 3 in states else kit_screen.FULL)
                        continue
                    typing = self.typing()
                    if typing:
                        self.hidden = time.monotonic()
                        if page and 3 in states:
                            self.back = page
                            desk.change(page, kit_screen.WINDOW)
                    elif self.back and time.monotonic() > self.hidden + 2:      # Not while it only blinks
                        if self.back in desk.windows:
                            desk.change(self.back, kit_screen.FULL)
                        self.back = None
                    GLib.idle_add(self.draw, bool(page) and 2 in states and 1 not in states, 3 in states or bool(self.back))
                    for _ in range(10):
                        if self.asks or self.typing() != typing:
                            break
                        time.sleep(.1)
            except (OSError, KeyError):
                self.sees = False
                GLib.idle_add(self.draw, False, False)
                time.sleep(5)
            finally:
                if desk:
                    desk.close()


class Popups:
    saver = None

    def __init__(self, screen):
        self.screen = screen
        self.link, self.last_sound, self.cards = None, 0, []
        style = Gtk.CssProvider()
        style.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.window = overlay("Survival Kit messages", (1, 2), 12)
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
        if "full" in event or "rest" in event or "awake" in event:
            if "full" in event:
                self.screen.full = bool(event["full"])
            if self.saver and "rest" in event:
                self.saver.rest, self.saver.choices = int(event["rest"]), dict(event.get("screen") or {})
            if self.saver and "awake" in event:
                self.saver.held[event["awake"]] = time.monotonic() + HELD
            return False
        network = str(event.get("network", ""))               # A network question stays until it is answered, dismissed, or gone
        gone = event.get("gone") or network
        for card in [c for c in self.cards if gone and c.network == gone]:
            self.close(card)
        if "gone" in event:
            return False
        if self.saver:
            Thread(target=self.saver.wake, daemon=True).start()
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
            button("Open", lambda: self.screen.visit(event.get("link") or ("/mesh/" if event["public"] else "/manager/mesh/")))
            button("Mute 1 hour", lambda: self.tell(mute=60))
            button(event.get("off") or "Mute channel", lambda: self.tell(off=event["key"]))
        if network:
            button("Choose", lambda: (self.tell(dismiss=network), self.screen.visit("/manager/network/")))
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
    popups = Popups(Screen())
    popups.saver = Saver()
    Thread(target=popups.follow, daemon=True).start()
    Gtk.main()
