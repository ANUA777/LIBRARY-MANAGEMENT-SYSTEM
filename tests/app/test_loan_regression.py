"""STK-1 issue/return regression tests (TEST-05).

Isolated temporary SQLite file and Flask test client; library.db is never
opened. The issue/return date is fixed by patching backend.app.date.
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import app as appmod  # noqa: E402

REAL_CONNECT = sqlite3.connect
FIXED_TODAY = date(2025, 3, 10)


class _FixedDate(date):
    @classmethod
    def today(cls):
        return FIXED_TODAY


class LoanRegressionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = os.path.join(os.path.abspath(self._tmp.name), "test.sqlite3")
        for target, value in (("DB_FILE", self.db_path), ("date", _FixedDate)):
            p = mock.patch.object(appmod, target, value)
            p.start()
            self.addCleanup(p.stop)
        appmod.init_db()
        self.client = appmod.app.test_client()
        self.book = self._write(
            "INSERT INTO books (title, author, copies_total, copies_available) VALUES (?, ?, ?, ?)",
            ("STK1 Reg Book", "Synthetic Author", 2, 2))
        self.one_copy_book = self._write(
            "INSERT INTO books (title, author, copies_total, copies_available) VALUES (?, ?, ?, ?)",
            ("STK1 Reg Single", "Synthetic Author", 1, 0))
        self.member = self._write(
            "INSERT INTO members (name, email) VALUES (?, ?)",
            ("STK1 Reg Member", "reg@example.test"))

    def _write(self, sql, params=()):
        conn = REAL_CONNECT(self.db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            fk_state = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            self.assertEqual(fk_state, 1, "fixture connection must enforce foreign keys")
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def _q(self, sql, params=()):
        conn = REAL_CONNECT(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def _copies(self, book_id):
        return self._q("SELECT copies_available FROM books WHERE id = ?", (book_id,))[0][0]

    def _issue(self, book_id=None, member_id=None):
        return self.client.post("/api/loans", json={
            "book_id": self.book if book_id is None else book_id,
            "member_id": self.member if member_id is None else member_id})

    def test_05_issue_returns_201_with_due_date_and_decrements_copies(self):
        resp = self._issue()
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertEqual(body["issue_date"], "2025-03-10")
        self.assertEqual(body["due_date"], "2025-03-24")  # +14 days
        self.assertIsNone(body["return_date"])
        self.assertEqual((body["book_id"], body["member_id"]), (self.book, self.member))
        row = self._q("SELECT book_id, member_id, issue_date, due_date, return_date "
                      "FROM loans WHERE id = ?", (body["id"],))[0]
        self.assertEqual(row, (self.book, self.member, "2025-03-10", "2025-03-24", None))
        self.assertEqual(self._copies(self.book), 1)

    def test_05_return_sets_date_restores_copy_and_repeat_is_409(self):
        loan_id = self._issue().get_json()["id"]
        self.assertEqual(self._copies(self.book), 1)

        resp = self.client.post(f"/api/loans/{loan_id}/return")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["id"], loan_id)
        self.assertEqual(body["return_date"], "2025-03-10")
        self.assertEqual(self._q("SELECT return_date FROM loans WHERE id = ?", (loan_id,))[0][0],
                         "2025-03-10")
        self.assertEqual(self._copies(self.book), 2)

        loans_before = self._q("SELECT * FROM loans ORDER BY id")
        again = self.client.post(f"/api/loans/{loan_id}/return")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.get_json(), {"error": "this loan was already returned"})
        self.assertEqual(self._q("SELECT * FROM loans ORDER BY id"), loans_before)
        self.assertEqual(self._copies(self.book), 2)

    def test_05_not_found_and_no_copies_responses_unchanged(self):
        missing_book = self._issue(book_id=99999)
        self.assertEqual(missing_book.status_code, 404)
        self.assertEqual(missing_book.get_json(), {"error": "book not found"})

        missing_member = self._issue(member_id=99999)
        self.assertEqual(missing_member.status_code, 404)
        self.assertEqual(missing_member.get_json(), {"error": "member not found"})

        missing_loan = self.client.post("/api/loans/99999/return")
        self.assertEqual(missing_loan.status_code, 404)
        self.assertEqual(missing_loan.get_json(), {"error": "loan not found"})

        no_copies = self._issue(book_id=self.one_copy_book)
        self.assertEqual(no_copies.status_code, 409)
        self.assertEqual(no_copies.get_json(),
                         {"error": "no available copies of 'STK1 Reg Single'"})
        self.assertEqual(self._q("SELECT COUNT(*) FROM loans")[0][0], 0)
        self.assertEqual(self._copies(self.book), 2)

    def test_05_active_listing_excludes_returned_loans(self):
        returned_id = self._issue().get_json()["id"]
        active_id = self._issue().get_json()["id"]
        self.client.post(f"/api/loans/{returned_id}/return")

        resp = self.client.get("/api/loans")
        self.assertEqual(resp.status_code, 200)
        listed = resp.get_json()
        self.assertEqual([loan["id"] for loan in listed], [active_id])
        self.assertIsNone(listed[0]["return_date"])
        self.assertEqual(listed[0]["member_name"], "STK1 Reg Member")
        self.assertEqual(listed[0]["book_title"], "STK1 Reg Book")


if __name__ == "__main__":
    unittest.main()
