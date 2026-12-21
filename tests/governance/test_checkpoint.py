import contextlib, hashlib, io, json, shutil, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT/'mcp/sdlc-governance')); sys.path.insert(0,str(Path(__file__).resolve().parent))
import checkpoint, trust
from governance import BlockingQuestions, CheckpointError, Governance
from test_workflow_persistence import Base
S='STK-1'; IDENT={'name':'repo','remote':'https://example.com/org/repo.git','head':None}
class CP(Base):
 def setUp(self):
  super().setUp(); self.keys=tempfile.TemporaryDirectory(); kd=Path(self.keys.name)
  self.keyfile=kd/'trusted.key'; trust.generate_key(self.keyfile,self.root); self.key=trust.load_key(self.keyfile,self.root)
  self.otherfile=kd/'other.key'; trust.generate_key(self.otherfile,self.root); self.other=trust.load_key(self.otherfile); self.cp=kd/'cp.json'
 def tearDown(self): self.keys.cleanup(); super().tearDown()
 def make_root(self):
  d=tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); root=Path(d.name).resolve(); shutil.copytree(ROOT/'config',root/'config'); return root,Governance(root)
 def copy_artifacts(self,dst):
  shutil.copytree(self.root/'docs',dst/'docs',dirs_exist_ok=True)
  for n in ('workflow-state.md','workflow-summary.html'): (dst/'docs/stories'/S/n).unlink(missing_ok=True)
 def export(self,path=None):
  self.cp_path=Path(path or self.cp); return checkpoint.export_checkpoint(self.root,S,self.key,self.cp_path,signer='alice',identity=IDENT,force=True)
 def load(self,**kw): return checkpoint.import_checkpoint(kw.pop('root'),kw.pop('path',self.cp),kw.pop('key',self.key),identity=kw.pop('identity',IDENT),**kw)
 def rejected(self,code,root,**kw):
  with self.assertRaises(CheckpointError) as ctx: self.load(root=root,**kw)
  self.assertEqual(ctx.exception.code,code,str(ctx.exception)); return ctx.exception
 def no_workflow(self,g):
  with self.assertRaises(ValueError): g.status(S)
 def forge(self,mutate):
  doc=json.loads(self.cp.read_text()); mutate(doc['state'])
  for k,fn in (('state_digest',lambda: checkpoint._sha(doc['state'])),('summary',lambda: checkpoint.summarize(doc['state'])),('artifacts',lambda: checkpoint.artifact_hashes(doc['state']))):
   try: doc[k]=fn()
   except Exception: pass
  doc['signature']['value']=trust.sign(self.key,trust.PURPOSE_CHECKPOINT,{k:v for k,v in doc.items() if k!='signature'}); self.cp.write_text(json.dumps(doc)); return doc
 def stage_artifact(self,root,stage):
  spec=self.g.config['stages'][stage-1]; p=root/'docs/stories'/S/spec['artifact']; p.parent.mkdir(parents=True,exist_ok=True)
  p.write_text('\n'.join('## '+h+'\n'+('PASS' if h in ('Design review','Verdict') else 'Evidence') for h in spec['sections'])); return p
 def populate(self):
  self.advance(1); self.g.start_session(S,'architect',model='customendpoint/CodeMie/claude-opus-5-5')
  self.g.record_question(S,'Which pattern?',answer='Layered',answered_by='human'); self.g.record_decision(S,'Use layers','Layered','Keeps tests simple')
  self.g.record_handover(S,'Resume at design',next_action='Draft architecture'); self.g.record_integration(S,'jira','create_subtask','succeeded',verified=True,external_id='STK-9')
