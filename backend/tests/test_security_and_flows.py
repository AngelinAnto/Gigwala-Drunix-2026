"""
Comprehensive Security, Financial Verification, Engine, DB, KeyDB & DRUNIX Tests
Uses isolated temporary SQLite database per test module so seeded demo data is preserved.
"""

import os
import sys
import json
import time
import tempfile
import shutil
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_dir))

# Isolate test DB and force dev/simulation defaults before importing server
_tmp_dir = tempfile.mkdtemp(prefix="gigwala_test_")
os.environ["APP_ENV"] = "test"
os.environ["DB_BACKEND"] = "sqlite"
os.environ["SQLITE_DB_PATH"] = os.path.join(_tmp_dir, "test_gigwala.db")
os.environ["KEYDB_MODE"] = "memory"
os.environ["DRUNIX_MODE"] = "SIMULATION"
os.environ["GIGWALA_SECRET_KEY"] = "test_secret_key_must_be_at_least_32_characters_long_abc123"
os.environ["GIGWALA_DATA_SALT"] = "test_data_salt_for_unit_and_api_tests"
os.environ["CORS_ALLOWED_ORIGINS"] = "http://localhost:5173"

import pytest
from tornado.testing import AsyncHTTPTestCase

from app.core import database as db_mod
from app.core import keydb as keydb_mod
from app.core.security import hash_password, create_access_token
from app.drunix import adapter as drunix_mod
from app.services.document_service import cross_reconcile_statements, process_uploaded_document
from app.services.assessment_service import generate_assessment_for_worker
from app.services.loan_service import (
    submit_loan_application,
    lender_decide_application,
    confirm_repayment_payment,
    trigger_missed_repayment_workflow,
    decide_schedule_revision,
)
from app.server import make_app


def _setup_clean_db():
    db_mod.DB_PATH = os.environ["SQLITE_DB_PATH"]
    if os.path.exists(db_mod.DB_PATH):
        os.remove(db_mod.DB_PATH)
    db_mod.init_db()


def _create_user_and_profile(uid: str, email: str, role: str, name: str, pid: str = None, consent: int = 0):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    with db_mod.transaction() as conn:
        conn.execute(
            "INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at) VALUES (?, ?, ?, ?, ?, '+919876543210', 1, ?)",
            (uid, email, hash_password("TestPass123"), role, name, now),
        )
        if role == "worker" and pid:
            conn.execute(
                """
                INSERT INTO worker_profiles (
                    id, user_id, full_name, phone, city, platforms, primary_platform,
                    consent_given, consent_timestamp, consent_version, created_at, updated_at
                ) VALUES (?, ?, ?, '+919876543210', 'Bengaluru', '["Swiggy"]', 'Swiggy', ?, ?, 'DPDP-2023-v1', ?, ?)
                """,
                (pid, uid, name, consent, now if consent else None, now, now),
            )
        elif role == "lender" and pid:
            conn.execute(
                """
                INSERT INTO lender_profiles (
                    id, user_id, institution_name, institution_type, license_number, contact_email, created_at
                ) VALUES (?, ?, ?, 'Bank', 'LIC-TEST', ?, ?)
                """,
                (pid, uid, f"{name} Bank", email, now),
            )


