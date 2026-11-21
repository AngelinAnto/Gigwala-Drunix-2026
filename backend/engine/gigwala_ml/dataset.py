"""Assemble the training matrix from Layer B features plus a label."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from gigwala_engine.contracts import WorkerRecord
from gigwala_engine.features import compute as compute_derived
from gigwala_engine.policy import Policy

from .labels import Outcome

#: The model's inputs. Deliberately the same economics the scorecard uses, so the
#: comparison between them is like-for-like.
FEATURES: tuple[str, ...] = (
    "log_income",
    "loan_to_income",
    "obligation_ratio",
    "disposable_ratio",
    "instalment_ratio",
    "active_day_share",
    "weekly_cv",
    "income_gap_days",
    "top_platform_share",
    "months_of_history",
    "income_verification_rate",
    "unknown_txn_share",
    "active_week_share",
    "work_expense_ratio",
)


@dataclass
class Matrix:
    worker_ids: list[str]
    X: np.ndarray
    y: np.ndarray
    cohorts: np.ndarray
    columns: tuple[str, ...] = FEATURES

    def __len__(self) -> int:
        return len(self.worker_ids)

    def subset(self, mask: np.ndarray) -> "Matrix":
        return Matrix([w for w, m in zip(self.worker_ids, mask) if m],
                      self.X[mask], self.y[mask], self.cohorts[mask], self.columns)


def feature_row(record: WorkerRecord, policy: Policy) -> dict[str, float]:
    d = compute_derived(record, policy)
    income = d.conservative_monthly_income_paise
    safe_income = income if income > 0 else 1

    work_expenses = record.money("verified_work_expenses_30d_inr") or 0
    return {
        "log_income": float(np.log1p(income / 100.0)),
        "loan_to_income": (record.requested_loan_paise / safe_income) if income else np.nan,
        "obligation_ratio": d.obligation_ratio if d.obligation_ratio is not None else np.nan,
        "disposable_ratio": (d.disposable_30d_paise / safe_income) if income else np.nan,
        "instalment_ratio": (d.proposed_instalment_30d_paise / safe_income) if income else np.nan,
        "active_day_share": d.active_day_share_30d,
        "weekly_cv": d.weekly_income_cv if d.weekly_income_cv is not None else np.nan,
        "income_gap_days": d.max_income_gap_days if d.max_income_gap_days is not None else np.nan,
        "top_platform_share": d.top_platform_income_share
        if d.top_platform_income_share is not None else np.nan,
        "months_of_history": d.months_of_history,
        "income_verification_rate": d.income_verification_rate
        if d.income_verification_rate is not None else np.nan,
        "unknown_txn_share": d.unknown_transaction_share
        if d.unknown_transaction_share is not None else np.nan,
        "active_week_share": d.active_week_share_90d,
        "work_expense_ratio": work_expenses / safe_income if income else np.nan,
    }


def build(
    records: Sequence[WorkerRecord],
    outcomes: Sequence[Outcome],
    policy: Policy,
) -> Matrix:
    by_id = {o.worker_id: o for o in outcomes}
    rows, ys, cohorts, ids = [], [], [], []
    for rec in records:
        outcome = by_id.get(rec.worker_id)
        if outcome is None or not outcome.offered:
            continue
        row = feature_row(rec, policy)
        rows.append([row[c] for c in FEATURES])
        ys.append(outcome.event)
        cohorts.append(outcome.cohort_month)
        ids.append(rec.worker_id)
    return Matrix(ids, np.asarray(rows, dtype=float), np.asarray(ys, dtype=int),
                  np.asarray(cohorts, dtype=int))


def time_split(matrix: Matrix, train_cohorts: int) -> tuple[Matrix, Matrix, str]:
    """Split on cohort month when more than one exists, else fall back honestly."""
    unique = np.unique(matrix.cohorts)
    if len(unique) < 2:
        rng = np.random.default_rng(20261121)
        idx = rng.permutation(len(matrix))
        cut = int(len(matrix) * 0.7)
        mask = np.zeros(len(matrix), dtype=bool)
        mask[idx[:cut]] = True
        return (matrix.subset(mask), matrix.subset(~mask),
                "RANDOM_SPLIT_NO_TIME_DIMENSION")
    mask = matrix.cohorts < train_cohorts
    return (matrix.subset(mask), matrix.subset(~mask),
            f"TIME_SPLIT_BY_COHORT_MONTH_LT_{train_cohorts}")