class RoundTripAndHandover(CP):
 def test_round_trip_cross_repository_recovery_and_resume(self):
  self.populate(); doc=self.export(); self.assertEqual(doc['summary']['stage'],2); self.assertEqual(doc['repository'],IDENT); self.assertEqual(doc['signer']['label'],'alice')
  root2,g2=self.make_root(); self.copy_artifacts(root2); self.assertFalse((root2/'docs/stories'/S/'workflow-state.md').exists())
  restored=self.load(root=root2); o,n=self.g.status(S),g2.status(S)
  for k in ('stage','status','approvals','pending','questions','decisions','handovers','integrations','retries','reworks','release','invalidated_approvals'): self.assertEqual(n[k],o[k],k)
  self.assertEqual(n['events'],o['events']); self.assertEqual(restored['events'],n['events']); self.assertEqual((n['imports'][0]['mode'],n['imports'][0]['key_id']),('new',trust.key_id(self.key)))
  md=(root2/'docs/stories'/S/'workflow-state.md').read_text(encoding='utf-8'); self.assertTrue((root2/'docs/stories'/S/'workflow-summary.html').is_file())
  for t in ('Which pattern?','Layered','Use layers','Resume at design','Checkpoint imports','STK-9'): self.assertIn(t,md)
  self.assertIn('Checkpoint imports',(root2/'docs/stories'/S/'workflow-summary.html').read_text(encoding='utf-8'))
  self.assertEqual([q for q in n['questions'] if q['status']=='open'],[]); self.assertIsNone(n['sessions'][0]['ended_at'])
  g2.start_session(S,'architect'); self.assertEqual(g2.status(S)['sessions'][0]['outcome'],'interrupted')
  g2.start(S); self.stage_artifact(root2,2); p=g2.register(S); g2.approve(S,2,p['pending']['digest']); self.assertEqual(g2.status(S)['stage'],3)
 def test_pending_approval_survives_import_and_remains_human_approvable(self):
  self.g.start(S); self.write_artifact(1); pend=self.g.register(S)['pending']; self.export()
  root2,g2=self.make_root(); self.copy_artifacts(root2); self.load(root=root2); s=g2.status(S)
  self.assertEqual((s['status'],s['pending']),('awaiting_approval',pend)); g2.approve(S,1,pend['digest']); self.assertEqual(g2.status(S)['stage'],2)
 def test_repository_identity_must_match_unless_explicitly_allowed(self):
  self.populate(); self.export(); root2,g2=self.make_root(); self.copy_artifacts(root2)
  self.rejected('identity',root2,identity={'name':'x','remote':'https://example.com/other/repo.git','head':None}); self.no_workflow(g2)
  self.load(root=root2,identity={'name':'x','remote':'https://example.com/other/repo.git','head':None},allow_different_repository=True); self.assertEqual(g2.status(S)['stage'],2)
 def test_no_credentials_or_keys_exported(self):
  self.populate(); self.export(); text=self.cp.read_text(); self.assertNotIn(self.keyfile.read_text().strip(),text); self.assertNotIn(self.otherfile.read_text().strip(),text)
  self.assertEqual(checkpoint.sanitize_remote('https://user:tok3n@github.com/o/r.git'),'https://github.com/o/r.git'); self.assertEqual(checkpoint.sanitize_remote('git@github.com:o/r.git'),'git@github.com:o/r.git')
  self.assertIn(trust.key_id(self.key),text); self.assertNotIn('"report"',text)
  inside=self.root/'bad.key'; inside.write_text('a'*64)
  with self.assertRaises(ValueError): trust.load_key(inside,self.root)
  with self.assertRaises(ValueError): trust.generate_key(self.root/'new.key',self.root)