class TestSecurityAndAPIFlows(AsyncHTTPTestCase):
    def setUp(self):
        _setup_clean_db()
        super().setUp()

    def get_app(self):
        return make_app()

    def _headers(self, token: str = None, origin: str = "http://localhost:5173"):
        h = {"Content-Type": "application/json", "Origin": origin}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    def test_public_registration_blocks_admin_and_lender_and_defaults_consent_false(self):
        # Attempt admin registration -> 403
        res_admin = self.fetch(
            "/api/auth/register",
            method="POST",
            headers=self._headers(),
            body=json.dumps({
                "email": "hacker@test.local",
                "password": "Password123",
                "name": "Bad Actor",
                "role": "admin",
            }),
        )
        assert res_admin.code == 403

        # Attempt lender self-registration -> 403
        res_lender = self.fetch(
            "/api/auth/register",
            method="POST",
            headers=self._headers(),
            body=json.dumps({
                "email": "fakebank@test.local",
                "password": "Password123",
                "name": "Fake Bank",
                "role": "lender",
            }),
        )
        assert res_lender.code == 403

        # Register worker WITHOUT explicit consent -> allowed, consent_given MUST be False
        res_worker = self.fetch(
            "/api/auth/register",
            method="POST",
            headers=self._headers(),
            body=json.dumps({
                "email": "w1@test.local",
                "password": "Password123",
                "name": "Worker One",
                "role": "worker",
            }),
        )
        assert res_worker.code == 201
        body = json.loads(res_worker.body)
        assert body["consent_given"] is False
        token = body["token"]

        # Running assessment WITHOUT consent -> 403
        res_ass = self.fetch(
            "/api/worker/assessments",
            method="POST",
            headers=self._headers(token),
            body=json.dumps({"requested_loan_inr": 10000, "requested_tenure_days": 56}),
        )
        assert res_ass.code == 403

        # Applying for loan WITHOUT consent -> 403
        res_apply = self.fetch(
            "/api/loans/apply",
            method="POST",
            headers=self._headers(token),
            body=json.dumps({"requested_amount": 10000, "requested_tenure_days": 56, "purpose": "Bike"}),
        )
        assert res_apply.code == 403

        # Grant explicit consent
        res_cns = self.fetch(
            "/api/worker/consent",
            method="POST",
            headers=self._headers(token),
            body=json.dumps({"granted": True, "consent_version": "DPDP-2023-v1"}),
        )
        assert res_cns.code == 200
        assert json.loads(res_cns.body)["consent_given"] is True

        # Now assessment succeeds (and returns E4 / missing evidence, NOT synthetic income)
        res_ass2 = self.fetch(
            "/api/worker/assessments",
            method="POST",
            headers=self._headers(token),
            body=json.dumps({"requested_loan_inr": 10000, "requested_tenure_days": 56}),
        )
        assert res_ass2.code == 201
        ass_data = json.loads(res_ass2.body)
        assert ass_data["evidence_grade"] == "E4"
        assert ass_data["capacity_band"] == "C5_NOT_SERVICEABLE"

        # Withdraw consent -> subsequent assessment blocked with 403
        res_revoke = self.fetch(
            "/api/worker/consent",
            method="POST",
            headers=self._headers(token),
            body=json.dumps({"granted": False}),
        )
        assert res_revoke.code == 200
        res_ass3 = self.fetch(
            "/api/worker/assessments",
            method="POST",
            headers=self._headers(token),
            body=json.dumps({"requested_loan_inr": 10000, "requested_tenure_days": 56}),
        )
        assert res_ass3.code == 403

    def test_cors_header_not_wildcard(self):
        res = self.fetch("/api/health", headers={"Origin": "http://localhost:5173"})
        assert res.code == 200
        assert res.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"

        res_bad = self.fetch("/api/health", headers={"Origin": "https://evil.example.com"})
        assert res_bad.headers.get("Access-Control-Allow-Origin") != "*"
        assert res_bad.headers.get("Access-Control-Allow-Origin") != "https://evil.example.com"

    def test_idor_worker_ownership_and_lender_authorization(self):
        _create_user_and_profile("u_w1", "w1@x.demo", "worker", "Worker 1", "wp_1", consent=1)
        _create_user_and_profile("u_w2", "w2@x.demo", "worker", "Worker 2", "wp_2", consent=1)
        _create_user_and_profile("u_l1", "l1@x.demo", "lender", "Lender 1", "lp_1")
        _create_user_and_profile("u_l2", "l2@x.demo", "lender", "Lender 2", "lp_2")
        _create_user_and_profile("u_adm", "adm@x.demo", "admin", "Admin 1")

        tok_w1 = create_access_token("u_w1", "worker", "w1@x.demo", "Worker 1")
        tok_w2 = create_access_token("u_w2", "worker", "w2@x.demo", "Worker 2")
        tok_l1 = create_access_token("u_l1", "lender", "l1@x.demo", "Lender 1")
        tok_l2 = create_access_token("u_l2", "lender", "l2@x.demo", "Lender 2")
        tok_adm = create_access_token("u_adm", "admin", "adm@x.demo", "Admin 1")

        # Worker 1 generates assessment & submits loan application (assigned to lp_1)
        ass1 = generate_assessment_for_worker("wp_1", 10000.0, 56, "u_w1")
        app1 = submit_loan_application("wp_1", 10000.0, 56, "Test loan", ass1["assessment_id"])

        # Worker 2 CANNOT view Worker 1's assessment, PDF report, application, or DRUNIX verify
        assert self.fetch(f"/api/worker/assessments/{ass1['assessment_id']}", headers=self._headers(tok_w2)).code == 403
        assert self.fetch(f"/api/worker/assessments/{ass1['assessment_id']}/download-report?type=evidence", headers=self._headers(tok_w2)).code == 403
        assert self.fetch(f"/api/loans/applications/{app1['application_id']}", headers=self._headers(tok_w2)).code == 403
        assert self.fetch(f"/api/drunix/verify/{ass1['assessment_id']}", headers=self._headers(tok_w2)).code == 403

        # Worker 1 CAN view own assessment & download own report
        assert self.fetch(f"/api/worker/assessments/{ass1['assessment_id']}", headers=self._headers(tok_w1)).code == 200
        res_pdf = self.fetch(f"/api/worker/assessments/{ass1['assessment_id']}/download-report?type=evidence", headers=self._headers(tok_w1))
        assert res_pdf.code == 200
        assert res_pdf.headers.get("Content-Type") == "application/pdf"

        # Unassigned Lender 2 CANNOT read or decide Application 1
        assert self.fetch(f"/api/loans/applications/{app1['application_id']}", headers=self._headers(tok_l2)).code == 403
        assert self.fetch(
            f"/api/loans/applications/{app1['application_id']}/decision",
            method="POST",
            headers=self._headers(tok_l2),
            body=json.dumps({"decision": "approved", "principal_inr": 10000, "apr_bps": 1400, "tenure_days": 56}),
        ).code == 403

        # Admin CANNOT make lending decision (only authorized lender can!)
        assert self.fetch(
            f"/api/loans/applications/{app1['application_id']}/decision",
            method="POST",
            headers=self._headers(tok_adm),
            body=json.dumps({"decision": "approved", "principal_inr": 10000, "apr_bps": 1400, "tenure_days": 56}),
        ).code == 403

        # Assigned Lender 1 CAN approve Application 1
        res_approve = self.fetch(
            f"/api/loans/applications/{app1['application_id']}/decision",
            method="POST",
            headers=self._headers(tok_l1),
            body=json.dumps({
                "decision": "approved",
                "principal_inr": 10000,
                "apr_bps": 1400,
                "tenure_days": 56,
                "frequency": "weekly",
            }),
        )
        assert res_approve.code == 200
        loan_id = json.loads(res_approve.body)["loan_id"]

        # Schedule revision permission check: unassigned Lender 2 cannot approve revision
        inst = db_mod.execute_one("SELECT id FROM repayment_instalments WHERE loan_id = ? LIMIT 1", (loan_id,))
        rev = trigger_missed_repayment_workflow(inst["id"], "Bike repair", actor_user_id="u_w1", actor_role="worker")
        assert self.fetch(
            f"/api/repayments/revisions/{rev['revision_id']}/decide",
            method="POST",
            headers=self._headers(tok_l2),
            body=json.dumps({"decision": "approved"}),
        ).code == 403

        # Assigned Lender 1 approves revision -> version 2 active
        res_rev = self.fetch(
            f"/api/repayments/revisions/{rev['revision_id']}/decide",
            method="POST",
            headers=self._headers(tok_l1),
            body=json.dumps({"decision": "approved"}),
        )
        assert res_rev.code == 200
        assert json.loads(res_rev.body)["version"] == 2

    def test_admin_stats_and_provision_endpoint(self):
        _create_user_and_profile("u_adm2", "adm2@x.demo", "admin", "Admin 2")
        _create_user_and_profile("u_w3", "w3@x.demo", "worker", "Worker 3", "wp_3", consent=1)
        tok_adm = create_access_token("u_adm2", "admin", "adm2@x.demo", "Admin 2")
        tok_w3 = create_access_token("u_w3", "worker", "w3@x.demo", "Worker 3")

        # Worker blocked from admin stats & provisioning
        assert self.fetch("/api/admin/stats", headers=self._headers(tok_w3)).code == 403
        assert self.fetch(
            "/api/admin/users/provision",
            method="POST",
            headers=self._headers(tok_w3),
            body=json.dumps({"email": "newlender@x.demo", "password": "Password123", "role": "lender", "name": "L"}),
        ).code == 403

        # Admin stats works cleanly (no dict[0] KeyError!)
        res_stats = self.fetch("/api/admin/stats", headers=self._headers(tok_adm))
        assert res_stats.code == 200
        stats = json.loads(res_stats.body)
        assert stats["total_workers"] >= 1
        assert stats["database"]["backend"] == "sqlite"
        assert stats["database"]["is_sqlite_dev"] is True

        # Admin provisions new lender
        res_prov = self.fetch(
            "/api/admin/users/provision",
            method="POST",
            headers=self._headers(tok_adm),
            body=json.dumps({
                "email": "hdfc@x.demo",
                "password": "StrongPassword123",
                "role": "lender",
                "name": "HDFC Officer",
                "institution_name": "HDFC Bank",
            }),
        )
        assert res_prov.code == 201


