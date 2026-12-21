from contextlib import contextmanager
import hashlib, json, re, sqlite3
from pathlib import Path
from datetime import datetime, timezone
import trust, workflow_report
ROOT=Path(__file__).resolve().parents[2]
SCHEMA=3
STATUSES=('ready','running','awaiting_approval','complete','blocked')
LIVING=frozenset(workflow_report.REPORT_FILES)
SESSION_OUTCOMES=('completed','interrupted','failed','abandoned')
INTEGRATION_OUTCOMES=('succeeded','failed','skipped','partial')
PUBLICATION_STATUSES=('pending','published','failed','skipped')
DECISION_KINDS=('business','technical')
_REDACT=[
 (re.compile(r'(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}'),'Bearer [REDACTED]'),
 (re.compile(r'(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret|authorization)\b(\s*[:=]\s*)("[^"]*"|\'[^\']*\'|\S+)'),r'\1\2[REDACTED]'),
 (re.compile(r'\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|\bsk-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}'),'[REDACTED]'),
 (re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}'),'[REDACTED]'),
 (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)',re.S),'[REDACTED]'),
 (re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+'),'[REDACTED-EMAIL]')]
_IDENT=re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._:/+\-]{0,119}')
_EXTERNAL=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/#+\-]{0,119}')
_URL=re.compile(r'https?://[^\s@/?#]+(?:/\S*)?')
def now(): return datetime.now(timezone.utc).isoformat()
def clean_text(v,name,limit=2000,required=True,truncate=False):
 # Free text is length-capped (no transcripts) and scrubbed of obvious credentials and e-mail addresses.
 if v is None or (isinstance(v,str) and not v.strip()):
  if required: raise ValueError(name+' is required')
  return None
 if not isinstance(v,str): raise ValueError(name+' must be text')
 if not truncate and len(v)>limit*2: raise ValueError(f'{name} exceeds {limit} characters; record a summary, not a transcript')
 t=''.join(ch for ch in v[:limit*10] if ch in '\n\t' or ord(ch)>=32).strip()
 for p,r in _REDACT: t=p.sub(r,t)
 if len(t)>limit:
  if not truncate: raise ValueError(f'{name} exceeds {limit} characters; record a summary, not a transcript')
  t=t[:limit-1]+'…'
 return t
def clean_pattern(v,name,pattern,required=True):
 if v is None or (isinstance(v,str) and not v.strip()):
  if required: raise ValueError(name+' is required')
  return None
 if not isinstance(v,str) or not pattern.fullmatch(v.strip()): raise ValueError('Invalid '+name)
 return v.strip()
def clean_url(v):
 if v is None or (isinstance(v,str) and not v.strip()): return None
 if not isinstance(v,str): raise ValueError('Invalid url')
 u=v.strip().split('#')[0].split('?')[0]
 if len(u)>500 or not _URL.fullmatch(u): raise ValueError('Invalid url')
 return u
def choice(v,name,allowed):
 if v not in allowed: raise ValueError(f'Invalid {name}; expected one of: '+', '.join(allowed))
 return v
class BlockingQuestions(ValueError):
 def __init__(self,stage,ids,action='register'):
  self.stage,self.question_ids=stage,list(ids)
  super().__init__(f"Cannot {action} stage {stage}: unresolved blocking question(s) {', '.join(self.question_ids)}. Resolve them with resolve_question first.")
class CheckpointError(ValueError):
 def __init__(self,code,message): self.code=code; super().__init__(message)
def safe_relpath(p):
 # Artifact paths must stay inside the repository and never address VCS or governance internals.
 if not isinstance(p,str) or not p or len(p)>500 or ':' in p or any(ord(c)<32 for c in p): raise CheckpointError('unsafe_path','Unsafe artifact path: '+repr(p)[:80])
 parts=p.replace('\\','/').split('/')
 if p.replace('\\','/').startswith('/') or any(x in ('','.','..') for x in parts) or parts[0].lower() in ('.git','.sdlc') or parts[-1] in LIVING: raise CheckpointError('unsafe_path','Unsafe artifact path: '+repr(p)[:80])
 return p
class Governance:
 def __init__(self, root=ROOT):
  self.timeout=10; self.root=Path(root).resolve(); self.config=json.loads((self.root/'config/workflow.json').read_text()); d=self.root/'.sdlc'; d.mkdir(exist_ok=True); self.db=d/'state.sqlite3'
  with self.conn() as c: c.execute('CREATE TABLE IF NOT EXISTS workflows (story TEXT PRIMARY KEY, state TEXT NOT NULL)')
 @contextmanager
 def conn(self):
  connection = sqlite3.connect(self.db, timeout=self.timeout)
  try:
   with connection:
    yield connection
  finally:
   connection.close()
 def path(self,p):
  x=(self.root/p).resolve(); x.relative_to(self.root); return x
 def digest(self,p): return hashlib.sha256(self.path(p).read_bytes()).hexdigest()
 def normalize(self,s):
  # Additive upgrade of legacy records; never touches approvals, pending, counters or events.
  for k in ('sessions','questions','decisions','handovers','integrations'): s.setdefault(k,[])
  for q in s['questions']:
   q.setdefault('revisions',[])
   if q.get('status')=='resolved': q.setdefault('original_answer',q.get('answer'))
  for k in ('invalidated_approvals','authorizations','imports'): s.setdefault(k,[])
  s.setdefault('human_reworks',0); s.setdefault('revision_gate',None)
  s.setdefault('next_action',None); s.setdefault('release',{'publication_status':'not_started','updated_at':None,'history':[]}); s.setdefault('report',{'ok':True,'time':None,'error':None}); s['schema']=SCHEMA
  return s
 def tx(self,story,fn):
  if not re.fullmatch(r'[A-Z][A-Z0-9]+-[1-9][0-9]*',story): raise ValueError('Invalid story ID')
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE'); row=c.execute('SELECT state FROM workflows WHERE story=?',(story,)).fetchone(); s=self.normalize(json.loads(row[0])) if row else None; s=self.normalize(fn(s)); c.execute('INSERT OR REPLACE INTO workflows VALUES (?,?)',(story,json.dumps(s))); return s
 def change(self,story,fn):
  # Commit first; reports are derived data and a report failure must never undo or hide committed state.
  return self.refresh(story,self.tx(story,fn))
 def sync(self,story):
  # Reports are written while holding the database write lock and from the state read under that lock, so a
  # slower writer can never overwrite newer reports with an older snapshot.
  try:
   with self.conn() as c:
    c.execute('BEGIN IMMEDIATE'); row=c.execute('SELECT state FROM workflows WHERE story=?',(story,)).fetchone()
    if not row: raise ValueError('Initialize first')
    s=self.normalize(json.loads(row[0])); files=workflow_report.write_reports(self.root,s,self.config)
    if not s['report'].get('ok',True) or s['report'].get('error'):
     s['report']={'ok':True,'time':now(),'error':None}; c.execute('INSERT OR REPLACE INTO workflows VALUES (?,?)',(story,json.dumps(s)))
    return s,files,None
  except Exception as e:
   err=f'{type(e).__name__}: {e}'.replace(str(self.root),'<root>')[:300]
  def f(x):
   if x['report'].get('ok',True) or x['report'].get('error')!=err: x['report']={'ok':False,'time':now(),'error':err}
   return x
  try: s=self.tx(story,f)
  except Exception: s=self.status(story)
  return s,{},err
 def refresh(self,story,s): return self.sync(story)[0]
 def refresh_reports(self,story):
  self.status(story); s,files,err=self.sync(story)
  return {'story':story,'ok':err is None,'files':{k:Path(v).relative_to(self.root).as_posix() for k,v in files.items()},'error':err}
 def event(self,s,action,**kw): s['events'].append(dict(action=action,time=now(),**kw)); return s
 def initialize(self,story): return self.change(story,lambda s:s or {'story':story,'stage':1,'status':'ready','approvals':{},'pending':None,'retries':0,'reworks':0,'events':[]})
 def status(self,story):
  with self.conn() as c: row=c.execute('SELECT state FROM workflows WHERE story=?',(story,)).fetchone()
  if not row: raise ValueError('Initialize first')
  return self.normalize(json.loads(row[0]))
 def check(self,s):
  for a in s['approvals'].values():
   for p,h in a['files'].items():
    if Path(p).name not in LIVING and self.digest(p)!=h: raise ValueError('Approved artifact drift: '+p)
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
   blocking=[q['id'] for q in s['questions'] if q['status']=='open' and q['blocking'] and q['stage']==s['stage']]
   if blocking: raise BlockingQuestions(s['stage'],blocking)
   if any(Path(x).name in LIVING for x in extra or []): raise ValueError('Living workflow reports cannot be registered as artifacts')
   spec=self.config['stages'][s['stage']-1]; p=f'docs/stories/{story}/'+spec['artifact']; body=self.path(p).read_text(encoding='utf-8');
   for h in spec['sections']:
    match=re.search(r'^## '+re.escape(h)+r'\s*\n(.*?)(?=^## |\Z)',body,re.M|re.S)
    if not match or not re.sub(r'<!--.*?-->','',match[1],flags=re.S).strip(): raise ValueError('Missing content: '+h)
   if s['stage'] in (5,6) and not re.search(r'^## Verdict\s*\n\s*PASS\s*$',body,re.M): raise ValueError('Review/QA must PASS; route failures to rework')
   if s['stage']==3 and not re.search(r'^## Design review\s*\n\s*PASS\b',body,re.M): raise ValueError('Design must PASS')
   files={x:self.digest(x) for x in [p]+(extra or [])}; digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
   gate=s.get('revision_gate')
   if gate and gate['stage']==s['stage'] and gate['digest']==digest: raise ValueError(f"Artifact unchanged since clarification revision {gate['revision']} invalidated the pending approval; update the affected artifact before registering again")
   s['revision_gate']=None; s['pending']={'files':files,'digest':digest}; s['status']='awaiting_approval'; return self.event(s,'register',stage=s['stage'],digest=digest)
  return self.change(story,f)
 def approve(self,story,stage,digest):
  def f(s):
   self.check(s)
   if s['status']!='awaiting_approval' or s['stage']!=stage or s['pending']['digest']!=digest: raise ValueError('Approval mismatch')
   for p,h in s['pending']['files'].items():
    if Path(p).name not in LIVING and self.digest(p)!=h: raise ValueError('Pending artifact drift')
   blocking=[q['id'] for q in s['questions'] if q['status']=='open' and q['blocking'] and q['stage']==stage]
   if blocking: raise BlockingQuestions(stage,blocking,'approve')
   s['approvals'][str(stage)]=s['pending']; s['pending']=None; s['retries']=0; s['stage']+=1; s['status']='complete' if stage==7 else 'ready'; return self.event(s,'human_approval',stage=stage,digest=digest)
  return self.change(story,f)
 def failure(self,story,reason):
  reason=clean_text(reason,'reason',required=False,truncate=True) or ''
  def f(s):
   if s['status']!='running': raise ValueError('Not running')
   s['retries']+=1; s['status']='ready' if s['retries']<=self.config['transient_retries'] else 'blocked'; return self.event(s,'failure',reason=reason,stage=s['stage'])
  return self.change(story,f)
 def rework(self,story,target,reason):
  reason=clean_text(reason,'reason',required=False,truncate=True) or ''
  def f(s):
   if target==1: raise ValueError('Stage 1 rework requires explicit human authorization (checkpoint CLI: rework)')
   if s['status']=='complete' or target not in (2,4) or target>s['stage']: raise ValueError('Invalid rework')
   s['reworks']+=1
   if s['reworks']>self.config['defect_iterations']: s['status']='blocked'; return self.event(s,'escalate',reason=reason)
   self.drop_approvals(s,target,'rework',reason); s.update(stage=target,status='ready',pending=None,retries=0,revision_gate=None); return self.event(s,'rework',reason=reason,target=target)
  return self.change(story,f)
 def drop_approvals(self,s,target,cause,reason):
  # Invalidated approvals leave the active set but stay on record, together with their human_approval events.
  t=now()
  for k in sorted((k for k in s['approvals'] if int(k)>=target),key=int):
   a=s['approvals'].pop(k); s['invalidated_approvals'].append(dict(stage=int(k),digest=a['digest'],files=a['files'],invalidated_at=t,cause=cause,target=target,reason=reason))
 def fingerprint(self,s): return hashlib.sha256(trust.canonical(dict(stage=s['stage'],status=s['status'],approvals={k:v['digest'] for k,v in s['approvals'].items()},events=len(s['events'])))).hexdigest()
 def authorized_rework(self,story,authorization,key,reason):
  # Not reachable from MCP: needs a human-signed authorization verified with the human-held key.
  reason=clean_text(reason,'reason',required=True,truncate=True)
  def f(s):
   if s is None: raise ValueError('Initialize first')
   if s['status']=='complete': raise ValueError('Invalid rework: workflow already complete')
   a=trust.verify_authorization(key,authorization,story,self.fingerprint(s),1)
   if any(x['nonce']==a['nonce'] for x in s['authorizations']): raise ValueError('Authorization already used')
   s['authorizations'].append(dict(nonce=a['nonce'],target=1,key_id=a['key_id'],issued_at=a['issued_at'],applied_at=now(),reason=reason))
   self.drop_approvals(s,1,'authorized_rework',reason); s['human_reworks']+=1; s.update(stage=1,status='ready',pending=None,retries=0,revision_gate=None)
   return self.event(s,'authorized_rework',reason=reason,target=1,key_id=a['key_id'])
  return self.change(story,f)
 def verify_files(self,files):
  for p,h in files.items():
   safe_relpath(p)
   try: actual=self.digest(p)
   except (OSError,ValueError): raise CheckpointError('artifact_mismatch','Artifact missing or unreadable: '+p)
   if actual!=h: raise CheckpointError('artifact_mismatch','Artifact hash mismatch: '+p)
 def restore_checkpoint(self,story,new,update_existing=False,source=None):
  # Replaces local state only if the checkpoint is a strict fast-forward of it; everything is verified before commit.
  source=source or {}
  def f(s):
   if new.get('story')!=story: raise CheckpointError('story_mismatch','Checkpoint story does not match')
   if new['stage']>len(self.config['stages'])+1: raise CheckpointError('incompatible','Checkpoint has more stages than local workflow config')
   mode='new'
   if s is not None:
    if not update_existing: raise CheckpointError('exists',f'Workflow {story} already exists locally; refusing to replace it (use --update-existing for a fast-forward)')
    old,incoming=s['events'],new['events']
    if len(incoming)<len(old) and old[:len(incoming)]==incoming: raise CheckpointError('stale','Checkpoint is older than the local workflow state')
    if incoming[:len(old)]!=old: raise CheckpointError('diverged','Checkpoint history diverges from the local workflow; refusing to overwrite')
    if len(incoming)==len(old): raise CheckpointError('identical','Checkpoint matches local state; nothing to import')
    mode='update'
   for a in new['approvals'].values(): self.verify_files(a['files'])
   if new['pending']: self.verify_files(new['pending']['files'])
   new.pop('report',None); self.normalize(new)
   # Import metadata is kept outside the event history so the restored workflow remains a fast-forwardable
   # descendant of its source; sessions left open are recovered by the next start_session.
   prior=list(s['imports']) if s else []; new['imports']=prior+[i for i in new['imports'] if i not in prior]
   new['imports'].append(dict(time=now(),mode=mode,source_digest=source.get('state_digest'),exported_at=source.get('exported_at'),key_id=source.get('key_id'),events=len(new['events'])))
   return new
  return self.change(story,f)
 # Execution-knowledge records. These never touch approvals, pending digests, stage, status or counters.
 def record(self,story,fn):
  box=[]
  def f(s):
   if s is None: raise ValueError('Initialize first')
   box.append(fn(s)); return s
  s=self.change(story,f)
  return {'record':box[0],'story':story,'stage':s['stage'],'status':s['status'],'report':s['report']}
 def nid(self,items,prefix): return f'{prefix}-{len(items)+1:03d}'
 def cur_stage(self,s): return min(s['stage'],len(self.config['stages']))
 def stage_arg(self,s,stage):
  if stage is None: return self.cur_stage(s)
  if isinstance(stage,bool) or not isinstance(stage,int) or not 1<=stage<=len(self.config['stages']): raise ValueError('Invalid stage')
  return stage
 def set_next(self,s,text): s['next_action']={'text':text,'stage':self.cur_stage(s),'status':s['status'],'time':now()}
 def start_session(self,story,agent,model=None,note=None):
  agent=clean_pattern(agent,'agent',_IDENT); model=clean_pattern(model,'model',_IDENT,False); note=clean_text(note,'note',500,False)
  def f(s):
   sid=self.nid(s['sessions'],'SES'); t=now()
   for o in s['sessions']:
    if o['ended_at'] is None:
     o.update(ended_at=t,outcome='interrupted',summary='Recovered: superseded by '+sid,recovered_by=sid); self.event(s,'session_recovered',session=o['id'],by=sid)
   r=dict(id=sid,agent=agent,model=model,stage=self.cur_stage(s),status_at_start=s['status'],started_at=t,ended_at=None,outcome=None,summary=None,note=note)
   s['sessions'].append(r); self.event(s,'session_start',session=sid,agent=agent,model=model); return r
  return self.record(story,f)
 def close_session(self,story,summary,outcome='completed',session_id=None,next_action=None):
  summary=clean_text(summary,'summary',1000); choice(outcome,'outcome',SESSION_OUTCOMES); next_action=clean_text(next_action,'next_action',500,False)
  def f(s):
   if session_id:
    r=next((x for x in s['sessions'] if x['id']==session_id),None)
    if not r: raise ValueError('Unknown session')
    if r['ended_at'] is not None: raise ValueError('Session already closed')
   else:
    r=next((x for x in reversed(s['sessions']) if x['ended_at'] is None),None)
    if not r: raise ValueError('No open session')
   r.update(ended_at=now(),outcome=outcome,summary=summary,closed_stage=self.cur_stage(s),closed_status=s['status'])
   if next_action: self.set_next(s,next_action)
   self.event(s,'session_close',session=r['id'],outcome=outcome); return r
  return self.record(story,f)
 def resolve_in(self,s,q,answer,by):
  if q['status']=='resolved':
   if q['answer']==answer: return q
   raise ValueError('Question already resolved with a different clarification; use revise_question to change it')
  q.update(status='resolved',answer=answer,original_answer=answer,answered_by=by,answered_at=now()); self.event(s,'question_resolved',question=q['id'],stage=q['stage']); return q
 def record_question(self,story,question,stage=None,asked_by=None,blocking=False,answer=None,answered_by=None):
  question=clean_text(question,'question'); asked_by=clean_pattern(asked_by,'asked_by',_IDENT,False); answered_by=clean_pattern(answered_by,'answered_by',_IDENT,False); answer=clean_text(answer,'answer',required=False)
  if not isinstance(blocking,bool): raise ValueError('blocking must be true or false')
  def f(s):
   st=self.stage_arg(s,stage)
   q=next((x for x in s['questions'] if x['status']=='open' and x['stage']==st and x['question'].casefold()==question.casefold()),None)
   if not q:
    q=dict(id=self.nid(s['questions'],'Q'),stage=st,question=question,asked_by=asked_by,blocking=blocking,status='open',asked_at=now(),answer=None,answered_by=None,answered_at=None)
    s['questions'].append(q); self.event(s,'question_opened',question=q['id'],stage=st,blocking=blocking)
   if answer: self.resolve_in(s,q,answer,answered_by)
   return q
  return self.record(story,f)
 def resolve_question(self,story,question_id,answer,answered_by=None):
  answer=clean_text(answer,'answer'); answered_by=clean_pattern(answered_by,'answered_by',_IDENT,False)
  def f(s):
   q=next((x for x in s['questions'] if x['id']==question_id),None)
   if not q: raise ValueError('Unknown question')
   return self.resolve_in(s,q,answer,answered_by)
  return self.record(story,f)
 def revise_question(self,story,question_id,answer,rationale,revised_by=None):
  answer=clean_text(answer,'answer'); rationale=clean_text(rationale,'rationale',1000); revised_by=clean_pattern(revised_by,'revised_by',_IDENT,False)
  def f(s):
   q=next((x for x in s['questions'] if x['id']==question_id),None)
   if not q: raise ValueError('Unknown question')
   if q['status']!='resolved': raise ValueError('Only a resolved question can be revised; use resolve_question')
   last=q['revisions'][-1] if q['revisions'] else None
   if last and last['revised_answer']==answer and last['rationale']==rationale: return q
   if str(q['stage']) in s['approvals']: raise ValueError(f"Question {question_id} belongs to approved stage {q['stage']}; revising it would silently change approved work. Use governed rework (human-authorised) to invalidate that approval first.")
   if q['answer']==answer: raise ValueError('Revised answer is identical to the current answer')
   n=len(q['revisions'])+1
   q['revisions'].append(dict(id=f'{question_id}-R{n}',previous_answer=q['answer'],revised_answer=answer,rationale=rationale,revised_by=revised_by,revised_at=now(),stage_status=s['status'] if q['stage']==self.cur_stage(s) else None))
   rev=q['revisions'][-1]; q['answer']=answer; self.event(s,'question_revised',question=question_id,revision=rev['id'],stage=q['stage'])
   if s['status']=='awaiting_approval' and q['stage']==s['stage']:
    # The pending approval no longer reflects the clarified requirement: withdraw it and force re-registration.
    old=s['pending']; rev['invalidated_digest']=old['digest']; s['revision_gate']=dict(stage=s['stage'],digest=old['digest'],revision=rev['id'])
    s['pending']=None; s['status']='running'; self.event(s,'pending_invalidated',stage=s['stage'],digest=old['digest'],revision=rev['id'])
   return q
  return self.record(story,f)
 def record_decision(self,story,title,decision,rationale,kind='technical',stage=None,decided_by=None,supersedes=None):
  title=clean_text(title,'title',200); decision=clean_text(decision,'decision'); rationale=clean_text(rationale,'rationale'); choice(kind,'kind',DECISION_KINDS); decided_by=clean_pattern(decided_by,'decided_by',_IDENT,False)
  def f(s):
   st=self.stage_arg(s,stage)
   d=next((x for x in s['decisions'] if x['stage']==st and x['title']==title and x['decision']==decision and not x.get('superseded_by')),None)
   if d: return d
   old=None
   if supersedes:
    old=next((x for x in s['decisions'] if x['id']==supersedes),None)
    if not old: raise ValueError('Unknown decision to supersede')
    if old.get('superseded_by'): raise ValueError('Decision already superseded')
   d=dict(id=self.nid(s['decisions'],'DEC'),stage=st,kind=kind,title=title,decision=decision,rationale=rationale,decided_by=decided_by,time=now(),supersedes=supersedes,superseded_by=None)
   if old: old['superseded_by']=d['id']
   s['decisions'].append(d); self.event(s,'decision_recorded',decision=d['id'],kind=kind,stage=st); return d
  return self.record(story,f)
 def record_handover(self,story,notes,next_action=None,blockers=None,session_id=None):
  notes=clean_text(notes,'notes',2000); next_action=clean_text(next_action,'next_action',500,False)
  if blockers is not None and (not isinstance(blockers,list) or len(blockers)>20): raise ValueError('blockers must be a list of at most 20 items')
  blockers=[clean_text(b,'blocker',500) for b in blockers or []]
  def f(s):
   sid=session_id
   if sid and not any(x['id']==sid for x in s['sessions']): raise ValueError('Unknown session')
   if not sid: sid=next((x['id'] for x in reversed(s['sessions']) if x['ended_at'] is None),None)
   h=dict(id=self.nid(s['handovers'],'HND'),time=now(),session=sid,stage=self.cur_stage(s),status=s['status'],notes=notes,next_action=next_action,blockers=blockers)
   if next_action: self.set_next(s,next_action)
   s['handovers'].append(h); self.event(s,'handover_recorded',handover=h['id'],stage=h['stage']); return h
  return self.record(story,f)
 def record_integration(self,story,system,operation,outcome,verified=False,external_id=None,url=None,detail=None,publication_status=None):
  system=clean_pattern(system,'system',_IDENT); operation=clean_pattern(operation,'operation',_IDENT); choice(outcome,'outcome',INTEGRATION_OUTCOMES)
  external_id=clean_pattern(external_id,'external_id',_EXTERNAL,False); url=clean_url(url); detail=clean_text(detail,'detail',500,False)
  if not isinstance(verified,bool): raise ValueError('verified must be true or false')
  if verified and outcome!='succeeded': raise ValueError('Only succeeded outcomes can be verified')
  if publication_status is not None:
   choice(publication_status,'publication_status',PUBLICATION_STATUSES)
   if publication_status=='published' and not (outcome=='succeeded' and verified): raise ValueError('Published requires a succeeded, verified outcome')
  def f(s):
   if publication_status is not None:
    if '7' not in s['approvals']: raise ValueError('Release publication requires stage 7 approval')
    if s['release']['publication_status']=='published': raise ValueError('Release already recorded as published')
   key=dict(system=system,operation=operation,outcome=outcome,verified=verified,external_id=external_id,url=url,detail=detail,publication_status=publication_status)
   i=next((x for x in s['integrations'] if external_id and all(x.get(k)==v for k,v in key.items())),None)
   if i: return i
   i=dict(id=self.nid(s['integrations'],'INT'),time=now(),stage=self.cur_stage(s),**key); s['integrations'].append(i)
   if publication_status is not None:
    s['release'].update(publication_status=publication_status,updated_at=i['time']); s['release']['history'].append(dict(status=publication_status,time=i['time'],integration=i['id']))
   self.event(s,'integration_recorded',integration=i['id'],system=system,outcome=outcome,verified=verified); return i
  return self.record(story,f)
