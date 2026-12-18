"""
The Stacks — Backend API
-------------------------
A small Flask REST API backing the library management system.
Data is stored in SQLite (library.db), created automatically on first run.

Run with:
    pip install flask
    python app.py

The API listens on http://localhost:5000
"""

import sqlite3
from datetime import date, timedelta
from flask import Flask, jsonify, request, g

DB_FILE = "library.db"
LOAN_DAYS = 14

app = Flask(__name__)


# ---------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_FILE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DB_FILE)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            copies_total INTEGER NOT NULL DEFAULT 1,
            copies_available INTEGER NOT NULL DEFAULT 1
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS loans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL,
            member_id INTEGER NOT NULL,
            issue_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            return_date TEXT,
            FOREIGN KEY (book_id) REFERENCES books(id),
            FOREIGN KEY (member_id) REFERENCES members(id)
        )
    """)
    # Seed a little sample data if the catalog is empty
    cur = conn.execute("SELECT COUNT(*) FROM books")
    if cur.fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO books (title, author, copies_total, copies_available) VALUES (?, ?, ?, ?)",
            [
                ("The Hobbit", "J.R.R. Tolkien", 3, 3),
                ("Pride and Prejudice", "Jane Austen", 2, 2),
                ("Dune", "Frank Herbert", 2, 2),
            ],
        )
        conn.execute(
            "INSERT INTO members (name, email) VALUES (?, ?)",
            ("Alice Wren", "alice@example.com"),
        )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------
# CORS (handled manually so no extra dependency is required)
# ---------------------------------------------------------------------

@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@app.route("/api/<path:_path>", methods=["OPTIONS"])
def cors_preflight(_path):
    return "", 204


# ---------------------------------------------------------------------
# Books
# ---------------------------------------------------------------------

@app.route("/api/books", methods=["GET"])
def list_books():
    db = get_db()
    q = request.args.get("q", "").strip()
    if q:
        rows = db.execute(
            "SELECT * FROM books WHERE title LIKE ? OR author LIKE ? ORDER BY title",
            (f"%{q}%", f"%{q}%"),
        ).fetchall()
    else:
        rows = db.execute("SELECT * FROM books ORDER BY title").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/books", methods=["POST"])
def add_book():
    payload = request.get_json(force=True) or {}
    title = (payload.get("title") or "").strip()
    author = (payload.get("author") or "").strip()
    copies = payload.get("copies", 1)
    try:
        copies = max(1, int(copies))
    except (TypeError, ValueError):
        copies = 1

    if not title or not author:
        return jsonify({"error": "title and author are required"}), 400

    db = get_db()
    cur = db.execute(
        "INSERT INTO books (title, author, copies_total, copies_available) VALUES (?, ?, ?, ?)",
        (title, author, copies, copies),
    )
    db.commit()
    book = db.execute("SELECT * FROM books WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(book)), 201


@app.route("/api/books/<int:book_id>", methods=["DELETE"])
def delete_book(book_id):
    db = get_db()
    book = db.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if not book:
        return jsonify({"error": "book not found"}), 404
    db.execute("DELETE FROM books WHERE id = ?", (book_id,))
    db.commit()
    return jsonify({"deleted": book_id})


# ---------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------

@app.route("/api/members", methods=["GET"])
def list_members():
    db = get_db()
    rows = db.execute("SELECT * FROM members ORDER BY name").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/members", methods=["POST"])
def add_member():
    payload = request.get_json(force=True) or {}
    name = (payload.get("name") or "").strip()
    email = (payload.get("email") or "").strip()
    if not name or not email:
        return jsonify({"error": "name and email are required"}), 400

    db = get_db()
    try:
        cur = db.execute("INSERT INTO members (name, email) VALUES (?, ?)", (name, email))
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": f"a member with email {email} already exists"}), 409

    member = db.execute("SELECT * FROM members WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(member)), 201


@app.route("/api/members/<int:member_id>", methods=["DELETE"])
def delete_member(member_id):
    """Delete a member only when they have no loan history (active or returned).

    BEGIN IMMEDIATE takes the write lock before any check so a loan cannot be
    inserted between the history check and the delete.
    """
    history_error = "member has loan history and cannot be deleted"

    def _member_has_loans(conn):
        # Any loan, active or returned.
        return conn.execute(
            "SELECT 1 FROM loans WHERE member_id = ? LIMIT 1", (member_id,)
        ).fetchone() is not None

    db = None
    try:
        db = get_db()
        db.execute("BEGIN IMMEDIATE")
        member = db.execute("SELECT id FROM members WHERE id = ?", (member_id,)).fetchone()
        if not member:
            db.rollback()
            return jsonify({"error": "member not found"}), 404
        if _member_has_loans(db):
            db.rollback()
            return jsonify({"error": history_error}), 409
        try:
            db.execute("DELETE FROM members WHERE id = ?", (member_id,))
        except sqlite3.IntegrityError:
            # Backstop: only a genuine loan conflict may be reported as 409.
            db.rollback()
            if _member_has_loans(db):
                return jsonify({"error": history_error}), 409
            raise
        db.commit()
        return jsonify({"deleted": member_id})
    except sqlite3.Error:
        app.logger.exception("member deletion failed with a database error")
        if db is not None:
            try:
                db.rollback()
            except sqlite3.Error:
                app.logger.exception("rollback after member deletion failure failed")
        return jsonify({"error": "member could not be deleted due to a database error"}), 500


# ---------------------------------------------------------------------
# Loans (circulation desk)
# ---------------------------------------------------------------------

@app.route("/api/loans", methods=["GET"])
def list_loans():
    """Returns active loans (not yet returned) joined with book/member info."""
    db = get_db()
    rows = db.execute("""
        SELECT loans.id, loans.book_id, loans.member_id, loans.issue_date,
               loans.due_date, loans.return_date,
               books.title AS book_title, members.name AS member_name
        FROM loans
        JOIN books ON loans.book_id = books.id
        JOIN members ON loans.member_id = members.id
        WHERE loans.return_date IS NULL
        ORDER BY loans.due_date
    """).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/loans", methods=["POST"])
def issue_loan():
    payload = request.get_json(force=True) or {}
    book_id = payload.get("book_id")
    member_id = payload.get("member_id")

    db = get_db()
    book = db.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    member = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()

    if not book:
        return jsonify({"error": "book not found"}), 404
    if not member:
        return jsonify({"error": "member not found"}), 404
    if book["copies_available"] <= 0:
        return jsonify({"error": f"no available copies of '{book['title']}'"}), 409

    issue_date = date.today()
    due_date = issue_date + timedelta(days=LOAN_DAYS)

    cur = db.execute(
        "INSERT INTO loans (book_id, member_id, issue_date, due_date) VALUES (?, ?, ?, ?)",
        (book_id, member_id, issue_date.isoformat(), due_date.isoformat()),
    )
    db.execute(
        "UPDATE books SET copies_available = copies_available - 1 WHERE id = ?",
        (book_id,),
    )
    db.commit()

    return jsonify({
        "id": cur.lastrowid,
        "book_id": book_id,
        "member_id": member_id,
        "book_title": book["title"],
        "member_name": member["name"],
        "issue_date": issue_date.isoformat(),
        "due_date": due_date.isoformat(),
        "return_date": None,
    }), 201


@app.route("/api/loans/<int:loan_id>/return", methods=["POST"])
def return_loan(loan_id):
    db = get_db()
    loan = db.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if not loan:
        return jsonify({"error": "loan not found"}), 404
    if loan["return_date"] is not None:
        return jsonify({"error": "this loan was already returned"}), 409

    return_date = date.today().isoformat()
    db.execute("UPDATE loans SET return_date = ? WHERE id = ?", (return_date, loan_id))
    db.execute(
        "UPDATE books SET copies_available = copies_available + 1 WHERE id = ?",
        (loan["book_id"],),
    )
    db.commit()

    book = db.execute("SELECT title FROM books WHERE id = ?", (loan["book_id"],)).fetchone()
    member = db.execute("SELECT name FROM members WHERE id = ?", (loan["member_id"],)).fetchone()

    return jsonify({
        "id": loan_id,
        "book_title": book["title"] if book else None,
        "member_name": member["name"] if member else None,
        "return_date": return_date,
    })


# ---------------------------------------------------------------------

@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=5000)
