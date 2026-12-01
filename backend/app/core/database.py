"""
GigWala Database Abstraction & Migration Layer
Supports:
1. YugabyteDB YSQL (PostgreSQL-compatible distributed SQL via psycopg2 ThreadedConnectionPool)
2. SQLite (explicitly labelled local development/testing mode ONLY)

Never silently falls back to SQLite when DB_BACKEND=yugabyte.
"""

import os
import sys
import json
import time
import uuid
import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import DB_BACKEND, YB_CONFIG

logger = logging.getLogger("gigwala.database")

MIGRATIONS_DIR = BACKEND_DIR / "migrations"
DB_PATH = os.environ.get("SQLITE_DB_PATH") or str(BACKEND_DIR / "gigwala.db")
if not os.path.isabs(DB_PATH):
    DB_PATH = str(BACKEND_DIR / DB_PATH)

JSON_FIELDS = {
    "platforms",
    "flags",
    "reason_codes",
    "repayment_recommendation",
    "reconciliation_details",
    "details",
    "raw_payload_json",
    "provenance_json",
}

_yb_pool = None


class DatabaseUnavailableError(RuntimeError):
    """Raised when configured YugabyteDB cannot be reached."""


def get_db_backend() -> str:
    return os.environ.get("DB_BACKEND", DB_BACKEND).strip().lower()


def _get_yb_pool():
    global _yb_pool
    if _yb_pool is not None:
        return _yb_pool
    try:
        import psycopg2  # noqa: F401
        from psycopg2.pool import ThreadedConnectionPool
    except ImportError as exc:
        raise DatabaseUnavailableError(
            "psycopg2-binary is required for DB_BACKEND=yugabyte"
        ) from exc

    host = os.environ.get("YB_HOST", YB_CONFIG["host"])
    port = int(os.environ.get("YB_PORT", str(YB_CONFIG["port"])))
    try:
        _yb_pool = ThreadedConnectionPool(
            minconn=YB_CONFIG["minconn"],
            maxconn=YB_CONFIG["maxconn"],
            host=host,
            port=port,
            user=os.environ.get("YB_USER", YB_CONFIG["user"]),
            password=os.environ.get("YB_PASSWORD", YB_CONFIG["password"]),
            dbname=os.environ.get("YB_DATABASE", YB_CONFIG["database"]),
            sslmode=os.environ.get("YB_SSLMODE", YB_CONFIG["sslmode"]),
            connect_timeout=5,
        )
        return _yb_pool
    except Exception as exc:
        raise DatabaseUnavailableError(
            f"Failed to connect to YugabyteDB at {host}:{port}: {exc}"
        ) from exc


def reset_yb_pool() -> None:
    global _yb_pool
    if _yb_pool is not None:
        try:
            _yb_pool.closeall()
        except Exception:
            pass
        _yb_pool = None


def _convert_qmark_to_pyformat(sql: str) -> str:
    """Convert SQLite `?` positional placeholders to PostgreSQL `%s` safely outside single-quoted literals."""
    out: List[str] = []
    in_single_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single_quote = not in_single_quote
        elif ch == "?" and not in_single_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class _CursorWrapper:
    """Normalizes sqlite3.Cursor and psycopg2 cursor interfaces."""

    def __init__(self, raw_cursor, backend: str):
        self._cur = raw_cursor
        self._backend = backend

    def execute(self, sql: str, params: Tuple = ()):
        if self._backend == "yugabyte":
            sql = _convert_qmark_to_pyformat(sql)
        return self._cur.execute(sql, params)

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        if self._backend == "yugabyte":
            cols = [desc[0] for desc in self._cur.description]
            return dict(zip(cols, row))
        return row

    def fetchall(self):
        rows = self._cur.fetchall()
        if self._backend == "yugabyte":
            cols = [desc[0] for desc in self._cur.description]
            return [dict(zip(cols, r)) for r in rows]
        return rows

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount


class _ConnectionWrapper:
    """Unified DB connection wrapper with transaction management and pool return."""

    def __init__(self, raw_conn, backend: str, pool=None):
        self._conn = raw_conn
        self._backend = backend
        self._pool = pool
        self._closed = False

    def cursor(self) -> _CursorWrapper:
        return _CursorWrapper(self._conn.cursor(), self._backend)

    def execute(self, sql: str, params: Tuple = ()):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._pool is not None:
            self._pool.putconn(self._conn)
        else:
            self._conn.close()


def get_db_connection() -> _ConnectionWrapper:
    backend = get_db_backend()
    if backend == "yugabyte":
        pool = _get_yb_pool()
        conn = pool.getconn()
        return _ConnectionWrapper(conn, "yugabyte", pool=pool)
    if backend == "sqlite":
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return _ConnectionWrapper(conn, "sqlite")
    raise RuntimeError(f"Unsupported DB_BACKEND: {backend}")


@contextmanager
def transaction():
    """ACID transaction context manager with automatic commit/rollback."""
    conn = get_db_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


def _split_sql_statements(script: str) -> List[str]:
    """Split a SQL migration script into individual statements."""
    statements: List[str] = []
    buf: List[str] = []
    in_sq = False
    for line in script.splitlines():
        stripped = line.strip()
        if not in_sq and (not stripped or stripped.startswith("--")):
            continue
        for ch in line:
            if ch == "'":
                in_sq = not in_sq
            buf.append(ch)
            if ch == ";" and not in_sq:
                stmt = "".join(buf).strip().rstrip(";").strip()
                if stmt:
                    statements.append(stmt)
                buf = []
        buf.append("\n")
    tail = "".join(buf).strip().rstrip(";").strip()
    if tail:
        statements.append(tail)
    return statements


