# Framework LLD
## State and interfaces
SQLite `workflows` table stores story-keyed JSON (schema 3, older records upgraded on read). Writes are serialized with `BEGIN IMMEDIATE`. SHA-256 of canonical sorted path/hash JSON binds each approval; paths resolve inside the repository; the two living reports are excluded from hashing and cannot be registered.
State: stage, status, pending manifest, approved manifests, `invalidated_approvals` (retained after rework), retries, `reworks`, `human_reworks`, timestamped events, plus knowledge records `sessions`, `questions` (with `revisions`), `decisions`, `handovers`, `integrations`, `next_action`, `release` (publication status, separate from stage approval), `authorizations`, `imports`, `revision_gate`, report health marker.
MCP tools (`mcp/sdlc-governance/server.py`; the tool schemas are the signature reference): `initialize`, `status`, `start`, `register`, `failure`, `rework`, `start_session`, `close_session`, `record_question`, `resolve_question`, `revise_question`, `record_decision`, `record_handover`, `record_integration`, `refresh_reports`. Knowledge tools only append records; none approves, advances a stage or changes a hash. Approval, checkpoints and Stage 1 rework are CLIs (`approve.py`, `checkpoint.py`), not MCP tools. `trust.py` holds the HMAC primitives.
## Transitions
ready → running → awaiting_approval → ready (next stage), or complete after stage seven approval. Registration checks mandatory headings, PASS verdicts (design, review, QA), open blocking questions and, after a clarification revision, that the artifact changed. Approval also refuses open blocking questions. Upstream drift blocks start/register/approve.
Failure returns to ready up to `transient_retries`, then blocked. `rework` targets 2 or 4, invalidates downstream approvals (kept in `invalidated_approvals`) and is capped by `defect_iterations`; it is called only by the orchestrator. Stage 1 rework is human-only: a signed, single-use, time-limited authorization bound to the current state, counted in `human_reworks`, refused once complete.
Revising a clarification during `awaiting_approval` withdraws the pending digest and returns the stage to `running`; for an approved stage it is refused until the approval is invalidated by rework. A crash leaves `running`: inspect partial work and re-delegate; no automatic restart.
Governance completion (`complete`) does not imply publication: `release.publication_status` changes only via `record_integration`, requires stage 7 approval, and `published` requires a verified success.
## Reports
After every committed transaction (and on `refresh_reports`) the report writer reads state under the database write lock and replaces both files atomically, so a slower writer cannot overwrite newer output. A failure is recorded in the report marker and never rolls back state.
## Checkpoints
`checkpoint.py export|verify|import|rework|keygen`: signed JSON with state, artifact hashes and repository identity; import authenticates first, validates structure and paths, verifies artifact hashes, refuses existing, stale, diverged or foreign-repository state, and regenerates reports. Details: docs/governance-checkpoints.md.
## Integration
Native Copilot agents use repo instructions and skills. The orchestrator registers artifacts and changed files; the human CLI requires explicit confirmation. Model IDs come from the actual runtime; config is advisory. The example hook stays disabled until validated. GitHub Actions runs the isolated governance unit tests (the real-FastMCP transport test skips where the `mcp` package is not installed). Jira/Confluence/GitHub writes are coordinated by agents with human authorization and read-back, recorded with `record_integration`; they are not transactional MCP tools.
## Known gaps
- No cryptographic identity for individual approvals; checkpoint trust is a shared symmetric key.
- No narrow reject/reopen operation: plain rejection routes through rework (stages 2–6), the human Stage 1 command, or is unsupported (stage 7).
- `rework` is not prevented from resetting a retry-exhausted `blocked` workflow; the playbook forbids it.
- Sessions record one agent/model; specialist models appear only in handover notes.
- Release publication has no "partial" state; partial results are recorded as `failed` with details.
- No automatic git-diff manifest enforcement, onboarding gate persistence, external action ledger beyond recorded integrations, full hook coverage or live model telemetry. Stage 4/6 changed-file manifests are supplied by the orchestrator.
- Existing story artifacts (e.g. STK-1 `execution-summary.md`) predate the generated reports and are preserved unchanged.
