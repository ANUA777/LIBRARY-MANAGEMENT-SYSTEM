# Story: STK-1

## Design review

PASS

This is a source/design review, not a human approval or a test pass. Read-only Governance MCP status returned Stage 3 `running`, no pending artifact, and human approvals for Stages 1 and 2. `Get-FileHash docs/stories/STK-1/requirements.md,docs/stories/STK-1/architecture.md` returned the approved SHA-256 values (`bd39b9bde135f94688b0d34cd4526175422823f82f3d05521e9cda31db570143`, `c58b90d3848d7df0255a4d144af11adf2f2c89fa3c1be5384ba7827c33c5f429`). The user makes the architecture's optional browser check **mandatory at QA** (S3.2); this changes verification only, not the approved production design.

| Finding | Independent challenge and conclusion |
|---|---|
| Integrity and race (REQ-1/2/4, NFR-1) | `backend/app.py` enables foreign keys per request, but the current member DELETE is unguarded and the loans FK has no cascade. A plain pre-check can race a loan insert; the approved `BEGIN IMMEDIATE` must precede both reads and the delete. Query all loans by member, not the active-only list. If delete wins against an issuer that previously read the member, the unchanged FK prevents an orphan; the stale issuer can still error. Do not fix the issue route here. The architect's P1–P4 are synthetic SQLite probes, not evidence of Flask or UI behavior. |
| Error handling and security (REQ-2/3, NFR-2) | Preserve 404 before the history check, exact 409 for actual history, and 200 only after commit. Only a DELETE `IntegrityError` followed by rollback and a successful positive history re-check qualifies for the fallback 409. Connection setup, transaction failures and errors during fallback re-check must not become false 409s or leak exceptions to clients. Roll back when a connection is available, keep teardown effective, log unexpected errors server-side, and return the approved fixed 500 body. Bind SQL values; no raw SQLite text or record details in responses. |
| Caller and regression (REQ-3/5/6) | `frontend/script.js` sends DELETE from `#member-grid` via `button[data-remove-member]`; `api()` reads `body.error`, and the catch calls `showToast(err.message)` without refreshing. The toast uses `textContent`; `frontend/index.html` defines `#toast` as a polite status and `frontend/style.css` shows it via `.show` (opacity transition). No UI edits, endpoint changes, or schema changes are needed. This trace explains why the design is feasible but cannot satisfy S3.2 by itself. |

Reviewed `docs/baseline-hld.md`, both approved artifacts, the template, backend and frontend source, project/workflow config, global and scoped documentation/testing/backend/database/frontend/security/governance/Git rules, and test layout. The only tracked test module is `tests/governance/test_governance.py` (stdlib `unittest`); there is no app test package yet.

## Tasks and allowed paths

| Task | Owner / gate | REQ / AC | Work and exact proposed repository paths |
|---|---|---|---|
| TASK-01 | Stage 3 design-planner (current) | REQ-1–6 / AC-1–6; NFR-1–3 | Write only `docs/stories/STK-1/impl-plan.md`. |
| TASK-02 | Stage 4 developer, after Stage 3 human approval | REQ-1–4 / AC-1–4; NFR-1/2 | Edit only `delete_member` in `backend/app.py`: explicit lock, parameterized existence/history checks, early rollbacks, delete/commit, classified exceptions and fixed JSON. Preserve other routes, schema, connection helpers and startup. |
| TASK-03 | Stage 4 developer, alongside TASK-02; execution against its result | REQ-1–6 / AC-1–6; NFR-1–3 | Add only `tests/app/test_member_deletion.py` and `tests/app/test_loan_regression.py`; direct discovery needs no package marker. Write commands, results and limitations to `docs/stories/STK-1/implementation-summary.md`. |
| TASK-04 | Stage 5 code-reviewer, after Stage 4 approval | REQ-1–6 / AC-1–6; NFR-1–3 | Write only `docs/stories/STK-1/code-review.md`. Check exact scope, all transaction exits including faults, contracts, isolation, and coverage. FAIL stops progression; route fixes through governed rework, not reviewer edits. |
| TASK-05 | Stage 6 QA, after Stage 5 approval | REQ-1–6 / AC-1–6; S3.2 mandatory | Independently rerun app tests and execute both real-browser cases below. Write only `docs/stories/STK-1/verification-report.md`; QA harness, DB, logs and any screenshot files go in a fresh OS temp directory, not the repository. No corrections to approved files without rework. |

These are proposed stage allowlists, not permission to edit future paths now. Stage 7 release is out of scope and requires its own gates. Orchestrator owns registration and gate coordination; humans approve. No `library.db`, frontend, dependencies, book deletion, history UI/API, schema, CI, hook/governance or upstream edits. No Jira, Confluence, push, merge, or deployment. Branch creation needs separate human authorization; current/default branch is `master` / `origin/master`.

