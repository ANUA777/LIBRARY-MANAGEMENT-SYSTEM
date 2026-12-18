# The Stacks — Baseline High-Level Design

**Basis:** inspection of the repository files present when this document was prepared. This is a baseline description, not a proposed implementation.

## 1. Application overview and business capabilities

The Stacks is a small library management application for catalog and circulation workflows. The browser UI supports:

- Browsing and searching books by title or author.
- Adding books and registering members.
- Issuing an available book to a member and recording its due date.
- Returning an active loan.
- Viewing active loans and identifying overdue items.
- Removing books and members.

The backend assigns a 14-day loan period. The loan table retains returned loans, but the current loan-list endpoint only exposes active loans.

## 2. Current technology stack

| Area | Technology observed |
|---|---|
| Backend | Python, Flask (`Flask>=3.0`), Python standard-library `sqlite3` |
| Database | SQLite, stored in `library.db` |
| Frontend | Static HTML, CSS, and vanilla JavaScript; browser `fetch()` for API calls |
| Development serving | Flask development server and Python's built-in `http.server` |
| Frontend assets | Google Fonts are loaded from Google Fonts; no frontend package manifest or build step is present |

The repository does not specify a Python version. The database path is relative to the backend process's working directory; the README runs the backend from `backend/`.

## 3. System architecture

```mermaid
flowchart LR
    Browser["Browser<br/>HTML / CSS / JavaScript"]
    Static["Static file server<br/>python -m http.server :8000"]
    API["Flask REST API<br/>:5000"]
    DB[("SQLite<br/>library.db")]

    Browser -->|"loads UI"| Static
    Browser -->|"HTTP / JSON fetch"| API
    API -->|"sqlite3 queries"| DB
```

The frontend and API are separate local processes during the documented development workflow. The frontend's `API_BASE` is hardcoded to `http://localhost:5000/api`; the backend manually adds permissive CORS response headers for browser access from another origin.

## 4. Frontend, backend, and database

### Frontend

`frontend/index.html` defines Catalog, Members, and Circulation Desk panels. `frontend/script.js` handles tab selection, form submissions, catalog search, rendering, API calls, and toast notifications. User-visible record text is escaped before it is inserted into HTML. `frontend/style.css` provides the responsive visual styling.

### Backend

`backend/app.py` contains the Flask application, route handlers, SQLite connection helpers, schema initialization, sample-data seeding, and CORS handling. Database connections are stored in Flask's request context and closed during teardown. SQLite foreign-key enforcement is enabled on request connections.

### Database schema and relationships

The schema is created in `init_db()` using `CREATE TABLE IF NOT EXISTS`.

| Table | Columns and constraints |
|---|---|
| `books` | `id` integer primary key; `title` and `author` required text; `copies_total` and `copies_available` required integers, each defaulting to 1 |
| `members` | `id` integer primary key; `name` required text; `email` required text with a unique constraint |
| `loans` | `id` integer primary key; required `book_id`, `member_id`, `issue_date`, and `due_date`; nullable `return_date`; foreign keys reference `books.id` and `members.id` |

Relationships are one-to-many from books to loans and members to loans. No explicit `ON DELETE` action is declared for either foreign key. There are no explicit secondary indexes or migration scripts in the repository. When the books table is empty, startup initialization seeds three sample books and one sample member.

## 5. API endpoints

All application endpoints are under `/api`. Successful responses are JSON except the CORS preflight response.

| Method | Endpoint | Observed behavior |
|---|---|---|
| `GET` | `/api/books?q=<term>` | Lists books, optionally filtering title or author |
| `POST` | `/api/books` | Adds a book from `title`, `author`, and optional `copies` |
| `DELETE` | `/api/books/<id>` | Deletes a book by ID |
| `GET` | `/api/members` | Lists members |
| `POST` | `/api/members` | Registers a member from `name` and `email` |
| `DELETE` | `/api/members/<id>` | Deletes a member by ID |
| `GET` | `/api/loans` | Lists loans whose `return_date` is null, joined with book and member display data |
| `POST` | `/api/loans` | Issues a book using `book_id` and `member_id`, sets issue/due dates, and decrements available copies |
| `POST` | `/api/loans/<id>/return` | Marks an active loan returned and increments available copies |
| `GET` | `/api/health` | Returns `{"status":"ok"}` |
| `OPTIONS` | `/api/<path>` | Returns an empty `204` response for CORS preflight |

Route-level errors include not-found responses for missing records, validation errors for missing required book/member fields, and conflict responses for duplicate member email, unavailable copies, or a repeated return.

## 6. Application startup

From the repository root, use separate terminals:

```bash
cd backend
pip install -r requirements.txt
python app.py
```

```bash
cd frontend
python -m http.server 8000
```

Open `http://localhost:8000`. The README notes that the backend should remain running on port 5000. The backend initializes the schema and sample data when run as a script.

## 7. Testing and CI/CD

No test files, test-runner configuration, CI workflow, or deployment pipeline are present in the inspected repository files. The README documents manual local startup but no automated verification or release process. The only backend dependency manifest is `backend/requirements.txt`.

## 8. Technical debt, known defects, and risks

- **Member deletion with loan history is not handled explicitly.** The delete route issues a direct `DELETE` without checking loans or catching `sqlite3.IntegrityError`. Since request connections enable foreign keys and the loan foreign key has no cascade, deleting a referenced member can fail at the database layer instead of returning a deliberate validation response.
- **Book deletion has the same referential-integrity exposure** when loan rows reference the book.
- The API exposes only active loans; there is no endpoint or UI for searching or reviewing loan history, despite returned records remaining in SQLite.
- `copies` input is coerced to an integer and defaults to 1 on conversion errors, rather than returning a validation error.
- The schema is initialized in application code without versioned migrations. There is no documented backup or restore process.
- There is no API pagination or filtering for members and loans.
- The app runs with Flask debug mode enabled and uses the development server when started as documented.

## 9. Security and architectural limitations

- No authentication or authorization mechanism is present; routes do not establish user identity or role permissions.
- CORS allows any origin (`*`). This is permissive and should not be assumed appropriate for a production deployment.
- The UI targets plain HTTP on localhost, and the repository contains no HTTPS termination or production deployment configuration.
- Debug mode and the Flask development server are development-only choices, not a production serving configuration.
- SQLite is a single local database file. The repository does not describe multi-instance deployment, backup, access control, or operational monitoring.
- Positive implementation observations: SQL values are passed as bound parameters in the inspected queries, and frontend display text is escaped before HTML rendering. These do not replace authentication, authorization, transport security, or production hardening.

## 10. Repository evidence

This document is based on `README.md`, `backend/app.py`, `backend/requirements.txt`, and the three files under `frontend/`. The tracked repository contains no other application, test, or CI/CD files.
