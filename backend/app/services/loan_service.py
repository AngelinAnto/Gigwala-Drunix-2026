"""
GigWala Loan & Repayment Service
Handles:
1. Complete loan application lifecycle (Draft -> Submitted -> Approved/Rejected -> Active -> Completed)
2. Lender underwriting and term structuring (fixed weekly/monthly schedules)
3. External disbursement recording
4. External repayment confirmation recording (Lender-confirmed, no money handling)
5. Overdue detection and missed repayment workflow
6. Proposed repayment schedule revision (System proposes, lender MUST approve before activation)
7. Immutable audit history for all schedule modifications
"""

import os
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple

from app.core.database import (
    get_db_connection, execute_query, execute_one, execute_update,
    record_audit, create_notification
)
from app.drunix.adapter import anchor_decision_reference

logger = logging.getLogger("gigwala.loan_service")


def submit_loan_application(
    worker_id: str,
    requested_amount: float,
    requested_tenure_days: int,
    purpose: str,
    assessment_id: Optional[str] = None
) -> Dict[str, Any]:
    """Worker submits a formal credit application."""
    app_id = f"app_{int(datetime.now().timestamp() * 1000)}"
    now = datetime.now(timezone.utc).isoformat()

    worker = execute_one("SELECT * FROM worker_profiles WHERE id = ?", (worker_id,))
    if not worker:
        raise ValueError("Worker profile not found")

    if not assessment_id:
        # Fetch latest assessment
        latest_ass = execute_one(
            "SELECT id FROM assessments WHERE worker_id = ? ORDER BY created_at DESC LIMIT 1",
            (worker_id,)
        )
        if latest_ass:
            assessment_id = latest_ass["id"]

    # Assign default lender (e.g. Citi / Partner NBFC)
    lender = execute_one("SELECT id FROM lender_profiles LIMIT 1")
    lender_id = lender["id"] if lender else None

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO loan_applications (
                id, worker_id, assessment_id, requested_amount,
                requested_tenure_days, purpose, status, assigned_lender_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'submitted', ?, ?, ?)
        """, (
            app_id, worker_id, assessment_id, requested_amount,
            requested_tenure_days, purpose, lender_id, now, now
        ))
        conn.commit()
    finally:
        conn.close()

    record_audit(
        action="LOAN_APPLICATION_SUBMITTED",
        entity_type="loan_applications",
        entity_id=app_id,
        details={"requestedAmount": requested_amount, "tenureDays": requested_tenure_days},
        user_id=worker["user_id"],
        role="worker"
    )

    create_notification(
        user_id=worker["user_id"],
        title="Application Submitted",
        message=f"Loan application for ₹{requested_amount:,.2f} submitted to lender for credit review.",
        notif_type="info",
        link=f"/worker/applications/{app_id}"
    )

    return {"application_id": app_id, "status": "submitted", "created_at": now}


def lender_decide_application(
    application_id: str,
    decision: str,  # "approved" or "rejected"
    lender_user_id: str,
    principal_amount: Optional[float] = None,
    interest_rate_apr: Optional[float] = None,
    tenure_days: Optional[int] = None,
    repayment_frequency: str = "weekly",
    lender_notes: Optional[str] = None,
    decision_reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Lender records the underwriting decision.
    GigWala NEVER auto-decides; lender always decides.
    If approved, creates the loan and fixed repayment schedule.
    Anchors decision reference to DRUNIX blockchain.
    """
    now = datetime.now(timezone.utc).isoformat()
    app = execute_one("SELECT * FROM loan_applications WHERE id = ?", (application_id,))
    if not app:
        raise ValueError(f"Application {application_id} not found")

    lender = execute_one("SELECT * FROM lender_profiles WHERE user_id = ?", (lender_user_id,))
    lender_id = lender["id"] if lender else "lp_citi_demo"

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        if decision == "rejected":
            cursor.execute("""
                UPDATE loan_applications SET
                    status = 'rejected',
                    lender_notes = ?,
                    decision_reason = ?,
                    updated_at = ?
                WHERE id = ?
            """, (lender_notes, decision_reason or "Does not meet lender debt-service criteria", now, application_id))
            conn.commit()

            # Anchor rejection decision to DRUNIX
            if app["assessment_id"]:
                anchor_decision_reference(app["assessment_id"], f"REJECTED: {decision_reason}")

            # Notify worker
            worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (app["worker_id"],))
            if worker:
                create_notification(
                    user_id=worker["user_id"],
                    title="Loan Application Update",
                    message=f"Your loan application has been declined by the lender. Reason: {decision_reason}",
                    notif_type="warning"
                )

            return {"application_id": application_id, "status": "rejected", "decided_at": now}

        elif decision == "approved":
            principal = float(principal_amount or app["requested_amount"])
            rate = float(interest_rate_apr or 14.0)
            tenure = int(tenure_days or app["requested_tenure_days"])
            freq = repayment_frequency or "weekly"

            # Calculate fixed repayment schedule
            # Simple flat APR interest for micro-credit transparency
            # interest = principal * (rate / 100) * (tenure / 365)
            interest_amount = principal * (rate / 100.0) * (tenure / 365.0)
            total_repayable = round(principal + interest_amount, 2)

            interval_days = 7 if freq == "weekly" else 30
            total_instalments = max(1, tenure // interval_days)
            instalment_amt = round(total_repayable / total_instalments, 2)
            principal_per_inst = round(principal / total_instalments, 2)
            interest_per_inst = round(interest_amount / total_instalments, 2)

            loan_id = f"loan_{int(datetime.now().timestamp() * 1000)}"
            disb_ref = f"UTR_CITI_{int(datetime.now().timestamp() * 1000)}"

            # First instalment due date: next interval
            first_due_date = (datetime.now() + timedelta(days=interval_days)).strftime("%Y-%m-%d")

            cursor.execute("""
                UPDATE loan_applications SET
                    status = 'approved',
                    lender_notes = ?,
                    decision_reason = 'Approved under Citi/NBFC micro-credit program',
                    updated_at = ?
                WHERE id = ?
            """, (lender_notes, now, application_id))

            cursor.execute("""
                INSERT INTO loans (
                    id, application_id, worker_id, lender_id,
                    principal_amount, interest_rate_apr, tenure_days,
                    repayment_frequency, total_instalments, instalment_amount,
                    total_repayable, outstanding_balance, total_paid,
                    status, disbursed_at, external_disbursement_ref,
                    next_due_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, 'active', ?, ?, ?, ?)
            """, (
                loan_id, application_id, app["worker_id"], lender_id,
                principal, rate, tenure, freq, total_instalments,
                instalment_amt, total_repayable, total_repayable,
                now, disb_ref, first_due_date, now
            ))

            # Create initial Repayment Schedule (Version 1, Active)
            schedule_id = f"sched_{loan_id}_v1"
            cursor.execute("""
                INSERT INTO repayment_schedules (
                    id, loan_id, version, status, created_by_role,
                    reason, proposed_at, decided_at, decided_by_user_id, created_at
                ) VALUES (?, ?, 1, 'active', 'lender', 'Original lender approved terms', ?, ?, ?, ?)
            """, (schedule_id, loan_id, now, now, lender_user_id, now))

            # Create individual instalments
            start_date = datetime.now()
            for i in range(1, total_instalments + 1):
                inst_id = f"inst_{schedule_id}_{i}"
                due = (start_date + timedelta(days=i * interval_days)).strftime("%Y-%m-%d")
                cursor.execute("""
                    INSERT INTO repayment_instalments (
                        id, schedule_id, loan_id, instalment_number,
                        due_date, amount, principal_component, interest_component,
                        status, paid_amount, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0.0, ?)
                """, (
                    inst_id, schedule_id, loan_id, i, due, instalment_amt,
                    principal_per_inst, interest_per_inst, now
                ))

            conn.commit()

            # Anchor decision reference to DRUNIX
            if app["assessment_id"]:
                anchor_decision_reference(app["assessment_id"], f"APPROVED: Loan {loan_id}, Principal ₹{principal}, Ref: {disb_ref}")

            record_audit(
                action="LOAN_APPROVED",
                entity_type="loans",
                entity_id=loan_id,
                details={
                    "applicationId": application_id,
                    "principal": principal,
                    "tenureDays": tenure,
                    "instalments": total_instalments,
                    "instalmentAmount": instalment_amt
                },
                user_id=lender_user_id,
                role="lender"
            )

            # Notify worker
            worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (app["worker_id"],))
            if worker:
                create_notification(
                    user_id=worker["user_id"],
                    title="Loan Approved & Disbursed!",
                    message=f"Your loan of ₹{principal:,.2f} is approved! Disbursed with ref {disb_ref}. First repayment due {first_due_date}.",
                    notif_type="success",
                    link=f"/worker/repayments"
                )

            return {
                "application_id": application_id,
                "loan_id": loan_id,
                "status": "approved",
                "principal_amount": principal,
                "instalment_amount": instalment_amt,
                "total_instalments": total_instalments,
                "disbursement_ref": disb_ref
            }
        else:
            raise ValueError(f"Unknown decision '{decision}'. Expected 'approved' or 'rejected'.")

    finally:
        conn.close()


