"""The 3-month rule, the payout slips, and the one-page PDF report."""

from __future__ import annotations

import pathlib
from datetime import date

import pytest

from gigwala_statements.canonical import Statement, StatementError, combine, reconcile
from gigwala_statements.parsers import parse_pdf
from gigwala_statements.window import (check_coverage, months_back, required_statements_note,
                                       required_window, require_coverage)

SALT = "window-test"
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
SLIPS = pathlib.Path("/scratch/input/karthik_platform_payout_slips_aug-oct2026.pdf")


# ---------------------------------------------------------------- months_back
@pytest.mark.parametrize("start,months,expected", [
    (date(2026, 11, 20), 3, date(2026, 8, 20)),
    (date(2026, 11, 5), 3, date(2026, 8, 5)),
    (date(2026, 1, 15), 3, date(2025, 10, 15)),
    (date(2026, 5, 31), 3, date(2026, 2, 28)),   # clamps to February's length
    (date(2026, 3, 31), 1, date(2026, 2, 28)),
])
def test_months_back_handles_month_lengths(start, months, expected):
    assert months_back(start, months) == expected


def test_required_window_is_three_calendar_months():
    window = required_window(date(2026, 11, 5))
    assert window.start == date(2026, 8, 5)
    assert window.end == date(2026, 11, 5)
    assert 89 <= window.days <= 93


def test_required_statements_note_is_written_for_a_worker():
    note = required_statements_note(date(2026, 11, 20))
    assert "20 Nov 2026" in note and "20 Aug 2026" in note and "3 months" in note


# ---------------------------------------------------------------- coverage
@pytest.fixture(scope="module")
def three_months():
    return [parse_pdf(FIXTURES / f"gig_worker_statement_{m}2026.pdf",
                      "GW_KARTHIK", "BANK_STATEMENT", SALT)
            for m in ("aug", "sep", "oct")]


def test_coverage_passes_when_statements_reach_the_application_date(three_months):
    merged = combine(three_months)
    assert check_coverage(merged, required_window(date(2026, 10, 31))).ok


def test_coverage_allows_a_month_end_issue_lag(three_months):
    merged = combine(three_months)
    assert check_coverage(merged, required_window(date(2026, 11, 5))).ok


def test_coverage_fails_when_the_window_runs_past_the_statements(three_months):
    merged = combine(three_months)
    report = check_coverage(merged, required_window(date(2026, 11, 20)))
    assert report.status == "SHORT"
    assert report.missing_days_at_end >= 15


def test_coverage_fails_when_statements_are_stale(three_months):
    merged = combine(three_months)
    assert check_coverage(merged, required_window(date(2027, 3, 1))).status == "STALE"


def test_require_coverage_names_the_dates_that_are_missing(three_months):
    merged = combine(three_months)
    with pytest.raises(StatementError) as exc:
        require_coverage(merged, required_window(date(2026, 11, 20)))
    message = str(exc.value)
    assert "2026-11-20" in message and "2026-10-31" in message and "3 months" in message


def test_coverage_of_an_empty_statement_is_no_data():
    empty = Statement("x.csv", "BANK_STATEMENT", "TOK", 0.0, 0.0, [])
    assert check_coverage(empty, required_window(date(2026, 11, 5))).status == "NO_DATA"


def test_aggregate_for_application_uses_the_rule_window(three_months):
    from gigwala_statements.aggregate import aggregate_for_application

    merged = combine(three_months)
    result = aggregate_for_application(merged, "GW_KARTHIK", date(2026, 11, 5), 12000, 45)
    assert result.row["observation_start"] == "2026-08-05"
    assert result.row["observation_end"] == "2026-11-05"
    assert result.diagnostics["coverage"] == "COVERED"


def test_aggregate_for_application_refuses_short_coverage(three_months):
    from gigwala_statements.aggregate import aggregate_for_application

    merged = combine(three_months)
    with pytest.raises(ValueError, match="do not cover the required window"):
        aggregate_for_application(merged, "GW_KARTHIK", date(2026, 12, 20), 12000, 45)


# ---------------------------------------------------------------- payout slips
@pytest.fixture(scope="module")
def slips():
    if not SLIPS.exists():
        pytest.skip("payout slip fixture not present")
    from gigwala_statements.payout_slips import parse_payout_slips

    return parse_payout_slips(SLIPS, "GW_KARTHIK", SALT)


