"""Application configuration settings for SplitWise AI."""

import os
import secrets
from datetime import timedelta

# Base directory of the project (where config.py lives)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def load_env_file(env_path=None):
    """Load key=value pairs from a local .env file if it exists.

    Existing OS environment variables always take precedence.
    """
    target = env_path or os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(target):
        return

    with open(target, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


load_env_file()


def _resolve_secret_key():
    """Return configured SECRET_KEY or generate a strong random ephemeral key."""
    candidate = os.environ.get("SECRET_KEY", "").strip()
    weak_defaults = {
        "",
        "dev-secret-key-change-in-production",
        "replace-with-a-random-secret-key",
        "changeme",
    }
    if candidate.lower() in weak_defaults or len(candidate) < 16:
        return secrets.token_hex(32)
    return candidate


def _resolve_database_url():
    """Return normalized PostgreSQL DATABASE_URL when set, otherwise empty string."""
    raw = os.environ.get("DATABASE_URL", "").strip()
    if raw.startswith("postgres://"):
        return "postgresql://" + raw[len("postgres://") :]
    return raw


def _resolve_storage_paths():
    """Return (instance_dir, database_path), honoring optional env overrides."""
    default_instance = os.path.join(BASE_DIR, "instance")
    env_db_path = os.environ.get("DATABASE_PATH", "").strip()
    env_instance_dir = os.environ.get("INSTANCE_DIR", "").strip()

    if env_db_path:
        db_path = os.path.abspath(env_db_path)
        inst_dir = (
            os.path.abspath(env_instance_dir)
            if env_instance_dir
            else os.path.dirname(db_path)
        )
        return inst_dir, db_path

    inst_dir = (
        os.path.abspath(env_instance_dir)
        if env_instance_dir
        else default_instance
    )
    return inst_dir, os.path.join(inst_dir, "splitwise.db")


class Config:
    """Default configuration for development and production."""

    # Used by Flask to secure sessions and cookies (never ships a static fallback key)
    SECRET_KEY = _resolve_secret_key()

    # Secure cookie defaults for user sessions
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Optional PostgreSQL connection URL (e.g. Render Managed PostgreSQL)
    DATABASE_URL = _resolve_database_url()

    # Location of the SQLite database file (override via INSTANCE_DIR / DATABASE_PATH in production)
    INSTANCE_DIR, DATABASE_PATH = _resolve_storage_paths()

    # Auto-reload templates cleanly while keeping interactive debugger off unless explicitly enabled
    TEMPLATES_AUTO_RELOAD = True
    DEBUG = os.environ.get("FLASK_DEBUG", "").strip().lower() in ("1", "true", "yes")
