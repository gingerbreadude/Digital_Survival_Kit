"""Opens the kit's page on the kit's own screen. After a start it shows a loading screen until the kit answers.

  kit_home.py          wait for the kit, then open its page
  kit_home.py adopt    let the icons and the automatic start of this person use it, instead of a plain address that the browser marks "Not secure"
  kit_home.py undo     put those files back"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event, Thread
import time
from urllib.request import urlopen

import kit_screen

ASK = os.environ.get("KIT_HOME_ASK", kit_screen.HOME + "/")
SLOW, LONG = float(os.environ.get("KIT_HOME_SLOW", "20")), float(os.environ.get("KIT_HOME_LONG", "90"))      # Seconds until it says so, and until it offers a choice
PLACES = ("~/.config/autostart", "~/Desktop", "~/.local/share/applications")
KEEP = Path(os.path.expanduser("~/.local/share/kit-home"))
START = "/usr/bin/python3 /opt/kit-mesh/kit_home.py"
CSS = b"""
window{background:#101820}
label{color:#eef5f2;font-size:19px}
.big{font-size:32px;font-weight:bold}
spinner{color:#97d8b1}
button{background:#1d2830;color:#eef5f2;border:1px solid #41525c;border-radius:9px;padding:12px 20px;font-size:17px;box-shadow:none;text-shadow:none}
"""


def ready():
    try:
        with urlopen(ASK, timeout=4) as answer:
            return answer.status == 200
    except (OSError, ValueError):
        return False


def browsers():
    """The numbers of the open browser windows that have something to show."""
    desk = kit_screen.Windows()
    try:
        return {w for w, about in desk.windows.items() if about["app"].lower().startswith(kit_screen.BROWSERS) and about["title"]}
    finally:
        desk.close()


def launch():
    """Open the page. Returns once its window is there, so nothing else shows in between."""
    try:
        count = len(browsers())
    except OSError:
        count = None
    subprocess.Popen(kit_screen.opener(), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        time.sleep(.5)
        try:
            if count is None or len(browsers()) > count:
                break
        except OSError:
            break
    time.sleep(1.5)                                           # It draws its first page


def wait(go, say):
    """Ask until the kit answers, or until somebody chooses to open the page anyway."""
    began, told = time.monotonic(), 0
    while not ready() and not go.is_set():
        passed = time.monotonic() - began
        if passed > LONG and told < 2:
            told = 2
            say("The kit has not answered yet. It keeps trying.", True)
        elif passed > SLOW and told < 1:
            told = 1
            say("This can take a minute or two after a restart.", False)
        go.wait(1)
    say("Opening the home page", False)
    launch()


def show():
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    if not Gdk.Screen.get_default():
        raise OSError("no screen")
    style = Gtk.CssProvider()
    style.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    window, go = Gtk.Window(title="Starting the kit"), Event()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    wheel, title, words = Gtk.Spinner(), Gtk.Label(label="Starting the kit…"), Gtk.Label(label="The home page opens by itself.")
    wheel.set_size_request(64, 64)
    title.get_style_context().add_class("big")
    words.set_line_wrap(True)
    row = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
    for text, work in (("Open anyway", go.set), ("Close", Gtk.main_quit)):
        button = Gtk.Button(label=text)
        button.connect("clicked", lambda _, w=work: w())
        row.pack_start(button, False, False, 0)
    for item in (wheel, title, words, row):
        box.pack_start(item, False, False, 0)
    window.add(box)
    window.connect("destroy", lambda _: Gtk.main_quit())
    window.set_default_size(800, 480)
    window.fullscreen()
    window.show_all()
    row.hide()
    wheel.start()

    def say(text, choice):
        def now():
            words.set_text(text)
            row.set_visible(choice)
            return False
        GLib.idle_add(now)

    def work():
        try:
            wait(go, say)
        finally:
            GLib.idle_add(Gtk.main_quit)
    Thread(target=work, daemon=True).start()
    Gtk.main()


def adopt():
    """Only files that open the kit's own page in Chromium. The old ones are kept."""
    for place in PLACES:
        for file in sorted(Path(os.path.expanduser(place)).glob("*.desktop")):
            try:
                lines = file.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            about = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
            runs, name = about.get("Exec", ""), about.get("Name", "").lower()
            if "chrom" not in runs.split(" ")[0] or "survival kit" not in name or not ("--app-id=" in runs or "--app=http://localhost/" in runs or "--app=http://127.0.0.1/" in runs):
                continue
            kept = KEEP / Path(place).name / file.name
            kept.parent.mkdir(parents=True, exist_ok=True)
            if not kept.exists():
                shutil.copy2(file, kept)
            draft = file.with_name("." + file.name + ".new")
            draft.write_text("\n".join("Exec=" + START if line.startswith("Exec=") else line for line in lines if not line.startswith("StartupWMClass=")) + "\n", encoding="utf-8")
            shutil.copymode(file, draft)
            draft.replace(file)
            print("Opens with the loading screen:", file)


def undo():
    for place in PLACES:
        for kept in (KEEP / Path(place).name).glob("*.desktop"):
            file = Path(os.path.expanduser(place)) / kept.name
            if file.exists() and START in file.read_text(encoding="utf-8", errors="replace"):
                shutil.copy2(kept, file)


if __name__ == "__main__":
    if sys.argv[1:] == ["adopt"]:
        adopt()
    elif sys.argv[1:] == ["undo"]:
        undo()
    else:
        try:
            show()
        except (ImportError, OSError, ValueError) as error:       # No loading screen: still open the page
            print("Loading screen:", error)
            wait(Event(), lambda *_: None)
