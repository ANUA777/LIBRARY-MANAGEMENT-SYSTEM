import contextlib, hashlib, importlib.util, inspect, json, shutil, sqlite3, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT/'mcp/sdlc-governance'))
import workflow_report
import governance
from governance import Governance
S='STK-1'
class Base(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name).resolve(); shutil.copytree(ROOT/'config',self.root/'config'); self.g=Governance(self.root)
  self.assertTrue(str(self.g.db).startswith(str(self.root)))
  self.g.initialize(S); self.dir=self.root/'docs/stories'/S
 def tearDown(self): self.tmp.cleanup()
 def fresh(self): return Governance(self.root).status(S)
 def md(self): return (self.dir/'workflow-state.md').read_text(encoding='utf-8')
 def page(self): return (self.dir/'workflow-summary.html').read_text(encoding='utf-8')
 def write_artifact(self,stage):
  spec=self.g.config['stages'][stage-1]; p=self.dir/spec['artifact']; p.parent.mkdir(parents=True,exist_ok=True)
  p.write_text('\n'.join('## '+h+'\n'+('PASS' if h in ('Design review','Verdict') else 'Evidence') for h in spec['sections'])); return p
 def advance(self,stage):
  self.g.start(S); self.write_artifact(stage); s=self.g.register(S); return self.g.approve(S,stage,s['pending']['digest'])
 def legacy_state(self):
  self.write_artifact(1); rel='docs/stories/STK-1/requirements.md'; h=hashlib.sha256((self.root/rel).read_bytes()).hexdigest(); d='d'*64
  legacy={'story':S,'stage':2,'status':'ready','approvals':{'1':{'files':{rel:h},'digest':d}},'pending':None,'retries':0,'reworks':0,
   'events':[{'action':'human_approval','time':'2026-01-01T00:00:00+00:00','stage':1,'digest':d}]}
  with contextlib.closing(sqlite3.connect(self.g.db)) as c:
   with c: c.execute('INSERT OR REPLACE INTO workflows VALUES (?,?)',(S,json.dumps(legacy)))
  return legacy,rel
