"""Reason codes, written for the person the assessment is about.

Every code carries two sentences: one the worker can read, one the credit
officer can file. No model internals, no thresholds dressed up as facts.
"""

from __future__ import annotations

from .contracts import ReasonCode
from .features import Derived
from .policy import Policy

_SEVERITY_RANK = {"material": 0, "watch": 1, "info": 2}

CATALOG: dict[str, tuple[str, str, str]] = {
    # code: (worker text, lender text, severity)
    "NO_VERIFIED_INCOME": (
        "We could not find any income we can independently verify in the last 90 days.",
        "No INDEPENDENTLY_VERIFIED work income in the observation window.",
        "material",
    ),
    "THIN_FILE": (
        "We have less than two months of your earning history, so the picture is incomplete.",
        "months_of_history below the policy minimum.",
        "material",
    ),
    "LOW_VERIFICATION": (
        "Most of your earnings could not be independently verified, so we relied on very little.",
        "income_verification_rate_90d below the policy floor.",
        "material",
    ),
    "HIGH_UNCLASSIFIED_CREDITS": (
        "A large share of the money coming in could not be identified, so we did not count it as income.",
        "unknown_transaction_share_90d above the policy ceiling.",
        "watch",
    ),
    "INCOME_SPIKE": (
        "Your last month earned much more than your usual month, so we used the lower, steadier figure.",
        "30-day verified income exceeds 1.5x the 90-day monthly average.",
        "watch",
    ),
    "SINGLE_SOURCE_CONCENTRATION": (
        "Almost all your earnings came from one platform, so your income depends on that one account.",
        "top_platform_income_share_90d at or above 0.85.",
        "watch",
    ),
    "LONG_DRY_SPELL": (
        "There was a stretch of two weeks or more with no verified earnings.",
        "max_income_gap_days_90d at or above 14.",
        "watch",
    ),
    "HIGH_VOLATILITY": (
        "Your weekly earnings moved around a lot from week to week.",
        "weekly_income_cv_90d above 0.80.",
        "watch",
    ),
    "NEGATIVE_DISPOSABLE": (
        "After your essential spending and existing repayments, there is nothing left over.",
        "disposable cash flow after essential outflow and obligations is zero or negative.",
        "material",
    ),
    "REQUEST_EXCEEDS_CAPACITY": (
        "The amount you asked for is more than three months of your verified earnings.",
        "requested amount exceeds 3x conservative monthly verified income.",
        "watch",
    ),
    "NO_EXISTING_OBLIGATIONS": (
        "You have no recorded loan repayments in the window.",
        "No verified debt repayments observed; thin evidence of repayment behaviour.",
        "info",
    ),
    "INCOME_REGULAR": (
        "Your earnings arrived on most days of the month.",
        "active_income_days_30d at or above 20 of 30.",
        "info",
    ),
    "MULTI_SOURCE_INCOME": (
        "Your earnings came from more than one platform, which makes them steadier.",
        "top_platform_income_share_90d at or below 0.60.",
        "info",
    ),
    "EVIDENCE_STRONG": (
        "Your earning records were well verified over the whole period.",
        "evidence grade E1: complete coverage and high verification.",
        "info",
    ),
    "REPAYMENT_FITS_CASH_FLOW": (
        "The repayment you would owe fits inside what is left after your essential spending.",
        "coverage_ratio at or above 1.0 against the policy buffer and DTI ceiling.",
        "info",
    ),
    "HOUSEHOLD_ATTRIBUTION_SENSITIVE": (
        "If other people in your household also earn, there may be more room to repay than we have shown here.",
        "Capacity band moves when household spend is attributed per capita (HCES-derived) rather than to a sole earner.",
        "info",
    ),
    "REPAYMENT_STRETCHED": (
        "The repayment would take a large share of what is left over each month.",
        "coverage_ratio below 1.0 against the policy buffer and DTI ceiling.",
        "material",
    ),
}


def _rc(code: str) -> ReasonCode:
    worker_text, lender_text, severity = CATALOG[code]
    return ReasonCode(code=code, worker_text=worker_text, lender_text=lender_text, severity=severity)


def build(
    d: Derived,
    coverage_ratio: float | None,
    evidence_grade: str,
    policy: Policy,
    extra_codes: tuple[str, ...] = (),
) -> tuple[ReasonCode, ...]:
    codes: list[str] = []

    # flags raised during feature derivation
    for flag in d.flags:
        if flag in CATALOG:
            codes.append(flag)
    codes.extend(extra_codes)

    # positive signals
    if d.active_day_share_30d >= 20 / 30:
        codes.append("INCOME_REGULAR")
    if d.top_platform_income_share is not None and d.top_platform_income_share <= 0.60:
        codes.append("MULTI_SOURCE_INCOME")
    if evidence_grade == "E1":
        codes.append("EVIDENCE_STRONG")
    if coverage_ratio is not None:
        codes.append("REPAYMENT_FITS_CASH_FLOW" if coverage_ratio >= 1.0 else "REPAYMENT_STRETCHED")

    # de-duplicate, keep first occurrence, then order by severity
    seen: set[str] = set()
    unique: list[str] = []
    for code in codes:
        if code in CATALOG and code not in seen:
            seen.add(code)
            unique.append(code)

    unique.sort(key=lambda c: (_SEVERITY_RANK[CATALOG[c][2]], c))
    return tuple(_rc(c) for c in unique[:8])
