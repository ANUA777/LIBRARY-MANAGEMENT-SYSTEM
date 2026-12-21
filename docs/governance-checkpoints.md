# Governance checkpoints and human-authorized rework

Scope: framework maintenance (Workflow Persistence V2, Phase 2). Not a Jira story artifact.

## Purpose and assumptions
- CP-01: Let a different developer or workspace restore a story's governance state and resume from the last valid stage.
- CP-02: Checkpoints are exported and imported **only by a human** through `mcp/sdlc-governance/checkpoint.py`. No MCP tool exposes import, export or key use.
- Assumption A-01: the humans sharing a checkpoint also share one signing key, distributed out of band.
- Assumption A-02: stage artifacts and source files travel through the repository (see "Handover procedure"); a checkpoint carries hashes, not file contents.

## Trust mechanism
| Item | Rule |
| --- | --- |
| Algorithm | HMAC-SHA256 over the canonical JSON of the whole checkpoint (everything except `signature`), with a purpose label for domain separation. |
| Key | 256-bit secret in a hex file stored **outside the repository** (`keygen` refuses repository paths; `load_key` refuses them too). Only the key id (`sha256` prefix) appears in a checkpoint. |
| Provenance | Valid only when `signer.key_id` equals the key supplied to the importer. Another key gives `untrusted`; a modified file gives `tampered`. |
| Approvals | A checkpoint that cannot be verified is rejected outright; none of its approvals is restored. Obtain a verifiable checkpoint or repeat the stages with fresh human approval. |

Limits (L-01): HMAC is symmetric, so every key holder can sign; trust equals key possession. A process running under the same OS account as the human can read a key file, so hooks, review and key placement remain the barrier against agents. A SHA-256 checksum alone is never accepted as proof.

## Commands
Run from the repository root with the project interpreter. `--root` selects a different repository (used by tests).

```text
python mcp/sdlc-governance/checkpoint.py keygen --out <path outside repo>
python mcp/sdlc-governance/checkpoint.py export --story STK-1 --out <file> --key-file <key> [--signer NAME] [--force]
python mcp/sdlc-governance/checkpoint.py verify <file> --key-file <key>
python mcp/sdlc-governance/checkpoint.py import <file> --key-file <key> [--story STK-1] [--update-existing] [--allow-different-repository]
python mcp/sdlc-governance/checkpoint.py rework --story STK-1 --reason "<text>" --key-file <key>
```
`SDLC_GOVERNANCE_KEY_FILE` may replace `--key-file`. `import` and `rework` ask for interactive confirmation and refuse to run without a terminal.

## Checkpoint content (`schema_version` 1)
Story ID, export timestamp, repository identity (folder name, credential-free remote URL, git HEAD), signer label and key id, summary, artifact hashes, the full workflow state (stage, status, approvals with hashes, pending approval, questions with revisions, decisions, sessions, handovers, retries and reworks via events, integrations, release status, invalidated approvals, authorizations, import history), state digest and signature. The local report marker, credentials and keys are never exported.

## Import safety rules
1. Authenticate first; only then parse contents.
2. Reject unknown formats or schema versions, unknown state fields, inconsistent approvals (digest, missing `human_approval` event) and metadata that does not match the state.
3. Reject unsafe artifact paths: absolute, drive-qualified, containing `..`, empty or `.` segments, `.git/`, `.sdlc/` or the living reports.
4. Verify every approved and pending artifact against its stored SHA-256 in the target repository (`artifact_mismatch`).
5. Refuse a different repository remote unless `--allow-different-repository` is given.
6. Never replace an existing workflow silently: without `--update-existing` the import fails (`exists`). With it, the checkpoint must be a strict fast-forward of the local event history; older (`stale`), equal (`identical`) or divergent (`diverged`) checkpoints are refused.
7. The import is one transaction; on any failure nothing is written. On success `workflow-state.md` and `workflow-summary.html` are regenerated and the import is recorded under "Checkpoint imports".

Rejection codes: `malformed`, `incompatible`, `untrusted`, `tampered`, `unsafe_path`, `artifact_mismatch`, `story_mismatch`, `identity`, `exists`, `stale`, `identical`, `diverged`.

## Handover procedure
1. Sender: ensure stage artifacts under `docs/stories/<STORY>/` and any approved implementation files are committed on the story branch and pushed by a human (the framework never publishes).
2. Sender: `export` a checkpoint; send it through a channel the team trusts (not Jira, Confluence or GitHub automation). Share the key separately.
3. Receiver: check out the same branch and commit; keep the key outside the clone.
4. Receiver: `verify`, then `import`. Hash mismatches mean the checkout differs from the approved files.
5. Receiver: read `docs/stories/<STORY>/workflow-state.md`, start a session (an open session from the sender is recovered automatically) and continue at the current stage. Resolved questions are restored and are not asked again.

## Approval integrity rules added with this phase
- AI-01: revising a clarification while its stage awaits approval invalidates the pending digest, returns the stage to `running` and records `pending_invalidated`. Registering again requires a changed artifact digest.
- AI-02: `approve` fails while an open blocking question exists for the stage (registration already did).
- AI-03: Stage 1 rework needs a human-signed, single-use, time-limited authorization bound to the current state snapshot (`rework` command). It invalidates all approvals, keeps them in `invalidated_approvals` with their original `human_approval` events, and is counted in `human_reworks`, not in the defect `reworks` limit. Rework of a completed workflow is refused. The agent-facing `rework` tool still accepts only stages 2 and 4 and now reports why stage 1 is refused.