## Test strategy

**API tests (Stages 4 and 6).** Run from repository root with the existing venv:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests/app -p 'test_*.py' -v
git --no-pager diff --check
git --no-pager status --short --untracked-files=all
```

Import `backend.app` as a module, patch its module-level `DB_FILE` to a new absolute `TemporaryDirectory` path **before** `init_db()` or any request, and use `app.test_client()`. Insert dedicated synthetic records (account for baseline seed data), enable foreign keys on fixture connections, commit and close those before requests. Use a separate short-lived SQLite connection for before/after state; close it before cleanup, restore patches, remove temporary DB and sidecars. Fixture dates fixed; for issue/return control `backend.app.date` or assert dates relative to the response and the local date spanning the request. Never touch the repo DB. Record command, actual exit code and failures; compare working tree and include the new untracked tests when reviewing scope (plain `git diff` does not show them).

| Test | Trace | Expected assertion and evidence |
|---|---|---|
| TEST-01 | REQ-1/6, AC-1/6, S1.1 | Zero-history member (with unrelated loans elsewhere): 200, exact `{"deleted": id}`, target absent in list and database; unrelated rows unchanged. |
| TEST-02 | REQ-2/3/4/6, AC-2/3/4/6, S2.1–S2.3, S3.1, S4.1–S4.3 | Separate active-only, returned-only, mixed fixtures. Each 409 body equals `{"error":"member has loan history and cannot be deleted"}`; target persists by list and direct query. Compare full ordered loan rows, including dates and `return_date`, and book availability before/after; compare active-loan GET JSON. Confirm another writer succeeds after refusal. |
| TEST-03 | REQ-1/6, AC-1/6; preserved member contract | Missing ID: 404 exact `{"error":"member not found"}` and no state change or retained write lock. Member creation/list and duplicate-email 409 remain as baseline. |
| TEST-04 | REQ-2/3/4/6, AC-2/3/4/6; architecture fault contract | Hold `BEGIN IMMEDIATE` on a second temp-file connection and give the request a short connection timeout via a test-only patch. Expect 500 exact `{"error":"member could not be deleted due to a database error"}`, not 409; state unchanged and write succeeds after releasing the holder. Use targeted test-only SQLite fault injection for DELETE `IntegrityError`: with no history on re-check expect the same 500; with a positive re-check expect the exact business 409. Exercise a failing re-check as a controlled 500. Simulated cases cover handler branches, not a claim that a natural interleaving bypasses the lock. |
| TEST-05 | REQ-5/6, AC-5/6, S5.1–S5.4 | Issue → 201, due date 14 days after issue, active row persisted and one copy consumed. Return → 200, persisted return date and copy restored; repeat 409 with unchanged state. Check exact baseline 404s for missing book, member and loan; active GET excludes returned loans and still contains active loans. |
| TEST-06 | REQ-2/3/4, AC-2/3/4, S2.1/S3.2 | Real Members-tab Remove against active-only fixture: actual browser DELETE 409 and exact JSON/visible toast, target card remains visible, then is rendered again after reload. |
| TEST-07 | REQ-2/3/4, AC-2/3/4, S2.2/S3.2/S4.2 | Same as TEST-06 for a distinct returned-only member, proven by the seeded DB and absence from the active-loan GET. |

**Mandatory Stage 6 browser procedure (planned; local non-production only).**

1. **Choose browser and verify isolation before navigation.** Prefer VS Code `openBrowserPage` + `runPlaywrightCode` with `readPage`/`screenshotPage` for diagnostics; the tool definitions are available, so no local Playwright install is implied. Check at QA that the integrated browser shares this host's loopback and can perform real response and live DOM assertions in one call; tool visibility is not proof. If it cannot, use another already installed local browser with existing standalone Playwright or WebDriver, if available. An installed real browser with DevTools is also acceptable: preserve Network log, inspect the actual DELETE response, and arm a DOM observer before clicking that records exact text plus shown/rendered status and card visibility; then explicitly verify the card after reload. Standalone Playwright needs an available package and compatible browser executable; neither is assumed, and no install is authorized by this plan. Use a fresh local tab or profile without stored app state; block external font requests (browser network restriction or Playwright routing for `fonts.googleapis.com`/`fonts.gstatic.com` only) where feasible. Never intercept or fulfill the app/API routes. Do not use a remote tunnel, hosted browser, public binding or non-loopback endpoint.
2. **Reserve and verify the local listeners.** From the QA PowerShell host, use `Get-NetTCPConnection -State Listen` and inspect **all** entries with `LocalPort` 5000 (including IPv6 and wildcard addresses); use `netstat -ano -p tcp` if needed. If 5000 is occupied or ownership cannot be verified, stop; use a clean authorized local environment, not the existing listener, an alternate API port, port forwarding, a source edit, or process termination. Choose a free frontend port `<PORT>` (e.g. 8000, else 8001 subject to the same check). Record the selected ports and the PIDs of only the two processes launched. Check ownership and loopback bindings again **after** start, before readiness or browser use; a bind error or unexpected owner is a stop. The hard-coded `http://localhost:5000/api` is used unchanged. Serve the UI at `http://127.0.0.1:<PORT>/` so QA exercises the existing cross-origin flow.
3. **Run the real app against a synthetic DB.** Use the absolute venv interpreter, absolute repo path, and a unique temp directory outside the repo, e.g. `Join-Path ([IO.Path]::GetTempPath()) ('stk1-qa-' + [guid]::NewGuid())`. The QA-only harness lives in this directory. Pass the repo and temp paths as arguments; insert the repo path into `sys.path`, import `backend.app` as a module, set `DB_FILE` to `<TEMP>/stk1-browser.sqlite3` (resolve/check it remains under `<TEMP>`), and then call `init_db()`. Seed with a separate connection (`PRAGMA foreign_keys=ON`, bind values, commit and close): two uniquely tagged members `STK-1 Active <run>` and `STK-1 Returned <run>` with distinct synthetic `example.test` addresses; two dedicated books (total 1 each, available 0 and 1 respectively); one loan for each with issue `2025-01-01`, due `2025-01-15`, active `return_date=NULL` and returned `return_date='2025-01-04'`. Print member and loan IDs and verify persisted fixture classifications before serving. End the harness with `module.app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)`. Do **not** execute `backend/app.py` directly. Example process commands (separate attached terminals/processes, with actual paths substituted):

   ```powershell
   & '<ROOT>\.venv\Scripts\python.exe' -B '<TEMP>\serve_stk1.py' '<ROOT>' '<TEMP>'
   & '<ROOT>\.venv\Scripts\python.exe' -B -m http.server <PORT> --bind 127.0.0.1 --directory '<ROOT>\frontend'
   ```