def test_financial_parsing_reconciliation_duplicates_and_conflicts(tmp_path):
    _setup_clean_db()
    _create_user_and_profile("u_rec", "rec@x.demo", "worker", "Recon Worker", "wp_rec", consent=1)

    # 1. Create a valid reconciled bank statement CSV (3 months)
    bank_csv = tmp_path / "bank.csv"
    bank_csv.write_text(
        "\n".join([
            "Date,Narration,Debit,Credit,Balance,Reference",
            "01/08/2026,Opening Balance,,,1000.00,",
            "07/08/2026,IMPS/CR/SWIGGY PAYOUT,,4500.00,5500.00,REF1001",
            "14/08/2026,IMPS/CR/SWIGGY PAYOUT,,4800.00,10300.00,REF1002",
            "20/08/2026,UPI/DR/GROCERY STORE,1500.00,,8800.00,UPI01",
            "25/09/2026,IMPS/CR/ZOMATO PAYOUT,,5200.00,14000.00,REF1003",
            "15/10/2026,IMPS/CR/SWIGGY PAYOUT,,5000.00,19000.00,REF1004",
            "20/10/2026,RENT TRANSFER,4000.00,,15000.00,RENT01",
            "31/10/2026,Closing Balance,,,15000.00,",
        ]),
        encoding="utf-8",
    )

    # Bank statement ALONE -> NOT 'verified', must be 'partially_verified'
    res_bank_only = process_uploaded_document("doc_b1", "wp_rec", "bank_statement", "HDFC", str(bank_csv), "bank.csv")
    assert res_bank_only["status"] == "partially_verified"
    assert res_bank_only["reconciliation_gap"] == 0.0

    # 2. Upload payout CSV with 1 matching ref (REF1001), 1 supporting date+amount (no ref, matches 14/08 4800), 1 unmatched
    payout_csv = tmp_path / "payouts.csv"
    payout_csv.write_text(
        "\n".join([
            "date,platform,slip_no,net_payout,bank_ref",
            "07/08/2026,PLAT_SWIGGY,FA001,4500.00,REF1001",
            "14/08/2026,PLAT_SWIGGY,FA002,4800.00,",
            "29/10/2026,PLAT_SWIGGY,FA003,6000.00,REF9999",
        ]),
        encoding="utf-8",
    )
    res_p1 = process_uploaded_document("doc_p1", "wp_rec", "platform_payout", "Swiggy", str(payout_csv), "payouts.csv")
    assert res_p1["status"] == "partially_verified"
    assert res_p1["details"]["matched_settlements"] == 2
    assert res_p1["details"]["supporting_matches"] == 1
    assert res_p1["unmatched_count"] == 1

    # 3. Duplicate payout detection
    dup_csv = tmp_path / "dup_payouts.csv"
    dup_csv.write_text(
        "\n".join([
            "date,platform,slip_no,net_payout,bank_ref",
            "07/08/2026,PLAT_SWIGGY,FA001,4500.00,REF1001",
        ]),
        encoding="utf-8",
    )
    res_dup = process_uploaded_document("doc_p2", "wp_rec", "platform_payout", "Swiggy", str(dup_csv), "dup_payouts.csv")
    assert res_dup["status"] == "duplicate"
    assert res_dup["duplicate_count"] >= 1

    # 4. Conflicting payout amount for same reference
    conflict_csv = tmp_path / "conflict_payouts.csv"
    conflict_csv.write_text(
        "\n".join([
            "date,platform,slip_no,net_payout,bank_ref",
            "25/09/2026,PLAT_ZOMATO,FA099,9999.00,REF1003",
        ]),
        encoding="utf-8",
    )
    res_conf = process_uploaded_document("doc_p3", "wp_rec", "platform_payout", "Zomato", str(conflict_csv), "conflict_payouts.csv")
    assert res_conf["status"] == "conflicting"
    assert res_conf["conflicting_count"] >= 1

    # 5. Bad bank balance math -> reconciliation_failed
    bad_bank = tmp_path / "bad_bank.csv"
    bad_bank.write_text(
        "\n".join([
            "Date,Narration,Debit,Credit,Balance,Reference",
            "01/08/2026,Opening Balance,,,1000.00,",
            "07/08/2026,Credit,,2000.00,3000.00,REF_X",
            "31/08/2026,Closing Balance,,,9000.00,",
        ]),
        encoding="utf-8",
    )
    res_bad = process_uploaded_document("doc_bad", "wp_rec", "bank_statement", "SBI", str(bad_bank), "bad_bank.csv")
    assert res_bad["status"] == "reconciliation_failed"
    assert res_bad["reconciliation_gap"] == 6000.0


