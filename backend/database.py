
"""PostgreSQL connection and transaction helpers."""

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

from backend.config import load_settings


_settings = None


def get_settings():
    global _settings

    if _settings is None:
        _settings = load_settings()

    return _settings


@contextmanager
def get_db() -> Iterator[psycopg.Connection]:
    """Open one connection; commit on success and rollback on exception."""

    settings = get_settings()

    conn = psycopg.connect(
        settings.database_url,
        sslmode="require",
        row_factory=dict_row,
        connect_timeout=10,
    )

    try:
        with conn:
            yield conn
    finally:
        conn.close()


def check_database() -> dict:
    """Return a minimal database connectivity result."""

    with get_db() as conn:
        row = conn.execute(
            "SELECT current_database() AS database_name"
        ).fetchone()

        return {
            "connected": True,
            "database": row["database_name"],
        }