class Persistence(Base):
 def test_legacy_state_is_compatible(self):
  legacy,rel=self.legacy_state(); s=self.fresh()
  for k in ('sessions','questions','decisions','handovers','integrations'): self.assertEqual(s[k],[])
  self.assertEqual(s['release']['publication_status'],'not_started'); self.assertEqual(s['approvals'],legacy['approvals']); self.assertEqual(s['stage'],2)
  self.g.start(S); self.g.record_question(S,'Which table?')
  s=self.fresh(); self.assertEqual(s['status'],'running'); self.assertEqual(s['approvals'],legacy['approvals']); self.assertEqual(s['schema'],3)
  self.assertIn('2026-01-01T00:00:00+00:00',self.md()); self.assertIn(rel,self.md())
  (self.root/rel).write_text('tampered')
  with self.assertRaises(ValueError): self.g.register(S)
 def test_question_persists_before_approval_and_resolves_without_duplicates(self):
  self.g.start(S); a=self.g.record_question(S,'Which DB?',asked_by='requirements',blocking=True)
  qid=a['record']['id']; self.assertEqual(qid,'Q-001'); self.assertEqual(a['status'],'running')
  s=self.fresh(); self.assertEqual(s['questions'][0]['status'],'open'); self.assertIsNone(s['pending'])
  self.assertIn('Which DB?',self.md()); self.assertIn('Open questions and blockers',self.md())
  self.assertEqual(self.g.record_question(S,'which db?')['record']['id'],qid); self.assertEqual(len(self.fresh()['questions']),1)
  r=self.g.resolve_question(S,qid,'SQLite',answered_by='human'); self.assertEqual(r['record']['status'],'resolved')
  self.g.resolve_question(S,qid,'SQLite')
  with self.assertRaises(ValueError): self.g.resolve_question(S,qid,'Postgres')
  with self.assertRaises(ValueError): self.g.resolve_question(S,'Q-099','x')
  s=self.fresh(); self.assertEqual(len(s['questions']),1); self.assertEqual(s['questions'][0]['answer'],'SQLite'); self.assertIn('SQLite',self.md())
  self.assertEqual(self.g.record_question(S,'Answered at once',answer='yes')['record']['status'],'resolved')
  self.write_artifact(1); p=self.g.register(S); self.g.approve(S,1,p['pending']['digest']); self.assertEqual(self.fresh()['questions'][0]['answer'],'SQLite')
 def test_session_closure_and_recovery(self):
  a=self.g.start_session(S,'requirements',model='customendpoint/CodeMie/claude-sonnet-5-5'); self.assertEqual(a['record']['id'],'SES-001')
  self.assertIsNone(Governance(self.root).status(S)['sessions'][0]['ended_at'])
  b=self.g.start_session(S,'architect'); s=self.fresh()
  self.assertEqual(s['sessions'][0]['outcome'],'interrupted'); self.assertEqual(s['sessions'][0]['recovered_by'],b['record']['id'])
  with self.assertRaises(ValueError): self.g.close_session(S,'done',outcome='bogus')
  with self.assertRaises(ValueError): self.g.close_session(S,'done',session_id='SES-009')
  c=self.g.close_session(S,'Finished requirements',next_action='Start stage 1'); self.assertEqual(c['record']['id'],'SES-002')
  self.assertEqual(self.fresh()['next_action']['text'],'Start stage 1'); self.assertIn('Finished requirements',self.md()); self.assertIn('Start stage 1',self.md())
  with self.assertRaises(ValueError): self.g.close_session(S,'again',session_id='SES-002')
  with self.assertRaises(ValueError): self.g.close_session(S,'none open')
  self.assertIn('Not recorded',self.md())
 def test_decisions_handover_and_sanitizing(self):
  d=self.g.record_decision(S,'Use SQLite','Keep SQLite','Existing persistence',kind='technical',decided_by='human')['record']
  self.assertEqual(d['id'],'DEC-001'); self.assertEqual(self.g.record_decision(S,'Use SQLite','Keep SQLite','Existing persistence')['record']['id'],'DEC-001')
  e=self.g.record_decision(S,'Use Postgres','Switch','Scale',kind='business',supersedes='DEC-001')['record']; s=self.fresh()
  self.assertEqual(s['decisions'][0]['superseded_by'],e['id']); self.assertIn('Superseded by DEC-002',self.md())
  for bad in (dict(kind='x'),dict(rationale=' '),dict(supersedes='DEC-001'),dict(supersedes='DEC-404'),dict(stage=99)):
   args=dict(title='t',decision='d',rationale='r'); args.update(bad)
   with self.assertRaises(ValueError): self.g.record_decision(S,**args)
  self.g.start_session(S,'developer'); h=self.g.record_handover(S,'Resume at task 2 password=hunter2 mail me@example.com',next_action='Finish TASK-02',blockers=['Waiting on API key'])['record']
  self.assertEqual(h['session'],'SES-001'); text=json.dumps(self.fresh())
  self.assertNotIn('hunter2',text); self.assertNotIn('me@example.com',text); self.assertIn('[REDACTED]',text)
  self.assertIn('Waiting on API key',self.md()); self.assertIn('Finish TASK-02',self.md())
  with self.assertRaises(ValueError): self.g.record_handover(S,'x'*5000)
  with self.assertRaises(ValueError): self.g.record_handover(S,'x',session_id='SES-404')
  with self.assertRaises(ValueError): self.g.record_question(S,'q',stage=0)
 def test_integration_validation_and_dedupe(self):
  i=self.g.record_integration(S,'jira','create_subtask','succeeded',verified=True,external_id='STK-2',url='https://x.atlassian.net/browse/STK-2?token=abc#frag',detail='readback ok')['record']
  self.assertEqual(i['url'],'https://x.atlassian.net/browse/STK-2'); self.assertEqual(self.g.record_integration(S,'jira','create_subtask','succeeded',verified=True,external_id='STK-2',url='https://x.atlassian.net/browse/STK-2',detail='readback ok')['record']['id'],i['id'])
  for bad in (dict(outcome='ok'),dict(outcome='failed',verified=True),dict(url='javascript:alert(1)'),dict(url='https://user:pw@host/x'),dict(external_id='bad id'),dict(publication_status='bogus')):
   args=dict(system='jira',operation='op',outcome='succeeded'); args.update(bad)
   with self.assertRaises(ValueError): self.g.record_integration(S,**args)
  self.assertIn('STK-2',self.md()); self.assertNotIn('abc',json.dumps(self.fresh()))
