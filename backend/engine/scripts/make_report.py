"""Assess a worker and write the one-page PDF report.

    python scripts/make_report.py --worker "Karthik M." --loan 12000 --tenure 45 \
        --applied-on 2026-11-05 \
        --statement aug.pdf --statement sep.pdf --statement oct.pdf \
        --payout-slips payouts.pdf --out out/reports
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine.contracts import paise_to_inr
from gigwala_engine.engine import assess
from gigwala_engine.ingest import parse_row
from gigwala_engine.policy import DEFAULT_POLICY

from gigwala_reports.pdf_report import PdfReport, render_pdf
from gigwala_reports.why_report import WhyReport, render_why_pdf
from gigwala_statements.aggregate import aggregate_for_application
from gigwala_statements.canonical import Statement, StatementError, combine, require_reconciled
from gigwala_statements.classify import INCOME_CATEGORIES
from gigwala_statements.parsers import parse
from gigwala_statements.payout_slips import match_by_reference, parse_payout_slips
from gigwala_statements.window import required_window

PLATFORM_LABELS = {
    "PLAT_GENERIC_RIDE": "Ride-hailing app", "PLAT_GENERIC_FOOD": "Food-delivery app",
    "PLAT_GENERIC_DELIVERY": "Delivery platform", "PLAT_SWIGGY": "Swiggy",
    "PLAT_ZOMATO": "Zomato", "PLAT_UBER": "Uber", "PLAT_OLA": "Ola",
    "PLAT_RAPIDO": "Rapido", "PLAT_BLINKIT": "Blinkit", "PLAT_ZEPTO": "Zepto",
}


def weekly_chart(series, path: Path) -> Path:
    """Same aspect ratio as the space it fills, so nothing is squashed or clipped."""
    labels = [s[0] for s in series]
    values = [s[1] for s in series]
    fig, ax = plt.subplots(figsize=(7.10, 1.53), dpi=220)
    fig.subplots_adjust(left=0.035, right=0.985, top=0.80, bottom=0.20)

    bars = ax.bar(range(len(values)), values, width=0.62,
                  color="#0E7C7B", edgecolor="none")
    for i, (bar, v) in enumerate(zip(bars, values)):
        if v > 0:
            ax.text(bar.get_x() + bar.get_width() / 2, v, f"{v/1000:.1f}k",
                    ha="center", va="bottom", fontsize=6.6, color="#333C4D",
                    fontweight="bold")

    ax.set_xticks(range(len(labels)))
    step = 1 if len(labels) <= 8 else 2
    ax.set_xticklabels([l if i % step == 0 else "" for i, l in enumerate(labels)],
                       fontsize=6.4, color="#6B7486")
    ax.set_yticks([])
    ax.set_xlim(-0.6, len(values) - 0.4)
    ax.set_ylim(0, max(values + [1]) * 1.18)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#D9DEE7")
    ax.tick_params(length=0, pad=2)
    ax.set_title("Your earnings, week by week  (INR thousands)", fontsize=7.2,
                 color="#6B7486", loc="left", pad=5)
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", required=True)
    ap.add_argument("--loan", type=float, required=True)
    ap.add_argument("--tenure", type=int, required=True)
    ap.add_argument("--applied-on", required=True)
    ap.add_argument("--statement", action="append", default=[],
                    help="one bank statement file; repeat for each month")
    ap.add_argument("--statements", action="append", default=[],
                    help="a folder of bank statements, or one file")
    ap.add_argument("--payout-slips")
    ap.add_argument("--out", default=str(ROOT / "out" / "reports"))
    ap.add_argument("--salt", default="report-salt")
    args = ap.parse_args()

    applied = date.fromisoformat(args.applied_on)
    window = required_window(applied)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # a folder is the short form: every PDF in it is a bank statement, except the
    # payout slips, which are read separately
    paths = list(args.statement)
    for item in args.statements:
        candidate = Path(item)
        if candidate.is_dir():
            paths.extend(sorted(str(p) for p in candidate.glob("*.pdf")))
        else:
            paths.append(str(candidate))
    if args.payout_slips:
        payout_path = Path(args.payout_slips).resolve()
        paths = [p for p in paths if Path(p).resolve() != payout_path]
    if not paths:
        ap.error("give --statements FOLDER (easiest) or --statement FILE per month")

    parsed = []
    print(f"required window: {window.describe()}")
    for path in paths:
        statement = parse(path, args.worker, "BANK_STATEMENT", args.salt)
        report = require_reconciled(statement)
        parsed.append(statement)
        print(f"  {Path(path).name:<44} {len(statement.transactions):>3} txns  {report['status']}")

    bank = combine(parsed)
    substitution = None
    if args.payout_slips:
        payout = parse_payout_slips(args.payout_slips, args.worker, args.salt)
        print(f"  {Path(args.payout_slips).name:<44} {len(payout.transactions):>3} slips  "
              f"INR {payout.credits():,.2f} credited")
        bank, substitution = match_by_reference(bank, payout)
        print(f"  matched by bank reference: {substitution['bank_credits_matched']} settlements")
        merged = Statement(source_file="bank+slips", source_record_type="BANK_STATEMENT",
                           account_token=bank.account_token,
                           opening_balance=bank.opening_balance,
                           closing_balance=bank.closing_balance,
                           transactions=sorted(bank.transactions + payout.transactions,
                                               key=lambda t: t.transaction_datetime))
    else:
        merged = bank

    result = aggregate_for_application(merged, args.worker, applied, args.loan, args.tenure)
    assessment = assess(parse_row(result.row), DEFAULT_POLICY, salt=args.salt)
    d = result.diagnostics

    # weekly series inside the window
    weeks: dict[date, float] = {}
    cursor = window.start - timedelta(days=window.start.weekday())
    while cursor <= window.end:
        weeks[cursor] = 0.0
        cursor += timedelta(days=7)
    for t in merged.transactions:
        if t.direction != "CREDIT" or t.transaction_category not in INCOME_CATEGORIES:
            continue
        day = t.transaction_datetime.date()
        if window.start <= day <= window.end:
            weeks[day - timedelta(days=day.weekday())] += t.amount_inr
    ordered = sorted(weeks.items())
    while ordered and ordered[0][1] == 0:
        ordered.pop(0)
    while ordered and ordered[-1][1] == 0:
        ordered.pop()
    series = [(f"{b:%d %b}", round(v, 2)) for b, v in ordered]
    chart = weekly_chart(series, out / "weekly.png") if series else None

    income_days = {t.transaction_datetime.date() for t in merged.transactions
                   if t.direction == "CREDIT" and t.transaction_category in INCOME_CATEGORIES
                   and window.start <= t.transaction_datetime.date() <= window.end}

    verified_pct = round(d["income_verification_rate"] * 100)
    checked = [f"Three months of bank statements, {d['transactions_in_window']} transactions"]
    if substitution:
        checked.append(f"Your payout slips from both apps, {substitution['slip_references']} settlements")
        checked.append("Every rupee added up, and each slip matched to your bank")
    else:
        checked.append("Every rupee in and out, added up and checked")
    checked.append(f"Whether the money is confirmed by the app that paid it")

    found = [r.worker_text for r in assessment.reason_codes][:4]

    report = PdfReport(
        worker_label=args.worker,
        period_text=f"{window.start:%d %b %Y} to {window.end:%d %b %Y}",
        total_earned_inr=d["income_total_90d_inr"],
        verified_share=d["income_verification_rate"],
        months_of_history=float(result.row["months_of_history"]),
        transactions=d["transactions_in_window"],
        days_worked=len(income_days),
        window_days=window.days,
        weekly_series=series,
        platform_split=[],
        checked=checked,
        found=found,
        next_steps=[
            "We send this report and the full evidence to the lender.",
            "The lender reviews your earnings and their own rules.",
            "The lender tells you their decision. We do not decide.",
        ],
        capacity_band=assessment.capacity_band,
        evidence_grade=assessment.evidence_grade,
        routing=assessment.routing,
        gai=assessment.gai,
        assessment_id=assessment.assessment_id,
        feature_digest=assessment.feature_digest,
        policy_version=assessment.policy_version,
        chart_path=str(chart) if chart else None,
    )

    pdf = render_pdf(report, out / "GigWala_Report.pdf")
    print(f"\n  {pdf}")

    # ---- second PDF: why these two grades, for the worker
    af = assessment.affordability
    income = paise_to_inr(af.conservative_monthly_income_paise) or 0
    essentials = paise_to_inr(af.essential_outflow_30d_paise) or 0
    obligations = paise_to_inr(af.existing_obligations_30d_paise) or 0
    disposable = paise_to_inr(af.disposable_30d_paise) or 0
    can_service = paise_to_inr(af.max_sustainable_instalment_paise) or 0
    needed = paise_to_inr(af.proposed_instalment_paise) or 0
    coverage = af.coverage_ratio
    verified = d["income_verification_rate"]
    unknown = d["unknown_share"] if "unknown_share" in d else d["unclassified_share"]
    months = float(result.row["months_of_history"])

    capacity_drivers = [
        ("We count your slower month, not your best", f"&#8377;{income:,.0f} a month"),
        ("Your essentials and other costs take", f"&#8377;{essentials:,.0f}"),
        ("Repayments on other loans take", f"&#8377;{obligations:,.0f}"),
        ("That leaves you each month", f"&#8377;{disposable:,.0f}"),
        ("The loan you asked for needs", f"&#8377;{needed:,.0f} a month"),
        ("So your earnings cover the repayment",
         f"{coverage:.0%}" if coverage is not None else "not measurable"),
    ]
    evidence_drivers = [
        ("Earnings confirmed by the app that paid", f"{verified:.0%}"),
        ("Months of records we could use", f"{months:.1f} of 3"),
        ("Payments we could not identify", f"{unknown:.1%}"),
        ("Bank statements checked", f"{d['transactions_in_window']} entries"),
    ]

    capacity_move = []
    if coverage is not None and coverage < 1.0:
        capacity_move.append("Ask for a smaller amount, or spread the same amount over more weeks. "
                             "Either one lowers the monthly repayment.")
    if obligations > 0:
        capacity_move.append("Repayments on your other loans count against you. Clearing one "
                             "frees up room here.")
    capacity_move.append("If other people in your household also earn, tell us — that changes "
                         "how much of the household spend we count as yours.")
    if not capacity_move:
        capacity_move.append("Nothing needs to change: your earnings already cover the repayment.")

    evidence_move = []
    if verified < 0.95:
        evidence_move.append("Ask each app for a payout statement covering the same three "
                             "months as your bank statement. That is the single biggest "
                             "improvement available to you.")
    if months < 3.0:
        evidence_move.append("Send statements for the full three months before you apply.")
    if unknown > 0.10:
        evidence_move.append("Some payments we could not identify. A payout statement "
                             "usually explains them.")
    if not evidence_move:
        evidence_move.append("Nothing needs to change: your records already prove your earnings.")

    strong_evidence = assessment.evidence_grade in ("E1", "E2")
    fits = assessment.capacity_band in ("C1_STRONG", "C2_ADEQUATE")
    tight = assessment.capacity_band in ("C3_TIGHT", "C4_STRETCHED")
    if strong_evidence and fits:
        together = ("Your earnings are proven and the repayment fits inside them. This is the "
                    "strongest position the report can show.")
    elif strong_evidence and tight:
        together = ("Your records are strong and your earnings are real, but the loan you asked "
                    "for takes most of what is left over. A smaller amount, or more weeks to "
                    "repay it, would sit more easily.")
    elif strong_evidence:
        together = ("We can prove your earnings well, but after your essentials there is not "
                    "enough left to repay this loan from. The problem is the size of the ask, "
                    "not your records.")
    else:
        together = ("The main thing holding your report back is paperwork, not your earnings. "
                    "A payout statement from each app is the quickest way to change this.")

    why = WhyReport(
        worker_label=args.worker,
        period_text=f"{window.start:%d %b %Y} to {window.end:%d %b %Y}",
        capacity_band=assessment.capacity_band,
        evidence_grade=assessment.evidence_grade,
        capacity_drivers=capacity_drivers,
        evidence_drivers=evidence_drivers,
        capacity_move=capacity_move,
        evidence_move=evidence_move,
        assessment_id=assessment.assessment_id,
        together=together,
    )
    why_pdf = render_why_pdf(why, out / "GigWala_Why_Your_Grades.pdf")
    print(f"  {why_pdf}")
    print(f"  band {assessment.capacity_band} · grade {assessment.evidence_grade} · "
          f"GAI {assessment.gai} · {assessment.routing}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except StatementError as exc:
        print(f"\n  REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
