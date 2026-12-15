"""Wasmer Edge environment normalization.

Wasmer Edge injects managed PostgreSQL credentials as DB_HOST, DB_PORT,
DB_NAME, DB_USERNAME and DB_PASSWORD. The rest of this codebase expects a
SQLAlchemy ``DATABASE_URL``, so this module builds one when an explicit
DATABASE_URL was not supplied.

Import this module *before* ``firestore_db`` / ``config`` / ``api.admin_api``.
"""

import os
from urllib.parse import quote_plus


def database_url_from_wasmer_env() -> str:
    """Return a SQLAlchemy URL from Wasmer's DB_* variables, or '' if absent."""
    explicit = os.getenv("DATABASE_URL", "").strip()
    if explicit:
        return explicit

    host = os.getenv("DB_HOST", "").strip()
    if not host:
        return ""

    user = quote_plus(os.getenv("DB_USERNAME", "").strip())
    password = quote_plus(os.getenv("DB_PASSWORD", "").strip())
    name = quote_plus(os.getenv("DB_NAME", "").strip())
    port = os.getenv("DB_PORT", "5432").strip() or "5432"

    # pg8000 is pure Python, which is the safest choice inside WASIX.
    driver = os.getenv("WASMER_PG_DRIVER", "pg8000").strip() or "pg8000"
    return f"postgresql+{driver}://{user}:{password}@{host}:{port}/{name}"


def configure() -> None:
    """Populate DATABASE_URL and apply safe stateless defaults for Wasmer Edge."""
    url = database_url_from_wasmer_env()
    if not url:
        return
    os.environ["DATABASE_URL"] = url

    # Local development and the test-suite deliberately use SQLite. Applying the
    # managed-database defaults to a sqlite URL makes firestore_db reject it and
    # forces the game engine off in local runs, so only managed URLs opt in.
    if url.startswith("sqlite"):
        return

    # Never fall back to SQLite when running on a managed database.
    os.environ.setdefault("RENDER_API_ONLY", "true")

    # The in-memory game loop/task map is per-instance. On stateless Edge
    # instances it must be driven by an external worker, not the gateway.
    os.environ.setdefault("GAME_ENGINE_ENABLED", "false")


configure()
