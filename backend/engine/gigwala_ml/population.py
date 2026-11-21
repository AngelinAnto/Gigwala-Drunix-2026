"""A synthetic worker population, grounded where it can be and labelled where it cannot.

Two rules this file follows:

1. Anything that could come from real data does. The population is a bootstrap of
   the 1,000 real Layer B rows, so income, spend, loan size, tenure and platform
   mix keep their true joint distribution.
2. Anything invented carries a `source` of ASSUMPTION or ILLUSTRATIVE and is
   printed in the parameter table, so nobody mistakes it for an Indian statistic.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np

from gigwala_engine.contracts import WorkerRecord

DATA = "DATA"
HCES = "HCES_2023_24"
ASSUMPTION = "ASSUMPTION"
ILLUSTRATIVE = "ILLUSTRATIVE_COMPOSITE"


@dataclass(frozen=True)
class Parameter:
    name: str
    value: str
    source: str
    note: str


def parameter_table() -> list[Parameter]:
    """Every number the population generator uses, and where it came from."""
    return [
        Parameter("Verified 30-day income, deciles",
                  "6,590 / 12,101 / 19,546 / 27,482 / 33,197", DATA,
                  "Measured on the 1,000-worker Layer B batch"),
        Parameter("Requested loan amounts, deciles", "2,000 / 7,500 / 15,000", DATA,
                  "Same batch"),
        Parameter("Requested tenures", "14 / 30 / 45 / 60 / 90 days", DATA,
                  "Same batch"),
        Parameter("Median essential household spend", "7,877 per month", DATA,
                  "observed_essential_household_spend_30d_inr"),
        Parameter("Median household size", "4 persons", HCES,
                  "HCES 2023-24, 261,953 households"),
        Parameter("Per-capita attribution", "0.3277", HCES,
                  "Multiplier-weighted median of 1 / household size"),
        Parameter("Observed seasonality", "peak week 1.08x median", DATA,
                  "No festival effect is visible in the 90-day window"),
        Parameter("Festive multiplier used in stress tests", "1.20 on income", ASSUMPTION,
                  "Assumed, because the data shows none"),
        Parameter("January slump used in stress tests", "0.85 on income", ASSUMPTION,
                  "Assumed; no January data exists"),
        Parameter("Cohort month assignment", "uniform over 12 months", ASSUMPTION,
                  "Only exists to exercise a time split"),
    ]


def bootstrap(records: Sequence[WorkerRecord], n: int | None = None,
              seed: int = 20261121) -> list[WorkerRecord]:
    """Resample real workers with replacement, giving each a new id and a cohort month.

    Bootstrapping keeps every joint relationship in the data intact (a high earner
    with a big household stays that way), which independent sampling would break.
    """
    n = n or len(records)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(records), size=n)
    cohorts = rng.integers(0, 12, size=n)
    out = []
    for i, (j, cm) in enumerate(zip(idx, cohorts)):
        src = records[int(j)]
        out.append(replace(src, worker_id=f"SIM_{i:05d}_M{int(cm):02d}"))
    return out


def cohort_months(records: Sequence[WorkerRecord]) -> list[int]:
    months = []
    for rec in records:
        try:
            months.append(int(rec.worker_id.rsplit("_M", 1)[1]))
        except (IndexError, ValueError):
            months.append(0)
    return months


@dataclass(frozen=True)
class Archetype:
    """An illustrative composite, not a statistic. For demos and test cases."""

    key: str
    label: str
    income_30d_inr: float
    essential_spend_inr: float
    work_expenses_inr: float
    active_days: float
    weekly_cv: float
    income_gap_days: float
    top_platform_share: float
    months_of_history: float
    verification_rate: float
    loan_inr: float
    tenure_days: int
    source: str = ILLUSTRATIVE


#: Deliberately named after the *shape* of work, not a real company or person.
ARCHETYPES: tuple[Archetype, ...] = (
    Archetype("food_delivery_metro", "Food-delivery rider, metro",
              26000, 9500, 4200, 24, 0.32, 5, 0.92, 3.0, 0.88, 12000, 45),
    Archetype("cab_driver_metro", "App cab driver, metro",
              34000, 12000, 9800, 26, 0.28, 4, 0.95, 3.0, 0.90, 15000, 60),
    Archetype("home_services_tier2", "Home-services worker, tier-2 city",
              13500, 7000, 900, 15, 0.62, 12, 0.78, 2.2, 0.65, 5000, 30),
    Archetype("freelance_creative", "Freelance creative, project income",
              31000, 11000, 1200, 11, 0.95, 21, 0.55, 2.6, 0.72, 15000, 90),
    Archetype("new_worker_thin_file", "New worker, thin file",
              11000, 8000, 700, 9, 0.80, 17, 0.85, 1.1, 0.45, 4000, 30),
)


def from_archetype(template: WorkerRecord, a: Archetype) -> WorkerRecord:
    """Materialise an archetype onto a template record's 63-column shape."""
    money = lambda v: int(round(v * 100))
    features = dict(template.features)
    features.update({
        "verified_platform_income_30d_inr": money(a.income_30d_inr * a.top_platform_share),
        "verified_platform_income_90d_inr": money(a.income_30d_inr * a.top_platform_share * 3),
        "verified_customer_payment_income_30d_inr": money(a.income_30d_inr * (1 - a.top_platform_share)),
        "verified_customer_payment_income_90d_inr": money(a.income_30d_inr * (1 - a.top_platform_share) * 3),
        "verified_tips_30d_inr": 0, "verified_tips_90d_inr": 0,
        "other_verified_work_income_30d_inr": 0, "other_verified_work_income_90d_inr": 0,
        "observed_essential_household_spend_30d_inr": money(a.essential_spend_inr),
        "verified_work_expenses_30d_inr": money(a.work_expenses_inr),
        "verified_debt_repayments_30d_inr": 0,
        "active_income_days_30d": a.active_days,
        "active_weeks_90d": min(13.0, max(1.0, a.active_days / 30 * 13)),
        "weekly_income_cv_90d": a.weekly_cv,
        "max_income_gap_days_90d": a.income_gap_days,
        "top_platform_income_share_90d": a.top_platform_share,
        "months_of_history": a.months_of_history,
        "income_verification_rate_90d": a.verification_rate,
        "unknown_transaction_share_90d": 0.05,
        "data_quality_flag": "COMPLETE" if a.months_of_history >= 2 else "INSUFFICIENT_HISTORY",
    })
    return replace(template, worker_id=f"ARCH_{a.key}", requested_loan_paise=money(a.loan_inr),
                   requested_tenure_days=a.tenure_days, features=features)
