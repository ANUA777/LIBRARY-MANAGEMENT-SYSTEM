# Story: STK-1

**Stage:** 2 (architect). **Upstream:** `docs/stories/STK-1/requirements.md`, approved with digest `502212b1…81bf9`. Its on-disk SHA-256 `BD39B9BD…70143` was re-verified as matching the approved hash at the start of this stage. **Baseline:** `docs/baseline-hld.md` at HEAD `d55f7f5`.

This document refers to the approved REQ-1..REQ-6, S-scenarios, NFR-1..3 and Q-1..Q-9 by ID and does not restate them. Its decisions answer the open questions; they take effect only on human approval of this stage.

**Evidence legend.** Each claim is tagged with how it was established:
- **[SRC]** read from source; nothing executed.
- **[EXE]** executed in this stage, using a standalone script on a temporary, synthetic SQLite file. The script copied the baseline FK shape, did not import the app, did not touch `library.db`, and deleted the file afterwards.
- **[DES]** a design decision, not yet implemented or verified.

## Solution
**Approach: an atomic server-side guard in `delete_member`, with no schema change, no UI change and only additive API behaviour.**

Proposed transaction flow for `DELETE /api/members/<id>` [DES]:

1. `db.execute("BEGIN IMMEDIATE")`. This takes SQLite's RESERVED write lock before any check, so no other connection can insert a loan or delete this member between the check and the delete.
2. `SELECT id FROM members WHERE id = ?`. If there is no row: rollback, then return **404** `{"error":"member not found"}`. This keeps today's 404 ahead of the loan check (Q-4).
3. `SELECT 1 FROM loans WHERE member_id = ? LIMIT 1`. This counts **any** loan, active or returned. If a row exists: rollback, then return **409** `{"error":"member has loan history and cannot be deleted"}` (REQ-2, REQ-3). Nothing is written, so loan rows and `copies_available` are untouched (REQ-4).
4. `DELETE FROM members WHERE id = ?`, then commit, then return **200** `{"deleted": id}`. This is unchanged from today (REQ-1).
5. Error handling, which separates genuine business conflicts from unexpected database faults:
   - `sqlite3.IntegrityError` raised by the DELETE: roll back, then re-check for loans on the same connection.
     - If loans exist, the refusal is genuine: return the same **409**.
     - If none exist, the fault is unexpected: go to the next case. This branch should not be reachable while the lock is held; it is a defence-in-depth backstop, not the primary rule.
   - Any other `sqlite3.Error`, for example `OperationalError: database is locked` after the default 5 s busy timeout, or an unexplained IntegrityError: roll back, log server-side, and return **500** `{"error":"member could not be deleted due to a database error"}`. It is never reported as 409, the response never contains a stack trace, and the message never claims loan history.

Why this works:

- **The business rule is explicit (step 3) and does not depend on FK enforcement.** FK enforcement is per-connection and could be off, for example on an ad hoc connection. When it is on, the FK still acts as a second safety net.
- **The UI needs no change (Q-5).** `api()` throws `body.error` for non-2xx responses [SRC `frontend/script.js` 32-41]. The member-grid handler shows it with `showToast(err.message)` and skips `refreshAll()` [SRC 124-133]. `showToast` writes `textContent` into `#toast`, which has `role="status"` and `aria-live="polite"` [SRC `index.html`]. So a 409 already produces the meaningful, screen-reader-announced, HTML-safe message, and the member card stays visible (S3.2). A 500 shows its generic `error` text through the same path. A network failure throws a `TypeError` from `fetch` and toasts the browser message, which is unchanged baseline behaviour.

**Alternatives considered**

| # | Alternative | Verdict |
|---|---|---|
| A1 | Catch `IntegrityError` on a bare DELETE and map it to 409 | Rejected as the *primary* rule. It depends on the FK pragma and on a generic exception type, so it cannot tell a loan conflict from other constraint faults. It is kept only as the backstop in step 5. |
| A2 | Pre-check loans with no explicit transaction | Rejected. In legacy `sqlite3` mode a SELECT opens no transaction [EXE P2], which leaves a check-then-act race window. |
| A3 | Schema `ON DELETE RESTRICT` or `CASCADE` | Rejected. Both need a migration (out of scope). CASCADE would destroy history and violate NFR-1. |
| A4 | Soft-delete or archive the member | Rejected. It is out of scope and changes the schema and the list contract. |
| A5 | Disable "Remove" in the UI for members with history | Rejected. It needs a list-contract change (Q-8), and the server-side refusal is still required. |
| A6 | Use 400 or 422 for the refusal | Rejected in favour of 409, which matches the existing conflicts: duplicate email, no copies, repeat return [SRC]. |

