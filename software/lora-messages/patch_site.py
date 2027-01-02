"""Add Messages and the kit's newer pages to the site that the bootstrap installed. Usage: patch_site.py ROOT  (ROOT is / when live)
Checks every file before writing any of them. Safe to run twice."""
from pathlib import Path
import os, re, sys
root = Path(sys.argv[1])
here = Path(__file__).resolve().parent
NGINX = """    location = /mesh { return 301 /mesh/; }

    location ^~ /mesh/ {
        client_max_body_size 8k;
        proxy_set_header X-Kit-Mesh-Admin "";
        proxy_set_header X-Kit-Mesh-Client $remote_addr;
        proxy_pass http://unix:/run/kit-mesh/http.sock;
    }

    location = /manager/mesh { return 301 /manager/mesh/; }

    location ^~ /manager/mesh/ {
        auth_basic "Survival Kit Administration";
        auth_basic_user_file /etc/nginx/.kiwix-users;
        client_max_body_size 8k;
        proxy_set_header Authorization "";
        proxy_set_header X-Kit-Mesh-Admin 1;
        proxy_set_header X-Kit-Mesh-Client $remote_addr;
        proxy_pass http://unix:/run/kit-mesh/http.sock;
    }

"""
UPLOAD = """    location = /manager/mesh/apps/upload {
        auth_basic "Survival Kit Administration";
        auth_basic_user_file /etc/nginx/.kiwix-users;
        client_max_body_size 600m;
        proxy_read_timeout 180s;
        proxy_set_header Authorization "";
        proxy_set_header X-Kit-Mesh-Admin 1;
        proxy_set_header X-Kit-Mesh-Client $remote_addr;
        proxy_pass http://unix:/run/kit-mesh/http.sock;
    }

"""
PY_READ = """    try:
        with urlopen("http://127.0.0.1/mesh/status.json", timeout=2) as response:
            mesh = json.load(response)
    except (OSError, ValueError):
        mesh = None
"""
PY_BOARD = """def board():
    \"\"\"What the Raspberry Pi 5 itself draws, worked out from its power chip, and whether its supply is too weak. Empty on other computers.\"\"\"
    import re
    import subprocess
    try:
        ask = lambda *words: subprocess.run(["vcgencmd", *words], capture_output=True, text=True, timeout=5).stdout
        found = {"current": {}, "volt": {}}
        for name, kind, value in re.findall(r"(\\w+)_[AV] (current|volt)\\(\\d+\\)=([\\d.]+)", ask("pmic_read_adc")):
            found[kind][name] = float(value)
        watts = sum(amps * found["volt"].get(name, 0) for name, amps in found["current"].items())
        state = re.search(r"0x([0-9a-f]+)", ask("get_throttled"))
        return {"watts": round(watts * 1.1451 + .5879, 1) if watts else None, "weak": bool(state and int(state[1], 16) & 1)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


"""
CARD = """      card("LoRa messages",d.mesh?.connected ? "Connected" : "Unavailable",d.mesh?.connected ? d.mesh.nearby + " radios heard in the last 2 hours" : (d.mesh?.problem ?? "Messages service did not respond."),Boolean(d.mesh?.connected)),
"""
RADIO_CARDS = r'''// How each connected LoRa radio is doing
function radioCards(mesh) {
  const ago = s => s < 90 ? "a minute ago" : s < 5400 ? Math.round(s / 60) + " minutes ago" : s < 129600 ? Math.round(s / 3600) + " hours ago" : Math.round(s / 86400) + " days ago";
  const long = s => s < 5400 ? Math.max(1, Math.round(s / 60)) + " min" : s < 172800 ? Math.round(s / 3600) + " hours" : Math.round(s / 86400) + " days";
  const lines = (section, rows) => { const list = document.createElement("div"); list.className = "muted"; list.append(...rows.filter(Boolean).map(text => { const row = document.createElement("div"); row.textContent = text; return row; })); section.lastChild.replaceWith(list); return section; };
  const cards = (mesh?.radios ?? []).map(r => {
    const low = !r.powered && (r.battery !== null ? r.battery < 20 : r.volts !== null && r.volts > 1 && r.volts < 3.5), busy = r.busy !== null && r.busy >= 25;
    const power = r.powered ? "Runs on external power" : r.battery !== null ? "Battery " + Math.round(r.battery) + "%" : r.volts !== null && r.volts > 1 ? "Battery" : "Battery not reported yet";
    return lines(card(r.name + (r.net === "core" ? " (MeshCore)" : " (Meshtastic)"), low ? "Low battery" : busy ? "Busy channel" : "Working", "", !low && !busy), [
      "Connected " + ({usb: "by USB", wifi: "over Wi-Fi", bt: "over Bluetooth"}[r.via] ?? ""),
      power + (r.volts !== null && r.volts > 1 ? ", " + r.volts.toFixed(2) + " V" : "") + (low ? ". Charge it soon." : ""),
      r.uptime !== null && r.uptime !== undefined ? "On for " + long(r.uptime) + " since it last started" : "",
      r.busy !== null ? "The channel is busy " + r.busy.toFixed(1) + "% of the time" + (busy ? ". Messages may be slow or get lost." : "") : "",
      r.sending !== null ? "This radio sends " + r.sending.toFixed(1) + "% of the time" : "",
      r.heard ? "Last heard another radio " + ago(Math.max(0, mesh.now - r.heard)) : "Has not heard another radio yet"]);
  });
  const s = mesh?.sdr, net = s?.net === "core" ? "MeshCore" : "Meshtastic";
  if (s) cards.push(card("LoRa listening (SDR)", {listening: "Listening", starting: "Starting", waiting: "Waiting", radio: "Paused", off: "Off", missing: "Not plugged in"}[s.state] ?? "Problem",
    {listening: "The SDR is receiving " + net + ". It cannot send.", starting: "The SDR starts receiving " + net + " in a moment.", waiting: "It starts by itself when no LoRa radio is connected.", radio: "The radio page is using the SDR.", off: "Turn it on with Listen on LoRa, on Messages.", missing: "Plug in the SDR dongle."}[s.state] ?? "Look at the SDR under Manage Messages.", !["missing", "error"].includes(s.state) && s.state in {listening: 1, starting: 1, waiting: 1, radio: 1, off: 1}));
  return cards;
}
'''
W = "var/www/survival-kit/"
G = "usr/local/lib/kit-gps/"
PY_BATTERY = """def battery():
    \"\"\"What the battery monitor says, or nothing if the kit has none.\"\"\"
    try:
        found = json.loads(Path("/run/kit-pins/battery.json").read_text())
        return found if time.time() - found["at"] < 30 else None
    except (OSError, ValueError, KeyError):
        return None


"""
RECEIVER = """def receiver():
    # Where the GPS receiver is wired, as chosen on the Fan, battery & pins page
    try:
        for line in Path("/etc/default/gpsd").read_text().splitlines():
            if line.startswith("DEVICES="):
                return line[8:].strip().strip('"') or "/dev/ttyAMA0"
    except OSError:
        pass
    return "/dev/ttyAMA0"


"""
RECEIVER, RECEIVER2 = ("def number(value):\n", RECEIVER, "before"), ("def write_mode(mode):\n", RECEIVER, "before")
RADIO = "home/kit-admin/sdr-interface/app.py"
HOST = '''def kit_https_name():
    """The kit's own HTTPS name, when one is set up."""
    try:
        with open('/etc/kit-mesh/host') as f:
            return f.read().strip().lower() or None
    except OSError:
        return None


'''
# file, marker showing it is already done, [(anchor, text, before/after)]
SITE = "etc/nginx/sites-available/survival-kit"
EDITS = [
    (SITE, "kit-tls", [("\n    index index.html;\n", "    include /etc/nginx/kit-tls/tls.conf*;\n    include /etc/nginx/kit-site/*.conf;\n", "after")]),
    (SITE, "kit-site/", [("    include /etc/nginx/kit-tls/tls.conf*;\n", "    include /etc/nginx/kit-site/*.conf;\n", "after")]),      # From the first version of this add-on
    (W + "portal.js", 'url.protocol="http:"', [("url.port=port;", 'url.protocol="http:";', "before")]),
    (W + "kit-admin/dashboard.js", 'radio.protocol = "http:"', [('radio.port = "8092";', 'radio.protocol = "http:"; ', "before")]),
    (SITE, "location ^~ /mesh/", [("    location = /videos { return 301 /videos/; }\n", NGINX, "before")]),
    (SITE, "X-Kit-Mesh-Server", [('        proxy_set_header X-Kit-Mesh-Admin "";\n', "        proxy_set_header X-Kit-Mesh-Server $server_addr;\n        proxy_set_header X-Kit-Mesh-Host $host;\n", "after")]),
    (SITE, "X-Kit-Mesh-Scheme", [("        proxy_set_header X-Kit-Mesh-Server $server_addr;\n", "        proxy_set_header X-Kit-Mesh-Scheme $scheme;\n", "after")]),
    (SITE, "/manager/mesh/apps/upload", [("    location = /manager/mesh { return 301 /manager/mesh/; }\n", UPLOAD, "before")]),
    (G + "health-status.py", "/mesh/status.json", [("    disk = shutil.disk_usage(web)\n", PY_READ, "before"), ('"radio": radio,', ' "mesh": mesh,', "after")]),
    (G + "position.py", "def receiver()", [("sendall(b'?DEVICE={\"path\":\"/dev/ttyAMA0\",\"native\":0};\\n')", "sendall(('?DEVICE={\"path\":\"' + receiver() + '\",\"native\":0};\\n').encode())", "over"), RECEIVER]),
    (G + "position.py", "empty report", [("                    else:\n                        fix = {}\n                    fix_at = now\n", "                        fix_at = now\n                    elif now - fix_at > 3:      # A receiver can send an empty report after each good one. That is no lost fix\n                        fix = {}\n", "over")]),
    (G + "gnss_control.py", "def receiver()", [("sendall(b'?DEVICE={\"path\":\"/dev/ttyAMA0\",\"native\":0};\\n')", "sendall(('?DEVICE={\"path\":\"' + receiver() + '\",\"native\":0};\\n').encode())", "over"), ('{"path": "/dev/ttyAMA0", "hexdata"', '{"path": receiver(), "hexdata"', "over"), RECEIVER2]),
    (G + "health-status.py", "def board()", [("def summarize():\n", PY_BOARD, "before"), ('        "sample": now,', ' "board": board(),', "after")]),
    (W + "health/health.js", "d.board", [('      card("Storage",', '      ...(d.board?.watts ? [card("Power",d.board.weak ? "Weak supply" : "About " + d.board.watts.toFixed(1) + " W",d.board.weak ? "The kit does not get enough power. Use a stronger supply or cable, or low power mode." : "The kit’s computer only, without the screen, radios, and other USB devices",!d.board.weak)] : []),\n', "before")]),
    (G + "health-status.py", "def battery()", [("def summarize():\n", PY_BATTERY, "before"), (' "board": board(),', ' "battery": battery(),', "after")]),
    (W + "health/health.js", "d.battery", [('      card("Storage",', '      ...(d.battery ? [card("Battery",d.battery.fault ? "No reading" : (d.battery.share === null ? "" : (d.battery.sure ? "" : "About ") + d.battery.share + " %, ") + d.battery.volts.toFixed(1) + " V",d.battery.fault || (d.battery.amps < -0.02 ? "Charging with " + (-d.battery.watts).toFixed(1) + " W" : "The kit uses " + d.battery.watts.toFixed(1) + " W") + (d.battery.hours ? ", about " + d.battery.hours + (d.battery.amps < 0 ? " hours until full" : " hours left") : "") + (d.battery.share === null ? ". The level shows after the battery has been full once" : ""),!d.battery.fault && !d.battery.low)] : []),\n', "before")]),
    (W + "health/health.js", "d.mesh", [('      card("Storage",', CARD, "before")]),
    (W + "health/health.js", "radioCards", [('      card("Storage",', "      ...radioCards(d.mesh),\n", "before"), ("async function refresh() {\n", RADIO_CARDS, "before")]),
    (W + "maps/region-bootstrap.js", "/mesh/static/track.js", [("\n})().catch(", '\n const track=document.createElement("script");track.src="/mesh/static/track.js";document.body.append(track);', "before")]),
    (W + "maps/index.html", "region-bootstrap.js?v=track", [('src="region-bootstrap.js', "?v=track-1", "after")]),
    (W + "maps/region-bootstrap.js", "/mesh/static/shared.js", [("\n})().catch(", '\n const shared=document.createElement("script");shared.src="/mesh/static/shared.js";document.body.append(shared);', "before")]),
    (W + "maps/region-bootstrap.js", "/mesh/static/layers.js", [('\n const track=document.createElement("script");', '\n const layers=document.createElement("script");layers.src="/mesh/static/layers.js";document.body.append(layers);', "before")]),
    (G + "video.html", "/manager/add/?for=video", [('{% if admin %}<section class="panel"><h2>Add a video, channel, or playlist</h2>', '{% if admin %}<section class="panel"><h2>Upload your own videos</h2><p class="muted">From this device, without internet. The kit accepts MP4, MOV, MKV, WebM, AVI, and more.</p><a href="/manager/add/?for=video">Upload videos →</a></section>{% endif %}', "before")]),
    (G + "map-admin.html", "/manager/add/?for=maps", [('<section class="panel" style="margin-top:1rem"><h2>2. Installed local areas</h2>', '<section class="panel" style="margin-top:1rem"><h2>Upload your own maps</h2><p>Map areas (PMTiles, MBTiles), or places and routes (GPX, KML, KMZ, GeoJSON, CSV). No internet needed.</p><a href="/manager/add/?for=maps">Upload maps →</a></section>', "before")]),
    (RADIO, "kit_https_name", [("ROOT = Path(__file__).resolve().parent\n", HOST, "before"), ("'survival-kit.local', 'survival-kit.home.arpa'", ", kit_https_name()", "after")]),
]
# Small corrections: file, what it says now, what it should say
KIND = '["coalesce",["get","kind"],["get","pmap:kind"],""]'      # Newer map data calls this "kind", so roads had one colour, and trails and campgrounds never showed
FIXES = [
    (W + "maps/maps.js", '["match",["get","pmap:kind"],', '["match",' + KIND + ","),
    (W + "maps/maps.js", 'new URL(localArea ? "regions/"', 'new URL(localArea && !localArea.overlay ? "regions/"'),
    (W + "maps/field-tools.js", '["in", ["get","pmap:kind"], ["literal",["path","track"]]]', '["any", ["in", ' + KIND + ', ["literal",["path","track"]]], ["in", ["coalesce",["get","kind_detail"],""], ["literal",["path","track","bridleway"]]]]'),
    (W + "maps/field-tools.js", '["in", ["get","pmap:kind"], ["literal",["camp_site"', '["in", ' + KIND + ', ["literal",["camp_site"'),
    (W + "maps/field-tools.js", '["coalesce",["get","name"],["get","pmap:kind"]]', '["coalesce",["get","name"],' + KIND + "]"),
    (W + "maps/region-bootstrap.js", "catalog.regions.filter(contains)", "catalog.regions.filter(r=>!r.overlay&&contains(r))"),
    (G + "video-watch.html", '<a href="{{video.source}}">Original source and license details</a>', '{% if video.source %}<a href="{{video.source}}">Original source and license details</a>{% endif %}'),
]
# Pages that are replaced: (page, new page, words that show it is the bootstrap's own, or an earlier version of this one)
PAGES = [
    (W + "kit-admin/index.html", "site/admin.html", ("<h1>Kit Administration</h1>",)),
    (W + "wiki/index.html", "guide/index.html", ("This review build contains the dashboard", 'content="kit-guide"')),
    (W + "wiki/recovery.html", "guide/recovery.html", ("is included in this review build", 'content="kit-guide"')),
    (W + "clock/index.html", "site/clock/index.html", ("Clock",)),
    (W + "clock/clock.js", "site/clock/clock.js", ("clock",)),
    (W + "start/index.html", "guide/start.html", ("No Wi-Fi passwords or private profiles are included", 'content="kit-guide"')),
]
OTHER = [W + "index.html", G + "kit-board.py", G + "gnss_control.py", G + "downloads.html"]
if "--list" in sys.argv:
    print("\n".join(dict.fromkeys([name for name, _, _ in EDITS + FIXES + PAGES] + OTHER))); sys.exit()