def test_real_selvi_demo_pdfs_reconcile_and_score_through_engine():
    _setup_clean_db()
    _create_user_and_profile("u_selvi_t", "selvi_t@x.demo", "worker", "Selvi T", "wp_selvi_t", consent=1)

    bank_pdf = backend_dir / "data" / "demo_docs" / "Selvi_R" / "selvi_account_statement_aug-oct2026.pdf"
    slip_pdf = backend_dir / "data" / "demo_docs" / "Selvi_R" / "selvi_platform_payout_slips_aug-oct2026.pdf"
    assert bank_pdf.exists() and slip_pdf.exists()

    r1 = process_uploaded_document("doc_sb", "wp_selvi_t", "bank_statement", "Bank", str(bank_pdf), bank_pdf.name)
    assert r1["reconciliation_gap"] <= 1.0

    r2 = process_uploaded_document("doc_sp", "wp_selvi_t", "platform_payout", "Swiggy", str(slip_pdf), slip_pdf.name)
    assert r2["details"]["matched_settlements"] > 0
    assert r2["verified_share"] > 0.5

    ass = generate_assessment_for_worker("wp_selvi_t", 15000.0, 84, "u_selvi_t")
    assert ass["evidence_grade"] in ("E1", "E2")
    assert ass["reconciliation_summary"]["verified_income_inr"] > 0


