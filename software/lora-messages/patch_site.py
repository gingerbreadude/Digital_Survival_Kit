"""Add Messages and the new layout to the site that the bootstrap installed. Usage: patch_site.py ROOT  (ROOT is / when live)
Checks every file before writing any of them. Safe to run twice."""
from pathlib import Path
import os, sys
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
CARD = """      card("LoRa messages",d.mesh?.connected ? "Connected" : "Unavailable",d.mesh?.connected ? d.mesh.nearby + " radios heard in the last 2 hours" : (d.mesh?.problem ?? "Messages service did not respond."),Boolean(d.mesh?.connected)),
"""
W = "var/www/survival-kit/"
G = "usr/local/lib/kit-gps/"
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
    (SITE, "location ^~ /mesh/", [("    location = /videos { return 301 /videos/; }\n", NGINX, "before")]),
    (SITE, "X-Kit-Mesh-Server", [('        proxy_set_header X-Kit-Mesh-Admin "";\n', "        proxy_set_header X-Kit-Mesh-Server $server_addr;\n        proxy_set_header X-Kit-Mesh-Host $host;\n", "after")]),
    (SITE, "/manager/mesh/apps/upload", [("    location = /manager/mesh { return 301 /manager/mesh/; }\n", UPLOAD, "before")]),
    (W + "portal.js", 'url.protocol="http:"', [("url.port=port;", 'url.protocol="http:";', "before")]),
    (G + "health-status.py", "/mesh/status.json", [("    disk = shutil.disk_usage(web)\n", PY_READ, "before"), ('"radio": radio,', ' "mesh": mesh,', "after")]),
    (W + "health/health.js", "d.mesh", [('      card("Storage",', CARD, "before")]),
    (W + "maps/region-bootstrap.js", "/mesh/static/track.js", [("\n})().catch(", '\n const track=document.createElement("script");track.src="/mesh/static/track.js";document.body.append(track);', "before")]),
    (W + "maps/index.html", "region-bootstrap.js?v=track", [('src="region-bootstrap.js', "?v=track-1", "after")]),
    (RADIO, "kit_https_name", [("ROOT = Path(__file__).resolve().parent\n", HOST, "before"), ("'survival-kit.local', 'survival-kit.home.arpa'", ", kit_https_name()", "after")]),
]
# Pages that are replaced: (page, new page, words that show it is the bootstrap's own, or an earlier version of this one)
PAGES = [
    (W + "kit-admin/index.html", "site/admin.html", ("<h1>Kit Administration</h1>",)),
    (W + "wiki/index.html", "guide/index.html", ("This review build contains the dashboard", 'content="kit-guide"')),
    (W + "wiki/recovery.html", "guide/recovery.html", ("is included in this review build", 'content="kit-guide"')),
    (W + "start/index.html", "guide/start.html", ("No Wi-Fi passwords or private profiles are included", 'content="kit-guide"')),
]
OTHER = [W + "index.html", G + "kit-board.py", G + "gnss_control.py", G + "downloads.html"]
if "--list" in sys.argv:
    print("\n".join(dict.fromkeys([name for name, _, _ in EDITS + PAGES] + OTHER))); sys.exit()
def stop(why):
    sys.exit(f"STOP: {why} Nothing was changed.")
ready = {}
def current(name):
    return ready.get(name) or (root / name).read_bytes().decode()
for name, marker, changes in EDITS:
    text = current(name)
    if marker in text:
        print("already done:", name); continue
    for anchor, addition, where in changes:
        if text.count(anchor) != 1:
            stop(f"{name} is not as expected ({text.count(anchor)} matches).")
        text = text.replace(anchor, addition + anchor if where == "before" else anchor + addition)
    ready[name] = text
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
