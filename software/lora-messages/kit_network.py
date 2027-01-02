"""Who can open the kit on each network: reads what the root helper found, and passes on an admin's choice."""
import ipaddress
import json
import logging
import os
from pathlib import Path
import subprocess
from threading import Lock
import time

STATUS = Path(os.environ.get("KIT_NETWORK_STATUS", "/run/kit-network/status.json"))
REQUEST = Path(os.environ.get("KIT_NETWORK_REQUEST", "/run/kit-mesh/network-request.json"))
START = os.environ.get("KIT_NETWORK_START", "systemctl start --no-ask-password kit-network.service").split()
log = logging.getLogger("kit-mesh.network")
handing = Lock()


def hand(request, path, start, sorry):
    """Gives one request to a root helper and waits for it. The helper checks everything again."""
    with handing:
        draft = path.with_suffix(".new")
        draft.unlink(missing_ok=True)
        with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump(request, stream)
        draft.replace(path)
        try:
            done = subprocess.run(start, capture_output=True, text=True, timeout=70)
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("%s %s", sorry, type(error).__name__)
            raise ValueError(sorry) from None
        finally:
            path.unlink(missing_ok=True)
    if done.returncode:
        log.warning("%s %s", sorry, done.stderr.strip()[:200])
        raise ValueError(sorry + " Nothing was changed.")
HOTSPOTS = ("10.42.0.0/16", "192.168.42.0/24")      # NetworkManager's own choice, and the one the installer sets up
HOTSPOT = "192.168.42.1" if os.path.exists("/etc/survival-kit/hotspot-dns.conf") else "10.42.0.1"