def test_slips_parse_into_verified_transactions(slips):
    assert len(slips.transactions) >= 25
    assert slips.source_record_type == "PLATFORM_STATEMENT"
    assert all(t.verification_status == "INDEPENDENTLY_VERIFIED" for t in slips.transactions)


def test_slip_credits_equal_the_bank_platform_total(slips, three_months):
    """The two documents must agree to the rupee, or one of them is wrong."""
    bank = combine(three_months)
    assert round(slips.credits(), 2) == round(bank.credits(), 2)


def test_slips_are_attributed_to_the_right_platform(slips):
    platforms = {t.platform_id for t in slips.transactions}
    assert "PLAT_GENERIC_FOOD" in platforms
    assert "PLAT_GENERIC_RIDE" in platforms
    assert "PLAT_UNKNOWN" not in platforms


def test_reference_matching_removes_the_double_count(slips, three_months):
    from gigwala_statements.payout_slips import match_by_reference

    bank = combine(three_months)
    remaining, report = match_by_reference(bank, slips)
    assert report["method"] == "bank reference"
    assert report["bank_credits_matched"] == len(slips_credits_with_refs(slips))
    assert len(remaining.transactions) < len(bank.transactions)


def slips_credits_with_refs(slips):
    from gigwala_statements.payout_slips import bank_references

    refs = bank_references(slips)
    return [t for t in slips.transactions
            if (t.source_file_reference.split("#")[-1] or "").upper() in refs]


def test_platform_slips_lift_income_to_verified(slips, three_months):
    """The whole point: the same rupees become assessable once the platform attests them."""
    from gigwala_engine.engine import assess
    from gigwala_engine.ingest import parse_row
    from gigwala_engine.policy import DEFAULT_POLICY

    from gigwala_statements.aggregate import aggregate_for_application
    from gigwala_statements.payout_slips import match_by_reference

    bank = combine(three_months)
    without = aggregate_for_application(bank, "GW_KARTHIK", date(2026, 11, 5), 12000, 45)
    assert without.diagnostics["income_verification_rate"] == 0.0

    matched, _ = match_by_reference(bank, slips)
    merged = Statement(source_file="bank+slips", source_record_type="BANK_STATEMENT",
                       account_token=bank.account_token,
                       opening_balance=bank.opening_balance,
                       closing_balance=bank.closing_balance,
                       transactions=sorted(matched.transactions + slips.transactions,
                                           key=lambda t: t.transaction_datetime))
    with_slips = aggregate_for_application(merged, "GW_KARTHIK", date(2026, 11, 5), 12000, 45)
    assert with_slips.diagnostics["income_verification_rate"] > 0.9
    assert with_slips.row["data_quality_flag"] == "COMPLETE"

    assessment = assess(parse_row(with_slips.row), DEFAULT_POLICY, salt=SALT)
    assert assessment.evidence_grade in {"E1", "E2"}
    assert assessment.routing == "PROCEED_TO_LENDER_UNDERWRITING"


# ---------------------------------------------------------------- the PDF
def _report_inputs():
    from gigwala_engine.engine import assess
    from gigwala_engine.ingest import parse_row
    from gigwala_engine.policy import DEFAULT_POLICY

    from gigwala_statements.aggregate import aggregate_for_application
    from gigwala_statements.payout_slips import match_by_reference

    bank = combine([parse_pdf(FIXTURES / f"gig_worker_statement_{m}2026.pdf",
                              "GW_KARTHIK", "BANK_STATEMENT", SALT)
                    for m in ("aug", "sep", "oct")])
    if not SLIPS.exists():
        merged, substitution = bank, None
    else:
        from gigwala_statements.payout_slips import parse_payout_slips
        slips = parse_payout_slips(SLIPS, "GW_KARTHIK", SALT)
        matched, substitution = match_by_reference(bank, slips)
        merged = Statement(source_file="bank+slips", source_record_type="BANK_STATEMENT",
                           account_token=bank.account_token,
                           opening_balance=bank.opening_balance,
                           closing_balance=bank.closing_balance,
                           transactions=sorted(matched.transactions + slips.transactions,
                                               key=lambda t: t.transaction_datetime))
    result = aggregate_for_application(merged, "GW_KARTHIK", date(2026, 11, 5), 12000, 45)
    assessment = assess(parse_row(result.row), DEFAULT_POLICY, salt=SALT)
    return result, assessment


