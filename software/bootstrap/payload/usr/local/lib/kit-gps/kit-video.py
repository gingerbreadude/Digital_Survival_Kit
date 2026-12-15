import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import closing
from urllib.parse import urlparse, parse_qs

from flask import Flask, abort, flash, redirect, render_template_string, request, session
from waitress import serve
import kit_job_context as context
from kit_job_queue import queue_for, control_http
queue=queue_for("video")

STATE=Path(os.environ.get("KIT_VIDEO_STATE","/var/lib/kit-video"))
MEDIA=Path(os.environ.get("KIT_VIDEO_MEDIA","/srv/kit-videos"))
LIMIT=50_000_000_000
RESERVE=10_000_000_000
app=Flask(__name__)
key=STATE/"session.key"
if not key.exists():key.write_bytes(secrets.token_bytes(32))
app.secret_key=key.read_bytes()
app.config.update(MAX_CONTENT_LENGTH=4096,SESSION_COOKIE_NAME="kit_video",
                  SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Strict")
busy=threading.Lock()


def db():
    connection=sqlite3.connect(STATE/"library.sqlite3",timeout=15)
    connection.row_factory=sqlite3.Row
    return connection


with closing(db()) as c,c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,name TEXT NOT NULL,url TEXT NOT NULL,
        daily INTEGER NOT NULL,checked REAL NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'Ready');
    CREATE TABLE IF NOT EXISTS videos(id TEXT PRIMARY KEY,title TEXT NOT NULL,author TEXT NOT NULL,
        source TEXT NOT NULL,license TEXT NOT NULL,added REAL NOT NULL,bytes INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS skipped(id TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS topics(id TEXT PRIMARY KEY,topic TEXT NOT NULL);
    UPDATE sources SET status='Interrupted. Use Sync now to retry.' WHERE status='Syncing';
    """)


def used():
    return sum(p.stat().st_size for p in MEDIA.glob("*/*.mp4"))


def canonical(value):
    parsed=urlparse(value.strip())
    if parsed.scheme!="https" or parsed.hostname not in ("youtube.com","www.youtube.com","youtu.be"):
        raise ValueError("Use an HTTPS YouTube video, channel, or playlist URL.")
    if parsed.hostname=="youtu.be":
        video=parsed.path.strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}",video):raise ValueError("Invalid video link.")
        return "https://www.youtube.com/watch?v="+video
    if parsed.path=="/watch":
        video=parse_qs(parsed.query).get("v",[""])[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}",video):raise ValueError("Invalid video link.")
        return "https://www.youtube.com/watch?v="+video
    if parsed.path=="/playlist":
        playlist=parse_qs(parsed.query).get("list",[""])[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,100}",playlist):raise ValueError("Invalid playlist.")
        return "https://www.youtube.com/playlist?list="+playlist
    if re.fullmatch(r"/(?:@[A-Za-z0-9_.-]{1,80}|channel/[A-Za-z0-9_-]{10,80})(?:/videos)?/?",parsed.path):
        return "https://www.youtube.com"+parsed.path.rstrip("/").removesuffix("/videos")+"/videos"
    raise ValueError("Use a video, playlist, @channel, or /channel/ URL.")


def run(command,output,timeout=1200):
    log=STATE/"download.log"
    with log.open("w+") as stream:
        process=subprocess.Popen(command,stdout=output,stderr=stream)
        start=time.monotonic()
        try:
            while process.poll() is None:
                if time.monotonic()-start>timeout:raise ValueError("The video service timed out. Try syncing again.")
                if shutil.disk_usage(MEDIA).free<RESERVE or used()>LIMIT:raise ValueError("Video storage limit or kit free-space reserve reached.")
                context.report("Downloading video or checking source…", sum(f.stat().st_size for f in MEDIA.glob(".pending-*/*") if f.is_file()))
                time.sleep(1)
            if process.returncode:
                stream.seek(0)
                error=stream.read()[-1800:]
                error=re.sub(r"\x1b\[[0-9;]*m","",error)
                raise ValueError(error.strip() or "The video provider rejected the download.")
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait()


def sync(source):
    if not busy.acquire(blocking=False):
        return False
    def work():
        detail="Sync complete."
        try:
            with closing(db()) as c,c:c.execute("UPDATE sources SET status='Syncing' WHERE id=?",(source["id"],))
            candidates=context.work(STATE)/"candidates.json"
            with candidates.open("w") as output:
                run(["/opt/kit-video/bin/yt-dlp","--ignore-config","--flat-playlist","--dump-single-json",
                     "--js-runtimes","deno:/opt/kit-video/deno","--playlist-end","5","--skip-download","--no-warnings",source["url"]],output,180)
            info=json.loads(candidates.read_text())
            entries=info.get("entries") or [info]
            downloaded=0
            for entry in entries[:5]:
                video_id=entry.get("id","")
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}",video_id):continue
                with closing(db()) as c:
                    if c.execute("SELECT 1 FROM skipped WHERE id=?",(video_id,)).fetchone():continue
                    if c.execute("SELECT 1 FROM videos WHERE id=?",(video_id,)).fetchone() and (MEDIA/video_id/"video.mp4").is_file():continue
                if used()>LIMIT-2_000_000_000 or shutil.disk_usage(MEDIA).free<RESERVE+2_000_000_000:
                    raise ValueError("The 50 GB video budget or 10 GB free-space reserve would be exceeded.")
                temp=MEDIA/(".pending-"+video_id)
                temp.mkdir(exist_ok=True)
                try:
                    url="https://www.youtube.com/watch?v="+video_id
                    run(["/opt/kit-video/bin/yt-dlp","--ignore-config","--no-playlist","--no-progress",
                         "--js-runtimes","deno:/opt/kit-video/deno","--max-filesize","1G",
                         "--match-filter","duration <= 1800 & !is_live","--write-info-json",
                         "--write-subs","--sub-langs","en","--sub-format","vtt",
                         "-f","bv*[vcodec^=avc1][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]",
                         "--merge-output-format","mp4","-o",str(temp/"video.%(ext)s"),url],subprocess.DEVNULL)
                    file=temp/"video.mp4"
                    if not file.exists():continue
                    if file.stat().st_size>1_500_000_000:raise ValueError("The saved video exceeds the per-video size limit.")
                    metadata=json.loads((temp/"video.info.json").read_text())
                    license_name=metadata.get("license") or "See original source"
                    if (MEDIA/video_id).exists():shutil.rmtree(MEDIA/video_id)
                    temp.chmod(0o755)
                    for asset in temp.iterdir():asset.chmod(0o644)
                    os.replace(temp,MEDIA/video_id)
                    with closing(db()) as c,c:
                        c.execute("INSERT OR REPLACE INTO videos VALUES(?,?,?,?,?,?,?)",
                                  (video_id,str(metadata.get("title") or video_id),str(metadata.get("uploader") or ""),
                                   url,str(license_name),time.time(),(MEDIA/video_id/"video.mp4").stat().st_size))
                    downloaded+=1
                finally:
                    if temp.exists() and not context.ROOT:shutil.rmtree(temp)
            detail=f"Sync complete. Saved {downloaded} new videos from the first 5 entries."
        except Exception as error:
            detail=str(error)[:1800]
        finally:
            with closing(db()) as c,c:c.execute("UPDATE sources SET checked=?,status=? WHERE id=?",(time.time(),detail,source["id"]))
            busy.release()
    threading.Thread(target=work,daemon=True).start()
    return True


@app.before_request
def check():
    if request.path.startswith("/manager/videos/") and request.headers.get("X-Kit-Video-Admin")!="1":abort(403)
    if request.method=="POST" and not (request.path=="/manager/videos/jobs" and request.headers.get("X-Kit-Job-Control")=="1"):
        if not session.get("csrf") or not secrets.compare_digest(session["csrf"],request.form.get("csrf","")):abort(403)


@app.after_request
def headers(response):
    response.headers["Cache-Control"]="no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self'; media-src 'self'; frame-src https://www.youtube-nocookie.com; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return response


def page(admin=False):
    session.setdefault("csrf",secrets.token_urlsafe(32))
    with closing(db()) as c:
        videos=c.execute("SELECT videos.*,COALESCE(topics.topic,'General') AS topic FROM videos LEFT JOIN topics USING(id) ORDER BY added DESC").fetchall()
        videos=[video for video in videos if (MEDIA/video["id"]/"video.mp4").is_file()]
        sources=c.execute("SELECT * FROM sources WHERE transient=0 ORDER BY name").fetchall()
    topics=sorted({video["topic"] for video in videos})
    query=request.args.get("q","")[:100].strip()
    selected_topic=request.args.get("topic","")[:80]
    videos=[v for v in videos if (not selected_topic or v["topic"]==selected_topic)
            and (not query or query.casefold() in (v["title"]+" "+v["author"]).casefold())]
    return render_template_string(Path("/usr/local/lib/kit-gps/video.html").read_text(),
                                  admin=admin,videos=videos,sources=sources,csrf=session["csrf"],
                                  topics=topics,query=query,selected_topic=selected_topic,
                                  used=round(used()/1e9,2),free=round(shutil.disk_usage(MEDIA).free/1e9,1))


@app.get("/videos/")
def public():return page()


@app.get("/manager/videos/")
def admin():return page(True)


@app.get("/videos/watch/<video_id>")
def watch(video_id):
    with closing(db()) as c:video=c.execute("SELECT * FROM videos WHERE id=?",(video_id,)).fetchone()
    if not video:abort(404)
    return render_template_string(Path("/usr/local/lib/kit-gps/video-watch.html").read_text(),video=video)


@app.post("/manager/videos/add")
def add():
    try:
        name=request.form.get("name","").strip()
        if not 1<=len(name)<=80:raise ValueError("Give the source a name up to 80 characters.")
        url=canonical(request.form.get("url",""))
        with closing(db()) as c,c:
            if c.execute("SELECT COUNT(*) FROM sources WHERE transient=0").fetchone()[0]>=30:raise ValueError("Maximum 30 sources.")
            if c.execute("SELECT 1 FROM sources WHERE url=?",(url,)).fetchone():raise ValueError("That source is already saved.")
            c.execute("INSERT INTO sources(id,name,url,daily) VALUES(?,?,?,?)",
                      (uuid.uuid4().hex,name,url,int(request.form.get("daily")=="on")))
        flash("Source added. Select Sync now to download its videos.")
    except ValueError as error:flash(str(error))
    return redirect("/manager/videos/",303)


@app.post("/manager/videos/source/<source_id>/<action>")
def source_action(source_id,action):
    with closing(db()) as c:
        source=c.execute("SELECT * FROM sources WHERE id=?",(source_id,)).fetchone()
        if not source:abort(404)
        if action=="sync":
            queue.enqueue("video",{"id":source_id},source["name"])
            flash("Sync queued. Open Downloads for progress and controls.")
        elif action in ("remove","toggle"):
            if any(j["state"] in ("Queued","Running","Cancelling") for j in queue.jobs()) or not busy.acquire(blocking=False):
                flash("Wait for the current sync to finish before changing sources.")
                return redirect("/manager/videos/",303)
            try:
                with c:
                    if action=="remove":c.execute("DELETE FROM sources WHERE id=?",(source_id,))
                    else:c.execute("UPDATE sources SET daily=1-daily WHERE id=?",(source_id,))
            finally:
                busy.release()
        else:abort(404)
    return redirect("/manager/videos/",303)


@app.post("/manager/videos/delete/<video_id>")
def delete(video_id):
    if request.form.get("confirm")!="DELETE":
        flash("Type DELETE to remove the saved video.")
    elif any(j["state"] in ("Queued","Running","Cancelling") for j in queue.jobs()) or not busy.acquire(blocking=False):flash("Wait for the current sync to finish before deleting videos.")
    else:
        try:
            with closing(db()) as c,c:
                video=c.execute("SELECT * FROM videos WHERE id=?",(video_id,)).fetchone()
                if not video:abort(404)
                c.execute("DELETE FROM videos WHERE id=?",(video_id,))
                c.execute("INSERT OR IGNORE INTO skipped VALUES(?)",(video_id,))
            shutil.rmtree(MEDIA/video_id,ignore_errors=True)
            flash("Video removed. Sync will skip this video in future.")
        finally:busy.release()
    return redirect("/manager/videos/",303)


def schedule():
    while True:
        time.sleep(60)
        with closing(db()) as c:
            source=c.execute("SELECT * FROM sources WHERE daily=1 AND checked<? ORDER BY checked LIMIT 1",
                             (time.time()-86400,)).fetchone()
        if source:
            try:queue.enqueue("video",{"id":source["id"]},source["name"])
            except ValueError:pass


@app.route("/manager/videos/jobs",methods=["GET","POST"])
def jobs():
    try:return control_http(queue,request.method,request.get_json(silent=True))
    except (ValueError,AttributeError,TypeError) as error:return str(error),400


from kit_youtube import register as register_youtube
register_youtube(app,db,queue,MEDIA)


if __name__=="__main__":
    threading.Thread(target=schedule,daemon=True).start()
    serve(app,host="127.0.0.1",port=8084,threads=4)

