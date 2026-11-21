"""Scoring a worker with the ML scorecard, and explaining it in plain words.

Two things this module refuses to do:

1. Score with a model whose label was simulated, unless the caller says so
   explicitly. The guard that blocks training on a fake label also blocks
   quoting a probability from one.
2. Return a bare number. Every score comes with the handful of reasons that
   moved it, in sentences a credit officer can read out loud.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from gigwala_engine.contracts import WorkerRecord
from gigwala_engine.policy import Policy

from .dataset import FEATURES, Matrix, feature_row
from .labels import LabelContract
from .model import Scorecard, SyntheticLabelError
from .woe import Binner


def load(path: str | Path) -> Scorecard:
    """Rebuild a scorecard from its JSON. No pickle: a model you can read is a
    model you can audit."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    contract = LabelContract(
        name=payload["label_contract"]["name"],
        event=payload["label_contract"]["event"],
        provenance=payload["label_contract"]["provenance"],
    )
    binners = {name: Binner(name=name, **spec) for name, spec in payload["binners"].items()}
    return Scorecard(
        contract=contract,
        binners=binners,
        coefficients=payload["coefficients"],
        intercept=payload["intercept"],
        medians=payload["medians"],
        n_train=payload["n_train"],
        n_events=payload["n_events"],
        version=payload["version"],
    )


@dataclass(frozen=True)
class Reason:
    feature: str
    contribution: float
    direction: str        # "raises" | "lowers"
    plain: str


@dataclass(frozen=True)
class Score:
    probability: float
    provenance: str
    synthetic: bool
    reasons: tuple[Reason, ...]

    @property
    def percent(self) -> int:
        return int(round(self.probability * 100))


PLAIN_WORDS = {
    "log_income": ("income level", "what they earn each month"),
    "loan_to_income": ("size of the loan against income", "how big the loan is next to a month's earnings"),
    "obligation_ratio": ("existing loan repayments", "what they already repay each month"),
    "disposable_ratio": ("money left after essentials", "what is left once essentials are paid"),
    "instalment_ratio": ("instalment against income", "how much the instalment takes from earnings"),
    "active_day_share": ("days worked", "how many days in the month they worked"),
    "weekly_cv": ("week-to-week variation", "how much the weekly earnings move about"),
    "income_gap_days": ("longest break without work", "the longest stretch with no earnings"),
    "top_platform_share": ("reliance on one app", "how much comes from a single app"),
    "months_of_history": ("length of record", "how many months of records exist"),
    "income_verification_rate": ("share of verified income", "how much of the income is confirmed"),
    "unknown_txn_share": ("unexplained transactions", "how many payments we could not identify"),
    "active_week_share": ("weeks worked", "how many weeks had earnings"),
    "work_expense_ratio": ("running costs", "fuel and other costs of doing the work"),
}


def _matrix_for(record: WorkerRecord, policy: Policy) -> Matrix:
    row = feature_row(record, policy)
    X = np.asarray([[row[c] for c in FEATURES]], dtype=float)
    return Matrix([record.worker_id], X, np.zeros(1, dtype=int), np.zeros(1, dtype=int))


def score(
    record: WorkerRecord,
    card: Scorecard,
    policy: Policy,
    *,
    allow_synthetic: bool = False,
    top: int = 3,
) -> Score:
    """Score one worker, with the reasons that moved the number."""
    if card.contract.is_synthetic and not allow_synthetic:
        raise SyntheticLabelError(
            f"this model was trained on {card.contract.provenance}. Its output is the "
            "chance the simulator would flag the worker, not the chance they repay. "
            "Pass allow_synthetic=True only for pipeline checks, and never show the "
            "number to a worker, a lender or a credit officer."
        )

    matrix = _matrix_for(record, policy)
    probability = float(card.predict_proba(matrix)[0])

    design = card._design(matrix)[0]
    contributions = []
    for i, name in enumerate(FEATURES):
        weight = card.coefficients.get(name, 0.0)
        contributions.append((name, float(weight * design[i])))

    # the intercept sets the baseline, so centre the contributions on it
    contributions.sort(key=lambda kv: -abs(kv[1]))

    reasons = []
    for name, value in contributions[:top]:
        if abs(value) < 1e-6:
            continue
        short, plain = PLAIN_WORDS.get(name, (name, name))
        direction = "raises" if value > 0 else "lowers"
        reasons.append(Reason(
            feature=name,
            contribution=round(value, 4),
            direction=direction,
            plain=f"{plain} {direction} the risk in this model",
        ))

    return Score(
        probability=probability,
        provenance=card.contract.provenance,
        synthetic=card.contract.is_synthetic,
        reasons=tuple(reasons),
    )


def summary(score_result: Score) -> str:
    """One paragraph a non-technical reader can follow."""
    lines = [
        f"Model output: {score_result.percent}% (provenance: {score_result.provenance}).",
    ]
    if score_result.synthetic:
        lines.append(
            "This number comes from a simulated label, so it measures agreement with a "
            "simulator, not the chance of repayment. Do not use it in a credit decision."
        )
    if score_result.reasons:
        lines.append("What moved it most:")
        lines += [f"  - {r.plain}" for r in score_result.reasons]
    return "\n".join(lines)
