# Story: STK-1

## Defect
- **ID:** DEF-01 (see `docs/stories/STK-1/code-review.md`).
- **Scope:** Loan regression fixture writer `_write` opened a new SQLite connection without enabling or verifying `PRAGMA foreign_keys = ON`, violating the Stage 3 fixture contract and risked future loan-child inserts bypassing FK checks.

## Root cause
SQLite enforces foreign keys per connection. The fixture helper introduced in TASK-03 wrote seed data using a plain connection, so its FK pragma defaulted to `0` even though the Flask request connection (used by TEST-05) reported `1`. The omission stemmed from mirroring the earlier `tests/app/test_member_deletion.py` helper without carrying over the pragma guard that code-review flagged.

## Resolution
No production code changed for this rework. DEF-01 was cleared previously by updating `_write` to execute `PRAGMA foreign_keys = ON` and assert `connection.execute('PRAGMA foreign_keys').fetchone()[0] == 1` before any inserts, keeping TASK-03 / TEST-05 fixtures compliant. This second Stage 4 rework documents the post-fix regression evidence without touching backend or test files.

## Evidence
- `.\.venv\Scripts\python.exe -B -m unittest discover -s tests/app -p 'test_*.py' -v` → exit 0, **14 tests**, **OK**, **0.703s** (Timestamp: 2026-12-18T11:00:10+05:30 run). The suite covers TEST-01 through TEST-05, including the FK assertion inside the loan regression fixture writer.
- `tests/app/test_loan_regression.py` TEST-05 continues to assert `connection.execute('PRAGMA foreign_keys').fetchone()[0] == 1` before each `_write` insert, proving the fixture guard executed in this run.

## Status
Evidence-only Stage 4 rework complete; awaiting independent re-review and QA (TASK-04/TASK-05 remain pending). No governance writes, approvals, or code changes were performed in this iteration.
