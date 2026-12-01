-- Migration 002: Consent audit history, verification provenance, and real DRUNIX tracking

CREATE TABLE IF NOT EXISTS consent_records (
    id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    granted INTEGER NOT NULL,
    consent_version TEXT NOT NULL,
    consent_scope TEXT NOT NULL,
    ip_address TEXT DEFAULT '127.0.0.1',
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_consent_worker ON consent_records(worker_id, recorded_at);

CREATE TABLE IF NOT EXISTS document_reconciliations (
    id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
    bank_doc_id TEXT REFERENCES uploaded_documents(id) ON DELETE SET NULL,
    payout_doc_id TEXT REFERENCES uploaded_documents(id) ON DELETE SET NULL,
    reconciliation_status TEXT NOT NULL,
    matched_count INTEGER NOT NULL DEFAULT 0,
    unmatched_payout_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    conflicting_count INTEGER NOT NULL DEFAULT 0,
    verified_income_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    probable_income_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    manual_review_required INTEGER NOT NULL DEFAULT 0,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    keydb_transient_key TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_doc_recon_worker ON document_reconciliations(worker_id, created_at);