class Reports(Base):
 def test_reports_generated_automatically_and_escaped(self):
  self.assertTrue((self.dir/'workflow-state.md').is_file()); self.assertTrue((self.dir/'workflow-summary.html').is_file())
  self.g.record_decision(S,'<script>alert(1)</script>','a|b <b>bold</b>','[x](javascript:alert(1)) & "quotes"')
  md,page=self.md(),self.page()
  for h in ('## Summary','## Stage tracker','## Registered artifacts','## Questions and clarifications','## Decisions','## Failure, retry and rework history','## Session history','## Handover notes','## Integration status'): self.assertIn(h,md)
  self.assertNotIn('<script>',md); self.assertIn('a\\|b',md); self.assertNotIn('[x](javascript',md)
  self.assertNotIn('<script>',page); self.assertIn('&lt;script&gt;',page); self.assertIn('&quot;quotes&quot;',page); self.assertNotIn('<b>bold</b>',page)
  for t in ('stage progression','approval','decisions','execution events','integration status'): self.assertIn(t,page.lower())
  for t in ('http://','https://','<link','<script','src='): self.assertNotIn(t,page)
 def test_regeneration_is_idempotent_and_restores_deleted_reports(self):
  self.g.record_question(S,'Q?'); before=(self.md(),self.page())
  for n in workflow_report.REPORT_FILES: (self.dir/n).unlink()
  r=self.g.refresh_reports(S); self.assertTrue(r['ok']); self.assertEqual(sorted(r['files']),sorted(workflow_report.REPORT_FILES)); self.assertEqual(r['files']['workflow-state.md'],'docs/stories/STK-1/workflow-state.md')
  self.assertEqual((self.md(),self.page()),before); self.g.refresh_reports(S); self.assertEqual((self.md(),self.page()),before)
 def test_report_failure_does_not_lose_state_and_recovers(self):
  with mock.patch.object(workflow_report,'write_reports',side_effect=OSError('disk full')):
   r=self.g.record_question(S,'Persist me?')
  self.assertFalse(r['report']['ok']); self.assertIn('disk full',r['report']['error']); s=self.fresh()
  self.assertEqual(s['questions'][0]['question'],'Persist me?'); self.assertFalse(s['report']['ok'])
  self.assertNotIn('Persist me?',self.md())
  with mock.patch.object(workflow_report,'write_reports',side_effect=OSError('still broken')): self.assertFalse(self.g.refresh_reports(S)['ok'])
  self.assertTrue(self.g.refresh_reports(S)['ok']); self.assertTrue(self.fresh()['report']['ok']); self.assertIn('Persist me?',self.md())
  with mock.patch.object(workflow_report,'write_reports',side_effect=OSError('x')): self.g.record_question(S,'second?')
  self.g.record_question(S,'third?'); self.assertTrue(self.fresh()['report']['ok']); self.assertIn('second?',self.md())
 def test_atomic_replace_failure_keeps_previous_report(self):
  self.g.record_question(S,'old'); old=(self.md(),self.page())
  with mock.patch.object(workflow_report.os,'replace',side_effect=PermissionError('locked')): r=self.g.record_decision(S,'T','D','R')
  self.assertFalse(r['report']['ok']); self.assertEqual((self.md(),self.page()),old); self.assertEqual(list(self.dir.glob('*.tmp')),[]); self.assertEqual(len(self.fresh()['decisions']),1)
 def test_session_closure_refreshes_reports(self):
  self.g.start_session(S,'qa'); (self.dir/'workflow-state.md').unlink(); self.g.close_session(S,'QA done',outcome='completed'); self.assertIn('QA done',self.md())