def test_pdf_report_is_one_page_and_carries_the_evidence(tmp_path):
    import pdfplumber

    from gigwala_reports.pdf_report import PdfReport, render_pdf

    result, assessment = _report_inputs()
    report = PdfReport(
        worker_label="Karthik M.",
        period_text="05 Aug 2026 to 05 Nov 2026",
        total_earned_inr=result.diagnostics["income_total_90d_inr"],
        verified_share=result.diagnostics["income_verification_rate"],
        months_of_history=float(result.row["months_of_history"]),
        transactions=result.diagnostics["transactions_in_window"],
        days_worked=28, window_days=93,
        weekly_series=[("03 Aug", 5000.0), ("10 Aug", 6000.0)],
        platform_split=[],
        checked=["Three months of bank statements", "Your payout slips from both apps"],
        found=[r.worker_text for r in assessment.reason_codes][:3],
        next_steps=["We send this to the lender.", "The lender decides."],
        capacity_band=assessment.capacity_band,
        evidence_grade=assessment.evidence_grade,
        routing=assessment.routing,
        gai=assessment.gai,
        assessment_id=assessment.assessment_id,
        feature_digest=assessment.feature_digest,
        policy_version=assessment.policy_version,
    )
    out = render_pdf(report, tmp_path / "report.pdf")

    with pdfplumber.open(out) as pdf:
        assert len(pdf.pages) == 1
        text = pdf.pages[0].extract_text() or ""

    assert "GigWala" in text
    assert "EARNINGS EVIDENCE" in text
    assert "Your earnings, checked" in text
    assert "does not lend" in text
    assert "bank or NBFC" in text
    assert "FOR THE LENDER" in text
    assert "C3 · Tight" in text or "C1 · Strong" in text or "C2 · Adequate" in text or "C4 · Stretched" in text or "C5 · Not serviceable" in text
    # a human never sees a raw enum in the headline area
    assert "C5_NOT_SERVICEABLE" not in text
    assert "PROCEED_TO_LENDER_UNDERWRITING" not in text


def test_pdf_report_renders_rupees_not_boxes(tmp_path):
    """Helvetica has no rupee sign; the glyph must come from an installed font."""
    import pdfplumber

    from gigwala_reports.pdf_report import PdfReport, render_pdf

    _, assessment = _report_inputs()
    report = PdfReport(
        worker_label="Test Worker", period_text="01 Aug to 01 Nov 2026",
        total_earned_inr=72835.0, verified_share=0.98, months_of_history=3.1,
        transactions=126, days_worked=28, window_days=93, weekly_series=[],
        platform_split=[], checked=["a"], found=["b"], next_steps=["c"],
        capacity_band=assessment.capacity_band, evidence_grade=assessment.evidence_grade,
        routing=assessment.routing, gai=assessment.gai,
        assessment_id=assessment.assessment_id, feature_digest=assessment.feature_digest,
        policy_version=assessment.policy_version,
    )
    out = render_pdf(report, tmp_path / "r.pdf")
    with pdfplumber.open(out) as pdf:
        text = pdf.pages[0].extract_text() or ""
    assert "₹72,835" in text
    assert "98%" in text
    # a glyph Helvetica lacks renders as (cid:NNN) and looks like a black box
    assert "cid:" not in text


def test_pdf_chart_is_scaled_to_the_frame(tmp_path):
    """Regression: Image.wrap() resets drawWidth to the pixel size, so a 1480px
    chart was drawn 1480pt wide on a 595pt page and ran off both margins."""
    import pdfplumber
    from PIL import Image as PILImage
    from reportlab.lib.units import inch

    from gigwala_reports.pdf_report import PdfReport, render_pdf

    wide = tmp_path / "wide.png"
    PILImage.new("RGB", (1480, 310), "white").save(wide)

    _, assessment = _report_inputs()
    report = PdfReport(
        worker_label="Test Worker", period_text="01 Aug to 01 Nov 2026",
        total_earned_inr=72835.0, verified_share=0.98, months_of_history=3.1,
        transactions=126, days_worked=28, window_days=93,
        weekly_series=[("03 Aug", 1000.0)], platform_split=[],
        checked=["a"], found=["b"], next_steps=["c"],
        capacity_band=assessment.capacity_band, evidence_grade=assessment.evidence_grade,
        routing=assessment.routing, gai=assessment.gai,
        assessment_id=assessment.assessment_id, feature_digest=assessment.feature_digest,
        policy_version=assessment.policy_version, chart_path=str(wide),
    )
    out = render_pdf(report, tmp_path / "r.pdf")

    with pdfplumber.open(out) as pdf:
        page = pdf.pages[0]
        frame = page.width - 2 * 0.58 * inch
        assert len(pdf.pages) == 1
        assert page.images, "the chart should be embedded"
        for image in page.images:
            assert image["x0"] >= 0, "chart starts left of the page"
            assert image["x1"] <= page.width, "chart runs past the right margin"
            assert image["width"] <= frame + 1, f"chart {image['width']:.0f}pt wider than frame"


