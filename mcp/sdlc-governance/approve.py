import argparse
from governance import Governance
p=argparse.ArgumentParser(); p.add_argument('story'); p.add_argument('stage',type=int); p.add_argument('digest'); a=p.parse_args(); g=Governance(); s=g.status(a.story); print(s['pending']); print('Review the files yourself before approval.');
if input('Type APPROVE to authorize this exact digest: ')!='APPROVE': raise SystemExit('Not approved')
print(g.approve(a.story,a.stage,a.digest))
