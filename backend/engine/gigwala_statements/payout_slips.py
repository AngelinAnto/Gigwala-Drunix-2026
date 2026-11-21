"""Platform payout slips: the document that makes income verifiable.

A bank statement shows money arriving. A payout slip shows who sent it, for what
work, and over which period — which is exactly the evidence the engine needs to
promote income from PROBABLE to INDEPENDENTLY_VERIFIED.

The slips also carry a **bank reference** that appears in the bank statement, so
the two files can be matched on the reference rather than guessed at from dates
and amounts. That match is what stops the same settlement being counted twice.

This parser handles the three-table slip format: weekly delivery payouts, driver
settlements, and a small adjustments table for incentives and recoveries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

from .canonical import (CREDIT, DEBIT, Statement, StatementError, Transaction,
                        parse_amount, parse_date, redact, tokenise)
from .classify import CUSTOMER_PAYMENT, PLATFORM_PAYOUT, TIP, WORK_EXPENSE

#: Which platform a section of the slips belongs to, from the section heading.
PLATFORM_FROM_HEADING = (
    (r"food\s*app|delivery", "PLAT_GENERIC_FOOD"),
    (r"ride\s*app|driver|cab|trip", "PLAT_GENERIC_RIDE"),
    (r"swiggy|instamart", "PLAT_SWIGGY"),
    (r"zomato", "PLAT_ZOMATO"),
    (r"uber", "PLAT_UBER"),
    (r"ola", "PLAT_OLA"),
    (r"rapido", "PLAT_RAPIDO"),
    (r"blinkit", "PLAT_BLINKIT"),
    (r"zepto", "PLAT_ZEPTO"),
    (r"urban\s*company", "PLAT_URBANCOMPANY"),
    (r"porter", "PLAT_PORTER"),
)

PERIOD_RE = re.compile(
    r"(\d{1,2}\s+[A-Za-z]{3})\s*[-–]\s*(\d{1,2}\s+[A-Za-z]{3})"
)


@dataclass
class SlipRow:
    slip_no: str
    period_start: date | None
    period_end: date | None
    gross: float
    deductions: float
    net: float
    bank_ref: str | None
    platform_id: str
    units: int | None


def _platform_for(heading: str) -> str | None:
    low = heading.lower()
    for pattern, platform in PLATFORM_FROM_HEADING:
        if re.search(pattern, low):
            return platform
    return None


def _period(text: str, anchor: date) -> tuple[date | None, date | None]:
    """`27 Jul-02 Aug` carries no year; anchor it to the slip month."""
    match = PERIOD_RE.search(text or "")
    if not match:
        return None, None
    out = []
    for token in match.groups():
        day, month = token.split()
        parsed = parse_date(f"{day} {month} {anchor.year}")
        if parsed is None:
            return None, None
        out.append(parsed)
    start, end = out
    if end < start:  # a period spanning New Year
        end = end.replace(year=end.year + 1)
    return start, end


def _platform_from_shape(header_text: str, slip_prefix: str, fallback: str) -> str:
    """Identify the platform from the table's own shape, not its position on the page.

    Table order and heading order do not line up reliably, so a table is named by
    what it measures: trips and fares are a ride platform, orders and base pay are
    a delivery platform, and the slip number prefix confirms it.
    """
    prefix = (slip_prefix or "").upper()
    if prefix.startswith("RA"):
        return "PLAT_GENERIC_RIDE"
    if prefix.startswith("FA"):
        return "PLAT_GENERIC_FOOD"
    if "trip" in header_text or "fare collected" in header_text:
        return "PLAT_GENERIC_RIDE"
    if "order" in header_text or "base pay" in header_text:
        return "PLAT_GENERIC_FOOD"
    return fallback


def _rows_from_table(table: list[list], platform: str, anchor: date) -> list[SlipRow]:
    header = [str(c or "").strip().lower() for c in table[0]]
    header_text = " ".join(header)
    first_slip = ""
    if len(table) > 1 and table[1]:
        first_slip = str(table[1][0] or "")
    platform = _platform_from_shape(header_text, first_slip, platform)
    def find(*names):
        for i, h in enumerate(header):
            for n in names:
                if n in h:
                    return i
        return None

    net_i = find("net payout", "net settlement")
    if net_i is None:
        return []
    gross_i = find("gross", "fare collected")
    ded_i = find("deductions", "commission")
    ref_i = find("bank ref")
    slip_i = find("slip no")
    period_i = find("earning period")
    units_i = find("orders", "trips")

    rows = []
    for raw in table[1:]:
        cells = [str(c or "").strip() for c in raw]
        if not cells or cells[0].lower().startswith("total"):
            continue
        net = parse_amount(cells[net_i]) if net_i < len(cells) else None
        if net is None:
            continue
        start, end = _period(cells[period_i], anchor) if period_i is not None and period_i < len(cells) else (None, None)
        rows.append(SlipRow(
            slip_no=cells[slip_i] if slip_i is not None and slip_i < len(cells) else "",
            period_start=start,
            period_end=end,
            gross=parse_amount(cells[gross_i]) or 0.0 if gross_i is not None and gross_i < len(cells) else 0.0,
            deductions=parse_amount(cells[ded_i]) or 0.0 if ded_i is not None and ded_i < len(cells) else 0.0,
            net=net,
            bank_ref=(cells[ref_i] if ref_i is not None and ref_i < len(cells) and cells[ref_i] else None),
            platform_id=platform,
            units=int(parse_amount(cells[units_i]) or 0) if units_i is not None and units_i < len(cells) else None,
        ))
    return rows


def _adjustments(table: list[list], platform: str) -> list[tuple[date, str, str, float]]:
    header = [str(c or "").strip().lower() for c in table[0]]
    if not any("type" == h for h in header):
        return []
    idx = {h: i for i, h in enumerate(header)}
    out = []
    for raw in table[1:]:
        cells = [str(c or "").strip() for c in raw]
        if len(cells) < 4:
            continue
        day = parse_date(cells[idx.get("date", 0)])
        amount = parse_amount(cells[idx.get("amount", 3)])
        if day is None or amount is None:
            continue
        out.append((day, cells[idx.get("description", 1)],
                    cells[idx.get("type", 2)].lower(), amount))
    return out


def parse_payout_slips(
    path: str | Path,
    worker_id: str,
    salt: str = "statement-token",
    account_token: str | None = None,
) -> Statement:
    """Read a payout-slip PDF into the same canonical record as a bank statement."""
    import pdfplumber

    path = Path(path)
    token = account_token or tokenise(f"{worker_id}:{path.name}", salt)
    transactions: list[Transaction] = []
    index = 0
    slips: list[SlipRow] = []

    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            # the nearest section heading above the table names the platform
            headings = [line for line in text.splitlines()
                        if re.search(r"payouts|settlements|adjustments|deductions", line, re.I)]
            # slip periods carry no year, so anchor them to the page's own month
            month_year = re.search(r"([A-Z][a-z]+)\s+(20\d{2})", text)
            anchor = (parse_date(f"01 {month_year.group(1)} {month_year.group(2)}")
                      if month_year else None)
            if anchor is None:
                anchor = date(2026, 1, 1)
            tables = page.extract_tables() or []
            for t_i, table in enumerate(tables):
                if not table or not table[0]:
                    continue
                platform = (_platform_for(headings[min(t_i, len(headings) - 1)])
                            if headings else None) or "PLAT_UNKNOWN"
                header = " ".join(str(c or "").lower() for c in table[0])

                if "type" in header and "amount" in header:
                    for day, description, kind, amount in _adjustments(table, platform):
                        index += 1
                        direction = CREDIT if kind.startswith("credit") else DEBIT
                        category = (PLATFORM_PAYOUT if direction == CREDIT else WORK_EXPENSE)
                        transactions.append(_txn(
                            worker_id, index, datetime.combine(day, time(0, 0)), amount,
                            direction, f"{description} ({platform})", platform, None,
                            category, token, str(path),
                        ))
                    continue

                for slip in _rows_from_table(table, platform, anchor):
                    slips.append(slip)
                    when = slip.period_end or anchor
                    index += 1
                    transactions.append(_txn(
                        worker_id, index, datetime.combine(when, time(0, 0)), slip.net,
                        CREDIT,
                        f"{slip.slip_no} net payout {slip.platform_id}",
                        slip.platform_id, slip.bank_ref, PLATFORM_PAYOUT, token, str(path),
                    ))

    if not transactions:
        raise StatementError(f"{path.name}: no payout rows found; is this a payout slip PDF?")

    transactions.sort(key=lambda t: t.transaction_datetime)
    return Statement(
        source_file=str(path),
        source_record_type="PLATFORM_STATEMENT",
        account_token=token,
        opening_balance=None,
        closing_balance=None,
        transactions=transactions,
        warnings=[f"{len(slips)} payout slips parsed"],
    )


def _txn(worker_id, index, when, amount, direction, narration, platform, bank_ref,
         category, token, source_file) -> Transaction:
    return Transaction(
        worker_id=worker_id,
        transaction_id=f"SLIP-{index:04d}",
        transaction_datetime=when,
        amount_inr=round(amount, 2),
        direction=direction,
        narration_redacted=redact(narration),
        counterparty_token=f"CP_{platform}" if platform else None,
        platform_id=platform,
        source_account_token=token,
        source_record_type="PLATFORM_STATEMENT",
        transaction_category=category,
        classification_confidence=0.99,
        verification_status="INDEPENDENTLY_VERIFIED",
        verification_evidence="payout slip issued by the paying platform",
        worker_confirmed_category=None,
        balance_after_inr=None,
        source_file_reference=f"{Path(source_file).name}#{bank_ref or index}",
    )


def bank_references(statement: Statement) -> set[str]:
    """The bank refs a payout statement claims, for matching against a bank file."""
    refs = set()
    for txn in statement.transactions:
        marker = txn.source_file_reference.split("#")[-1]
        if marker and marker.upper().startswith("REF"):
            refs.add(marker.upper())
    return refs


def match_by_reference(bank: Statement, platform: Statement) -> tuple[Statement, dict]:
    """Remove bank credits that a payout slip already accounts for.

    Matching on the bank reference is exact; matching on date and amount is a
    guess. Where a reference is present we use it, and report what happened.
    """
    refs = bank_references(platform)
    kept, matched = [], 0
    for txn in bank.transactions:
        ref = (txn.source_file_reference.split("#")[-1] or "").upper()
        if txn.direction == CREDIT and ref in refs:
            matched += 1
            continue
        kept.append(txn)
    merged = Statement(
        source_file=bank.source_file, source_record_type=bank.source_record_type,
        account_token=bank.account_token, opening_balance=bank.opening_balance,
        closing_balance=bank.closing_balance, transactions=kept, warnings=bank.warnings,
    )
    return merged, {
        "slip_references": len(refs),
        "bank_credits_matched": matched,
        "bank_credits_remaining": len(kept),
        "method": "bank reference",
    }
