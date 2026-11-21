"""Tests for the statement analyzer."""

from __future__ import annotations

import csv
import pathlib
from datetime import date, datetime

import pytest

from gigwala_engine import schema
from gigwala_engine.ingest import parse_row
from gigwala_statements.aggregate import aggregate
from gigwala_statements.canonical import (CREDIT, DEBIT, Statement, StatementError,
                                          Transaction, dedupe, parse_amount, parse_date,
                                          reconcile, redact, require_reconciled, tokenise)
from gigwala_statements.classify import (DEBT_REPAYMENT, HOUSEHOLD_SPEND, LOAN_DISBURSEMENT,
                                         PLATFORM_PAYOUT, TIP, WORK_EXPENSE, classify,
                                         evidence_tier)
from gigwala_statements.parsers import map_columns, parse_csv

SALT = "test-salt"


# ---------------------------------------------------------------- redaction
def test_redact_removes_identifiers():
    text = redact("UPI/CR/9876543210@okhdfc/50100123456789/REF123456/ICIC0001234")
    assert "9876543210" not in text
    assert "50100123456789" not in text
    assert "ICIC0001234" not in text
    assert "REF123456" not in text


def test_redact_keeps_the_shape_of_the_narration():
    text = redact("IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX")
    assert "PLAT_SWIGGY" in text
    assert "SETTLEMENT" in text


def test_redact_removes_phone_numbers():
    assert "9876543210" not in redact("TRANSFER TO 9876543210")


def test_tokenise_is_stable_and_hides_the_input():
    a = tokenise("50100123456789", SALT)
    b = tokenise("50100123456789", SALT)
    assert a == b
    assert "50100123456789" not in a
    assert a.startswith("TOK_")


# ---------------------------------------------------------------- parsing primitives
@pytest.mark.parametrize("text,expected", [
    ("1,036.80", 1036.80),
    ("1036.8", 1036.8),
    ("1,036.80 Cr", 1036.80),
    ("1,036.80 Dr", 1036.80),
    ("-500.00", 500.0),
    ("", None),
    ("--", None),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("01/09/2026", date(2026, 9, 1)),
    ("1-9-2026", date(2026, 9, 1)),
    ("01-Sep-2026", date(2026, 9, 1)),
    ("2026-09-01", date(2026, 9, 1)),
])
def test_parse_date_formats(text, expected):
    assert parse_date(text) == expected


def test_parse_date_rejects_rubbish():
    assert parse_date("not a date") is None


# ---------------------------------------------------------------- classification
@pytest.mark.parametrize("narration,direction,expected", [
    ("IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX", CREDIT, PLATFORM_PAYOUT),
    ("UPI/CR/PLAT_ZOMATO_SETTLEMENT", CREDIT, PLATFORM_PAYOUT),
    ("UPI/CR/CUSTOMER_TIP", CREDIT, TIP),
    ("NEFT/CR/NBFC_MICROLOAN_DISB", CREDIT, LOAN_DISBURSEMENT),
    ("UPI/DR/HPCL_FUEL", DEBIT, WORK_EXPENSE),
    ("UPI/DR/BIGBASKET_KIRANA", DEBIT, HOUSEHOLD_SPEND),
    ("NACH DR BAJAJ FIN EMI", DEBIT, DEBT_REPAYMENT),
])
def test_classification_rules(narration, direction, expected):
    assert classify(narration, direction, "BANK_STATEMENT").category == expected


def test_platform_is_detected_from_the_narration():
    verdict = classify("IMPS/CR/PLAT_SWIGGY_SETTLEMENT", CREDIT, "BANK_STATEMENT")
    assert verdict.platform_id == "PLAT_SWIGGY"
    assert verdict.confidence >= 0.9


def test_unknown_narration_is_unclassified_not_guessed():
    verdict = classify("SOME RANDOM TEXT", CREDIT, "BANK_STATEMENT")
    assert "UNCLASSIFIED" in verdict.category
    assert verdict.confidence < 0.5


# ---------------------------------------------------------------- evidence tiers
def test_bank_statement_income_is_only_probable():
    tier, why = evidence_tier(PLATFORM_PAYOUT, "BANK_STATEMENT")
    assert tier == "PROBABLE"
    assert "did not attest" in why


