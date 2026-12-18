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
Reload VS Code; check MCP starts, agents and skills discoverable, and available models. Do not enable example hook until schema and denial behavior verified. In Copilot ask: “Read framework instructions. Validate discovery of all ten agents, governance tools, available models and hook support. Do not change files or execute a story.”
Then select onboarding agent, establish baseline and approve manually. Commit framework baseline after review. Select orchestrator and request STK-1 stage 1 only. At each gate run the displayed command yourself in a separate terminal:
```powershell
.\.venv\Scripts\python.exe mcp/sdlc-governance/approve.py STK-1 1 <digest>
```
Replace digest with actual manifest digest. Never let Copilot execute approval. Resume by asking orchestrator to read status and reconcile partial work. Do not use production data. Model routing, hooks and external writes require local validation; see LLD limitations. This is a runnable governance core and integration starter, not a fully enforced production framework.
