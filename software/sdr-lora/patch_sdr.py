"""Adds SDR listening to the kit's files with small exact edits, so other changes to those files are kept.

  patch_sdr.py --mesh DIR    the Messages program, installed or as source
  patch_sdr.py --radio DIR   the radio page
Add --check to change nothing, or --undo to take the edits out again. Every file is checked before any is written."""
import os
from pathlib import Path
import sys

PANEL = '''<section class="panel" id="sdr" hidden><h2>Listen with the SDR</h2><p class="muted">Uses the SDR dongle as an extra Meshtastic receiver. It cannot send. What it hears on your channels appears on Messages and the map, marked “heard by the SDR”.</p>
<p id="sdr-state" role="status"></p><p id="sdr-heard" class="muted"></p><div class="mesh-row"><button id="sdr-toggle"></button><a class="mesh-button" id="sdr-page" href="/">Open the radio page</a></div>
<p class="muted">The dongle does one job at a time. When someone starts the radio page, listening here pauses, and it continues after they stop the receiver.</p></section>
'''
PANEL_BEFORE = PANEL                                      # As the first version of this update wrote it
PANEL = PANEL.replace("</p></section>", '''</p>
<div id="relay" hidden><h3>Pass on what the SDR hears</h3><p class="muted">Sends what the SDR hears on one channel to a channel of a connected radio, one way. Nothing passes until you link channels. Passed messages show the sender and start with [MT].</p>
<ul id="relay-links" class="mesh-links"></ul><p id="relay-need" class="muted"></p>
<form id="relay-form"><div class="mesh-row"><label>Heard on <select id="relay-source"></select></label><label>Pass to <select id="relay-to"></select></label></div>
<div class="mesh-checks"><label><input type="checkbox" id="relay-messages" checked> Pass messages</label><label><input type="checkbox" id="relay-places"> Pass locations</label></div>
<p id="relay-about" class="muted"></p><div class="mesh-row"><button class="primary">Link one way</button></div></form></div></section>''')
PANEL_LINKS = PANEL                                       # And the second version, with links from Meshtastic only
for before, now in (("Uses the SDR dongle as an extra Meshtastic receiver. It cannot send.", "Uses the SDR dongle as an extra Meshtastic or MeshCore receiver, one network at a time. It cannot send."),
                    ('<div class="mesh-row"><button id="sdr-toggle">', '<div class="mesh-row"><label>Listen to <select id="sdr-net"><option value="tastic">Meshtastic</option><option value="core">MeshCore</option></select></label><button id="sdr-toggle">'),
                    ("and start with [MT].</p>", "and start with [MT] or [MC].</p>")):
    assert PANEL.count(before) == 1
    PANEL = PANEL.replace(before, now)
PANEL_NETS = PANEL                                        # And the third, before "Listen on LoRa" and its lock
for before, now in (('<label>Listen to <select id="sdr-net">', '<label>Listen <select id="sdr-mode"><option value="auto">When no LoRa radio is connected</option><option value="on">Always</option><option value="off">Never</option></select></label><label>Network <select id="sdr-net">'),
                    ('<button id="sdr-toggle"></button>', '<button id="sdr-now" class="primary">Listen on LoRa</button>'),
                    ('<p class="muted">The dongle does one job at a time. When someone starts the radio page, listening here pauses, and it continues after they stop the receiver.</p>',
                     '<p class="muted">The dongle does one job at a time. When someone starts the radio page, listening here pauses, and it continues after they stop the receiver. Lock LoRa listening to prevent that.</p><p id="sdr-lock-state"></p><div class="mesh-row"><button id="sdr-lock"></button></div>')):
    assert PANEL.count(before) == 1
    PANEL = PANEL.replace(before, now)