def test_keydb_ttl_expiration_and_no_silent_fallback():
    key = "gw:test:ttl_item"
    keydb_mod.set_transient_json(key, {"secret_ref": "abc"}, ttl_seconds=1)
    assert keydb_mod.get_transient_json(key) == {"secret_ref": "abc"}
    time.sleep(1.15)
    assert keydb_mod.get_transient_json(key) is None

    # Enforce KEYDB_MODE=keydb never silently falls back to memory when unreachable
    orig_mode = os.environ.get("KEYDB_MODE")
    orig_port = os.environ.get("KEYDB_PORT")
    try:
        os.environ["KEYDB_MODE"] = "keydb"
        os.environ["KEYDB_PORT"] = "59999"
        keydb_mod.reset_keydb_client()
        with pytest.raises(keydb_mod.KeyDBUnavailableError):
            keydb_mod.set_transient_json("gw:test:fail", {"a": 1}, ttl_seconds=10)
    finally:
        if orig_mode is not None:
            os.environ["KEYDB_MODE"] = orig_mode
        if orig_port is not None:
            os.environ["KEYDB_PORT"] = orig_port
        else:
            os.environ.pop("KEYDB_PORT", None)
        keydb_mod.reset_keydb_client()


def test_yugabytedb_placeholder_translation_and_no_silent_fallback():
    sql = "INSERT INTO t (a, b) VALUES (?, ?) /* '?' */"
    converted = db_mod._convert_qmark_to_pyformat(sql)
    assert converted == "INSERT INTO t (a, b) VALUES (%s, %s) /* '?' */"

    sql_lit = "SELECT * FROM users WHERE note = 'why?' AND id = ?"
    assert db_mod._convert_qmark_to_pyformat(sql_lit) == "SELECT * FROM users WHERE note = 'why?' AND id = %s"

    # Enforce DB_BACKEND=yugabyte never silently falls back to sqlite when unreachable
    orig_backend = os.environ.get("DB_BACKEND")
    orig_port = os.environ.get("YB_PORT")
    try:
        os.environ["DB_BACKEND"] = "yugabyte"
        os.environ["YB_PORT"] = "59998"
        db_mod.reset_yb_pool()
        with pytest.raises(db_mod.DatabaseUnavailableError):
            db_mod.get_db_connection()
    finally:
        if orig_backend is not None:
            os.environ["DB_BACKEND"] = orig_backend
        if orig_port is not None:
            os.environ["YB_PORT"] = orig_port
        else:
            os.environ.pop("YB_PORT", None)
        db_mod.reset_yb_pool()