def test_pdf_carries_the_capacity_and_evidence_legend(tmp_path):
    import pdfplumber

    from gigwala_reports.pdf_report import PdfReport, render_pdf

    _, assessment = _report_inputs()
    report = PdfReport(
        worker_label="Test Worker", period_text="01 Aug to 01 Nov 2026",
        total_earned_inr=72835.0, verified_share=0.98, months_of_history=3.1,
        transactions=126, days_worked=28, window_days=93, weekly_series=[],
        platform_split=[], checked=["a"], found=["b"], next_steps=["c"],
        capacity_band="C3_TIGHT", evidence_grade="E1",
        routing="PROCEED_TO_LENDER_UNDERWRITING", gai=82.33,
        assessment_id=assessment.assessment_id, feature_digest=assessment.feature_digest,
        policy_version=assessment.policy_version,
    )
    out = render_pdf(report, tmp_path / "r.pdf")
    with pdfplumber.open(out) as pdf:
        text = pdf.pages[0].extract_text() or ""

    assert "How to read your report" in text
    for code in ("C1", "C2", "C3", "C4", "C5"):
        assert code in text
    for code in ("E1", "E2", "E3", "E4"):
        assert code in text
    assert "Strong" in text and "Not serviceable" in text and "Insufficient" in text


# ---------------------------------------------------------------- why-grades page
def _why_report(together: str = "") -> "object":
    from gigwala_reports.why_report import WhyReport

    return WhyReport(
        worker_label="Karthik M.",
        period_text="05 Aug 2026 to 05 Nov 2026",
        capacity_band="C3_TIGHT",
        evidence_grade="E1",
        capacity_drivers=[
            ("We count your slower month, not your best", "₹21,855 a month"),
            ("Your essentials and other costs take", "₹9,899"),
            ("That leaves you each month", "₹11,956"),
            ("The loan you asked for needs", "₹8,000 a month"),
            ("So your earnings cover the repayment", "95%"),
        ],
        evidence_drivers=[
            ("Earnings confirmed by the app that paid", "98%"),
            ("Months of records we could use", "3.1 of 3"),
            ("Payments we could not identify", "3.2%"),
        ],
        capacity_move=["Ask for a smaller amount, or spread the same amount over more weeks."],
        evidence_move=["Nothing needs to change: your records already prove your earnings."],
        assessment_id="GWA-TEST000000000000000000",
        together=together,
    )


def test_why_pdf_explains_both_grades_on_one_page(tmp_path):
    import pdfplumber

    from gigwala_reports.why_report import render_why_pdf

    out = render_why_pdf(_why_report(), tmp_path / "why.pdf")
    with pdfplumber.open(out) as pdf:
        assert len(pdf.pages) == 1
        text = pdf.pages[0].extract_text() or ""

    assert "YOUR GRADES, EXPLAINED" in text
    assert "C3 · Tight" in text and "E1 · Strong" in text
    assert "Why C3?" in text and "Why E1?" in text
    assert "What would move it:" in text
    assert "Neither grade is a decision" in text
    assert "bank or NBFC" in text
    # the worker's own numbers appear, not generic advice
    assert "₹21,855" in text and "98%" in text
    assert "cid:" not in text


def test_why_pdf_never_shows_a_raw_enum(tmp_path):
    import pdfplumber

    from gigwala_reports.why_report import render_why_pdf

    out = render_why_pdf(_why_report(), tmp_path / "why.pdf")
    with pdfplumber.open(out) as pdf:
        text = pdf.pages[0].extract_text() or ""
    assert "C3_TIGHT" not in text
    assert "PROCEED_TO_LENDER_UNDERWRITING" not in text


def test_why_pdf_carries_the_combined_reading(tmp_path):
    import pdfplumber

    from gigwala_reports.why_report import render_why_pdf

    note = "Your records are strong but the loan takes most of what is left over."
    out = render_why_pdf(_why_report(together=note), tmp_path / "why.pdf")
    with pdfplumber.open(out) as pdf:
        text = pdf.pages[0].extract_text() or ""
    assert "Both grades together." in text
    assert "most of what is left over" in text
