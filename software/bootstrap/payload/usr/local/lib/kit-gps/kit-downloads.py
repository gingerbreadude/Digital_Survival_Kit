"""Authenticated, read-through dashboard for service-owned durable queues."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
from urllib.request import Request,urlopen
from flask import Flask,request,abort,session,jsonify,render_template_string
from waitress import serve

app=Flask(__name__)
key=Path('/var/lib/kit-downloads/session.key')
if not key.exists():key.write_bytes(secrets.token_bytes(32))
app.secret_key=key.read_bytes()
app.config.update(MAX_CONTENT_LENGTH=1024,SESSION_COOKIE_NAME='kit_downloads',SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Strict')
OWNERS={'maps':'http://127.0.0.1:8083/jobs','library':'http://127.0.0.1:8081/jobs','video':'http://127.0.0.1:8084/manager/videos/jobs'}

def owner_call(owner,data=None):
 headers={'X-Kit-Video-Admin':'1','X-Kit-Job-Control':'1'}
 if data is not None:headers['Content-Type']='application/json'
 req=Request(OWNERS[owner],None if data is None else json.dumps(data).encode(),headers)
 with urlopen(req,timeout=4) as response:return json.load(response)

@app.before_request
def gate():
 if request.headers.get('X-Kit-Downloads-Admin')!='1':abort(403)
 if request.method=='POST' and not secrets.compare_digest(session.get('csrf',''),request.headers.get('X-Kit-CSRF','!')):abort(403)

@app.after_request
def headers(response):
 response.headers['Cache-Control']='no-store'
 response.headers['X-Content-Type-Options']='nosniff'
 response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
 return response

@app.get('/manager/downloads/')
def page():
 session.setdefault('csrf',secrets.token_urlsafe(32))
 return render_template_string(Path('/usr/local/lib/kit-gps/downloads.html').read_text(),csrf=session['csrf'])

@app.get('/manager/downloads/status')
def status():
 def fetch(owner):
  try:return {'owner':owner,**owner_call(owner)}
  except Exception:return {'owner':owner,'error':'This download service is unavailable. Other queues remain accessible.'}
 with ThreadPoolExecutor(max_workers=3) as pool:return jsonify(list(pool.map(fetch,OWNERS)))

@app.post('/manager/downloads/action')
def action():
 data=request.get_json(silent=True)
 if not isinstance(data,dict) or data.get('owner') not in OWNERS or data.get('action') not in ('cancel','retry'):abort(400)
 try:return jsonify(owner_call(data['owner'],{'id':data.get('id'),'action':data['action']}))
 except Exception as error:return jsonify(error='The service could not apply this action. Refresh to check the current state.'),409

if __name__=='__main__':serve(app,host='127.0.0.1',port=8085,threads=4)
