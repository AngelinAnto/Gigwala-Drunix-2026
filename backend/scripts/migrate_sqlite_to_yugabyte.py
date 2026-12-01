"""
Safe Migration Utility: SQLite -> YugabyteDB YSQL
Migrates schema + existing records in foreign-key dependency order with ACID transaction
and row-count verification.
"""

import os
import sys
import sqlite3
from pathlib import Path

backend_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_dir))

TABLE_ORDER = [
    "users",
    "worker_profiles",
    "lender_profiles",
    "uploaded_documents",
    "assessments",
    "loan_applications",
    "loans",
    "repayment_schedules",
    "repayment_instalments",
    "schedule_revision_proposals",
    "drunix_ledger",
    "notifications",
    "audit_logs",
    "consent_records",
    "document_reconciliations",
]


def migrate_sqlite_to_yugabyte(sqlite_path: str) -> dict:
    if not os.path.exists(sqlite_path):
        raise FileNotFoundError(f"SQLite source not found: {sqlite_path}")

    os.environ["DB_BACKEND"] = "yugabyte"
    from app.core.database import run_migrations, get_db_connection

    run_migrations()

    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    dst = get_db_connection()
    summary = {}
    try:
        dst_cur = dst.cursor()
        for table in TABLE_ORDER:
            # Verify table exists in source
            t_check = src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not t_check:
                summary[table] = {"source": 0, "migrated": 0}
                continue

            rows = src.execute(f"SELECT * FROM {table}").fetchall()
            if not rows:
                summary[table] = {"source": 0, "migrated": 0}
                continue

            cols = list(rows[0].keys())
            placeholders = ", ".join(["?"] * len(cols))
            col_list = ", ".join(cols)
            sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"

            migrated = 0
            for r in rows:
                dst_cur.execute(sql, tuple(r[c] for c in cols))
                migrated += max(0, dst_cur.rowcount)
            summary[table] = {"source": len(rows), "migrated": migrated}

        dst.commit()
    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        dst.close()

    return summary


if __name__ == "__main__":
    src_path = sys.argv[1] if len(sys.argv) > 1 else str(backend_dir / "gigwala.db")
    res = migrate_sqlite_to_yugabyte(src_path)
    print("SQLite -> YugabyteDB Migration Summary:")
    for tbl, counts in res.items():
        print(f"  {tbl}: source={counts['source']}, newly_inserted={counts['migrated']}")
