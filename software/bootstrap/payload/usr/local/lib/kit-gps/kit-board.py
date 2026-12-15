from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timezone
from hmac import compare_digest
import os
from pathlib import Path
import secrets
import sqlite3
from threading import Lock
from time import monotonic

from flask import Flask, abort, flash, redirect, render_template_string, request, session
from waitress import serve
from werkzeug.security import check_password_hash, generate_password_hash

STATE = Path(os.environ.get("KIT_BOARD_STATE", "/var/lib/kit-board"))
TAGS = ("Check-in", "Conditions", "Request", "Offer", "General")
CAPACITY = 500
app = Flask(__name__)
secret_file = STATE / "session.key"
if not secret_file.exists():
    with secret_file.open("xb") as stream:
        stream.write(secrets.token_bytes(32))
app.secret_key = secret_file.read_bytes()
app.config.update(MAX_CONTENT_LENGTH=8192, SESSION_COOKIE_NAME="kit_board",
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")

rate_lock = Lock()
attempts = defaultdict(deque)
global_attempts = deque()
last_prune = 0


def limit():
    global last_prune
    now = monotonic()
    visitor = request.headers.get("X-Kit-Board-Client", "unknown")
    with rate_lock:
        if now - last_prune >= 60:
            for key in list(attempts):
                if attempts[key][-1] <= now - 60:
                    del attempts[key]
            last_prune = now
        while global_attempts and global_attempts[0] <= now - 60:
            global_attempts.popleft()
        if len(global_attempts) >= 60:
            abort(429, "Posting is busy. Try again in a minute.")
        queue = attempts[visitor]
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= 5:
            abort(429, "Too many attempts. Try again in a minute.")
        queue.append(now)
        global_attempts.append(now)


def connect():
    db = sqlite3.connect(STATE / "board.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    return db


with closing(connect()) as db, db:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT NOT NULL, tag TEXT NOT NULL,
            body TEXT NOT NULL, posted TEXT NOT NULL, official INTEGER NOT NULL,
            pinned INTEGER NOT NULL
        );
    """)


def setting(db, name):
    row = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
    return row["value"] if row else ""


def set_setting(db, name, value):
    db.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
               (name, value))


def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@app.before_request
def gate():
    if request.path.startswith("/manager/board/") and request.headers.get("X-Kit-Board-Admin") != "1":
        abort(403)
    if request.method == "POST":
        token = session.get("csrf", "")
        if not token or not compare_digest(token, request.form.get("csrf", "")):
            abort(403, "Reload the page and try again.")


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    return response


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }} · Survival Kit</title><link rel="stylesheet" href="/maps/maps-polished.css">
<link rel="stylesheet" href="/board/style.css"><link rel="stylesheet" href="/home-button.css"></head><body><main class="shell board-shell">
<header class="hero"><div><p class="eyebrow"><a href="/" class="kit-home-button">Kit Home</a> / COMMUNITY</p><h1>{{ title }}</h1>
<p class="intro">Share local updates with people connected to the kit.</p></div>
{% if admin %}<a href="/manager/">Kit Administration</a>{% else %}<a href="/manager/board/">Moderate board</a>{% endif %}</header>
{% for message in get_flashed_messages() %}<p class="panel" role="status">{{ message }}</p>{% endfor %}
{% if admin %}
<section class="panel"><h2>Posting controls</h2>
<p>{{ "Guest posting is read-only." if locked else ("Guest posting is open with a code." if configured else "Generate a posting code to enable guest posting.") }}</p>
{% if new_code %}<p role="status">New posting code <strong class="board-code">{{ new_code }}</strong>. Share it with guests. The previous code no longer works.</p>{% endif %}
<div class="board-actions">
<form method="post" action="/manager/board/code"><input type="hidden" name="csrf" value="{{ token }}"><button>Generate new posting code</button></form>
<form method="post" action="/manager/board/lock"><input type="hidden" name="csrf" value="{{ token }}"><button>{{ "Reopen posting" if locked else "Make read-only" }}</button></form>
</div></section>
<section class="panel"><h2>Official notice</h2><form method="post" action="/manager/board/notice">
<input type="hidden" name="csrf" value="{{ token }}"><label>Message <textarea name="body" rows="3" maxlength="600" required></textarea></label>
<label><input type="checkbox" name="pin" checked> Pin to the top</label> <button class="primary">Publish notice</button></form></section>
{% elif configured and not locked %}
<section class="panel"><h2>Post an update</h2><form method="post" action="/board/post">
<input type="hidden" name="csrf" value="{{ token }}"><div class="board-actions">
<label>Display name <input name="author" maxlength="32" required></label>
<label>Category <select name="tag">{% for tag in tags %}<option>{{ tag }}</option>{% endfor %}</select></label>
<label>Posting code <input name="code" maxlength="24" autocomplete="off" spellcheck="false" required></label>
</div><label>Message <textarea name="body" rows="3" maxlength="600" required></textarea></label>
<p class="muted">Posts are visible to everyone on the kit network. Ask the kit operator for the posting code.</p>
<button class="primary">Post update</button></form></section>
{% else %}<p class="panel">The board is read-only. Ask the kit operator about posting.</p>{% endif %}
<section class="board-feed"><h2>Board updates</h2>
{% for post in posts %}<article class="panel board-post">
<div class="board-actions"><strong>{{ post.author }}</strong>
<span class="board-tag">{{ "Admin notice" if post.official else post.tag }}</span>
{% if post.pinned %}<span class="board-tag">Pinned</span>{% endif %}
<time class="muted">{{ post.posted }}</time></div>
<p>{{ post.body }}</p>
{% if admin %}<div class="board-actions">
<form method="post" action="/manager/board/delete/{{ post.id }}"><input type="hidden" name="csrf" value="{{ token }}"><button>Delete message</button></form>
{% if post.official %}<form method="post" action="/manager/board/pin/{{ post.id }}"><input type="hidden" name="csrf" value="{{ token }}"><button>{{ "Unpin" if post.pinned else "Pin" }}</button></form>{% endif %}
</div>{% endif %}</article>
{% else %}<p class="muted">No messages yet.</p>{% endfor %}</section>
{% if admin and posts %}<details class="panel"><summary>Clear the entire board</summary>
<p>This removes every message, including pinned notices.</p><form method="post" action="/manager/board/clear">
<input type="hidden" name="csrf" value="{{ token }}"><label>Type CLEAR to confirm <input name="confirm" required></label> <button>Clear all messages</button></form></details>{% endif %}
</main></body></html>"""


def show(admin=False, new_code=None):
    with closing(connect()) as db:
        posts = db.execute("SELECT * FROM posts ORDER BY pinned DESC, id DESC LIMIT ?", (CAPACITY,)).fetchall()
        locked = setting(db, "locked") == "1"
        configured = bool(setting(db, "code"))
    title = "Moderate Message Board" if admin else "Message Board"
    return render_template_string(PAGE, title=title, posts=posts, configured=configured, locked=locked,
                                  token=csrf(), tags=TAGS, admin=admin, new_code=new_code)


def insert(db, author, tag, body, official=False, pinned=False):
    if db.execute("SELECT COUNT(*) FROM posts").fetchone()[0] >= CAPACITY:
        return False
    posted = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    db.execute("INSERT INTO posts(author,tag,body,posted,official,pinned) VALUES(?,?,?,?,?,?)",
               (author, tag, body, posted, official, pinned))
    return True


def to_board(admin=False):
    return redirect("/manager/board/" if admin else "/board/", code=303)


@app.get("/board/")
def board():
    return show()


@app.post("/board/post")
def post():
    limit()
    author = " ".join(request.form.get("author", "").split())
    tag = request.form.get("tag", "")
    body = request.form.get("body", "").strip()
    code = request.form.get("code", "").strip().upper()
    if not 1 <= len(author) <= 32 or tag not in TAGS or not 1 <= len(body) <= 600:
        flash("Enter a display name, a category, and a message up to 600 characters.")
        return to_board()
    if author.casefold() in {"admin", "administrator", "kit operator", "survival kit"}:
        flash("Choose a different display name.")
        return to_board()
    with closing(connect()) as db:
        saved = setting(db, "code")
        if setting(db, "locked") == "1" or not saved:
            flash("The board is read-only.")
        elif len(code) != 8 or not check_password_hash(saved, code):
            flash("The posting code is incorrect.")
        else:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if setting(db, "locked") == "1" or setting(db, "code") != saved:
                    flash("Posting settings changed. Reload and try again.")
                elif insert(db, author, tag, body):
                    flash("Update posted.")
                else:
                    flash("The board is full. Ask the kit operator to clear space.")
    return to_board()


@app.get("/manager/board/")
def manage():
    return show(admin=True)


@app.post("/manager/board/code")
def rotate():
    code = secrets.token_hex(4).upper()
    with closing(connect()) as db, db:
        set_setting(db, "code", generate_password_hash(code))
    return show(admin=True, new_code=code)


@app.post("/manager/board/lock")
def lock():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        set_setting(db, "locked", "0" if setting(db, "locked") == "1" else "1")
    return to_board(True)


@app.post("/manager/board/notice")
def notice():
    body = request.form.get("body", "").strip()
    if not 1 <= len(body) <= 600:
        flash("Enter a notice up to 600 characters.")
    else:
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not insert(db, "Kit operator", "Notice", body, True, request.form.get("pin") == "on"):
                flash("The board is full. Delete a message before posting.")
    return to_board(True)


@app.post("/manager/board/delete/<int:post_id>")
def delete(post_id):
    with closing(connect()) as db, db:
        db.execute("DELETE FROM posts WHERE id=?", (post_id,))
    return to_board(True)


@app.post("/manager/board/pin/<int:post_id>")
def pin(post_id):
    with closing(connect()) as db, db:
        db.execute("UPDATE posts SET pinned=1-pinned WHERE id=? AND official=1", (post_id,))
    return to_board(True)


@app.post("/manager/board/clear")
def clear():
    if request.form.get("confirm") == "CLEAR":
        with closing(connect()) as db, db:
            db.execute("DELETE FROM posts")
        flash("All messages cleared.")
    else:
        flash("Type CLEAR to remove all messages.")
    return to_board(True)


if __name__ == "__main__":
    serve(app, unix_socket="/run/kit-board/http.sock", unix_socket_perms="660", threads=4)