def _ensure_extra_columns(conn: _ConnectionWrapper) -> None:
    """Safely add newly introduced columns on pre-existing databases."""
    backend = get_db_backend()
    alterations = [
        ("worker_profiles", "consent_version", "TEXT DEFAULT 'DPDP-2023-v1'"),
        ("uploaded_documents", "reconciliation_status", "TEXT DEFAULT 'pending'"),
        ("uploaded_documents", "duplicate_count", "INTEGER DEFAULT 0"),
        ("uploaded_documents", "unmatched_count", "INTEGER DEFAULT 0"),
        ("uploaded_documents", "conflicting_count", "INTEGER DEFAULT 0"),
        ("uploaded_documents", "keydb_transient_key", "TEXT"),
        ("drunix_ledger", "network_mode", "TEXT DEFAULT 'SIMULATION'"),
        ("drunix_ledger", "gateway_endpoint", "TEXT"),
        ("drunix_ledger", "error_message", "TEXT"),
        ("drunix_ledger", "fabric_tx_id", "TEXT"),
        ("drunix_ledger", "fabric_block_number", "INTEGER"),
        ("drunix_ledger", "local_audit_digest", "TEXT"),
        ("drunix_ledger", "pdc_evidence_hash", "TEXT"),
    ]
    cur = conn.cursor()
    for table, col, col_def in alterations:
        if backend == "sqlite":
            cur.execute(f"PRAGMA table_info({table})")
            cols = {dict(r)["name"] for r in cur.fetchall()}
            if col not in cols:
                cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")
        else:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {col_def}")


def run_migrations() -> List[str]:
    """Run pending SQL migrations in backend/migrations/."""
    backend = get_db_backend()
    applied_now: List[str] = []

    with transaction() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        cur.execute("SELECT version FROM schema_migrations")
        existing = {dict(r)["version"] if backend == "sqlite" else r["version"] for r in cur.fetchall()}

        migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        for mf in migration_files:
            version = mf.name
            if version in existing:
                continue
            sql_text = mf.read_text(encoding="utf-8")
            for stmt in _split_sql_statements(sql_text):
                cur.execute(stmt)
            now = datetime.now(timezone.utc).isoformat()
            cur.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, now),
            )
            applied_now.append(version)

        _ensure_extra_columns(conn)

    if applied_now:
        logger.info("Applied %d migration(s) on %s: %s", len(applied_now), backend, applied_now)
    return applied_now


def init_db() -> None:
    """Initialize database schema via SQL migrations."""
    run_migrations()


def row_to_dict(row: Optional[Any]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_FIELDS:
        if k in d and isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    return d


def rows_to_list(rows: List[Any]) -> List[Dict[str, Any]]:
    return [row_to_dict(r) for r in rows if r is not None]  # type: ignore


def execute_query(query: str, params: Tuple = ()) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()
        return rows_to_list(rows)
    finally:
        conn.close()


def execute_one(query: str, params: Tuple = ()) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(query, params)
        row = cursor.fetchone()
        return row_to_dict(row)
    finally:
        conn.close()


def execute_update(query: str, params: Tuple = ()) -> int:
    with transaction() as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        return cursor.rowcount


def record_audit(
    action: str,
    entity_type: str,
    entity_id: str,
    details: Dict[str, Any],
    user_id: Optional[str] = None,
    role: Optional[str] = None,
    ip_address: str = "127.0.0.1",
) -> None:
    """Record non-PII audit event."""
    now = datetime.now(timezone.utc).isoformat()
    audit_id = f"aud_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    forbidden_keys = {"password", "password_hash", "token", "account_number", "pan", "aadhaar", "raw_transactions", "narration"}
    safe_details = {k: v for k, v in (details or {}).items() if k.lower() not in forbidden_keys}
    try:
        with transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO audit_logs (id, user_id, role, action, entity_type, entity_id, details, ip_address, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (audit_id, user_id, role, action, entity_type, entity_id, json.dumps(safe_details), ip_address, now),
            )
    except Exception as e:
        logger.error("Failed to record audit log: %s", e)


def create_notification(
    user_id: str,
    title: str,
    message: str,
    notif_type: str = "info",
    link: Optional[str] = None,
) -> str:
    now = datetime.now(timezone.utc).isoformat()
    notif_id = f"notif_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    with transaction() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO notifications (id, user_id, title, message, type, is_read, link, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
            (notif_id, user_id, title, message, notif_type, link, now),
        )
        return notif_id


def check_db_health() -> Dict[str, Any]:
    backend = get_db_backend()
    start = time.time()
    try:
        row = execute_one("SELECT 1 AS ok")
        migrations = execute_query("SELECT version FROM schema_migrations ORDER BY version")
        latency_ms = round((time.time() - start) * 1000, 2)
        return {
            "healthy": bool(row and row.get("ok") == 1),
            "backend": backend,
            "is_sqlite_dev": backend == "sqlite",
            "host": YB_CONFIG["host"] if backend == "yugabyte" else None,
            "port": YB_CONFIG["port"] if backend == "yugabyte" else None,
            "latency_ms": latency_ms,
            "migrations_applied": [m["version"] for m in migrations],
        }
    except Exception as exc:
        return {
            "healthy": False,
            "backend": backend,
            "is_sqlite_dev": backend == "sqlite",
            "error": str(exc),
        }


if __name__ == "__main__":
    applied = run_migrations()
    print(f"Migrations complete ({get_db_backend()}). Newly applied: {applied}")
