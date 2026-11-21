"""
GigWala Database Manager
Robust SQLite database implementation with WAL mode, parameterized queries,
dictionary rows, ACID transactions, and comprehensive schema for all entities.
Compatible with YugabyteDB / PostgreSQL schema models.
"""

import os
import sqlite3
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("gigwala.database")

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "gigwala.db")


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db() -> None:
    """Initialize database tables and indexes."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.executescript("""
    -- Users table
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('worker', 'lender', 'admin')),
        name TEXT NOT NULL,
        phone TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    );

    -- Worker profiles table
    CREATE TABLE IF NOT EXISTS worker_profiles (
        id TEXT PRIMARY KEY,
        user_id TEXT UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        full_name TEXT NOT NULL,
        phone TEXT,
        city TEXT,
        platforms TEXT NOT NULL DEFAULT '[]', -- JSON array
        primary_platform TEXT NOT NULL DEFAULT 'Swiggy',
        vehicle_type TEXT DEFAULT 'Two-Wheeler (Motorcycle)',
        years_in_gig REAL DEFAULT 1.5,
        monthly_target_earnings REAL DEFAULT 25000.0,
        consent_given INTEGER NOT NULL DEFAULT 0,
        consent_timestamp TEXT,
        dpdp_consent_scope TEXT DEFAULT 'INCOME_ASSESSMENT_AND_REPAYMENT_ONLY',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- Lender profiles table
    CREATE TABLE IF NOT EXISTS lender_profiles (
        id TEXT PRIMARY KEY,
        user_id TEXT UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        institution_name TEXT NOT NULL,
        institution_type TEXT NOT NULL DEFAULT 'Bank', -- Bank, NBFC, Fintech Partner
        license_number TEXT,
        contact_email TEXT,
        min_loan_amount REAL DEFAULT 2000.0,
        max_loan_amount REAL DEFAULT 100000.0,
        created_at TEXT NOT NULL
    );

    -- Uploaded documents
    CREATE TABLE IF NOT EXISTS uploaded_documents (
        id TEXT PRIMARY KEY,
        worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
        document_type TEXT NOT NULL, -- bank_statement, platform_payout, identity, other
        platform_name TEXT,
        filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_size INTEGER NOT NULL,
        mime_type TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'uploaded', -- uploaded, processing, verified, partially_verified, unverified, reconciliation_failed, manual_review_required
        opening_balance REAL DEFAULT 0.0,
        closing_balance REAL DEFAULT 0.0,
        calculated_closing REAL DEFAULT 0.0,
        reconciliation_gap REAL DEFAULT 0.0,
        total_credits REAL DEFAULT 0.0,
        total_debits REAL DEFAULT 0.0,
        verified_share REAL DEFAULT 0.0,
        reconciliation_details TEXT DEFAULT '{}',
        created_at TEXT NOT NULL
    );

    -- Assessments table
    CREATE TABLE IF NOT EXISTS assessments (
        id TEXT PRIMARY KEY,
        worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
        gai REAL,
        earnings_pillar REAL,
        regularity_pillar REAL,
        stability_pillar REAL,
        commitment_pillar REAL,
        capacity_band TEXT NOT NULL,
        capacity_band_per_capita TEXT,
        evidence_grade TEXT NOT NULL,
        routing TEXT NOT NULL,
        requested_loan_inr REAL,
        requested_tenure_days INTEGER,
        conservative_monthly_income REAL,
        essential_outflow REAL,
        disposable_income REAL,
        buffer_reserve REAL,
        max_sustainable_instalment REAL,
        coverage_ratio REAL,
        is_sensitive_to_household INTEGER NOT NULL DEFAULT 0,
        flags TEXT DEFAULT '[]',
        reason_codes TEXT DEFAULT '[]',
        repayment_recommendation TEXT DEFAULT '{}',
        feature_digest TEXT NOT NULL,
        worker_hash TEXT NOT NULL,
        canonical_json TEXT NOT NULL,
        report_pdf_path TEXT,
        why_pdf_path TEXT,
        drunix_status TEXT NOT NULL DEFAULT 'simulated',
        drunix_tx_id TEXT,
        drunix_block_height INTEGER,
        created_at TEXT NOT NULL
    );

    -- Loan applications
    CREATE TABLE IF NOT EXISTS loan_applications (
        id TEXT PRIMARY KEY,
        worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
        assessment_id TEXT REFERENCES assessments(id),
        requested_amount REAL NOT NULL,
        requested_tenure_days INTEGER NOT NULL,
        purpose TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'submitted', -- draft, submitted, under_review, additional_info_required, approved, rejected, disbursement_pending, active, completed, cancelled
        assigned_lender_id TEXT REFERENCES lender_profiles(id),
        lender_notes TEXT,
        decision_reason TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- Loans table
    CREATE TABLE IF NOT EXISTS loans (
        id TEXT PRIMARY KEY,
        application_id TEXT UNIQUE NOT NULL REFERENCES loan_applications(id),
        worker_id TEXT NOT NULL REFERENCES worker_profiles(id),
        lender_id TEXT NOT NULL REFERENCES lender_profiles(id),
        principal_amount REAL NOT NULL,
        interest_rate_apr REAL NOT NULL,
        tenure_days INTEGER NOT NULL,
        repayment_frequency TEXT NOT NULL DEFAULT 'weekly', -- weekly, monthly
        total_instalments INTEGER NOT NULL,
        instalment_amount REAL NOT NULL,
        total_repayable REAL NOT NULL,
        outstanding_balance REAL NOT NULL,
        total_paid REAL NOT NULL DEFAULT 0.0,
        status TEXT NOT NULL DEFAULT 'active', -- active, closed, defaulted
        disbursed_at TEXT NOT NULL,
        external_disbursement_ref TEXT NOT NULL,
        next_due_date TEXT,
        created_at TEXT NOT NULL
    );

    -- Repayment schedules
    CREATE TABLE IF NOT EXISTS repayment_schedules (
        id TEXT PRIMARY KEY,
        loan_id TEXT NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
        version INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'active', -- active, proposed, superseded, rejected
        created_by_role TEXT NOT NULL DEFAULT 'lender',
        reason TEXT,
        proposed_at TEXT,
        decided_at TEXT,
        decided_by_user_id TEXT REFERENCES users(id),
        created_at TEXT NOT NULL
    );

    -- Repayment instalments
    CREATE TABLE IF NOT EXISTS repayment_instalments (
        id TEXT PRIMARY KEY,
        schedule_id TEXT NOT NULL REFERENCES repayment_schedules(id) ON DELETE CASCADE,
        loan_id TEXT NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
        instalment_number INTEGER NOT NULL,
        due_date TEXT NOT NULL,
        amount REAL NOT NULL,
        principal_component REAL NOT NULL,
        interest_component REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', -- pending, paid, overdue, partially_paid
        paid_amount REAL NOT NULL DEFAULT 0.0,
        paid_at TEXT,
        external_txn_ref TEXT,
        lender_confirmed_by_id TEXT REFERENCES users(id),
        lender_notes TEXT,
        created_at TEXT NOT NULL
    );

    -- Schedule revision proposals
    CREATE TABLE IF NOT EXISTS schedule_revision_proposals (
        id TEXT PRIMARY KEY,
        loan_id TEXT NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
        trigger_instalment_id TEXT REFERENCES repayment_instalments(id),
        overdue_amount REAL NOT NULL,
        reason TEXT NOT NULL,
        proposed_extension_weeks INTEGER NOT NULL,
        new_instalment_amount REAL NOT NULL,
        new_total_instalments INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending_lender_approval', -- pending_lender_approval, approved, rejected
        lender_decision_notes TEXT,
        created_at TEXT NOT NULL,
        resolved_at TEXT
    );

    -- DRUNIX blockchain ledger
    CREATE TABLE IF NOT EXISTS drunix_ledger (
        id TEXT PRIMARY KEY,
        assessment_id TEXT NOT NULL,
        worker_hash TEXT NOT NULL,
        feature_digest TEXT NOT NULL,
        tx_id TEXT UNIQUE NOT NULL,
        block_number INTEGER NOT NULL,
        prev_block_hash TEXT NOT NULL,
        block_hash TEXT NOT NULL,
        channel TEXT NOT NULL DEFAULT 'gigwala-channel',
        assessor_msp TEXT NOT NULL DEFAULT 'GigWalaAssessorMSP',
        affordability_band TEXT NOT NULL,
        evidence_grade TEXT NOT NULL,
        routing TEXT NOT NULL,
        decision_ref TEXT,
        decided_by_msp TEXT,
        decided_at TEXT,
        status TEXT NOT NULL DEFAULT 'simulated', -- simulated, committed, pending, failed
        raw_payload_json TEXT NOT NULL,
        timestamp TEXT NOT NULL
    );

    -- Notifications table
    CREATE TABLE IF NOT EXISTS notifications (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        type TEXT NOT NULL DEFAULT 'info', -- info, warning, success, urgent
        is_read INTEGER NOT NULL DEFAULT 0,
        link TEXT,
        created_at TEXT NOT NULL
    );

    -- Audit logs
    CREATE TABLE IF NOT EXISTS audit_logs (
        id TEXT PRIMARY KEY,
        user_id TEXT REFERENCES users(id),
        role TEXT,
        action TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        details TEXT DEFAULT '{}',
        ip_address TEXT DEFAULT '127.0.0.1',
        created_at TEXT NOT NULL
    );

    -- Performance indexes
    CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
    CREATE INDEX IF NOT EXISTS idx_worker_user ON worker_profiles(user_id);
    CREATE INDEX IF NOT EXISTS idx_lender_user ON lender_profiles(user_id);
    CREATE INDEX IF NOT EXISTS idx_docs_worker ON uploaded_documents(worker_id);
    CREATE INDEX IF NOT EXISTS idx_assessments_worker ON assessments(worker_id);
    CREATE INDEX IF NOT EXISTS idx_assessments_hash ON assessments(worker_hash);
    CREATE INDEX IF NOT EXISTS idx_apps_worker ON loan_applications(worker_id);
    CREATE INDEX IF NOT EXISTS idx_apps_status ON loan_applications(status);
    CREATE INDEX IF NOT EXISTS idx_loans_worker ON loans(worker_id);
    CREATE INDEX IF NOT EXISTS idx_loans_lender ON loans(lender_id);
    CREATE INDEX IF NOT EXISTS idx_instalments_loan ON repayment_instalments(loan_id);
    CREATE INDEX IF NOT EXISTS idx_instalments_due ON repayment_instalments(due_date);
    CREATE INDEX IF NOT EXISTS idx_drunix_tx ON drunix_ledger(tx_id);
    CREATE INDEX IF NOT EXISTS idx_notifs_user ON notifications(user_id, is_read);
    CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at);
    """)

    conn.commit()
    conn.close()
    logger.info("Database schema initialized successfully at %s", DB_PATH)


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    d = dict(row)
    # Parse json fields automatically if present
    for k in ["platforms", "flags", "reason_codes", "repayment_recommendation", "reconciliation_details", "details", "raw_payload_json"]:
        if k in d and isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    return d


def rows_to_list(rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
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
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(query, params)
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def record_audit(action: str, entity_type: str, entity_id: str, details: Dict[str, Any], user_id: Optional[str] = None, role: Optional[str] = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    audit_id = f"aud_{int(datetime.now().timestamp() * 1000)}"
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO audit_logs (id, user_id, role, action, entity_type, entity_id, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (audit_id, user_id, role, action, entity_type, entity_id, json.dumps(details), now)
        )
        conn.commit()
    except Exception as e:
        logger.error("Failed to record audit log: %s", e)
    finally:
        conn.close()


def create_notification(user_id: str, title: str, message: str, notif_type: str = "info", link: Optional[str] = None) -> str:
    now = datetime.now(timezone.utc).isoformat()
    notif_id = f"notif_{int(datetime.now().timestamp() * 1000)}"
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO notifications (id, user_id, title, message, type, is_read, link, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
            (notif_id, user_id, title, message, notif_type, link, now)
        )
        conn.commit()
        return notif_id
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print("Database initialized successfully at:", DB_PATH)
