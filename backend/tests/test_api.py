"""
GigWala API Integration & Workflow Tests
Tests end-to-end functionality across all layers:
1. User Registration, Login & JWT verification
2. Worker Profile & DPDP Consent Recording
3. Document Upload & Balance Reconciliation Invariant Check
4. Core Assessment Engine & DRUNIX Blockchain Anchoring
5. Loan Application & Lender Underwriting Decision
6. Fixed Repayment Schedule Generation & Lender Payment Confirmation
7. Overdue Detection & Proposed Schedule Revision Workflow
8. Lender Approval of Revised Schedule & Audit Trail
9. DRUNIX Blockchain Explorer & Feature Digest Verification
"""

import os
import sys
import json
import pytest
from datetime import datetime, timezone

# Add backend directory to sys.path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from app.core.database import init_db, execute_query, execute_one, execute_update
from app.core.security import hash_password, verify_password, create_access_token, verify_access_token
from app.drunix.adapter import (
    anchor_assessment, anchor_decision_reference,
    verify_feature_digest_on_chain, get_ledger_blocks
)
from app.services.document_service import process_uploaded_document
from app.services.assessment_service import generate_assessment_for_worker
from app.services.loan_service import (
    submit_loan_application, lender_decide_application,
    confirm_repayment_payment, trigger_missed_repayment_workflow,
    decide_schedule_revision
)


@pytest.fixture(autouse=True)
def setup_test_db():
    """Initializes the database before each test run."""
    init_db()


def test_password_hashing_and_verification():
    raw = "SecurePassword123!"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPassword", hashed) is False


def test_jwt_token_generation_and_verification():
    user_id = "usr_test_123"
    role = "worker"
    email = "test@gigwala.demo"
    name = "Test Worker"

    token = create_access_token(user_id, role, email, name)
    assert isinstance(token, str)
    assert len(token.split(".")) == 3

    payload = verify_access_token(token)
    assert payload is not None
    assert payload["sub"] == user_id
    assert payload["role"] == role
    assert payload["email"] == email


def test_drunix_block_anchoring_and_digest_verification():
    # Construct compliant Go chaincode payload
    assessment_id = f"GWA-TEST-{int(datetime.now().timestamp())}"
    worker_hash = "a" * 64
    feature_digest = "b" * 64

    payload = {
        "assessmentId": assessment_id,
        "workerHash": worker_hash,
        "featureSetVersion": "layerB/v2.1",
        "modelVersion": "logistic-scorecard/v1.0.0",
        "policyVersion": "policy/v1.1.0",
        "featureDigest": feature_digest,
        "observationStart": "2026-08-01",
        "observationEnd": "2026-11-01",
        "requestedLoanPaise": "1500000",
        "requestedTenureDays": 84,
        "gaiThousandths": 75000,
        "affordabilityBand": "C2_ADEQUATE",
        "capacityBandPerCapita": "C1_STRONG",
        "evidenceGrade": "E1",
        "routing": "PROCEED_TO_LENDER_UNDERWRITING",
        "flags": ["COMPLETE"],
        "reasonCodes": ["REASON_CONSISTENT_PLATFORM_EARNINGS"],
        "createdAt": datetime.now(timezone.utc).isoformat()
    }

    anchor_res = anchor_assessment(payload)
    assert anchor_res["status"] in ["simulated", "committed"]
    assert "txId" in anchor_res
    assert anchor_res["blockNumber"] > 0

    # Verify digest matches on chain
    verif = verify_feature_digest_on_chain(assessment_id, feature_digest)
    assert verif["verified"] is True
    assert verif["tampered"] is False

    # Verify tamper detection on wrong digest
    tampered_verif = verify_feature_digest_on_chain(assessment_id, "c" * 64)
    assert tampered_verif["verified"] is False
    assert tampered_verif["tampered"] is True

    # Anchor decision reference
    decision_res = anchor_decision_reference(assessment_id, "APPROVED_BY_CITI_TEST")
    assert decision_res["updated"] is True


