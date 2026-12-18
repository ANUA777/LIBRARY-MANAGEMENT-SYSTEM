# Story: STK-1

## Objective
**Source:** Jira STK-1 (status To Do, read-only verification), parent STK-6 "circulation enhancements". Other STK-6 features are out of scope for this story.

The librarian wants member deletion to be safe: circulation history must be preserved, and a refused deletion must produce a meaningful validation message instead of a generic error.

**Baseline approval and acknowledged limitations (recorded; no separate persisted onboarding gate exists):**
- Explicit human onboarding approval was given in this session for the committed `docs/baseline-hld.md` (worktree HEAD `d55f7f5`).
- The human acknowledged that the following are missing and will be addressed at the relevant stages: baseline LLD, application automated tests, application CI.
- Git status was reported clean, `master` synced with `origin/master`, and `.venv` Python 3.12.10 confirmed (exit 0). These are orchestrator-supplied facts, not re-run by this stage.

**Baseline evidence (read-only inspection of `docs/baseline-hld.md`, `backend/app.py`, `frontend/script.js`):**
- `DELETE /api/members/<id>` returns 404 `{"error":"member not found"}` for a missing member. Otherwise it runs a bare `DELETE`, commits, and returns `{"deleted": id}` with 200 (`backend/app.py`, `delete_member`).
- `loans.member_id` is `NOT NULL` with a foreign key to `members(id)` and no `ON DELETE` action. Request connections run `PRAGMA foreign_keys = ON`.
- The route has no loan check and does not catch `sqlite3.IntegrityError`. The baseline HLD §8 flags this as a known risk. Deleting a referenced member is *expected* to fail at the database layer. This was **not executed or reproduced** (no live DB or test startup in this stage).
- `GET /api/loans` returns only loans with `return_date IS NULL`. Returned loans stay in the `loans` table but are not exposed by any endpoint or UI.
- The UI "Remove" button calls the delete endpoint and, on error, shows `err.message` in a toast. The message is `body.error` if present, else `Request failed (<status>)` (`frontend/script.js` lines 32-41, 124-133).

## Scope
**In scope**
- Member deletion behaviour for `DELETE /api/members/<id>` and the member "Remove" UI feedback.
- Preservation of loan records when deletion of a member is refused.
- Regression of existing issue and return behaviour.
- Automated regression tests for the above (Jira AC 6).

**Out of scope**
- Other STK-6 circulation features.
- Book deletion. The baseline notes the same exposure, but it is not in the story.
- Loan history UI or endpoint, authentication, schema migrations, and member soft-delete or archival. These are not requested.
- Design decisions: this document does not choose an implementation approach.

## Requirements and acceptance criteria
Jira AC numbering is preserved: AC-n = Jira acceptance criterion n, in the order given. Each AC has one REQ-n.

