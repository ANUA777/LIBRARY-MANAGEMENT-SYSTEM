"""Trust primitives for human-operated governance actions (stdlib only).

Trust model: a human holds a 256-bit secret key in a file OUTSIDE the repository. Checkpoints and
human authorizations carry an HMAC-SHA256 over their canonical JSON, with a purpose label for domain
separation. Only the key id (a hash of the key) is ever written to a checkpoint; the key itself is never
exported. Verification needs the same key, so trust is limited to the people who share it.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

PURPOSE_CHECKPOINT = 'sdlc-checkpoint-v1'
PURPOSE_REWORK = 'sdlc-rework-authorization-v1'
_HEX64 = re.compile(r'[0-9a-f]{64}')


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def _inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def generate_key(path, root=None):
    """Create a new key file (never overwrites). Refuses locations inside the repository."""
    path = Path(path)
    if root is not None and _inside(path, root):
        raise ValueError('Key file must be stored outside the repository')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as handle:
        handle.write(secrets.token_hex(32) + '\n')
    return key_id(load_key(path))


def load_key(path, root=None):
    if path is None:
        raise ValueError('A key file is required (--key-file or SDLC_GOVERNANCE_KEY_FILE)')
    if root is not None and _inside(path, root):
        raise ValueError('Key file must be stored outside the repository')
    text = Path(path).read_text(encoding='ascii').strip().lower()
    if not _HEX64.fullmatch(text):
        raise ValueError('Key file must contain exactly 64 hex characters')
    return bytes.fromhex(text)


def key_id(key):
    return hashlib.sha256(b'sdlc-governance-key-id:' + key).hexdigest()[:16]


def sign(key, purpose, obj):
    return hmac.new(key, purpose.encode('ascii') + b'\0' + canonical(obj), hashlib.sha256).hexdigest()


def verify(key, purpose, obj, signature):
    return isinstance(signature, str) and hmac.compare_digest(sign(key, purpose, obj), signature)


def issue_authorization(key, story, target, reason, fingerprint, ttl_minutes=60, now=None):
    """Human-signed, single-use, time-limited authorization bound to one story state snapshot."""
    now = now or datetime.now(timezone.utc)
    body = dict(type='rework_authorization', story=story, target=target, reason=reason, fingerprint=fingerprint,
                issued_at=now.isoformat(), expires_at=(now + timedelta(minutes=ttl_minutes)).isoformat(),
                nonce=secrets.token_hex(16), key_id=key_id(key))
    return {**body, 'signature': sign(key, PURPOSE_REWORK, body)}


def verify_authorization(key, auth, story, fingerprint, target, now=None):
    if not isinstance(auth, dict) or 'signature' not in auth:
        raise ValueError('Missing human authorization')
    body = {k: v for k, v in auth.items() if k != 'signature'}
    if body.get('key_id') != key_id(key):
        raise ValueError('Authorization was not signed with the trusted key')
    if not verify(key, PURPOSE_REWORK, body, auth['signature']):
        raise ValueError('Authorization signature is invalid')
    if body.get('type') != 'rework_authorization' or body.get('story') != story or body.get('target') != target:
        raise ValueError('Authorization does not match this story or rework target')
    if body.get('fingerprint') != fingerprint:
        raise ValueError('Authorization is stale: workflow state changed after it was issued')
    if datetime.fromisoformat(body['expires_at']) < (now or datetime.now(timezone.utc)):
        raise ValueError('Authorization has expired')
    if not isinstance(body.get('nonce'), str) or len(body['nonce']) < 16:
        raise ValueError('Authorization nonce is invalid')
    return body