class Rejections(CP):
 def setUp(self): super().setUp(); self.populate(); self.export(); self.root2,self.g2=self.make_root(); self.copy_artifacts(self.root2)
 def test_tampered_checkpoints_are_rejected_without_creating_state(self):
  def edit(fn):
   doc=json.loads(self.cp.read_text()); fn(doc); self.cp.write_text(json.dumps(doc))
  for fn in (lambda d:d['state']['decisions'].append({'id':'DEC-099'}),lambda d:d['state'].update(stage=3),lambda d:d['summary'].update(open_questions=5),
             lambda d:d['signature'].update(value='0'*64),lambda d:d['repository'].update(remote='https://evil.example/x.git'),lambda d:d['state']['approvals']['1'].update(digest='f'*64)):
   self.export(); edit(fn); self.rejected('tampered',self.root2); self.no_workflow(self.g2)
 def test_malformed_and_incompatible_checkpoints_are_rejected(self):
  self.cp.write_text('{not json'); self.rejected('malformed',self.root2); self.cp.write_text('[]'); self.rejected('malformed',self.root2)
  self.cp.write_bytes(b'\xff\xfe'); self.rejected('malformed',self.root2)
  for key,val,code in (('format','other','malformed'),('schema_version',2,'incompatible')):
   self.export(); doc=json.loads(self.cp.read_text()); doc[key]=val; self.cp.write_text(json.dumps(doc)); self.rejected(code,self.root2)
  self.export(); self.forge(lambda st:st.update(bogus=1)); self.rejected('incompatible',self.root2)
  self.export(); self.forge(lambda st:st.update(schema=99)); self.rejected('incompatible',self.root2)
  self.export(); self.forge(lambda st:st['events'].pop(next(i for i,e in enumerate(st['events']) if e['action']=='human_approval'))); self.rejected('malformed',self.root2)
  self.export(); self.forge(lambda st:st.update(status='awaiting_approval')); self.rejected('malformed',self.root2)
  self.export(); self.forge(lambda st:st['approvals']['1'].update(digest='a'*64)); self.rejected('malformed',self.root2)
  self.export(); self.rejected('story_mismatch',self.root2,story='STK-2'); self.no_workflow(self.g2)
 def test_unsigned_and_untrusted_checkpoints_are_rejected_and_approvals_not_restored(self):
  exc=self.rejected('untrusted',self.root2,key=self.other); self.assertIn('approvals are not restored',str(exc)); self.no_workflow(self.g2)
  doc=json.loads(self.cp.read_text()); del doc['signature']; self.cp.write_text(json.dumps(doc)); self.rejected('untrusted',self.root2)
  self.export(); doc=json.loads(self.cp.read_text()); doc['signer']['key_id']=trust.key_id(self.other); self.cp.write_text(json.dumps(doc)); self.rejected('untrusted',self.root2)
  self.no_workflow(self.g2)
 def test_unsafe_artifact_paths_are_rejected(self):
  def evil(path):
   def m(st):
    a=st['approvals']['1']; a['files']={path:next(iter(a['files'].values()))}; a['digest']=hashlib.sha256(json.dumps(a['files'],sort_keys=True).encode()).hexdigest()
   return m
  for path in ('../evil.txt','docs/../../evil.txt','/etc/passwd','C:/Windows/win.ini','C:\\Windows\\win.ini','.sdlc/state.sqlite3','.git/config','docs/stories/STK-1/workflow-state.md','a//b','docs/./x',''):
   self.export(); self.forge(evil(path)); self.rejected('unsafe_path',self.root2); self.no_workflow(self.g2)
 def test_artifact_hash_mismatch_or_missing_is_rejected(self):
  art=self.root2/'docs/stories'/S/'requirements.md'; art.write_text('tampered'); exc=self.rejected('artifact_mismatch',self.root2); self.assertIn('requirements.md',str(exc)); self.no_workflow(self.g2)
  art.unlink(); self.rejected('artifact_mismatch',self.root2); self.no_workflow(self.g2)
  self.g.start(S); self.stage_artifact(self.root,2); self.g.register(S); self.export(); root3,g3=self.make_root(); self.copy_artifacts(root3); (root3/'docs/stories'/S/'architecture.md').write_text('changed')
  self.rejected('artifact_mismatch',root3); self.no_workflow(g3)
