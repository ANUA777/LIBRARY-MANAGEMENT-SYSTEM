# The Stacks — Library Management System

A full client-server rebuild of the library app: a **Flask + SQLite REST API**
backend, and a plain **HTML/CSS/JS** frontend that talks to it over `fetch()`.

```
stacks-app/
├── backend/
│   ├── app.py            Flask API + SQLite schema
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── style.css
│   └── script.js
└── README.md
```

## 1. Run the backend

```bash
cd backend
pip install -r requirements.txt
python app.py
```

This starts the API at **http://localhost:5000**. A `library.db` SQLite file
is created automatically on first run, pre-seeded with a few sample books
and one member.

## 2. Run the frontend

The frontend is static files — no build step. Easiest way to serve it:

```bash
cd frontend
python -m http.server 8000
```

Then open **http://localhost:8000** in your browser.

(You can also just double-click `index.html` to open it directly, but
serving it over `http://` avoids some browsers' restrictions on local
`fetch()` requests.)

> Keep the backend (`app.py`) running in a separate terminal while you use
> the frontend — the page calls `http://localhost:5000/api/...` for
> everything.

## API reference

| Method | Endpoint                    | Description                        |
|--------|------------------------------|-------------------------------------|
| GET    | `/api/books?q=`             | List books (optional search)        |
| POST   | `/api/books`                 | Add a book `{title, author, copies}`|
| DELETE | `/api/books/<id>`            | Remove a book                       |
| GET    | `/api/members`               | List members                        |
| POST   | `/api/members`               | Register a member `{name, email}`   |
| DELETE | `/api/members/<id>`          | Remove a member                     |
| GET    | `/api/loans`                 | List active (unreturned) loans      |
| POST   | `/api/loans`                 | Issue a book `{book_id, member_id}` |
| POST   | `/api/loans/<id>/return`     | Mark a loan returned                |
| GET    | `/api/health`                | Health check                        |

## Notes

- Loans are issued with a 14-day due date automatically.
- CORS is handled manually in `app.py` (no `flask-cors` dependency needed),
  so the frontend can run on a different port than the API.
- If you deploy the backend somewhere other than `localhost:5000`, update
  `API_BASE` at the top of `frontend/script.js`.