def test_platform_statement_income_is_verified():
    tier, _ = evidence_tier(PLATFORM_PAYOUT, "PLATFORM_STATEMENT")
    assert tier == "INDEPENDENTLY_VERIFIED"


def test_non_income_is_never_verified():
    tier, _ = evidence_tier(LOAN_DISBURSEMENT, "PLATFORM_STATEMENT")
    assert tier != "INDEPENDENTLY_VERIFIED"


# ---------------------------------------------------------------- reconciliation
def _txn(amount, direction, balance, day=1, idx=1):
    return Transaction(
        worker_id="W1", transaction_id=f"T{idx}",
        transaction_datetime=datetime(2026, 9, day), amount_inr=amount,
        direction=direction, narration_redacted="X", counterparty_token=None,
        platform_id=None, source_account_token="TOK", source_record_type="BANK_STATEMENT",
        transaction_category=PLATFORM_PAYOUT, classification_confidence=0.9,
        verification_status="PROBABLE", verification_evidence="test",
        worker_confirmed_category=None, balance_after_inr=balance,
        source_file_reference="f#1",
    )


def test_reconciliation_passes_when_the_balance_ties():
    statement = Statement("f.csv", "BANK_STATEMENT", "TOK", 1000.0, 1500.0,
                          [_txn(600, CREDIT, 1600), _txn(100, DEBIT, 1500)])
    report = reconcile(statement)
    assert report["status"] == "RECONCILED"
    assert report["gap"] == 0.0


def test_reconciliation_fails_when_a_row_is_missing():
    statement = Statement("f.csv", "BANK_STATEMENT", "TOK", 1000.0, 1500.0,
                          [_txn(600, CREDIT, 1600)])  # the debit is missing
    report = reconcile(statement)
    assert report["status"] == "MISMATCH"
    assert abs(report["gap"]) > 1


def test_require_reconciled_refuses_a_broken_parse():
    statement = Statement("f.csv", "BANK_STATEMENT", "TOK", 1000.0, 1500.0, [_txn(600, CREDIT, 1600)])
    with pytest.raises(StatementError, match="Refusing to build features"):
        require_reconciled(statement)


def test_unverified_when_balances_are_absent():
    statement = Statement("f.csv", "BANK_STATEMENT", "TOK", None, None, [_txn(600, CREDIT, None)])
    assert reconcile(statement)["status"] == "UNVERIFIED"


# ---------------------------------------------------------------- dedupe
def test_dedupe_removes_exact_repeats():
    a = _txn(600, CREDIT, 1600, idx=1)
    b = _txn(600, CREDIT, 1600, idx=1)
    kept, removed = dedupe([a, b])
    assert len(kept) == 1 and removed == 1


def test_dedupe_refuses_conflicting_duplicates():
    a = _txn(600, CREDIT, 1600, idx=1)
    b = _txn(700, CREDIT, 1700, idx=1)
    with pytest.raises(StatementError, match="conflicting"):
        dedupe([a, b])


# ---------------------------------------------------------------- csv parsing
def _write_csv(path, rows, header=("Date", "Narration", "Withdrawal Amt", "Deposit Amt", "Closing Balance")):
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)


def test_map_columns_handles_different_bank_headers():
    a = map_columns(["Date", "Narration", "Withdrawal Amt", "Deposit Amt", "Closing Balance"])
    assert a.debit == "Withdrawal Amt" and a.credit == "Deposit Amt"
    b = map_columns(["Txn Date", "Transaction Remarks", "Amount", "Balance"])
    assert b.date == "Txn Date" and b.amount == "Amount"
    c = map_columns(["Value Date", "Particulars", "Debit", "Credit", "Balance"])
    assert c.date == "Value Date" and c.narration == "Particulars"


def test_map_columns_rejects_a_file_without_a_date(tmp_path):
    path = tmp_path / "bad.csv"
    _write_csv(path, [["x", "y", "1"]], header=("Narration", "Amount", "Balance"))
    with pytest.raises(StatementError, match="date"):
        parse_csv(path, "W1", salt=SALT)


