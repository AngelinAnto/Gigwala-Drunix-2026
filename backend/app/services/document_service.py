"""
GigWala Financial Verification & Cross-Document Reconciliation Service
Integrates `engine/gigwala_statements/` (`parsers`, `payout_slips`, `canonical`, `classify`)
with modular evidence sourcing, KeyDB transient storage (TTL), reference-based and supporting
date+amount matching, duplicate detection, conflict detection, and provenance tracking.

Core Principle:
- Parsing a document NEVER implies independent verification by itself.
- Bank statement alone -> mathematical balance invariant check -> PROBABLE income (partially_verified).
- Payout slip alone -> parses settlement claims -> UNMATCHED until matched against bank credits.
- Payout slip + Bank statement cross-reconciliation:
    1. Exact Bank Ref / UTR / Txn ID match -> Verified (INDEPENDENTLY_VERIFIED).
    2. Supporting unique Date (+/- 3d) + Amount (+/- 1 INR) match -> Supporting match (flags manual review if dominant).
    3. Duplicate reference / identical settlement detection -> Duplicate flagged.
    4. Same reference with mismatched amount/direction or math gap -> Conflicting / Manual review.
"""

import os
import re
import sys
import csv
import json
import uuid
import logging
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import asdict
from typing import Dict, Any, List, Optional, Tuple, Protocol

backend_dir = Path(__file__).resolve().parents[2]
engine_dir = backend_dir / "engine"
if str(engine_dir) not in sys.path:
    sys.path.insert(0, str(engine_dir))

from app.core.config import load_data_salt, KEYDB_CONFIG
from app.core.database import (
    execute_query,
    execute_one,
    execute_update,
    record_audit,
    create_notification,
    transaction,
)
from app.core.keydb import set_transient_json, get_transient_json

logger = logging.getLogger("gigwala.document_service")

