"""Add Messages to the existing site files. Usage: patch_site.py ROOT  (ROOT is / when live)
Checks every file before writing any of them. Safe to run twice."""
from pathlib import Path
import os, sys
root = Path(sys.argv[1])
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
HOME = """<a class="compact-card" href="/mesh/"><span class="tile-icon small-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 21V11M8 21h8M8.5 12.5a5 5 0 1 1 7 0M5.6 15.4a9 9 0 1 1 12.8 0"/></svg></span><span><h3>Messages</h3><p>Text beyond Wi-Fi range by LoRa radio.</p></span><span class="arrow" aria-hidden="true">→</span></a>
"""
ADMIN = """<section class="panel"><h2>Messages</h2><p class="muted">Set the access code, share private channels, and manage LoRa radio messages.</p><a href="/manager/mesh/">Manage Messages →</a></section>
"""
PY_READ = """    try:
        with urlopen("http://127.0.0.1/mesh/status.json", timeout=2) as response:
            mesh = json.load(response)
    except (OSError, ValueError):
        mesh = None
"""
CARD = """      card("LoRa messages",d.mesh?.connected ? "Connected" : "Unavailable",d.mesh?.connected ? d.mesh.nearby + " radios heard in the last 2 hours" : (d.mesh?.problem ?? "Messages service did not respond."),Boolean(d.mesh?.connected)),
"""
W = "var/www/survival-kit/"
G = "usr/local/lib/kit-gps/"
RADIO = "home/kit-admin/sdr-interface/app.py"
GUIDE = Path(__file__).with_name("guide.html").read_bytes().decode()
HOST = '''def kit_https_name():
    """The kit's own HTTPS name, when one is set up."""
    try:
        with open('/etc/kit-mesh/host') as f:
            return f.read().strip().lower() or None
    except OSError:
        return None


'''
# file, marker showing it is already done, [(anchor, text, before/after)]
EDITS = [
    ("etc/nginx/sites-available/survival-kit", "kit-tls", [("\n    index index.html;\n", "    include /etc/nginx/kit-tls/tls.conf*;\n", "after")]),
    (W + "portal.js", 'url.protocol="http:"', [("url.port=port;", 'url.protocol="http:";', "before")]),
    (W + "kit-admin/dashboard.js", 'radio.protocol = "http:"', [('radio.port = "8092";', 'radio.protocol = "http:"; ', "before")]),
    ("etc/nginx/sites-available/survival-kit", "location ^~ /mesh/", [("    location = /videos { return 301 /videos/; }\n", NGINX, "before")]),
    ("etc/nginx/sites-available/survival-kit", "X-Kit-Mesh-Server", [('        proxy_set_header X-Kit-Mesh-Admin "";\n', "        proxy_set_header X-Kit-Mesh-Server $server_addr;\n        proxy_set_header X-Kit-Mesh-Host $host;\n", "after")]),
    (W + "index.html", 'href="/mesh/"', [('<a class="compact-card" href="/board/">', HOME, "before")]),
    (W + "kit-admin/index.html", "/manager/mesh/", [('<section class="panel"><h2>Offline library</h2>', ADMIN, "before")]),
    (G + "health-status.py", "/mesh/status.json", [("    disk = shutil.disk_usage(web)\n", PY_READ, "before"), ('"radio": radio,', ' "mesh": mesh,', "after")]),
    (W + "health/health.js", "d.mesh", [('      card("Storage",', CARD, "before")]),
    (W + "wiki/index.html", 'id="lora-messages"', [("Large datasets and private backups are not included.</p>", "\n" + GUIDE, "after")]),
    (RADIO, "kit_https_name", [("ROOT = Path(__file__).resolve().parent\n", HOST, "before"), ("'survival-kit.local', 'survival-kit.home.arpa'", ", kit_https_name()", "after")]),
]
if "--list" in sys.argv:
    print("\n".join(dict.fromkeys(name for name, _, _ in EDITS))); sys.exit()
ready = {}
for name, marker, changes in EDITS:
    path = root / name
    text = ready.get(name) or path.read_bytes().decode()
    if marker in text:
        print("already done:", name); continue
    for anchor, addition, where in changes:
        if text.count(anchor) != 1:
            sys.exit(f"STOP: {name} is not as expected ({text.count(anchor)} matches). Nothing was changed.")
        text = text.replace(anchor, addition + anchor if where == "before" else anchor + addition)
    ready[name] = text
for name, text in ready.items():
    path = root / name
    info, temp = path.stat(), path.with_name(path.name + ".kit-mesh-new")
    temp.write_bytes(text.encode())
    os.chmod(temp, info.st_mode & 0o777)
    if os.geteuid() == 0:
        os.chown(temp, info.st_uid, info.st_gid)
    os.replace(temp, path)
    print("updated:", name)
