"""
GigWala Loan & Repayment Service
Enforces:
- Worker DPDP consent check prior to application submission.
- Strict lender authorization: only the assigned lender can decide applications,
  confirm external repayments, or approve/reject repayment schedule revisions.
- GigWala never moves, collects, or holds funds; payment confirmations are explicitly
  recorded as lender-attested external payment confirmations.
- Proposed schedule revisions cannot replace active schedules without lender approval.
"""

import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from app.core.database import (
    execute_one,
    record_audit,
    create_notification,
    transaction,
)
from app.drunix.adapter import anchor_decision_reference, DrunixNetworkError

logger = logging.getLogger("gigwala.loan_service")


def submit_loan_application(
    worker_id: str,
    requested_amount: float,
    requested_tenure_days: int,
    purpose: str,
    assessment_id: Optional[str] = None,
) -> Dict[str, Any]:
    if requested_amount <= 0 or requested_amount > 500000:
        raise ValueError("Requested loan amount must be between ₹1 and ₹5,00,000")
    if requested_tenure_days < 7 or requested_tenure_days > 730:
        raise ValueError("Requested tenure must be between 7 and 730 days")

    worker = execute_one("SELECT * FROM worker_profiles WHERE id = ?", (worker_id,))
    if not worker:
        raise ValueError("Worker profile not found")
    if not worker.get("consent_given"):
        raise PermissionError("Explicit DPDP consent is required before submitting a loan application")

    if not assessment_id:
        latest_ass = execute_one(
            "SELECT id FROM assessments WHERE worker_id = ? ORDER BY created_at DESC LIMIT 1",
            (worker_id,),
        )
        if latest_ass:
            assessment_id = latest_ass["id"]
    else:
        ass = execute_one("SELECT id, worker_id FROM assessments WHERE id = ?", (assessment_id,))
        if not ass or ass["worker_id"] != worker_id:
            raise PermissionError("Referenced assessment does not belong to this worker")

    lender = execute_one("SELECT id FROM lender_profiles ORDER BY created_at ASC LIMIT 1")
    lender_id = lender["id"] if lender else None

    app_id = f"app_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).isoformat()

    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO loan_applications (
                id, worker_id, assessment_id, requested_amount,
                requested_tenure_days, purpose, status, assigned_lender_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'submitted', ?, ?, ?)
            """,
            (
                app_id,
                worker_id,
                assessment_id,
                requested_amount,
                requested_tenure_days,
                purpose,
                lender_id,
                now,
                now,
            ),
        )

    record_audit(
        action="LOAN_APPLICATION_SUBMITTED",
        entity_type="loan_applications",
        entity_id=app_id,
        details={
            "requestedAmount": requested_amount,
            "tenureDays": requested_tenure_days,
            "assignedLenderId": lender_id,
        },
        user_id=worker["user_id"],
        role="worker",
    )

    create_notification(
        user_id=worker["user_id"],
        title="Application Submitted",
        message=f"Loan application for ₹{requested_amount:,.2f} submitted to partner lender for underwriting.",
        notif_type="info",
        link="/worker/dashboard",
    )

    return {
        "application_id": app_id,
        "status": "submitted",
        "assigned_lender_id": lender_id,
        "created_at": now,
    }


def _require_authorized_lender(lender_user_id: str, expected_lender_id: Optional[str]) -> Dict[str, Any]:
    lender = execute_one("SELECT * FROM lender_profiles WHERE user_id = ?", (lender_user_id,))
    if not lender:
        raise PermissionError("No lender profile registered for this account")
    if expected_lender_id and lender["id"] != expected_lender_id:
        raise PermissionError("You are not the assigned lender authorized for this record")
    return lender


def lender_decide_application(
    application_id: str,
    decision: str,
    lender_user_id: str,
    principal_amount: Optional[float] = None,
    interest_rate_apr: Optional[float] = None,
    tenure_days: Optional[int] = None,
    repayment_frequency: str = "weekly",
    num_instalments: Optional[int] = None,
    instalment_amount_override: Optional[float] = None,
    disbursement_ref: Optional[str] = None,
    lender_notes: Optional[str] = None,
    decision_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Assigned lender approves or rejects a loan application."""
    now = datetime.now(timezone.utc).isoformat()
    app = execute_one("SELECT * FROM loan_applications WHERE id = ?", (application_id,))
    if not app:
        raise ValueError(f"Application {application_id} not found")

    if app["status"] in ("approved", "rejected", "active", "completed", "cancelled"):
        raise ValueError(f"Application {application_id} already has terminal decision status '{app['status']}'")

    lender = _require_authorized_lender(lender_user_id, app.get("assigned_lender_id"))
    lender_id = lender["id"]

    drunix_status = "skipped"
    drunix_error = None

    if decision == "rejected":
        reason_text = decision_reason or "Does not meet lender debt-service criteria"
        with transaction() as conn:
            conn.execute(
                """
                UPDATE loan_applications SET
                    status = 'rejected',
                    assigned_lender_id = ?,
                    lender_notes = ?,
                    decision_reason = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (lender_id, lender_notes, reason_text, now, application_id),
            )

        if app.get("assessment_id"):
            try:
                anchor_decision_reference(app["assessment_id"], f"REJECTED: {reason_text}")
                drunix_status = "anchored"
            except (DrunixNetworkError, ValueError) as exc:
                drunix_status = "failed"
                drunix_error = str(exc)

        record_audit(
            action="LOAN_REJECTED",
            entity_type="loan_applications",
            entity_id=application_id,
            details={"reason": reason_text, "lenderId": lender_id, "drunixDecision": drunix_status},
            user_id=lender_user_id,
            role="lender",
        )

        worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (app["worker_id"],))
        if worker:
            create_notification(
                user_id=worker["user_id"],
                title="Loan Application Update",
                message=f"Your loan application was declined by the lender. Reason: {reason_text}",
                notif_type="warning",
            )

        return {
            "application_id": application_id,
            "status": "rejected",
            "decided_at": now,
            "drunix_decision": drunix_status,
            "drunix_error": drunix_error,
        }

    elif decision == "approved":
        principal = float(principal_amount or app["requested_amount"])
        rate = float(interest_rate_apr if interest_rate_apr is not None else 14.0)
        tenure = int(tenure_days or app["requested_tenure_days"])
        freq = repayment_frequency if repayment_frequency in ("weekly", "monthly") else "weekly"

        if principal <= 0 or rate < 0 or tenure <= 0:
            raise ValueError("Invalid approved loan terms (principal, APR, and tenure must be positive)")

        interest_amount = principal * (rate / 100.0) * (tenure / 365.0)
        total_repayable = round(principal + interest_amount, 2)

        interval_days = 7 if freq == "weekly" else 30
        total_instalments = int(num_instalments) if (num_instalments and int(num_instalments) > 0) else max(1, tenure // interval_days)
        instalment_amt = (
            round(float(instalment_amount_override), 2)
            if (instalment_amount_override and float(instalment_amount_override) > 0)
            else round(total_repayable / total_instalments, 2)
        )
        if instalment_amount_override and float(instalment_amount_override) > 0:
            total_repayable = round(instalment_amt * total_instalments, 2)

        principal_per_inst = round(principal / total_instalments, 2)
        interest_per_inst = round((total_repayable - principal) / total_instalments, 2)

        loan_id = f"loan_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"
        disb_ref = (disbursement_ref or "").strip() or f"EXT_DISB_{int(datetime.now().timestamp() * 1000)}"
        first_due_date = (datetime.now() + timedelta(days=interval_days)).strftime("%Y-%m-%d")

        with transaction() as conn:
            conn.execute(
                """
                UPDATE loan_applications SET
                    status = 'approved',
                    assigned_lender_id = ?,
                    lender_notes = ?,
                    decision_reason = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (lender_id, lender_notes, decision_reason or "Approved by lender under credit policy", now, application_id),
            )

            conn.execute(
                """
                INSERT INTO loans (
                    id, application_id, worker_id, lender_id,
                    principal_amount, interest_rate_apr, tenure_days,
                    repayment_frequency, total_instalments, instalment_amount,
                    total_repayable, outstanding_balance, total_paid,
                    status, disbursed_at, external_disbursement_ref,
                    next_due_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, 'active', ?, ?, ?, ?)
                """,
                (
                    loan_id, application_id, app["worker_id"], lender_id,
                    principal, rate, tenure, freq, total_instalments,
                    instalment_amt, total_repayable, total_repayable,
                    now, disb_ref, first_due_date, now,
                ),
            )

            schedule_id = f"sched_{loan_id}_v1"
            conn.execute(
                """
                INSERT INTO repayment_schedules (
                    id, loan_id, version, status, created_by_role,
                    reason, proposed_at, decided_at, decided_by_user_id, created_at
                ) VALUES (?, ?, 1, 'active', 'lender', 'Original lender approved terms', ?, ?, ?, ?)
                """,
                (schedule_id, loan_id, now, now, lender_user_id, now),
            )

            start_date = datetime.now()
            for i in range(1, total_instalments + 1):
                inst_id = f"inst_{schedule_id}_{i}"
                due = (start_date + timedelta(days=i * interval_days)).strftime("%Y-%m-%d")
                conn.execute(
                    """
                    INSERT INTO repayment_instalments (
                        id, schedule_id, loan_id, instalment_number,
                        due_date, amount, principal_component, interest_component,
                        status, paid_amount, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0.0, ?)
                    """,
                    (
                        inst_id, schedule_id, loan_id, i, due, instalment_amt,
                        principal_per_inst, interest_per_inst, now,
                    ),
                )

        if app.get("assessment_id"):
            try:
                anchor_decision_reference(app["assessment_id"], f"APPROVED: Loan {loan_id}, Principal INR {principal:.2f}, Ref: {disb_ref}")
                drunix_status = "anchored"
            except (DrunixNetworkError, ValueError) as exc:
                drunix_status = "failed"
                drunix_error = str(exc)

        record_audit(
            action="LOAN_APPROVED",
            entity_type="loans",
            entity_id=loan_id,
            details={
                "applicationId": application_id,
                "lenderId": lender_id,
                "principal": principal,
                "tenureDays": tenure,
                "instalments": total_instalments,
                "drunixDecision": drunix_status,
            },
            user_id=lender_user_id,
            role="lender",
        )

        worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (app["worker_id"],))
        if worker:
            create_notification(
                user_id=worker["user_id"],
                title="Loan Approved (External Disbursement Recorded)",
                message=(
                    f"Lender approved ₹{principal:,.2f} (ref: {disb_ref}). "
                    f"First instalment due {first_due_date}."
                ),
                notif_type="success",
                link="/worker/repayments",
            )

        return {
            "application_id": application_id,
            "loan_id": loan_id,
            "status": "approved",
            "principal_amount": principal,
            "instalment_amount": instalment_amt,
            "total_instalments": total_instalments,
            "disbursement_ref": disb_ref,
            "drunix_decision": drunix_status,
            "drunix_error": drunix_error,
        }
    else:
        raise ValueError(f"Unknown decision '{decision}'. Expected 'approved' or 'rejected'.")