UPLOAD_DIR = str(backend_dir / "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

_REF_TOKEN_RE = re.compile(r"\b((?:REF|UTR|RRN|TXN|IMPS|NEFT)[_:\-/]?[A-Z0-9]{4,})\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Modular Evidence Source Abstraction (for future Account Aggregator / UPI)
# ---------------------------------------------------------------------------

class EvidenceSource(Protocol):
    source_name: str

    def ingest(self, **kwargs) -> Dict[str, Any]:
        ...


class UploadedStatementSource:
    source_name = "UPLOADED_BANK_STATEMENT"

    def ingest(self, file_path: str, worker_id: str, salt: str):
        from gigwala_statements.parsers import parse
        from gigwala_statements.canonical import reconcile
        stmt = parse(file_path, worker_id=worker_id, source_record_type="BANK_STATEMENT", salt=salt)
        recon = reconcile(stmt, tolerance=1.0)
        return stmt, recon


class UploadedPayoutSource:
    source_name = "UPLOADED_PLATFORM_PAYOUT"

    def ingest(self, file_path: str, worker_id: str, platform_name: str, salt: str):
        from gigwala_statements.payout_slips import parse_payout_slips
        from gigwala_statements.canonical import (
            Statement, Transaction, CREDIT, DEBIT,
            parse_date, parse_amount, redact, tokenise, StatementError,
        )
        from gigwala_statements.classify import PLATFORM_PAYOUT, WORK_EXPENSE
        suffix = Path(file_path).suffix.lower()
        if suffix == ".pdf":
            return parse_payout_slips(file_path, worker_id=worker_id, salt=salt)
        if suffix in {".csv", ".txt"}:
            return _parse_payout_csv(file_path, worker_id, platform_name, salt)
        raise StatementError(f"Unsupported payout slip format: {suffix}")


class ExternalBankFeedInterface:
    """Placeholder contract for future RBI Account Aggregator / UPI PSP live feeds."""
    source_name = "EXTERNAL_AA_OR_UPI_FEED"

    def ingest(self, **kwargs) -> Dict[str, Any]:
        raise NotImplementedError(
            "Direct bank / Account Aggregator / UPI API verification is not configured. "
            "GigWala currently verifies uploaded user-authorized statements and payout records."
        )


def _parse_payout_csv(file_path: str, worker_id: str, platform_name: str, salt: str):
    from gigwala_statements.canonical import (
        Statement, Transaction, CREDIT, DEBIT,
        parse_date, parse_amount, redact, tokenise, StatementError,
    )
    from gigwala_statements.classify import PLATFORM_PAYOUT

    path = Path(file_path)
    token = tokenise(f"{worker_id}:{path.name}", salt)
    txns: List[Transaction] = []
    plat_code = f"PLAT_{(platform_name or 'OTHER').upper().replace(' ', '_')}"

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise StatementError(f"{path.name}: empty CSV payout file")
        for idx, row in enumerate(reader, start=1):
            norm = {str(k).strip().lower(): str(v or "").strip() for k, v in row.items()}
            d = parse_date(norm.get("date") or norm.get("payout_date") or norm.get("settlement_date") or "")
            amt = parse_amount(norm.get("net_payout") or norm.get("amount") or norm.get("net") or "")
            if d is None or amt is None:
                continue
            ref = norm.get("bank_ref") or norm.get("reference") or norm.get("utr") or norm.get("txn_id") or f"ROW{idx}"
            slip_no = norm.get("slip_no") or norm.get("payout_id") or f"SLIP-{idx:04d}"
            plat = norm.get("platform") or plat_code
            txns.append(
                Transaction(
                    worker_id=worker_id,
                    transaction_id=f"{path.stem}-{slip_no}-{idx:04d}",
                    transaction_datetime=datetime.combine(d, datetime.min.time()),
                    amount_inr=round(amt, 2),
                    direction=CREDIT,
                    narration_redacted=redact(f"{slip_no} payout {plat}"),
                    counterparty_token=f"CP_{plat}",
                    platform_id=plat,
                    source_account_token=token,
                    source_record_type="PLATFORM_STATEMENT",
                    transaction_category=PLATFORM_PAYOUT,
                    classification_confidence=0.95,
                    verification_status="PROBABLE",  # Never verified until reconciled against bank!
                    verification_evidence="parsed payout record awaiting bank reconciliation",
                    worker_confirmed_category=None,
                    balance_after_inr=None,
                    source_file_reference=f"{path.name}#{ref}",
                )
            )
    if not txns:
        raise StatementError(f"{path.name}: no valid payout rows found")
    return Statement(
        source_file=str(path),
        source_record_type="PLATFORM_STATEMENT",
        account_token=token,
        opening_balance=None,
        closing_balance=None,
        transactions=txns,
        warnings=[f"{len(txns)} CSV payout records parsed"],
    )


def _extract_ref(txn) -> Optional[str]:
    """Extract normalized bank reference / UTR token from source_file_reference or narration."""
    marker = (txn.source_file_reference or "").split("#")[-1].strip()
    # Ignore synthetic positional placeholders like 20260801-00001 or pure small integer row index
    if marker and not re.match(r"^\d{8}-\d{5}$", marker) and not re.match(r"^\d{1,4}$", marker):
        return marker.upper()
    m = _REF_TOKEN_RE.search(txn.narration_redacted or "")
    if m:
        return m.group(1).upper()
    return None


def _sanitize_txn_for_transient(txn) -> Dict[str, Any]:
    """Serialize parsed transaction into redacted structure for KeyDB TTL buffer."""
    return {
        "transaction_id": txn.transaction_id,
        "date": txn.transaction_datetime.strftime("%Y-%m-%d"),
        "amount_inr": txn.amount_inr,
        "direction": txn.direction,
        "reference": _extract_ref(txn),
        "narration_redacted": txn.narration_redacted,
        "platform_id": txn.platform_id,
        "source_record_type": txn.source_record_type,
        "category": txn.transaction_category,
        "verification_status": txn.verification_status,
        "source_file_reference": txn.source_file_reference,
    }


def cross_reconcile_statements(bank_statements: List[Any], payout_statements: List[Any]) -> Dict[str, Any]:
    """
    Core reconciliation engine across bank statements and payout slips:
    - Detects duplicate & conflicting records in payouts and bank rows.
    - Matches payout credits to bank credits:
        1) Exact reference/UTR match -> INDEPENDENTLY_VERIFIED
        2) Unique date (±3 days) + amount (±1 INR) -> supporting match (flagged for review)
    - Leaves unmatched payout credits as UNMATCHED (NOT promoted to verified income!).
    - Leaves unmatched bank credits as PROBABLE.
    """
    from gigwala_statements.canonical import CREDIT, INDEPENDENTLY_VERIFIED, PROBABLE, Transaction

    bank_credits: List[Any] = []
    bank_debits: List[Any] = []
    for bs in bank_statements:
        for t in bs.transactions:
            if t.direction == CREDIT:
                bank_credits.append(t)
            else:
                bank_debits.append(t)

    payout_credits: List[Any] = []
    payout_debits: List[Any] = []
    for ps in payout_statements:
        for t in ps.transactions:
            if t.direction == CREDIT:
                payout_credits.append(t)
            else:
                payout_debits.append(t)

    duplicates: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    seen_payout_by_ref: Dict[str, Any] = {}
    seen_payout_by_sig: Dict[Tuple, Any] = {}
    clean_payouts: List[Any] = []

    for pt in payout_credits:
        ref = _extract_ref(pt)
        sig = (pt.transaction_datetime.date().isoformat(), round(pt.amount_inr, 2), pt.platform_id or "")
        if ref and ref in seen_payout_by_ref:
            prior = seen_payout_by_ref[ref]
            if abs(prior.amount_inr - pt.amount_inr) <= 1.0:
                duplicates.append({"reference": ref, "amount_inr": pt.amount_inr, "date": sig[0], "reason": "Duplicate payout reference"})
            else:
                conflicts.append({
                    "reference": ref,
                    "amounts": [prior.amount_inr, pt.amount_inr],
                    "reason": "Conflicting amounts for same payout reference",
                })
            continue
        if not ref and sig in seen_payout_by_sig:
            duplicates.append({"reference": None, "amount_inr": pt.amount_inr, "date": sig[0], "reason": "Duplicate date/amount/platform payout"})
            continue

        if ref:
            seen_payout_by_ref[ref] = pt
        seen_payout_by_sig[sig] = pt
        clean_payouts.append(pt)

    # Index bank credits by reference (also detect bank duplicate/conflict refs)
    bank_by_ref: Dict[str, List[int]] = {}
    for idx, bt in enumerate(bank_credits):
        bref = _extract_ref(bt)
        if bref:
            bank_by_ref.setdefault(bref, []).append(idx)

    matched_bank_indices: set[int] = set()
    matched_records: List[Dict[str, Any]] = []
    unmatched_payouts: List[Dict[str, Any]] = []
    verified_transactions: List[Transaction] = []

    # Pass 1: Exact reference matching
    remaining_payouts: List[Any] = []
    for pt in clean_payouts:
        pref = _extract_ref(pt)
        if pref and pref in bank_by_ref:
            candidates = [i for i in bank_by_ref[pref] if i not in matched_bank_indices]
            if not candidates:
                duplicates.append({"reference": pref, "amount_inr": pt.amount_inr, "reason": "Bank credit already matched to another payout"})
                continue
            b_idx = candidates[0]
            bt = bank_credits[b_idx]
            if abs(bt.amount_inr - pt.amount_inr) > 1.0:
                conflicts.append({
                    "reference": pref,
                    "payout_amount": pt.amount_inr,
                    "bank_amount": bt.amount_inr,
                    "reason": f"Amount mismatch on reference {pref}: payout ₹{pt.amount_inr:.2f} vs bank ₹{bt.amount_inr:.2f}",
                })
                matched_bank_indices.add(b_idx)
                continue

            matched_bank_indices.add(b_idx)
            matched_records.append({
                "method": "bank_reference",
                "reference": pref,
                "amount_inr": bt.amount_inr,
                "date": bt.transaction_datetime.strftime("%Y-%m-%d"),
                "platform": pt.platform_id,
                "provenance": f"{pt.source_file_reference} <-> {bt.source_file_reference}",
            })
            # Promote bank credit to INDEPENDENTLY_VERIFIED with platform attribution
            verified_transactions.append(
                Transaction(
                    worker_id=bt.worker_id,
                    transaction_id=bt.transaction_id,
                    transaction_datetime=bt.transaction_datetime,
                    amount_inr=bt.amount_inr,
                    direction=CREDIT,
                    narration_redacted=bt.narration_redacted,
                    counterparty_token=pt.counterparty_token or bt.counterparty_token,
                    platform_id=pt.platform_id or bt.platform_id,
                    source_account_token=bt.source_account_token,
                    source_record_type="RECONCILED_PLATFORM_BANK",
                    transaction_category=pt.transaction_category,
                    classification_confidence=0.99,
                    verification_status=INDEPENDENTLY_VERIFIED,
                    verification_evidence=f"bank reference {pref} matched between payout slip and bank statement",
                    worker_confirmed_category=None,
                    balance_after_inr=bt.balance_after_inr,
                    source_file_reference=bt.source_file_reference,
                )
            )
        else:
            remaining_payouts.append(pt)

    # Pass 2: Supporting date (±3d) + amount (±1 INR) matching when reference unavailable
    supporting_match_count = 0
    for pt in remaining_payouts:
        pdate = pt.transaction_datetime.date()
        matches = []
        for idx, bt in enumerate(bank_credits):
            if idx in matched_bank_indices:
                continue
            bdate = bt.transaction_datetime.date()
            if abs((bdate - pdate).days) <= 3 and abs(bt.amount_inr - pt.amount_inr) <= 1.0:
                matches.append(idx)

        if len(matches) == 1:
            b_idx = matches[0]
            bt = bank_credits[b_idx]
            matched_bank_indices.add(b_idx)
            supporting_match_count += 1
            matched_records.append({
                "method": "date_amount_supporting",
                "reference": _extract_ref(bt),
                "amount_inr": bt.amount_inr,
                "date": bt.transaction_datetime.strftime("%Y-%m-%d"),
                "platform": pt.platform_id,
                "provenance": f"{pt.source_file_reference} ~ {bt.source_file_reference} (date/amount supporting)",
            })
            verified_transactions.append(
                Transaction(
                    worker_id=bt.worker_id,
                    transaction_id=bt.transaction_id,
                    transaction_datetime=bt.transaction_datetime,
                    amount_inr=bt.amount_inr,
                    direction=CREDIT,
                    narration_redacted=bt.narration_redacted,
                    counterparty_token=pt.counterparty_token or bt.counterparty_token,
                    platform_id=pt.platform_id or bt.platform_id,
                    source_account_token=bt.source_account_token,
                    source_record_type="RECONCILED_SUPPORTING",
                    transaction_category=pt.transaction_category,
                    classification_confidence=0.82,
                    verification_status=INDEPENDENTLY_VERIFIED,
                    verification_evidence="supporting date and amount match with bank credit (no bank ref)",
                    worker_confirmed_category=None,
                    balance_after_inr=bt.balance_after_inr,
                    source_file_reference=bt.source_file_reference,
                )
            )
        elif len(matches) > 1:
            duplicates.append({
                "reference": _extract_ref(pt),
                "amount_inr": pt.amount_inr,
                "date": pdate.isoformat(),
                "reason": "Ambiguous multiple date/amount bank matches; manual review required",
            })
        else:
            unmatched_payouts.append({
                "reference": _extract_ref(pt),
                "amount_inr": pt.amount_inr,
                "date": pdate.isoformat(),
                "platform": pt.platform_id,
                "provenance": pt.source_file_reference,
            })

    # Remaining unmatched bank credits stay PROBABLE (bank evidence only)
    unmatched_bank_txns: List[Transaction] = []
    for idx, bt in enumerate(bank_credits):
        if idx not in matched_bank_indices:
            unmatched_bank_txns.append(
                Transaction(
                    worker_id=bt.worker_id,
                    transaction_id=bt.transaction_id,
                    transaction_datetime=bt.transaction_datetime,
                    amount_inr=bt.amount_inr,
                    direction=bt.direction,
                    narration_redacted=bt.narration_redacted,
                    counterparty_token=bt.counterparty_token,
                    platform_id=bt.platform_id,
                    source_account_token=bt.source_account_token,
                    source_record_type=bt.source_record_type,
                    transaction_category=bt.transaction_category,
                    classification_confidence=bt.classification_confidence,
                    verification_status=PROBABLE if bt.verification_status == INDEPENDENTLY_VERIFIED else bt.verification_status,
                    verification_evidence=bt.verification_evidence,
                    worker_confirmed_category=bt.worker_confirmed_category,
                    balance_after_inr=bt.balance_after_inr,
                    source_file_reference=bt.source_file_reference,
                )
            )

    all_engine_txns = verified_transactions + unmatched_bank_txns + bank_debits + payout_debits

    verified_income = round(sum(t.amount_inr for t in verified_transactions), 2)
    probable_income = round(sum(t.amount_inr for t in unmatched_bank_txns), 2)
    total_payout_claimed = round(sum(t.amount_inr for t in clean_payouts), 2)

    # Determine overall reconciliation status
    manual_review_required = False
    if conflicts:
        recon_status = "conflicting"
        manual_review_required = True
    elif duplicates:
        recon_status = "duplicate"
        manual_review_required = True
    elif payout_statements and not bank_statements:
        recon_status = "unmatched"
        manual_review_required = True
    elif payout_statements and len(matched_records) == 0:
        recon_status = "unmatched"
        manual_review_required = True
    elif payout_statements and unmatched_payouts:
        recon_status = "partially_verified"
        manual_review_required = len(unmatched_payouts) > len(matched_records)
    elif payout_statements and matched_records:
        if supporting_match_count > len(matched_records) / 2:
            recon_status = "partially_verified"
            manual_review_required = True
        else:
            recon_status = "verified"
    elif bank_statements:
        recon_status = "partially_verified"
        manual_review_required = True
    else:
        recon_status = "unverified"
        manual_review_required = True

    return {
        "reconciliation_status": recon_status,
        "matched_count": len(matched_records),
        "supporting_match_count": supporting_match_count,
        "unmatched_payout_count": len(unmatched_payouts),
        "duplicate_count": len(duplicates),
        "conflicting_count": len(conflicts),
        "verified_income_inr": verified_income,
        "probable_income_inr": probable_income,
        "total_payout_claimed_inr": total_payout_claimed,
        "manual_review_required": manual_review_required,
        "matched_records": matched_records,
        "unmatched_payouts": unmatched_payouts,
        "duplicates": duplicates,
        "conflicts": conflicts,
        "engine_transactions": all_engine_txns,
    }


def _resolve_doc_path(file_path: str) -> Optional[str]:
    if not file_path:
        return None
    if os.path.isabs(file_path) and os.path.exists(file_path):
        return file_path
    rel = str(backend_dir / file_path)
    if os.path.exists(rel):
        return rel
    return None


def reconcile_worker_documents(worker_id: str) -> Dict[str, Any]:
    """Re-evaluates and cross-reconciles all uploaded valid documents for a worker."""
    salt = load_data_salt()
    docs = execute_query(
        "SELECT * FROM uploaded_documents WHERE worker_id = ? ORDER BY created_at ASC",
        (worker_id,),
    )
    bank_stmts = []
    payout_stmts = []
    bank_doc_ids = []
    payout_doc_ids = []

    stmt_source = UploadedStatementSource()
    payout_source = UploadedPayoutSource()

    for d in docs:
        resolved = _resolve_doc_path(d.get("file_path", ""))
        if not resolved:
            continue
        if d["document_type"] == "bank_statement" and d["status"] not in ("reconciliation_failed", "conflicting"):
            try:
                stmt, recon = stmt_source.ingest(resolved, worker_id, salt)
                if recon.get("status") == "RECONCILED":
                    bank_stmts.append(stmt)
                    bank_doc_ids.append(d["id"])
            except Exception as exc:
                logger.warning("Skipping unreconcilable bank file %s: %s", d["filename"], exc)
        elif d["document_type"] == "platform_payout":
            try:
                pstmt = payout_source.ingest(resolved, worker_id, d.get("platform_name") or "Swiggy", salt)
                payout_stmts.append(pstmt)
                payout_doc_ids.append(d["id"])
            except Exception as exc:
                logger.warning("Skipping payout file %s: %s", d["filename"], exc)

    recon_summary = cross_reconcile_statements(bank_stmts, payout_stmts)

    # Persist temporary reconciliation details in KeyDB with TTL
    recon_id = f"rec_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"
    transient_key = f"gw:transient:recon:{worker_id}:{recon_id}"
    set_transient_json(
        transient_key,
        {
            "matched_records": recon_summary["matched_records"],
            "unmatched_payouts": recon_summary["unmatched_payouts"],
            "duplicates": recon_summary["duplicates"],
            "conflicts": recon_summary["conflicts"],
        },
        ttl_seconds=KEYDB_CONFIG["transient_ttl"],
    )

    provenance = {
        "bank_docs": bank_doc_ids,
        "payout_docs": payout_doc_ids,
        "matched_count": recon_summary["matched_count"],
        "supporting_match_count": recon_summary["supporting_match_count"],
        "unmatched_payout_count": recon_summary["unmatched_payout_count"],
        "duplicate_count": recon_summary["duplicate_count"],
        "conflicting_count": recon_summary["conflicting_count"],
        "source_mode": "UPLOADED_DOCUMENTS_ONLY",
    }

    now = datetime.now(timezone.utc).isoformat()
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO document_reconciliations (
                id, worker_id, bank_doc_id, payout_doc_id, reconciliation_status,
                matched_count, unmatched_payout_count, duplicate_count, conflicting_count,
                verified_income_inr, probable_income_inr, manual_review_required,
                provenance_json, keydb_transient_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                recon_id,
                worker_id,
                bank_doc_ids[0] if bank_doc_ids else None,
                payout_doc_ids[0] if payout_doc_ids else None,
                recon_summary["reconciliation_status"],
                recon_summary["matched_count"],
                recon_summary["unmatched_payout_count"],
                recon_summary["duplicate_count"],
                recon_summary["conflicting_count"],
                recon_summary["verified_income_inr"],
                recon_summary["probable_income_inr"],
                1 if recon_summary["manual_review_required"] else 0,
                json.dumps(provenance),
                transient_key,
                now,
            ),
        )

    return {**recon_summary, "reconciliation_id": recon_id, "keydb_transient_key": transient_key}


def process_uploaded_document(
    doc_id: str,
    worker_id: str,
    document_type: str,
    platform_name: str,
    file_path: str,
    filename: str,
) -> Dict[str, Any]:
    """
    Parses an uploaded document, stores transient extraction in KeyDB (with TTL),
    validates mathematical balance invariants, and runs cross-document reconciliation
    against existing bank statements / payout slips.
    """
    from gigwala_statements.canonical import StatementError

    salt = load_data_salt()
    status = "processing"
    recon_status = "pending"
    opening_bal = 0.0
    closing_bal = 0.0
    calculated_closing = 0.0
    gap = 0.0
    total_credits = 0.0
    total_debits = 0.0
    verified_share = 0.0
    dup_count = 0
    unmatched_count = 0
    conflicting_count = 0
    transient_key: Optional[str] = None
    details: Dict[str, Any] = {
        "transactions_count": 0,
        "matched_settlements": 0,
        "warnings": [],
        "reconciled": False,
        "evidence_provenance": "uploaded_document_parser",
    }

    try:
        if document_type == "bank_statement":
            try:
                stmt, recon = UploadedStatementSource().ingest(file_path, worker_id, salt)
                opening_bal = float(recon.get("opening") or 0.0)
                closing_bal = float(recon.get("closing") or 0.0)
                total_credits = float(recon.get("credits") or 0.0)
                total_debits = float(recon.get("debits") or 0.0)
                calculated_closing = float(recon.get("expected_closing") or (opening_bal + total_credits - total_debits))
                gap = abs(float(recon.get("gap") or 0.0))

                details["transactions_count"] = len(stmt.transactions)
                details["account_token"] = stmt.account_token
                if stmt.period:
                    details["date_range"] = {
                        "start": stmt.period[0].isoformat(),
                        "end": stmt.period[1].isoformat(),
                    }

                # Store temporary extracted rows in KeyDB with TTL
                transient_key = f"gw:transient:doc_extract:{doc_id}"
                set_transient_json(
                    transient_key,
                    {
                        "doc_id": doc_id,
                        "worker_id": worker_id,
                        "account_token": stmt.account_token,
                        "transactions": [_sanitize_txn_for_transient(t) for t in stmt.transactions],
                    },
                    ttl_seconds=KEYDB_CONFIG["transient_ttl"],
                )

                if recon.get("status") == "RECONCILED":
                    # Bank statement alone is NOT independently verified until matched with payout slips!
                    details["reconciled"] = True
                    details["message"] = (
                        f"Bank statement balance reconciled (Gap: ₹{gap:.2f}). "
                        "Awaiting platform payout slips for independent verification."
                    )
                    # Temporarily mark partially_verified before cross-reconciliation check
                    status = "partially_verified"
                    recon_status = "partially_verified"
                elif recon.get("status") == "UNVERIFIED":
                    status = "manual_review_required"
                    recon_status = "manual_review_required"
                    details["reconciled"] = False
                    details["message"] = recon.get("detail", "Opening or closing balance missing")
                else:
                    status = "reconciliation_failed"
                    recon_status = "conflicting"
                    conflicting_count = 1
                    details["reconciled"] = False
                    details["message"] = (
                        f"Balance mismatch: Opening (₹{opening_bal:,.2f}) + Credits (₹{total_credits:,.2f}) "
                        f"- Debits (₹{total_debits:,.2f}) = ₹{calculated_closing:,.2f}, Closing = ₹{closing_bal:,.2f} (Gap: ₹{gap:,.2f})"
                    )
            except StatementError as se:
                status = "reconciliation_failed"
                recon_status = "conflicting"
                details["error"] = str(se)
            except Exception as pe:
                logger.warning("Bank parse warning for %s: %s", filename, pe)
                status = "manual_review_required"
                recon_status = "manual_review_required"
                details["error"] = f"Parser could not extract structured transactions: {pe}. Flagged for manual review."

        elif document_type == "platform_payout":
            try:
                pstmt = UploadedPayoutSource().ingest(file_path, worker_id, platform_name or "Swiggy", salt)
                total_credits = pstmt.credits()
                total_debits = pstmt.debits()
                details["transactions_count"] = len(pstmt.transactions)
                details["platforms"] = sorted({t.platform_id for t in pstmt.transactions if t.platform_id})
                details["payout_count"] = sum(1 for t in pstmt.transactions if t.direction == "CREDIT")

                transient_key = f"gw:transient:doc_extract:{doc_id}"
                set_transient_json(
                    transient_key,
                    {
                        "doc_id": doc_id,
                        "worker_id": worker_id,
                        "account_token": pstmt.account_token,
                        "transactions": [_sanitize_txn_for_transient(t) for t in pstmt.transactions],
                    },
                    ttl_seconds=KEYDB_CONFIG["transient_ttl"],
                )

                # Never mark verified simply because it parsed! Must reconcile against bank statements below.
                status = "unmatched"
                recon_status = "unmatched"
                details["message"] = (
                    f"Parsed {details['payout_count']} payout records totaling ₹{total_credits:,.2f}. "
                    "Running cross-reconciliation against uploaded bank statements..."
                )
            except Exception as pe:
                logger.warning("Payout parse error for %s: %s", filename, pe)
                status = "manual_review_required"
                recon_status = "manual_review_required"
                details["error"] = f"Platform payout parse error: {pe}. Routed to manual review."

        else:
            status = "manual_review_required"
            recon_status = "manual_review_required"
            details["message"] = "Supporting document stored; requires credit officer verification."

    except Exception as exc:
        logger.error("Error processing document %s: %s", doc_id, exc)
        status = "manual_review_required"
        recon_status = "manual_review_required"
        details["error"] = str(exc)

    # Ensure uploaded_documents row exists (in case process_uploaded_document is called directly in tests/scripts)
    existing_doc = execute_one("SELECT id FROM uploaded_documents WHERE id = ?", (doc_id,))
    if not existing_doc:
        now_ins = datetime.now(timezone.utc).isoformat()
        fsize = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        execute_update(
            """
            INSERT INTO uploaded_documents (
                id, worker_id, document_type, platform_name, filename,
                file_path, file_size, mime_type, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'application/octet-stream', 'uploaded', ?)
            """,
            (doc_id, worker_id, document_type, platform_name, filename, file_path, fsize, now_ins),
        )

    # First persist parsed metadata so cross-reconciliation sees this file
    execute_update(
        """
        UPDATE uploaded_documents SET
            status = ?, reconciliation_status = ?, opening_balance = ?, closing_balance = ?,
            calculated_closing = ?, reconciliation_gap = ?, total_credits = ?, total_debits = ?,
            verified_share = ?, duplicate_count = ?, unmatched_count = ?, conflicting_count = ?,
            keydb_transient_key = ?, reconciliation_details = ?
        WHERE id = ?
        """,
        (
            status, recon_status, opening_bal, closing_bal, calculated_closing, gap,
            total_credits, total_debits, verified_share, dup_count, unmatched_count,
            conflicting_count, transient_key, json.dumps(details), doc_id,
        ),
    )

    # If parsing succeeded for bank_statement or platform_payout, cross-reconcile worker's uploaded records
    if document_type in ("bank_statement", "platform_payout") and status not in ("reconciliation_failed", "manual_review_required"):
        recon_res = reconcile_worker_documents(worker_id)
        dup_count = recon_res["duplicate_count"]
        unmatched_count = recon_res["unmatched_payout_count"]
        conflicting_count = recon_res["conflicting_count"]
        total_in = recon_res["verified_income_inr"] + recon_res["probable_income_inr"]
        verified_share = round(recon_res["verified_income_inr"] / total_in, 4) if total_in > 0 else 0.0
        recon_status = recon_res["reconciliation_status"]
        status = recon_status

        details["matched_settlements"] = recon_res["matched_count"]
        details["supporting_matches"] = recon_res["supporting_match_count"]
        details["unmatched_payouts"] = unmatched_count
        details["duplicates"] = dup_count
        details["conflicts"] = conflicting_count
        details["verified_income_inr"] = recon_res["verified_income_inr"]
        details["probable_income_inr"] = recon_res["probable_income_inr"]
        details["manual_review_required"] = recon_res["manual_review_required"]
        if recon_status == "verified":
            details["message"] = (
                f"Cross-reconciled {recon_res['matched_count']} payout settlements with bank credits "
                f"(Verified: ₹{recon_res['verified_income_inr']:,.2f})."
            )
        elif recon_status == "partially_verified":
            details["message"] = (
                f"Partially verified: {recon_res['matched_count']} matched, "
                f"{unmatched_count} unmatched payouts, probable bank credits ₹{recon_res['probable_income_inr']:,.2f}."
            )
        elif recon_status == "unmatched":
            details["message"] = (
                f"Unmatched: {unmatched_count} payout records could not be matched to a reconciled bank statement."
            )
        elif recon_status == "duplicate":
            details["message"] = f"Duplicate transactions detected ({dup_count}); flagged for manual review."
        elif recon_status == "conflicting":
            details["message"] = f"Conflicting amounts/references detected ({conflicting_count}); manual review required."

        execute_update(
            """
            UPDATE uploaded_documents SET
                status = ?, reconciliation_status = ?, verified_share = ?,
                duplicate_count = ?, unmatched_count = ?, conflicting_count = ?,
                reconciliation_details = ?
            WHERE id = ?
            """,
            (
                status, recon_status, verified_share, dup_count, unmatched_count,
                conflicting_count, json.dumps(details), doc_id,
            ),
        )

    worker = execute_one("SELECT user_id FROM worker_profiles WHERE id = ?", (worker_id,))
    if worker and worker.get("user_id"):
        notif_type = "success" if status == "verified" else ("warning" if status in ("partially_verified", "unmatched", "manual_review_required") else "urgent")
        create_notification(
            user_id=worker["user_id"],
            title=f"Document {status.replace('_', ' ').title()}",
            message=f"{filename}: {details.get('message', details.get('error', 'Status updated'))}",
            notif_type=notif_type,
            link="/worker/documents",
        )

    return {
        "doc_id": doc_id,
        "status": status,
        "reconciliation_status": recon_status,
        "evidence_origin": "UPLOADED_DOCUMENT_RECONCILIATION",
        "direct_bank_api_verified": False,
        "opening_balance": opening_bal,
        "closing_balance": closing_bal,
        "calculated_closing": calculated_closing,
        "reconciliation_gap": gap,
        "total_credits": total_credits,
        "total_debits": total_debits,
        "verified_share": verified_share,
        "duplicate_count": dup_count,
        "unmatched_count": unmatched_count,
        "conflicting_count": conflicting_count,
        "keydb_transient_key": transient_key,
        "details": details,
    }
