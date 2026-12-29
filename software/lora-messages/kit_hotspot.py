"""The kit's Wi-Fi hotspot, as the Messages service sees it, and a LoRa radio that is connected to it."""
import json
import logging
import os
from pathlib import Path
import re
import socket
import subprocess
import time

from meshtastic.tcp_interface import TCPInterface

LOGIN = Path(os.environ.get("KIT_HOTSPOT_LOGIN", "/run/kit-hotspot/login.json"))
MOVED = Path(os.environ.get("KIT_HOTSPOT_MOVED", "/etc/kit-mesh/hotspot-2ghz"))
PORT = int(os.environ.get("KIT_MESH_TCP", "4403"))
PATHS = {**os.environ, "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}
log = logging.getLogger("kit-mesh")


class Hotspot:
    def __init__(self):
        self.seen, self.at = (None, None), 0

    @staticmethod
    def iw(*words):
        try:
            return subprocess.run(["iw", "dev", *words], capture_output=True, text=True, env=PATHS, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def look(self):
        """(network device, "2.4" or "5") of the running hotspot."""
        if time.monotonic() - self.at > 2:
            self.seen = (None, None)
            for block in self.iw().split("Interface ")[1:]:
                channel = re.search(r"channel (\d+) \((\d+) MHz\)", block)
                if "type AP" in block and channel:
                    self.seen = (block.split()[0], "2.4" if int(channel[2]) < 3000 else "5")
            self.at = time.monotonic()
        return self.seen

    def band(self):
        return self.look()[1]

    def moved(self):
        """True while the kit has moved a 2.4 GHz hotspot out of Bluetooth's way."""
        return MOVED.exists()

    def do(self, action):
        """Ask the root helper. It accepts only its own fixed actions."""
        try:
            done = subprocess.run(["systemctl", "start", "--no-ask-password", f"kit-hotspot@{action}.service"],
                                  capture_output=True, text=True, env=PATHS, timeout=100)
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("Hotspot %s: %s", action, type(error).__name__)
            return False
        finally:
            self.at = 0
        if done.returncode:
            log.warning("Hotspot %s failed: %s", action, done.stderr.strip()[:200])
        return done.returncode == 0

    def login(self):
        """(name, password) of the hotspot, for a radio that will join it."""
        if not self.do("share"):
            raise ValueError("The kit could not prepare its Wi-Fi for the radio.")
        try:
            saved = json.loads(LOGIN.read_text())
        except (OSError, ValueError):
            raise ValueError("The kit could not read its own Wi-Fi settings.") from None
        finally:
            self.do("done")
        if not 8 <= len(saved["psk"]) <= 63 or not saved["ssid"]:
            raise ValueError("The kit’s Wi-Fi needs a normal password before a radio can join it.")
        return saved["ssid"], saved["psk"]

    def radios(self, wanted):
        """{node id: address} for the wanted radios on the hotspot. A radio's id is the end of its Wi-Fi address."""
        device = self.look()[0]
        if not device or not wanted:
            return {}
        here = {}
        for mac in re.findall(r"^Station ([0-9a-f:]{17})", self.iw(device, "station", "dump"), re.M):
            node = "!" + mac.replace(":", "")[4:]
            if node in wanted:
                here[mac] = node
        if not here:
            return {}
        found = self.addresses(device, here)
        if len(found) < len(here):
            self.wake(device)
            time.sleep(1)
            found = self.addresses(device, here)
        return found

    @staticmethod
    def addresses(device, here):
        rows = [line.split() for line in Path("/proc/net/arp").read_text().splitlines()[1:]]
        return {here[r[3]]: r[0] for r in rows if len(r) == 6 and r[5] == device and r[2] != "0x0" and r[3] in here}

    def wake(self, device):
        """Send a byte to every address on the hotspot, so the kit learns who has which."""
        try:
            text = subprocess.run(["ip", "-4", "-o", "addr", "show", device], capture_output=True, text=True, env=PATHS, timeout=5).stdout
            base = re.search(r"inet (\d+\.\d+\.\d+)\.\d+/24", text)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                for last in range(2, 255) if base else ():
                    try:
                        sender.sendto(b"\0", (f"{base[1]}.{last}", 9))
                    except OSError:
                        pass
        except (OSError, subprocess.SubprocessError):
            pass


class NetworkInterface(TCPInterface):
    """A Meshtastic connection over Wi-Fi that ends when the link is lost, instead of retrying forever."""
    def __init__(self, address):
        super().__init__(address, portNumber=PORT, timeout=60)

    def myConnect(self):
        link = socket.create_connection((self.hostname, self.portNumber), timeout=8)
        link.settimeout(None)
        for option, value in ((socket.TCP_KEEPIDLE, 10), (socket.TCP_KEEPINTVL, 5), (socket.TCP_KEEPCNT, 3), (socket.TCP_USER_TIMEOUT, 25000)):
            link.setsockopt(socket.IPPROTO_TCP, option, value)
        link.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        self.socket = link

    def _reconnect(self):
        self._wantExit = True
        try:
            self._socket_shutdown()
        except OSError:
            pass
        raise OSError("The Wi-Fi connection was lost.")