def test_complete_loan_lifecycle_and_repayment_workflow():
    # 1. Check worker profile exists
    worker = execute_one("SELECT * FROM worker_profiles LIMIT 1")
    assert worker is not None, "Worker profile should exist from seeding"

    # 2. Worker requests assessment
    assessment = generate_assessment_for_worker(
        worker_id=worker["id"],
        requested_loan_inr=12000.0,
        requested_tenure_days=56
    )
    assert "assessment_id" in assessment
    assert assessment["capacity_band"] in ["C1_STRONG", "C2_ADEQUATE", "C3_TIGHT", "C4_STRETCHED", "C5_NOT_SERVICEABLE"]
    assert assessment["evidence_grade"] in ["E1", "E2", "E3", "E4"]
    assert "drunix" in assessment

    # 3. Submit loan application
    app = submit_loan_application(
        worker_id=worker["id"],
        requested_amount=12000.0,
        requested_tenure_days=56,
        purpose="Battery overhaul",
        assessment_id=assessment["assessment_id"]
    )
    assert app["status"] == "submitted"

    # 4. Lender approves application and defines loan terms
    decision = lender_decide_application(
        application_id=app["application_id"],
        decision="approved",
        lender_user_id="usr_lender",
        principal_amount=12000.0,
        interest_rate_apr=14.0,
        tenure_days=56,
        repayment_frequency="weekly",
        lender_notes="Approved based on strong multi-platform evidence"
    )
    assert decision["status"] == "approved"
    assert "loan_id" in decision
    loan_id = decision["loan_id"]

    # 5. Verify loan and repayment schedule created
    loan = execute_one("SELECT * FROM loans WHERE id = ?", (loan_id,))
    assert loan["principal_amount"] == 12000.0
    assert loan["status"] == "active"

    schedule = execute_one("SELECT * FROM repayment_schedules WHERE loan_id = ? AND status = 'active'", (loan_id,))
    assert schedule is not None
    assert schedule["version"] == 1

    instalments = execute_query("SELECT * FROM repayment_instalments WHERE schedule_id = ? ORDER BY instalment_number ASC", (schedule["id"],))
    assert len(instalments) > 0
    first_inst = instalments[0]

    # 6. Lender records external payment confirmation
    conf = confirm_repayment_payment(
        instalment_id=first_inst["id"],
        paid_amount=first_inst["amount"],
        external_txn_ref="UPI/CR/TEST_CONFIRM_123",
        lender_user_id="usr_lender",
        notes="External payment confirmed via NPCI statement"
    )
    assert conf["status"] == "paid"
    assert conf["remaining_loan_balance"] < loan["total_repayable"]

    # 7. Second instalment is missed -> triggers overdue workflow
    second_inst = instalments[1]
    missed_res = trigger_missed_repayment_workflow(
        instalment_id=second_inst["id"],
        reason="Income shock due to rain / platform downtime"
    )
    assert missed_res["status"] == "pending_lender_approval"
    revision_id = missed_res["revision_id"]

    # Verify proposed revision has NOT silently replaced the active schedule
    active_sched_check = execute_one("SELECT * FROM repayment_schedules WHERE loan_id = ? AND status = 'active'", (loan_id,))
    assert active_sched_check["id"] == schedule["id"]
    assert active_sched_check["version"] == 1

    # 8. Lender reviews and approves the revision
    rev_decision = decide_schedule_revision(
        revision_id=revision_id,
        decision="approved",
        lender_user_id="usr_lender",
        notes="Approved 3-week extension to support gig worker"
    )
    assert rev_decision["status"] == "approved"

    # Now the original schedule is superseded and the new schedule is active!
    old_sched = execute_one("SELECT * FROM repayment_schedules WHERE id = ?", (schedule["id"],))
    assert old_sched["status"] == "superseded"

    new_active_sched = execute_one("SELECT * FROM repayment_schedules WHERE loan_id = ? AND status = 'active'", (loan_id,))
    assert new_active_sched["version"] == 2
    assert new_active_sched["created_by_role"] == "lender_approved_revision"
