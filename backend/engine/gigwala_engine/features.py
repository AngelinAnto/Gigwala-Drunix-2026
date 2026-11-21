"""Derived metrics the engine computes for itself.

The engine does not trust a pre-computed derived_* column: it recomputes every
ratio it scores from the base features, so a change in the upstream pipeline
cannot silently change the assessment.

All money is integer paise. Ratios are None when the denominator is zero or
missing -- never a substituted zero, which would look like evidence.
"""

from __future__ import annotations

from dataclasses import dataclass

from .contracts import WorkerRecord
from .policy import Policy

VERIFIED_30D = (
    "verified_platform_income_30d_inr",
    "verified_customer_payment_income_30d_inr",
    "verified_tips_30d_inr",
    "other_verified_work_income_30d_inr",
)
VERIFIED_90D = (
    "verified_platform_income_90d_inr",
    "verified_customer_payment_income_90d_inr",
    "verified_tips_90d_inr",
    "other_verified_work_income_90d_inr",
)

FLAG_ORDER = (
    "NO_VERIFIED_INCOME",
    "THIN_FILE",
    "LOW_VERIFICATION",
    "HIGH_UNCLASSIFIED_CREDITS",
    "INCOME_SPIKE",
    "SINGLE_SOURCE_CONCENTRATION",
    "LONG_DRY_SPELL",
    "HIGH_VOLATILITY",
    "NEGATIVE_DISPOSABLE",
    "REQUEST_EXCEEDS_CAPACITY",
    "NO_EXISTING_OBLIGATIONS",
)


@dataclass(frozen=True)
class Derived:
    verified_income_30d_paise: int
    verified_income_90d_paise: int
    monthly_income_from_90d_paise: int
    conservative_monthly_income_paise: int
    essential_outflow_30d_paise: int
    existing_obligations_30d_paise: int
    disposable_30d_paise: int
    proposed_instalment_30d_paise: int
    loan_to_monthly_income: float | None
    obligation_ratio: float | None
    post_loan_buffer_ratio: float | None
    income_spike_ratio: float | None
    active_day_share_30d: float
    active_week_share_90d: float
    income_verification_rate: float | None
    transaction_verification_rate: float | None
    unknown_transaction_share: float | None
    months_of_history: float
    weekly_income_cv: float | None
    max_income_gap_days: float | None
    top_platform_income_share: float | None
    flags: tuple[str, ...]


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def compute(record: WorkerRecord, policy: Policy, attribution: float | None = None) -> Derived:
    """`attribution` overrides the policy's household-spend share so the engine
    can price both ends of the attribution range without duplicating logic."""
    v30 = sum(record.money(f) or 0 for f in VERIFIED_30D)
    v90 = sum(record.money(f) or 0 for f in VERIFIED_90D)
    monthly_90d = v90 // 3
    # Conservative basis: the weaker of the trailing month and the trailing
    # quarter's monthly average. One spike month cannot carry the assessment.
    conservative = min(v30, monthly_90d)

    household_spend = record.money("observed_essential_household_spend_30d_inr") or 0
    share = policy.household_spend_attribution if attribution is None else attribution
    attributed_household = int(round(household_spend * share))
    essential = attributed_household + (record.money("verified_work_expenses_30d_inr") or 0)
    obligations = record.money("verified_debt_repayments_30d_inr") or 0
    disposable = conservative - essential - obligations

    proposed = (record.requested_loan_paise * 30) // max(record.requested_tenure_days, 1)

    loan_to_income = (record.requested_loan_paise / conservative) if conservative > 0 else None
    obligation_ratio = (obligations / conservative) if conservative > 0 else None
    post_loan_buffer = ((disposable - proposed) / conservative) if conservative > 0 else None
    spike = (v30 / monthly_90d) if monthly_90d > 0 else None

    days = record.num("active_income_days_30d") or 0.0
    weeks = record.num("active_weeks_90d") or 0.0
    months = record.num("months_of_history") or 0.0
    cv = record.num("weekly_income_cv_90d")
    gap = record.num("max_income_gap_days_90d")
    top_share = record.num("top_platform_income_share_90d")
    ivr = record.num("income_verification_rate_90d")
    tvr = record.num("transaction_verification_rate_90d")
    unknown = record.num("unknown_transaction_share_90d")

    flags: set[str] = set()
    if v30 <= 0 or conservative <= 0:
        flags.add("NO_VERIFIED_INCOME")
    if months < policy.min_months_history:
        flags.add("THIN_FILE")
    if ivr is not None and ivr < policy.min_income_verification_rate:
        flags.add("LOW_VERIFICATION")
    if unknown is not None and unknown > policy.max_unknown_transaction_share:
        flags.add("HIGH_UNCLASSIFIED_CREDITS")
    if spike is not None and spike > 1.5:
        flags.add("INCOME_SPIKE")
    if top_share is not None and top_share >= 0.85:
        flags.add("SINGLE_SOURCE_CONCENTRATION")
    if gap is not None and gap >= 14:
        flags.add("LONG_DRY_SPELL")
    if cv is not None and cv > 0.80:
        flags.add("HIGH_VOLATILITY")
    if conservative > 0 and disposable <= 0:
        flags.add("NEGATIVE_DISPOSABLE")
    if loan_to_income is not None and loan_to_income > 3.0:
        flags.add("REQUEST_EXCEEDS_CAPACITY")
    if obligations == 0:
        flags.add("NO_EXISTING_OBLIGATIONS")

    ordered = tuple(f for f in FLAG_ORDER if f in flags)

    return Derived(
        verified_income_30d_paise=v30,
        verified_income_90d_paise=v90,
        monthly_income_from_90d_paise=monthly_90d,
        conservative_monthly_income_paise=conservative,
        essential_outflow_30d_paise=essential,
        existing_obligations_30d_paise=obligations,
        disposable_30d_paise=disposable,
        proposed_instalment_30d_paise=proposed,
        loan_to_monthly_income=loan_to_income,
        obligation_ratio=obligation_ratio,
        post_loan_buffer_ratio=post_loan_buffer,
        income_spike_ratio=spike,
        active_day_share_30d=_clamp(days / 30.0),
        active_week_share_90d=_clamp(weeks / 13.0),
        income_verification_rate=ivr,
        transaction_verification_rate=tvr,
        unknown_transaction_share=unknown,
        months_of_history=months,
        weekly_income_cv=cv,
        max_income_gap_days=gap,
        top_platform_income_share=top_share,
        flags=ordered,
    )
