"""Human-operated governance checkpoint export/import and Stage 1 rework authorization.

Deliberately NOT exposed through MCP. Trust model (see docs/governance-checkpoints.md): checkpoints are signed
with HMAC-SHA256 using a secret key held by humans outside the repository; a checkpoint that cannot be verified
with the supplied key is rejected and none of its approvals are restored.

Usage (run from the repository root with the project interpreter):
  python mcp/sdlc-governance/checkpoint.py keygen --out <path outside repo>
  python mcp/sdlc-governance/checkpoint.py export --story STK-1 --out stk-1.checkpoint.json --key-file <key>
  python mcp/sdlc-governance/checkpoint.py verify stk-1.checkpoint.json --key-file <key>
  python mcp/sdlc-governance/checkpoint.py import stk-1.checkpoint.json --key-file <key> [--update-existing]
  python mcp/sdlc-governance/checkpoint.py rework --story STK-1 --target 1 --reason "..." --key-file <key>
"""
import argparse
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import trust
from governance import ROOT, SCHEMA, STATUSES, CheckpointError, Governance, clean_pattern, safe_relpath, _IDENT

FORMAT = 'sdlc-governance-checkpoint'
VERSION = 1
MAX_BYTES = 10 * 1024 * 1024
HEX64 = re.compile(r'[0-9a-f]{64}')
STORY = re.compile(r'[A-Z][A-Z0-9]+-[1-9][0-9]*')
STATE_KEYS = {'story', 'stage', 'status', 'approvals', 'pending', 'retries', 'reworks', 'events', 'sessions',
              'questions', 'decisions', 'handovers', 'integrations', 'next_action', 'release', 'report', 'schema',
              'invalidated_approvals', 'authorizations', 'human_reworks', 'revision_gate', 'imports'}
REQUIRED_STATE = ('story', 'stage', 'status', 'approvals', 'pending', 'retries', 'reworks', 'events')
LISTS = ('sessions', 'questions', 'decisions', 'handovers', 'integrations', 'invalidated_approvals', 'authorizations', 'imports')
REQUIRED_DOC = ('format', 'schema_version', 'story', 'exported_at', 'repository', 'signer', 'summary', 'artifacts',
                'state', 'state_digest', 'signature')


def _sha(obj):
    return hashlib.sha256(trust.canonical(obj)).hexdigest()


def sanitize_remote(url):
    """Drop any user:password@ part so credentials can never reach a checkpoint."""
    if not url:
        return None
    return re.sub(r'^([A-Za-z][A-Za-z0-9+.-]*://)[^/@\s]*@', r'\1', url.strip())[:300]


def _git(root, *args):
    try:
        done = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return (done.stdout.strip() or None) if done.returncode == 0 else None


def repository_identity(root):
    return {'name': Path(root).name, 'remote': sanitize_remote(_git(root, 'config', '--get', 'remote.origin.url')),
            'head': _git(root, 'rev-parse', 'HEAD')}


def artifact_hashes(state):
    files = {}
    for bundle in list((state.get('approvals') or {}).values()) + [state.get('pending')]:
        if bundle:
            files.update(bundle['files'])
    return dict(sorted(files.items()))


def summarize(state):
    approved = sorted(int(k) for k in state['approvals'])
    return {'stage': state['stage'], 'status': state['status'], 'last_approved_stage': approved[-1] if approved else None,
            'pending_digest': (state['pending'] or {}).get('digest'),
            'open_questions': sum(1 for q in state.get('questions', []) if q.get('status') == 'open'),
            'release_status': (state.get('release') or {}).get('publication_status', 'not_started')}


def _bundle(bundle, label):
    if not isinstance(bundle, dict) or not isinstance(bundle.get('files'), dict) or not bundle['files']:
        raise CheckpointError('malformed', f'{label}: files missing')
    for path, digest in bundle['files'].items():
        safe_relpath(path)
        if not isinstance(digest, str) or not HEX64.fullmatch(digest):
            raise CheckpointError('malformed', f'{label}: invalid hash for {path}')
    if bundle.get('digest') != hashlib.sha256(json.dumps(bundle['files'], sort_keys=True).encode()).hexdigest():
        raise CheckpointError('malformed', f'{label}: digest does not match its files')