class Network:
    def __init__(self, alerts):
        self.alerts, self.shown, self.dismissed, self.asking = alerts, {}, set(), Lock()
        alerts.dismiss = self.dismiss

    def state(self):
        try:
            return json.loads(STATUS.read_text())
        except (OSError, ValueError):
            return {"networks": [], "others": [], "hotspot": False, "new": "ask", "known": "keep", "missing": True}

    @staticmethod
    def key(net):
        return f'{net["id"]}-{net["since"]}'

    def waiting(self, state=None):
        """The first network nobody has decided about."""
        state = state or self.state()
        net = next((n for n in state["networks"] if n["waits"]), None)
        return net and {"key": self.key(net), "id": net["id"], "name": net["name"], "kind": net["kind"], "address": net["address"], "hotspot": state["hotspot"],
                        "known": net["known"], "mode": net["mode"], "only": net["only"]}

    @staticmethod
    def through(state, visitor):
        """The network this visitor comes in by, or None on the kit itself and its hotspot."""
        try:
            address = ipaddress.ip_address(visitor)
        except ValueError:
            return None
        address = getattr(address, "ipv4_mapped", None) or address
        nets = state["networks"]
        if address.is_loopback or any(n["address"] == str(address) for n in nets):
            return None
        for net in nets:
            if any(address in ipaddress.ip_network(s) for s in net["subnets"]):
                return net["id"]
        if state["hotspot"] and address.version == 4 and any(address in ipaddress.ip_network(n) for n in HOTSPOTS):
            return None
        return next((n["id"] for n in nets if n["router"]), None)            # From another network, by way of a router

    def view(self, visitor):
        state = self.state()
        return {**state, "ask": self.waiting(state), "yours": self.through(state, visitor), "you": visitor}

    def choose(self, visitor, wanted):
        action, only = wanted.get("action"), wanted.get("only") or []
        request = {"action": action, "id": str(wanted.get("id", ""))[:40]}
        state = self.state()
        if action == "set":
            if wanted.get("mode") not in ("serve", "use") or not isinstance(only, list) or len(only) > 32:
                raise ValueError("Choose whether to serve the kit there.")
            limits = []
            for line in only:
                try:
                    limits.append(ipaddress.ip_network(str(line).strip()[:50], strict=False))
                except ValueError:
                    raise ValueError(f"“{str(line)[:50]}” is not an address or a range. Use one like 192.168.1.20 or 192.168.1.0/24.") from None
            if wanted["mode"] == "serve" and limits and self.through(state, visitor) == request["id"]:
                if not any(ipaddress.ip_address(visitor) in n for n in limits if n.version == ipaddress.ip_address(visitor).version):
                    raise ValueError(f"Your own device ({visitor}) is not in that list, so you would lock yourself out. Add it, or make this change on the kit’s own screen.")
            request.update(mode=wanted["mode"], only=[str(n) for n in limits], ssh=wanted.get("ssh") is not False)
        elif action == "habits":
            request.update(new=str(wanted.get("new"))[:10], known=str(wanted.get("known"))[:10])
        elif action not in ("forget", "keep"):
            raise ValueError("Unknown action.")
        hand(request, REQUEST, START, "The kit could not change its network rules.")

    def link(self, key, on):
        """Lets linked kits find this one on a network, or not. Its pages stay as they are there."""
        if key not in {n["id"] for n in self.state()["networks"]}:
            raise ValueError("The kit is not on that network any more.")
        hand({"action": "kits", "id": key, "on": bool(on)}, REQUEST, START, "The kit could not change its network rules.")

    def connect(self):
        """What a phone needs to join the kit: its Wi-Fi, then its address."""
        answer = REQUEST.with_name("wifi.json")
        with self.asking:
            answer.unlink(missing_ok=True)
            hand({"action": "wifi"}, REQUEST, START, "The kit could not read its Wi-Fi settings.")
            try:
                wifi = json.loads(answer.read_text())
            except (OSError, ValueError):
                raise ValueError("The kit could not read its Wi-Fi settings.") from None
            finally:
                answer.unlink(missing_ok=True)
        state = self.state()
        safe = lambda text: "".join("\\" + c if c in '\\;,:"' else c for c in text)
        result = {"on": state["hotspot"], "networks": [{"name": n["name"], "url": f'http://{n["address"]}/'} for n in state["networks"]
                                                        if n["mode"] == "serve" and not n["waits"] and n["address"] and ":" not in n["address"]]}
        if wifi.get("ssid"):
            password = wifi["password"]
            result.update(ssid=wifi["ssid"], password=password, url=f'http://{wifi["address"]}/',
                          join=f'WIFI:T:{"WPA" if password else "nopass"};S:{safe(wifi["ssid"])};' + (f"P:{safe(password)};" if password else "") + ("H:true;" if wifi["hidden"] else "") + ";")
        return result

    def tick(self):
        """Keeps one popup on the kit's own screen until it is dismissed, answered, or the network is gone."""
        ask = self.waiting()
        key = ask and ask["key"]
        for old in [k for k in self.shown if k != key]:
            self.alerts.push({"gone": old})
            del self.shown[old]
        if not ask or key in self.dismissed:
            return
        screens = {id(c) for c in self.alerts.clients}
        if screens - self.shown.get(key, set()):                             # Also after the screen signs in again
            self.alerts.push({"network": key, "key": "", "public": False, "sound": self.alerts.choices()["sound"], "where": "Known network" if ask["known"] else "New network", "name": ask["name"],
                              "body": "The kit is connected, but people on this network cannot open it. Open it to everyone there, or keep the current settings?"
                              + ("" if ask["hotspot"] or ask["kind"] != "wifi" else " The kit’s own hotspot is off while it uses this Wi-Fi.")})
        self.shown[key] = screens

    def dismiss(self, key):
        self.dismissed = {*list(self.dismissed)[-20:], str(key)[:60]}

    def run(self):
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("Network popup")
            time.sleep(3)


class Https:
    """Passes an admin's HTTPS choices to the root helper. The helper leaves the reason for a refusal in its result file."""
    REQUEST = Path(os.environ.get("KIT_HTTPS_REQUEST", "/run/kit-mesh/https-request.json"))
    RESULT = Path(os.environ.get("KIT_HTTPS_RESULT", "/run/kit-https/result.json"))
    START = os.environ.get("KIT_HTTPS_START", "systemctl start --no-ask-password kit-https-set.service").split()

    def choose(self, wanted):
        action = wanted.get("action")
        if action not in ("own", "given", "off", "name", "upload", "renew", "links"):
            raise ValueError("Unknown action.")
        request = {"action": action}
        if action == "links":
            rules = wanted.get("rules")
            if not isinstance(rules, dict):
                raise ValueError("Unknown choice.")
            request["rules"] = {k: rules[k] for k in ("plain", "private", "warn", "hotspot") if isinstance(rules.get(k), (str, bool))}
        if action == "name":
            request["name"] = str(wanted.get("name", "")).strip().lower()[:200]
        elif action == "upload":
            request.update(pem=str(wanted.get("pem", ""))[:60000], private=wanted.get("private") is True)
        began = time.time()
        try:
            hand(request, self.REQUEST, self.START, "The kit could not change its HTTPS setup.")
        except ValueError as error:
            try:
                if self.RESULT.stat().st_mtime >= began - 2:
                    raise ValueError(json.loads(self.RESULT.read_text())["said"][:300]) from None
            except (OSError, KeyError, json.JSONDecodeError):
                pass
            raise error
