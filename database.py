"""SQLite database helper functions and schema setup for SplitWise AI."""

import os
import sqlite3
from config import Config


def get_db_connection():
    """Open and return a connection to the SQLite database."""
    db_dir = os.path.dirname(os.path.abspath(Config.DATABASE_PATH))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    if Config.INSTANCE_DIR:
        os.makedirs(Config.INSTANCE_DIR, exist_ok=True)

    conn = sqlite3.connect(Config.DATABASE_PATH, timeout=15.0)
    # Return rows that behave like dictionaries (access columns by name)
    conn.row_factory = sqlite3.Row
    # Enforce foreign keys and allow brief busy wait under concurrent requests
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db():
    """Create database tables if they do not already exist."""
    conn = get_db_connection()
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                bio TEXT NOT NULL DEFAULT '',
                last_login_at TIMESTAMP,
                updated_at TIMESTAMP,
                session_version INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_by INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS group_members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'member',
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                UNIQUE (group_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                paid_by INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                title TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                expense_date TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Other',
                split_type TEXT NOT NULL CHECK (split_type IN ('equal', 'custom')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE,
                FOREIGN KEY (paid_by) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS expense_splits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                expense_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                share_cents INTEGER NOT NULL CHECK (share_cents >= 0),
                FOREIGN KEY (expense_id) REFERENCES expenses(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                UNIQUE (expense_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                payer_id INTEGER NOT NULL,
                receiver_id INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                settlement_date TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'Cash',
                note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'paid' CHECK (status IN ('pending', 'paid')),
                idempotency_key TEXT UNIQUE,
                paid_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE,
                FOREIGN KEY (payer_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (receiver_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE,
                CHECK (payer_id != receiver_id)
            );
            """
        )
        ensure_user_columns(conn)
        conn.commit()
    finally:
        conn.close()


def ensure_user_columns(conn):
    """Safely add Milestone 7 profile and session columns to existing databases."""
    existing = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    migrations = [
        ("phone", "ALTER TABLE users ADD COLUMN phone TEXT NOT NULL DEFAULT ''"),
        ("bio", "ALTER TABLE users ADD COLUMN bio TEXT NOT NULL DEFAULT ''"),
        ("last_login_at", "ALTER TABLE users ADD COLUMN last_login_at TIMESTAMP"),
        ("updated_at", "ALTER TABLE users ADD COLUMN updated_at TIMESTAMP"),
        ("session_version", "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1"),
    ]
    for col_name, ddl in migrations:
        if col_name not in existing:
            conn.execute(ddl)

    # Enforce case-insensitive email uniqueness safely if existing rows allow it
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (LOWER(email))"
        )
    except sqlite3.IntegrityError:
        pass
