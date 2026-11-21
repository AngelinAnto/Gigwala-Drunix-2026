"""The canonical transaction record, reconciliation and redaction.

Every bank in India formats statements differently. The way to survive that is
not one clever parser; it is a single canonical record that every parser must
produce, plus a reconciliation test that proves the parse was complete.

The reconciliation is the important part. If opening balance plus every credit
minus every debit does not equal the closing balance, the parser lost or
duplicated rows, and the feature numbers built on top of it are wrong. So we
refuse the file instead of scoring it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Sequence

# --- evidence tiers, exactly as the engine defines them -------------------
INDEPENDENTLY_VERIFIED = "INDEPENDENTLY_VERIFIED"
WORKER_CONFIRMED = "WORKER_CONFIRMED"
PROBABLE = "PROBABLE"

CREDIT = "CREDIT"
DEBIT = "DEBIT"


class StatementError(ValueError):
    """The file could not be parsed into a trustworthy set of transactions."""


@dataclass(frozen=True)
class Transaction:
    """One statement line, in the shape Layer A expects."""

    worker_id: str
    transaction_id: str
    transaction_datetime: datetime
    amount_inr: float
    direction: str                     # CREDIT | DEBIT
    narration_redacted: str
    counterparty_token: str | None
    platform_id: str | None
    source_account_token: str
    source_record_type: str            # BANK_STATEMENT | PLATFORM_STATEMENT | UPI_EXPORT
    transaction_category: str
    classification_confidence: float
    verification_status: str           # INDEPENDENTLY_VERIFIED | WORKER_CONFIRMED | PROBABLE
    verification_evidence: str
    worker_confirmed_category: str | None
    balance_after_inr: float | None
    source_file_reference: str

    @property
    def signed_amount(self) -> float:
        return self.amount_inr if self.direction == CREDIT else -self.amount_inr


@dataclass
class Statement:
    """A parsed statement with its own reconciliation state."""

    source_file: str
    source_record_type: str
    account_token: str
    opening_balance: float | None
    closing_balance: float | None
    transactions: list[Transaction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def period(self) -> tuple[date, date] | None:
        if not self.transactions:
            return None
        dates = [t.transaction_datetime.date() for t in self.transactions]
        return min(dates), max(dates)

    def credits(self) -> float:
        return round(sum(t.amount_inr for t in self.transactions if t.direction == CREDIT), 2)

    def debits(self) -> float:
        return round(sum(t.amount_inr for t in self.transactions if t.direction == DEBIT), 2)


# --- reconciliation ------------------------------------------------------
def reconcile(statement: Statement, tolerance: float = 1.0) -> dict:
    """Opening + credits - debits must equal closing.

    `tolerance` is one rupee: banks round balances to the paisa but some exports
    carry a stray rounding line. Anything beyond that is a broken parse.
    """
    if statement.opening_balance is None or statement.closing_balance is None:
        return {
            "status": "UNVERIFIED",
            "detail": "opening or closing balance not found in the statement",
            "opening": statement.opening_balance,
            "closing": statement.closing_balance,
            "credits": statement.credits(),
            "debits": statement.debits(),
        }

    expected = statement.opening_balance + statement.credits() - statement.debits()
    gap = round(expected - statement.closing_balance, 2)
    ok = abs(gap) <= tolerance

    # A second, independent check: every running balance must step correctly.
    running = []
    balance = statement.opening_balance
    for txn in statement.transactions:
        balance += txn.signed_amount
        if txn.balance_after_inr is not None:
            running.append(abs(balance - txn.balance_after_inr) <= tolerance)

    return {
        "status": "RECONCILED" if ok else "MISMATCH",
        "opening": round(statement.opening_balance, 2),
        "closing": round(statement.closing_balance, 2),
        "credits": statement.credits(),
        "debits": statement.debits(),
        "expected_closing": round(expected, 2),
        "gap": gap,
        "transactions": len(statement.transactions),
        "running_balance_consistent": all(running) if running else None,
        "detail": (
            "opening + credits - debits equals the closing balance"
            if ok
            else f"parse is incomplete or duplicated: gap of {gap:,.2f}"
        ),
    }


def require_reconciled(statement: Statement, tolerance: float = 1.0) -> dict:
    report = reconcile(statement, tolerance)
    if report["status"] != "RECONCILED":
        raise StatementError(
            f"{statement.source_file}: {report['status']} - {report['detail']}. "
            "Refusing to build features from an unreconciled parse."
        )
    return report


# --- multi-month statements ----------------------------------------------
def combine(statements: Sequence[Statement], tolerance: float = 1.0) -> Statement:
    """Chain consecutive monthly statements into one continuous ledger.

    The chain is only trustworthy if each month's opening balance equals the
    previous month's closing balance. A break means transactions are missing
    between the two files, and every 90-day feature built on the gap would be
    wrong — so a break is an error, not a warning.
    """
    usable = [s for s in statements if s.transactions]
    if not usable:
        raise StatementError("no statements with transactions to combine")
    if len(usable) == 1:
        return usable[0]

    ordered = sorted(usable, key=lambda s: s.period[0])
    breaks: list[str] = []
    for previous, current in zip(ordered, ordered[1:]):
        if previous.closing_balance is None or current.opening_balance is None:
            breaks.append(f"{previous.source_file} -> {current.source_file}: balance missing")
            continue
        gap = round(previous.closing_balance - current.opening_balance, 2)
        if abs(gap) > tolerance:
            breaks.append(
                f"{previous.source_file} closes at {previous.closing_balance:,.2f} but "
                f"{current.source_file} opens at {current.opening_balance:,.2f} (gap {gap:,.2f})"
            )
    if breaks:
        raise StatementError(
            "statements do not chain; transactions are missing between them: " + "; ".join(breaks)
        )

    transactions, _ = dedupe([t for s in ordered for t in s.transactions])
    return Statement(
        source_file=" + ".join(Path(s.source_file).name for s in ordered),
        source_record_type=ordered[0].source_record_type,
        account_token=ordered[0].account_token,
        opening_balance=ordered[0].opening_balance,
        closing_balance=ordered[-1].closing_balance,
        transactions=transactions,
        warnings=[w for s in ordered for w in s.warnings],
    )


# --- redaction -----------------------------------------------------------
_ACCOUNT_RE = re.compile(r"\b\d{9,18}\b")
_IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_PHONE_RE = re.compile(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b")
_UPI_RE = re.compile(r"\b[\w.\-]{2,}@[a-zA-Z]{2,}\b")
_REF_RE = re.compile(r"\b(?:REF|RRN|UTR|TXN)[/:_\s]?[A-Z0-9]{4,}\b", re.IGNORECASE)
_CARD_RE = re.compile(r"\b(?:\d[ -]?){12,19}\b")


def tokenise(value: str, salt: str = "statement-token") -> str:
    """Stable pseudonym: the same account always maps to the same token."""
    digest = hashlib.sha256(f"{salt}|{value}".encode("utf-8")).hexdigest()[:12].upper()
    return f"TOK_{digest}"


def redact(narration: str) -> str:
    """Strip account numbers, IFSC, phone numbers, UPI handles and card numbers.

    What survives is the shape of the narration, which is all the classifier
    needs: `IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX`.
    """
    text = _IFSC_RE.sub("[IFSC]", narration)
    text = _CARD_RE.sub("[CARD]", text)
    text = _ACCOUNT_RE.sub("[ACCT]", text)
    text = _PHONE_RE.sub("[PHONE]", text)
    text = _UPI_RE.sub("[UPI]", text)
    text = _REF_RE.sub("[REF]", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def dedupe(transactions: Iterable[Transaction]) -> tuple[list[Transaction], int]:
    """Composite key (worker, source type, transaction id); conflicts are fatal."""
    seen: dict[tuple, Transaction] = {}
    removed = 0
    for txn in transactions:
        key = (txn.worker_id, txn.source_record_type, txn.transaction_id)
        prior = seen.get(key)
        if prior is None:
            seen[key] = txn
            continue
        if (prior.amount_inr, prior.direction, prior.transaction_datetime) == (
            txn.amount_inr, txn.direction, txn.transaction_datetime
        ):
            removed += 1
            continue
        raise StatementError(
            f"duplicate key {key} carries conflicting values; refusing to guess"
        )
    return list(seen.values()), removed


def parse_amount(text: str) -> float | None:
    """Indian statement amounts: 1,036.80 / 1036.80 / 1,036.80 Cr / 1,036.80 Dr."""
    if text is None:
        return None
    cleaned = str(text).strip().replace(",", "").replace("\u20b9", "").replace("INR", "")
    cleaned = cleaned.replace("Cr", "").replace("CR", "").replace("Dr", "").replace("DR", "")
    cleaned = cleaned.strip()
    if cleaned in {"", "-", "--"}:
        return None
    match = re.search(r"-?\d+(?:\.\d{1,2})?", cleaned)
    if not match:
        return None
    try:
        return abs(float(match.group(0)))
    except ValueError:
        return None


DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y",
    "%d %b %Y", "%d-%b-%Y", "%d %B %Y", "%Y-%m-%d", "%d.%m.%Y",
)


def parse_date(text: str) -> date | None:
    if text is None:
        return None
    candidate = str(text).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    match = re.search(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", candidate)
    if match:
        for fmt in DATE_FORMATS[:4]:
            try:
                return datetime.strptime(match.group(0), fmt).date()
            except ValueError:
                continue
    return None