def test_parse_csv_builds_reconciled_transactions(tmp_path):
    path = tmp_path / "bank.csv"
    _write_csv(path, [
        ["01/09/2026", "OPENING BALANCE", "", "", "1000.00"],
        ["02/09/2026", "IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX", "", "1500.00", "2500.00"],
        ["03/09/2026", "UPI/DR/HPCL_FUEL/REF_XXXX", "300.00", "", "2200.00"],
        ["04/09/2026", "CLOSING BALANCE", "", "", "2200.00"],
    ])
    statement = parse_csv(path, "W1", salt=SALT)
    assert len(statement.transactions) == 2
    assert statement.transactions[0].direction == CREDIT
    assert statement.transactions[1].direction == DEBIT
    assert reconcile(statement)["status"] == "RECONCILED"


def test_parse_csv_accepts_a_signed_amount_column(tmp_path):
    path = tmp_path / "bank2.csv"
    _write_csv(path, [
        ["02-Sep-2026", "IMPS/CR/PLAT_ZOMATO_SETTLEMENT", "1,500.00 Cr", "2,500.00"],
        ["03-Sep-2026", "UPI/DR/BIGBASKET_KIRANA", "300.00 Dr", "2,200.00"],
    ], header=("Txn Date", "Transaction Remarks", "Amount", "Balance"))
    statement = parse_csv(path, "W1", salt=SALT)
    assert [t.direction for t in statement.transactions] == [CREDIT, DEBIT]
    assert reconcile(statement)["status"] == "RECONCILED"


# ---------------------------------------------------------------- aggregation
def _sample_statement() -> Statement:
    txns = [
        _txn(1500, CREDIT, 2500, day=2, idx=1),
        _txn(1200, CREDIT, 3700, day=4, idx=2),
        _txn(300, DEBIT, 3400, day=5, idx=3),
        _txn(800, DEBIT, 2600, day=6, idx=4),
    ]
    txns[0] = Transaction(**{**txns[0].__dict__, "transaction_category": PLATFORM_PAYOUT,
                             "platform_id": "PLAT_SWIGGY",
                             "verification_status": "INDEPENDENTLY_VERIFIED"})
    txns[1] = Transaction(**{**txns[1].__dict__, "transaction_category": PLATFORM_PAYOUT,
                             "platform_id": "PLAT_ZOMATO",
                             "verification_status": "INDEPENDENTLY_VERIFIED"})
    txns[2] = Transaction(**{**txns[2].__dict__, "transaction_category": WORK_EXPENSE})
    txns[3] = Transaction(**{**txns[3].__dict__, "transaction_category": HOUSEHOLD_SPEND})
    return Statement("f.csv", "BANK_STATEMENT", "TOK", 1000.0, 2600.0, txns)


def test_aggregation_produces_every_required_field():
    result = aggregate(_sample_statement().transactions, "W1", date(2026, 9, 1),
                       date(2026, 9, 30), 5000, 30)
    missing = [f for f in schema.REQUIRED_FIELDS if f not in result.row or result.row[f] == ""]
    assert not missing, f"aggregator left required fields empty: {missing}"


def test_aggregated_row_parses_into_the_engine():
    result = aggregate(_sample_statement().transactions, "W1", date(2026, 9, 1),
                       date(2026, 9, 30), 5000, 30)
    record = parse_row(result.row)
    assert record.worker_id == "W1"
    assert record.requested_loan_paise == 500000


def test_verified_income_only_counts_verified_streams():
    result = aggregate(_sample_statement().transactions, "W1", date(2026, 9, 1),
                       date(2026, 9, 30), 5000, 30)
    assert result.row["verified_platform_income_30d_inr"] == 2700.0
    assert result.row["probable_platform_income_30d_inr"] == 0.0


def test_bank_only_income_is_probable_and_fails_the_coverage_flag(tmp_path):
    path = tmp_path / "bank.csv"
    _write_csv(path, [
        ["01/09/2026", "OPENING BALANCE", "", "", "1000.00"],
        ["02/09/2026", "IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX", "", "1500.00", "2500.00"],
        ["04/09/2026", "CLOSING BALANCE", "", "", "2500.00"],
    ])
    statement = parse_csv(path, "W1", salt=SALT)
    period = statement.period
    result = aggregate(statement.transactions, "W1", period[0], period[1], 5000, 30)
    assert result.row["probable_platform_income_30d_inr"] == 1500.0
    assert result.row["verified_platform_income_30d_inr"] == 0.0
    assert result.row["income_verification_rate_90d"] == 0.0