class Integrity(Base):
 def test_records_do_not_change_approval_state_and_rework_keeps_knowledge(self):
  self.advance(1); self.advance(2); s0=self.fresh(); self.assertEqual(s0['stage'],3)
  self.g.record_question(S,'Open?'); self.g.record_decision(S,'D','d','r'); self.g.start_session(S,'design-planner'); self.g.record_handover(S,'notes')
  s1=self.fresh()
  for k in ('approvals','stage','status','pending','retries','reworks'): self.assertEqual(s1[k],s0[k],k)
  self.g.start(S); self.write_artifact(3); p=self.g.register(S); digest=p['pending']['digest']
  self.g.record_question(S,'During approval wait?'); self.assertEqual(self.fresh()['pending']['digest'],digest); self.assertEqual(self.fresh()['status'],'awaiting_approval')
  self.g.approve(S,3,digest); self.g.rework(S,2,'design gap'); s2=self.fresh()
  self.assertEqual(sorted(s2['approvals']),['1']); self.assertEqual(s2['stage'],2); self.assertEqual(s2['reworks'],1)
  self.assertEqual(len(s2['questions']),2); self.assertEqual(len(s2['decisions']),1)
  self.assertIn('design gap',self.md()); self.assertIn('rework',self.md())
  self.g.start(S); self.g.failure(S,'timeout'); self.assertIn('timeout',self.md()); self.assertEqual(self.fresh()['retries'],1)
  for _ in range(2): self.g.start(S); self.g.failure(S,'timeout')
  self.assertEqual(self.fresh()['status'],'blocked')
  with self.assertRaises(ValueError): self.g.start(S)
 def test_reworks_still_escalate_after_limit(self):
  self.advance(1)
  for _ in range(3): self.advance(2); self.g.rework(S,2,'again')
  self.assertEqual(self.fresh()['reworks'],3); self.advance(2); self.g.rework(S,2,'last'); self.assertEqual(self.fresh()['status'],'blocked')
 def test_living_reports_excluded_from_hashes_and_cannot_be_registered(self):
  self.g.start(S); self.write_artifact(1)
  for name in workflow_report.REPORT_FILES:
   with self.assertRaises(ValueError): self.g.register(S,[f'docs/stories/{S}/{name}'])
  s=self.g.register(S); self.assertEqual(list(s['pending']['files']),['docs/stories/STK-1/requirements.md'])
  self.g.record_decision(S,'D','d','r'); self.g.approve(S,1,s['pending']['digest'])
  for _ in range(2): self.g.record_question(S,'q%d'%_)
  self.assertEqual(self.g.start(S)['status'],'running'); self.assertNotIn('workflow-',json.dumps(self.fresh()['approvals']))
  self.assertIn('Approved',self.md())
 def test_drift_still_detected_after_reports_refresh(self):
  self.advance(1); self.g.record_question(S,'q'); p=self.dir/'requirements.md'; p.write_text('changed')
  with self.assertRaises(ValueError): self.g.start(S)
 def test_governance_completion_separate_from_release_publication(self):
  for n in range(1,7): self.advance(n)
  with self.assertRaises(ValueError): self.g.record_integration(S,'github','create_pr','succeeded',verified=True,publication_status='published')
  self.advance(7); s=self.fresh(); self.assertEqual(s['status'],'complete'); self.assertEqual(s['release']['publication_status'],'not_started')
  self.assertIn('Governance complete; release publication is not_started',self.md()); self.assertIn('Governance: Complete',self.page()); self.assertIn('Release publication: not_started',self.page())
  approvals=json.dumps(s['approvals'],sort_keys=True)
  with self.assertRaises(ValueError): self.g.record_integration(S,'github','create_pr','succeeded',publication_status='published')
  with self.assertRaises(ValueError): self.g.record_integration(S,'github','create_pr','failed',publication_status='published')
  self.g.record_integration(S,'github','create_pr','failed',detail='auth',publication_status='failed'); self.assertEqual(self.fresh()['release']['publication_status'],'failed')
  r=self.g.record_integration(S,'github','create_pr','succeeded',verified=True,external_id='PR-7',publication_status='published'); s=self.fresh()
  self.assertEqual(s['release']['publication_status'],'published'); self.assertEqual(s['status'],'complete'); self.assertEqual(json.dumps(s['approvals'],sort_keys=True),approvals)
  self.assertEqual([h['status'] for h in s['release']['history']],['failed','published']); self.assertIn('None: governance and release publication are both complete',self.md())
  with self.assertRaises(ValueError): self.g.record_integration(S,'github','merge','succeeded',verified=True,external_id='PR-8',publication_status='published')
