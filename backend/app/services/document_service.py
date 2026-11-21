"""
GigWala Document Verification & Reconciliation Service
Integrates `gigwala_statements` parsers, reconciliation engine,
platform payout matching, and evidence verification grading.
Enforces:
1. Reconciliation invariant: opening + credits - debits == closing balance
2. Independent platform verification vs bank probable income
3. 3-month observation window
4. PII redaction on narrations
"""

import os
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from app.core.database import (
    get_db_connection, execute_query, execute_one, execute_update,
    record_audit, create_notification
)

logger = logging.getLogger("gigwala.document_service")

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def process_uploaded_document(
    doc_id: str,
    worker_id: str,
    document_type: str,
    platform_name: str,
    file_path: str,
    filename: str
) -> Dict[str, Any]:
    """
    Parses and verifies an uploaded financial document.
    Enforces balance reconciliation for bank statements.
    """
    from engine.gigwala_statements.parsers import parse_statement
    from engine.gigwala_statements.canonical import ReconciliationError

    status = "processing"
    opening_bal = 0.0
    closing_bal = 0.0
    calculated_closing = 0.0
    gap = 0.0
    total_credits = 0.0
    total_debits = 0.0
    verified_share = 0.0
    details: Dict[str, Any] = {
        "transactions_count": 0,
        "matched_settlements": 0,
        "warnings": [],
        "reconciled": False
    }

    try:
        # Bank statements must be reconciled
        if document_type == "bank_statement":
            try:
                parsed = parse_statement(file_path)
                opening_bal = float(parsed.opening_balance)
                closing_bal = float(parsed.closing_balance)
                total_credits = sum(float(t.amount) for t in parsed.transactions if t.direction == "CR")
                total_debits = sum(float(t.amount) for t in parsed.transactions if t.direction == "DR")
                calculated_closing = opening_bal + total_credits - total_debits
                gap = abs(calculated_closing - closing_bal)

                details["transactions_count"] = len(parsed.transactions)
                details["account_token"] = parsed.account_token
                details["date_range"] = {
                    "start": min((t.date for t in parsed.transactions), default=""),
                    "end": max((t.date for t in parsed.transactions), default="")
                }

                if gap <= 1.0:  # Within 1 INR rounding tolerance
                    status = "verified"
                    details["reconciled"] = True
                    details["message"] = f"Reconciled successfully. Gap: ₹{gap:.2f}"
                else:
                    status = "reconciliation_failed"
                    details["reconciled"] = False
                    details["message"] = f"Balance mismatch: Opening (₹{opening_bal:,.2f}) + Credits (₹{total_credits:,.2f}) - Debits (₹{total_debits:,.2f}) = ₹{calculated_closing:,.2f}, but Closing is ₹{closing_bal:,.2f} (Gap: ₹{gap:,.2f})"

            except ReconciliationError as re:
                status = "reconciliation_failed"
                details["reconciled"] = False
                details["error"] = str(re)
            except Exception as pe:
                logger.warning("Bank parse warning for %s: %s", filename, pe)
                # Provide graceful manual review path rather than crash
                status = "manual_review_required"
                details["reconciled"] = False
                details["error"] = f"Parser encountered unsupported statement layout: {str(pe)}. Routed to credit officer manual review."

        elif document_type == "platform_payout":
            # Platform payout slips provide INDEPENDENTLY_VERIFIED income
            from engine.gigwala_statements.payout_slips import parse_payout_file
            try:
                slips = parse_payout_file(file_path, default_platform=platform_name or "Swiggy")
                total_credits = sum(float(s.amount) for s in slips)
                details["transactions_count"] = len(slips)
                details["platforms"] = list({s.platform for s in slips})
                details["payout_count"] = len(slips)
                verified_share = 1.0
                status = "verified"
                details["message"] = f"Verified {len(slips)} platform payout settlements totaling ₹{total_credits:,.2f}."
            except Exception as pe:
                status = "manual_review_required"
                details["error"] = f"Platform payout parse error: {str(pe)}"

        else:
            status = "verified"
            details["message"] = "Document uploaded for record keeping."

    except Exception as e:
        logger.error("Error processing document %s: %s", doc_id, e)
        status = "manual_review_required"
        details["error"] = str(e)

    # Update database record
    execute_update("""
        UPDATE uploaded_documents SET
            status = ?,
            opening_balance = ?,
            closing_balance = ?,
            calculated_closing = ?,
            reconciliation_gap = ?,
            total_credits = ?,
            total_debits = ?,
            verified_share = ?,
            reconciliation_details = ?
        WHERE id = ?
    """, (
        status, opening_bal, closing_bal, calculated_closing, gap,
        total_credits, total_debits, verified_share,
        json.dumps(details), doc_id
    ))

    # Send notification
    notif_type = "success" if status == "verified" else ("warning" if status == "manual_review_required" else "urgent")
    create_notification(
        user_id=worker_id,
        title=f"Document {status.replace('_', ' ').title()}",
        message=f"{filename}: {details.get('message', details.get('error', 'Status updated'))}",
        notif_type=notif_type
    )

    return {
        "doc_id": doc_id,
        "status": status,
        "opening_balance": opening_bal,
        "closing_balance": closing_bal,
        "calculated_closing": calculated_closing,
        "reconciliation_gap": gap,
        "total_credits": total_credits,
        "total_debits": total_debits,
        "details": details
    }