def test_unknown_columns_are_blank_not_zero():
    """A field the aggregator cannot measure must read as unknown, not as zero evidence."""
    result = aggregate([], "W1", date(2026, 9, 1), date(2026, 9, 30), 5000, 30)
    assert result.row["weekly_income_cv_90d"] == ""
    assert result.row["top_platform_income_share_90d"] == ""
    assert result.row["max_income_gap_days_90d"] == ""


# ---------------------------------------------------------------- excel
def test_parse_xlsx_reads_an_excel_export(tmp_path):
    from openpyxl import Workbook

    from gigwala_statements.parsers import parse_xlsx

    path = tmp_path / "bank.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Narration", "Withdrawal Amt", "Deposit Amt", "Closing Balance"])
    ws.append(["01/09/2026", "OPENING BALANCE", "", "", 1000.00])
    ws.append(["02/09/2026", "IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX", "", 1500.00, 2500.00])
    ws.append(["03/09/2026", "UPI/DR/HPCL_FUEL/REF_XXXX", 300.00, "", 2200.00])
    ws.append(["04/09/2026", "CLOSING BALANCE", "", "", 2200.00])
    wb.save(path)

    statement = parse_xlsx(path, "W1", salt=SALT)
    assert len(statement.transactions) == 2
    assert reconcile(statement)["status"] == "RECONCILED"


def test_legacy_xls_is_rejected_with_a_useful_message(tmp_path):
    from gigwala_statements.parsers import parse

    path = tmp_path / "old.xls"
    path.write_bytes(b"not really excel")
    with pytest.raises(StatementError, match="re-export as"):
        parse(path, "W1")


def test_multi_month_file_takes_first_opening_and_last_closing(tmp_path):
    """One PDF often covers three months, restating a balance each section.

    Taking the last opening balance would reconcile only the final month and
    refuse a perfectly good file.
    """
    from gigwala_statements.parsers import parse_csv

    path = tmp_path / "three_months.csv"
    rows = [
        ["Date", "Narration", "Withdrawal", "Deposit", "Balance"],
        ["01-08-2026", "Opening Balance", "", "", "5000.00"],
        ["05-08-2026", "IMPS-RIDEAPP DRIVER SETTLEMENT", "", "2000.00", "7000.00"],
        ["31-08-2026", "Closing Balance", "", "", "7000.00"],
        ["01-09-2026", "Opening Balance", "", "", "7000.00"],
        ["05-09-2026", "IMPS-RIDEAPP DRIVER SETTLEMENT", "", "1000.00", "8000.00"],
        ["30-09-2026", "Closing Balance", "", "", "8000.00"],
    ]
    with path.open("w", newline="") as handle:
        csv.writer(handle).writerows(rows)

    statement = parse_csv(path, "GW_SELVI", "BANK_STATEMENT", SALT)
    assert statement.opening_balance == 5000.00      # the first section
    assert statement.closing_balance == 8000.00      # the last section
    assert len(statement.transactions) == 2          # balance rows are not transactions

    report = reconcile(statement)
    assert report["status"] == "RECONCILED"
    assert report["gap"] == 0.0


# ---------------------------------------------------------------- certified fixture
# A real statement PDF, certified on 21 Nov 2026: it reconciles to the rupee
# against the totals printed in its own summary block. Every future change to the
# PDF parser must keep this passing.
STATEMENT_PDF = pathlib.Path(__file__).parent / "fixtures" / "gig_worker_statement_oct2026.pdf"

STATED_OPENING = 8400.00
STATED_DEPOSITS = 27855.00
STATED_WITHDRAWALS = 23779.00
STATED_CLOSING = 12476.00


@pytest.fixture(scope="module")
def certified_statement():
    from gigwala_statements.parsers import parse_pdf

    return parse_pdf(STATEMENT_PDF, "GW_KARTHIK", "BANK_STATEMENT", SALT)


