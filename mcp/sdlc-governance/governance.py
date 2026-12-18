from contextlib import contextmanager
import hashlib, json, re, sqlite3
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parents[2]
class Governance:
 def __init__(self, root=ROOT):
  self.root=Path(root).resolve(); self.config=json.loads((self.root/'config/workflow.json').read_text()); d=self.root/'.sdlc'; d.mkdir(exist_ok=True); self.db=d/'state.sqlite3'
  with self.conn() as c: c.execute('CREATE TABLE IF NOT EXISTS workflows (story TEXT PRIMARY KEY, state TEXT NOT NULL)')
 @contextmanager
 def conn(self):
  connection = sqlite3.connect(self.db, timeout=10)
  try:
   with connection:
    yield connection
  finally:
   connection.close()
 def path(self,p):
  x=(self.root/p).resolve(); x.relative_to(self.root); return x
 def digest(self,p): return hashlib.sha256(self.path(p).read_bytes()).hexdigest()
 def change(self,story,fn):
  if not re.fullmatch(r'[A-Z][A-Z0-9]+-[1-9][0-9]*',story): raise ValueError('Invalid story ID')
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE'); row=c.execute('SELECT state FROM workflows WHERE story=?',(story,)).fetchone(); s=json.loads(row[0]) if row else None; s=fn(s); c.execute('INSERT OR REPLACE INTO workflows VALUES (?,?)',(story,json.dumps(s))); return s
 def event(self,s,action,**kw): s['events'].append(dict(action=action,time=datetime.now(timezone.utc).isoformat(),**kw)); return s
 def initialize(self,story): return self.change(story,lambda s:s or {'story':story,'stage':1,'status':'ready','approvals':{},'pending':None,'retries':0,'reworks':0,'events':[]})
 def status(self,story):
  with self.conn() as c: row=c.execute('SELECT state FROM workflows WHERE story=?',(story,)).fetchone()
  if not row: raise ValueError('Initialize first')
  return json.loads(row[0])
 def check(self,s):
  for a in s['approvals'].values():
   for p,h in a['files'].items():
    if self.digest(p)!=h: raise ValueError('Approved artifact drift: '+p)
 def start(self,story):
  def f(s):
   self.check(s)
   if s['status']!='ready': raise ValueError('Stage not ready')
   s['status']='running'; return self.event(s,'start',stage=s['stage'])
  return self.change(story,f)
 def register(self,story,extra=None):
  def f(s):
   self.check(s)
   if s['status']!='running': raise ValueError('Stage not running')
   spec=self.config['stages'][s['stage']-1]; p=f'docs/stories/{story}/'+spec['artifact']; body=self.path(p).read_text(encoding='utf-8');
   for h in spec['sections']:
    match=re.search(r'^## '+re.escape(h)+r'\s*\n(.*?)(?=^## |\Z)',body,re.M|re.S)
    if not match or not re.sub(r'<!--.*?-->','',match[1],flags=re.S).strip(): raise ValueError('Missing content: '+h)
   if s['stage'] in (5,6) and not re.search(r'^## Verdict\s*\n\s*PASS\s*$',body,re.M): raise ValueError('Review/QA must PASS; route failures to rework')
   if s['stage']==3 and not re.search(r'^## Design review\s*\n\s*PASS\b',body,re.M): raise ValueError('Design must PASS')
   files={x:self.digest(x) for x in [p]+(extra or [])}; digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest(); s['pending']={'files':files,'digest':digest}; s['status']='awaiting_approval'; return self.event(s,'register',stage=s['stage'],digest=digest)
  return self.change(story,f)
 def approve(self,story,stage,digest):
  def f(s):
   self.check(s)
   if s['status']!='awaiting_approval' or s['stage']!=stage or s['pending']['digest']!=digest: raise ValueError('Approval mismatch')
   for p,h in s['pending']['files'].items():
    if self.digest(p)!=h: raise ValueError('Pending artifact drift')
   s['approvals'][str(stage)]=s['pending']; s['pending']=None; s['retries']=0; s['stage']+=1; s['status']='complete' if stage==7 else 'ready'; return self.event(s,'human_approval',stage=stage,digest=digest)
  return self.change(story,f)
 def failure(self,story,reason):
  def f(s):
   if s['status']!='running': raise ValueError('Not running')
   s['retries']+=1; s['status']='ready' if s['retries']<=self.config['transient_retries'] else 'blocked'; return self.event(s,'failure',reason=reason,stage=s['stage'])
  return self.change(story,f)
 def rework(self,story,target,reason):
  def f(s):
   if s['status']=='complete' or target not in (2,4) or target>s['stage']: raise ValueError('Invalid rework')
   s['reworks']+=1
   if s['reworks']>self.config['defect_iterations']: s['status']='blocked'; return self.event(s,'escalate',reason=reason)
   s['approvals']={k:v for k,v in s['approvals'].items() if int(k)<target}; s.update(stage=target,status='ready',pending=None,retries=0); return self.event(s,'rework',reason=reason,target=target)
  return self.change(story,f)