def confirm_repayment_payment(
    instalment_id: str,
    paid_amount: float,
    external_txn_ref: str,
    lender_user_id: str,
    notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Lender confirms that a repayment instalment has arrived externally (e.g. UPI / NACH / Bank transfer).
    GigWala does NOT move money; it records lender-attested confirmation.
    """
    inst = execute_one("SELECT * FROM repayment_instalments WHERE id = ?", (instalment_id,))
    if not inst:
        raise ValueError(f"Instalment {instalment_id} not found")

    loan = execute_one("SELECT * FROM loans WHERE id = ?", (inst["loan_id"],))
    if not loan:
        raise ValueError(f"Loan {inst['loan_id']} not found")

    now = datetime.now(timezone.utc).isoformat()
    paid_amt = float(paid_amount)
    expected_amt = float(inst["amount"])
    new_status = "paid" if paid_amt >= expected_amt else "partially_paid"

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # Update instalment
        cursor.execute("""
            UPDATE repayment_instalments SET
                status = ?,
                paid_amount = ?,
                paid_at = ?,
                external_txn_ref = ?,
                lender_confirmed_by_id = ?,
                lender_notes = ?
            WHERE id = ?
        """, (new_status, paid_amt, now, external_txn_ref, lender_user_id, notes, instalment_id))

        # Update loan balance
        new_total_paid = float(loan["total_paid"]) + paid_amt
        new_outstanding = max(0.0, float(loan["total_repayable"]) - new_total_paid)
        loan_status = "closed" if new_outstanding <= 0.0 else "active"

        # Find next due date
        cursor.execute("""
            SELECT due_date FROM repayment_instalments
            WHERE loan_id = ? AND status IN ('pending', 'overdue')
            ORDER BY instalment_number ASC LIMIT 1
        """, (loan["id"],))
        next_due_row = cursor.fetchone()
        next_due = next_due_row[0] if next_due_row else None

        cursor.execute("""
            UPDATE loans SET
                total_paid = ?,
                outstanding_balance = ?,
                status = ?,
                next_due_date = ?
            WHERE id = ?
        """, (new_total_paid, new_outstanding, loan_status, next_due, loan["id"]))

        conn.commit()
    finally:
        conn.close()

    record_audit(
        action="REPAYMENT_CONFIRMED",
        entity_type="repayment_instalments",
        entity_id=instalment_id,
        details={
            "loanId": loan["id"],
            "paidAmount": paid_amt,
            "externalTxnRef": external_txn_ref,
            "remainingBalance": new_outstanding
        },
        user_id=lender_user_id,
        role="lender"
    )

    # Notify worker
    worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
    if worker:
        create_notification(
            user_id=worker["user_id"],
            title="Repayment Confirmed",
            message=f"Lender confirmed payment of ₹{paid_amt:,.2f} for Instalment #{inst['instalment_number']}. Remaining balance: ₹{new_outstanding:,.2f}.",
            notif_type="success",
            link="/worker/repayments"
        )

    return {
        "instalment_id": instalment_id,
        "loan_id": loan["id"],
        "status": new_status,
        "paid_amount": paid_amt,
        "remaining_loan_balance": new_outstanding,
        "loan_status": loan_status
    }


def trigger_missed_repayment_workflow(instalment_id: str, reason: str = "Income shortfall reported by worker") -> Dict[str, Any]:
    """
    Missed repayment workflow:
    1. Mark instalment overdue.
    2. Notify worker and lender.
    3. Generate a PROPOSED revised repayment schedule (tenure extension + restructured instalments).
    4. Proposed schedule is marked 'proposed'; it CANNOT replace active schedule without lender approval.
    """
    inst = execute_one("SELECT * FROM repayment_instalments WHERE id = ?", (instalment_id,))
    if not inst:
        raise ValueError("Instalment not found")

    loan = execute_one("SELECT * FROM loans WHERE id = ?", (inst["loan_id"],))
    if not loan:
        raise ValueError("Loan not found")

    now = datetime.now(timezone.utc).isoformat()
    rev_id = f"rev_{int(datetime.now().timestamp() * 1000)}"

    # 1. Mark overdue
    execute_update("UPDATE repayment_instalments SET status = 'overdue' WHERE id = ?", (instalment_id,))

    # Calculate proposed revision:
    # Remaining outstanding / (remaining instalments + 2 extension weeks)
    remaining_unpaid = float(loan["outstanding_balance"])
    proposed_ext_weeks = 3
    new_instalment_amt = round(remaining_unpaid / (loan["total_instalments"] - inst["instalment_number"] + proposed_ext_weeks + 1), 2)
    new_total_insts = loan["total_instalments"] + proposed_ext_weeks

    execute_update("""
        INSERT INTO schedule_revision_proposals (
            id, loan_id, trigger_instalment_id, overdue_amount,
            reason, proposed_extension_weeks, new_instalment_amount,
            new_total_instalments, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending_lender_approval', ?)
    """, (
        rev_id, loan["id"], instalment_id, inst["amount"],
        reason, proposed_ext_weeks, new_instalment_amt, new_total_insts, now
    ))

    # Notify worker
    worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
    if worker:
        create_notification(
            user_id=worker["user_id"],
            title="Overdue Instalment Alert",
            message=f"Instalment #{inst['instalment_number']} of ₹{inst['amount']:,.2f} is overdue. A proposed schedule revision has been submitted to your lender for review.",
            notif_type="urgent",
            link="/worker/repayments"
        )

    # Notify lender
    lender = execute_one("SELECT user_id FROM lender_profiles WHERE id = ?", (loan["lender_id"],))
    if lender:
        create_notification(
            user_id=lender["user_id"],
            title="Missed Payment - Schedule Revision Requested",
            message=f"Loan {loan['id']} has an overdue payment of ₹{inst['amount']:,.2f}. Review proposed schedule revision.",
            notif_type="urgent",
            link=f"/lender/loans/{loan['id']}/revision"
        )

    return {
        "revision_id": rev_id,
        "loan_id": loan["id"],
        "overdue_instalment": inst["instalment_number"],
        "overdue_amount": inst["amount"],
        "proposed_extension_weeks": proposed_ext_weeks,
        "proposed_new_instalment": new_instalment_amt,
        "status": "pending_lender_approval"
    }


def decide_schedule_revision(
    revision_id: str,
    decision: str,  # "approved" or "rejected"
    lender_user_id: str,
    notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Lender reviews and approves/rejects the proposed schedule revision.
    ONLY upon explicit lender approval is the active schedule superseded and the revised schedule activated!
    """
    rev = execute_one("SELECT * FROM schedule_revision_proposals WHERE id = ?", (revision_id,))
    if not rev:
        raise ValueError(f"Revision proposal {revision_id} not found")

    loan = execute_one("SELECT * FROM loans WHERE id = ?", (rev["loan_id"],))
    if not loan:
        raise ValueError(f"Loan {rev['loan_id']} not found")

    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        if decision == "rejected":
            cursor.execute("""
                UPDATE schedule_revision_proposals SET
                    status = 'rejected',
                    lender_decision_notes = ?,
                    resolved_at = ?
                WHERE id = ?
            """, (notes or "Lender declined extension", now, revision_id))
            conn.commit()

            worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
            if worker:
                create_notification(
                    user_id=worker["user_id"],
                    title="Schedule Revision Declined",
                    message=f"Lender did not approve the proposed schedule revision for Loan {loan['id']}. Please contact credit support.",
                    notif_type="warning"
                )

            return {"revision_id": revision_id, "status": "rejected", "resolved_at": now}

        elif decision == "approved":
            # 1. Supersede existing active schedule (preserve in audit history!)
            cursor.execute("""
                UPDATE repayment_schedules SET
                    status = 'superseded'
                WHERE loan_id = ? AND status = 'active'
            """, (loan["id"],))

            # 2. Create new active schedule version 2
            new_sched_id = f"sched_{loan['id']}_v2_revised"
            cursor.execute("""
                INSERT INTO repayment_schedules (
                    id, loan_id, version, status, created_by_role,
                    reason, proposed_at, decided_at, decided_by_user_id, created_at
                ) VALUES (?, ?, 2, 'active', 'lender_approved_revision', ?, ?, ?, ?, ?)
            """, (
                new_sched_id, loan["id"], rev.get("reason", "Schedule revision"), rev["created_at"], now, lender_user_id, now
            ))

            # 3. Mark revision proposal approved
            cursor.execute("""
                UPDATE schedule_revision_proposals SET
                    status = 'approved',
                    lender_decision_notes = ?,
                    resolved_at = ?
                WHERE id = ?
            """, (notes or "Approved tenure extension", now, revision_id))

            # 4. Generate new instalments for remaining balance
            remaining_bal = float(loan["outstanding_balance"])
            new_num_insts = int(rev["new_total_instalments"])
            new_inst_amount = float(rev["new_instalment_amount"])

            start_date = datetime.now()
            interval_days = 7 if loan["repayment_frequency"] == "weekly" else 30
            for i in range(1, new_num_insts + 1):
                new_inst_id = f"inst_{new_sched_id}_{i}"
                due = (start_date + timedelta(days=i * interval_days)).strftime("%Y-%m-%d")
                cursor.execute("""
                    INSERT INTO repayment_instalments (
                        id, schedule_id, loan_id, instalment_number,
                        due_date, amount, principal_component, interest_component,
                        status, paid_amount, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0.0, ?)
                """, (
                    new_inst_id, new_sched_id, loan["id"], i, due,
                    new_inst_amount, new_inst_amount * 0.9, new_inst_amount * 0.1, now
                ))

            # Update loan next due date
            first_new_due = (start_date + timedelta(days=interval_days)).strftime("%Y-%m-%d")
            cursor.execute("""
                UPDATE loans SET
                    total_instalments = ?,
                    instalment_amount = ?,
                    next_due_date = ?
                WHERE id = ?
            """, (new_num_insts, new_inst_amount, first_new_due, loan["id"]))

            conn.commit()

            record_audit(
                action="REVISION_APPROVED",
                entity_type="loans",
                entity_id=loan["id"],
                details={
                    "revisionId": revision_id,
                    "newScheduleId": new_sched_id,
                    "newInstalments": new_num_insts,
                    "newInstalmentAmount": new_inst_amount
                },
                user_id=lender_user_id,
                role="lender"
            )

            # Notify worker
            worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (loan["worker_id"],))
            if worker:
                create_notification(
                    user_id=worker["user_id"],
                    title="Revised Schedule Activated!",
                    message=f"Lender approved your revised repayment schedule! New instalment: ₹{new_inst_amount:,.2f}/week. Next due: {first_new_due}.",
                    notif_type="success",
                    link="/worker/repayments"
                )

            return {
                "revision_id": revision_id,
                "status": "approved",
                "new_schedule_id": new_sched_id,
                "new_instalment_amount": new_inst_amount,
                "new_total_instalments": new_num_insts,
                "next_due_date": first_new_due
            }

    finally:
        conn.close()
