-- GigWala Initial Schema (YugabyteDB YSQL & SQLite compatible)
-- Tracks applied migrations in schema_migrations

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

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

CREATE TABLE IF NOT EXISTS worker_profiles (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    phone TEXT,
    city TEXT,
    platforms TEXT NOT NULL DEFAULT '[]',
    primary_platform TEXT NOT NULL DEFAULT 'Swiggy',
    vehicle_type TEXT DEFAULT 'Two-Wheeler (Motorcycle)',
    years_in_gig DOUBLE PRECISION DEFAULT 1.5,
    monthly_target_earnings DOUBLE PRECISION DEFAULT 25000.0,
    consent_given INTEGER NOT NULL DEFAULT 0,
    consent_timestamp TEXT,
    consent_version TEXT DEFAULT 'DPDP-2023-v1',
    dpdp_consent_scope TEXT DEFAULT 'INCOME_ASSESSMENT_AND_REPAYMENT_ONLY',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lender_profiles (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    institution_name TEXT NOT NULL,
    institution_type TEXT NOT NULL DEFAULT 'Bank',
    license_number TEXT,
    contact_email TEXT,
    min_loan_amount DOUBLE PRECISION DEFAULT 2000.0,
    max_loan_amount DOUBLE PRECISION DEFAULT 100000.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS uploaded_documents (
    id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
    document_type TEXT NOT NULL,
    platform_name TEXT,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploaded',
    opening_balance DOUBLE PRECISION DEFAULT 0.0,
    closing_balance DOUBLE PRECISION DEFAULT 0.0,
    calculated_closing DOUBLE PRECISION DEFAULT 0.0,
    reconciliation_gap DOUBLE PRECISION DEFAULT 0.0,
    total_credits DOUBLE PRECISION DEFAULT 0.0,
    total_debits DOUBLE PRECISION DEFAULT 0.0,
    verified_share DOUBLE PRECISION DEFAULT 0.0,
    reconciliation_details TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assessments (
    id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
    gai DOUBLE PRECISION,
    earnings_pillar DOUBLE PRECISION,
    regularity_pillar DOUBLE PRECISION,
    stability_pillar DOUBLE PRECISION,
    commitment_pillar DOUBLE PRECISION,
    capacity_band TEXT NOT NULL,
    capacity_band_per_capita TEXT,
    evidence_grade TEXT NOT NULL,
    routing TEXT NOT NULL,
    requested_loan_inr DOUBLE PRECISION,
    requested_tenure_days INTEGER,
    conservative_monthly_income DOUBLE PRECISION,
    essential_outflow DOUBLE PRECISION,
    disposable_income DOUBLE PRECISION,
    buffer_reserve DOUBLE PRECISION,
    max_sustainable_instalment DOUBLE PRECISION,
    coverage_ratio DOUBLE PRECISION,
    is_sensitive_to_household INTEGER NOT NULL DEFAULT 0,
    flags TEXT DEFAULT '[]',
    reason_codes TEXT DEFAULT '[]',
    repayment_recommendation TEXT DEFAULT '{}',
    feature_digest TEXT NOT NULL,
    worker_hash TEXT NOT NULL,
    canonical_json TEXT NOT NULL,
    report_pdf_path TEXT,
    why_pdf_path TEXT,
    drunix_status TEXT NOT NULL DEFAULT 'pending',
    drunix_tx_id TEXT,
    drunix_block_height INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS loan_applications (
    id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL REFERENCES worker_profiles(id) ON DELETE CASCADE,
    assessment_id TEXT REFERENCES assessments(id),
    requested_amount DOUBLE PRECISION NOT NULL,
    requested_tenure_days INTEGER NOT NULL,
    purpose TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'submitted',
    assigned_lender_id TEXT REFERENCES lender_profiles(id),
    lender_notes TEXT,
    decision_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS loans (
    id TEXT PRIMARY KEY,
    application_id TEXT UNIQUE NOT NULL REFERENCES loan_applications(id),
    worker_id TEXT NOT NULL REFERENCES worker_profiles(id),
    lender_id TEXT NOT NULL REFERENCES lender_profiles(id),
    principal_amount DOUBLE PRECISION NOT NULL,
    interest_rate_apr DOUBLE PRECISION NOT NULL,
    tenure_days INTEGER NOT NULL,
    repayment_frequency TEXT NOT NULL DEFAULT 'weekly',
    total_instalments INTEGER NOT NULL,
    instalment_amount DOUBLE PRECISION NOT NULL,
    total_repayable DOUBLE PRECISION NOT NULL,
    outstanding_balance DOUBLE PRECISION NOT NULL,
    total_paid DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'active',
    disbursed_at TEXT NOT NULL,
    external_disbursement_ref TEXT NOT NULL,
    next_due_date TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS repayment_schedules (
    id TEXT PRIMARY KEY,
    loan_id TEXT NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    created_by_role TEXT NOT NULL DEFAULT 'lender',
    reason TEXT,
    proposed_at TEXT,
    decided_at TEXT,
    decided_by_user_id TEXT REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS repayment_instalments (
    id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL REFERENCES repayment_schedules(id) ON DELETE CASCADE,
    loan_id TEXT NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
    instalment_number INTEGER NOT NULL,
    due_date TEXT NOT NULL,
    amount DOUBLE PRECISION NOT NULL,
    principal_component DOUBLE PRECISION NOT NULL,
    interest_component DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    paid_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    paid_at TEXT,
    external_txn_ref TEXT,
    lender_confirmed_by_id TEXT REFERENCES users(id),
    lender_notes TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedule_revision_proposals (
    id TEXT PRIMARY KEY,
    loan_id TEXT NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
    trigger_instalment_id TEXT REFERENCES repayment_instalments(id),
    overdue_amount DOUBLE PRECISION NOT NULL,
    reason TEXT NOT NULL,
    proposed_extension_weeks INTEGER NOT NULL,
    new_instalment_amount DOUBLE PRECISION NOT NULL,
    new_total_instalments INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_lender_approval',
    lender_decision_notes TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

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
    status TEXT NOT NULL DEFAULT 'simulated',
    raw_payload_json TEXT NOT NULL,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'info',
    is_read INTEGER NOT NULL DEFAULT 0,
    link TEXT,
    created_at TEXT NOT NULL
);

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

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_worker_user ON worker_profiles(user_id);
CREATE INDEX IF NOT EXISTS idx_lender_user ON lender_profiles(user_id);
CREATE INDEX IF NOT EXISTS idx_docs_worker ON uploaded_documents(worker_id);
CREATE INDEX IF NOT EXISTS idx_assessments_worker ON assessments(worker_id);
CREATE INDEX IF NOT EXISTS idx_assessments_hash ON assessments(worker_hash);
CREATE INDEX IF NOT EXISTS idx_apps_worker ON loan_applications(worker_id);
CREATE INDEX IF NOT EXISTS idx_apps_status ON loan_applications(status);
CREATE INDEX IF NOT EXISTS idx_apps_lender ON loan_applications(assigned_lender_id);
CREATE INDEX IF NOT EXISTS idx_loans_worker ON loans(worker_id);
CREATE INDEX IF NOT EXISTS idx_loans_lender ON loans(lender_id);
CREATE INDEX IF NOT EXISTS idx_instalments_loan ON repayment_instalments(loan_id);
CREATE INDEX IF NOT EXISTS idx_instalments_due ON repayment_instalments(due_date);
CREATE INDEX IF NOT EXISTS idx_drunix_tx ON drunix_ledger(tx_id);
CREATE INDEX IF NOT EXISTS idx_drunix_assessment ON drunix_ledger(assessment_id);
CREATE INDEX IF NOT EXISTS idx_notifs_user ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at);