def validate_state(state, story):
    """Structural and consistency validation of an untrusted state document (after authentication)."""
    if not isinstance(state, dict):
        raise CheckpointError('malformed', 'state must be an object')
    if set(state) - STATE_KEYS:
        raise CheckpointError('incompatible', 'state has unknown fields: ' + ', '.join(sorted(set(state) - STATE_KEYS)))
    missing = [k for k in REQUIRED_STATE if k not in state]
    if missing:
        raise CheckpointError('malformed', 'state is missing: ' + ', '.join(missing))
    if state['story'] != story:
        raise CheckpointError('story_mismatch', 'state story does not match checkpoint story')
    schema = state.get('schema', 1)
    if isinstance(schema, bool) or not isinstance(schema, int) or schema > SCHEMA:
        raise CheckpointError('incompatible', f'state schema {schema!r} is newer than supported ({SCHEMA})')
    stage = state['stage']
    if isinstance(stage, bool) or not isinstance(stage, int) or not 1 <= stage <= 8:
        raise CheckpointError('malformed', 'invalid stage')
    if state['status'] not in STATUSES or (stage == 8) != (state['status'] == 'complete'):
        raise CheckpointError('malformed', 'invalid status for stage')
    for k in ('retries', 'reworks'):
        if isinstance(state[k], bool) or not isinstance(state[k], int) or state[k] < 0:
            raise CheckpointError('malformed', f'invalid {k}')
    events = state['events']
    if not isinstance(events, list) or not all(isinstance(e, dict) and isinstance(e.get('action'), str)
                                               and isinstance(e.get('time'), str) for e in events):
        raise CheckpointError('malformed', 'invalid events')
    for k in LISTS:
        if not isinstance(state.get(k, []), list) or not all(isinstance(x, dict) for x in state.get(k, [])):
            raise CheckpointError('malformed', f'invalid {k}')
    if not isinstance(state['approvals'], dict):
        raise CheckpointError('malformed', 'invalid approvals')
    for key, approval in state['approvals'].items():
        if not (isinstance(key, str) and key.isdigit() and 1 <= int(key) <= 7 and int(key) < stage):
            raise CheckpointError('malformed', f'approval for invalid stage {key!r}')
        _bundle(approval, f'approval {key}')
        if not any(e['action'] == 'human_approval' and str(e.get('stage')) == key and e.get('digest') == approval['digest']
                   for e in events):
            raise CheckpointError('malformed', f'approval {key} has no matching human_approval event')
    if (state['status'] == 'awaiting_approval') != (state['pending'] is not None):
        raise CheckpointError('malformed', 'pending approval inconsistent with status')
    if state['pending'] is not None:
        _bundle(state['pending'], 'pending approval')
    if not isinstance(state.get('release', {}), dict):
        raise CheckpointError('malformed', 'invalid release')
    return state


def build_document(state, key, signer=None, identity=None, exported_at=None):
    state = copy.deepcopy(state)
    state.pop('report', None)
    validate_state(state, state['story'])
    doc = {'format': FORMAT, 'schema_version': VERSION, 'story': state['story'],
           'exported_at': exported_at or datetime.now(timezone.utc).isoformat(), 'repository': identity or {},
           'signer': {'label': clean_pattern(signer, 'signer', _IDENT, False), 'key_id': trust.key_id(key)},
           'summary': summarize(state), 'artifacts': artifact_hashes(state), 'state': state,
           'state_digest': _sha(state)}
    doc['signature'] = {'algorithm': 'HMAC-SHA256', 'value': trust.sign(key, trust.PURPOSE_CHECKPOINT, doc)}
    return doc


def export_checkpoint(root, story, key, out, signer=None, identity=None, force=False):
    out = Path(out)
    if out.exists() and not force:
        raise FileExistsError(f'{out} already exists (use --force to replace it)')
    doc = build_document(Governance(root).status(story), key, signer, identity or repository_identity(root))
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f'.{out.name}.', suffix='.tmp', dir=out.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(doc, indent=2, sort_keys=True) + '\n')
        os.replace(tmp, out)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return doc


def load_document(path):
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise CheckpointError('malformed', 'checkpoint file is too large')
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
    except (UnicodeDecodeError, ValueError) as exc:
        raise CheckpointError('malformed', 'checkpoint is not valid JSON: ' + str(exc)[:100])
    if not isinstance(doc, dict):
        raise CheckpointError('malformed', 'checkpoint must be a JSON object')
    return doc


def verify_document(doc, key):
    """Authenticate first (provenance + integrity), then validate contents. Never trusts unauthenticated data."""
    if doc.get('format') != FORMAT:
        raise CheckpointError('malformed', 'not a governance checkpoint')
    if doc.get('schema_version') != VERSION:
        raise CheckpointError('incompatible', f"unsupported checkpoint schema_version {doc.get('schema_version')!r}")
    signature, signer = doc.get('signature'), doc.get('signer')
    if not isinstance(signature, dict) or signature.get('algorithm') != 'HMAC-SHA256':
        raise CheckpointError('untrusted', 'checkpoint is unsigned or uses an unsupported signature')
    if not isinstance(signer, dict) or signer.get('key_id') != trust.key_id(key):
        raise CheckpointError('untrusted', 'checkpoint was not signed with the supplied trusted key; approvals are not restored')
    body = {k: v for k, v in doc.items() if k != 'signature'}
    if not trust.verify(key, trust.PURPOSE_CHECKPOINT, body, signature.get('value')):
        raise CheckpointError('tampered', 'checkpoint signature verification failed: content was modified')
    missing = [k for k in REQUIRED_DOC if k not in doc]
    if missing:
        raise CheckpointError('malformed', 'checkpoint is missing: ' + ', '.join(missing))
    if not isinstance(doc['story'], str) or not STORY.fullmatch(doc['story']):
        raise CheckpointError('malformed', 'invalid story ID')
    state = validate_state(doc['state'], doc['story'])
    if (doc['state_digest'] != _sha(state) or doc['summary'] != summarize(state)
            or doc['artifacts'] != artifact_hashes(state) or not isinstance(doc['repository'], dict)):
        raise CheckpointError('malformed', 'checkpoint metadata does not match its state')
    return doc