class ServerTools(Base):
 def load(self):
  class Fake:
   def __init__(self,name): self.tools={}
   def tool(self):
    def d(fn): self.tools[fn.__name__]=fn; return fn
    return d
  gov=types.ModuleType('governance'); gov.Governance=lambda: Governance(self.root); fm=types.ModuleType('mcp.server.fastmcp'); fm.FastMCP=Fake
  mods={'mcp':types.ModuleType('mcp'),'mcp.server':types.ModuleType('mcp.server'),'mcp.server.fastmcp':fm,'governance':gov}
  with mock.patch.dict(sys.modules,mods):
   spec=importlib.util.spec_from_file_location('server_under_test',ROOT/'mcp/sdlc-governance/server.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
  return m.mcp.tools
 def test_tools_registered_with_expected_signatures_and_no_approval_surface(self):
  t=self.load()
  for name in ('initialize','status','start','register','failure','rework'): self.assertIn(name,t)
  expected={'start_session':['story','agent','model','note'],'close_session':['story','summary','outcome','session_id','next_action'],
   'record_question':['story','question','stage','asked_by','blocking','answer','answered_by'],'resolve_question':['story','question_id','answer','answered_by'],
   'revise_question':['story','question_id','answer','rationale','revised_by'],
   'record_decision':['story','title','decision','rationale','kind','stage','decided_by','supersedes'],'record_handover':['story','notes','next_action','blockers','session_id'],
   'record_integration':['story','system','operation','outcome','verified','external_id','url','detail','publication_status'],'refresh_reports':['story']}
  for name,params in expected.items(): self.assertEqual(list(inspect.signature(t[name]).parameters),params,name)
  self.assertFalse([n for n in t if 'approv' in n.lower()])
 def test_tools_run_end_to_end_in_isolated_root(self):
  t=self.load(); t['start_session'](S,'orchestrator'); q=t['record_question'](S,'Scope?')['record']['id']; t['resolve_question'](S,q,'Phase 1')
  self.assertTrue(t['refresh_reports'](S)['ok']); self.assertIn('Phase 1',self.md()); self.assertEqual(t['status'](S)['approvals'],{})
class BlockingQuestions(Base):
 def test_unresolved_blocking_question_prevents_registration_without_state_change(self):
  self.g.start(S); self.write_artifact(1)
  self.g.record_question(S,'Which DB?',blocking=True); self.g.record_question(S,'Which ORM?',blocking=True); self.g.record_question(S,'Nice to know?')
  self.g.record_question(S,'Future stage?',stage=2,blocking=True)
  before=self.fresh()
  with self.assertRaises(governance.BlockingQuestions) as ctx: self.g.register(S)
  self.assertEqual(ctx.exception.question_ids,['Q-001','Q-002']); self.assertIsInstance(ctx.exception,ValueError)
  for text in ('Q-001','Q-002','stage 1','resolve_question'): self.assertIn(text,str(ctx.exception))
  self.assertNotIn('Q-003',str(ctx.exception)); self.assertNotIn('Q-004',str(ctx.exception))
  after=self.fresh()
  for k in ('stage','status','approvals','pending','events','retries','reworks'): self.assertEqual(after[k],before[k],k)
  self.g.resolve_question(S,'Q-001','SQLite')
  with self.assertRaises(governance.BlockingQuestions) as ctx: self.g.register(S)
  self.assertEqual(ctx.exception.question_ids,['Q-002'])
  self.g.resolve_question(S,'Q-002','None'); s=self.g.register(S); self.assertEqual(s['status'],'awaiting_approval')
  self.g.approve(S,1,s['pending']['digest']); self.assertEqual(self.fresh()['stage'],2)
 def test_blocking_question_blocks_only_its_own_stage_and_survives_rework(self):
  self.advance(1); self.g.record_question(S,'Arch?',blocking=True); self.g.start(S); self.write_artifact(2)
  with self.assertRaises(governance.BlockingQuestions): self.g.register(S)
  self.g.resolve_question(S,'Q-001','ok'); s=self.g.register(S); self.g.approve(S,2,s['pending']['digest']); self.assertEqual(self.fresh()['stage'],3)
class QuestionRevision(Base):
 def answered(self,stage=None):
  self.g.record_question(S,'Which DB?',stage=stage,blocking=True); self.g.resolve_question(S,'Q-001','SQLite',answered_by='human')
 def test_revision_preserves_original_and_records_rationale(self):
  self.g.record_question(S,'Open one?')
  with self.assertRaises(ValueError): self.g.revise_question(S,'Q-001','x','why')
  q=self.g.record_question(S,'Which DB?',answer='SQLite',answered_by='human')['record']['id']
  with self.assertRaises(ValueError) as ctx: self.g.resolve_question(S,q,'Postgres')
  self.assertIn('revise_question',str(ctx.exception))
  r=self.g.revise_question(S,q,'Postgres','Scale requirement from the product owner',revised_by='human')['record']
  self.assertEqual(r['answer'],'Postgres'); self.assertEqual(r['original_answer'],'SQLite'); rev=r['revisions'][0]
  self.assertEqual((rev['id'],rev['previous_answer'],rev['revised_answer'],rev['revised_by']),(q+'-R1','SQLite','Postgres','human')); self.assertTrue(rev['revised_at'])
  self.g.revise_question(S,q,'MySQL','Licensing review'); s=self.fresh(); stored=[x for x in s['questions'] if x['id']==q][0]
  self.assertEqual([x['previous_answer'] for x in stored['revisions']],['SQLite','Postgres']); self.assertEqual(stored['original_answer'],'SQLite'); self.assertEqual(stored['answer'],'MySQL')
  md=self.md()
  for t in ('Original: SQLite','Postgres','Scale requirement from the product owner','MySQL','Licensing review',q+'-R2'): self.assertIn(t,md)
  self.assertIn('question_revised',md)
 def test_revision_is_idempotent_and_validated(self):
  self.answered(); a=self.g.revise_question(S,'Q-001','Postgres','scale'); b=self.g.revise_question(S,'Q-001','Postgres','scale')
  self.assertEqual(len(b['record']['revisions']),1); self.assertEqual(len(a['record']['revisions']),1)
  for args in (('Q-001','Postgres','different rationale'),('Q-001','MySQL',' '),('Q-404','x','y'),('Q-001',' ','y')):
   with self.assertRaises(ValueError): self.g.revise_question(S,*args)
  self.assertEqual(len(self.fresh()['questions'][0]['revisions']),1)
 def test_revision_of_approved_stage_requires_governed_rework(self):
  self.advance(1); self.g.record_question(S,'Which pattern?',stage=2,answer='Layered'); self.g.start(S); self.write_artifact(2); p=self.g.register(S); self.g.approve(S,2,p['pending']['digest'])
  before=self.fresh(); self.assertEqual(sorted(before['approvals']),['1','2'])
  with self.assertRaises(ValueError) as ctx: self.g.revise_question(S,'Q-001','Hexagonal','Reviewer preference')
  self.assertIn('governed rework',str(ctx.exception)); after=self.fresh()
  for k in ('approvals','stage','status','pending','events'): self.assertEqual(after[k],before[k],k)
  self.assertEqual(after['questions'][0]['answer'],'Layered'); self.assertEqual(after['questions'][0]['revisions'],[])
  self.g.rework(S,2,'requirements clarification'); self.assertEqual(sorted(self.fresh()['approvals']),['1'])
  self.g.revise_question(S,'Q-001','Hexagonal','Reviewer preference'); q=self.fresh()['questions'][0]; self.assertEqual((q['answer'],q['original_answer']),('Hexagonal','Layered'))
  self.assertEqual(sorted(self.fresh()['approvals']),['1'])
  self.g.record_question(S,'Stage one?',stage=1,answer='yes')
  with self.assertRaises(ValueError): self.g.revise_question(S,'Q-002','no','changed mind')
 def test_revision_while_awaiting_approval_invalidates_pending_approval(self):
  self.g.start(S); self.write_artifact(1); self.g.record_question(S,'Which DB?',answer='SQLite'); s=self.g.register(S); digest=s['pending']['digest']
  self.g.revise_question(S,'Q-001','Postgres','late change'); s=self.fresh(); self.assertIsNone(s['pending']); self.assertEqual(s['status'],'running')
  self.assertEqual(s['questions'][0]['revisions'][0]['invalidated_digest'],digest); self.assertIn('invalidated pending approval',self.md())
  with self.assertRaises(ValueError): self.g.approve(S,1,digest)
 def test_legacy_resolved_question_can_be_revised(self):
  legacy,_=self.legacy_state(); legacy['questions']=[{'id':'Q-001','stage':2,'question':'Old?','asked_by':None,'blocking':False,'status':'resolved','asked_at':'2026-01-01T00:00:00+00:00','answer':'A','answered_by':None,'answered_at':'2026-01-02T00:00:00+00:00'}]
  with contextlib.closing(sqlite3.connect(self.g.db)) as c:
   with c: c.execute('INSERT OR REPLACE INTO workflows VALUES (?,?)',(S,json.dumps(legacy)))
  self.assertEqual(self.fresh()['questions'][0]['original_answer'],'A'); q=self.g.revise_question(S,'Q-001','B','new info')['record']
  self.assertEqual((q['original_answer'],q['answer'],len(q['revisions'])),('A','B',1))
class ConcurrencyAndTransactions(Base):
 def test_render_holds_write_lock_and_reads_latest_state(self):
  real=workflow_report.write_reports; seen={}; rival=Governance(self.root); rival.timeout=0.2
  def probe(root,state,config):
   with self.assertRaises(sqlite3.OperationalError): rival.tx(S,lambda s:s)
   seen['questions']=[q['question'] for q in state['questions']]; return real(root,state,config)
  with mock.patch.object(workflow_report,'write_reports',side_effect=probe): r=self.g.record_question(S,'Locked render?')
  self.assertEqual(seen['questions'],['Locked render?']); self.assertTrue(r['report']['ok']); self.assertIn('Locked render?',self.md())
 def test_concurrent_updates_leave_reports_matching_final_state(self):
  from concurrent.futures import ThreadPoolExecutor
  def work(i): return Governance(self.root).record_question(S,f'Concurrent question {i}?')['record']['id']
  with ThreadPoolExecutor(8) as pool: ids=list(pool.map(work,range(8)))
  self.assertEqual(sorted(ids),[f'Q-{n:03d}' for n in range(1,9)]); s=self.fresh(); self.assertEqual(len(s['questions']),8); self.assertTrue(s['report']['ok'])
  for i in range(8): self.assertIn(f'Concurrent question {i}?',self.md()); self.assertIn(f'Concurrent question {i}?',self.page())
  self.assertEqual(list(self.dir.glob('*.tmp')),[])
 def test_failed_transaction_leaves_state_and_reports_untouched(self):
  self.g.record_question(S,'Seed?'); before=self.fresh(); reports=(self.md(),self.page())
  for call in (lambda: self.g.record_integration(S,'github','pr','succeeded',verified=True,publication_status='published'),
               lambda: self.g.record_decision(S,'t','d','r',supersedes='DEC-404'),lambda: self.g.close_session(S,'no session'),
               lambda: self.g.revise_question(S,'Q-001','x','y')):
   with self.assertRaises(ValueError): call()
  self.assertEqual(self.fresh(),before); self.assertEqual((self.md(),self.page()),reports)
 def test_report_marker_not_rewritten_when_healthy(self):
  self.g.record_question(S,'a'); t=self.fresh()['report']; self.g.record_question(S,'b'); self.assertEqual(self.fresh()['report'],t)
def _mcp_sdk_available():
 try: import mcp.client.stdio, mcp.server.fastmcp; return True
 except ImportError: return False
@unittest.skipUnless(_mcp_sdk_available(),'real MCP SDK (mcp>=1.9) is not installed in this interpreter')
class RealFastMCP(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.repo=Path(self.tmp.name).resolve(); shutil.copytree(ROOT/'config',self.repo/'config')
  dest=self.repo/'mcp/sdlc-governance'; dest.mkdir(parents=True)
  for n in ('server.py','governance.py','workflow_report.py','trust.py'): shutil.copy(ROOT/'mcp/sdlc-governance'/n,dest/n)
  self.server=dest/'server.py'
 def tearDown(self): self.tmp.cleanup()
 @staticmethod
 def payload(res):
  data=res.structuredContent
  if data is None: data=json.loads(res.content[0].text)
  return data['result'] if set(data)=={'result'} else data
 async def scenario(self):
  from mcp import ClientSession, StdioServerParameters
  from mcp.client.stdio import stdio_client
  params=StdioServerParameters(command=sys.executable,args=[str(self.server)],cwd=str(self.repo))
  async with stdio_client(params) as (read,write):
   async with ClientSession(read,write) as session:
    await session.initialize()
    tools={t.name:t for t in (await session.list_tools()).tools}
    async def call(name,**args): return await session.call_tool(name,args)
    expected={'initialize','status','start','register','failure','rework','start_session','close_session','record_question','resolve_question','revise_question','record_decision','record_handover','record_integration','refresh_reports'}
    self.assertEqual(set(tools),expected); self.assertFalse([n for n in tools if 'approv' in n.lower()])
    props=tools['record_question'].inputSchema; self.assertEqual(list(props['properties']),['story','question','stage','asked_by','blocking','answer','answered_by']); self.assertEqual(props['required'],['story','question'])
    self.assertEqual(tools['revise_question'].inputSchema['required'],['story','question_id','answer','rationale'])
    self.assertFalse((await call('initialize',story=S)).isError); self.assertFalse((await call('start_session',story=S,agent='orchestrator')).isError)
    q=self.payload(await call('record_question',story=S,question='Which DB?',blocking=True)); self.assertEqual(q['record']['id'],'Q-001')
    self.assertFalse((await call('start',story=S)).isError)
    art=self.repo/'docs/stories'/S/'requirements.md'; art.write_text('\n'.join('## '+h+'\nEvidence' for h in json.loads((self.repo/'config/workflow.json').read_text())['stages'][0]['sections']))
    blocked=await call('register',story=S); self.assertTrue(blocked.isError); self.assertIn('Q-001',blocked.content[0].text)
    st=self.payload(await call('status',story=S)); self.assertEqual((st['stage'],st['status'],st['pending'],st['approvals']),(1,'running',None,{}))
    self.assertFalse((await call('resolve_question',story=S,question_id='Q-001',answer='SQLite')).isError)
    reg=self.payload(await call('register',story=S)); self.assertEqual(reg['status'],'awaiting_approval')
    rev=self.payload(await call('revise_question',story=S,question_id='Q-001',answer='Postgres',rationale='scale')); self.assertEqual(rev['record']['original_answer'],'SQLite')
    self.assertTrue((await call('record_decision',story=S,title='t',decision='d',rationale='r',kind='nope')).isError)
    self.assertTrue(self.payload(await call('refresh_reports',story=S))['ok'])
    return self.payload(await call('status',story=S))
 def test_real_fastmcp_registration_and_stdio_transport_in_isolated_repo(self):
  import asyncio
  final=asyncio.run(asyncio.wait_for(self.scenario(),120))
  self.assertEqual(final['stage'],1); self.assertEqual(final['status'],'running'); self.assertIsNone(final['pending']); self.assertEqual(final['approvals'],{})
  self.assertTrue((self.repo/'.sdlc/state.sqlite3').is_file()); self.assertNotEqual(self.repo,ROOT)
  md=(self.repo/'docs/stories'/S/'workflow-state.md').read_text(encoding='utf-8'); self.assertIn('Original: SQLite',md); self.assertIn('Postgres',md)
  self.assertTrue((self.repo/'docs/stories'/S/'workflow-summary.html').is_file())
if __name__=='__main__': unittest.main()