def test_certified_pdf_reconciles_to_its_own_summary(certified_statement):
    statement = certified_statement
    assert statement.opening_balance == STATED_OPENING
    assert statement.closing_balance == STATED_CLOSING
    assert statement.credits() == STATED_DEPOSITS
    assert statement.debits() == STATED_WITHDRAWALS

    report = reconcile(statement)
    assert report["status"] == "RECONCILED"
    assert report["gap"] == 0.0
    assert report["running_balance_consistent"] is True


def test_certified_pdf_parses_every_line(certified_statement):
    # 42 transactions: the balance rows are not transactions and must be excluded
    assert len(certified_statement.transactions) == 42
    assert certified_statement.period[0] == date(2026, 10, 1)
    assert certified_statement.period[1] == date(2026, 10, 31)


def test_certified_pdf_income_is_probable_not_verified(certified_statement):
    """The rule that matters: a bank statement never yields verified income."""
    income = [t for t in certified_statement.transactions if t.direction == CREDIT]
    assert income, "the statement has credits"
    assert all(t.verification_status == "PROBABLE" for t in income)
    assert sum(t.amount_inr for t in income) == STATED_DEPOSITS


def test_certified_pdf_classification_is_sane(certified_statement):
    from collections import Counter

    from gigwala_statements.classify import (DEBT_REPAYMENT, HOUSEHOLD_SPEND,
                                             PLATFORM_PAYOUT, WORK_EXPENSE)

    counts = Counter(t.transaction_category for t in certified_statement.transactions)
    assert counts[PLATFORM_PAYOUT] == 10          # ride-app and food-app payouts
    assert counts[DEBT_REPAYMENT] == 1            # the two-wheeler EMI
    assert counts[WORK_EXPENSE] >= 12             # fuel, service, bike insurance
    assert counts[HOUSEHOLD_SPEND] >= 10          # groceries, meals, rent share

    totals = {}
    for t in certified_statement.transactions:
        totals[t.transaction_category] = totals.get(t.transaction_category, 0) + t.amount_inr
    assert totals[PLATFORM_PAYOUT] == STATED_DEPOSITS


def test_certified_pdf_generic_platforms_are_detected(certified_statement):
    """No brand is named in the narration, but the work is unmistakably platform work."""
    platforms = {t.platform_id for t in certified_statement.transactions if t.platform_id}
    assert "PLAT_GENERIC_RIDE" in platforms
    assert "PLAT_GENERIC_FOOD" in platforms


def test_certified_pdf_aggregates_into_a_row_the_engine_accepts(certified_statement):
    period = certified_statement.period
    result = aggregate(certified_statement.transactions, "GW_KARTHIK", period[0], period[1],
                       requested_loan_inr=12000, requested_tenure_days=45)
    record = parse_row(result.row)
    assert record.requested_loan_paise == 1200000
    assert result.row["probable_platform_income_30d_inr"] == STATED_DEPOSITS
    assert result.row["verified_platform_income_30d_inr"] == 0.0


def test_one_month_of_history_routes_to_manual_review(certified_statement):
    """A single statement cannot support a 90-day assessment, and the engine says so."""
    from gigwala_engine.engine import assess
    from gigwala_engine.policy import DEFAULT_POLICY

    period = certified_statement.period
    result = aggregate(certified_statement.transactions, "GW_KARTHIK", period[0], period[1],
                       requested_loan_inr=12000, requested_tenure_days=45)
    assessment = assess(parse_row(result.row), DEFAULT_POLICY, salt=SALT, include_repayment=False)
    assert assessment.evidence_grade == "E4"
    assert assessment.gai is None
    assert assessment.routing == "MANUAL_REVIEW_REQUIRED_DATA_QUALITY"
    assert result.row["data_quality_flag"] == "INSUFFICIENT_HISTORY"


# ---------------------------------------------------------------- three-month chain
AUG_PDF = pathlib.Path(__file__).parent / "fixtures" / "gig_worker_statement_aug2026.pdf"
SEP_PDF = pathlib.Path(__file__).parent / "fixtures" / "gig_worker_statement_sep2026.pdf"