class ExistingAndStale(CP):
 def test_existing_workflow_is_never_silently_replaced(self):
  self.populate(); self.export(); root2,g2=self.make_root(); self.copy_artifacts(root2); g2.initialize(S); g2.record_question(S,'Local only?'); before=g2.status(S)
  self.rejected('exists',root2); self.assertEqual(g2.status(S),before)
  self.rejected('diverged',root2,update_existing=True); self.assertEqual(g2.status(S),before)
 def test_fast_forward_requires_explicit_flag_and_stale_or_diverged_checkpoints_are_rejected(self):
  self.advance(1); cp1=Path(self.keys.name)/'cp1.json'; self.export(cp1); root2,g2=self.make_root(); self.copy_artifacts(root2); self.load(root=root2,path=cp1)
  self.advance(2); cp2=Path(self.keys.name)/'cp2.json'; self.export(cp2); self.copy_artifacts(root2)
  self.rejected('exists',root2,path=cp2); self.assertEqual(g2.status(S)['stage'],2)
  self.load(root=root2,path=cp2,update_existing=True); s=g2.status(S); self.assertEqual((s['stage'],sorted(s['approvals'])),  (3,['1','2'])); self.assertEqual([i['mode'] for i in s['imports']],['new','update'])
  self.rejected('stale',root2,path=cp1,update_existing=True); self.rejected('identical',root2,path=cp2,update_existing=True)
  root3,g3=self.make_root(); self.copy_artifacts(root3); self.load(root=root3,path=cp1); g3.record_question(S,'Local divergence?')
  self.rejected('diverged',root3,path=cp2,update_existing=True); self.assertEqual(len(g3.status(S)['questions']),1)
