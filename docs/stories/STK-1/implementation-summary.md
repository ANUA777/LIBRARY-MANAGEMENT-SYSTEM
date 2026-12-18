# Story: STK-1

## Changes
Branch `feat/STK-1` (from `master` d55f7f5). Only allowlisted paths were changed. Nothing was staged or committed.

| Path | Change | Task |
|---|---|---|
| `backend/app.py` | Only `delete_member` was modified, with a nested helper and no change elsewhere. It runs `BEGIN IMMEDIATE`, then a parameterised member lookup. A missing member rolls back and returns 404 `{"error":"member not found"}`. Any loan (active or returned) rolls back and returns 409 `{"error":"member has loan history and cannot be deleted"}`. Otherwise it runs `DELETE`, commits, and returns 200 `{"deleted": id}`. A `DELETE` `IntegrityError` rolls back and re-checks for loans. If loans exist it returns the same 409. Otherwise, or if the re-check itself fails, it falls into the generic handler. Any other `sqlite3.Error` (including lock timeout and connection or transaction failure) is logged server-side, rolled back where a connection exists, and returns 500 `{"error":"member could not be deleted due to a database error"}`. No SQLite text or stack trace is returned. | TASK-02 |
| `tests/app/test_member_deletion.py` | New. TEST-01 to TEST-04: 10 tests. | TASK-03 |
| `tests/app/test_loan_regression.py` | New. TEST-05: 4 tests. Rework DEF-01 now enables `PRAGMA foreign_keys = ON` inside the `_write` fixture helper and asserts the connection reports `1` before each insert, matching the Stage 3 fixture contract. This Stage 4 rework adds no further code changes; it records the post-fix regression run requested by governance. | TASK-03 |
| `docs/stories/STK-1/implementation-summary.md` | This file. | TASK-03 |

No frontend, schema, `library.db`, dependency, governance, approval, Jira or Confluence change was made.

## Traceability
| Test | Tests | REQ / scenario |
|---|---|---|
| TEST-01 | `test_01_member_without_loans_is_deleted` | REQ-1, S1.1 |
| TEST-02 | `test_02a_active_only_loan_is_refused`, `test_02b_returned_only_loan_is_refused`, `test_02c_mixed_loans_are_refused` | REQ-2/3/4, S2.1-S2.3, S3.1, S4.1-S4.3. They check the exact 409 body, the member still listed and persisted, ordered loan rows and `copies_available` unchanged, the `GET /api/loans` JSON unchanged, and a later write succeeding (lock released). |
| TEST-03 | `test_03_missing_member_is_404_and_changes_nothing`, `test_03_member_create_list_and_duplicate_email_unchanged` | Preserved baseline behaviour |
| TEST-04 | `test_04a_lock_timeout_is_500_not_409`, `test_04b_delete_integrity_error_without_history_is_500`, `test_04c_delete_integrity_error_with_history_on_recheck_is_409`, `test_04d_failing_recheck_is_controlled_500` | REQ-2/3/4 fault contract. 04a uses a real second connection holding `BEGIN IMMEDIATE` and a 0.1 s connect timeout. 04b to 04d use a test-only `sqlite3.Connection` subclass that injects faults, so they cover handler branches and not natural interleavings. |
| TEST-05 | the 4 tests in `test_loan_regression.py` | REQ-5, S5.1-S5.4. The date is fixed via a patched `backend.app.date`. |

Isolation: each test uses a fresh `TemporaryDirectory` SQLite file, with `backend.app.DB_FILE` patched before `init_db()`, and `app.test_client()`. Fixture rows are synthetic. `library.db` was not opened (the git status shows no change to it).

## Commands and results
Run from the repo root with the existing `.venv` (no installs):

| # | Command | Exit code | Result |
|---|---|---|---|
| 1 | `.\.venv\Scripts\python.exe -B -m unittest discover -s tests/app -p 'test_*.py' -v` | 0 | Ran 14 tests in 0.703 s, OK (2026-12-18T11:00:10+05:30 evidence run) |
| 2 | `.\.venv\Scripts\python.exe -B -m unittest discover -s tests/app -p 'test_*.py'` (rerun) | 0 | Ran 14 tests, OK, about 0.6 s |
| 3 | `git --no-pager diff --check` | 0 | No whitespace errors |
| 4 | `git --no-pager status --short --untracked-files=all` | 0 | ` M backend/app.py`, new `tests/app/test_loan_regression.py` and `tests/app/test_member_deletion.py`, plus the untracked Stage 1-3 artifacts and this summary |
| 5 | `.\.venv\Scripts\python.exe -B -m unittest tests.app.test_loan_regression -v` | 0 | Rework evidence run: 4 loan regression tests passed, verifying FK enforcement assertion before writes |

## Limitations
- TEST-06 and TEST-07 (real-browser Remove toast, S3.2) were not run. They are mandatory at Stage 6 QA.
- The tests were not run against the baseline `delete_member` to show that they fail there (no mutation or negative run).
- The 04b to 04d fault paths are simulated by injection. The race interleavings from the architecture are not exercised.
- Stderr logging in 04a, 04b and 04d is captured with `assertLogs`.
- The lock-timeout test relies on the patched connect timeout (0.1 s) and on SQLite locking behaviour on Windows. It passed on this host only.
- Residual risk (accepted in the architecture): a stale `issue_loan` can still return an unhandled 500. Out of scope.
- Native hook or governance enforcement was not observed to block anything. No governance writes were made.
- The actual model is not exposed to this agent.
