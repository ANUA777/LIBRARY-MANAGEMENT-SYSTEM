"""STK-1 member deletion tests (TEST-01..TEST-04).

Isolated: each test uses a fresh temporary SQLite file and the Flask test
client. The repository library.db is never opened. Data is synthetic.
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import app as appmod  # noqa: E402

REAL_CONNECT = sqlite3.connect  # captured before any test patches it
MSG_HISTORY = "member has loan history and cannot be deleted"
MSG_DB = "member could not be deleted due to a database error"


class DeletionTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = os.path.join(os.path.abspath(self._tmp.name), "test.sqlite3")
        patcher = mock.patch.object(appmod, "DB_FILE", self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        appmod.init_db()
        self.client = appmod.app.test_client()

    # -- direct DB helpers (short-lived, separate connections) --
    def q(self, sql, params=()):
        conn = REAL_CONNECT(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def write(self, sql, params=()):
        conn = REAL_CONNECT(self.db_path, timeout=0.5)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def make_member(self, tag):
        return self.write("INSERT INTO members (name, email) VALUES (?, ?)",
                          (f"STK1 {tag}", f"{tag}@example.test"))

    def make_book(self, tag, total=2, available=2):
        return self.write(
            "INSERT INTO books (title, author, copies_total, copies_available) VALUES (?, ?, ?, ?)",
            (f"STK1 Book {tag}", "Synthetic Author", total, available))

    def make_loan(self, book_id, member_id, returned):
        return self.write(
            "INSERT INTO loans (book_id, member_id, issue_date, due_date, return_date) "
            "VALUES (?, ?, '2025-01-01', '2025-01-15', ?)",
            (book_id, member_id, "2025-01-04" if returned else None))

    def loans(self):
        return self.q("SELECT * FROM loans ORDER BY id")

    def books(self):
        return self.q("SELECT id, copies_total, copies_available FROM books ORDER BY id")

    def member_ids(self):
        return [r[0] for r in self.q("SELECT id FROM members ORDER BY id")]

    def listed_member_ids(self):
        return [m["id"] for m in self.client.get("/api/members").get_json()]

    def delete(self, member_id):
        return self.client.delete(f"/api/members/{member_id}")


class TestDeleteOutcomes(DeletionTestBase):
    def test_01_member_without_loans_is_deleted(self):
        target = self.make_member("noloans")
        other = self.make_member("other")
        book = self.make_book("a")
        self.make_loan(book, other, returned=False)
        loans_before, books_before = self.loans(), self.books()

        resp = self.delete(target)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"deleted": target})
        self.assertNotIn(target, self.listed_member_ids())
        self.assertNotIn(target, self.member_ids())
        self.assertIn(other, self.member_ids())
        self.assertEqual(self.loans(), loans_before)
        self.assertEqual(self.books(), books_before)

    def _assert_refused(self, member_id, other_id):
        loans_before, books_before = self.loans(), self.books()
        active_before = self.client.get("/api/loans").get_json()

        resp = self.delete(member_id)

        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json(), {"error": MSG_HISTORY})
        self.assertIn(member_id, self.listed_member_ids())
        self.assertIn(member_id, self.member_ids())
        self.assertEqual(self.loans(), loans_before)
        self.assertEqual(self.books(), books_before)
        self.assertEqual(self.client.get("/api/loans").get_json(), active_before)
        # The write lock must have been released by the refusal.
        self.write("INSERT INTO members (name, email) VALUES (?, ?)",
                   ("STK1 after", "after@example.test"))

    def test_02a_active_only_loan_is_refused(self):
        m = self.make_member("active")
        b = self.make_book("a", 2, 1)
        self.make_loan(b, m, returned=False)
        self._assert_refused(m, None)

    def test_02b_returned_only_loan_is_refused(self):
        m = self.make_member("returned")
        b = self.make_book("b", 2, 2)
        self.make_loan(b, m, returned=True)
        self._assert_refused(m, None)
        self.assertEqual(self.client.get("/api/loans").get_json(), [])

    def test_02c_mixed_loans_are_refused(self):
        m = self.make_member("mixed")
        b1 = self.make_book("c1", 2, 1)
        b2 = self.make_book("c2", 2, 2)
        self.make_loan(b1, m, returned=False)
        self.make_loan(b2, m, returned=True)
        self._assert_refused(m, None)

    def test_03_missing_member_is_404_and_changes_nothing(self):
        m = self.make_member("keep")
        b = self.make_book("d")
        self.make_loan(b, m, returned=True)
        members_before, loans_before = self.member_ids(), self.loans()

        resp = self.delete(99999)

        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json(), {"error": "member not found"})
        self.assertEqual(self.member_ids(), members_before)
        self.assertEqual(self.loans(), loans_before)
        self.write("INSERT INTO members (name, email) VALUES (?, ?)",
                   ("STK1 after404", "after404@example.test"))

    def test_03_member_create_list_and_duplicate_email_unchanged(self):
        r = self.client.post("/api/members", json={"name": "STK1 New", "email": "new@example.test"})
        self.assertEqual(r.status_code, 201)
        body = r.get_json()
        self.assertEqual((body["name"], body["email"]), ("STK1 New", "new@example.test"))
        self.assertIn(body["id"], self.listed_member_ids())
        dup = self.client.post("/api/members", json={"name": "Dup", "email": "new@example.test"})
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.get_json(),
                         {"error": "a member with email new@example.test already exists"})


class _FaultConn(sqlite3.Connection):
    """Test-only connection injecting faults into the member DELETE path."""

    mode = None  # set per test on the subclass created by _factory()
    deleted_failed = False

    def execute(self, sql, *args):
        up = " ".join(sql.upper().split())
        if up.startswith("DELETE FROM MEMBERS"):
            type(self).deleted_failed = True
            raise sqlite3.IntegrityError("injected constraint failure")
        if type(self).deleted_failed and up.startswith("SELECT 1 FROM LOANS"):
            if type(self).mode == "recheck_positive":
                return super().execute("SELECT 1 AS x")
            if type(self).mode == "recheck_error":
                raise sqlite3.OperationalError("injected recheck failure")
        return super().execute(sql, *args)


class TestUnexpectedDatabaseErrors(DeletionTestBase):
    def _patched_connect(self, factory=None, timeout=None):
        def connect(*a, **kw):
            if factory is not None:
                kw["factory"] = factory
            if timeout is not None:
                kw["timeout"] = timeout
            return REAL_CONNECT(*a, **kw)
        return mock.patch.object(sqlite3, "connect", connect)

    def _request_expecting_error_log(self, member_id):
        with self.assertLogs(appmod.app.logger, level="ERROR"):
            return self.delete(member_id)

    def test_04a_lock_timeout_is_500_not_409(self):
        m = self.make_member("locked")
        b = self.make_book("e")
        self.make_loan(b, self.make_member("x"), returned=True)
        member_ids_before, loans_before = self.member_ids(), self.loans()

        holder = REAL_CONNECT(self.db_path, isolation_level=None)
        try:
            holder.execute("BEGIN IMMEDIATE")
            with self._patched_connect(timeout=0.1):
                resp = self._request_expecting_error_log(m)
        finally:
            holder.execute("ROLLBACK") if holder.in_transaction else None
            holder.close()

        self.assertEqual(resp.status_code, 500)
        self.assertEqual(resp.get_json(), {"error": MSG_DB})
        self.assertNotIn("lock", resp.get_data(as_text=True).lower())
        self.assertEqual(self.member_ids(), member_ids_before)
        self.assertEqual(self.loans(), loans_before)
        # After the holder released the lock, the request succeeds.
        self.assertEqual(self.delete(m).status_code, 200)
        self.assertNotIn(m, self.member_ids())

    def _fault_factory(self, mode):
        return type("FaultConn", (_FaultConn,), {"mode": mode, "deleted_failed": False})

    def test_04b_delete_integrity_error_without_history_is_500(self):
        m = self.make_member("fault")
        with self._patched_connect(factory=self._fault_factory("none")):
            resp = self._request_expecting_error_log(m)
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(resp.get_json(), {"error": MSG_DB})
        self.assertNotIn("injected", resp.get_data(as_text=True))
        self.assertIn(m, self.member_ids())
        self.write("INSERT INTO members (name, email) VALUES (?, ?)",
                   ("STK1 afterfault", "afterfault@example.test"))

    def test_04c_delete_integrity_error_with_history_on_recheck_is_409(self):
        m = self.make_member("fallback")
        with self._patched_connect(factory=self._fault_factory("recheck_positive")):
            resp = self.delete(m)  # business refusal: no error log expected
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json(), {"error": MSG_HISTORY})
        self.assertIn(m, self.member_ids())
        self.write("INSERT INTO members (name, email) VALUES (?, ?)",
                   ("STK1 afterfallback", "afterfallback@example.test"))

    def test_04d_failing_recheck_is_controlled_500(self):
        m = self.make_member("recheckfail")
        with self._patched_connect(factory=self._fault_factory("recheck_error")):
            resp = self._request_expecting_error_log(m)
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(resp.get_json(), {"error": MSG_DB})
        self.assertNotIn("injected", resp.get_data(as_text=True))
        self.assertIn(m, self.member_ids())
        self.write("INSERT INTO members (name, email) VALUES (?, ?)",
                   ("STK1 afterrecheck", "afterrecheck@example.test"))


if __name__ == "__main__":
    unittest.main()
