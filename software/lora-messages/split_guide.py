#!/usr/bin/env python3
"""Makes the two spaces of the kit guide from the full guide: one for everyone, one for admins.
  split_guide.py ROOT
The full guide (wiki/index.html) stays the one source that updates edit. Nothing in it is lost: every section, or part of
a section, that the user space leaves out is in the admin space. Run this again after the full guide changes."""
import html, os, re, sys
from html.parser import HTMLParser
from pathlib import Path

root = Path(sys.argv[1]); W = root / "var/www/survival-kit"; here = Path(__file__).resolve().parent
ADMIN = """lora-bluetooth lora-wifi lora-link lora-sdr lora-alerts kit-administration admin-access-and-lock
resetting-a-forgotten-admin-password startup-and-reboot terminal-recovery-website-unavailable maintenance-reference guest-tools refreshing-guest-access""".split()
# Parts of shared sections that only an admin needs, by how they begin
CUT = {
    "opening-the-kit": ["Access from a Windows SSH tunnel", "In your own PowerShell terminal:", "ssh -N -L", "Keep that terminal open"],
    "local-message-board": ["In Manage Messages, open Message board."],
    "kit-layout": ["Kit Administration shows what is working", "Overview:", "Before anything that affects", "When the kit joins a network", "A new Ethernet or Wi-Fi network", "To change a choice", "Locked out?", "Quick connect codes", "Kit Administration has a Quick connect", "To set the kit’s name"],
    "sign-ins": ["Kit Administration has its own sign-in page", "The Audit log shows", "Under Accounts, the kit", "Who can use the controls locks", "Critical use is for an admin", "Everyone sees a notice on that page", "Five wrong tries"],
    "kit-screen": ["To start in a normal window"],
    "lora-messages": ["In Kit Administration, open Manage Messages"],
    "lora-pairing": ["To give another Meshtastic radio", "To go the other way", "Direct messages from the kit are always"],
    "lora-map": ["To share the kit's own GPS", "To share the kit’s own GPS", "Every other radio decides"],
    "lora-new-radio": ["The kit can make a new, blank", "If the radio does not appear"],
    "lora-phone-alerts": ["Each private channel has its own access code"],
}
RENAME = {"lora-pairing": "The kit bot", "lora-new-radio": "Apps for phones"}
USER = [("Getting started", "quick-start opening-the-kit kit-trust kit-layout kit-bar kit-screen kit-themes sign-ins"),
        ("The kit itself", "kit-hardware"),
        ("Maps, videos, time and board", "offline-maps-and-gps lora-map field-tools video-library youtube-online online-videos clock-sources local-message-board"),
        ("Messages", "lora-messages lora-known lora-pairing lora-phone-alerts lora-new-radio"),
        ("Radio receiver", "listening-and-tuning saved-channels-and-signal-types live-spectrum-and-waterfall weather-alerts recording-exporting-and-deleting advanced-settings setting-am-squelch"),
        ("Fix a problem", "common-problems")]
BOSS = [("Fix it", "admin-fix admin-commands admin-services terminal-recovery-website-unavailable common-problems"),
        ("Set it up", "admin-settings admin-audit admin-upload admin-tv admin-kits admin-care kit-administration kit-layout kit-screen local-message-board video-library guest-tools refreshing-guest-access"),
        ("Passwords and access", "sign-ins resetting-a-forgotten-admin-password admin-access-and-lock opening-the-kit"),
        ("LoRa radios", "lora-messages lora-new-radio lora-pairing lora-bluetooth lora-wifi lora-link lora-sdr lora-known lora-map lora-alerts lora-phone-alerts"),
        ("Reference", "kit-hardware startup-and-reboot maintenance-reference")]
VOID = {"br", "img", "input", "hr", "meta", "link", "col", "wbr", "source"}


def plain(piece):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", piece)).split())


