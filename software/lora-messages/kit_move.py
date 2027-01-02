"""Moving several radios to another LoRa speed, by radio, without leaving any behind.

Radios hear each other only on the same speed, so the order matters: a radio that passes messages on for another has to go after it, and the
kit's own radio goes last. The plan asks every radio first and changes nothing. Each step of the move is saved before it is taken, so a
power cut in the middle does not lose track of who is where. Only the speed changes: the region stays, because that is a legal matter."""
from base64 import b64decode
import json
import logging
from threading import Condition, Thread
import time

from meshtastic.protobuf import mesh_pb2, portnums_pb2
from pubsub import pub

from kit_remote import RESTART, Silent
from kit_setup import NARROW, PRESETS, SPEEDS, WIDE

log = logging.getLogger("kit-mesh.move")
TRACE_EVERY, TRACE_WAIT = 31, 60     # The radio refuses to trace a route more often than every 30 seconds
GOOD_FOR = 30 * 60                   # People carry radios around, so an old plan is worth little
HOME_WAIT = 180                      # For the kit's own radio to restart and connect again
UNKNOWN = 0xFFFFFFFF                 # A radio on the way that did not say who it is
ACTIVE = ("moving", "kit", "check")
GONE = ("moved", "unsure", "missing", "here")     # Was told to change