def test_drunix_real_network_fails_honestly_never_fakes_committed():
    _setup_clean_db()
    payload = {
        "assessmentId": "GWA-REAL-FAIL-TEST",
        "workerHash": "1" * 64,
        "featureSetVersion": "layerB/v2.1",
        "modelVersion": "gigwala-gai/1.0.0",
        "policyVersion": "policy/v1.1.0",
        "featureDigest": "2" * 64,
        "observationStart": "2026-08-01",
        "observationEnd": "2026-11-01",
        "requestedLoanPaise": "1000000",
        "requestedTenureDays": 56,
        "gaiThousandths": 70000,
        "affordabilityBand": "C2_ADEQUATE",
        "capacityBandPerCapita": "C1_STRONG",
        "evidenceGrade": "E1",
        "routing": "PROCEED_TO_LENDER_UNDERWRITING",
        "flags": ["COMPLETE"],
        "reasonCodes": ["OK"],
        "createdAt": "2026-11-01T23:59:59+05:30",
    }

    orig_mode = os.environ.get("DRUNIX_MODE")
    orig_ep = os.environ.get("DRUNIX_PEER_ENDPOINT")
    try:
        os.environ["DRUNIX_MODE"] = "REAL_NETWORK"
        os.environ["DRUNIX_PEER_ENDPOINT"] = "127.0.0.1:59997"
        with pytest.raises(drunix_mod.DrunixNetworkError):
            drunix_mod.anchor_assessment(payload)

        # Must record 'failed' (NEVER 'committed')
        row = db_mod.execute_one("SELECT status, network_mode, error_message FROM drunix_ledger WHERE assessment_id = ?", ("GWA-REAL-FAIL-TEST",))
        assert row is not None
        assert row["status"] == "failed"
        assert row["network_mode"] == "REAL_NETWORK"
        assert row["error_message"]

        # Health endpoint reports disconnected cleanly
        health = drunix_mod.check_drunix_health()
        assert health["mode"] == "REAL_NETWORK"
        assert health["connected"] is False
    finally:
        if orig_mode is not None:
            os.environ["DRUNIX_MODE"] = orig_mode
        if orig_ep is not None:
            os.environ["DRUNIX_PEER_ENDPOINT"] = orig_ep
        else:
            os.environ.pop("DRUNIX_PEER_ENDPOINT", None)


class TestAuthRoleParityAndProvisioning(AsyncHTTPTestCase):
    def get_app(self):
        return make_app()

    def setUp(self):
        super().setUp()
        _setup_clean_db()

    def _headers(self, token, extra=None):
        h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        if extra:
            h.update(extra)
        return h

    def test_jwt_rejected_when_db_role_changed(self):
        _create_user_and_profile("u_demote", "demote@x.demo", "admin", "Demoted Admin")
        tok_admin = create_access_token("u_demote", "admin", "demote@x.demo", "Demoted Admin")

        # Token works while DB role matches JWT role
        assert self.fetch("/api/admin/stats", headers=self._headers(tok_admin)).code == 200

        # Demote user in DB -> stale admin JWT must be rejected with 401 & audited
        with db_mod.transaction() as conn:
            conn.execute("UPDATE users SET role = 'worker' WHERE id = 'u_demote'")

        res = self.fetch("/api/admin/stats", headers=self._headers(tok_admin))
        assert res.code == 401
        audit = db_mod.execute_one(
            "SELECT action FROM audit_logs WHERE entity_id = 'u_demote' AND action = 'TOKEN_ROLE_MISMATCH_REJECTED'"
        )
        assert audit is not None

    def test_admin_http_provisioning_requires_provision_token(self):
        _create_user_and_profile("u_sup_adm", "supadm@x.demo", "admin", "Super Admin")
        tok_adm = create_access_token("u_sup_adm", "admin", "supadm@x.demo", "Super Admin")

        orig_tok = os.environ.get("ADMIN_PROVISION_TOKEN")
        try:
            os.environ["ADMIN_PROVISION_TOKEN"] = "secure_admin_provision_token_min_24_chars"

            # Missing X-Admin-Provision-Token header -> 403 + audited denial
            res_deny = self.fetch(
                "/api/admin/users/provision",
                method="POST",
                headers=self._headers(tok_adm),
                body=json.dumps({
                    "email": "newadm@x.demo",
                    "password": "StrongPassword123!",
                    "role": "admin",
                    "name": "New Admin",
                }),
            )
            assert res_deny.code == 403
            denied_log = db_mod.execute_one(
                "SELECT action FROM audit_logs WHERE action = 'ADMIN_PROVISION_DENIED'"
            )
            assert denied_log is not None

            # Valid X-Admin-Provision-Token header -> 201
            res_ok = self.fetch(
                "/api/admin/users/provision",
                method="POST",
                headers=self._headers(tok_adm, {"X-Admin-Provision-Token": os.environ["ADMIN_PROVISION_TOKEN"]}),
                body=json.dumps({
                    "email": "newadm@x.demo",
                    "password": "StrongPassword123!",
                    "role": "admin",
                    "name": "New Admin",
                }),
            )
            assert res_ok.code == 201
        finally:
            if orig_tok is not None:
                os.environ["ADMIN_PROVISION_TOKEN"] = orig_tok
            else:
                os.environ.pop("ADMIN_PROVISION_TOKEN", None)