AUG_SUMMARY = (6638.00, 22050.00, 21429.00, 7259.00)
SEP_SUMMARY = (7259.00, 26200.00, 25059.00, 8400.00)


@pytest.fixture(scope="module")
def three_months():
    from gigwala_statements.parsers import parse_pdf

    return [parse_pdf(p, "GW_KARTHIK", "BANK_STATEMENT", SALT)
            for p in (AUG_PDF, SEP_PDF, STATEMENT_PDF)]


def test_each_month_reconciles_to_its_own_summary(three_months):
    aug, sep, oct_ = three_months
    for statement, (opening, deposits, withdrawals, closing) in zip(
        (aug, sep, oct_), (AUG_SUMMARY, SEP_SUMMARY,
                           (STATED_OPENING, STATED_DEPOSITS, STATED_WITHDRAWALS, STATED_CLOSING))
    ):
        assert statement.opening_balance == opening
        assert statement.credits() == deposits
        assert statement.debits() == withdrawals
        assert statement.closing_balance == closing
        assert reconcile(statement)["status"] == "RECONCILED"


def test_months_chain_into_one_continuous_ledger(three_months):
    from gigwala_statements.canonical import combine

    merged = combine(three_months)
    report = reconcile(merged)
    assert report["status"] == "RECONCILED"
    assert report["gap"] == 0.0
    assert report["running_balance_consistent"] is True

    assert merged.opening_balance == AUG_SUMMARY[0]
    assert merged.closing_balance == STATED_CLOSING
    assert merged.credits() == AUG_SUMMARY[1] + SEP_SUMMARY[1] + STATED_DEPOSITS
    assert merged.debits() == AUG_SUMMARY[2] + SEP_SUMMARY[2] + STATED_WITHDRAWALS
    assert merged.period[0] == date(2026, 8, 1)
    assert merged.period[1] == date(2026, 10, 31)


def test_combine_refuses_a_broken_chain(three_months):
    """A gap between two statements means missing transactions, so it is an error."""
    from dataclasses import replace

    from gigwala_statements.canonical import combine

    aug, sep, oct_ = three_months
    broken = replace(sep, opening_balance=sep.opening_balance + 500)
    with pytest.raises(StatementError, match="do not chain"):
        combine([aug, broken])


def test_three_months_clear_the_history_requirement(three_months):
    from gigwala_statements.canonical import combine

    merged = combine(three_months)
    period = merged.period
    result = aggregate(merged.transactions, "GW_KARTHIK", period[0], period[1],
                       requested_loan_inr=12000, requested_tenure_days=45)
    assert result.row["months_of_history"] >= 3.0
    # history is no longer the blocker; verification is
    assert result.row["data_quality_flag"] == "LOW_VERIFICATION"


def test_three_months_still_blocked_by_missing_platform_statement(three_months):
    """Three months of bank statements fix history but cannot produce verified income."""
    from gigwala_engine.engine import assess
    from gigwala_engine.policy import DEFAULT_POLICY
    from gigwala_statements.canonical import combine

    merged = combine(three_months)
    period = merged.period
    result = aggregate(merged.transactions, "GW_KARTHIK", period[0], period[1],
                       requested_loan_inr=12000, requested_tenure_days=45)
    assert result.row["income_verification_rate_90d"] == 0.0
    assessment = assess(parse_row(result.row), DEFAULT_POLICY, salt=SALT, include_repayment=False)
    assert assessment.routing == "MANUAL_REVIEW_REQUIRED_DATA_QUALITY"
    assert "LOW_VERIFICATION" in [r.code for r in assessment.reason_codes]


def test_three_months_keep_the_non_income_credit_out_of_income(three_months):
    """A cancelled-trip refund is a credit, but it is not earnings."""
    from gigwala_statements.canonical import combine

    merged = combine(three_months)
    period = merged.period
    result = aggregate(merged.transactions, "GW_KARTHIK", period[0], period[1],
                       requested_loan_inr=12000, requested_tenure_days=45)
    assert result.row["non_income_credits_90d_inr"] == 180.00
    assert result.diagnostics["income_total_90d_inr"] == merged.credits() - 180.00