SHOW = '''function showSdr() {
  const s = data.sdr;
  $("sdr").hidden = !s.ready && !s.on;
  $("sdr-toggle").textContent = s.on ? "Stop listening" : "Start listening";
  $("sdr-toggle").classList.toggle("primary", !s.on);
  $("sdr-page").hidden = s.state !== "radio";
  $("sdr-page").href = "http://" + location.hostname + ":8092/";
  const text = {off:"Off.", starting:"Starting…", listening:"Listening on " + s.mhz + " MHz.", radio:"Paused: the radio page is using the dongle.",
    missing:"The SDR dongle is not plugged in."}[s.state] || s.problem;
  if ($("sdr-state").textContent !== text) $("sdr-state").textContent = text;
  $("sdr-state").classList.toggle("mesh-warn", ["missing", "error"].includes(s.state));
  $("sdr-heard").textContent = !s.on ? "" : s.packets ? "Last hour: " + s.packets + (s.packets === 1 ? " packet" : " packets") + " from " + s.senders + (s.senders === 1 ? " radio" : " radios") +
    ", " + s.readable + " readable with the kit’s channels. Last one " + ago(s.last) + "." : "No packets in the last hour.";
}
'''
SHOW_BEFORE = SHOW
SHOW = SHOW[:-2] + '''  showRelay();
}
function showRelay() {
  const s = data.sdr, label = c => c.name + (c.public ? " (public)" : ""), named = c => c.net !== "core" || c.name.includes("(MeshCore)") ? label(c) : c.name + " (MeshCore" + (c.public ? ", public)" : ")");
  const can = s.sources.length > 0 && data.channels.length > 0;
  $("relay").hidden = !s.on && !s.links.length;
  $("relay-form").hidden = !can;
  $("relay-need").hidden = can;
  $("relay-need").textContent = !s.sources.length ? "Start listening to link channels." : "Connect a radio to pass messages to.";
  options($("relay-source"), s.sources.map(c => [c.conv, label(c)]));
  options($("relay-to"), data.channels.filter(c => c.conv !== $("relay-source").value).map(c => [c.conv, named(c)]));
  relayAbout();
  const signature = JSON.stringify([s.links, s.state]);
  if ($("relay-links").dataset.drawn === signature) return;
  $("relay-links").dataset.drawn = signature;
  $("relay-links").replaceChildren(...s.links.map(l => {
    const item = element("li"), about = element("div"), row = element("div", undefined, "mesh-row"), to = l.to.slice(4).replace(" (MeshCore)", "") + (l.net === "core" ? " (MeshCore)" : ""), title = l.source.slice(4) + " → " + to;
    about.append(element("strong", title), element("div", [l.doubled ? "Not used: these channels are linked both ways above" : !l.ready ? "Paused until the radio with " + to + " is connected" : s.state !== "listening" ? "Paused while the SDR is not listening" : "Working",
      l.mixed ? "public and private mixed" : "", l.skipped ? l.skipped + " not passed on in the last hour, to keep the air clear" : ""].filter(Boolean).join(" · "), "muted"));
    for (const [what, text] of [["messages", " Messages"], ["places", " Locations"]]) {
      const tick = element("label"), box = element("input");
      box.type = "checkbox"; box.checked = l[what]; box.disabled = what === "places" && l.mixed;
      box.setAttribute("aria-label", "Pass" + text.toLowerCase() + " from " + l.source.slice(4) + " to " + to);
      box.onchange = () => act(() => post(base + "sdr-link", {action:"change", id:l.id, what, on:box.checked}));
      tick.append(box, text); row.append(tick);
    }
    const drop = element("button", "Unlink");
    drop.setAttribute("aria-label", "Unlink " + title);
    drop.onclick = () => confirm("Stop passing what the SDR hears on " + l.source.slice(4) + " to " + to + "?") && act(() => post(base + "sdr-link", {action:"unlink", id:l.id}));
    row.append(drop); item.append(about, row);
    return item;
  }));
}
const relayPick = () => { const from = $("relay-source").value, to = $("relay-to").value; return {from, to, mixed: !!from && !!to && from.slice(0, 3) !== to.slice(0, 3), open: to.startsWith("pub:")}; };
const relayRisk = pick => pick.open ? "Everyone nearby will be able to read what people write on the private channel." : "Strangers will be able to write into the private channel.";
function relayAbout() {
  const pick = relayPick();
  $("relay-places").disabled = pick.mixed; if (pick.mixed) $("relay-places").checked = false;
  $("relay-about").classList.toggle("mesh-warn", pick.mixed);
  $("relay-about").textContent = (pick.mixed ? relayRisk(pick) + " Locations cannot pass." : "People on the second channel will read what the SDR hears on the first. Answers do not go back.") +
    (pick.open ? " The kit passes at most 8 messages every 10 minutes to a public channel" + (pick.mixed ? "." : ", and rounds locations to about 1 km.") : "");
}
'''
SHOW_LINKS = SHOW
for before, now in (('''  $("sdr-page").hidden = ''', '''  if (document.activeElement !== $("sdr-net")) $("sdr-net").value = s.net;
  $("sdr-page").hidden = '''),
                    ('''" packets") + " from " + s.senders + (s.senders === 1 ? " radio" : " radios") +
''', '''" packets") + (s.net === "core" ? "" : " from " + s.senders + (s.senders === 1 ? " radio" : " radios")) +
'''),
                    ('''" readable with the kit’s channels. Last one "''', '''(s.net === "core" ? " readable channel messages or announcements" : " readable with the kit’s channels") + ". Last one "'''),
                    ('''l.doubled ? "Not used: these channels are linked both ways above" : ''', '''l.doubled ? "Standing by: while that radio is connected, the two-way link above passes these" : '''),
                    ('''s.state !== "listening" ? "Paused while the SDR is not listening"''', '''s.state !== "listening" || l.from !== s.net ? "Paused while the SDR is not listening to " + (l.from === "core" ? "MeshCore" : "Meshtastic")'''),
                    ('''JSON.stringify([s.links, s.state])''', '''JSON.stringify([s.links, s.state, s.net])'''),
                    ('''const s = data.sdr, label = c => c.name + (c.public ? " (public)" : ""),''', '''const s = data.sdr, label = c => c.name.replace(" (MeshCore)", c.public ? " (MeshCore, public)" : " (MeshCore)") + (c.public && !c.name.includes("(MeshCore)") ? " (public)" : ""),''')):
    assert SHOW.count(before) == 1, before
    SHOW = SHOW.replace(before, now)
