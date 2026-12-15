"""Progress and persistent stage storage for a download worker."""
import json
import os
from pathlib import Path
import subprocess
import time

ROOT=Path(os.environ["KIT_JOB_WORK"]) if os.environ.get("KIT_JOB_WORK") else None


def work(default):
 return ROOT if ROOT else Path(default)


def remember(key,value=None):
 if not ROOT:return value
 path=ROOT/"stages.json"
 try:data=json.loads(path.read_text())
 except (OSError,ValueError):data={}
 if key in data:return data[key]
 if value is not None:
  data[key]=value
  temp=path.with_suffix(".tmp")
  temp.write_text(json.dumps(data));os.replace(temp,path)
 return value


def report(detail=None,downloaded=None,total=None):
 if not ROOT:return
 path=ROOT/"progress.json"
 try:data=json.loads(path.read_text())
 except (OSError,ValueError):data={}
 if detail is not None:data["detail"]=detail
 if downloaded is not None:data["downloaded"]=downloaded
 if total is not None:data["total"]=total
 temp=path.with_suffix(".tmp")
 temp.write_text(json.dumps(data));os.replace(temp,path)


def run(command,paths=(),total=None,detail="Downloading…",timeout=None,**kwargs):
 check=kwargs.pop("check",True)
 started=time.monotonic()
 process=subprocess.Popen(command,**kwargs)
 try:
  while process.poll() is None:
   size=0
   for path in paths:
    path=Path(path)
    try:
     size+=sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else path.stat().st_size
    except OSError:pass
   report(detail,downloaded=size,total=total)
   if timeout and time.monotonic()-started>timeout:
    process.kill();process.wait()
    raise subprocess.TimeoutExpired(command,timeout)
   time.sleep(.5)
  if check and process.returncode:raise subprocess.CalledProcessError(process.returncode,command)
  return subprocess.CompletedProcess(command,process.returncode)
 finally:
  if process.poll() is None:
   process.terminate()
   try:process.wait(timeout=3)
   except subprocess.TimeoutExpired:process.kill();process.wait()