class Move:
    def __init__(self, remote):
        self.remote, self.radio, self.setup = remote, remote.radio, remote.setup
        self.heard, self.waiting, self.traced = Condition(), None, None
        pub.subscribe(self.on_trace, "meshtastic.receive.traceroute")

    # What is saved ------------------------------------------------------------------
    def plan(self):
        return json.loads(self.remote.setting("remote_move", "null") or "null")

    def save(self, plan):
        self.remote.set_setting("remote_move", json.dumps(plan))

    def mark(self, plan, radio, state):
        radio["state"] = state
        self.save(plan)

    def stage(self, plan, stage, note=""):
        plan.update(stage=stage, note=note, at=time.time())
        self.save(plan)

    def summary(self):
        plan = self.plan()
        if plan and plan["stage"] in ACTIVE and not (self.remote.busy() and self.remote.job["what"] == "move"):
            plan.update(stage="paused", note="The move was interrupted, for example by a restart of the kit. Select Continue: the kit first finds out where it stopped.")
        if plan and plan["stage"] == "planned" and time.time() - plan["at"] > GOOD_FOR:
            plan["stage"] = "stale"
        return plan

    # Finding the way ----------------------------------------------------------------
    def on_trace(self, packet, interface):
        try:
            with self.heard:
                wait = self.waiting
                if wait and interface is wait["iface"] and packet["decoded"].get("requestId") == wait["id"] and packet["from"] == wait["num"]:
                    wait["route"] = [n for n in packet["decoded"]["traceroute"]["raw"].route]
                    self.heard.notify_all()
        except Exception:
            log.exception("Could not read a route")

    def trace(self, radio_id):
        """The radios between the kit and this one, or None. Nobody signs this answer, so it only helps to choose the order."""
        if self.traced is not None:
            time.sleep(max(0, TRACE_EVERY - (time.monotonic() - self.traced)))
        with self.radio.lock:
            if not self.radio.iface or not self.radio.is_home():
                raise ValueError("The kit’s own radio is not connected.")
            iface = self.radio.iface
            with self.heard:
                packet = iface.sendData(mesh_pb2.RouteDiscovery(), destinationId=radio_id, portNum=portnums_pb2.PortNum.TRACEROUTE_APP, wantResponse=True)
                wait = self.waiting = {"iface": iface, "id": packet.id, "num": int(radio_id[1:], 16), "route": None}
        self.traced, end = time.monotonic(), time.monotonic() + TRACE_WAIT
        with self.heard:
            while wait["route"] is None and time.monotonic() < end:
                self.heard.wait(1)
            self.waiting = None
        return wait["route"]

    @staticmethod
    def order(radios):
        """Farthest first. Nobody goes while a radio that is still waiting depends on them."""
        left, done = list(radios), []
        far = lambda r: (-(r["hops"] or 0), r["snr"] if r["snr"] is not None else 99, r["name"].casefold())
        while left:
            free = [r for r in left if not any(r["id"] in other["via"] for other in left if other is not r)]
            done.append(min(free or left, key=far))        # Two that pass on for each other: then the farthest
            left.remove(done[-1])
        return done

    def name_of(self, radio_id, names):
        return names.get(radio_id) or radio_id

    def look(self, ids, preset):
        known, was = self.remote.known(), self.speed()
        names, radios = {n["id"]: n["name"] for n in self.radio.nodes()}, []
        names.update({i: e["name"] for i, e in known.items()})
        for number, radio_id in enumerate(ids, 1):
            name, head = known[radio_id]["name"], f"{number} of {len(ids)}: "
            self.remote.step(f"{head}asking {name}")
            row = {"id": radio_id, "name": name, "hops": None, "snr": None, "via": [], "traced": True, "state": "waiting"}
            radios.append(row)
            try:
                _, lora = self.remote.read_lora(radio_id)
            except Silent:
                row["state"] = "silent"
                continue
            row.update(self.remote.path.get(radio_id, {}))
            if self.remote.lora_view(lora)["preset"] != was:
                raise ValueError(f"{name} says it uses another LoRa speed than the kit’s own radio. Nothing was changed.")
            if row["hops"] != 0:                                # Heard directly means that nobody is in between
                self.remote.step(f"{head}finding the way to {name}. This can take a minute and a half")
                route = self.trace(radio_id)
                row["traced"] = route is not None
                row["via"] = [f"!{n:08x}" if n != UNKNOWN else "?" for n in route or []]
                row["hops"] = max(row["hops"] or 0, len(row["via"]))
        going = self.order([r for r in radios if r["state"] == "waiting"])
        if not going:
            raise ValueError("None of these radios answered, so there is nothing to move. Nothing was changed.")
        for row in radios:
            row["through"] = [self.name_of(i, names) if i != "?" else "an unknown radio" for i in row["via"]]
        moving = {r["id"] for r in going}
        stays = sorted({self.name_of(i, names) for r in going for i in r["via"] if i != "?" and i not in moving})
        plan = {"target": preset, "was": was, "tolerant": False, "radios": going + [r for r in radios if r["state"] == "silent"], "stays": stays, "home": self.radio.summary()["name"] or "The kit’s own radio"}
        self.stage(plan, "planned")
        return "The plan is ready. Nothing was changed yet."

    # The move -----------------------------------------------------------------------
    def speed(self):
        with self.radio.lock:
            if not self.radio.iface or not self.radio.is_home():
                raise ValueError("The kit’s own radio is not connected.")
            lora = self.radio.iface.localNode.localConfig.lora
            if not lora.use_preset or lora.modem_preset not in SPEEDS.values():
                raise ValueError("The kit’s own radio uses custom LoRa settings. Choose a normal speed for it first, under Radio settings.")
            return SPEEDS.Name(lora.modem_preset)

    def move_kit(self, preset):
        """The kit's own radio, by cable or Wi-Fi. Read again after its restart."""
        if self.speed() == preset:
            return
        self.remote.step("Changing the kit’s own radio")
        with self.radio.lock:
            self.setup.save(self.radio.my_id(), {"preset": preset})
            self.radio.restart()
        end = time.monotonic() + HOME_WAIT
        while time.monotonic() < end:
            time.sleep(3)
            if self.radio.resting:
                continue
            try:
                if self.speed() == preset:
                    time.sleep(5)
                    return
            except ValueError:
                continue
            break                                             # It is back, with its old speed
        raise ValueError("The kit’s own radio did not change its speed. Check that it is on and connected, then select Continue.")

    def order_one(self, plan, row):
        """True if the radio has left, or must have."""
        again = row["state"] == "sending"                      # The kit stopped right here
        for attempt in range(2):
            self.mark(plan, row, "sending")
            region = None
            try:
                _, lora = self.remote.read_lora(row["id"], 3)
                region = self.remote.lora_view(lora)["region"]
            except Silent:
                if attempt or again:                          # It was told before, and is not here any more
                    return self.mark(plan, row, "unsure") or True
                self.mark(plan, row, "missing" if plan["tolerant"] else "stuck")
                return False
            try:
                self.remote.change_lora(row["id"], region, plan["target"])
                return self.mark(plan, row, "moved") or True
            except Silent:
                self.mark(plan, row, "missing" if plan["tolerant"] else "stuck")
                return False
            except ValueError as error:                       # Sent, but not confirmed
                log.warning("%s: %s", row["id"], error)
                self.remote.step(f"{row['name']} did not confirm. Waiting to see if it left")
                time.sleep(RESTART + 10)
        try:
            self.remote.read_lora(row["id"])
        except Silent:
            return self.mark(plan, row, "unsure") or True
        self.mark(plan, row, "missing" if plan["tolerant"] else "stuck")
        return False

    def run(self):
        plan = self.plan()
        todo = [r for r in plan["radios"] if r["state"] in ("waiting", "sending", "stuck")]
        if todo:
            self.stage(plan, "moving")
            self.move_kit(plan["was"])
            for row in todo:
                if not self.order_one(plan, row) and not plan["tolerant"]:
                    gone = sum(r["state"] in GONE for r in plan["radios"])
                    self.stage(plan, "paused", f"{row['name']} did not answer or did not change, so the kit stopped. " + (f"{gone} {'radio has' if gone == 1 else 'radios have'} moved already. " if gone else "No radio has moved yet. ") + "The kit’s own radio is still on the old speed.")
                    return "The move is paused."
        self.stage(plan, "kit")
        self.move_kit(plan["target"])
        return self.verify(plan)

    def verify(self, plan):
        """Nearest first, because the far ones need them."""
        self.stage(plan, "check")
        rows = [r for r in reversed(plan["radios"]) if r["state"] in ("moved", "unsure", "missing")]
        if rows:
            self.remote.step("Giving the radios time to start")
            time.sleep(RESTART)
        for row in rows:
            self.remote.step(f"Checking that {row['name']} arrived")
            try:
                _, lora = self.remote.read_lora(row["id"], 3)
                entry = self.remote.known().get(row["id"], {})
                self.remote.keep(row["id"], moved=None, info={**entry["info"], **self.remote.lora_view(lora)} if entry.get("info") else None)
                self.mark(plan, row, "here")
            except Silent:
                self.mark(plan, row, "missing")
        here, lost = [r for r in plan["radios"] if r["state"] == "here"], [r["name"] for r in plan["radios"] if r["state"] == "missing"]
        note = f"{len(here)} of {len(here) + len(lost)} radios answered on the new speed." if lost else "All radios that moved answered on the new speed." if here else "Only the kit’s own radio changed its speed."
        self.stage(plan, "done", note + (" No answer yet from " + ", ".join(lost) + "." if lost else ""))
        return note

    # What the page asks for -----------------------------------------------------------
    def start(self, what, data):
        plan, work = self.summary(), None
        stage = plan["stage"] if plan else ""
        if what == "move-close":
            if stage == "paused" and any(r["state"] in GONE + ("sending",) for r in plan["radios"]):
                raise ValueError("Some radios have moved already. Continue, or bring them back first.")
            with self.remote.lock:
                if not self.remote.busy():
                    self.save(None)
            return
        if not self.radio.is_home():
            raise ValueError("Connect the kit’s own radio first. Other radios only listen to that one.")
        if what == "move-plan":
            if stage == "paused":
                raise ValueError("Finish the move that is paused first.")
            ids, preset, known = data.get("radios"), data.get("preset"), self.remote.known()
            if not isinstance(ids, list) or not 1 <= len(ids) <= 50 or not all(isinstance(i, str) and i in known for i in ids) or len(set(ids)) != len(ids):
                raise ValueError("Tick at least one radio from the list.")
            if any(b64decode(known[i]["admin"]) != self.remote.my_key() or known[i].get("erased") for i in ids):
                raise ValueError("One of these radios does not let the kit manage it any more.")
            region = self.radio.saved().get("region")
            if preset not in PRESETS or preset == self.speed() or preset in WIDE and region in [self.region(n) for n in NARROW]:
                raise ValueError("Choose another speed than the one in use.")
            work = lambda: self.look(ids, preset)
        elif what == "move-start":
            if stage != "planned":
                raise ValueError("Make a new plan first. This one is too old, or already used.")
            if str(data.get("typed", "")).strip().casefold() != "move":
                raise ValueError("Type MOVE to confirm this.")
            work = self.run
        elif what == "move-go" and stage == "paused":
            work = self.run
        elif what == "move-skip" and stage == "paused":
            stuck = next((r for r in plan["radios"] if r["state"] == "stuck"), None)
            if not stuck:
                raise ValueError("No radio is holding up the move. Select Continue.")
            work = self.run
            stuck["state"] = "left"
            self.save(plan)
        elif what == "move-back" and stage in ("paused", "done"):
            back = [r for r in plan["radios"] if r["state"] in GONE + ("sending",)]
            if not back:
                raise ValueError("No radio has moved, so there is nothing to bring back.")
            for row in back:
                row["state"] = "waiting"
            plan.update(target=plan["was"], was=plan["target"], tolerant=True, radios=back, back=True)
            self.stage(plan, "paused")
            work = self.run
        elif what in ("move-check", "move-find") and stage == "done":
            lost = [r for r in plan["radios"] if r["state"] == "missing"]
            if not lost:
                raise ValueError("No radio is missing.")
            if what == "move-find":                            # They may never have got the order: ask again where they were
                for row in lost:
                    row["state"] = "waiting"
                plan["tolerant"] = True
                self.stage(plan, "paused")
                work = self.run
            else:
                work = lambda: self.verify(plan)
        else:
            raise ValueError("That is not possible right now. Reload the page.")
        self.remote.launch({"id": "", "what": "move"}, work, self.stopped)

    def stopped(self, error):
        """The kit's own radio was the problem. What is saved says where everyone is."""
        plan = self.plan()
        if plan and plan["stage"] in ACTIVE:
            self.stage(plan, "paused", error)

    @staticmethod
    def region(name):
        from kit_remote import AREAS
        return AREAS.Value(name)
