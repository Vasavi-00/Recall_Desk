"""Database connection management, schema migrations, and transaction helpers."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger("database")


def utcnow_iso() -> str:
    """Return UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class DatabaseManager:
    """Unified relational DB manager for SQLite (local) and PostgreSQL (production)."""

    def __init__(self, settings: Settings | None = None):
        self._settings = settings or get_settings()
        self.database_url = self._settings.database_url
        self.is_postgres = self.database_url.startswith("postgresql://") or self.database_url.startswith("postgres://")
        self._lock = threading.RLock()
        self._pg_pool: Any = None
        if not self.is_postgres:
            self._sqlite_path = self._extract_sqlite_path(self.database_url)
            if self._sqlite_path != ":memory:":
                Path(self._sqlite_path).parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _extract_sqlite_path(url: str) -> str:
        if url == "sqlite:///:memory:":
            return ":memory:"
        if url.startswith("sqlite:///"):
            return url[len("sqlite:///"):]
        if url.startswith("sqlite://"):
            return url[len("sqlite://"):]
        return url

    def _adapt_sql(self, sql: str) -> str:
        if self.is_postgres:
            return sql.replace("?", "%s")
        return sql

    @contextmanager
    def connection(self) -> Iterator[Any]:
        if self.is_postgres:
            try:
                import psycopg  # type: ignore
                from psycopg.rows import dict_row  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "PostgreSQL DATABASE_URL configured, but psycopg is not installed. "
                    "Install psycopg[binary] or use SQLite for local development."
                ) from exc
            conn = psycopg.connect(self.database_url, row_factory=dict_row)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            with self._lock:
                conn = sqlite3.connect(self._sqlite_path, timeout=15.0, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute("PRAGMA journal_mode = WAL;")
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self.connection() as conn:
            conn.execute(self._adapt_sql(sql), params)

    def fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self.connection() as conn:
            cur = conn.execute(self._adapt_sql(sql), params)
            row = cur.fetchone()
            return dict(row) if row is not None else None

    def fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.connection() as conn:
            cur = conn.execute(self._adapt_sql(sql), params)
            rows = cur.fetchall()
            return [dict(r) for r in rows]

    def health_check(self) -> dict[str, Any]:
        try:
            row = self.fetch_one("SELECT 1 AS ok")
            return {
                "status": "healthy" if row and row.get("ok") == 1 else "degraded",
                "available": True,
                "backend": "postgresql" if self.is_postgres else "sqlite",
            }
        except Exception as exc:
            logger.error("Database health check failed", extra={"extra_fields": {"error": str(exc)}})
            return {
                "status": "unavailable",
                "available": False,
                "backend": "postgresql" if self.is_postgres else "sqlite",
                "detail": str(exc),
            }

    def run_migrations(self) -> None:
        """Apply idempotent versioned schema migrations."""
        from app.database.models import MIGRATIONS

        with self.connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                """
            )
            cur = conn.execute("SELECT version FROM schema_migrations")
            applied = {dict(r)["version"] for r in cur.fetchall()}

            for version, statements in MIGRATIONS:
                if version in applied:
                    continue
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    self._adapt_sql("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)"),
                    (version, utcnow_iso()),
                )
                logger.info("Applied database migration", extra={"extra_fields": {"version": version}})


_db_manager: DatabaseManager | None = None


def get_db() -> DatabaseManager:
    global _db_manager
    if _db_manager is None:
        _db_manager = DatabaseManager()
    return _db_manager


def set_db(db: DatabaseManager | None) -> None:
    """Override global DatabaseManager (used in tests)."""
    global _db_manager
    _db_manager = db
