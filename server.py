import json, math, time, threading, secrets, sqlite3, os, random
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
ROOT=Path(__file__).parent; os.chdir(ROOT/'public')
DB=ROOT/'data'; DB.mkdir(exist_ok=True)
conn=sqlite3.connect(DB/'scores.sqlite',check_same_thread=False); conn.execute('CREATE TABLE IF NOT EXISTS scores (name TEXT PRIMARY KEY, kills INTEGER DEFAULT 0, deaths INTEGER DEFAULT 0)'); conn.commit()
lock=threading.RLock(); rooms={}; rng=random.Random(91)
# fixed shared map, collision bounds match client geometry
walls=[dict(x=x,z=z,w=6,d=7,h=4,color='#c4b8a0',house=True) for x,z in [(-24,-23),(-15,12),(-26,26),(18,-24),(25,8),(17,25),(-4,28),(5,-27)]]
trees=[]
for i in range(110):
 x,z=rng.uniform(-45,45),rng.uniform(-45,45)
 if abs(x)<6 or abs(z)<5 or any(math.hypot(x-w['x'],z-w['z'])<6 for w in walls): continue
 trees.append(dict(x=x,z=z,h=rng.uniform(5,9),type='tree')); walls.append(dict(x=x,z=z,w=.55,d=.55,h=3,color='#69503b',trunk=True))
def blocked(x,z): return any(abs(x-w['x'])<w['w']/2+.3 and abs(z-w['z'])<w['d']/2+.3 for w in walls)
def spawn(p):
 while True:
  x,z=random.uniform(-30,30),random.uniform(-30,30)
  if not blocked(x,z): break
 p.update(x=x,z=z,hp=100,ammo=[30,6,5],cd=0,respawn=0,reload=0)
def terrain(x,z): return math.sin(x*.18)*.32+math.cos(z*.16)*.28+math.sin((x+z)*.09)*.35+max(0,(math.hypot(x,z)-34)/20)**2*2.1
def finite(v,lo,hi):
 try: v=float(v); return max(lo,min(hi,v)) if math.isfinite(v) else 0
 except: return 0

def score(name,k,d):
 conn.execute('INSERT INTO scores VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET kills=kills+excluded.kills,deaths=deaths+excluded.deaths',(name,k,d)); conn.commit()
def step():
 while True:
  time.sleep(.05); now=time.monotonic()
  with lock:
   for room in list(rooms.values()):
    for id,p in list(room.items()):
     if now-p['seen']>20: del room[id]; continue
     if p['hp']<=0:
      if now>=p['respawn']: spawn(p)
      continue
     inp=p['input'] if now-p['seen']<.5 else {}; a=finite(inp.get('a'),-100,100); pitch=finite(inp.get('pitch'),-1.55,1.55); p.update(a=a,pitch=pitch)
     f=finite(inp.get('f'),-1,1); s=finite(inp.get('s'),-1,1); n=max(1,math.hypot(f,s)); speed=8 if inp.get('run') else 5
     x=p['x']+(math.sin(a)*f+math.cos(a)*s)*speed*.05/n; z=p['z']+(math.cos(a)*f-math.sin(a)*s)*speed*.05/n
     if abs(x)<38 and not blocked(x,p['z']): p['x']=x
     if abs(z)<38 and not blocked(p['x'],z): p['z']=z
     w=int(finite(inp.get('weapon'),0,2)); p['weapon']=w; p['cd']=max(0,p['cd']-.05)
     if p['reload'] and now>=p['reload']: p['ammo'][p['reloadweapon']]=[30,6,5][p['reloadweapon']]; p['reload']=0
     if (inp.get('reload') or not p['ammo'][w]) and not p['reload'] and p['ammo'][w]<[30,6,5][w]: p['reload']=now+1.6; p['reloadweapon']=w
     if not inp.get('fire') or p['cd'] or p['reload'] or not p['ammo'][w]: continue
     p['ammo'][w]-=1; p['cd']=[.15,.85,1.25][w]; dx,dz=math.sin(a),math.cos(a); target=None; limit=80
     for t in range(1,321):
      d=t*.25; xx=p['x']+dx*d; zz=p['z']+dz*d; yy=terrain(p['x'],p['z'])+1.6+math.tan(pitch)*d
      if any(abs(xx-b['x'])<b['w']/2 and abs(zz-b['z'])<b['d']/2 and terrain(b['x'],b['z'])<=yy<=terrain(b['x'],b['z'])+b['h'] for b in walls): limit=d; break
     for q in room.values():
      if q is p or q['hp']<=0: continue
      x,z=q['x']-p['x'],q['z']-p['z']; t=x*dx+z*dz; y=terrain(p['x'],p['z'])+1.6+math.tan(pitch)*t-terrain(q['x'],q['z'])
      if 0<t<limit and abs(x*dz-z*dx)<(.65 if w!=1 else .85) and 0<y<2.1: target=q; limit=t
     if target:
      target['hp']-= [27, max(15,85-int(limit*2)),100][w]
      if target['hp']<=0: target['hp']=0; target['respawn']=now+3; target['deaths']+=1; p['kills']+=1; score(p['name'],1,0); score(target['name'],0,1)
   for r in list(rooms):
    if not rooms[r]: del rooms[r]
class Handler(SimpleHTTPRequestHandler):
 def reply(self,obj,status=200):
  b=json.dumps(obj).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
 def do_GET(self):
  if self.path=='/api/ranking':
   with lock: self.reply([dict(name=n,kills=k,deaths=d) for n,k,d in conn.execute('SELECT name,kills,deaths FROM scores ORDER BY kills DESC,deaths ASC LIMIT 50')]); return
  super().do_GET()
 def do_POST(self):
  try:
   size=int(self.headers.get('Content-Length',0)); assert 0<size<8192; data=json.loads(self.rfile.read(size)); assert isinstance(data,dict)
   with lock:
    if self.path=='/api/join':
     name=str(data.get('name','Jugador'))[:20].strip() or 'Jugador'; r=str(data.get('room','publica'))[:24]; room=rooms.setdefault(r,{})
     if len(room)>=12: self.reply({'error':'Sala llena'},409); return
     id=secrets.token_urlsafe(24); p=dict(name=name,seen=time.monotonic(),input={},kills=0,deaths=0,a=0,pitch=0,weapon=0); spawn(p); room[id]=p; self.reply(dict(id=id,room=r,walls=walls,trees=trees)); return
    room=rooms.get(str(data.get('room')),{}); id=data.get('id'); p=room.get(id)
    if not p: self.reply({'error':'Sesión caducada'},401); return
    if self.path=='/api/leave': del room[id]; self.reply({'ok':True}); return
    if self.path!='/api/tick': self.reply({},404); return
    p['seen']=time.monotonic(); p['input']=data.get('input',{}) if isinstance(data.get('input'),dict) else {}
    def view(q): return {k:q[k] for k in ('name','x','z','a','pitch','hp','kills','deaths','weapon','ammo','reload')}
    self.reply(dict(self=view(p),others=[view(q) for i,q in room.items() if i!=id]))
  except (ValueError,TypeError,AssertionError,KeyError): self.reply({'error':'Solicitud inválida'},400)
if __name__=='__main__':
 threading.Thread(target=step,daemon=True).start(); ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8080'))),Handler).serve_forever()
