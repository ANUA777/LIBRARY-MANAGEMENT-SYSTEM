---
applyTo: "**/*"
---
# Governance engineering rules
Validate state and upstream hashes before stage work. Register all artifacts and changed files. Never call human approval CLI, checkpoint CLI or key files from an agent; approval, checkpoint import/export and Stage 1 rework are human-only. Persist questions, clarifications, decisions and handovers through the governance MCP tools as they arise; SQLite state is authoritative and workflow-state.md/workflow-summary.html are generated (never edit, never register). Open blocking questions block registration and approval. Rework is the orchestrator's call; specialists never call governance. Stop on drift, missing gate, exhausted retries or any unsupported recovery scenario; do not invent operations.
