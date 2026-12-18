import sys, tempfile, unittest, shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT/'mcp/sdlc-governance'))
from governance import Governance
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); shutil.copytree(ROOT/'config',self.root/'config'); self.g=Governance(self.root); self.s='STK-1'; self.g.initialize(self.s)
 def tearDown(self): self.tmp.cleanup()
 def artifact(self):
  p=self.root/'docs/stories/STK-1/requirements.md'; p.parent.mkdir(parents=True,exist_ok=True); p.write_text('\n'.join('## '+h+'\nEvidence' for h in self.g.config['stages'][0]['sections'])); return p
 def test_gate_and_drift(self):
  self.g.start(self.s); p=self.artifact(); s=self.g.register(self.s)
  with self.assertRaises(ValueError): self.g.start(self.s)
  with self.assertRaises(ValueError): self.g.approve(self.s,1,'bad')
  self.g.approve(self.s,1,s['pending']['digest']); p.write_text('changed')
  with self.assertRaises(ValueError): self.g.start(self.s)
 def test_retry_and_resume(self):
  for i in range(3): self.g.start(self.s); self.g.failure(self.s,'timeout')
  self.assertEqual(Governance(self.root).status(self.s)['status'],'blocked')
 def test_missing_artifact(self):
  self.g.start(self.s)
  with self.assertRaises(FileNotFoundError): self.g.register(self.s)
 def test_pending_drift(self):
  self.g.start(self.s); p=self.artifact(); s=self.g.register(self.s); p.write_text('changed')
  with self.assertRaises(ValueError): self.g.approve(self.s,1,s['pending']['digest'])
if __name__=='__main__': unittest.main()