def test_provision_cli_rejects_password_flag():
    import subprocess
    script_path = backend_dir / "scripts" / "provision_user.py"
    proc = subprocess.run(
        [sys.executable, str(script_path), "--email", "a@b.c", "--role", "admin", "--name", "A", "--password", "leak"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "unrecognized arguments: --password" in proc.stderr


def test_data_salt_no_file_fallback_and_production_requirement(tmp_path):
    from app.core import config as cfg_mod

    orig_salt = os.environ.get("GIGWALA_DATA_SALT")
    orig_prod = cfg_mod.IS_PRODUCTION
    orig_eph = cfg_mod._DEV_EPHEMERAL_SALT
    try:
        # Even if a .salt file existed, load_data_salt must ignore files and check env/production rules
        fake_salt = tmp_path / ".salt"
        fake_salt.write_text("file_salt_should_never_be_used", encoding="utf-8")

        os.environ.pop("GIGWALA_DATA_SALT", None)
        cfg_mod.IS_PRODUCTION = True
        with pytest.raises(RuntimeError):
            cfg_mod.load_data_salt()

        os.environ["GIGWALA_DATA_SALT"] = "CHANGE_ME_SALT_FOR_PSEUDONYMOUS_WORKER_HASHES"
        with pytest.raises(RuntimeError):
            cfg_mod.load_data_salt()

        os.environ["GIGWALA_DATA_SALT"] = "valid_production_salt_123456"
        assert cfg_mod.load_data_salt() == "valid_production_salt_123456"
    finally:
        cfg_mod.IS_PRODUCTION = orig_prod
        cfg_mod._DEV_EPHEMERAL_SALT = orig_eph
        if orig_salt is not None:
            os.environ["GIGWALA_DATA_SALT"] = orig_salt
        else:
            os.environ.pop("GIGWALA_DATA_SALT", None)


def test_drunix_separates_local_audit_digest_and_pdc_hash():
    _setup_clean_db()
    payload = {
        "assessmentId": "GWA-DIGEST-SEP-01",
        "workerHash": "a" * 64,
        "featureSetVersion": "layerB/v2.1",
        "modelVersion": "gigwala-gai/1.0.0",
        "policyVersion": "policy/v1.1.0",
        "featureDigest": "b" * 64,
        "observationStart": "2026-08-01",
        "observationEnd": "2026-11-01",
        "requestedLoanPaise": "1000000",
        "requestedTenureDays": 56,
        "gaiThousandths": 72500,
        "affordabilityBand": "C2_ADEQUATE",
        "capacityBandPerCapita": "C1_STRONG",
        "evidenceGrade": "E1",
        "routing": "PROCEED_TO_LENDER_UNDERWRITING",
        "flags": ["COMPLETE"],
        "reasonCodes": ["OK"],
        "createdAt": "2026-11-01T23:59:59+05:30",
    }
    res = drunix_mod.anchor_assessment(payload)
    assert res["status"] == "simulated"
    assert res["blockHash"] is None
    assert len(res["localAuditDigest"]) == 64

    pdc_res = drunix_mod.anchor_private_evidence(
        assessment_id="GWA-DIGEST-SEP-01",
        worker_hash="a" * 64,
        evidence_metadata={"evidenceGrade": "E1", "docCount": 2},
    )
    assert len(pdc_res["pdcHash"]) == 64
    row = db_mod.execute_one(
        "SELECT block_hash, local_audit_digest, pdc_evidence_hash FROM drunix_ledger WHERE assessment_id = ?",
        ("GWA-DIGEST-SEP-01",),
    )
    assert row["block_hash"] == ""
    assert row["local_audit_digest"] == res["localAuditDigest"]
    assert row["pdc_evidence_hash"] == pdc_res["pdcHash"]


def test_sqlite_migration_idempotent_upsert_verify_and_rollback(tmp_path):
    import sqlite3
    from scripts.migrate_sqlite_to_yugabyte import migrate_sqlite_to_yugabyte

    src_path = str(tmp_path / "src.db")
    dst_path = str(tmp_path / "dst.db")

    orig_db_path = db_mod.DB_PATH
    try:
        # Initialize both SQLite schemas cleanly via app schema
        for p in (src_path, dst_path):
            db_mod.DB_PATH = p
            db_mod.init_db()

        db_mod.DB_PATH = src_path
        _create_user_and_profile("u_mig1", "mig1@x.demo", "worker", "Mig User 1", "wp_mig1", consent=1)

        def _open_dst():
            raw = sqlite3.connect(dst_path)
            raw.row_factory = sqlite3.Row
            return db_mod._ConnectionWrapper(raw, "sqlite")

        # 1. Initial migration
        dst1 = _open_dst()
        try:
            res1 = migrate_sqlite_to_yugabyte(src_path, on_conflict="skip", inject_dst_conn=dst1)
            assert res1["users"]["source_count"] == 1
            assert res1["users"]["dest_after"] == 1
            assert res1["users"]["count_verified"] is True
            assert res1["worker_profiles"]["verified_records"] == 1
        finally:
            dst1.close()

        # 2. Repeat execution with on_conflict='skip' skips duplicates idempotently
        dst2 = _open_dst()
        try:
            res2 = migrate_sqlite_to_yugabyte(src_path, on_conflict="skip", inject_dst_conn=dst2)
            assert res2["users"]["dest_before"] == 1
            assert res2["users"]["dest_after"] == 1
            assert res2["users"]["skipped_duplicates"] == 1
        finally:
            dst2.close()

        # 3. Modify source name & run upsert -> destination updated and verified
        with sqlite3.connect(src_path) as sconn:
            sconn.execute("UPDATE users SET name = 'Mig User Updated' WHERE id = 'u_mig1'")
            sconn.commit()
        dst3 = _open_dst()
        try:
            res3 = migrate_sqlite_to_yugabyte(src_path, on_conflict="upsert", inject_dst_conn=dst3)
            assert res3["users"]["verified_records"] == 1
            assert res3["users"]["count_verified"] is True
        finally:
            dst3.close()
        with sqlite3.connect(dst_path) as dconn:
            name_val = dconn.execute("SELECT name FROM users WHERE id = 'u_mig1'").fetchone()[0]
            assert name_val == "Mig User Updated"

        # 4. Rollback safety when error occurs mid-migration (drop destination worker_profiles table to trigger error)
        with sqlite3.connect(src_path) as sconn:
            sconn.execute(
                "INSERT INTO users (id, email, password_hash, role, name, phone, is_active, created_at) "
                "VALUES ('u_mig2', 'mig2@x.demo', 'h', 'worker', 'Mig 2', '+9111', 1, '2026-11-01')"
            )
            sconn.commit()
        with sqlite3.connect(dst_path) as dconn:
            dconn.execute("DROP TABLE worker_profiles")
            dconn.commit()
        dst4 = _open_dst()
        try:
            with pytest.raises(Exception):
                migrate_sqlite_to_yugabyte(src_path, on_conflict="skip", inject_dst_conn=dst4)
        finally:
            dst4.close()
        with sqlite3.connect(dst_path) as dconn:
            cnt = dconn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            assert cnt == 1  # u_mig2 rolled back atomically!
    finally:
        db_mod.DB_PATH = orig_db_path
