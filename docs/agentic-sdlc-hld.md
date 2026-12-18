# Agentic SDLC framework — HLD
## Objective
Deliver Jira stories through seven governed stages using Copilot native specialists, independent review, real test evidence and human gates. The Stacks is the demonstration application, not the framework itself.
## Components
```mermaid
flowchart TD
 H[Human] --> O[Copilot orchestrator]
 O --> A[Specialist agents and skills]
 O --> G[Governance MCP]
 G --> S[(SQLite state)]
 A --> R[Repository and artifacts]
 O --> J[Jira / Confluence / GitHub]
 H --> C[Human approval CLI]
 C --> S
```
Onboarding establishes shared baseline. Requirements, architecture, design/planning, implementation, review, QA and release are sequential. Bug fix is conditional; independent review repeats. Artifacts are story-isolated and hash-bound. GitHub Actions runs governance tests. Model routing, critique and fallback are runtime-dependent; configuration records preferences, not proof of execution. Context is sliced by role, with shared baseline and structured handoffs.
## Security and limitations
Local SQLite and CLI are cooperative controls, not a security boundary against a shell-capable agent. Hooks require runtime validation. External writes require separate human authorization and readback. No automatic merge or deployment. No fabricated metrics. Application CI, full scope enforcement, external idempotency ledger and trusted approval isolation remain follow-up work.
