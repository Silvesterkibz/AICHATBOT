"""
database.py - the SQLite database: how to connect, and which tables exist.

SQLite keeps the whole database in ONE file (data/iim_chatbot.db).
Python already includes the `sqlite3` library, so nothing extra to install.

You can run this file on its own to create the tables and list them:
    python -m app.database
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from app.config import DATA_DIR, DATABASE_PATH


def now() -> str:
    """The current time in UTC as text, e.g. '2026-11-23T09:40:00+00:00'.
    We store all times in UTC so they are the same for everyone."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_connection():
    """Open the database, and close it again when we are done.

    Use it like this:
        with get_connection() as connection:
            connection.execute("...")

    When the `with` block finishes normally, the changes are saved (commit).
    If an error happens inside it, the changes are cancelled (rollback),
    so the database is never left half-updated. Either way it is closed.
    """
    connection = sqlite3.connect(DATABASE_PATH)
    # Lets us read columns by name: row["email"] instead of row[2].
    connection.row_factory = sqlite3.Row
    # SQLite only checks links between tables (FOREIGN KEY) when this is on.
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


# The tables. "IF NOT EXISTS" means running this again is safe:
# existing tables (and their data) are left alone.
TABLES = """
-- Staff who can sign in: admins and support staff. Visitors have no account.
CREATE TABLE IF NOT EXISTS users (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    name                  TEXT NOT NULL,
    email                 TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- NOCASE: Bob@x.com = bob@x.com
    password_hash         TEXT NOT NULL,                        -- never the real password
    role                  TEXT NOT NULL CHECK (role IN ('admin', 'support')),
    is_active             INTEGER NOT NULL DEFAULT 1,           -- 1 = can sign in, 0 = disabled
    must_change_password  INTEGER NOT NULL DEFAULT 0,           -- 1 = after an admin reset
    created_at            TEXT NOT NULL
);

-- One row per signed-in browser. We store a HASH of the cookie token, not the token.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash    TEXT PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,    -- for the 15-minute inactivity timeout
    expires_at    TEXT NOT NULL     -- for the 8-hour maximum
);

-- Every login attempt, so we can pause logins after too many wrong passwords.
CREATE TABLE IF NOT EXISTS login_attempts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL COLLATE NOCASE,
    succeeded     INTEGER NOT NULL,     -- 1 = correct password, 0 = wrong
    attempted_at  TEXT NOT NULL
);

-- Requests from visitors ("tickets").
CREATE TABLE IF NOT EXISTS tickets (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    reference        TEXT NOT NULL UNIQUE,     -- short code shown to the visitor, e.g. 'IIM-7K3Q9A'
    customer_name    TEXT NOT NULL,
    customer_email   TEXT NOT NULL,
    customer_phone   TEXT,
    message          TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'Open'
                         CHECK (status IN ('Open', 'In progress', 'Resolved')),
    priority         TEXT NOT NULL DEFAULT 'Normal'
                         CHECK (priority IN ('Low', 'Normal', 'High')),
    assigned_to      INTEGER REFERENCES users(id),   -- empty (NULL) = unassigned
    chat_transcript  TEXT,                           -- the chat before the request (JSON text)
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

-- Who changed what on a ticket, and when (the ticket's history).
CREATE TABLE IF NOT EXISTS ticket_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id),   -- empty (NULL) = done by a visitor
    action      TEXT NOT NULL,                   -- e.g. 'created', 'assigned', 'status changed', 'note'
    details     TEXT,                            -- e.g. 'Open -> Resolved' or the note text
    created_at  TEXT NOT NULL
);

-- Every chatbot question, so admins can see what it could NOT answer.
CREATE TABLE IF NOT EXISTS chat_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    question     TEXT NOT NULL,
    answer       TEXT,
    answered     INTEGER NOT NULL,   -- 1 = answered from knowledge, 0 = handed to a person
    sources      TEXT,               -- which knowledge chunks were used (JSON text)
    created_at   TEXT NOT NULL,
    handled      INTEGER NOT NULL DEFAULT 0   -- 1 = an admin has dealt with this unanswered question
);

-- Counters that limit how often visitors can use the public form and chatbot.
-- `key` says what is counted, e.g. 'ticket-ip:<hashed IP>' or 'ticket-email:<hashed email>'.
CREATE TABLE IF NOT EXISTS rate_limits (
    key         TEXT PRIMARY KEY,
    count       INTEGER NOT NULL,
    expires_at  TEXT NOT NULL      -- when the counter starts again from 0
);

-- The chatbot's approved knowledge: one row per topic. Admins add and edit these
-- on the dashboard's Chatbot page; the search index (Chroma) is rebuilt from them.
CREATE TABLE IF NOT EXISTS knowledge_topics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT NOT NULL UNIQUE,       -- short name used in chunk ids, e.g. 'student-membership'
    title       TEXT NOT NULL,              -- e.g. 'Student membership'
    source      TEXT,                       -- where the approved text comes from
    questions   TEXT NOT NULL DEFAULT '',   -- questions visitors ask, one per line (helps matching)
    body        TEXT NOT NULL,              -- the approved answer text
    is_active   INTEGER NOT NULL DEFAULT 1, -- 0 = disabled: kept, but the chatbot does not use it
    chunks      INTEGER NOT NULL DEFAULT 0, -- how many pieces it was split into at the last rebuild
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    updated_by  INTEGER REFERENCES users(id)   -- empty (NULL) = imported from a knowledge file
);

-- Indexes make common searches fast (like an index at the back of a book).
CREATE INDEX IF NOT EXISTS idx_tickets_assigned ON tickets(assigned_to, status);
CREATE INDEX IF NOT EXISTS idx_history_ticket  ON ticket_history(ticket_id);
CREATE INDEX IF NOT EXISTS idx_attempts_email  ON login_attempts(email, attempted_at);

-- Security log: sign-ins, refused requests and admin actions (see audit.py).
-- Never holds passwords or session tokens; IP addresses are hashed.
CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    user_id     INTEGER REFERENCES users(id),   -- who (empty if not signed in)
    action      TEXT NOT NULL,                  -- e.g. 'login.failed', 'staff.disabled'
    outcome     TEXT NOT NULL DEFAULT 'ok',     -- 'ok', 'failed' or 'refused'
    details     TEXT,                           -- short description
    ip_hash     TEXT                            -- hashed IP address
);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_sessions_user   ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_tickets_email   ON tickets(customer_email);
"""