## Impacted components
| Component | Change | REQ |
|---|---|---|
| `backend/app.py` `delete_member` | Modified as above. It is the only production code change. | REQ-1..4, NFR-1/2 |
| `backend/app.py` `issue_loan`, `return_loan`, `list_loans`, `list_members`, `add_member`, `init_db`, schema | **Not modified** | REQ-5 (regression only) |
| `frontend/script.js`, `index.html`, `style.css` | **Not modified**. The existing error path is sufficient (see Solution). | REQ-3 S3.2 |
| `tests/` (new app test package, e.g. `tests/app/`) | New isolated regression tests. Paths are finalised by the design-planner. | REQ-6 |
| `library.db`, `delete_book`, governance files | Not touched | Out of scope |

**Callers and dependencies [SRC].**
- The only caller of `DELETE /api/members/<id>` is the member-grid `button[data-remove-member]` handler in `frontend/script.js`.
- `loans.member_id` is the only foreign key that references `members`.
- `GET /api/loans` INNER JOINs `members`, so a deleted member could never coexist with orphan loans. With FK enforcement on, such orphans are impossible.
- `loans.member_id` has no index, so both the step-3 query and FK enforcement scan the `loans` table. This is acceptable at the baseline's scale; adding an index is a schema change and is deferred.

## Contracts and data
**`DELETE /api/members/<int:id>`** (the body is always JSON with an `error` key on failure, so the UI contract is preserved, Q-3):

| Condition (evaluated in this order) | Status | Body | Change vs baseline |
|---|---|---|---|
| Member does not exist | 404 | `{"error":"member not found"}` | Unchanged |
| Member has ≥1 loan, active or returned | **409** | `{"error":"member has loan history and cannot be deleted"}` | New. Previously expected to fail as an unhandled 500 [SRC; not reproduced against the app] |
| No loans | 200 | `{"deleted": <id>}` | Unchanged |
| Unexpected DB error (lock timeout, unexplained constraint) | 500 | `{"error":"member could not be deleted due to a database error"}` | New controlled body. Previously an unhandled exception (an HTML debug page under `debug=True`) |

Decisions on the open questions:
- **Q-2:** a single message, with no active/returned distinction and no count. This avoids exposing loan details. An additive `code` field was considered and deferred, because no consumer needs it.
- **Q-8:** the `GET /api/members` contract is unchanged.
- **Q-9:** loan history is preserved, not exposed. No new endpoint is added.

All other endpoints and DOM IDs are unchanged. SQL stays fully parameterised (NFR-2).

**Transaction and concurrency semantics.** Today's runtime is Python 3.12.10 `sqlite3` with `autocommit = LEGACY` (-1) [EXE], rollback-journal mode by default, and the default connect timeout of 5 s [SRC: `get_db` passes no timeout].

| Interleaving | Outcome under design | Evidence |
|---|---|---|
| Delete holds the RESERVED lock; a competing `issue_loan` INSERT arrives | The issuer waits for the lock and then proceeds after the delete commits (see next row), or fails with `OperationalError` if the wait exceeds its timeout. The delete's step-3 result stays valid. | [EXE P3]: a competing writer got `database is locked`; readers were not blocked |
| `issue_loan` checked the member *before* the delete committed, then INSERTs after it | FK enforcement rejects the stale INSERT with `IntegrityError: FOREIGN KEY constraint failed`. No orphan loan and no partial write remain: the copies decrement follows the INSERT and is never reached. | [EXE P4] |
| `issue_loan` commits a loan first; the delete then starts | Step 3 sees the loan, returns 409, and the member is kept | [DES]. The step-3 query was [EXE] under lock |
| Two concurrent deletes of the same member | They are serialised by the lock. The first returns 200; the second sees no row and returns 404. | [DES] |
| Delete of a member with only returned loans, bare DELETE (baseline path) | `IntegrityError`; with the lock and rollback, the rows remain intact | [EXE P1]: members 2/loans 1 unchanged after rollback |

