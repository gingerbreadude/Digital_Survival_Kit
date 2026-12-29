"""Answers short commands on the kit's private channels.

The public channel and direct messages, which anyone on the mesh can use, are ignored
unless the operator turns on public access."""
from collections import defaultdict, deque
from html import unescape
from html.parser import HTMLParser
import json
import logging
from pathlib import Path
from queue import Full, Queue
import re
import time
from urllib.parse import quote, urlencode
from urllib.request import urlopen

log = logging.getLogger("kit-mesh.bot")
KIWIX = "http://127.0.0.1:8080"
BOARD = "http://127.0.0.1/board/"
POSITION = Path("/run/kit-gps/position.json")
MARK = "\U0001F916 "                 # Starts every reply, so two bots never answer each other
PACKET = 190
COMMANDS = ("help", "wiki", "more", "board", "where", "ping")


def fetch(url, longest=3_000_000):
    with urlopen(url, timeout=12) as response:
        return response.read(longest).decode("utf-8", "replace")


class Paragraphs(HTMLParser):
    """Readable text of an article's top paragraphs, without tables, captions or footnotes."""
    SKIP = {"table", "figure", "sup", "style", "script", "math"}

    def __init__(self):
        super().__init__()
        self.skip = 0
        self.inside = False
        self.found = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "p" and not self.skip:
            self.inside = True
            self.found.append("")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "p":
            self.inside = False

    def handle_data(self, data):
        if self.inside and not self.skip:
            self.found[-1] += data


def article_text(html, longest=1500):
    parser = Paragraphs()
    parser.feed(html[:600_000])
    total = ""
    for paragraph in parser.found:
        clean = re.sub(r"\s+", " ", paragraph).strip()
        clean = re.sub(r"\s*\(\s*[;,]?\s*\)", "", clean)
        if len(clean) > 30:
            total += (" " if total else "") + clean
        if len(total) > longest:
            break
    return total[:longest]


def split(text, size=PACKET):
    """Cut text into pieces of at most `size` UTF-8 bytes, on word boundaries."""
    pieces, line = [], ""
    for word in text.split():
        while len(word.encode()) > size:
            head = word.encode()[:size].decode("utf-8", "ignore")
            if line:
                pieces.append(line)
                line = ""
            pieces.append(head)
            word = word[len(head):]
        trial = f"{line} {word}".strip()
        if len(trial.encode()) > size:
            pieces.append(line)
            line = word
        else:
            line = trial
    return pieces + ([line] if line else [])


def wiki(topic):
    """Returns (title, text). Text is empty when nothing suitable was found."""
    book = re.search(r'href="/content/([^"/]+)"', fetch(KIWIX + "/catalog/v2/entries"))
    if not book:
        return None, ""
    book = unescape(book[1])
    found = json.loads(fetch(f"{KIWIX}/suggest?" + urlencode({"content": book, "term": topic, "count": 6})))
    options = [(unescape(o["value"]), o["path"]) for o in found if o.get("kind") == "path"]
    exact = [o for o in options if o[0].casefold() == topic.casefold()]
    exact.sort(key=lambda o: o[0] != topic[:1].upper() + topic[1:].lower())     # "Python" before "PYTHON"
    choices = exact or [o for o in options if o[0].casefold().startswith(topic.casefold())][:1]
    if not choices:
        results = fetch(f"{KIWIX}/search?" + urlencode({"content": book, "pattern": topic, "pageLength": 4, "format": "xml"}))
        titles = [unescape(t) for t in re.findall(r"<item>\s*<title>(.*?)</title>", results, re.S)]
        # No article has this title. Offer titles rather than send text that may be about something else.
        return "No exact match", ("closest articles are " + "; ".join(titles)) if titles else ""
    title, path = choices[0]
    page = fetch(f"{KIWIX}/content/{quote(book)}/{quote(path)}")
    text = article_text(page)
    if re.search(r"\b(may|can|could|also) refer to\b", text[:300]) or not text:
        links = re.findall(r'<li>\s*(?:<[ib]>)*<a href="[^"]*" title="([^"]+)"', page)
        others = [unescape(t) for t in dict.fromkeys(links) if "disambiguation" not in t][:5]
        return title, ("several meanings. Try: " + "; ".join(others)) if others else ""
    return title, text


