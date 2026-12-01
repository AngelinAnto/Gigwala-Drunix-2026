"""
Safe Migration & Verification Utility: SQLite -> YugabyteDB YSQL
Features:
- Dependency-ordered table migration inside an ACID transaction with rollback on error.
- Configurable duplicate-ID handling:
    - skip:   ON CONFLICT (id_col) DO NOTHING (idempotent repeat runs)
    - upsert: ON CONFLICT (id_col) DO UPDATE SET ...
- Post-migration verification: compares source vs destination row counts and validates
  record field hashes for migrated primary keys before committing.
"""

import os
import sys
import json
import hashlib
import sqlite3
import argparse
from pathlib import Path
from typing import Dict, Any, Optional

backend_dir = Path(__file__).resolve().parents[1]
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

TABLE_SPECS = [
    ("users", "id"),
    ("worker_profiles", "id"),
    ("lender_profiles", "id"),
    ("uploaded_documents", "id"),
    ("assessments", "id"),
    ("loan_applications", "id"),
    ("loans", "id"),
    ("repayment_schedules", "id"),
    ("repayment_instalments", "id"),
    ("schedule_revision_proposals", "id"),
    ("drunix_ledger", "id"),
    ("notifications", "id"),
    ("audit_logs", "id"),
    ("consent_records", "id"),
    ("document_reconciliations", "id"),
]


def _row_fingerprint(row_dict: Dict[str, Any], cols: list[str]) -> str:
    normalized = {c: ("" if row_dict.get(c) is None else str(row_dict.get(c))) for c in cols}
    return hashlib.sha256(json.dumps(normalized, sort_keys=True).encode("utf-8")).hexdigest()


def migrate_sqlite_to_yugabyte(
    sqlite_path: str,
    on_conflict: str = "skip",
    target_backend: str = "yugabyte",
    inject_dst_conn=None,
) -> Dict[str, Any]:
    if not os.path.exists(sqlite_path):
        raise FileNotFoundError(f"SQLite source not found: {sqlite_path}")
    if on_conflict not in ("skip", "upsert"):
        raise ValueError("on_conflict must be 'skip' or 'upsert'")

    if inject_dst_conn is None:
        os.environ["DB_BACKEND"] = target_backend
        from app.core.database import run_migrations, get_db_connection
        run_migrations()
        dst = get_db_connection()
        owns_dst = True
    else:
        dst = inject_dst_conn
        owns_dst = False

    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    summary: Dict[str, Any] = {}

    try:
        dst_cur = dst.cursor()
        for table, pk_col in TABLE_SPECS:
            t_check = src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not t_check:
                summary[table] = {
                    "source_count": 0,
                    "dest_before": 0,
                    "dest_after": 0,
                    "inserted": 0,
                    "skipped_duplicates": 0,
                    "verified_records": 0,
                    "count_verified": True,
                }
                continue

            dst_cur.execute(f"SELECT COUNT(*) AS cnt FROM {table}")
            dest_before = int(dict(dst_cur.fetchone())["cnt"])

            rows = src.execute(f"SELECT * FROM {table}").fetchall()
            source_count = len(rows)
            if source_count == 0:
                summary[table] = {
                    "source_count": 0,
                    "dest_before": dest_before,
                    "dest_after": dest_before,
                    "inserted": 0,
                    "skipped_duplicates": 0,
                    "verified_records": 0,
                    "count_verified": True,
                }
                continue

            cols = list(rows[0].keys())
            placeholders = ", ".join(["?"] * len(cols))
            col_list = ", ".join(cols)
            if on_conflict == "upsert":
                updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != pk_col)
                sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT ({pk_col}) DO UPDATE SET {updates}"
            else:
                sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT ({pk_col}) DO NOTHING"

            affected = 0
            src_fingerprints: Dict[str, str] = {}
            for r in rows:
                r_dict = dict(r)
                src_fingerprints[str(r_dict[pk_col])] = _row_fingerprint(r_dict, cols)
                dst_cur.execute(sql, tuple(r_dict[c] for c in cols))
                if dst_cur.rowcount and dst_cur.rowcount > 0:
                    affected += int(dst_cur.rowcount)

            dst_cur.execute(f"SELECT COUNT(*) AS cnt FROM {table}")
            dest_after = int(dict(dst_cur.fetchone())["cnt"])
            if dest_after < source_count:
                raise RuntimeError(
                    f"Migration verification failed for {table}: source={source_count}, dest_after={dest_after}"
                )

            # Verify record presence & equality for source IDs (when upsert, fingerprints must match identically)
            verified = 0
            for pk_val, expected_fp in src_fingerprints.items():
                dst_cur.execute(f"SELECT {col_list} FROM {table} WHERE {pk_col} = ?", (pk_val,))
                d_row = dst_cur.fetchone()
                if d_row is None:
                    raise RuntimeError(f"Migrated record missing in destination: {table}.{pk_col}={pk_val}")
                if on_conflict == "upsert":
                    actual_fp = _row_fingerprint(dict(d_row), cols)
                    if actual_fp != expected_fp:
                        raise RuntimeError(f"Record checksum mismatch after upsert for {table}.{pk_col}={pk_val}")
                verified += 1

            summary[table] = {
                "source_count": source_count,
                "dest_before": dest_before,
                "dest_after": dest_after,
                "inserted_or_updated": affected,
                "skipped_duplicates": max(0, source_count - affected) if on_conflict == "skip" else 0,
                "verified_records": verified,
                "count_verified": dest_after >= source_count and verified == source_count,
            }

        dst.commit()
    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        if owns_dst:
            dst.close()

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate GigWala SQLite DB to YugabyteDB with verification")
    parser.add_argument("sqlite_path", nargs="?", default=str(backend_dir / "gigwala.db"))
    parser.add_argument("--on-conflict", choices=["skip", "upsert"], default="skip")
    args = parser.parse_args()

    res = migrate_sqlite_to_yugabyte(args.sqlite_path, on_conflict=args.on_conflict)
    print("SQLite -> YugabyteDB Migration & Verification Summary:")
    for tbl, info in res.items():
        print(
            f"  {tbl:<28} src={info['source_count']} dst_before={info['dest_before']} "
            f"dst_after={info['dest_after']} verified={info['verified_records']} ok={info['count_verified']}"
        )
