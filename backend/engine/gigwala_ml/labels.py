"""The label contract, and a behavioural outcome simulator.

THE POINT OF THIS FILE
There is no real repayment label in the project yet. Everything here is a
placeholder that makes the rest of the ML pipeline runnable and testable, and it
says so in every object it produces.

The simulator is deliberately *independent* of the scorecard: it never reads the
GAI, the capacity band or any pillar score. It simulates monthly cash flow from
the raw features and marks an event when the worker cannot cover instalments.
That makes it a genuinely different generator from `synthetic_risk_tier`, so a
model trained on it learns cash-flow dynamics rather than the rule it was handed.

It is still a simulation. It is not evidence of predictive power.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Sequence

from gigwala_engine.contracts import WorkerRecord
from gigwala_engine.features import VERIFIED_30D, VERIFIED_90D

PROVENANCE_SYNTHETIC = "SYNTHETIC_BEHAVIOURAL_SIMULATION_NOT_GROUND_TRUTH"
PROVENANCE_OBSERVED = "OBSERVED_REPAYMENT_OUTCOMES"


@dataclass(frozen=True)
class LabelContract:
    """What the label means, defined before any model sees the data.

    The lender must ratify every field here. Until it does, no model trained
    against this contract is a credit model.
    """

    name: str = "dpd30_within_12m"
    event: str = (
        "the worker misses the equivalent of two monthly instalments, or is 30+ days "
        "past due, at any point within 12 months of disbursement"
    )
    observation_window_days: int = 90
    performance_window_months: int = 12
    minimum_tenure_days: int = 30
    exclusions: tuple[str, ...] = (
        "settled_within_30_days",
        "fraud_confirmed",
        "restructured_or_written_off",
        "fewer_than_two_instalments_paid",
    )
    provenance: str = PROVENANCE_SYNTHETIC
    ratify_with_lender: tuple[str, ...] = (
        "the event definition (2 instalments vs 30 DPD vs 90 DPD)",
        "the performance window (12 vs 18 vs 24 months)",
        "whether a cured default counts as an event",
        "the exclusion list",
        "the minimum observation window before a worker is scoreable at all",
    )

    @property
    def is_synthetic(self) -> bool:
        return self.provenance != PROVENANCE_OBSERVED


@dataclass(frozen=True)
class Outcome:
    worker_id: str
    cohort_month: int
    event: int                      # 1 = the label's event occurred
    months_to_event: int | None
    worst_month_shortfall_paise: int
    months_simulated: int
    note: str = PROVENANCE_SYNTHETIC
    #: False when no loan sized to this worker's capacity could be offered at all.
    #: Those workers have no observable outcome, exactly as in a real book, and are
    #: excluded from training rather than labelled a success or a failure.
    offered: bool = True


@dataclass(frozen=True)
class SimulationParams:
    """Every number here is an assumption. None of it comes from observed repayment."""

    months: int = 12
    income_volatility_scale: float = 1.0     # multiplies the worker's own weekly CV
    dry_spell_probability: float = 0.08      # per month, a week with no work
    shock_probability: float = 0.08          # per month, an unplanned expense
    shock_size_months_of_income: float = 0.6
    instalment_fraction_of_income: float = 0.30
    instalment_cap_fraction_of_disposable: float = 0.25
    buffer_months_of_income: float = 0.0
    seed: int = 20261121
    notes: tuple[str, ...] = (
        "Dry-spell and shock probabilities are placeholders, not measured frequencies.",
        "The instalment is sized to a share of what is left after essentials and existing "
        "debt, because a lender sizes a loan to capacity rather than to what was asked for.",
        "These values were swept to land the event rate in a 10-25% band. That band is an "
        "assumption about a micro-loan book, not an estimate from data.",
        "Replace this entire simulator with observed outcomes from a pilot before any model is used.",
    )


def _verified_monthly_paise(record: WorkerRecord) -> int:
    v30 = sum(record.money(f) or 0 for f in VERIFIED_30D)
    v90 = sum(record.money(f) or 0 for f in VERIFIED_90D)
    return min(v30, v90 // 3)


def _stable_seed(worker_id: str) -> int:
    """A seed that does not change between processes.

    Python salts str.__hash__ per interpreter, so `hash(worker_id)` would make the
    simulated label differ run to run. That is the one thing a label must never do.
    """
    digest = hashlib.sha256(worker_id.encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _lognormal(rng: list[float], sigma: float) -> float:
    """Deterministic standard normal from a small LCG, Box-Muller.

    A local generator keeps the simulation reproducible across numpy versions and
    machines, which matters because the label must be stable for a given seed.
    """
    rng[0] = (1103515245 * rng[0] + 12345) % (2 ** 31)
    u1 = (rng[0] / (2 ** 31)) or 1e-9
    rng[0] = (1103515245 * rng[0] + 12345) % (2 ** 31)
    u2 = rng[0] / (2 ** 31)
    z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    return math.exp(z * sigma)


def simulate(
    record: WorkerRecord,
    cohort_month: int = 0,
    params: SimulationParams | None = None,
) -> Outcome:
    """Simulate 12 months of cash flow and mark an event if the worker cannot cope."""
    params = params or SimulationParams()
    income = _verified_monthly_paise(record)
    if income <= 0:
        return Outcome(record.worker_id, cohort_month, 0, None, 0, 0,
                       note="no verified income: no loan would be offered",
                       offered=False)

    essential = (record.money("observed_essential_household_spend_30d_inr") or 0) + (
        record.money("verified_work_expenses_30d_inr") or 0
    )
    existing_debt = record.money("verified_debt_repayments_30d_inr") or 0
    # A lender sizes the loan to what the worker can service, not to what was asked
    # for. The instalment is the smaller of a policy share of income and a share of
    # what is actually left after essentials and existing debt.
    disposable = income - essential - existing_debt
    capacity = max(0, int(disposable * params.instalment_cap_fraction_of_disposable))
    instalment = min(int(round(income * params.instalment_fraction_of_income)), capacity)
    if instalment <= 0:
        return Outcome(record.worker_id, cohort_month, 0, None, 0, 0,
                       note="no loan sizeable to capacity; outcome not observable",
                       offered=False)
    buffer_paise = int(round(income * params.buffer_months_of_income))

    cv = record.num("weekly_income_cv_90d") or 0.35
    sigma = max(0.05, min(1.2, cv * params.income_volatility_scale))

    seed = (params.seed + (_stable_seed(record.worker_id) % 100003)) % (2 ** 31)
    rng = [seed]

    shortfalls = 0
    worst = 0
    first_event: int | None = None
    balance = 0  # running savings; a bad month draws it down before it counts as a miss

    for month in range(1, params.months + 1):
        draw = _lognormal(rng, sigma)
        month_income = int(income * draw)

        # a dry week: one quarter of the month's earnings lost
        if (rng[0] / (2 ** 31)) < params.dry_spell_probability:
            month_income = int(month_income * 0.75)
        rng[0] = (1103515245 * rng[0] + 12345) % (2 ** 31)

        shock = 0
        if (rng[0] / (2 ** 31)) < params.shock_probability:
            shock = int(income * params.shock_size_months_of_income)
        rng[0] = (1103515245 * rng[0] + 12345) % (2 ** 31)

        # A household absorbs a thin month from savings before it misses a payment.
        surplus = month_income + buffer_paise - essential - existing_debt - shock - instalment
        balance += surplus
        if balance < 0:
            shortfalls += 1
            worst = max(worst, -balance)
            balance = 0  # the shortfall is met informally; it still counts as a miss
            if shortfalls >= 2 and first_event is None:
                first_event = month

    return Outcome(
        worker_id=record.worker_id,
        cohort_month=cohort_month,
        event=1 if first_event is not None else 0,
        months_to_event=first_event,
        worst_month_shortfall_paise=worst,
        months_simulated=params.months,
    )


def simulate_population(
    records: Sequence[WorkerRecord],
    params: SimulationParams | None = None,
    cohort_month=0,
) -> list[Outcome]:
    out = []
    for i, rec in enumerate(records):
        cm = cohort_month(i) if callable(cohort_month) else cohort_month
        out.append(simulate(rec, cm, params))
    return out


def base_rate(outcomes: Sequence[Outcome]) -> float:
    if not outcomes:
        return 0.0
    return sum(o.event for o in outcomes) / len(outcomes)
