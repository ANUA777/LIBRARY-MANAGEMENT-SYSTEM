# Agentic SDLC framework — HLD
## Objective
Deliver Jira stories through seven governed stages using Copilot native specialists, independent review, real test evidence and human gates. The Stacks is the demonstration application, not the framework itself. This document describes the implemented Framework V2.
## Components
```mermaid
flowchart TD
 H[Human] --> O[Copilot orchestrator]
 O --> A[Specialist agents and skills]
 O --> G[Governance MCP]
 G --> S[(SQLite state)]
 G --> W[Generated workflow-state.md and workflow-summary.html]
 A --> R[Repository and artifacts]
 O --> J[Jira / Confluence / GitHub]
 H --> C[Human approval CLI]
 C --> S
 H --> K[Human checkpoint CLI and signing key]
 K --> S
```
| Component | Responsibility |
| --- | --- |
| Orchestrator (`.github/agents/orchestrator.agent.md`) | Execution playbook: preflight, routing, common stage protocol, per-stage execution, persistence, recovery, release closure. Owns all governance calls including rework. |
| Specialists | One deliverable per stage (config/workflow.json); bug fix is conditional; independent review repeats after fixes. |
| Governance MCP | Stage state machine, SHA-256 artifact binding, retry and rework limits, and persistent knowledge: sessions, questions and revisions, decisions, handovers, integration and release status. |
| Human CLIs | `approve.py` (approval), `checkpoint.py` (signed export/import, Stage 1 rework). Not exposed through MCP. |
| Reports | `workflow-state.md` and `workflow-summary.html` per story, generated from SQLite after every successful state change; never edited or approved. They replace `execution-summary.md` for new stories. |
Onboarding establishes the shared baseline. Requirements, architecture, design/planning, implementation, review, QA and release are sequential with a human approval after each. Artifacts are story-isolated and hash-bound. Context is sliced by role: paths and record IDs, not transcripts. GitHub Actions runs the governance tests. Model routing is configuration, not proof of execution; fallback is manual.
## Human control points
Approval of every stage; baseline approval; branch creation; each external write; scope expansion; checkpoint import/export; Stage 1 requirements rework. Approval syntax: `.\.venv\Scripts\python.exe .\mcp\sdlc-governance\approve.py STORY-ID STAGE DIGEST`, run only by the human.
## Security and limitations
Local SQLite and CLIs are cooperative controls, not a security boundary against a shell-capable agent; hooks require runtime validation. Checkpoints are authenticated with a shared HMAC key held outside the repository (docs/governance-checkpoints.md); trust equals key possession. External writes require separate human authorization and read-back; release publication is recorded separately from governance completion. No automatic merge or deployment. No fabricated metrics.
Unsupported scenarios stop and escalate rather than improvise: rejection of stage 7, reopening a rejected pending artifact outside the defined routes, clearing a `blocked` status, partial release publication, restoring from an unverifiable checkpoint. See LLD known gaps.
