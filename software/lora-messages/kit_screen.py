"""Full screen for the kit's page on the kit's own screen. Speaks the desktop's window protocol directly, so nothing else needs installing.

  kit_screen.py            list the open windows
  kit_screen.py full|window|minimize    change the window that shows the kit's page"""
import os
import shlex
import shutil
import socket
import struct
import sys

MANAGER = b"zwlr_foreign_toplevel_manager_v1"
MINIMIZE, ACTIVATE, CLOSE, FULL, WINDOW = 2, 4, 5, 8, 9                   # Requests of a window
MINE = [os.path.expanduser("~/.config/autostart"), os.path.expanduser("~/.local/share/applications")]      # Where a browser keeps pages installed as apps
BROWSERS = ("chrom", "crx_", "firefox", "brave", "epiphany")

HOME = "http://localhost"                                                 # Chromium trusts this name, so it shows no "Not secure" bar. Nothing leaves the kit


def opener(app="chromium", path="/"):
    """The command that opens a page of the kit in a window of its own, in the browser that this window belongs to."""
    chromium = shutil.which("chromium") or shutil.which("chromium-browser")
    if chromium and app.lower().startswith(("chrom", "crx_")):
        return [chromium, "--app=" + HOME + path, "--start-maximized"]
    return path == "/" and installed(app) or ["xdg-open", HOME + path]


def installed(app):
    """The start command, if this window is the kit's page installed as an app. Then its title does not matter."""
    for folder in MINE:
        try:
            with open(os.path.join(folder, os.path.basename(app) + ".desktop"), encoding="utf-8") as file:
                lines = dict(line.rstrip("\n").split("=", 1) for line in file if "=" in line)
            if "survival kit" in lines.get("Name", "").lower():
                return [word for word in shlex.split(lines["Exec"]) if not word.startswith("%")]
        except (OSError, ValueError, KeyError):
            pass
    return None


class Windows:
    """The open windows, as {number: {title, app, states}}. States: 1 minimized, 2 active, 3 full screen."""

    def __init__(self):
        name = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
        self.link = socket.socket(socket.AF_UNIX)
        self.link.settimeout(5)
        self.link.connect(name if name.startswith("/") else os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), name))
        self.last, self.data, self.manager, self.seat, self.windows, self.known = 1, b"", 0, 0, {}, {}
        self.globals = []
        self.registry = self.new()
        self.send(1, 1, struct.pack("=I", self.registry))
        self.wait()
        for number, interface, version in self.globals:
            if interface == MANAGER and version >= 2:
                self.manager = self.bind(number, interface, min(version, 3))
            elif interface == b"wl_seat" and not self.seat:
                self.seat = self.bind(number, interface, 1)
        if not self.manager:
            raise OSError("This desktop does not let programs change windows.")
        self.wait()

    def new(self):
        self.last += 1
        return self.last

    def send(self, target, request, body=b""):
        self.link.sendall(struct.pack("=II", target, len(body) + 8 << 16 | request) + body)

    def bind(self, number, interface, version):
        mine, text = self.new(), interface + b"\0"
        self.send(self.registry, 0, struct.pack("=II", number, len(text)) + text.ljust(len(text) + 3 & ~3, b"\0") + struct.pack("=II", version, mine))
        return mine

    def wait(self):
        """Handle everything the desktop has said so far."""
        done = self.new()
        self.send(1, 0, struct.pack("=I", done))
        while True:
            while len(self.data) >= 8:
                target, word = struct.unpack("=II", self.data[:8])
                size = word >> 16
                if len(self.data) < size:
                    break
                body, self.data = self.data[8:size], self.data[size:]
                if target == done:
                    return
                self.hear(target, word & 0xffff, body)
            more = self.link.recv(65536)
            if not more:
                raise OSError("The desktop ended.")
            self.data += more

    @staticmethod
    def text(body):
        size = struct.unpack("=I", body[:4])[0]
        return body[4:3 + size].decode(errors="replace")

    def hear(self, target, event, body):
        if target == 1 and event == 0:
            raise OSError("The desktop refused: " + self.text(body[8:]))
        if target == self.registry and event == 0:
            number, size = struct.unpack("=II", body[:8])
            self.globals.append((number, body[8:7 + size], struct.unpack("=I", body[-4:])[0]))
        elif target == self.manager and event == 0:
            self.windows[struct.unpack("=I", body)[0]] = {"title": "", "app": "", "states": ()}
        elif target in self.windows:
            window = self.windows[target]
            if event == 0:
                window["title"] = self.text(body)
            elif event == 1:
                window["app"] = self.text(body)
            elif event == 4:
                window["states"] = struct.unpack(f"={len(body) // 4 - 1}I", body[4:])
            elif event == 6:
                del self.windows[target]
                self.send(target, 7)

    def page(self):
        """The window with the kit's page: a browser window that is or was showing the kit, the active one first."""
        for about in self.windows.values():
            about["kit"] = about.get("kit") or about["app"].lower().startswith(BROWSERS) and ("survival kit" in about["title"].lower() or bool(installed(about["app"])))
        fits = [w for w, about in self.windows.items() if about["kit"]]
        return max(fits, key=lambda w: (2 in self.windows[w]["states"], 3 in self.windows[w]["states"]), default=None)

    def change(self, window, request):
        self.send(window, request, struct.pack("=I", 0) if request == FULL else struct.pack("=I", self.seat) if request == ACTIVATE else b"")
        self.wait()

    def close(self):
        self.link.close()


if __name__ == "__main__":
    desk = Windows()
    if len(sys.argv) < 2:
        for number, about in desk.windows.items():
            print(about, "<- the kit's page" if number == desk.page() else "")
    elif desk.page() is None:
        sys.exit("The kit's page is not open.")
    else:
        desk.change(desk.page(), {"full": FULL, "window": WINDOW, "minimize": MINIMIZE}[sys.argv[1]])
