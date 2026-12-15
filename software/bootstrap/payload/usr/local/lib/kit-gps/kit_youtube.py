"""YouTube discovery and explicit, authenticated one-video downloads."""
from contextlib import closing
from functools import lru_cache
import json,re,secrets,subprocess,threading,time,uuid
from pathlib import Path
from flask import request,session,abort,render_template_string,redirect,flash

search_lock=threading.Lock()

@lru_cache(maxsize=16)
def search(query,window):
 if not search_lock.acquire(blocking=False):raise ValueError('Another search is running. Please try again in a moment.')
 try:
  result=subprocess.run(['/opt/kit-video/bin/yt-dlp','--ignore-config','--flat-playlist','--dump-single-json','--skip-download','--no-warnings','--socket-timeout','12','--retries','1','--extractor-retries','1','--', 'ytsearch12:'+query],capture_output=True,text=True,timeout=45)
  if result.returncode:raise ValueError('YouTube search is unavailable. Check the kit’s internet connection and try again. You can also paste a YouTube link in Manage videos.')
  entries=json.loads(result.stdout).get('entries') or []
  return [{'id':v['id'],'title':str(v.get('title') or 'Untitled video')[:300],'author':str(v.get('channel') or v.get('uploader') or 'YouTube'),'duration':int(v['duration']) if isinstance(v.get('duration'),(int,float)) else None} for v in entries if isinstance(v,dict) and re.fullmatch(r'[A-Za-z0-9_-]{11}',str(v.get('id','')))][:12]
 except (OSError,subprocess.TimeoutExpired,json.JSONDecodeError):raise ValueError('Search timed out or is unavailable. Check the kit’s internet connection and try again.')
 finally:search_lock.release()

def register(app,db,queue,media):
 with closing(db()) as c,c:
  if 'transient' not in [r[1] for r in c.execute('PRAGMA table_info(sources)')]:c.execute('ALTER TABLE sources ADD COLUMN transient INTEGER NOT NULL DEFAULT 0')
 def render(admin=False,video_id=None):
  session.setdefault('csrf',secrets.token_urlsafe(32))
  query=request.args.get('q','').strip();results=[];error=None
  if query:
   if not 2<=len(query)<=160:error='Enter a search between 2 and 160 characters.'
   else:
    try:results=search(query,int(time.time()//600))
    except ValueError as e:error=str(e)
  with closing(db()) as c:saved={row['id'] for row in c.execute('SELECT id FROM videos') if (media/row['id']/'video.mp4').is_file()}
  return render_template_string(Path('/usr/local/lib/kit-gps/youtube.html').read_text(),admin=admin,csrf=session['csrf'],query=query,results=results,error=error,video_id=video_id,saved=saved)
 @app.get('/videos/online/')
 def online_public():return render()
 @app.get('/manager/videos/online/')
 def online_admin():return render(True)
 @app.get('/videos/online/watch/<video_id>')
 def preview_public(video_id):
  if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):abort(404)
  return render(video_id=video_id)
 @app.get('/manager/videos/online/watch/<video_id>')
 def preview_admin(video_id):
  if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):abort(404)
  return render(True,video_id)
 @app.post('/manager/videos/online/download')
 def download():
  video_id=request.form.get('id','')
  if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):abort(400)
  title=(request.form.get('title','').strip() or 'YouTube · '+video_id)[:80]
  url='https://www.youtube.com/watch?v='+video_id
  with closing(db()) as c,c:
   if c.execute('SELECT 1 FROM videos WHERE id=?',(video_id,)).fetchone() and (media/video_id/'video.mp4').is_file():return redirect('/videos/watch/'+video_id,303)
   row=c.execute('SELECT id FROM sources WHERE url=?',(url,)).fetchone()
   if row:source_id=row['id']
   else:
    source_id=uuid.uuid4().hex
    c.execute('INSERT INTO sources(id,name,url,daily,transient) VALUES(?,?,?,0,1)',(source_id,title,url))
   # A deliberate selection may restore a previously removed video.
   c.execute('DELETE FROM skipped WHERE id=?',(video_id,))
  try:queue.enqueue('video',{'id':source_id},title);flash('Video queued. Open Downloads to follow progress, cancel or retry.')
  except ValueError as e:flash(str(e))
  return redirect('/manager/videos/online/watch/'+video_id,303)
