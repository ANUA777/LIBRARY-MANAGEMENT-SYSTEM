# Install and validate (Windows PowerShell)
Extract contents into repo root on a separate framework branch; inspect collisions first, especially existing docs and .github files. Do not overwrite your existing MCP config. Add `.sdlc/` to .gitignore. No application code or story artifacts are included.

```powershell
git status
git switch -c chore/agentic-framework
.\.venv\Scripts\python.exe -m pip install -r mcp/sdlc-governance/requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests/governance -v
```
Merge the following server entry into existing `.vscode/mcp.json` under `servers` (retain Atlassian):
```json
{"sdlc-governance":{"type":"stdio","command":"${workspaceFolder}/.venv/Scripts/python.exe","args":["${workspaceFolder}/mcp/sdlc-governance/server.py"]}}
```
Reload VS Code (restart the MCP server after any framework upgrade); check it lists all governance tools (initialize, status, start, register, failure, rework, start_session, close_session, record_question, resolve_question, revise_question, record_decision, record_handover, record_integration, refresh_reports), agents and skills are discoverable, and models are available. Do not enable example hook until schema and denial behavior verified. In Copilot ask: “Read framework instructions. Validate discovery of all ten agents, governance tools, available models and hook support. Do not change files or execute a story.”

## Run a story
Select the onboarding agent, establish the baseline and approve it manually. Commit the framework baseline after review. Select orchestrator and request a story stage by stage. The orchestrator follows `.github/agents/orchestrator.agent.md` and stops at every gate. At each gate run the displayed command yourself in a separate terminal:
```powershell
.\.venv\Scripts\python.exe .\mcp\sdlc-governance\approve.py STORY-ID STAGE DIGEST
```
Replace STORY-ID, STAGE and DIGEST with the values shown by the orchestrator. Never let Copilot execute approval.

## Read progress and resume
`docs/stories/STORY-ID/workflow-state.md` (readable) and `workflow-summary.html` (visual) are generated from governance state after every change; do not edit them. The SQLite state in `.sdlc/` is authoritative. To resume, ask the orchestrator to read status and reconcile partial work; resolved questions are not asked again.

## Hand over to another developer or workspace
Human-operated, signed checkpoints: create a key outside the repository, export, verify, import with `mcp/sdlc-governance/checkpoint.py`. Source files and stage artifacts travel through git; the checkpoint carries hashes only. Full procedure, trust model and rejection codes: `docs/governance-checkpoints.md`. Stage 1 requirements rework is also a human-only `checkpoint.py rework` command.

## Limits
Do not use production data. Model routing (fallback is manual), hooks and external writes require local validation. Some rejection and recovery scenarios are unsupported and escalate to you (orchestrator section I.10; LLD known gaps). This is a runnable governance core and integration starter, not a fully enforced production framework.
