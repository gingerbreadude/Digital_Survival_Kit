"""Durable download queues used by the kit's existing service accounts."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

CONFIG={
 "maps":("/var/lib/kit-map-admin","/var/cache/kit-map-public/.work/jobs",{"map","region","topos"}),
 "library":("/var/lib/kiwix-manager","/srv/kiwix/zim/managed/.jobs",{"library"}),
 "video":("/var/lib/kit-video","/var/lib/kit-video/jobs",{"video"})
}
ACTIVE=("Queued","Running","Cancelling")


class JobQueue:
 def __init__(self,owner):
  state,work,kinds=CONFIG[owner]
  self.owner=owner
  self.work=Path(work)
  self.work.mkdir(parents=True,exist_ok=True,mode=0o700)
  self.path=Path(state)/"download-jobs.sqlite3"
  self.kinds=kinds
  self.wakeup=threading.Event()
  self.control=threading.RLock()
  self.running=None
  with closing(self.connect()) as db,db:
   db.execute("""CREATE TABLE IF NOT EXISTS jobs(
    id TEXT PRIMARY KEY,kind TEXT NOT NULL,title TEXT NOT NULL,args TEXT NOT NULL,
    fingerprint TEXT NOT NULL,state TEXT NOT NULL,detail TEXT NOT NULL,
    created REAL NOT NULL,updated REAL NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,
    downloaded INTEGER NOT NULL DEFAULT 0,total INTEGER)""")
   if not os.environ.get("KIT_JOB_CHILD"):
    db.execute("UPDATE jobs SET state='Queued',detail='Resuming after service restart.',updated=? WHERE state='Running'",(time.time(),))
    db.execute("UPDATE jobs SET state='Cancelled',detail='Cancelled.',updated=? WHERE state='Cancelling'",(time.time(),))
  if not os.environ.get("KIT_JOB_CHILD"):
   threading.Thread(target=self.worker,daemon=True).start()

 def connect(self):
  db=sqlite3.connect(self.path,timeout=15)
  db.row_factory=sqlite3.Row
  return db

 def enqueue(self,kind,args,title):
  if kind not in self.kinds:raise ValueError("Unsupported download type.")
  payload=json.dumps(args,sort_keys=True)
  if len(payload)>24000:raise ValueError("Download request is too large.")
  fingerprint=hashlib.sha256((kind+payload).encode()).hexdigest()
  with self.control,closing(self.connect()) as db,db:
   db.execute("BEGIN IMMEDIATE")
   existing=db.execute("SELECT id FROM jobs WHERE fingerprint=? AND state IN ('Queued','Running','Cancelling')",(fingerprint,)).fetchone()
   if existing:return existing["id"]
   if db.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('Queued','Running')").fetchone()[0]>=50:
    raise ValueError("The download queue is full. Finish or cancel a job first.")
   key=uuid.uuid4().hex
   now=time.time()
   db.execute("INSERT INTO jobs(id,kind,title,args,fingerprint,state,detail,created,updated) VALUES(?,?,?,?,?,'Queued','Waiting to start.',?,?)",
              (key,kind,title,payload,fingerprint,now,now))
  self.wakeup.set()
  return key

 def jobs(self):
  with closing(self.connect()) as db:
   rows=db.execute("SELECT id,kind,title,state,detail,created,updated,attempts,downloaded,total FROM jobs ORDER BY created DESC LIMIT 100").fetchall()
  return [dict(row,owner=self.owner) for row in rows]

 def latest(self,kinds=None):
  rows=self.jobs()
  rows=[row for row in rows if not kinds or row["kind"] in kinds]
  live=next((row for row in reversed(rows) if row["state"] in ACTIVE),None)
  row=live or next(iter(rows),None)
  if not row:return {"state":"Idle","detail":"No queued downloads."}
  return {**row,"bytes":row["downloaded"]}

 def action(self,key,action):
  with self.control,closing(self.connect()) as db,db:
   db.execute("BEGIN IMMEDIATE")
   row=db.execute("SELECT * FROM jobs WHERE id=?",(key,)).fetchone()
   if not row:raise ValueError("Download not found.")
   if action=="cancel":
    if row["state"] not in ("Queued","Running"):raise ValueError("That job is not waiting or running.")
    state="Cancelling" if row["state"]=="Running" else "Cancelled"
    db.execute("UPDATE jobs SET state=?,detail='Cancellation requested. Saved progress is kept.',updated=? WHERE id=?",(state,time.time(),key))
    if self.running and self.running[0]==key:
     try:os.killpg(self.running[1].pid,signal.SIGTERM)
     except ProcessLookupError:pass
   elif action=="retry":
    if row["state"] not in ("Failed","Cancelled"):raise ValueError("Only failed or cancelled downloads can be retried.")
    existing=db.execute("SELECT 1 FROM jobs WHERE fingerprint=? AND id<>? AND state IN ('Queued','Running','Cancelling')",(row["fingerprint"],key)).fetchone()
    if existing:raise ValueError("An equivalent download is already queued.")
    db.execute("UPDATE jobs SET state='Queued',detail='Retry queued; saved progress will be reused.',updated=? WHERE id=?",(time.time(),key))
   else:raise ValueError("Unknown action.")
  self.wakeup.set()

 def worker(self):
  while True:
   with self.control,closing(self.connect()) as db,db:
    db.execute("BEGIN IMMEDIATE")
    row=db.execute("SELECT * FROM jobs WHERE state='Queued' ORDER BY created LIMIT 1").fetchone()
    if row:
     db.execute("UPDATE jobs SET state='Running',attempts=attempts+1,detail='Preparing download.',updated=? WHERE id=?",(time.time(),row["id"]))
   if not row:
    self.wakeup.wait(2);self.wakeup.clear();continue
   folder=self.work/row["id"]
   folder.mkdir(mode=0o700,exist_ok=True)
   process=None
   detail=""
   try:
    env={**os.environ,"KIT_JOB_CHILD":"1","KIT_JOB_ID":row["id"],"KIT_JOB_WORK":str(folder)}
    with (folder/"job.log").open("w") as log:
     with self.control:
      with closing(self.connect()) as db:
       state=db.execute("SELECT state FROM jobs WHERE id=?",(row["id"],)).fetchone()[0]
      if state=="Cancelling":
       with closing(self.connect()) as db,db:db.execute("UPDATE jobs SET state='Cancelled' WHERE id=?",(row["id"],))
       continue
      process=subprocess.Popen([sys.executable,"/usr/local/lib/kit-gps/kit_job_runner.py",row["kind"],row["args"]],
                               env=env,stdout=log,stderr=log,start_new_session=True)
      self.running=(row["id"],process)
     cancel_at=None
     while process.poll() is None:
      with self.control,closing(self.connect()) as db,db:
       state=db.execute("SELECT state FROM jobs WHERE id=?",(row["id"],)).fetchone()[0]
       if state=="Cancelling":
        cancel_at=cancel_at or time.monotonic()
        try:os.killpg(process.pid,signal.SIGKILL if time.monotonic()-cancel_at>5 else signal.SIGTERM)
        except ProcessLookupError:pass
       try:
        progress=json.loads((folder/"progress.json").read_text())
        if state=="Running":
         db.execute("UPDATE jobs SET detail=?,downloaded=?,total=?,updated=? WHERE id=?",
                    (str(progress.get("detail","Downloading…"))[:1800],int(progress.get("downloaded",0)),
                     progress.get("total"),time.time(),row["id"]))
       except (OSError,ValueError,TypeError):pass
      time.sleep(.5)
     log.flush()
    lines=(folder/"job.log").read_text(errors="replace")
    detail=next((line[7:] for line in reversed(lines.splitlines()) if line.startswith("RESULT ")),None)
    if not detail:detail=lines[-1200:].strip() or "Download worker stopped unexpectedly."
    with self.control,closing(self.connect()) as db,db:
     state=db.execute("SELECT state FROM jobs WHERE id=?",(row["id"],)).fetchone()[0]
     final="Cancelled" if state=="Cancelling" else "Complete" if process.returncode==0 else "Failed"
     message="Cancelled. Use Retry to continue from saved progress." if final=="Cancelled" else detail
     db.execute("UPDATE jobs SET state=?,detail=?,updated=? WHERE id=?",(final,message[:1800],time.time(),row["id"]))
    if self.owner=="video":
     try:
      with closing(sqlite3.connect(self.path.parent/"library.sqlite3",timeout=15)) as video_db,video_db:
       video_db.execute("UPDATE sources SET checked=?,status=? WHERE id=?",(time.time(),message[:1800],json.loads(row["args"])["id"]))
     except (sqlite3.Error,KeyError,ValueError):pass
   except Exception as error:
    with closing(self.connect()) as db,db:
     db.execute("UPDATE jobs SET state='Failed',detail=?,updated=? WHERE id=?",(str(error)[:1800],time.time(),row["id"]))
   finally:
    if process is not None and process.poll() is None:
     try:os.killpg(process.pid,signal.SIGKILL)
     except ProcessLookupError:pass
     process.wait()
    with self.control:self.running=None


@lru_cache(maxsize=3)
def queue_for(owner):
 return JobQueue(owner)


def control_http(queue,method,body=None):
 if method=="GET":return {"jobs":queue.jobs()}
 queue.action(body.get("id"),body.get("action"))
 return {"ok":True}

