"""
GigWala Synthetic Demo Data Seeder
Populates the database with realistic demonstration personas:
1. Worker A (Selvi R): Strong multi-platform earnings, bank + payout reconciliation,
   high GAI, approved loan, active weekly schedule with confirmed repayments.
2. Worker B (Karthik M): Incomplete evidence (bank statement only, no payout slips),
   0% verified platform income, Grade E4, routing MANUAL_REVIEW_REQUIRED_DATA_QUALITY.
3. Worker C (Rajesh Kumar): Repayment difficulty, 1 overdue instalment, active missed-repayment
   alert, proposed revised schedule awaiting lender approval.
4. Additional cases:
   - Rejected loan application case
   - Fresh application awaiting lender review
   - Document with failed balance reconciliation (gap: ₹4,120.00)
   - DRUNIX ledger blocks with cryptographic digests and anchors
"""

import os
import sys
import json
import hashlib
from datetime import datetime, timezone, timedelta

# Ensure backend root is on path
backend_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, backend_dir)

from app.core.database import init_db, get_db_connection, execute_update
from app.core.security import hash_password
from app.drunix.adapter import anchor_assessment, anchor_decision_reference


def seed_all_demo_data():
    print("Initializing clean database...")
    init_db()

    conn = get_db_connection()
    cursor = conn.cursor()

    # Clear old demo data (respecting FK dependency order)
    tables = [
        "audit_logs", "notifications", "consent_records", "document_reconciliations",
        "drunix_ledger", "schedule_revision_proposals", "repayment_instalments",
        "repayment_schedules", "loans", "loan_applications",
        "assessments", "uploaded_documents", "lender_profiles",
        "worker_profiles", "users"
    ]
    for t in tables:
        cursor.execute(f"DELETE FROM {t}")
    conn.commit()

    now = datetime.now(timezone.utc)
    now_str = now.isoformat()
    pass_worker = hash_password("Worker123!")
    pass_lender = hash_password("Lender123!")
    pass_admin = hash_password("Admin123!")

    print("Creating user accounts...")
    users = [
        ("usr_admin", "admin@gigwala.demo", pass_admin, "admin", "Pooja Sharma (System Admin)", "+91 98765 00001"),
        ("usr_lender", "citi.lender@gigwala.demo", pass_lender, "lender", "Vikram Malhotra (Citi Underwriter)", "+91 98765 00002"),
        ("usr_worker_a", "selvi@gigwala.demo", pass_worker, "worker", "Selvi R", "+91 98765 11111"),
        ("usr_worker_b", "karthik@gigwala.demo", pass_worker, "worker", "Karthik M", "+91 98765 22222"),
        ("usr_worker_c", "rajesh@gigwala.demo", pass_worker, "worker", "Rajesh Kumar", "+91 98765 33333"),
    ]

    for u in users:
        cursor.execute("""
            INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
        """, (u[0], u[1], u[2], u[3], u[4], u[5], now_str))

    # Profiles
    cursor.execute("""
        INSERT INTO lender_profiles (id, user_id, institution_name, institution_type, license_number, contact_email, min_loan_amount, max_loan_amount, created_at)
        VALUES ('lp_citi_demo', 'usr_lender', 'Citi Commercial & Micro-Credit', 'Bank', 'RBI-NBFC-BLR-8921-2024', 'microcredit.desk@citi.demo', 2000.0, 100000.0, ?)
    """, (now_str,))

    # Worker Profiles
    # Worker A: Selvi R (Swiggy + Zomato, Chennai)
    cursor.execute("""
        INSERT INTO worker_profiles (id, user_id, full_name, phone, city, platforms, primary_platform, vehicle_type, years_in_gig, monthly_target_earnings, consent_given, consent_timestamp, dpdp_consent_scope, created_at, updated_at)
        VALUES ('wp_selvi', 'usr_worker_a', 'Selvi R', '+91 98765 11111', 'Chennai', '["Swiggy", "Zomato"]', 'Swiggy', 'Electric Two-Wheeler', 2.5, 32000.0, 1, ?, 'INCOME_ASSESSMENT_AND_REPAYMENT_ONLY', ?, ?)
    """, (now_str, now_str, now_str))

    # Worker B: Karthik M (Uber, Bengaluru)
    cursor.execute("""
        INSERT INTO worker_profiles (id, user_id, full_name, phone, city, platforms, primary_platform, vehicle_type, years_in_gig, monthly_target_earnings, consent_given, consent_timestamp, dpdp_consent_scope, created_at, updated_at)
        VALUES ('wp_karthik', 'usr_worker_b', 'Karthik M', '+91 98765 22222', 'Bengaluru', '["Uber"]', 'Uber', 'Sedan (Auto/Cab)', 1.0, 28000.0, 1, ?, 'INCOME_ASSESSMENT_AND_REPAYMENT_ONLY', ?, ?)
    """, (now_str, now_str, now_str))

    # Worker C: Rajesh Kumar (Zomato + Blinkit, Delhi NCR)
    cursor.execute("""
        INSERT INTO worker_profiles (id, user_id, full_name, phone, city, platforms, primary_platform, vehicle_type, years_in_gig, monthly_target_earnings, consent_given, consent_timestamp, dpdp_consent_scope, created_at, updated_at)
        VALUES ('wp_rajesh', 'usr_worker_c', 'Rajesh Kumar', '+91 98765 33333', 'Delhi NCR', '["Zomato", "Blinkit"]', 'Zomato', 'Motorcycle', 1.8, 26000.0, 1, ?, 'INCOME_ASSESSMENT_AND_REPAYMENT_ONLY', ?, ?)
    """, (now_str, now_str, now_str))

    print("Seeding documents...")
    # Worker A Documents: Bank Statement (Reconciled) + Platform Payout Slips (Verified)
    doc_selvi_bank = ("doc_selvi_01", "wp_selvi", "bank_statement", "State Bank of India", "selvi_account_statement_aug-oct2026.pdf", "data/demo_docs/Selvi_R/selvi_account_statement_aug-oct2026.pdf", 45210, "application/pdf", "verified", 4210.0, 6850.0, 6850.0, 0.0, 94200.0, 91560.0, 0.98, json.dumps({"reconciled": True, "message": "Reconciled within ₹0.00", "matched_settlements": 24}))
    doc_selvi_payout = ("doc_selvi_02", "wp_selvi", "platform_payout", "Swiggy", "selvi_platform_payout_slips_aug-oct2026.pdf", "data/demo_docs/Selvi_R/selvi_platform_payout_slips_aug-oct2026.pdf", 31400, "application/pdf", "verified", 0.0, 0.0, 0.0, 0.0, 92450.0, 0.0, 1.0, json.dumps({"payout_count": 24, "message": "24 weekly settlements verified"}))

    # Worker B Documents: Bank Statement Only (No Payout Slips -> PROBABLE income -> E4 manual review)
    doc_karthik_bank = ("doc_karthik_01", "wp_karthik", "bank_statement", "HDFC Bank", "karthik_hdfc_statement_90d.csv", "uploads/karthik_statement.csv", 24100, "text/csv", "verified", 5000.0, 8400.0, 8400.0, 0.0, 78400.0, 75000.0, 0.0, json.dumps({"reconciled": True, "message": "Bank reconciled, but no independent platform payout slips supplied", "warning": "Unattested platform income"}))

    # Worker C Documents: Bank Statement + Failed Reconciliation Case
    doc_rajesh_bank = ("doc_rajesh_01", "wp_rajesh", "bank_statement", "Punjab National Bank", "rajesh_pnb_statement.csv", "uploads/rajesh_statement.csv", 18200, "text/csv", "verified", 1200.0, 3100.0, 3100.0, 0.0, 64200.0, 62300.0, 0.92, json.dumps({"reconciled": True, "matched_settlements": 18}))
    doc_rajesh_fail = ("doc_rajesh_02", "wp_rajesh", "bank_statement", "Canara Bank", "old_statement_corrupt.csv", "uploads/corrupt.csv", 11200, "text/csv", "reconciliation_failed", 1000.0, 5000.0, 9120.0, 4120.0, 12000.0, 3880.0, 0.0, json.dumps({"reconciled": False, "message": "Refusing unreconciled parse: gap of ₹4,120.00"}))

    for doc in [doc_selvi_bank, doc_selvi_payout, doc_karthik_bank, doc_rajesh_bank, doc_rajesh_fail]:
        cursor.execute("""
            INSERT INTO uploaded_documents (id, worker_id, document_type, platform_name, filename, file_path, file_size, mime_type, status, opening_balance, closing_balance, calculated_closing, reconciliation_gap, total_credits, total_debits, verified_share, reconciliation_details, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (*doc, now_str))

    print("Seeding assessments and anchoring to DRUNIX...")
    # Salt for digests (from config, never hardcoded secret)
    from app.core.config import load_data_salt
    salt = load_data_salt()

    # Assessment A: Selvi R (Strong, GAI 82.5, Band C2_ADEQUATE, Grade E1, Routing PROCEED_TO_LENDER_UNDERWRITING)
    ass_selvi_id = "GWA-SELVI-001"
    selvi_worker_hash = hashlib.sha256((salt + "wp_selvi").encode("utf-8")).hexdigest()
    selvi_feat_digest = hashlib.sha256(b"canonical_json_features_selvi_r_2026_strong").hexdigest()
    selvi_reasons = [
        {"code": "REASON_CONSISTENT_PLATFORM_EARNINGS", "worker_text": "Strong multi-platform income verified over 90 days from Swiggy and Zomato.", "severity": "POSITIVE"},
        {"code": "REASON_EXCELLENT_RECONCILIATION", "worker_text": "All 24 weekly platform payout slips matched bank deposits exactly.", "severity": "POSITIVE"},
        {"code": "REASON_SUFFICIENT_BUFFER_RESERVE", "worker_text": "Disposable monthly income covers living expenses with a ₹4,500 buffer.", "severity": "POSITIVE"}
    ]
    selvi_repay_rec = {
        "weekly_deduction_inr": 1250.0,
        "base_tenure_weeks": 12,
        "max_tenure_extension_weeks": 4,
        "scenarios": [
            {"name": "Base scenario (100% inflow)", "inflow_share": 1.0, "weeks_to_repay": 12, "completed": True, "unpaid_inr": 0.0},
            {"name": "Moderate stress (60% inflow)", "inflow_share": 0.6, "weeks_to_repay": 15, "completed": True, "unpaid_inr": 0.0},
            {"name": "Severe stress (25% inflow)", "inflow_share": 0.25, "weeks_to_repay": 16, "completed": False, "unpaid_inr": 3400.0},
            {"name": "High earning (140% inflow)", "inflow_share": 1.4, "weeks_to_repay": 9, "completed": True, "unpaid_inr": 0.0}
        ]
    }
    cursor.execute("""
        INSERT INTO assessments (
            id, worker_id, gai, earnings_pillar, regularity_pillar,
            stability_pillar, commitment_pillar, capacity_band,
            capacity_band_per_capita, evidence_grade, routing,
            requested_loan_inr, requested_tenure_days,
            conservative_monthly_income, essential_outflow,
            disposable_income, buffer_reserve, max_sustainable_instalment,
            coverage_ratio, is_sensitive_to_household, flags,
            reason_codes, repayment_recommendation, feature_digest,
            worker_hash, canonical_json, report_pdf_path, why_pdf_path,
            drunix_status, created_at
        ) VALUES (?, 'wp_selvi', 82.5, 84.0, 88.0, 72.0, 82.0, 'C2_ADEQUATE', 'C1_STRONG', 'E1', 'PROCEED_TO_LENDER_UNDERWRITING', 15000.0, 84, 30800.0, 14200.0, 16600.0, 3080.0, 7200.0, 1.45, 1, '["COMPLETE"]', ?, ?, ?, ?, '{"features": 63}', 'reports_out/GigWala_Report_Selvi.pdf', 'reports_out/GigWala_Why_Selvi.pdf', 'simulated', ?)
    """, (ass_selvi_id, json.dumps(selvi_reasons), json.dumps(selvi_repay_rec), selvi_feat_digest, selvi_worker_hash, now_str))

    # Assessment B: Karthik M (Incomplete, Band C5_NOT_SERVICEABLE, Grade E4, MANUAL_REVIEW_REQUIRED_DATA_QUALITY)
    ass_karthik_id = "GWA-KARTHIK-002"
    karthik_worker_hash = hashlib.sha256((salt + "wp_karthik").encode("utf-8")).hexdigest()
    karthik_feat_digest = hashlib.sha256(b"canonical_json_features_karthik_m_incomplete").hexdigest()
    karthik_reasons = [
        {"code": "NO_INDEPENDENTLY_VERIFIED_INCOME", "worker_text": "Bank statement alone shows money arriving, but paying platform did not independently attest it.", "severity": "HIGH_SEVERITY"},
        {"code": "MISSING_PAYOUT_SLIPS", "worker_text": "Upload payout slips from your platform app to promote earnings to verified status.", "severity": "HIGH_SEVERITY"}
    ]
    cursor.execute("""
        INSERT INTO assessments (
            id, worker_id, gai, earnings_pillar, regularity_pillar,
            stability_pillar, commitment_pillar, capacity_band,
            capacity_band_per_capita, evidence_grade, routing,
            requested_loan_inr, requested_tenure_days,
            conservative_monthly_income, essential_outflow,
            disposable_income, buffer_reserve, max_sustainable_instalment,
            coverage_ratio, is_sensitive_to_household, flags,
            reason_codes, repayment_recommendation, feature_digest,
            worker_hash, canonical_json, report_pdf_path, why_pdf_path,
            drunix_status, created_at
        ) VALUES (?, 'wp_karthik', 42.0, 40.0, 52.0, 38.0, 36.0, 'C5_NOT_SERVICEABLE', 'C4_STRETCHED', 'E4', 'MANUAL_REVIEW_REQUIRED_DATA_QUALITY', 12000.0, 60, 0.0, 11500.0, -11500.0, 0.0, 0.0, 0.0, 0, '["NON_COMPLETE_EVIDENCE"]', ?, '{}', ?, ?, '{"features": 63}', 'reports_out/GigWala_Report_Karthik.pdf', 'reports_out/GigWala_Why_Karthik.pdf', 'simulated', ?)
    """, (ass_karthik_id, json.dumps(karthik_reasons), karthik_feat_digest, karthik_worker_hash, now_str))

    # Assessment C: Rajesh Kumar (Approved previously, GAI 74.0, Band C3_TIGHT, Grade E2)
    ass_rajesh_id = "GWA-RAJESH-003"
    rajesh_worker_hash = hashlib.sha256((salt + "wp_rajesh").encode("utf-8")).hexdigest()
    rajesh_feat_digest = hashlib.sha256(b"canonical_json_features_rajesh_kumar_moderate").hexdigest()
    rajesh_reasons = [
        {"code": "REASON_TIGHT_DEBT_CAPACITY", "worker_text": "Repayment headroom is tight against existing household spending.", "severity": "MODERATE"},
        {"code": "REASON_GOOD_PLATFORM_TENURE", "worker_text": "Active on Zomato for over 1.8 years.", "severity": "POSITIVE"}
    ]
    cursor.execute("""
        INSERT INTO assessments (
            id, worker_id, gai, earnings_pillar, regularity_pillar,
            stability_pillar, commitment_pillar, capacity_band,
            capacity_band_per_capita, evidence_grade, routing,
            requested_loan_inr, requested_tenure_days,
            conservative_monthly_income, essential_outflow,
            disposable_income, buffer_reserve, max_sustainable_instalment,
            coverage_ratio, is_sensitive_to_household, flags,
            reason_codes, repayment_recommendation, feature_digest,
            worker_hash, canonical_json, report_pdf_path, why_pdf_path,
            drunix_status, created_at
        ) VALUES (?, 'wp_rajesh', 74.0, 71.0, 76.0, 72.0, 75.0, 'C3_TIGHT', 'C2_ADEQUATE', 'E2', 'PROCEED_TO_LENDER_UNDERWRITING', 10000.0, 56, 21400.0, 13800.0, 7600.0, 2140.0, 3200.0, 0.95, 1, '["COMPLETE"]', ?, '{}', ?, ?, '{"features": 63}', 'reports_out/GigWala_Report_Rajesh.pdf', 'reports_out/GigWala_Why_Rajesh.pdf', 'simulated', ?)
    """, (ass_rajesh_id, json.dumps(rajesh_reasons), rajesh_feat_digest, rajesh_worker_hash, now_str))

    # Anchor all three assessments to DRUNIX
    conn.commit()
    conn.close()

    print("Anchoring blocks in DRUNIX ledger...")
    for ass_id, w_hash, f_dig, band, grade, routing, loan_p in [
        (ass_selvi_id, selvi_worker_hash, selvi_feat_digest, "C2_ADEQUATE", "E1", "PROCEED_TO_LENDER_UNDERWRITING", "1500000"),
        (ass_karthik_id, karthik_worker_hash, karthik_feat_digest, "C5_NOT_SERVICEABLE", "E4", "MANUAL_REVIEW_REQUIRED_DATA_QUALITY", "1200000"),
        (ass_rajesh_id, rajesh_worker_hash, rajesh_feat_digest, "C3_TIGHT", "E2", "PROCEED_TO_LENDER_UNDERWRITING", "1000000"),
    ]:
        payload = {
            "assessmentId": ass_id,
            "workerHash": w_hash,
            "featureSetVersion": "layerB/v2.1",
            "modelVersion": "logistic-scorecard/v1.0.0",
            "policyVersion": "policy/v1.1.0",
            "featureDigest": f_dig,
            "observationStart": "2026-08-01",
            "observationEnd": "2026-11-01",
            "requestedLoanPaise": loan_p,
            "requestedTenureDays": 84,
            "gaiThousandths": 82500 if "SELVI" in ass_id else (42000 if "KARTHIK" in ass_id else 74000),
            "affordabilityBand": band,
            "capacityBandPerCapita": "C1_STRONG" if "SELVI" in ass_id else "C2_ADEQUATE",
            "evidenceGrade": grade,
            "routing": routing,
            "flags": ["COMPLETE"] if "SELVI" in ass_id or "RAJESH" in ass_id else ["NON_COMPLETE_EVIDENCE"],
            "reasonCodes": ["REASON_CONSISTENT_PLATFORM_EARNINGS"] if "SELVI" in ass_id else ["NO_INDEPENDENTLY_VERIFIED_INCOME"],
            "createdAt": now_str
        }
        anchor_assessment(payload)

    conn = get_db_connection()
    cursor = conn.cursor()

    print("Seeding loans, schedules, and repayment workflows...")
    # 1. Worker A (Selvi R) - Loan APPROVED, ACTIVE, 3 repayments CONFIRMED by lender
    app_selvi = "app_selvi_001"
    loan_selvi = "loan_selvi_001"
    sched_selvi = f"sched_{loan_selvi}_v1"
    disb_ref_selvi = "UTR_CITI_DISB_98412093"

    cursor.execute("""
        INSERT INTO loan_applications (id, worker_id, assessment_id, requested_amount, requested_tenure_days, purpose, status, assigned_lender_id, lender_notes, decision_reason, created_at, updated_at)
        VALUES (?, 'wp_selvi', ?, 15000.0, 84, 'Battery replacement for electric delivery scooter', 'approved', 'lp_citi_demo', 'Strong multi-platform verified track record. Recommended for instant approval.', 'Meets Citi micro-credit affordability standards', ?, ?)
    """, (app_selvi, ass_selvi_id, now_str, now_str))

    cursor.execute("""
        INSERT INTO loans (id, application_id, worker_id, lender_id, principal_amount, interest_rate_apr, tenure_days, repayment_frequency, total_instalments, instalment_amount, total_repayable, outstanding_balance, total_paid, status, disbursed_at, external_disbursement_ref, next_due_date, created_at)
        VALUES (?, ?, 'wp_selvi', 'lp_citi_demo', 15000.0, 14.0, 84, 'weekly', 12, 1300.0, 15600.0, 11700.0, 3900.0, 'active', ?, ?, ?, ?)
    """, (loan_selvi, app_selvi, (now - timedelta(days=25)).isoformat(), disb_ref_selvi, (now + timedelta(days=3)).strftime("%Y-%m-%d"), now_str))

    cursor.execute("""
        INSERT INTO repayment_schedules (id, loan_id, version, status, created_by_role, reason, proposed_at, decided_at, decided_by_user_id, created_at)
        VALUES (?, ?, 1, 'active', 'lender', 'Original lender approved terms', ?, ?, 'usr_lender', ?)
    """, (sched_selvi, loan_selvi, now_str, now_str, now_str))

    # 12 instalments: #1, #2, #3 are PAID (with lender confirmation); #4..#12 pending
    start_selvi = now - timedelta(days=21)
    for i in range(1, 13):
        inst_id = f"inst_selvi_{i}"
        due = (start_selvi + timedelta(days=(i - 1) * 7)).strftime("%Y-%m-%d")
        if i <= 3:
            cursor.execute("""
                INSERT INTO repayment_instalments (
                    id, schedule_id, loan_id, instalment_number, due_date,
                    amount, principal_component, interest_component, status,
                    paid_amount, paid_at, external_txn_ref, lender_confirmed_by_id,
                    lender_notes, created_at
                ) VALUES (?, ?, ?, ?, ?, 1300.0, 1250.0, 50.0, 'paid', 1300.0, ?, ?, 'usr_lender', 'Confirmed via Citi NPCI settlement feed', ?)
            """, (inst_id, sched_selvi, loan_selvi, i, due, (start_selvi + timedelta(days=(i - 1) * 7)).isoformat(), f"UPI/CR/CITI_AUTO_{i}8472", now_str))
        else:
            cursor.execute("""
                INSERT INTO repayment_instalments (
                    id, schedule_id, loan_id, instalment_number, due_date,
                    amount, principal_component, interest_component, status,
                    paid_amount, created_at
                ) VALUES (?, ?, ?, ?, ?, 1300.0, 1250.0, 50.0, 'pending', 0.0, ?)
            """, (inst_id, sched_selvi, loan_selvi, i, due, now_str))

    conn.commit()
    anchor_decision_reference(ass_selvi_id, f"APPROVED: Loan {loan_selvi}, Principal ₹15,000, Disb Ref: {disb_ref_selvi}")

    # 2. Worker B (Karthik M) - Loan Application SUBMITTED (Awaiting Review / Manual Review)
    app_karthik = "app_karthik_002"
    cursor.execute("""
        INSERT INTO loan_applications (id, worker_id, assessment_id, requested_amount, requested_tenure_days, purpose, status, assigned_lender_id, lender_notes, decision_reason, created_at, updated_at)
        VALUES (?, 'wp_karthik', ?, 12000.0, 60, 'Car tire replacement and clutch overhaul', 'under_review', 'lp_citi_demo', 'Assessment flagged for manual review due to missing platform payout slips. Credit officer review pending.', NULL, ?, ?)
    """, (app_karthik, ass_karthik_id, now_str, now_str))

    # 3. Worker C (Rajesh Kumar) - MISSED REPAYMENT CASE + PROPOSED REVISED SCHEDULE
    app_rajesh = "app_rajesh_003"
    loan_rajesh = "loan_rajesh_003"
    sched_rajesh = f"sched_{loan_rajesh}_v1"
    disb_ref_rajesh = "UTR_CITI_DISB_7719203"

    cursor.execute("""
        INSERT INTO loan_applications (id, worker_id, assessment_id, requested_amount, requested_tenure_days, purpose, status, assigned_lender_id, lender_notes, decision_reason, created_at, updated_at)
        VALUES (?, 'wp_rajesh', ?, 10000.0, 56, 'Festival inventory and fuel working capital', 'approved', 'lp_citi_demo', 'Approved on moderate capacity.', 'Underwriting approved with weekly monitoring', ?, ?)
    """, (app_rajesh, ass_rajesh_id, now_str, now_str))

    cursor.execute("""
        INSERT INTO loans (id, application_id, worker_id, lender_id, principal_amount, interest_rate_apr, tenure_days, repayment_frequency, total_instalments, instalment_amount, total_repayable, outstanding_balance, total_paid, status, disbursed_at, external_disbursement_ref, next_due_date, created_at)
        VALUES (?, ?, 'wp_rajesh', 'lp_citi_demo', 10000.0, 15.0, 56, 'weekly', 8, 1285.0, 10280.0, 8995.0, 1285.0, 'active', ?, ?, ?, ?)
    """, (loan_rajesh, app_rajesh, (now - timedelta(days=20)).isoformat(), disb_ref_rajesh, (now - timedelta(days=4)).strftime("%Y-%m-%d"), now_str))

    cursor.execute("""
        INSERT INTO repayment_schedules (id, loan_id, version, status, created_by_role, reason, proposed_at, decided_at, decided_by_user_id, created_at)
        VALUES (?, ?, 1, 'active', 'lender', 'Original terms', ?, ?, 'usr_lender', ?)
    """, (sched_rajesh, loan_rajesh, now_str, now_str, now_str))

    # Instalment 1: PAID
    cursor.execute("""
        INSERT INTO repayment_instalments (id, schedule_id, loan_id, instalment_number, due_date, amount, principal_component, interest_component, status, paid_amount, paid_at, external_txn_ref, lender_confirmed_by_id, lender_notes, created_at)
        VALUES ('inst_rajesh_1', ?, ?, 1, ?, 1285.0, 1250.0, 35.0, 'paid', 1285.0, ?, 'UPI/CR/RAJESH_99182', 'usr_lender', 'First instalment paid on time', ?)
    """, (sched_rajesh, loan_rajesh, (now - timedelta(days=11)).strftime("%Y-%m-%d"), (now - timedelta(days=11)).isoformat(), now_str))

    # Instalment 2: OVERDUE!
    inst_rajesh_overdue = "inst_rajesh_2"
    cursor.execute("""
        INSERT INTO repayment_instalments (id, schedule_id, loan_id, instalment_number, due_date, amount, principal_component, interest_component, status, paid_amount, created_at)
        VALUES (?, ?, ?, 2, ?, 1285.0, 1250.0, 35.0, 'overdue', 0.0, ?)
    """, (inst_rajesh_overdue, sched_rajesh, loan_rajesh, (now - timedelta(days=4)).strftime("%Y-%m-%d"), now_str))

    # Remaining instalments
    for i in range(3, 9):
        cursor.execute("""
            INSERT INTO repayment_instalments (id, schedule_id, loan_id, instalment_number, due_date, amount, principal_component, interest_component, status, paid_amount, created_at)
            VALUES (?, ?, ?, ?, ?, 1285.0, 1250.0, 35.0, 'pending', 0.0, ?)
        """, (f"inst_rajesh_{i}", sched_rajesh, loan_rajesh, i, (now + timedelta(days=(i - 2) * 7)).strftime("%Y-%m-%d"), now_str))

    # PROPOSED SCHEDULE REVISION for Rajesh (Awaiting Lender Approval)
    rev_rajesh = "rev_rajesh_001"
    cursor.execute("""
        INSERT INTO schedule_revision_proposals (id, loan_id, trigger_instalment_id, overdue_amount, reason, proposed_extension_weeks, new_instalment_amount, new_total_instalments, status, created_at)
        VALUES (?, ?, ?, 1285.0, 'Worker reported temporary motorcycle breakdown causing 4-day income dip. Requested 3-week tenure stretch.', 3, 999.44, 9, 'pending_lender_approval', ?)
    """, (rev_rajesh, loan_rajesh, inst_rajesh_overdue, now_str))

    conn.commit()
    anchor_decision_reference(ass_rajesh_id, f"APPROVED: Loan {loan_rajesh}, Principal ₹10,000, Disb Ref: {disb_ref_rajesh}")

    # 4. Rejected Loan Demo Case
    cursor.execute("""
        INSERT INTO loan_applications (id, worker_id, assessment_id, requested_amount, requested_tenure_days, purpose, status, assigned_lender_id, lender_notes, decision_reason, created_at, updated_at)
        VALUES ('app_rejected_demo', 'wp_karthik', ?, 45000.0, 30, 'High risk speculative capital', 'rejected', 'lp_citi_demo', 'Requested amount exceeds 150% of 90-day earnings. Unserviceable under C5 band.', 'Debt-to-Income ceiling exceeded; capacity band C5', ?, ?)
    """, (ass_karthik_id, now_str, now_str))

    print("Seeding initial notifications...")
    notifications = [
        ("usr_worker_a", "Repayment Confirmed", "Lender confirmed your ₹1,300 payment for Instalment #3. Outstanding: ₹11,700.", "success", "/worker/repayments"),
        ("usr_worker_b", "Manual Review Required", "Your assessment requires human credit officer review because platform payout slips were not uploaded.", "warning", "/worker/assessment/GWA-KARTHIK-002"),
        ("usr_worker_c", "Overdue Payment Notice", "Instalment #2 of ₹1,285.00 is overdue. A 3-week schedule extension proposal was submitted to Citi.", "urgent", "/worker/repayments"),
        ("usr_lender", "Schedule Revision Pending", "Loan loan_rajesh_003 has an overdue payment. Review the proposed 3-week tenure extension.", "urgent", "/lender/repayments"),
        ("usr_lender", "New Application Under Review", "Karthik M applied for ₹12,000. Needs manual review for evidence completeness.", "info", "/lender/applications"),
        ("usr_admin", "DRUNIX Node Online", "3 assessment anchors recorded on DRUNIX ledger. Ledger integrity 100% verified.", "success", "/admin/drunix"),
    ]

    for idx, n in enumerate(notifications):
        cursor.execute("""
            INSERT INTO notifications (id, user_id, title, message, type, is_read, link, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?, ?)
        """, (f"notif_{idx}_{n[0]}", n[0], n[1], n[2], n[3], n[4], now_str))

    conn.commit()
    conn.close()

    print("==================================================================")
    print("DEMO DATA SEEDING COMPLETE!")
    print("==================================================================")
    print("Demo User Accounts:")
    print("  Worker A (Strong):   selvi@gigwala.demo        / Worker123!")
    print("  Worker B (Incomp):   karthik@gigwala.demo      / Worker123!")
    print("  Worker C (Overdue):  rajesh@gigwala.demo       / Worker123!")
    print("  Lender (Citi NBFC):  citi.lender@gigwala.demo  / Lender123!")
    print("  Admin (Platform):    admin@gigwala.demo        / Admin123!")
    print("==================================================================")


if __name__ == "__main__":
    seed_all_demo_data()