**Residual risk (pre-existing, out of scope):**
- A stale `issue_loan` (row 2 above) still surfaces as an unhandled 500 from *that* route. Fixing it would change `issue_loan`, which REQ-5 freezes. Data integrity holds: NFR-1 is met.
- A follow-up story should wrap `issue_loan` in `BEGIN IMMEDIATE` and map the error to 404 "member not found".

## Risks and decisions
| ID | Risk / decision | Mitigation |
|---|---|---|
| R-1 | The lock is not released on early return (404/409) | Explicit `rollback()` before every return. Teardown `close()` also discards an open transaction. A test asserts that a later write succeeds. |
| R-2 | A busy DB makes the delete wait up to 5 s, then return 500 | Accepted for a single-user SQLite deployment (Q-7). It is shown as a distinct 500, never as a false 409. Using 503 for busy errors was an alternative and was deferred, to keep the contract small. |
| R-3 | `debug=True` HTML trace pages for other unhandled errors | The new route never lets `sqlite3.Error` escape. Other routes are unchanged (baseline §9). |
| R-4 | Tests touch the real `library.db` | The tests monkeypatch `app.DB_FILE` (looked up at call time in `get_db`/`init_db` [SRC]) to a `tempfile` path and run `init_db()` against it. They use `app.test_client()`, and no server is started. No app change is needed for injection (Q-6). |
| R-5 | No test framework is installed (no pytest or Playwright in `.venv` [EXE pip list]) | Use stdlib `unittest`, matching `tests/governance`. No new dependency is added. |
| R-6 | Scope drift (book deletion, history UI) | These are excluded explicitly. Only `delete_member` and the new tests are allowed paths. |

**Isolated regression strategy (REQ-6; the detailed cases belong to design-planner and QA).**
- Each test builds a fresh temporary DB through `init_db()`. The seed data must be accounted for: create dedicated members, books and loans, and use dates that do not depend on the clock where possible.
- Every test asserts the status, the body and the persisted state, read through a separate `sqlite3` connection.

| Area | Cases to cover |
|---|---|
| Delete / refusal (REQ-1..4) | S1.1; S2.1/S2.2/S2.3 (409 plus the member still listed); S3.1 (not 500, exact `error`); S4.1-S4.3 (loan rows and `copies_available` snapshot identical, `GET /api/loans` unchanged); 404 for an unknown id |
| Unexpected-error path | Another connection holds `BEGIN IMMEDIATE` while the test patches the connect timeout to be small; expect 500 with the generic body, member intact, and the lock released afterwards |
| Issue / return regression (REQ-5) | S5.1 (201, due date 14 days after issue, copies decremented); S5.2 (return sets the date and increments copies; repeat return gives 409); S5.3 (404s); S5.4 (only active loans listed) |
| UI (S3.2) | Covered by source trace [SRC] plus the API assertion on `error`. A browser test is optional, because no Playwright is installed. No UI change means no DOM regression surface. |

**Stated as fact vs not.**
- The refusal behaviour, the 409/500 contract and all test outcomes are **[DES]**. Nothing about them has been implemented or run against the app.
- The only executed evidence is the SQLite FK and locking probes P1-P4 and the environment checks: Python 3.12.10, Flask 3.1.3, SQLite 3.49.1, and no pytest or Playwright installed. All exited 0, except one first probe run that failed with `database is locked` inside its own script. That run was rewritten as P4 and its leftover temporary file was removed.
- High risk was not judged present, so no independent critique was requested. The orchestrator may request one.

**Traceability:**
- REQ-1 → steps 2 and 4.
- REQ-2 → step 3 and the lock.
- REQ-3 → the 409 contract and the existing UI toast.
- REQ-4 → no writes on refusal, plus the rollback.
- REQ-5 → `issue_loan`/`return_loan` not modified, covered by regression tests.
- REQ-6 → the strategy above.
- NFR-1 → no cascade, FK backstop.
- NFR-2 → parameterised SQL, `textContent`.
- NFR-3 → `unittest` with a temporary DB.