def import_checkpoint(root, path, key, story=None, update_existing=False, allow_different_repository=False,
                      identity=None):
    doc = verify_document(load_document(path), key)
    if story and story != doc['story']:
        raise CheckpointError('story_mismatch', f"checkpoint is for {doc['story']}, not {story}")
    local = identity or repository_identity(root)
    remote = doc['repository'].get('remote')
    if remote and local.get('remote') and remote != local['remote'] and not allow_different_repository:
        raise CheckpointError('identity', 'checkpoint belongs to a different repository (use --allow-different-repository '
                                          'only if this is intentional)')
    source = {'state_digest': doc['state_digest'], 'exported_at': doc['exported_at'], 'key_id': doc['signer']['key_id']}
    return Governance(root).restore_checkpoint(doc['story'], copy.deepcopy(doc['state']), update_existing, source)


def default_confirm(prompt):
    if not sys.stdin.isatty():
        raise ValueError('Human confirmation required: this command must be run interactively')
    return input(f"{prompt}\nType 'yes' to continue: ").strip() == 'yes'


def _key(args, root):
    return trust.load_key(args.key_file or os.environ.get('SDLC_GOVERNANCE_KEY_FILE'), root)


def main(argv=None, confirm=None):
    confirm = confirm or default_confirm
    parser = argparse.ArgumentParser(prog='checkpoint.py', description=__doc__.split('\n')[0])
    parser.add_argument('--root', default=str(ROOT), help='repository root (default: this repository)')
    sub = parser.add_subparsers(dest='cmd', required=True)
    for name in ('export', 'verify', 'import', 'rework'):
        p = sub.add_parser(name)
        p.add_argument('--key-file', help='trusted key file outside the repository (or SDLC_GOVERNANCE_KEY_FILE)')
        if name == 'verify' or name == 'import':
            p.add_argument('file')
        if name in ('export', 'rework'):
            p.add_argument('--story', required=True)
        if name == 'import':
            p.add_argument('--story')
            p.add_argument('--update-existing', action='store_true')
            p.add_argument('--allow-different-repository', action='store_true')
        if name == 'export':
            p.add_argument('--out', required=True)
            p.add_argument('--signer')
            p.add_argument('--force', action='store_true')
        if name == 'rework':
            p.add_argument('--target', type=int, choices=[1], default=1)
            p.add_argument('--reason', required=True)
            p.add_argument('--ttl-minutes', type=int, default=60)
    sub.add_parser('keygen').add_argument('--out', required=True)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.cmd == 'keygen':
            print('Created key', args.out, 'key id', trust.generate_key(args.out, root), '(store it safely; never commit it)')
        elif args.cmd == 'export':
            doc = export_checkpoint(root, args.story, _key(args, root), args.out, args.signer, force=args.force)
            print('Exported', args.out, json.dumps(doc['summary']))
        elif args.cmd == 'verify':
            doc = verify_document(load_document(args.file), _key(args, root))
            print('Verified', doc['story'], 'signed by key', doc['signer']['key_id'], json.dumps(doc['summary']))
        elif args.cmd == 'import':
            key = _key(args, root)
            doc = verify_document(load_document(args.file), key)
            if not confirm(f"Import checkpoint for {doc['story']} {json.dumps(doc['summary'])} into {root}?"):
                print('Aborted by user.')
                return 1
            state = import_checkpoint(root, args.file, key, args.story, args.update_existing, args.allow_different_repository)
            print(f"Imported {state['story']}: stage {state['stage']} ({state['status']}). Review "
                  f"docs/stories/{state['story']}/workflow-state.md, then start a new session and resume.")
        elif args.cmd == 'rework':
            key = _key(args, root)
            g = Governance(root)
            state = g.status(args.story)
            drop = sorted(int(k) for k in state['approvals'])
            if not confirm(f"AUTHORIZE rework of {args.story} to stage 1? This invalidates approvals for stages {drop or 'none'}."):
                print('Aborted by user.')
                return 1
            auth = trust.issue_authorization(key, args.story, 1, args.reason, g.fingerprint(state), args.ttl_minutes)
            state = g.authorized_rework(args.story, auth, key, args.reason)
            print(f"Rework applied: {args.story} is at stage {state['stage']} ({state['status']}); invalidated approvals are retained.")
    except (CheckpointError, ValueError, OSError) as exc:
        print(f"REJECTED [{getattr(exc, 'code', 'error')}]: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