| REQ | AC (Jira #) | Requirement | Observable scenarios |
|---|---|---|---|
| REQ-1 | AC-1 | A member with no loan records of any kind can be deleted. | **S1.1** Member with zero loans: DELETE returns success (the baseline success is 200 `{"deleted": id}`). The member is then absent from `GET /api/members`. |
| REQ-2 | AC-2 | A member with at least one loan, active (`return_date` null) or historical (`return_date` set), must not be hard-deleted. The deletion is refused and the member row remains. | **S2.1** Member with only an active loan: refused, member still in `GET /api/members`. **S2.2** Member whose loans are all returned (no active loan): refused, member still listed. **S2.3** Member with both active and returned loans: refused, member still listed. |
| REQ-3 | AC-3 | A refused deletion returns a meaningful validation response (a deliberate 4xx with an `error` message stating the member has loan history and cannot be deleted) rather than an unhandled or generic database or server error. | **S3.1** For S2.1-S2.3, the response is not a 500 or generic failure and its body is non-empty and descriptive. **S3.2** The UI "Remove" toast shows that message via the existing `body.error` path. |
| REQ-4 | AC-4 | Existing loan records, both active and returned, are unchanged (rows, ids, `member_id`, dates, `return_date`) after a refused deletion. Book `copies_available` is also unchanged by the refusal. | **S4.1** Loan rows are identical before and after a refused DELETE. **S4.2** A returned-only member's history is still intact. **S4.3** A refusal leaves `GET /api/loans` unchanged. |
| REQ-5 | AC-5 | Issuing a loan and returning a loan behave as in the baseline. | **S5.1** `POST /api/loans` still returns 201 with a due date 14 days after issue and decrements `copies_available`. **S5.2** `POST /api/loans/<id>/return` still sets `return_date` and increments `copies_available`; a repeat return is still 409. **S5.3** The 404 responses for a missing book, member or loan are unchanged. **S5.4** `GET /api/loans` still lists only active loans. |
| REQ-6 | AC-6 | Automated regression tests cover REQ-1 to REQ-5, including the active-only, returned-only and no-history cases. Tests must be isolated and deterministic: temporary database, no use of `library.db`, and assertions on status, body and persisted state. | **S6.1** Tests for S1.1, S2.1-S2.3, S3.1, S4.1-S4.3 and S5.1-S5.4 pass. |

**Preserved baseline behaviour (non-regression constraints)**
- DELETE for a non-existent member still returns 404 `{"error":"member not found"}`. This is not changed by the story and is an assumption (see Q-4).
- Member list, creation and duplicate-email 409 behaviour are unchanged.

**Non-functional requirements**
- NFR-1 (data integrity): no loan data loss on any deletion path.
- NFR-2 (security): SQL values stay parameterised, and UI text stays HTML-escaped as in the baseline.
- NFR-3 (testing): the tests follow `.github/instructions/testing.instructions.md`: isolated fixtures and deterministic data. Actual command exit codes are to be recorded when tests are run in later stages.

## Constraints and open questions
**Constraints**
- Python 3.12.10 in `.venv` (orchestrator-confirmed). Flask plus stdlib `sqlite3`. No application test framework or CI exists today (acknowledged gap).
- The DB path is relative to the working directory (`library.db`). Isolated tests must therefore not touch the real DB. How they achieve this is a design question (Q-6).
- This stage made no application, test or governance changes, and no live DB access, test startup or external writes.

**Open questions (for human or design stages; no decisions made here)**
- Q-1: Exact refusal status code: 409 Conflict (consistent with the existing conflict responses) or 400/422? AC-3 only requires a "meaningful validation" response.
- Q-2: Exact message wording. Should it distinguish active from historical loans, or give a single message? Should it include the loan count?
- Q-3: Response body contract: keep `{"error": "..."}` only, or add structured fields (e.g. a reason code)? The UI currently reads only `error`.
- Q-4: The non-existent-member 404 precedence over the loan check is assumed unchanged. Confirm.
- Q-5: Should the UI proactively hide or disable "Remove" for members with history, or is a server-side refusal and toast sufficient? The story is silent.
- Q-6: Test approach (temporary-DB mechanism, test framework, and how the DB path is injected) is deferred to design and test-design.
- Q-7: The checking and deleting of a member's loans should not be racy. Is concurrency a concern beyond the single-user SQLite baseline? Assumed no.
- Q-8: Is the `GET /api/members` list contract to stay unchanged (no added loan-count or history flag)? Assumed unchanged unless the human decides otherwise.
- Q-9: Jira describes "preserve circulation history", but no history view exists (baseline §8). Confirm that the story requires preservation only, not exposure.

**Contradictions found:** none between Jira (as relayed) and the baseline. Note that the baseline describes the database failure as *expected*, not confirmed by execution.

**Evidence/traceability:** Jira AC 1-6 map to REQ-1..6 in order. Files read: `docs/baseline-hld.md`, `backend/app.py`, `frontend/script.js` (member and loan parts), `templates/artifacts/requirements.md`, `.github/instructions/documentation.instructions.md` and `testing.instructions.md`. No sensitive files read.
