# Story: STK-1

## Changes
- **Story:** Handle member deletion safely when loan history exists (Jira STK-1, parent STK-6; status To Do at read time, not transitioned).
- **`backend/app.py`** (`delete_member` only, tracked, modified): wraps the delete in `BEGIN IMMEDIATE`. Returns 404 `{"error":"member not found"}` for a missing member. Returns 409 `{"error":"member has loan history and cannot be deleted"}` when any active or returned loan exists. Returns 200 `{"deleted": id}` for a history-free member. An `IntegrityError` on DELETE is re-checked for loans (409 if history exists). Other SQLite faults return a fixed 500 JSON with no database detail.
- **`tests/app/test_member_deletion.py`** (new, untracked): TEST-01 to TEST-04, 10 tests.
- **`tests/app/test_loan_regression.py`** (new, untracked): TEST-05, 4 tests. Fixture enables and asserts `PRAGMA foreign_keys = ON` per connection (DEF-01 resolved).
- **`docs/stories/STK-1/`** (new, untracked): approved Stage 1 to 6 artifacts plus this file and `execution-summary.md`.
- **Not changed:** frontend, schema, `library.db`, dependencies, governance, Jira/Confluence.

## Verification
- **Stage 5 code review:** PASS (`code-review.md`). DEF-01 resolved; OBS-01 is a low, non-blocking unused parameter.
- **Stage 4 evidence:** `python -B -m unittest discover -s tests/app -p 'test_*.py' -v`, exit 0, 14 tests OK (recorded in `implementation-summary.md` and `defect-resolution.md`).
- **Stage 6 QA:** PASS (`verification-report.md`). Same 14-test command exit 0. Browser TEST-06 (active member) and TEST-07 (returned member) each emitted 409 and showed the expected toast; data unchanged after reload.
- **Release check:** no tests were rerun in Stage 7. All results above are the approved Stage 4 to 6 evidence.
- **Limits recorded by QA:** race interleavings are not exercised naturally (fault injection only). Stale `issue_loan` 500 is an accepted residual risk outside scope.

## Documentation sync plan
- **Confluence (space TSPD, "The Stacks – Project Documentation"):** read-only search for "TSPD", "STK-1" and "Member deletion" found the space and one attachment titled "TSPD" (id 3047521). No page carrying a stable `STK-1` marker was found. Proposed: create or update one TSPD page for STK-1 after authorization. Content is limited to the Changes and Verification sections above. No Confluence write was made.
- **Jira STK-1:** proposed comment linking the PR and the Stage 6 verdict. No transition, because the parent transition is not automatic and STK-1 must not move without authorization. Status read: To Do.
- **Repository docs:** no README or CHANGELOG change is proposed. The changes are a backend fix and tests with no user-facing setup change. Stage 7 has not verified whether either file needs an entry.
- **Known doc inconsistency (non-blocking):** `defect-resolution.md` Status still says "awaiting independent re-review and QA (TASK-04/TASK-05 remain pending)". Stage 5 and 6 have since passed. Do not edit approved artifacts in Stage 7. Report to the orchestrator.

## Release and PR plan
- **Branch:** `feat/STK-1`. HEAD `d55f7f5`, equal to `origin/master`.
- **Base:** `master` (`origin/master`).
- **Proposed staging (exact paths, after authorization):**
  - `backend/app.py`
  - `tests/app/test_member_deletion.py`
  - `tests/app/test_loan_regression.py`
  - `docs/stories/STK-1/` (approved artifacts, `release-notes.md`, `execution-summary.md`)
- **Excluded:** `library.db` (ignored), `.venv/` (ignored), any other working-tree change.
- **Proposed commit message:** `STK-1: handle member deletion safely when loan history exists`.
- **Proposed push:** `git push -u origin feat/STK-1`. No force push.
- **Proposed PR:** title `STK-1: Handle member deletion safely when loan history exists`, base `master`, head `feat/STK-1`. Body is this file's Changes and Verification sections, with a link to the Jira key.
- **PR creation:** `gh` CLI is not available on this host. Creation needs a GitHub tool or a manual step.
- **Merge:** not performed by this stage.
- **Rollback:** revert the commit on `feat/STK-1` before merge, or revert the merge commit on `master`. The only code change is `delete_member`, so reverting restores the prior behaviour. No schema or data migration is involved.

## Blockers
- Explicit human authorization for the Git push, PR, Confluence write and Jira comment is not recorded. Nothing has been performed.
- `gh` is not available to create the PR.
- The Stage 7 release approval is not recorded in governance (status `running`, no pending registration).
