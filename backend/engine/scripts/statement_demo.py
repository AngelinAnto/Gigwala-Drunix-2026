"""End-to-end demonstration of the statement analyzer.

Builds synthetic statements in four shapes a real deployment meets:
  1. a bank CSV with separate Debit/Credit columns      (HDFC/Axis style)
  2. a bank CSV with one signed Amount column           (several banks)
  3. a bank PDF with a text layer                       (most common in practice)
  4. a platform payout statement, merged with the bank statement

Then parses, reconciles, classifies, aggregates to the 63 columns, and runs the
engine. The comparison at the end is the point: a bank statement alone cannot
produce verified income, and the run shows exactly what that costs.

Run: python scripts/statement_demo.py
"""
from __future__ import annotations

import csv
import json
import random
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine.engine import assess
from gigwala_engine.ingest import parse_row
from gigwala_engine.policy import DEFAULT_POLICY

from gigwala_statements.aggregate import aggregate
from gigwala_statements.canonical import (CREDIT, DEBIT, Statement, StatementError,
                                          dedupe, reconcile)
from gigwala_statements.parsers import parse_csv, parse_pdf

OUT = ROOT / "out" / "statements"
SALT = "demo-statement-salt"
WORKER = "GW_DEMO_RIDER"
LOAN_INR = 12_000
TENURE_DAYS = 45

random.seed(20261121)


# ---------------------------------------------------------------- fixtures
def build_transactions() -> list[dict]:
    """90 days of plausible rider activity, with a running balance."""
    start = date(2026, 8, 22)
    rows: list[dict] = []
    balance = 6_500.00

    def add(day: date, narration: str, amount: float, direction: str) -> None:
        nonlocal balance
        balance += amount if direction == CREDIT else -amount
        rows.append({"date": day, "narration": narration, "amount": round(amount, 2),
                     "direction": direction, "balance": round(balance, 2)})

    for offset in range(90):
        day = start + timedelta(days=offset)

        # platform settlements, 2-3 a week
        if day.weekday() in (0, 2, 4, 5) and random.random() < 0.9:
            platform = random.choice(["SWIGGY", "ZOMATO"])
            add(day, f"IMPS/CR/PLAT_{platform}_SETTLEMENT/REF_XXXX",
                round(random.uniform(700, 1_600), 2), CREDIT)
        # tips
        if random.random() < 0.35:
            add(day, "UPI/CR/CUSTOMER_TIP/REF_XXXX", round(random.uniform(20, 180), 2), CREDIT)
        # fuel every third day
        if offset % 3 == 0:
            add(day, "UPI/DR/HPCL_FUEL/REF_XXXX", round(random.uniform(250, 520), 2), DEBIT)
        # groceries twice a week
        if day.weekday() in (1, 5):
            add(day, "UPI/DR/BIGBASKET_KIRANA/REF_XXXX", round(random.uniform(400, 1_400), 2), DEBIT)
        # one EMI on the 5th of each month
        if day.day == 5:
            add(day, "NACH DR BAJAJ FIN EMI/REF_XXXX", 1_850.00, DEBIT)
        # a family remittance out
        if day.day == 12:
            add(day, "UPI/DR/FAMILY_REMIT/REF_XXXX", 2_000.00, DEBIT)

    # a loan disbursement that must NOT be counted as income
    add(date(2026, 9, 18), "NEFT/CR/NBFC_MICROLOAN_DISB/REF_XXXX", 10_000.00, CREDIT)
    # a refund
    add(date(2026, 10, 3), "UPI/CR/REFUND_ORDER_CANCEL/REF_XXXX", 240.00, CREDIT)

    rows.sort(key=lambda r: r["date"])
    # rebuild balances in date order
    balance = 6_500.00
    for row in rows:
        balance += row["amount"] if row["direction"] == CREDIT else -row["amount"]
        row["balance"] = round(balance, 2)
    return rows