def stop(why):
    sys.exit(f"STOP: {why} Nothing was changed.")
ready = {}
def current(name):
    return ready.get(name) or (root / name).read_bytes().decode()
for name, marker, changes in EDITS:
    if name == RADIO and not (root / name).exists(): continue
    text = current(name)
    if name == RADIO and "kit-radio-page" in text + (root / name).parent.joinpath("templates/index.html").read_text(encoding="utf-8"): continue      # The kit's newer radio page has it
    if marker in text:
        print("already done:", name); continue
    for anchor, addition, where in changes:
        if text.count(anchor) != 1:
            stop(f"{name} is not as expected ({text.count(anchor)} matches).")
        text = text.replace(anchor, addition if where == "over" else addition + anchor if where == "before" else anchor + addition)
    ready[name] = text
for name, before, after in FIXES:
    text = current(name)
    if after in text: continue
    if text.count(before) != 1: print("left alone, not as expected:", name); continue
    ready[name] = text.replace(before, after)
pages = {}
for name, new, known in PAGES:
    if not any(words in current(name) for words in known): stop(f"{name} was changed by someone.")
    pages[name] = (here / new).read_text(encoding="utf-8")
name = W + "index.html"; text = current(name)
if text.count("<main>") != 1 or text.count("</main>") != 1: stop("The homepage is not as expected.")
i, j, css = text.index("<main>"), text.index("</main>") + 7, '<link rel="stylesheet" href="/bar/nav.css">'
text = text[:i] + (here / "site/home.html").read_text(encoding="utf-8").strip() + text[j:]
pages[name] = text if css in text else text.replace("</head>", css + "</head>", 1)
BOARD = [("UPDATE posts SET pinned=1-pinned WHERE id=? AND official=1", "UPDATE posts SET pinned=1-pinned WHERE id=?"),      # The operator can pin any post
    ("""{% if post.official %}<form method="post" action="/manager/board/pin/{{ post.id }}"><input type="hidden" name="csrf" value="{{ token }}"><button>{{ "Unpin" if post.pinned else "Pin" }}</button></form>{% endif %}""",
     """<form method="post" action="/manager/board/pin/{{ post.id }}"><input type="hidden" name="csrf" value="{{ token }}"><button>{{ "Unpin" if post.pinned else "Pin" }}</button></form>""")]