def add_history(connection, ticket_id: int, user_id: int | None, action: str, details: str) -> None:
    """Add one line to a ticket's history (shown in the ticket pop-up).

    user_id is empty (None) when the system or a website visitor did it, not a staff member.
    Every part of the app uses this one function, so history lines always look the same.
    """
    connection.execute(
        "INSERT INTO ticket_history (ticket_id, user_id, action, details, created_at) VALUES (?, ?, ?, ?, ?)",
        (ticket_id, user_id, action, details, now()),
    )


def _add_column_if_missing(connection, table: str, column: str, definition: str) -> None:
    """Add a new column to an existing table (for databases made by an older version)."""
    existing = [row["name"] for row in connection.execute(f"PRAGMA table_info({table})")]
    if column not in existing:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_tables() -> None:
    """Create the data folder and all tables (safe to run many times)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection() as connection:
        connection.executescript(TABLES)
        # Added later: lets admins mark unanswered questions as dealt with.
        _add_column_if_missing(connection, "chat_logs", "handled", "INTEGER NOT NULL DEFAULT 0")
        _add_column_if_missing(connection, "knowledge_topics", "questions", "TEXT NOT NULL DEFAULT ''")
        # Removed later: the activity log feature (and all its saved entries).
        connection.execute("DROP TABLE IF EXISTS activity_log")
        # Replaced later by knowledge_topics (knowledge now lives in the database).
        connection.execute("DROP TABLE IF EXISTS knowledge_sources")


# This part only runs when you type:  python -m app.database
if __name__ == "__main__":
    create_tables()
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    print(f"Database file: {DATABASE_PATH}")
    print("Tables:", ", ".join(row["name"] for row in rows))