def notice():
    for post in fetch(BOARD, 500_000).split('<article class="panel board-post">')[1:]:
        if "Admin notice" in post:
            body, posted = re.search(r"<p>(.*?)</p>", post, re.S), re.search(r"<time[^>]*>(.*?)</time>", post, re.S)
            if body:
                return f"{unescape(posted[1]).strip() if posted else ''}: {unescape(body[1]).strip()}"
    return ""


def where():
    try:
        if time.time() - POSITION.stat().st_mtime > 30:
            return "The kit has no current GPS fix."
        fix = json.loads(POSITION.read_text())
        return f"Kit location: {fix['lat']:.5f}, {fix['lon']:.5f}"
    except (OSError, ValueError, KeyError, TypeError):
        return "The kit has no current GPS fix."


class Bot:
    def __init__(self, send, setting, gap=5):
        self.send, self.setting, self.gap = send, setting, gap
        self.queue = Queue(maxsize=12)
        self.rest = {}                      # Unsent text for "more"
        self.recent = defaultdict(deque)

    def allowed(self, node):
        now = time.monotonic()
        for key, count in ((node, 10), ("everyone", 40)):
            queue = self.recent[key]
            while queue and queue[0] <= now - 600:
                queue.popleft()
            if len(queue) >= count:
                return False
        self.recent[node].append(now)
        self.recent["everyone"].append(now)
        for key in [k for k, q in self.recent.items() if not q]:
            del self.recent[key]
        return True

    def offer(self, conv, node, text, signal="", encrypted=False):
        """Called for each new message. Returns True if the bot will answer it."""
        private = conv.startswith("prv:")
        if not private and self.setting("bot_public", "0") != "1":
            return False
        if conv.startswith("dm:") and not encrypted:
            return False
        words = text.strip().lstrip("/!").split(None, 1)
        if self.setting("bot", "1") != "1" or not words or words[0].lower() not in COMMANDS:
            return False
        command, rest = words[0].lower(), (words[1].strip() if len(words) > 1 else "")
        if command != "wiki" and rest:      # "where are you?" is a person talking, not a command
            return False
        if not self.allowed(node):
            log.info("Bot limit reached; ignoring a command")
            return False
        try:
            self.queue.put_nowait((conv, command, rest[:80], signal))
        except Full:
            return False
        return True

    def answer(self, conv, command, topic, signal):
        private = conv.startswith("prv:")
        share = private and self.setting("bot_where", "0") == "1"      # Never sent outside a private channel
        if command == "help":
            extra = ", where" if share else ""
            return [f"Survival Kit bot. Send: wiki <topic>, more, board, ping{extra}. Example: wiki hypothermia"]
        if command == "ping":
            return ["pong" + (f" ({signal})" if signal else "")]
        if command == "where":
            return [where() if share else "Location sharing is off here."]
        if command == "board":
            return split(notice() or "There are no official notices right now.")[:3]
        if command == "more":
            pieces = self.rest.pop(conv, [])
            if not pieces:
                return ["Nothing more to send. Try: wiki <topic>"]
        else:
            if len(topic) < 2:
                return ["Add a topic. Example: wiki water purification"]
            title, text = wiki(topic)
            if not text:
                return [f"Nothing found for \"{topic[:60]}\". Try other words."]
            pieces = split(f"{title}: {text}", PACKET - 12)
        count = 1 if conv.startswith("pub:") else 2       # Keep the public channel clear
        now, later = pieces[:count], pieces[count:]
        if later:
            now[-1] += " (more?)"
            if len(self.rest) > 50:
                self.rest.clear()
            self.rest[conv] = later
        return now

    def run(self):
        while True:
            conv, command, topic, signal = self.queue.get()
            try:
                replies = self.answer(conv, command, topic, signal)
            except Exception as error:
                log.warning("Bot %s failed: %s", command, error)
                replies = ["The kit could not look that up right now."]
            for reply in replies:
                try:
                    self.send(conv, MARK + reply)
                except Exception as error:
                    log.warning("Bot reply not sent: %s", error)
                    break
                time.sleep(self.gap)        # Leave airtime for everyone else