name = G + "kit-board.py"; pages[name] = current(name)
for old, new in BOARD:
    if old not in pages[name] and new not in pages[name]: stop("The message board is not as expected.")
    pages[name] = pages[name].replace(old, new)
# Right after a start, the GPS program does not know the receiver yet. Wait for it, so the saved satellite choice is restored.
name = G + "gnss_control.py"
if (root / name).exists():
    old, new = 'if __name__ == "__main__":\n    write_mode(saved_mode())', 'if __name__ == "__main__":\n    for left in range(9, -1, -1):\n        try:\n            write_mode(saved_mode())\n            break\n        except (OSError, ValueError):\n            if not left:\n                raise\n            time.sleep(3)'
    text = current(name)
    if old in text: pages[name] = text.replace(old, new)
    elif new not in text: print("GPS: the satellite choice program is not as expected, so it was left alone")
    else: pages[name] = text
name = G + "downloads.html"                  # A new address, so browsers do not use a script they saved earlier
pages[name] = current(name).replace('src="/reference/downloads.js"', 'src="/reference/downloads.js?v=2"')
# Every admin page of the site uses the same sign-in rule
name = SITE; pages[name] = re.sub(r'auth_basic "Survival Kit Administration";\s*auth_basic_user_file /etc/nginx/\.kiwix-users;', "include /etc/nginx/kit-admin.inc;", current(name))
# Wrong posting codes count toward the same lockout
name = G + "kit-board.py"; text = pages.get(name) or current(name)
if "kit_guard" not in text:
    for old, new in (("from waitress import serve\n", "from waitress import serve\nimport sys\nsys.path.append(\"/opt/kit-mesh\")\ntry:\n    import kit_guard, kit_names\nexcept ImportError:\n    kit_guard = kit_names = None\n"),
                     ("""    if author.casefold() in {"admin", "administrator", "kit operator", "survival kit"}:
        flash("Choose a different display name.")""", """    taken = kit_names.reserved(author) if kit_names else author.casefold() in {"admin", "administrator", "kit operator", "survival kit"}
    if taken and not (kit_guard and kit_guard.admin(request.headers.get("Cookie"))):
        flash("That name is for the kit\u2019s admin, or looks like it is. Choose another name, or sign in to Kit Administration.")"""),
                     ("""    with closing(connect()) as db:
        saved = setting(db, "code")
        if setting(db, "locked")""", """    who = request.headers.get("X-Kit-Board-Client", "unknown")
    stopped = kit_guard.blocked(who, "board") if kit_guard else ""
    if stopped:
        flash(stopped)
        return to_board()
    with closing(connect()) as db:
        saved = setting(db, "code")
        if setting(db, "locked")"""),
                     ("""            flash("The posting code is incorrect.")""", """            flash((kit_guard and kit_guard.tried(who, "board", False, "", request.headers.get("User-Agent", ""))) or "The posting code is incorrect.")""")):
        if text.count(old) != 1: stop("The message board's code check is not as expected.")
        text = text.replace(old, new)
    pages[name] = text
for name, text in pages.items():
    if text != (root / name).read_bytes().decode(): ready[name] = text
for name, text in ready.items():
    path = root / name
    info, temp = path.stat(), path.with_name(path.name + ".kit-mesh-new")
    temp.write_bytes(text.encode())
    os.chmod(temp, info.st_mode & 0o777)
    if os.geteuid() == 0:
        os.chown(temp, info.st_uid, info.st_gid)
    os.replace(temp, path)
    print("updated:", name)