def blocks(inside):
    """The top-level elements of a section, exactly as they are."""
    found, depth, begin = [], 0, 0
    for tag in re.finditer(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*?(/?)>", inside):
        if tag[2].lower() in VOID or tag[3]:
            continue
        if not depth and not tag[1]:
            if inside[begin:tag.start()].strip():
                found.append(inside[begin:tag.start()])
            begin = tag.start()
        depth += -1 if tag[1] else 1
        if not depth:
            found.append(inside[begin:tag.end()]); begin = tag.end()
        if depth < 0:
            sys.exit("STOP: a section of the guide could not be read. The guide stays in one piece.")
    if inside[begin:].strip():
        found.append(inside[begin:])
    return found


class Markdown(HTMLParser):
    """Enough Markdown for this guide, for the download and for the terminal."""
    def __init__(self):
        super().__init__(); self.out, self.lists, self.pre, self.row, self.skip = [], [], False, None, 0

    def handle_starttag(self, tag, attrs):
        attrs, add = dict(attrs), self.out.append
        if tag in ("h1", "h2", "h3", "h4"): add("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "p" and not self.lists: add("\n\n")
        elif tag in ("ul", "ol"): self.lists.append([tag, 0]); add("\n" if len(self.lists) == 1 else "")
        elif tag == "li" and self.lists:
            self.lists[-1][1] += 1
            add("\n" + "  " * (len(self.lists) - 1) + (f"{self.lists[-1][1]}. " if self.lists[-1][0] == "ol" else "- "))
        elif tag == "pre": self.pre = True; add("\n\n```\n")
        elif tag == "code" and not self.pre: add("`")
        elif tag in ("strong", "b"): add("**")
        elif tag in ("em", "i"): add("*")
        elif tag == "a": self.link = attrs.get("href", ""); add("[")
        elif tag == "br": add("\n")
        elif tag == "blockquote": add("\n")
        elif tag == "table": add("\n")
        elif tag == "tr": self.row = 0; add("\n|")
        elif tag in ("td", "th"): self.row += 1; self.head = tag == "th"; add(" ")

    def handle_endtag(self, tag):
        add = self.out.append
        if tag in ("ul", "ol"): self.lists.pop()
        elif tag == "pre": self.pre = False; add("```" if "".join(self.out[-1:]).endswith("\n") else "\n```")
        elif tag == "code" and not self.pre: add("`")
        elif tag in ("strong", "b"): add("**")
        elif tag in ("em", "i"): add("*")
        elif tag == "a": add(f"]({self.link})")
        elif tag in ("td", "th"): add(" |")
        elif tag == "tr" and self.head: self.head = False; add("\n|" + " --- |" * self.row)

    def handle_data(self, data):
        self.out.append(data if self.pre else re.sub(r"\s+", " ", data) if data.strip() else " " if data and not "\n" in data else "")


def markdown(title, sections):
    reader = Markdown(); reader.feed("".join(sections)); reader.close()
    return f"# {title}\n" + re.sub(r"\n{3,}", "\n\n", "".join(reader.out)).rstrip() + "\n"


full = (W / "wiki/index.html").read_text(encoding="utf-8")
fresh = (here / "guide-admin.html").read_text(encoding="utf-8")
sections, order = {}, []
for text in (fresh, full):
    for opening, inside in re.findall(r"<section([^>]*)>(.*?)</section>", text, re.S):
        head = re.match(r'\s*<h2(?: id="([^"]+)")?>(.*?)</h2>', inside, re.S)
        if not head: sys.exit("STOP: a section of the guide has no heading. The guide stays in one piece.")
        own = re.search(r'\bid="([^"]+)"', opening)
        ident = head[1] or (own and own[1]) or {"Guest guide, kit reference and downloads": "guest-tools", "YouTube online search and viewer": "online-videos"}.get(plain(head[2])) or re.sub(r"[^a-z0-9]+", "-", plain(head[2]).lower()).strip("-")
        if ident in sections: sys.exit(f"STOP: the guide has two sections named {ident}. It stays in one piece.")
        sections[ident] = (head[2], inside[head.end():]); order.append(ident)

new = [i for i in order if i.startswith("admin-") and i != "admin-access-and-lock"]
listed = {i for _, ids in USER + BOSS for i in ids.split()}
for ident in order:              # A section this program does not know: to the admins if it has commands or admin pages
    if ident not in listed:
        (ADMIN.append(ident) if re.search(r"<pre|\bsudo\b|/manager/", sections[ident][1]) else None)
shared, user, boss = {}, {}, {}
for ident in order:
    title, inside = sections[ident]
    if ident in ADMIN or ident in new:
        boss[ident] = (title, inside); continue
    parts = blocks(inside); keep = [p for p in parts if not any(plain(p).startswith(c) for c in CUT.get(ident, []))]
    body = "".join(keep)
    body = re.sub(r'\s*·\s*<a href="/manager/[^"]*">[^<]*</a>', "", body)
    user[ident] = (RENAME.get(ident, title), body)
    if len(keep) < len(parts) or body != "".join(parts) or ident == "common-problems":
        boss[ident] = (title, inside)
for ident, starts in CUT.items():
    if ident in sections:
        for start in starts:
            if "’s own GPS" in start or "'s own GPS" in start: continue
            if not any(plain(p).startswith(start) for p in blocks(sections[ident][1])): print(f"note: the guide has no part that begins with: {start}")


def page(space, groups, chosen, h1, intro, buttons):
    left = [i for i in order if i in chosen and i not in {n for _, ids in groups for n in ids.split()}]
    toc = [(name, [i for i in ids.split() if i in chosen]) for name, ids in groups] + [("More", left)]
    names = [i for _, ids in toc for i in ids]
    menu = "\n".join(f"<details{' open' if n == 0 else ''}><summary>{name}</summary><ul>" + "".join(f'<li><a href="#{i}">{chosen[i][0]}</a></li>' for i in ids) + "</ul></details>" for n, (name, ids) in enumerate(toc) if ids)
    body = [f'<section><h2 id="{i}">{chosen[i][0]}</h2>{chosen[i][1]}</section>' for i in names]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#101820"><title>{h1} | Survival Kit</title><link rel="stylesheet" href="/wiki/style.css"><script defer src="/wiki/wiki.js"></script><script defer src="/bar/wiki-space.js"></script><link rel="stylesheet" href="/home-button.css"><link rel="stylesheet" href="/bar/nav.css"></head><body data-space="{space}">
<header><div><a class="brand kit-home-button" href="/">Kit Home</a><p class="eyebrow">OFFLINE KNOWLEDGE / KIT WIKI</p><h1>{h1}</h1><p class="intro">{intro}</p></div><div class="header-actions">{buttons}<a class="button" id="radio-link" href="/radio/">Open radio ↗</a></div></header>
<nav class="wiki-spaces" aria-label="Guide"><a href="/wiki/"{' aria-current="page"' if space == "user" else ""}>For everyone</a><a href="/manager/wiki/"{' aria-current="page"' if space == "admin" else ""}>For admins</a></nav>
<div class="layout"><aside><label for="guide-search">Find in this guide</label><input id="guide-search" type="search" placeholder="{'Try bot, waypoint, or recording' if space == 'user' else 'Try password, restart, or certificate'}"><nav aria-label="Guide contents"><div class="toc">
{menu}
</div></nav></aside><main><article><p id="wiki-moved" class="notice" role="status" hidden></p><p id="no-results" hidden>No matching section. Try another word{', or look in the admin guide' if space == 'user' else ''}.</p>
{chr(10).join(body)}
</article></main></div><footer>No internet connection required to read this guide.</footer></body></html>
""", markdown(h1, body)


def put(path, text):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".new"); temp.write_text(text, encoding="utf-8", newline="\n"); os.chmod(temp, 0o644); os.replace(temp, path)


out = [("wiki/user.html", "wiki/user.md", page("user", USER, user, "Using the kit", "Maps, messages, radio, videos, and what to do when something does not work.", '<a class="button" href="/wiki/user.md" download="Kit-Guide.md">Download</a>')),
       ("kit-admin/wiki/index.html", "kit-admin/wiki/Admin-Guide.md", page("admin", BOSS, boss, "Running the kit", "How to set it up, fix it, and get back in. With the website down, open a terminal on the kit and run kit-help.", '<a class="button" href="/manager/wiki/recovery.html">Back up &amp; rebuild</a><a class="button" href="/manager/wiki/Admin-Guide.md" download>Download</a>'))]
restore, later = W / "wiki/recovery.html", []
if restore.exists():             # Backups and rebuilding are admin work too
    text = restore.read_text(encoding="utf-8")
    text = re.sub(r'(href|src)="(?!https?:|/|#|recovery\.html|Survival-Kit-Recovery\.md)([^"]+)"', lambda m: f'{m[1]}="/wiki/{m[2]}"', text)
    later.append((W / "kit-admin/wiki/recovery.html", text.replace('"/wiki/index.html', '"/manager/wiki/')))
    if (W / "wiki/Survival-Kit-Recovery.md").exists(): later.append((W / "kit-admin/wiki/Survival-Kit-Recovery.md", (W / "wiki/Survival-Kit-Recovery.md").read_text(encoding="utf-8")))
def words(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


both = words(out[0][2][0]) + " " + words(out[1][2][0])
main = re.sub(r'<p id="no-results".*?</p>', "", full[full.index("<main"):full.index("</main>")], flags=re.S)
gone = [words(p) for p in re.findall(r"<(?:p|li|pre|h2|h3|td|th)\b[^>]*>.*?</(?:p|li|pre|h2|h3|td|th)>", main, re.S)]
gone = [p for p in gone if p not in both and not p.startswith("An offline guide to the kit")]
if gone:
    sys.exit(f"STOP: {len(gone)} parts of the guide would be lost, such as: {gone[0][:80]}. The guide stays as it was.")
for path, text in later:
    put(path, text)
for name, note, (text, md) in out:
    put(W / name, text); put(W / note, md)
print(f"Kit guide: {len(user)} sections for everyone, {len(boss)} for admins")
