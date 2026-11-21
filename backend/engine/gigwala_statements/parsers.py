"""Parsers: one canonical output, several input shapes.

Two design choices do the heavy lifting against India's format chaos:

1. **Column mapping, not column position.** Every bank names its columns
   differently, so we map by alias and refuse the file when a required column is
   missing.
2. **Direction from the balance delta, not from a Dr/Cr column.** If the balance
   rose, the line was a credit. This works on PDFs where columns collapse, and
   it is self-checking: the reconciliation at the end proves it.

Neither replaces a per-bank fixture. A parser is certified for a format when a
real statement from that bank reconciles to the rupee.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Iterable, Sequence

from .canonical import (CREDIT, DEBIT, Statement, StatementError, Transaction,
                        parse_amount, parse_date, redact, tokenise)
from .classify import classify, evidence_tier

DATE_START = re.compile(r"^\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})")
AMOUNT_TOKEN = re.compile(r"-?\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|-?\d+\.\d{1,2}")

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("txn date", "transaction date", "value date", "posting date", "date"),
    "narration": ("narration", "description", "particulars", "remarks",
                  "transaction remarks", "details", "transaction details"),
    "debit": ("withdrawal amt", "withdrawal amount", "withdrawal", "debit amount",
              "debit", "dr"),
    "credit": ("deposit amt", "deposit amount", "deposit", "credit amount", "credit", "cr"),
    "amount": ("transaction amount", "amount", "amt"),
    "balance": ("closing balance", "running balance", "balance amount", "balance"),
    "reference": ("chq/ref no", "cheque no", "ref no", "reference", "transaction id", "txn id"),
}


@dataclass(frozen=True)
class ColumnMap:
    date: str
    narration: str
    debit: str | None = None
    credit: str | None = None
    amount: str | None = None
    balance: str | None = None
    reference: str | None = None

    def describe(self) -> str:
        parts = [f"date={self.date}", f"narration={self.narration}"]
        for name in ("debit", "credit", "amount", "balance", "reference"):
            value = getattr(self, name)
            if value:
                parts.append(f"{name}={value}")
        return ", ".join(parts)


def map_columns(header: Sequence[str]) -> ColumnMap:
    """Resolve a header row to canonical columns by alias, longest alias first."""
    normalised = {str(h).strip().lower(): str(h) for h in header}
    resolved: dict[str, str | None] = {}

    for field, aliases in COLUMN_ALIASES.items():
        found = None
        for alias in sorted(aliases, key=len, reverse=True):
            for low, original in normalised.items():
                if alias == low or (alias in low and len(alias) > 3):
                    found = original
                    break
            if found:
                break
        resolved[field] = found

    if not resolved["date"] or not resolved["narration"]:
        raise StatementError(
            "could not find a date and a narration column; got header: "
            + ", ".join(str(h) for h in header[:12])
        )
    if not (resolved["debit"] or resolved["credit"] or resolved["amount"]):
        raise StatementError(
            "could not find a debit/credit or amount column; got header: "
            + ", ".join(str(h) for h in header[:12])
        )
    return ColumnMap(**resolved)


def _build_transaction(
    worker_id: str,
    when: datetime,
    amount: float,
    direction: str,
    narration: str,
    balance: float | None,
    reference: str | None,
    source_record_type: str,
    source_file: str,
    account_token: str,
    salt: str,
    index: int,
) -> Transaction:
    cleaned = redact(narration)
    verdict = classify(cleaned, direction, source_record_type)
    tier, evidence = evidence_tier(verdict.category, source_record_type)
    ref = reference or f"{when:%Y%m%d}-{index:05d}"
    return Transaction(
        worker_id=worker_id,
        transaction_id=f"{Path(source_file).stem}-{index:05d}",
        transaction_datetime=when,
        amount_inr=round(amount, 2),
        direction=direction,
        narration_redacted=cleaned,
        counterparty_token=verdict.counterparty_token,
        platform_id=verdict.platform_id,
        source_account_token=account_token,
        source_record_type=source_record_type,
        transaction_category=verdict.category,
        classification_confidence=verdict.confidence,
        verification_status=tier,
        verification_evidence=evidence,
        worker_confirmed_category=None,
        balance_after_inr=round(balance, 2) if balance is not None else None,
        source_file_reference=f"{Path(source_file).name}#{ref}",
    )


# ---------------------------------------------------------------- row engine
def _statement_from_rows(
    rows: list[list],
    path: Path,
    worker_id: str,
    source_record_type: str,
    salt: str,
    account_token: str | None,
) -> Statement:
    """One row-processing path shared by CSV, TXT and XLSX."""
    if not rows:
        raise StatementError(f"{path.name}: file is empty")

    # Some exports prefix the header with title rows, so scan for the first row
    # that actually maps to canonical columns. A data row never does, which is
    # what stops us mistaking one for the header.
    header_index = None
    column_map = None
    for i, row in enumerate(rows[:15]):
        try:
            column_map = map_columns([str(c) for c in row])
            header_index = i
            break
        except StatementError:
            continue
    if header_index is None or column_map is None:
        raise StatementError(
            f"{path.name}: no header row with date and narration columns in the first 15 rows"
        )
    header = rows[header_index]
    token = account_token or tokenise(f"{worker_id}:{path.name}", salt)

    transactions: list[Transaction] = []
    opening = closing = None
    index = 0
    for raw in rows[header_index + 1:]:
        if not raw or all(not str(c).strip() for c in raw):
            continue
        record = {header[i]: raw[i] for i in range(min(len(header), len(raw)))}

        day = parse_date(record.get(column_map.date, ""))
        narration_text = str(record.get(column_map.narration, ""))
        balance_cell = (parse_amount(record.get(column_map.balance, ""))
                        if column_map.balance else None)

        # Opening and closing balance rows are often dated. They are not
        # transactions, and counting them would double the first credit.
        low_narration = narration_text.lower()
        # A single PDF often covers several months, each section restating an
        # opening and closing balance. The statement's opening is the FIRST one
        # and its closing is the LAST one; taking the last opening would reconcile
        # only the final month and refuse a perfectly good file.
        if "opening balance" in low_narration:
            if opening is None:
                opening = balance_cell
            continue
        if "closing balance" in low_narration:
            if balance_cell is not None:
                closing = balance_cell
            continue

        if day is None:
            text = " ".join(str(c) for c in raw)
            low = text.lower()
            if "opening balance" in low:
                opening = parse_amount(text.split("opening balance")[-1])
            elif "closing balance" in low:
                closing = parse_amount(text.split("closing balance")[-1])
            continue

        debit = parse_amount(record.get(column_map.debit, "")) if column_map.debit else None
        credit = parse_amount(record.get(column_map.credit, "")) if column_map.credit else None
        single = parse_amount(record.get(column_map.amount, "")) if column_map.amount else None
        balance = parse_amount(record.get(column_map.balance, "")) if column_map.balance else None

        if debit:
            amount, direction = debit, DEBIT
        elif credit:
            amount, direction = credit, CREDIT
        elif single:
            signed = str(record.get(column_map.amount, ""))
            direction = DEBIT if ("dr" in signed.lower() or signed.strip().startswith("-")) else CREDIT
            amount = single
        else:
            continue

        index += 1
        transactions.append(_build_transaction(
            worker_id, datetime.combine(day, time(0, 0)), amount, direction,
            narration_text, balance,
            record.get(column_map.reference) if column_map.reference else None,
            source_record_type, str(path), token, salt, index,
        ))

    if opening is None and transactions and transactions[0].balance_after_inr is not None:
        opening = round(transactions[0].balance_after_inr - transactions[0].signed_amount, 2)
    if closing is None and transactions and transactions[-1].balance_after_inr is not None:
        closing = transactions[-1].balance_after_inr

    return Statement(source_file=str(path), source_record_type=source_record_type,
                     account_token=token, opening_balance=opening, closing_balance=closing,
                     transactions=transactions)


# ---------------------------------------------------------------- CSV
def parse_csv(
    path: str | Path,
    worker_id: str,
    source_record_type: str = "BANK_STATEMENT",
    salt: str = "statement-token",
    account_token: str | None = None,
) -> Statement:
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        sample = handle.read(4096)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = [list(r) for r in csv.reader(handle, dialect)]
    return _statement_from_rows(rows, path, worker_id, source_record_type, salt, account_token)


# ---------------------------------------------------------------- XLSX
def parse_xlsx(
    path: str | Path,
    worker_id: str,
    source_record_type: str = "BANK_STATEMENT",
    salt: str = "statement-token",
    account_token: str | None = None,
) -> Statement:
    """Excel exports: the first sheet, values only. Formulas are not evaluated."""
    from openpyxl import load_workbook

    path = Path(path)
    workbook = load_workbook(str(path), data_only=True, read_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    rows = [[("" if cell is None else str(cell)) for cell in row]
            for row in sheet.iter_rows(values_only=True)]
    workbook.close()
    return _statement_from_rows(rows, path, worker_id, source_record_type, salt, account_token)


def map_columns_safe(row: Sequence[str]) -> list[str]:
    try:
        return [str(h) for h in row if str(h).strip()]
    except Exception:  # pragma: no cover - defensive
        return []


# ---------------------------------------------------------------- PDF
def parse_pdf(
    path: str | Path,
    worker_id: str,
    source_record_type: str = "BANK_STATEMENT",
    salt: str = "statement-token",
    account_token: str | None = None,
) -> Statement:
    """Text-layer PDFs only. A scanned statement needs OCR first.

    Two strategies, in order:

    1. **Table extraction.** Most statement PDFs are a grid, and pdfplumber can
       rebuild it. This is the reliable path: one cell per field, no guessing.
    2. **Line extraction.** Falls back to reading text line by line, where a row
       may collapse onto one line and direction comes from the balance delta.

    Statements that put every cell on its own line (common when a PDF has no
    ruling lines) defeat strategy 2 entirely and are rescued by strategy 1.
    """
    import pdfplumber

    path = Path(path)
    token = account_token or tokenise(f"{worker_id}:{path.name}", salt)
    lines: list[str] = []
    table_rows: list[list[str]] = []
    found_table = False

    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                cleaned = [["" if cell is None else str(cell) for cell in row] for row in table]
                if not cleaned:
                    continue
                # drop repeated header rows on continuation pages
                if table_rows and str(cleaned[0][0]).strip().lower().startswith("date"):
                    cleaned = cleaned[1:]
                table_rows.extend(cleaned)
                found_table = True
            text = page.extract_text() or ""
            lines.extend(text.splitlines())

    if found_table and table_rows:
        try:
            return _statement_from_rows(table_rows, path, worker_id,
                                        source_record_type, salt, account_token)
        except StatementError:
            pass  # fall through to the line strategy

    opening = closing = None
    transactions: list[Transaction] = []
    buffer: list[str] = []
    index = 0

    def flush() -> None:
        nonlocal index, opening, closing
        if not buffer:
            return
        first = buffer[0]
        match = DATE_START.match(first)
        if not match:
            buffer.clear()
            return
        day = parse_date(match.group(1))
        if day is None:
            buffer.clear()
            return
        rest = first[match.end():]
        tokens = AMOUNT_TOKEN.findall(rest)
        if len(tokens) < 2:
            buffer.clear()
            return

        balance = parse_amount(tokens[-1])
        amount = parse_amount(tokens[0])
        narration = AMOUNT_TOKEN.sub(" ", rest).strip() or " ".join(buffer[1:])
        narration = " ".join(part.strip() for part in [narration, *buffer[1:]] if part.strip())

        previous = transactions[-1].balance_after_inr if transactions else opening
        if amount is None:
            buffer.clear()
            return
        if balance is not None and previous is not None:
            direction = CREDIT if balance >= previous else DEBIT
        else:
            low = rest.lower()
            direction = DEBIT if (" dr" in low or "debit" in low) else CREDIT

        index += 1
        transactions.append(_build_transaction(
            worker_id, datetime.combine(day, time(0, 0)), amount, direction, narration,
            balance, None, source_record_type, str(path), token, salt, index,
        ))
        buffer.clear()

    for line in lines:
        low = line.lower()
        if "opening balance" in low:
            opening = parse_amount(line.split("opening balance")[-1])
            continue
        if "closing balance" in low:
            closing = parse_amount(line.split("closing balance")[-1])
            continue
        if DATE_START.match(line):
            flush()
            buffer = [line]
        elif buffer:
            buffer.append(line)
    flush()

    if opening is None and transactions and transactions[0].balance_after_inr is not None:
        opening = round(transactions[0].balance_after_inr - transactions[0].signed_amount, 2)
    if closing is None and transactions and transactions[-1].balance_after_inr is not None:
        closing = transactions[-1].balance_after_inr

    return Statement(source_file=str(path), source_record_type=source_record_type,
                     account_token=token, opening_balance=opening, closing_balance=closing,
                     transactions=transactions)


# ---------------------------------------------------------------- dispatch
def parse(path: str | Path, worker_id: str, source_record_type: str = "BANK_STATEMENT",
          salt: str = "statement-token") -> Statement:
    suffix = Path(path).suffix.lower()
    if suffix in {".csv", ".txt"}:
        return parse_csv(path, worker_id, source_record_type, salt)
    if suffix in {".xlsx", ".xlsm"}:
        return parse_xlsx(path, worker_id, source_record_type, salt)
    if suffix == ".pdf":
        return parse_pdf(path, worker_id, source_record_type, salt)
    if suffix == ".xls":
        raise StatementError(
            f"{Path(path).name}: legacy .xls is not supported; re-export as .xlsx or .csv"
        )
    raise StatementError(
        f"{Path(path).name}: unsupported file type {suffix!r} (csv, txt, xlsx, pdf)"
    )
