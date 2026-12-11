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

    # Location of the SQLite database file inside the 'instance' folder
    INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
    DATABASE_PATH = os.path.join(INSTANCE_DIR, "splitwise.db")

    # Auto-reload templates cleanly while keeping interactive debugger off unless explicitly enabled
    TEMPLATES_AUTO_RELOAD = True
    DEBUG = os.environ.get("FLASK_DEBUG", "").strip().lower() in ("1", "true", "yes")