def write_bank_csv_split(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Date", "Narration", "Chq/Ref No", "Withdrawal Amt", "Deposit Amt", "Closing Balance"])
        writer.writerow(["01/08/2026", "OPENING BALANCE", "", "", "", "6500.00"])
        for row in rows:
            writer.writerow([
                row["date"].strftime("%d/%m/%Y"), row["narration"], "REF0000",
                f"{row['amount']:.2f}" if row["direction"] == DEBIT else "",
                f"{row['amount']:.2f}" if row["direction"] == CREDIT else "",
                f"{row['balance']:.2f}",
            ])
        writer.writerow(["19/11/2026", "CLOSING BALANCE", "", "", "", f"{rows[-1]['balance']:.2f}"])


def write_bank_csv_signed(rows: list[dict], path: Path) -> None:
    """A different bank: one Amount column, Dr/Cr suffix, dd-MMM-yyyy dates."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Txn Date", "Transaction Remarks", "Amount", "Balance"])
        for row in rows:
            sign = "Cr" if row["direction"] == CREDIT else "Dr"
            writer.writerow([
                row["date"].strftime("%d-%b-%Y"),
                row["narration"],
                f"{row['amount']:,.2f} {sign}",
                f"{row['balance']:,.2f}",
            ])


def write_bank_pdf(rows: list[dict], path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title="Statement")
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=6.5, leading=8)
    head = ParagraphStyle("h", parent=body, fontName="Helvetica-Bold", textColor=colors.white)

    data = [[Paragraph(h, head) for h in ("Date", "Narration", "Debit", "Credit", "Balance")]]
    for row in rows:
        data.append([
            Paragraph(row["date"].strftime("%d/%m/%Y"), body),
            Paragraph(row["narration"], body),
            Paragraph(f"{row['amount']:,.2f}" if row["direction"] == DEBIT else "", body),
            Paragraph(f"{row['amount']:,.2f}" if row["direction"] == CREDIT else "", body),
            Paragraph(f"{row['balance']:,.2f}", body),
        ])
    table = Table(data, colWidths=[22 * mm, 82 * mm, 22 * mm, 22 * mm, 26 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B2A4A")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]))
    doc.build([
        Paragraph("<b>XYZ BANK LIMITED</b> &nbsp; Statement of Account", body),
        Spacer(1, 4 * mm),
        Paragraph(f"Account: 50100XXXXXXX21 &nbsp;&nbsp; Period: 22/08/2026 to 19/11/2026", body),
        Paragraph("Opening Balance 6,500.00", body),
        Spacer(1, 3 * mm), table, Spacer(1, 3 * mm),
        Paragraph(f"Closing Balance {rows[-1]['balance']:,.2f}", body),
    ])


def write_platform_csv(rows: list[dict], path: Path) -> None:
    """Only the platform's own payout lines: these are the verified ones."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Payout Date", "Description", "Amount", "Closing Balance"])
        balance = 0.0
        for row in rows:
            if "PLAT_" in row["narration"] and row["direction"] == CREDIT:
                balance += row["amount"]
                writer.writerow([row["date"].strftime("%d/%m/%Y"), row["narration"],
                                 f"{row['amount']:.2f}", f"{balance:.2f}"])


# ---------------------------------------------------------------- cross-source dedupe
def drop_bank_lines_covered_by_platform(bank: Statement, platform: Statement) -> tuple[Statement, int]:
    """The same settlement appears in both files. Counting it twice doubles income."""
    platform_keys = {
        (t.transaction_datetime.date(), round(t.amount_inr, 2), t.platform_id)
        for t in platform.transactions
    }
    kept, dropped = [], 0
    for txn in bank.transactions:
        key = (txn.transaction_datetime.date(), round(txn.amount_inr, 2), txn.platform_id)
        if txn.direction == CREDIT and txn.platform_id and key in platform_keys:
            dropped += 1
            continue
        kept.append(txn)
    return (Statement(source_file=bank.source_file, source_record_type=bank.source_record_type,
                      account_token=bank.account_token, opening_balance=bank.opening_balance,
                      closing_balance=bank.closing_balance, transactions=kept,
                      warnings=bank.warnings), dropped)


# ---------------------------------------------------------------- run
def run_case(label: str, statement: Statement, note: str = "") -> dict:
    merged, removed = dedupe(statement.transactions)
    statement = Statement(source_file=statement.source_file,
                          source_record_type=statement.source_record_type,
                          account_token=statement.account_token,
                          opening_balance=statement.opening_balance,
                          closing_balance=statement.closing_balance,
                          transactions=merged, warnings=statement.warnings)
    rec = reconcile(statement)
    period = statement.period
    result = aggregate(statement.transactions, WORKER, period[0], period[1], LOAN_INR, TENURE_DAYS)

    print(f"\n{label}")
    print(f"  parsed        {len(statement.transactions)} transactions, {removed} duplicates dropped")
    print(f"  reconcile     {rec['status']}  opening {rec.get('opening')} + credits {rec.get('credits')}"
          f" - debits {rec.get('debits')} -> {rec.get('expected_closing')} (stated {rec.get('closing')},"
          f" gap {rec.get('gap')})")
    print(f"  quality       {result.diagnostics['data_quality_flag']}: {result.diagnostics['data_quality_reason']}")
    print(f"  income        INR {result.diagnostics['income_total_90d_inr']:,.0f} over 90d, "
          f"verified share {result.diagnostics['income_verification_rate']:.0%}")
    print(f"  platforms     {', '.join(result.diagnostics['platforms_seen']) or 'none detected'}")
    if note:
        print(f"  note          {note}")

    assessment = assess(parse_row(result.row), DEFAULT_POLICY, salt=SALT, include_repayment=False)
    print(f"  ENGINE        band {assessment.capacity_band}  grade {assessment.evidence_grade}  "
          f"routing {assessment.routing}")
    return {"case": label, "reconciliation": rec, "diagnostics": result.diagnostics,
            "engine": {"band": assessment.capacity_band, "grade": assessment.evidence_grade,
                       "routing": assessment.routing, "gai": assessment.gai,
                       "reasons": [r.code for r in assessment.reason_codes]}}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = build_transactions()

    split_csv = OUT / "bank_hdfc_style.csv"
    signed_csv = OUT / "bank_signed_amount.csv"
    pdf_path = OUT / "bank_statement.pdf"
    platform_csv = OUT / "platform_payouts.csv"

    write_bank_csv_split(rows, split_csv)
    write_bank_csv_signed(rows, signed_csv)
    write_bank_pdf(rows, pdf_path)
    write_platform_csv(rows, platform_csv)

    print("=" * 96)
    print("  STATEMENT ANALYZER  -  four input shapes, one canonical output")
    print("=" * 96)
    print(f"  fixtures written to {OUT.relative_to(ROOT)}/")

    results = []

    bank_split = parse_csv(split_csv, WORKER, "BANK_STATEMENT", SALT)
    results.append(run_case("1. Bank CSV, separate Debit/Credit columns", bank_split,
                            "a bank statement can only ever produce PROBABLE income"))

    bank_signed = parse_csv(signed_csv, WORKER, "BANK_STATEMENT", SALT)
    results.append(run_case("2. Bank CSV, one signed Amount column (different bank)", bank_signed,
                            "same result from a different layout: the canonical record absorbs it"))

    bank_pdf = parse_pdf(pdf_path, WORKER, "BANK_STATEMENT", SALT)
    results.append(run_case("3. Bank PDF (text layer)", bank_pdf,
                            "direction inferred from the balance delta, then proven by reconciliation"))

    platform = parse_csv(platform_csv, WORKER, "PLATFORM_STATEMENT", SALT)
    bank_for_merge, dropped = drop_bank_lines_covered_by_platform(bank_split, platform)
    combined = Statement(source_file="bank+platform", source_record_type="BANK_STATEMENT",
                         account_token=bank_split.account_token,
                         opening_balance=bank_for_merge.opening_balance,
                         closing_balance=bank_for_merge.closing_balance,
                         transactions=bank_for_merge.transactions + platform.transactions)
    results.append(run_case("4. Bank statement + platform payout statement, merged", combined,
                            f"{dropped} settlements appeared in both files and were counted once"))

    (OUT / "statement_demo_report.json").write_text(json.dumps(results, indent=2) + "\n",
                                                    encoding="utf-8")

    print()
    print("=" * 96)
    print("  WHAT THE COMPARISON SHOWS")
    print("=" * 96)
    print("  Case 1-3: a bank statement alone classifies platform payouts by RULE, so the")
    print("           income is PROBABLE and the verification rate is 0%. The engine does")
    print("           not count it, the coverage flag becomes LOW_VERIFICATION, and the")
    print("           worker routes to manual review. That is the V2.1 rule working.")
    print("  Case 4:  adding the platform's own payout statement makes the same rupees")
    print("           INDEPENDENTLY_VERIFIED, and the pack becomes scoreable.")
    print()
    print("  So the analyzer needs both inputs. A bank statement tells you what the")
    print("  worker spends; a platform statement tells you what they earn, provably.")
    print()
    print(f"  wrote {(OUT / 'statement_demo_report.json').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
