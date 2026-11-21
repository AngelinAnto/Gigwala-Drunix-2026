"""Layer B feature contract, generated from GigWala_Worker_Model_Input_Schema_V2.

The engine refuses to score a row whose column set does not match the
featureset it was versioned against. Silently accepting a renamed or dropped
column is how a scoring engine drifts without anyone noticing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_SCHEMA_PATH = Path(__file__).parent / "layer_b_schema.json"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    data_type: str
    time_window: str
    verification_treatment: str
    definition: str


@lru_cache(maxsize=1)
def _load() -> dict:
    return json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


def columns() -> tuple[str, ...]:
    return tuple(_load()["columns"])


def specs() -> dict[str, FieldSpec]:
    return {k: FieldSpec(name=k, **v) for k, v in _load()["specs"].items()}


# --- field classes -------------------------------------------------------
MONEY_FIELDS: frozenset[str] = frozenset(c for c in columns() if c.endswith("_inr"))
# Cash-flow *deltas* may legitimately be negative; levels may not.
SIGNED_MONEY_FIELDS: frozenset[str] = frozenset(
    {
        "estimated_net_work_cashflow_30d_inr",
        "estimated_disposable_cashflow_mixed_evidence_30d_inr",
    }
)
NON_NEGATIVE_MONEY_FIELDS: frozenset[str] = MONEY_FIELDS - SIGNED_MONEY_FIELDS

COUNT_FIELDS: frozenset[str] = frozenset(
    {
        "requested_tenure_days",
        "active_income_days_30d",
        "verified_platform_payout_count_30d",
        "verified_work_credit_count_30d",
        "active_weeks_90d",
        "transaction_count_90d",
        "bank_statement_coverage_days",
        "platform_statement_coverage_days",
        "months_of_history",
    }
)

TEXT_FIELDS: frozenset[str] = frozenset(
    {"worker_id", "currency", "data_quality_flag", "data_quality_reasons"}
)
DATE_FIELDS: frozenset[str] = frozenset({"observation_start", "observation_end"})
BOOL_FIELDS: frozenset[str] = frozenset({"platform_coverage_applicable"})

#: Columns the engine will not score without.
REQUIRED_FIELDS: tuple[str, ...] = (
    "worker_id",
    "observation_start",
    "observation_end",
    "currency",
    "requested_loan_amount_inr",
    "requested_tenure_days",
    "verified_platform_income_30d_inr",
    "verified_platform_income_90d_inr",
    "verified_customer_payment_income_30d_inr",
    "verified_customer_payment_income_90d_inr",
    "verified_tips_30d_inr",
    "verified_tips_90d_inr",
    "other_verified_work_income_30d_inr",
    "other_verified_work_income_90d_inr",
    "verified_work_expenses_30d_inr",
    "observed_essential_household_spend_30d_inr",
    "verified_debt_repayments_30d_inr",
    "active_income_days_30d",
    "active_weeks_90d",
    "months_of_history",
    "data_quality_flag",
)

#: Synthetic-only columns. Present in the experimental ML file, absent from
#: the production input. The engine must never read these when scoring.
LABEL_FIELDS: frozenset[str] = frozenset(
    {
        "synthetic_stress_index_0_100",
        "synthetic_risk_tier",
        "synthetic_tier_primary_drivers",
        "synthetic_label_provenance",
    }
)


def assert_no_leakage(feature_names: object) -> None:
    """Fail if a label column would enter the scoring path."""
    names = set(feature_names) if not isinstance(feature_names, str) else {feature_names}
    leaked = names & LABEL_FIELDS
    if leaked:
        raise ValueError(f"synthetic label columns must not be used for scoring: {sorted(leaked)}")