class ApprovalIntegrity(CP):
 def test_revision_during_awaiting_approval_invalidates_pending_and_requires_updated_artifact(self):
  self.g.start(S); art=self.write_artifact(1); self.g.record_question(S,'Which DB?',answer='SQLite'); old=self.g.register(S)['pending']['digest']
  self.g.revise_question(S,'Q-001','Postgres','owner decision'); s=self.fresh()
  self.assertEqual((s['stage'],s['status'],s['pending'],s['approvals']),(1,'running',None,{})); self.assertEqual(s['revision_gate']['digest'],old)
  actions=[e['action'] for e in s['events']]; self.assertIn('register',actions); self.assertIn('pending_invalidated',actions); self.assertEqual(s['questions'][0]['revisions'][0]['invalidated_digest'],old)
  with self.assertRaises(ValueError): self.g.approve(S,1,old)
  with self.assertRaises(ValueError) as ctx: self.g.register(S)
  self.assertIn('unchanged',str(ctx.exception)); self.assertEqual(self.fresh()['status'],'running')
  art.write_text(art.read_text()+'\nDecision: Postgres'); new=self.g.register(S)['pending']['digest']; self.assertNotEqual(new,old); self.assertIsNone(self.fresh()['revision_gate'])
  self.g.approve(S,1,new); self.assertEqual(self.fresh()['stage'],2)
 def test_revision_outside_approval_wait_does_not_touch_workflow_status(self):
  self.g.start(S); self.g.record_question(S,'Which DB?',answer='SQLite'); self.g.revise_question(S,'Q-001','Postgres','changed'); s=self.fresh()
  self.assertEqual((s['status'],s['revision_gate']),('running',None)); self.assertNotIn('pending_invalidated',[e['action'] for e in s['events']])
 def test_blocking_question_prevents_approval(self):
  self.g.start(S); self.write_artifact(1); digest=self.g.register(S)['pending']['digest']; self.g.record_question(S,'Late blocker?',blocking=True); before=self.fresh()
  with self.assertRaises(BlockingQuestions) as ctx: self.g.approve(S,1,digest)
  self.assertEqual(ctx.exception.question_ids,['Q-001']); self.assertIn('approve',str(ctx.exception)); after=self.fresh()
  for k in ('stage','status','approvals','pending','events'): self.assertEqual(after[k],before[k],k)
  self.g.resolve_question(S,'Q-001','no'); self.g.approve(S,1,digest); self.assertEqual(self.fresh()['stage'],2)
 def test_authorized_stage_one_rework_invalidates_all_downstream_approvals_and_keeps_history(self):
  self.advance(1); self.advance(2); self.g.record_question(S,'Scope?',stage=1,answer='Narrow'); before=self.fresh()
  with self.assertRaises(ValueError): self.g.rework(S,1,'agent tries stage 1')
  with self.assertRaises(ValueError): self.g.revise_question(S,'Q-001','Wide','scope grew')
  auth=trust.issue_authorization(self.key,S,1,'Scope grew',self.g.fingerprint(before)); s=self.g.authorized_rework(S,auth,self.key,'Scope grew')
  self.assertEqual((s['stage'],s['status'],s['approvals'],s['pending'],s['retries']),(1,'ready',{},None,0)); self.assertEqual((s['reworks'],s['human_reworks']),(before['reworks'],1))
  self.assertEqual([(i['stage'],i['digest'],i['cause']) for i in s['invalidated_approvals']],[(1,before['approvals']['1']['digest'],'authorized_rework'),(2,before['approvals']['2']['digest'],'authorized_rework')])
  self.assertEqual([e for e in s['events'] if e['action']=='human_approval'],[e for e in before['events'] if e['action']=='human_approval']); self.assertEqual(s['events'][-1]['action'],'authorized_rework')
  md=self.md(); self.assertIn('Invalidated approvals',md); self.assertIn('Human-authorized rework',md); self.assertIn('Scope grew',md)
  self.g.revise_question(S,'Q-001','Wide','scope grew'); self.assertEqual(self.fresh()['questions'][0]['original_answer'],'Narrow')
  with self.assertRaises(ValueError): self.g.authorized_rework(S,auth,self.key,'replay')
  self.advance(1); self.assertEqual(self.fresh()['stage'],2)
 def test_forged_expired_stale_or_misdirected_authorizations_are_rejected(self):
  self.advance(1); before=self.fresh(); fp=self.g.fingerprint(before); issue=lambda **k: trust.issue_authorization(**{**dict(key=self.key,story=S,target=1,reason='r',fingerprint=fp),**k})
  good=issue(); forged=dict(good,reason='something else'); retarget=dict(good,target=2)
  bad=[(issue(key=self.other),'trusted key'),(forged,'signature'),(retarget,'signature'),(issue(target=2),'target'),(issue(story='STK-2'),'story'),
       (issue(now=datetime.now(timezone.utc)-timedelta(hours=3)),'expired'),(issue(fingerprint='0'*64),'stale'),(None,'Missing'),({},'Missing')]
  for auth,text in bad:
   with self.assertRaises(ValueError) as ctx: self.g.authorized_rework(S,auth,self.key,'attempt')
   self.assertIn(text,str(ctx.exception)); self.assertEqual(self.fresh(),before)
  self.g.record_question(S,'State moves on'); 
  with self.assertRaises(ValueError) as ctx: self.g.authorized_rework(S,good,self.key,'late')
  self.assertIn('stale',str(ctx.exception)); self.assertEqual(sorted(self.fresh()['approvals']),['1'])
 def test_complete_workflow_cannot_be_reworked_even_with_authorization(self):
  for n in range(1,8): self.advance(n)
  s=self.fresh(); auth=trust.issue_authorization(self.key,S,1,'r',self.g.fingerprint(s))
  with self.assertRaises(ValueError): self.g.authorized_rework(S,auth,self.key,'r')
  self.assertEqual(self.fresh(),s)
 def test_existing_rework_now_retains_invalidated_approvals(self):
  for n in (1,2,3): self.advance(n)
  digests={k:v['digest'] for k,v in self.fresh()['approvals'].items()}; self.g.rework(S,2,'design gap'); s=self.fresh()
  self.assertEqual(sorted(s['approvals']),['1']); self.assertEqual([(i['stage'],i['digest'],i['cause']) for i in s['invalidated_approvals']],[(2,digests['2'],'rework'),(3,digests['3'],'rework')]); self.assertEqual(s['reworks'],1)
