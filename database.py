"""Database helper functions, dual-backend SQLite/PostgreSQL adapter, and schema setup."""

import os
import sqlite3
from datetime import date, datetime
from decimal import Decimal

from config import Config

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

DB_INTEGRITY_ERRORS = (
    (sqlite3.IntegrityError, psycopg.IntegrityError)
    if psycopg is not None
    else (sqlite3.IntegrityError,)
)


def is_postgres():
    """Return True when PostgreSQL (DATABASE_URL) is configured."""
    return bool((getattr(Config, "DATABASE_URL", "") or "").strip())


def _translate_sql_for_postgres(sql, escape_percent=True):
    """Convert unquoted SQLite '?' bind placeholders to PostgreSQL '%s'."""
    out = []
    in_single = False
    in_double = False
    i = 0
    length = len(sql)

    while i < length:
        ch = sql[i]
        if ch == "%" and escape_percent:
            out.append("%%")
        elif ch == "'" and not in_double:
            out.append(ch)
            if in_single and i + 1 < length and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            out.append(ch)
            if in_double and i + 1 < length and sql[i + 1] == '"':
                out.append('"')
                i += 2
                continue
            in_double = not in_double
        elif ch == "?" and not in_single and not in_double:
            out.append("%s")
        else:
            out.append(ch)
        i += 1

    return "".join(out)


def _normalize_value(value):
    """Normalize PostgreSQL driver values (datetime/Decimal) to match SQLite expectations."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return value


def _normalize_row(row):
    """Convert mapping row values cleanly, returning None if row is None."""
    if row is None:
        return None
    return {key: _normalize_value(val) for key, val in row.items()}


class _PostgresCursorWrapper:
    """Wrap a psycopg cursor so fetched rows normalize datetime and Decimal types."""

    def __init__(self, cursor):
        self._cursor = cursor

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        return _normalize_row(self._cursor.fetchone())

    def fetchall(self):
        return [_normalize_row(row) for row in self._cursor.fetchall()]

    def fetchmany(self, size=None):
        rows = self._cursor.fetchmany(size) if size is not None else self._cursor.fetchmany()
        return [_normalize_row(row) for row in rows]

    def close(self):
        self._cursor.close()

    def __iter__(self):
        for row in self._cursor:
            yield _normalize_row(row)


class PostgresConnectionWrapper:
    """SQLite-compatible connection wrapper around psycopg 3."""

    backend = "postgresql"

    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql, params=None):
        has_params = params is not None
        pg_sql = _translate_sql_for_postgres(sql, escape_percent=has_params)
        if params is None:
            cur = self._conn.execute(pg_sql)
        else:
            cur = self._conn.execute(pg_sql, tuple(params))
        return _PostgresCursorWrapper(cur)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def get_db_connection():
    """Open and return a database connection (PostgreSQL when DATABASE_URL is set, else SQLite)."""
    if is_postgres():
        if psycopg is None:
            raise RuntimeError(
                "DATABASE_URL is configured, but 'psycopg' is not installed. "
                "Install dependencies from requirements.txt."
            )
        raw_conn = psycopg.connect(
            Config.DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=10,
        )
        return PostgresConnectionWrapper(raw_conn)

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


def insert_and_get_id(db, sql, params):
    """Execute an INSERT statement and return the generated integer primary key."""
    if getattr(db, "backend", "sqlite") == "postgresql":
        clean_sql = sql.strip().rstrip(";")
        if "returning id" not in clean_sql.lower():
            clean_sql = f"{clean_sql} RETURNING id"
        row = db.execute(clean_sql, params).fetchone()
        return row["id"] if row else None

    cursor = db.execute(sql, params)
    return cursor.lastrowid


def begin_group_write_lock(db, group_id):
    """Acquire an atomic write lock on the target group for settlement consistency."""
    if getattr(db, "backend", "sqlite") == "postgresql":
        db.execute("SELECT id FROM groups WHERE id = ? FOR UPDATE", (group_id,)).fetchone()
    else:
        db.execute("BEGIN IMMEDIATE")


def init_db():
    """Create database tables and run idempotent migrations on startup."""
    conn = get_db_connection()
    try:
        if getattr(conn, "backend", "sqlite") == "postgresql":
            _init_postgres_schema(conn)
        else:
            _init_sqlite_schema(conn)
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


def _init_postgres_schema(conn):
    """Create PostgreSQL tables, indexes, and idempotent user columns."""
    ddl_statements = [
        """
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '',
            bio TEXT NOT NULL DEFAULT '',
            last_login_at TIMESTAMP,
            updated_at TIMESTAMP,
            session_version INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS groups (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS group_members (
            id SERIAL PRIMARY KEY,
            group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL DEFAULT 'member',
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (group_id, user_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS expenses (
            id SERIAL PRIMARY KEY,
            group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
            paid_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
            expense_date TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Other',
            split_type TEXT NOT NULL CHECK (split_type IN ('equal', 'custom')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS expense_splits (
            id SERIAL PRIMARY KEY,
            expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            share_cents BIGINT NOT NULL CHECK (share_cents >= 0),
            UNIQUE (expense_id, user_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS settlements (
            id SERIAL PRIMARY KEY,
            group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
            payer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            receiver_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
            settlement_date TEXT NOT NULL,
            payment_method TEXT NOT NULL DEFAULT 'Cash',
            note TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'paid' CHECK (status IN ('pending', 'paid')),
            idempotency_key TEXT UNIQUE,
            paid_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            CHECK (payer_id != receiver_id)
        )
        """,
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS bio TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 1",
    ]
    for stmt in ddl_statements:
        conn.execute(stmt)
    conn.commit()

    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (LOWER(email))"
        )
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.rollback()


def _init_sqlite_schema(conn):
    """Create SQLite tables and run safe non-destructive column migrations."""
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


def ensure_user_columns(conn):
    """Safely add Milestone 7 profile and session columns to existing SQLite databases."""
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
        conn.rollback()
