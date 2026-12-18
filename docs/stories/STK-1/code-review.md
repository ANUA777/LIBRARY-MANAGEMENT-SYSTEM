# Story: STK-1

## Verdict

PASS

Stage 5 / TASK-04 independent re-review: DEF-01 is resolved. No blocking findings remain. This verdict is not a human approval or stage transition.

## Findings

| ID | Severity / status | Finding |
|---|---|---|
| DEF-01 | Medium — resolved | The prior Stage 5 review failed even though 14 tests passed: the direct loan fixture connection reported `0` for SQLite foreign keys while the Flask request connection reported `1`. At `tests/app/test_loan_regression.py:52–62`, every `_write` opens a fresh connection, enables foreign keys, queries the same connection, and asserts `1` before the first write or implicit transaction. It commits and closes the connection. This meets `impl-plan.md:39`; the independent runtime trace below confirms the exact sequence. |
| OBS-01 | Low — nonblocking, unchanged | `_assert_refused` accepts an unused `other_id` argument (`tests/app/test_member_deletion.py:103`); all three callers pass `None`. It adds no coverage and does not warrant expanding this rework. |

**Production and scope.** The only tracked hunk is `delete_member` (`backend/app.py:192–235`). `BEGIN IMMEDIATE` precedes both checks and serializes writers through DELETE. All member IDs are bound parameters, and the history query does not filter returned loans. The handler rolls back for the preserved 404 and the history-specific 409, and commits before returning 200. A DELETE integrity failure maps to 409 only after rollback and a positive history recheck. Unclassified SQLite faults or a failing recheck return fixed 500 JSON without database diagnostics; the server logs the failure, attempts rollback where a connection is available, and request teardown closes the connection (`backend/app.py:28–40`). The non-cascading loan foreign keys (`:61–71`) remain a backstop. No frontend, schema, connection-helper, loan-route, dependency, database-file, or governance changes appeared in the tracked diff or non-ignored untracked files.

**UI and test limits.** The unchanged member handler uses the API's `body.error` and renders it with `textContent` (`frontend/script.js:23–26,32–41,124–133`); no new XSS sink. This is source evidence, not proof of a visible toast. TEST-06/07 are mandatory at Stage 6 and were not run here. The fault suite covers real lock contention and simulated DELETE/recheck faults, not a natural issue/delete interleaving. Later successful writes show no lock lingered; explicit rollback was verified in source. The accepted stale-issuer 500 remains out of scope (`architecture.md:80–87`).

## Traceability

| Approved scope | Reviewed evidence |
|---|---|
| TASK-02/03; REQ-1 / AC-1, S1.1 | TEST-01 (`tests/app/test_member_deletion.py:86–101`) checks exact 200 JSON, deletion in API and DB, and unchanged unrelated member, loans and stock. TEST-03 (`:141–165`) checks the missing-member 404 and unchanged create/list/duplicate-email contracts. |
| TASK-02/03; REQ-2–4 / AC-2–4, S2.1–S2.3, S3.1, S4.1–S4.3; NFR-1/2 | TEST-02 (`tests/app/test_member_deletion.py:103–139`) checks active, returned and mixed history: exact 409, member retained, loan rows, book counts and active list unchanged, and a later write succeeds. TEST-04 (`:168–258`) covers lock timeout, integrity-error classification and a failed recheck. |
| TASK-03; REQ-5 / AC-5, S5.1–S5.4 | TEST-05 (`tests/app/test_loan_regression.py:79–144`) checks issue/return status, persisted dates, 14-day due interval, stock decrement/restoration, repeat-return 409, missing-resource 404s, no-copies 409 and active-only listing. |
| TASK-03/04; REQ-6 / AC-6, S6.1; NFR-3 | Both modules patch `DB_FILE` before initialization and use synthetic records in a fresh temporary database per case (`tests/app/test_member_deletion.py:24–34`; `tests/app/test_loan_regression.py:31–41`). Both fixture writers enable foreign keys per connection; the reworked loan writer asserts the setting before each insert. |
| TASK-05; REQ-3 / AC-3, S3.2 | TEST-06/07 deferred to Stage 6 as required by `impl-plan.md:48–49`. |

## Evidence

- **Independent governance and scope:** Read-only MCP status reported Stage 5 `running`, no pending registration, and human Stage 4 approval digest `9e657a942297242e355f81e439dd6ab1a7f1967bdf2778e78c57710f0c52575b`. `Get-FileHash -Algorithm SHA256 -LiteralPath` matched all eight approved artifacts. `feat/STK-1` was at `d55f7f5`, equal to local `origin/master` (remote default); the index was empty of changes. `git --no-pager status --short --branch --untracked-files=all` and `git --no-pager diff HEAD -- backend/app.py` (exit 0) showed only the backend hunk, five approved story documents, both new app tests, and this review. The untracked tests and documents were inspected directly. `git --no-pager diff HEAD --check` exited 0.
- **Independent complete regression:** `& .\.venv\Scripts\python.exe -B -m unittest discover -s tests/app -p 'test_*.py' -v` exited **0** on Python 3.12.10: **14 tests in 0.634s, OK**, 10 member tests plus 4 loan tests, no failures or skips. This is all of TEST-01 through TEST-05; the IDs denote coverage groups, not individual test counts. No browser or repository database was used.
- **Independent DEF-01 runtime check:** `& .\.venv\Scripts\python.exe -B -` (inline, in-memory instrumentation of the loan fixture's connection factory and assertion; no source changes) exited **0**. All **4** loan tests passed in **0.150s**. On SQLite 3.49.1, all **12** seed-write connections showed `PRAGMA foreign_keys = ON` → read back `1` → successful runtime assertion → `BEGIN` → `INSERT` → `COMMIT`.
- **Prior, approved evidence (not this review's execution):** `implementation-summary.md:26–35` and `defect-resolution.md:13–15` record the same post-fix verbose discovery run at `2026-12-18T11:00:10+05:30`: exit 0, **14 tests in 0.703s**, TEST-01 through TEST-05. These two records describe one complete run, not two. The summary additionally reports a 14-test discovery rerun and a four-test loan-only run. The earlier failed review's 14 passing cases did not establish fixture FK enforcement and are not post-fix evidence.