def confirm_repayment_payment(
    instalment_id: str,
    paid_amount: float,
    external_txn_ref: str,
    lender_user_id: str,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Authorized lender records confirmation of an external payment.
    Distinct from independently verified bank/UPI data; no funds flow through GigWala.
    """
    inst = execute_one("SELECT * FROM repayment_instalments WHERE id = ?", (instalment_id,))
    if not inst:
        raise ValueError(f"Instalment {instalment_id} not found")

    loan = execute_one("SELECT * FROM loans WHERE id = ?", (inst["loan_id"],))
    if not loan:
        raise ValueError(f"Loan {inst['loan_id']} not found")

    _require_authorized_lender(lender_user_id, loan["lender_id"])

    if not external_txn_ref or not external_txn_ref.strip():
        raise ValueError("External transaction reference is required")

    now = datetime.now(timezone.utc).isoformat()
    paid_amt = float(paid_amount)
    expected_amt = float(inst["amount"])
    new_status = "paid" if paid_amt >= expected_amt else "partially_paid"

    with transaction() as conn:
        conn.execute(
            """
            UPDATE repayment_instalments SET
                status = ?,
                paid_amount = ?,
                paid_at = ?,
                external_txn_ref = ?,
                lender_confirmed_by_id = ?,
                lender_notes = ?
            WHERE id = ?
            """,
            (
                new_status,
                paid_amt,
                now,
                external_txn_ref.strip(),
                lender_user_id,
                notes or "Lender-confirmed external payment (not independently bank-verified)",
                instalment_id,
            ),
        )

        new_total_paid = float(loan["total_paid"]) + paid_amt
        new_outstanding = max(0.0, round(float(loan["total_repayable"]) - new_total_paid, 2))
        loan_status = "closed" if new_outstanding <= 0.0 else "active"

        cur = conn.cursor()
        cur.execute(
            """
            SELECT due_date FROM repayment_instalments
            WHERE loan_id = ? AND status IN ('pending', 'overdue')
            ORDER BY instalment_number ASC LIMIT 1
            """,
            (loan["id"],),
        )
        next_due_row = cur.fetchone()
        next_due = next_due_row["due_date"] if isinstance(next_due_row, dict) else (next_due_row[0] if next_due_row else None)

        conn.execute(
            """
            UPDATE loans SET
                total_paid = ?,
                outstanding_balance = ?,
                status = ?,
                next_due_date = ?
            WHERE id = ?
            """,
            (new_total_paid, new_outstanding, loan_status, next_due, loan["id"]),
        )

    record_audit(
        action="REPAYMENT_CONFIRMED",
        entity_type="repayment_instalments",
        entity_id=instalment_id,
        details={
            "loanId": loan["id"],
            "paidAmount": paid_amt,
            "externalTxnRef": external_txn_ref.strip(),
            "confirmationSource": "LENDER_ATTESTED_EXTERNAL",
            "remainingBalance": new_outstanding,
        },
        user_id=lender_user_id,
        role="lender",
    )

    worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
    if worker:
        create_notification(
            user_id=worker["user_id"],
            title="Lender Confirmed External Payment",
            message=f"Lender recorded external payment of ₹{paid_amt:,.2f} for Instalment #{inst['instalment_number']}. Remaining: ₹{new_outstanding:,.2f}.",
            notif_type="success",
            link="/worker/repayments",
        )

    return {
        "instalment_id": instalment_id,
        "loan_id": loan["id"],
        "status": new_status,
        "confirmation_source": "lender_attested_external",
        "paid_amount": paid_amt,
        "remaining_loan_balance": new_outstanding,
        "loan_status": loan_status,
    }


def trigger_missed_repayment_workflow(
    instalment_id: str,
    reason: str = "Income shortfall reported",
    actor_user_id: Optional[str] = None,
    actor_role: Optional[str] = None,
) -> Dict[str, Any]:
    """Marks instalment overdue and creates a PROPOSED revision awaiting lender approval."""
    inst = execute_one("SELECT * FROM repayment_instalments WHERE id = ?", (instalment_id,))
    if not inst:
        raise ValueError("Instalment not found")

    loan = execute_one("SELECT * FROM loans WHERE id = ?", (inst["loan_id"],))
    if not loan:
        raise ValueError("Loan not found")

    if actor_user_id and actor_role == "lender":
        _require_authorized_lender(actor_user_id, loan["lender_id"])
    elif actor_user_id and actor_role == "worker":
        wp = execute_one("SELECT id FROM worker_profiles WHERE user_id = ?", (actor_user_id,))
        if not wp or wp["id"] != loan["worker_id"]:
            raise PermissionError("You are not authorized for this loan")

    now = datetime.now(timezone.utc).isoformat()
    rev_id = f"rev_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"

    remaining_unpaid = float(loan["outstanding_balance"])
    proposed_ext_weeks = 3
    remaining_slots = max(1, (loan["total_instalments"] - inst["instalment_number"] + proposed_ext_weeks + 1))
    new_instalment_amt = round(remaining_unpaid / remaining_slots, 2)
    new_total_insts = loan["total_instalments"] + proposed_ext_weeks

    with transaction() as conn:
        conn.execute("UPDATE repayment_instalments SET status = 'overdue' WHERE id = ?", (instalment_id,))
        conn.execute(
            """
            INSERT INTO schedule_revision_proposals (
                id, loan_id, trigger_instalment_id, overdue_amount,
                reason, proposed_extension_weeks, new_instalment_amount,
                new_total_instalments, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending_lender_approval', ?)
            """,
            (
                rev_id, loan["id"], instalment_id, inst["amount"],
                reason, proposed_ext_weeks, new_instalment_amt, new_total_insts, now,
            ),
        )

    record_audit(
        action="SCHEDULE_REVISION_PROPOSED",
        entity_type="schedule_revision_proposals",
        entity_id=rev_id,
        details={"loanId": loan["id"], "instalmentId": instalment_id, "extensionWeeks": proposed_ext_weeks},
        user_id=actor_user_id,
        role=actor_role,
    )

    worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
    if worker:
        create_notification(
            user_id=worker["user_id"],
            title="Overdue Instalment Alert",
            message=f"Instalment #{inst['instalment_number']} of ₹{inst['amount']:,.2f} is overdue. Proposed revision awaiting lender approval.",
            notif_type="urgent",
            link="/worker/repayments",
        )

    lender = execute_one("SELECT user_id FROM lender_profiles WHERE id = ?", (loan["lender_id"],))
    if lender:
        create_notification(
            user_id=lender["user_id"],
            title="Missed Payment - Schedule Revision Requested",
            message=f"Loan {loan['id']} has an overdue payment of ₹{inst['amount']:,.2f}. Review proposed revision.",
            notif_type="urgent",
            link="/lender/repayments",
        )

    return {
        "revision_id": rev_id,
        "loan_id": loan["id"],
        "overdue_instalment": inst["instalment_number"],
        "overdue_amount": inst["amount"],
        "proposed_extension_weeks": proposed_ext_weeks,
        "proposed_new_instalment": new_instalment_amt,
        "status": "pending_lender_approval",
    }


def decide_schedule_revision(
    revision_id: str,
    decision: str,
    lender_user_id: str,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Assigned lender explicitly approves or rejects proposed schedule revision."""
    rev = execute_one("SELECT * FROM schedule_revision_proposals WHERE id = ?", (revision_id,))
    if not rev:
        raise ValueError(f"Revision proposal {revision_id} not found")
    if rev["status"] != "pending_lender_approval":
        raise ValueError(f"Revision proposal {revision_id} is already '{rev['status']}'")

    loan = execute_one("SELECT * FROM loans WHERE id = ?", (rev["loan_id"],))
    if not loan:
        raise ValueError(f"Loan {rev['loan_id']} not found")

    _require_authorized_lender(lender_user_id, loan["lender_id"])

    now = datetime.now(timezone.utc).isoformat()

    if decision == "rejected":
        with transaction() as conn:
            conn.execute(
                """
                UPDATE schedule_revision_proposals SET
                    status = 'rejected',
                    lender_decision_notes = ?,
                    resolved_at = ?
                WHERE id = ?
                """,
                (notes or "Lender declined extension", now, revision_id),
            )

        record_audit(
            action="REVISION_REJECTED",
            entity_type="schedule_revision_proposals",
            entity_id=revision_id,
            details={"loanId": loan["id"]},
            user_id=lender_user_id,
            role="lender",
        )

        worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
        if worker:
            create_notification(
                user_id=worker["user_id"],
                title="Schedule Revision Declined",
                message=f"Lender declined the proposed schedule revision for Loan {loan['id']}.",
                notif_type="warning",
                link="/worker/repayments",
            )

        return {"revision_id": revision_id, "status": "rejected", "resolved_at": now}

    elif decision == "approved":
        new_sched_id = f"sched_{loan['id']}_v{int(datetime.now().timestamp())}"
        new_num_insts = int(rev["new_total_instalments"])
        new_inst_amount = float(rev["new_instalment_amount"])
        start_date = datetime.now()
        interval_days = 7 if loan["repayment_frequency"] == "weekly" else 30
        first_new_due = (start_date + timedelta(days=interval_days)).strftime("%Y-%m-%d")

        # Determine next version number
        max_ver_row = execute_one("SELECT MAX(version) AS max_v FROM repayment_schedules WHERE loan_id = ?", (loan["id"],))
        next_version = int((max_ver_row or {}).get("max_v") or 1) + 1

        with transaction() as conn:
            conn.execute(
                "UPDATE repayment_schedules SET status = 'superseded' WHERE loan_id = ? AND status = 'active'",
                (loan["id"],),
            )
            conn.execute(
                """
                INSERT INTO repayment_schedules (
                    id, loan_id, version, status, created_by_role,
                    reason, proposed_at, decided_at, decided_by_user_id, created_at
                ) VALUES (?, ?, ?, 'active', 'lender_approved_revision', ?, ?, ?, ?, ?)
                """,
                (new_sched_id, loan["id"], next_version, rev.get("reason", "Schedule revision"), rev["created_at"], now, lender_user_id, now),
            )
            conn.execute(
                """
                UPDATE schedule_revision_proposals SET
                    status = 'approved',
                    lender_decision_notes = ?,
                    resolved_at = ?
                WHERE id = ?
                """,
                (notes or "Approved tenure extension", now, revision_id),
            )

            for i in range(1, new_num_insts + 1):
                new_inst_id = f"inst_{new_sched_id}_{i}"
                due = (start_date + timedelta(days=i * interval_days)).strftime("%Y-%m-%d")
                conn.execute(
                    """
                    INSERT INTO repayment_instalments (
                        id, schedule_id, loan_id, instalment_number,
                        due_date, amount, principal_component, interest_component,
                        status, paid_amount, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0.0, ?)
                    """,
                    (
                        new_inst_id, new_sched_id, loan["id"], i, due,
                        new_inst_amount, round(new_inst_amount * 0.9, 2), round(new_inst_amount * 0.1, 2), now,
                    ),
                )

            conn.execute(
                """
                UPDATE loans SET
                    total_instalments = ?,
                    instalment_amount = ?,
                    next_due_date = ?
                WHERE id = ?
                """,
                (new_num_insts, new_inst_amount, first_new_due, loan["id"]),
            )

        record_audit(
            action="REVISION_APPROVED",
            entity_type="loans",
            entity_id=loan["id"],
            details={
                "revisionId": revision_id,
                "newScheduleId": new_sched_id,
                "version": next_version,
                "newInstalments": new_num_insts,
                "newInstalmentAmount": new_inst_amount,
            },
            user_id=lender_user_id,
            role="lender",
        )

        worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
        if worker:
            create_notification(
                user_id=worker["user_id"],
                title="Revised Schedule Activated",
                message=f"Lender approved revised schedule! New instalment: ₹{new_inst_amount:,.2f}. Next due: {first_new_due}.",
                notif_type="success",
                link="/worker/repayments",
            )

        return {
            "revision_id": revision_id,
            "status": "approved",
            "new_schedule_id": new_sched_id,
            "version": next_version,
            "new_instalment_amount": new_inst_amount,
            "new_total_instalments": new_num_insts,
            "next_due_date": first_new_due,
        }
    else:
        raise ValueError(f"Unknown decision '{decision}'. Expected 'approved' or 'rejected'.")