SHOW_NETS = SHOW
for before, now in (('''  $("sdr-toggle").textContent = s.on ? "Stop listening" : "Start listening";
  $("sdr-toggle").classList.toggle("primary", !s.on);
''', '''  if (document.activeElement !== $("sdr-mode")) $("sdr-mode").value = s.mode;
  $("sdr-now").hidden = !["off", "waiting", "radio"].includes(s.state);
  $("sdr-lock-state").textContent = s.locked ? "Kept for some accounts. The radio page cannot take the dongle while it listens. Accounts & sign-ins shows who can use it." : "Open: anyone on the kit’s network can start, stop or switch LoRa listening.";
  $("sdr-lock").textContent = s.locked ? "Unlock LoRa listening" : "Lock LoRa listening";
'''), ('''{off:"Off.", starting:''', '''{off:"Off.", waiting:"Not listening, because a LoRa radio is connected.", starting:''')):
    assert SHOW.count(before) == 1
    SHOW = SHOW.replace(before, now)
CLICK_BEFORE = '''  $("sdr-toggle").onclick = () => act(() => post(base + "option", {name:"sdr"}));
'''
CLICK = CLICK_BEFORE + '''  $("relay-source").onchange = () => showRelay();
  $("relay-to").onchange = relayAbout;
  $("relay-form").onsubmit = event => {
    event.preventDefault();
    const pick = relayPick(), text = id => $(id).selectedOptions[0]?.textContent;
    if (pick.mixed && !confirm("Pass what the SDR hears on " + text("relay-source") + " to " + text("relay-to") + "?\\n\\n" + relayRisk(pick))) return;
    act(async () => {
      await post(base + "sdr-link", {action:"link", source:pick.from, to:pick.to, messages:$("relay-messages").checked, places:$("relay-places").checked, agreed:pick.mixed});
      notice("Linked. What the SDR hears there is now passed on.");
    });
  };
'''
CLICK_LINKS = CLICK
CLICK += '''  $("sdr-net").onchange = async () => { const net = $("sdr-net").value; $("sdr-net").blur(); if (data.sdr.state === "listening" && window.kitRetuneAsk && !await kitRetuneAsk(net, {up:{tastic:data.radio.connected, core:data.core.connected}})) { $("sdr-net").value = data.sdr.net; return; } act(() => post(base + "sdr-link", {action:"net", net})); };
'''
CLICK_NETS = CLICK
assert CLICK.count(CLICK_BEFORE) == 1
CLICK = CLICK.replace(CLICK_BEFORE, '''  $("sdr-now").onclick = () => act(async () => { const {busy} = await kitListen(); if (!busy) notice("The SDR starts listening on LoRa in a few seconds."); });
  $("sdr-mode").onchange = () => { const mode = $("sdr-mode").value; $("sdr-mode").blur(); act(() => post(base + "sdr-link", {action:"mode", mode})); };
  $("sdr-lock").onclick = () => act(() => kitControl("lora", data.sdr.locked ? "everyone" : "admins"));
''')
ABOUT_BEFORE = '''  if (chosen && !data.radio.connected && data.sdr.state === "listening" && !isCore(current) && !chosen.conv.startsWith("dm:")) $("about").textContent += " The kit’s radio is not connected. The SDR is still listening, so new messages appear here, but nobody can answer.";
'''
ABOUT = '''  if (chosen && !(isCore(current) ? data.core : data.radio).connected && data.sdr.state === "listening" && isCore(current) === (data.sdr.net === "core") && !chosen.conv.startsWith("dm:")) $("about").textContent += " The kit’s " + (isCore(current) ? "MeshCore" : "Meshtastic") + " radio is not connected. The SDR is still listening, so new messages appear here, but nobody can answer.";
'''
ROUTE = '''@app.post("/manager/mesh/sdr-link")
@admin_only
def relay_action():
    action, data = field("action", 12), request.get_json(silent=True) or {}
    if action in ("net", "mode") and kit_guard.held("lora") and "lora" not in account()["may"]:
        abort(403, not_lora())
    try:
        if action == "link":
            relay.link(field("source", 60), field("to", 60), data.get("messages") is not False, data.get("places") is True, data.get("agreed") is True)
        elif action == "change":
            relay.change(field("id", 8), field("what", 8), data.get("on") is True)
        elif action == "unlink":
            relay.unlink(field("id", 8))
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


'''
ROUTE_LINKS = ROUTE
ROUTE = ROUTE.replace('''        else:
''', '''        elif action == "net":
            sdr.choose(field("net", 6))
        else:
''')
ROUTE_NETS = ROUTE
ROUTE = ROUTE.replace('''        else:
''', '''        elif action == "mode":
            sdr.set_mode(field("mode", 6))
        else:
''') + '''@app.get("/mesh/listen.json")
@app.get("/manager/mesh/listen.json")
def listen_view():
    return jsonify(sdr.summary(False) | {"can": "lora" in account()["may"], "up": {"tastic": bool(radio.iface), "core": bool(core.link)}})


@app.post("/mesh/listen")
@app.post("/manager/mesh/listen")
def listen_change():
    """Anyone may use the SDR for LoRa, like the radio page, unless it is kept for some accounts."""
    found = account()
    if "lora" not in found["may"]:
        abort(403, not_lora())
    limit(("listen", visitor()), 8, 60)
    what, data = field("do", 6), request.get_json(silent=True) or {}
    try:
        if what == "start":
            return jsonify(ok=True, **sdr.start(data.get("agreed") is True, found["may"]))
        if what == "stop":
            sdr.set_mode("off")
        elif what == "net":
            sdr.choose(field("net", 6))
        else:
            raise ValueError("Unknown action.")
    except ValueError as error:
        abort(400, str(error))
    return jsonify(ok=True)


'''
MESH = {
    "kit-mesh.py": [
        ("from kit_push import Push, tls\n", "from kit_push import Push, tls\nfrom kit_sdr import Listener\nfrom kit_relay import Relay\n"),
        ('''        if packet and not outgoing and db.execute(
                "SELECT 1 FROM messages WHERE packet=? AND node=? AND outgoing=0", (packet, node)).fetchone():
            return False
''', '''        known = packet and not outgoing and db.execute(
                "SELECT id, status FROM messages WHERE packet=? AND node=? AND outgoing=0", (packet, node)).fetchone()
        if known and known["status"] == "sdr" != status:       # The kit's own radio now has it too
            db.execute("UPDATE messages SET status=?, detail=?, name=? WHERE id=?", (status, detail, name, known["id"]))
            return known["id"]
        if known:
            return False
'''),
        ('''            fresh = store(conv, False, node_id,''', '''            early = sdr.claim(node_id, packet.get("id"))         # Already shown, and people were alerted
            fresh = store(conv, False, node_id,'''),
        ('''            if fresh:
                self.alerts.message(conv, self.node_name(node_id), body)
''', '''            if fresh and not early:
                self.alerts.message(conv, self.node_name(node_id), body)
'''),
        ('''apps = Apps(STATE, setting, set_setting)
''', '''sdr = Listener(radio, tracker, connect, setting, set_setting, store)
tracker.on_heard = sdr.claim
relay = Relay(bridge, sdr, radio, core, setting, set_setting)
apps = Apps(STATE, setting, set_setting)
'''),
        ('''"now": time.time(), "apps": apps.offered()}
''', '''"now": time.time(), "apps": apps.offered(), "sdr": sdr.summary(is_admin())}
'''),
        ('''    if name not in ("bot", "bot_public", "bot_where", "radio_auto", "radio_new"):
''', '''    if name not in ("bot", "bot_public", "bot_where", "radio_auto", "radio_new", "sdr"):
'''),
        ('''    set_setting(name, "0" if current == "1" else "1")
    radio.wake.set()
''', '''    set_setting(name, "0" if current == "1" else "1")
    radio.wake.set()
    sdr.wake.set()
'''),
        ('''    Thread(target=bridge.run, daemon=True).start()
''', '''    Thread(target=bridge.run, daemon=True).start()
    Thread(target=sdr.run, daemon=True).start()
    Thread(target=sdr.share, daemon=True).start()
    Thread(target=relay.run, daemon=True).start()
'''),
        ('''threads=6)
    radio.stop() ''', '''threads=6)
    sdr.stop()             # Lets go of the dongle
    radio.stop() '''),
        ('''<section class="panel" id="flash"><h2>''', PANEL + '''<section class="panel" id="flash"><h2>'''),
        ('''<script src="/mesh/static/sections.js"></script>''', '''<script src="/mesh/static/listen.js"></script><script src="/mesh/static/sections.js"></script>'''),
        ('''<script src="/mesh/static/radios.js"></script>''', '''<script src="/mesh/static/listen.js"></script><script src="/mesh/static/radios.js"></script>'''),
        ('''@app.post("/manager/mesh/bridge")
''', ROUTE + '''@app.post("/manager/mesh/bridge")
'''),
    ],
    "kit_core.py": [
        ('''        self.on_place = lambda node, name, lat, lon: None
''', '''        self.on_place = lambda node, name, lat, lon: None
        self.on_heard = lambda conv, stamp, text, detail: False      # The SDR listener: True if its copy is already shown
'''),
        ('''" · ".join(detail), signal, direct, late)
''', '''" · ".join(detail), signal, direct, late,
                                                           None if direct else (payload.get("sender_timestamp", 0), payload["text"]))
'''),
        ('''    def keep(self, conv, node, name, body, detail, signal, direct, late):
        self.store(conv, False, node, name, body, None, "received", detail)
        self.radio.alerts.message(conv, name, body)
        self.radio.push.message(conv, name, body)
''', '''    def keep(self, conv, node, name, body, detail, signal, direct, late, heard=None):
        if not heard or not self.on_heard(conv, *heard, detail):
            self.store(conv, False, node, name, body, None, "received", detail)
            self.radio.alerts.message(conv, name, body)
            self.radio.push.message(conv, name, body)
'''),
    ],
    "kit_track.py": [
        ('''        self.on_place = lambda conv, node, name, lat, lon, rough: None        # The bridge listens here
''', '''        self.on_place = lambda conv, node, name, lat, lon, rough: None        # The bridge listens here
        self.on_heard = lambda node, packet: None                             # The SDR listener leaves this packet to the radio
'''),
        ('''                CREATE INDEX IF NOT EXISTS by_place ON positions(node, conv, at);
            """)
''', '''                CREATE INDEX IF NOT EXISTS by_place ON positions(node, conv, at);
            """)
            if "via" not in [row["name"] for row in db.execute("PRAGMA table_info(positions)")]:       # "sdr" if only the dongle heard it
                db.execute("ALTER TABLE positions ADD COLUMN via TEXT NOT NULL DEFAULT ''")
'''),
        ('''            alt, bits = place.get("altitude"), place.get("precisionBits")
''', '''            alt, bits = place.get("altitude"), place.get("precisionBits")
            self.on_heard(node, packet.get("id"))
'''),
        ('''    def keep(self, node, name, conv, lat, lon, alt, bits, at):
''', '''    def keep(self, node, name, conv, lat, lon, alt, bits, at, via=""):
'''),
        ('''"UPDATE positions SET at=MAX(at,?), name=?, alt=? WHERE id=?", (at, name, alt, last["id"]))''',
         '''"UPDATE positions SET at=MAX(at,?), name=?, alt=?, via=? WHERE id=?", (at, name, alt, via, last["id"]))'''),
        ('''"INSERT INTO positions(node,name,conv,lat,lon,alt,bits,first,at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (node, name, conv, lat, lon, alt, bits, at, at))''',
         '''"INSERT INTO positions(node,name,conv,lat,lon,alt,bits,first,at,via) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (node, name, conv, lat, lon, alt, bits, at, at, via))'''),
        ('''for k in ("conv", "lat", "lon", "alt", "bits", "at")}''', '''for k in ("conv", "lat", "lon", "alt", "bits", "at", "via")}'''),
    ],
    "static/mesh.js": [
        ('''unknown:"Sent, delivery unknown", received:""}''', '''unknown:"Sent, delivery unknown", received:"", sdr:"Heard by the SDR, not by the kit’s radio, so a reply may not reach them"}'''),
        ('''function showBridge() {
''', SHOW + '''function showBridge() {
'''),
        ('''    showBridge();
    showFlash();
''', '''    showBridge();
    showSdr();
    showFlash();
'''),
        ('''  if (data.unlocked && !data.sending && !admin) $("about")''', ABOUT + '''  if (data.unlocked && !data.sending && !admin) $("about")'''),
        ('''  $("toggle-bot").onclick = ''', CLICK + '''  $("toggle-bot").onclick = '''),
    ],
    "static/track.js": [
        ('''  document.head.append(style);
''', '''  document.head.append(style);
  document.head.append(Object.assign(document.createElement("script"), {src:"/mesh/static/listen.js"}));
'''),
        ('''  const about = p => [ago(p.at), ''', '''  const about = p => [ago(p.at) + (p.via === "sdr" ? ", heard by the SDR" : ""), '''),
    ],
}
# What earlier versions of this update wrote where this one writes something else, newest first
EARLIER = {
    "kit-mesh.py": [
        ("from kit_sdr import Listener\n", "from kit_sdr import Listener\nfrom kit_relay import Relay\n"),
        ("tracker.on_heard = sdr.claim\n", "tracker.on_heard = sdr.claim\nrelay = Relay(bridge, sdr, radio, core, setting, set_setting)\n"),
        ("    Thread(target=sdr.share, daemon=True).start()\n", "    Thread(target=sdr.share, daemon=True).start()\n    Thread(target=relay.run, daemon=True).start()\n"),
        (PANEL_NETS, PANEL), (PANEL_LINKS, PANEL), (PANEL_BEFORE, PANEL), (ROUTE_NETS, ROUTE), (ROUTE_LINKS, ROUTE),
    ],
    "static/mesh.js": [(SHOW_NETS, SHOW), (SHOW_LINKS, SHOW), (SHOW_BEFORE, SHOW), (CLICK_NETS, CLICK), (CLICK_LINKS, CLICK), (CLICK_BEFORE, CLICK), (ABOUT_BEFORE, ABOUT)],
}


def main():
    words = sys.argv[1:]
    undo, check, ready = "--undo" in words, "--check" in words, []
    for flag, edits in (("--mesh", MESH),):
        if flag not in words:
            continue
        root = Path(words[words.index(flag) + 1])
        for name, changes in edits.items():
            path = root / name
            before = text = path.read_bytes().decode()
            for old, new in changes:
                if undo:
                    old, new = new, old
                if old.replace("\n", "\r\n") in text or new.replace("\n", "\r\n") in text:        # Keep Windows line endings where a file has them
                    old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
                if (old in text if undo else new not in text):       # Otherwise this edit is already in place
                    if text.count(old) != 1:
                        sys.exit(f"STOP: {path} is not as expected near {old.strip()[:60]!r}. Nothing was changed.")
                    text = text.replace(old, new)
            if text != before:
                ready.append((path, text))
            else:
                print("already done:", path)
    for path, text in ready:
        if check:
            print("can change:", path)
            continue
        info, temp = path.stat(), path.with_name(path.name + ".sdr-new")
        temp.write_bytes(text.encode())
        os.chmod(temp, info.st_mode & 0o777)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(temp, info.st_uid, info.st_gid)
        os.replace(temp, path)
        print("updated:", path)


if __name__ == "__main__":
    main()