class Cli(CP):
 def run_cli(self,*argv,confirm=None):
  out,err=io.StringIO(),io.StringIO()
  with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err): rc=checkpoint.main(['--root',str(argv[0]),*argv[1:]],confirm=confirm)
  return rc,out.getvalue(),err.getvalue()
 def test_keygen_export_verify_import_flow(self):
  newkey=Path(self.keys.name)/'cli.key'; rc,out,_=self.run_cli(self.root,'keygen','--out',str(newkey)); self.assertEqual(rc,0); self.assertNotIn(newkey.read_text().strip(),out)
  self.assertEqual(self.run_cli(self.root,'keygen','--out',str(newkey))[0],2)
  self.assertEqual(self.run_cli(self.root,'keygen','--out',str(self.root/'in.key'))[0],2)
  self.populate(); cpf=Path(self.keys.name)/'cli-cp.json'
  self.assertEqual(self.run_cli(self.root,'export','--story',S,'--out',str(cpf),'--key-file',str(newkey))[0],0); self.assertEqual(self.run_cli(self.root,'export','--story',S,'--out',str(cpf),'--key-file',str(newkey))[0],2)
  self.assertEqual(self.run_cli(self.root,'verify',str(cpf),'--key-file',str(newkey))[0],0); rc,_,err=self.run_cli(self.root,'verify',str(cpf),'--key-file',str(self.keyfile)); self.assertEqual(rc,2); self.assertIn('untrusted',err)
  root2,g2=self.make_root(); self.copy_artifacts(root2); asked=[]
  self.assertEqual(self.run_cli(root2,'import',str(cpf),'--key-file',str(newkey),confirm=lambda p:asked.append(p) or False)[0],1); self.no_workflow(g2); self.assertIn('STK-1',asked[0])
  with mock.patch.object(sys,'stdin',io.StringIO('yes\n')): rc,_,err=self.run_cli(root2,'import',str(cpf),'--key-file',str(newkey)); self.assertEqual(rc,2); self.assertIn('Human confirmation',err); self.no_workflow(g2)
  rc,out,_=self.run_cli(root2,'import',str(cpf),'--key-file',str(newkey),confirm=lambda p:True); self.assertEqual(rc,0); self.assertIn('workflow-state.md',out); self.assertEqual(g2.status(S)['stage'],2)
  self.assertEqual(self.run_cli(root2,'import',str(cpf),'--key-file',str(newkey),confirm=lambda p:True)[0],2)
 def test_stage_one_rework_requires_confirmation_and_key(self):
  self.advance(1); self.assertEqual(self.fresh()['stage'],2)
  self.assertEqual(self.run_cli(self.root,'rework','--story',S,'--reason','scope','--key-file',str(self.keyfile),confirm=lambda p:False)[0],1); self.assertEqual(self.fresh()['stage'],2)
  with mock.patch.object(sys,'stdin',io.StringIO('yes\n')): self.assertEqual(self.run_cli(self.root,'rework','--story',S,'--reason','scope','--key-file',str(self.keyfile))[0],2)
  self.assertEqual(self.fresh()['stage'],2); self.assertEqual(self.run_cli(self.root,'rework','--story',S,'--reason','scope',confirm=lambda p:True)[0],2)
  rc,out,_=self.run_cli(self.root,'rework','--story',S,'--reason','scope','--key-file',str(self.keyfile),confirm=lambda p:True); self.assertEqual(rc,0)
  s=self.fresh(); self.assertEqual((s['stage'],s['approvals'],s['human_reworks']),(1,{},1)); self.assertEqual(s['authorizations'][0]['key_id'],trust.key_id(self.key))
 def test_mcp_server_exposes_no_checkpoint_import_or_authorization_surface(self):
  text=(ROOT/'mcp/sdlc-governance/server.py').read_text(encoding='utf-8').lower()
  for word in ('checkpoint','authorized_rework','restore','trust','key'): self.assertNotIn(word,text)
if __name__=='__main__': unittest.main()