4. **Readiness and provenance.** After verifying both listener PIDs, poll bounded HTTP readiness (e.g. `curl.exe --noproxy '*' --max-time 2 --fail --silent --show-error <URL>` per attempt; cap total at 15 seconds). Assert `http://localhost:5000/api/health` is 200 with `{"status":"ok"}`, `/api/members` has both unique names and expected IDs, and `/api/loans` has the active fixture but not the returned one. Expect frontend `/` and `/script.js` to return 200; actual browser member cards are the final check that its unchanged assets, CORS and API origin work. Do not navigate or click if readiness, fixture identity, or ownership fails.
5. **Assert each case through the real page.** Open the static URL. Click `getByRole('tab', {name: 'Members', exact: true})`; scope to `#member-grid article` filtered by its exact member heading, then the native Remove button (`getByRole('button', {name:'Remove', exact:true})`); verify its `data-remove-member` is the recorded ID. Wait for the card to be visible before clicking. Arm a matching network waiter and the toast waiter **before** clicking; match the method and full URL (not the OPTIONS preflight or just a 409). Require `#toast[role="status"].show` with exact text and nonzero rendered opacity before the 2.8 s hide timer; opacity alone or hidden residual `textContent` after the timer is insufficient. Avoid separate tool turns between the click and transient assertion. Example for integrated/standalone Playwright JS, using the actual page and substituting fixture name/ID, run separately for each case (use a tool timeout sufficient for the bounded waits):

   ```javascript
   const name = '<exact fixture name>', id = '<fixture member ID>';
   const msg = 'member has loan history and cannot be deleted';
   const members = page.getByRole('tab', {name:'Members', exact:true});
   const card = page.locator('#member-grid article').filter({
     has: page.getByRole('heading', {name, exact:true})
   });
   await members.click({timeout: 5000});
   await card.waitFor({state:'visible', timeout:5000});
   const remove = card.getByRole('button', {name:'Remove', exact:true});
   if (await remove.getAttribute('data-remove-member', {timeout:3000}) !== id)
     throw new Error('Wrong member');
   const response = page.waitForResponse(r => r.request().method() === 'DELETE' &&
     r.url() === `http://localhost:5000/api/members/${id}`, {timeout:5000});
   const shown = page.locator('#toast[role="status"].show')
     .and(page.getByText(msg, {exact:true}));
   const toastEvidence = (async () => {
     await shown.waitFor({state:'visible', timeout:5000});
     // Wait on the real element's transition, without sleeping or bypassing CSS.
     const visual = await shown.evaluate(async el => {
       await Promise.all(el.getAnimations().map(a => a.finished));
       return {text: el.textContent, shown: el.classList.contains('show'),
         opacity: Number(getComputedStyle(el).opacity)};
     }, undefined, {timeout:1000});
     if (visual.text !== msg || !visual.shown || visual.opacity <= 0)
       throw new Error('Exact toast was not shown');
     if (!await card.isVisible()) throw new Error('Member vanished after refusal');
     return visual;
   })();
   const [r, visual] = await Promise.all([response, toastEvidence, remove.click({timeout:5000})]);
   const body = await r.json();
   if (r.status() !== 409 || body?.error !== msg || Object.keys(body).length !== 1)
     throw new Error(`Expected exact conflict contract, got ${r.status()}`);
   const [list] = await Promise.all([
     page.waitForResponse(r => r.request().method() === 'GET' &&
       r.url() === 'http://localhost:5000/api/members', {timeout:10000}),
     page.reload({waitUntil:'domcontentloaded', timeout:10000})
   ]);
   if (list.status() !== 200 || !(await list.json()).some(m => String(m.id) === id && m.name === name))
     throw new Error('Reload did not fetch the persisted member');
   await members.click({timeout:5000});
   await card.waitFor({state:'visible', timeout:5000});
   return {name, id, url:r.url(), status:r.status(), body, visual,
     visibleAfterRefusal:true, visibleAfterReload:true};
   ```

6. **Record and tear down.** Keep TEST-06/07 browser/tool and version if exposed, URLs and app revision, fixture classifications/IDs, observed 409/body, live visible toast text/state, and immediate and post-reload card observations. Record timestamped assertion output in the QA report and a screenshot of the toast/card if available within the assertion window (no screenshot after the timeout as proof); keep failure output, network and console details if applicable. Keep only synthetic evidence; no external publication. Close the test tab/profile, terminate only the two launched processes via their recorded PIDs (`Stop-Process -Id <PID>` or stop the owning attached sessions), confirm their listeners are gone, and remove the temporary harness, SQLite files/sidecars and temporary evidence after recording the observations. Use cleanup on failures too; do not stop unrelated processes. If either required real-browser case cannot be executed, **block QA**; if executed and assertions fail, record FAIL and report defects. API tests, source, mocks, simulated DOM, or a server-only HTTP client cannot substitute.

## Dependencies and risks

- **Ordering:** Stage 3 approval → TASK-02/03 → Stage 4 approval → TASK-04 and Stage 5 approval → TASK-05 and QA gate. Existing venv and Flask/stdlib SQLite are the intended runtime. Stage 4 must exercise lock release and verify error classification; lock timeouts and full-table history scan remain the approved single-user tradeoffs. No new dependencies, index, schema, or API beyond the approved contract.
- **Rollback:** Before release, stop on failed review/QA and request governed rework; do not overwrite approved artifacts. If the scoped implementation must be backed out, use a human-authorized targeted reversal of `delete_member` and its paired tests on the story branch, preserving unrelated changes. Rerun regression and re-review the resulting state; reversal reinstates the baseline member-delete defect. No data or schema rollback, no real DB action, and no destructive Git operation.
- **Observed in Stage 3:** Governance status read succeeded; hash values matched. `git --no-pager rev-parse --short HEAD` returned `d55f7f5`; `git --no-pager status --short --untracked-files=all` showed only the two approved untracked artifacts before the plan; `git --no-pager diff --name-only`, `git --no-pager diff --cached --name-only`, and `git --no-pager ls-files --others --exclude-standard` confirmed no tracked changes and those two untracked files (shell exit 0 for the latter group). `Test-Path .venv/Scripts/python.exe` returned `True`; no interpreter execution. One combined read probe exited 1 due to PowerShell brace syntax; repeated using explicit paths. A Git hook-path listing found no `hooks/` directory (non-terminating diagnostic); Git hook configuration is distinct from the Copilot example at `.github/hooks/governance.example.json`, documented as disabled until validated. No required hook denial was encountered; active native hook enforcement was not established by these reads. Do not enable, alter or bypass a required hook; stop if it blocks work or required enforcement is unavailable.
- **Not Found / unverified at design time:** Actual browser/runtime versions for QA, integrated browser loopback/CORS and method support, standalone package/browser availability, port availability, bind behavior and all app/QA test outcomes. Tool discovery and source inspection establish a feasible route, not execution. No app, browser, test, DB, readiness, live listener or install command was run in Stage 3. The actual model was not exposed.
