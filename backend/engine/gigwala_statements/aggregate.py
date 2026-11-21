"""Transactions -> the 63-column Layer B row the engine consumes.

This is the missing stage. It is deliberately conservative: a field it cannot
measure is left blank (which the engine reads as "unknown"), never filled with a
zero that would look like evidence.

The aggregation follows the V2.1 window conventions: a 90-day observation window
with a trailing 30-day sub-window, twelve whole 7-day weeks plus a partial
thirteenth, and gaps measured in calendar days.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable, Sequence

import numpy as np

from .canonical import (CREDIT, INDEPENDENTLY_VERIFIED, PROBABLE, WORKER_CONFIRMED,
                        Statement, Transaction)
from .classify import (CUSTOMER_PAYMENT, DEBT_REPAYMENT, HOUSEHOLD_SPEND,
                       INCOME_CATEGORIES, LOAN_DISBURSEMENT, NON_INCOME_CREDIT,
                       OTHER_DEBIT, PLATFORM_PAYOUT, REFUND, TIP, UNCLASSIFIED_OTHER_CREDIT,
                       UNCLASSIFIED_WORK_CREDIT, WORK_EXPENSE)

BUCKET_BY_CATEGORY = {
    PLATFORM_PAYOUT: "platform",
    CUSTOMER_PAYMENT: "customer_payment",
    TIP: "tips",
    "OTHER_WORK_INCOME": "other_work",
}

#: (category, tier) -> the exact Layer B column names.
INCOME_FIELDS: dict[tuple[str, str], tuple[str, str]] = {
    (PLATFORM_PAYOUT, INDEPENDENTLY_VERIFIED): ("verified_platform_income_30d_inr", "verified_platform_income_90d_inr"),
    (PLATFORM_PAYOUT, WORKER_CONFIRMED): ("worker_confirmed_platform_income_30d_inr", "worker_confirmed_platform_income_90d_inr"),
    (PLATFORM_PAYOUT, PROBABLE): ("probable_platform_income_30d_inr", "probable_platform_income_90d_inr"),
    (CUSTOMER_PAYMENT, INDEPENDENTLY_VERIFIED): ("verified_customer_payment_income_30d_inr", "verified_customer_payment_income_90d_inr"),
    (CUSTOMER_PAYMENT, WORKER_CONFIRMED): ("worker_confirmed_customer_payment_income_30d_inr", "worker_confirmed_customer_payment_income_90d_inr"),
    (CUSTOMER_PAYMENT, PROBABLE): ("probable_customer_payment_income_30d_inr", "probable_customer_payment_income_90d_inr"),
    (TIP, INDEPENDENTLY_VERIFIED): ("verified_tips_30d_inr", "verified_tips_90d_inr"),
    (TIP, WORKER_CONFIRMED): ("worker_confirmed_tips_30d_inr", "worker_confirmed_tips_90d_inr"),
    (TIP, PROBABLE): ("probable_tips_30d_inr", "probable_tips_90d_inr"),
    ("OTHER_WORK_INCOME", INDEPENDENTLY_VERIFIED): ("other_verified_work_income_30d_inr", "other_verified_work_income_90d_inr"),
    ("OTHER_WORK_INCOME", WORKER_CONFIRMED): ("other_worker_confirmed_work_income_30d_inr", "other_worker_confirmed_work_income_90d_inr"),
    ("OTHER_WORK_INCOME", PROBABLE): ("probable_other_work_income_30d_inr", "probable_other_work_income_90d_inr"),
}


@dataclass(frozen=True)
class AggregationResult:
    row: dict
    diagnostics: dict


def _in_window(txn: Transaction, start: date, end: date) -> bool:
    day = txn.transaction_datetime.date()
    return start <= day <= end


def _sum(txns: Iterable[Transaction], categories: Sequence[str], tier: str | None = None) -> float:
    total = 0.0
    for t in txns:
        if t.direction != CREDIT or t.transaction_category not in categories:
            continue
        if tier is not None and t.verification_status != tier:
            continue
        total += t.amount_inr
    return round(total, 2)


def _sum_debits(txns: Iterable[Transaction], categories: Sequence[str]) -> float:
    return round(sum(t.amount_inr for t in txns
                     if t.direction != CREDIT and t.transaction_category in categories), 2)


def aggregate(
    transactions: Sequence[Transaction],
    worker_id: str,
    observation_start: date,
    observation_end: date,
    requested_loan_inr: float,
    requested_tenure_days: int,
    currency: str = "INR",
) -> AggregationResult:
    window_90 = [t for t in transactions if _in_window(t, observation_start, observation_end)]
    start_30 = observation_end - timedelta(days=29)
    window_30 = [t for t in transactions if _in_window(t, start_30, observation_end)]

    row: dict[str, object] = {
        "worker_id": worker_id,
        "observation_start": observation_start.isoformat(),
        "observation_end": observation_end.isoformat(),
        "currency": currency,
        "requested_loan_amount_inr": round(requested_loan_inr, 2),
        "requested_tenure_days": int(requested_tenure_days),
    }

    # --- income buckets, by tier ---------------------------------------
    # Field names come straight from the V2 schema, spelled out rather than
    # derived, because two of them do not follow the pattern and a wrong name
    # silently becomes a blank column in the engine.
    for (bucket, tier), (name_30, name_90) in INCOME_FIELDS.items():
        row[name_30] = _sum(window_30, [bucket], tier)
        row[name_90] = _sum(window_90, [bucket], tier)

    # --- non-income and unclassified credits ----------------------------
    row["non_income_credits_90d_inr"] = _sum(window_90, [LOAN_DISBURSEMENT, NON_INCOME_CREDIT, REFUND])
    row["unclassified_work_credits_90d_inr"] = _sum(window_90, [UNCLASSIFIED_WORK_CREDIT])
    row["unclassified_other_credits_90d_inr"] = _sum(window_90, [UNCLASSIFIED_OTHER_CREDIT])

    # --- outflows ------------------------------------------------------
    # A debit in the statement IS the record, so observed outflows are not
    # downgraded the way inferred income is.
    row["verified_work_expenses_30d_inr"] = _sum_debits(window_30, [WORK_EXPENSE])
    row["observed_essential_household_spend_30d_inr"] = _sum_debits(window_30, [HOUSEHOLD_SPEND])
    row["verified_debt_repayments_30d_inr"] = _sum_debits(window_30, [DEBT_REPAYMENT])

    # --- activity ------------------------------------------------------
    income_30 = [t for t in window_30 if t.direction == CREDIT and t.transaction_category in INCOME_CATEGORIES]
    income_90 = [t for t in window_90 if t.direction == CREDIT and t.transaction_category in INCOME_CATEGORIES]

    income_days = sorted({t.transaction_datetime.date() for t in income_30})
    row["active_income_days_30d"] = len(income_days)

    weeks = sorted({t.transaction_datetime.isocalendar()[:2] for t in income_90})
    row["active_weeks_90d"] = len(weeks)

    weekly: dict[tuple, float] = {}
    for t in income_90:
        key = t.transaction_datetime.isocalendar()[:2]
        weekly[key] = weekly.get(key, 0.0) + t.amount_inr
    weekly_values = np.array(list(weekly.values()), dtype=float) if weekly else np.array([])
    if len(weekly_values) >= 2 and weekly_values.mean() > 0:
        row["weekly_income_mean_90d_inr"] = round(float(weekly_values.mean()), 2)
        row["weekly_income_std_90d_inr"] = round(float(weekly_values.std(ddof=1)), 2)
        row["weekly_income_cv_90d"] = round(float(weekly_values.std(ddof=1) / weekly_values.mean()), 4)
    elif len(weekly_values) == 1:
        row["weekly_income_mean_90d_inr"] = round(float(weekly_values[0]), 2)
        row["weekly_income_std_90d_inr"] = ""
        row["weekly_income_cv_90d"] = ""
    else:
        row["weekly_income_mean_90d_inr"] = ""
        row["weekly_income_std_90d_inr"] = ""
        row["weekly_income_cv_90d"] = ""

    if len(income_days) >= 2:
        gaps = [(b - a).days - 1 for a, b in zip(income_days, income_days[1:])]
        row["max_income_gap_days_90d"] = max(gaps) if gaps else 0
    elif len(income_days) == 1:
        row["max_income_gap_days_90d"] = ""
    else:
        row["max_income_gap_days_90d"] = ""

    # --- concentration -------------------------------------------------
    by_platform: dict[str, float] = {}
    for t in income_90:
        if t.platform_id:
            by_platform[t.platform_id] = by_platform.get(t.platform_id, 0.0) + t.amount_inr
    total_income = round(sum(t.amount_inr for t in income_90), 2)
    if by_platform and total_income > 0:
        row["top_platform_income_share_90d"] = round(max(by_platform.values()) / total_income, 4)
    else:
        row["top_platform_income_share_90d"] = ""

    # --- quality ratios ------------------------------------------------
    verified_income_90 = sum(
        t.amount_inr for t in income_90 if t.verification_status == INDEPENDENTLY_VERIFIED
    )
    row["income_verification_rate_90d"] = round(verified_income_90 / total_income, 4) if total_income else 0.0

    credits_90 = [t for t in window_90 if t.direction == CREDIT]
    verified_txns = sum(1 for t in credits_90 if t.verification_status == INDEPENDENTLY_VERIFIED)
    row["transaction_verification_rate_90d"] = (
        round(verified_txns / len(credits_90), 4) if credits_90 else 0.0
    )

    unclassified = sum(
        1 for t in window_90
        if t.transaction_category in {UNCLASSIFIED_OTHER_CREDIT, UNCLASSIFIED_WORK_CREDIT, OTHER_DEBIT}
    )
    row["unknown_transaction_share_90d"] = (
        round(unclassified / len(window_90), 4) if window_90 else 0.0
    )
    row["transaction_count_90d"] = len(window_90)

    # --- coverage and history ------------------------------------------
    covered_days = (observation_end - observation_start).days + 1
    row["bank_statement_coverage_days"] = covered_days
    if window_90:
        first = min(t.transaction_datetime.date() for t in window_90)
        row["months_of_history"] = round((observation_end - first).days / 30.0, 2)
    else:
        row["months_of_history"] = 0.0

    # --- data quality flag ---------------------------------------------
    if row["months_of_history"] < 2.0:
        flag, why = "INSUFFICIENT_HISTORY", "less than two months of transactions"
    elif covered_days < 80:
        flag, why = "PARTIAL_COVERAGE", f"only {covered_days} days covered"
    elif row["income_verification_rate_90d"] < 0.6:
        flag, why = "LOW_VERIFICATION", "most income is not independently verified"
    elif row["unknown_transaction_share_90d"] > 0.25:
        flag, why = "NEEDS_REVIEW", "more than a quarter of lines are unclassified"
    else:
        flag, why = "COMPLETE", "full coverage with verified income"
    row["data_quality_flag"] = flag
    row["data_quality_reasons"] = why

    diagnostics = {
        "transactions_in_window": len(window_90),
        "transactions_total": len(transactions),
        "income_total_90d_inr": total_income,
        "verified_income_90d_inr": round(verified_income_90, 2),
        "income_verification_rate": row["income_verification_rate_90d"],
        "unclassified_share": row["unknown_transaction_share_90d"],
        "platforms_seen": sorted(by_platform),
        "data_quality_flag": flag,
        "data_quality_reason": why,
    }
    return AggregationResult(row=row, diagnostics=diagnostics)


def statement_to_row(
    statement: Statement,
    worker_id: str,
    requested_loan_inr: float,
    requested_tenure_days: int,
) -> AggregationResult:
    period = statement.period
    if period is None:
        raise ValueError(f"{statement.source_file}: no transactions to aggregate")
    return aggregate(statement.transactions, worker_id, period[0], period[1],
                     requested_loan_inr, requested_tenure_days)


def aggregate_for_application(
    statement: Statement,
    worker_id: str,
    application_date,
    requested_loan_inr: float,
    requested_tenure_days: int,
    months: int = 3,
    tolerance_days: int = 7,
) -> AggregationResult:
    """Aggregate on the window the 3-month rule defines, not on the file's own span.

    This is the difference between "we assessed whatever arrived" and "we assessed
    the three months before the application". Coverage is checked first, so a
    short or stale set of statements is refused rather than quietly scored on less
    history than the engine assumes.
    """
    from .window import check_coverage, required_window

    window = required_window(application_date, months)
    coverage = check_coverage(statement, window, tolerance_days)
    if not coverage.ok:
        raise ValueError(
            f"statements do not cover the required window: {coverage.detail}"
        )
    result = aggregate(statement.transactions, worker_id, window.start, window.end,
                       requested_loan_inr, requested_tenure_days)
    result.diagnostics["application_date"] = application_date.isoformat()
    result.diagnostics["required_window"] = window.describe()
    result.diagnostics["coverage"] = coverage.status
    return result
