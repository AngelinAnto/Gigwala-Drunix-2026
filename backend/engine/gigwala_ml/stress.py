"""Stress scenarios drawn from the Indian gig economy.

Each scenario rewrites a worker's Layer B features the way a real shock would,
then re-runs the assessment. The point is not to predict these events; it is to
show that the engine responds to them in the direction and magnitude a credit
officer would expect, and that a shock which destroys capacity also destroys the
evidence grade rather than leaving a confident-looking pack behind.

Every multiplier here is an ASSUMPTION. The observed 90-day window shows no
festival effect (peak week 1.08x median), so none of these are measured.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Sequence

from gigwala_engine.contracts import WorkerRecord, paise_to_inr
from gigwala_engine.engine import assess
from gigwala_engine.policy import Policy


@dataclass(frozen=True)
class Scenario:
    key: str
    label: str
    why: str
    apply: Callable[[WorkerRecord], WorkerRecord]


def _scale_money(rec: WorkerRecord, field: str, factor: float) -> dict:
    value = rec.money(field)
    if value is None:
        return {}
    return {field: int(round(value * factor))}


def _scale_income(rec: WorkerRecord, factor: float) -> WorkerRecord:
    updates = {}
    for field in ("verified_platform_income_30d_inr", "verified_customer_payment_income_30d_inr",
                  "verified_tips_30d_inr", "other_verified_work_income_30d_inr"):
        updates.update(_scale_money(rec, field, factor))
    for field in ("verified_platform_income_90d_inr",
                  "verified_customer_payment_income_90d_inr",
                  "verified_tips_90d_inr", "other_verified_work_income_90d_inr"):
        updates.update(_scale_money(rec, field, factor))
    return replace(rec, features={**rec.features, **updates})


def _update(rec: WorkerRecord, **updates) -> WorkerRecord:
    return replace(rec, features={**rec.features, **updates})


def festival_quarter(rec: WorkerRecord) -> WorkerRecord:
    """Oct-Nov surge, then a January slump. Both assumed."""
    surged = _scale_income(rec, 1.20)
    return _update(surged, active_income_days_30d=min(30.0, (rec.num("active_income_days_30d") or 0) + 3))


def january_slump(rec: WorkerRecord) -> WorkerRecord:
    """Post-festive demand drop of 15%, assumed."""
    slumped = _scale_income(rec, 0.85)
    return _update(slumped, active_income_days_30d=max(0.0, (rec.num("active_income_days_30d") or 0) - 5))


def fuel_shock(rec: WorkerRecord) -> WorkerRecord:
    """A 15% rise in running costs, absorbed by the worker."""
    expenses = rec.money("verified_work_expenses_30d_inr") or 0
    return _update(rec, verified_work_expenses_30d_inr=int(round(expenses * 1.15)))


def monsoon_dry_spell(rec: WorkerRecord) -> WorkerRecord:
    """Two weeks without work: a quarter of the month's earnings gone."""
    dry = _scale_income(rec, 0.75)
    days = rec.num("active_income_days_30d") or 0
    gap = rec.num("max_income_gap_days_90d") or 0
    return _update(dry, active_income_days_30d=round(days * 0.5, 1),
                   max_income_gap_days_90d=max(gap, 14.0))


def platform_deactivation(rec: WorkerRecord) -> WorkerRecord:
    """The dominant platform stops paying: income falls by its share."""
    share = rec.num("top_platform_income_share_90d")
    share = 0.7 if share is None else min(max(share, 0.0), 1.0)
    loss = 1.0 - share
    shrunk = _scale_income(rec, loss)
    return _update(shrunk, top_platform_income_share_90d=None,
                   active_income_days_30d=round((rec.num("active_income_days_30d") or 0) * loss, 1))


def debt_stacking(rec: WorkerRecord) -> WorkerRecord:
    """The worker takes another loan; obligations rise by 15% of income."""
    income = (rec.money("verified_platform_income_30d_inr") or 0) + (
        rec.money("verified_customer_payment_income_30d_inr") or 0) + (
        rec.money("verified_tips_30d_inr") or 0) + (
        rec.money("other_verified_work_income_30d_inr") or 0)
    existing = rec.money("verified_debt_repayments_30d_inr") or 0
    return _update(rec, verified_debt_repayments_30d_inr=existing + int(round(income * 0.15)))


def medical_shock(rec: WorkerRecord) -> WorkerRecord:
    """A one-off 25,000 hospital bill, treated as a 30-day outflow."""
    spend = rec.money("observed_essential_household_spend_30d_inr") or 0
    return _update(rec, observed_essential_household_spend_30d_inr=spend + 25_000_00)


def verification_drop(rec: WorkerRecord) -> WorkerRecord:
    """A platform stops sharing statements: income is real but no longer provable."""
    platform = rec.money("verified_platform_income_30d_inr") or 0
    platform_90 = rec.money("verified_platform_income_90d_inr") or 0
    moved = int(round(platform * 0.6))
    moved_90 = int(round(platform_90 * 0.6))
    return _update(
        rec,
        verified_platform_income_30d_inr=platform - moved,
        verified_platform_income_90d_inr=platform_90 - moved_90,
        worker_confirmed_platform_income_30d_inr=(rec.money("worker_confirmed_platform_income_30d_inr") or 0) + moved,
        worker_confirmed_platform_income_90d_inr=(rec.money("worker_confirmed_platform_income_90d_inr") or 0) + moved_90,
        income_verification_rate_90d=0.30,
        unknown_transaction_share_90d=0.35,
    )


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("festival_quarter", "Festive quarter (Oct-Nov)",
             "Demand peaks; income rises about 20% for one month", festival_quarter),
    Scenario("january_slump", "Post-festive slump (Jan)",
             "Orders fall back; income drops about 15%", january_slump),
    Scenario("fuel_shock", "Fuel price shock",
             "Running costs up 15%, absorbed by the worker", fuel_shock),
    Scenario("monsoon_dry_spell", "Monsoon dry spell",
             "Two weeks without work; a quarter of the month's earnings lost", monsoon_dry_spell),
    Scenario("platform_deactivation", "Platform deactivation",
             "The dominant platform stops paying", platform_deactivation),
    Scenario("debt_stacking", "Debt stacking",
             "A second loan taken; obligations up 15% of income", debt_stacking),
    Scenario("medical_shock", "Medical shock",
             "A 25,000 hospital bill in the month", medical_shock),
    Scenario("verification_drop", "Platform stops sharing statements",
             "Income is real but no longer provable", verification_drop),
)


@dataclass
class ScenarioResult:
    key: str
    label: str
    why: str
    workers: int
    band_changes: int
    grade_changes: int
    routing_changes: int
    to_review: int
    mean_gai_before: float | None
    mean_gai_after: float | None
    example: dict | None


def run(records: Sequence[WorkerRecord], policy: Policy, salt: str,
        limit: int | None = None) -> list[ScenarioResult]:
    sample = list(records)[:limit] if limit else list(records)
    baseline = [assess(r, policy, salt=salt, include_repayment=False) for r in sample]

    results: list[ScenarioResult] = []
    for scenario in SCENARIOS:
        shocked = [assess(scenario.apply(r), policy, salt=salt, include_repayment=False)
                   for r in sample]

        band_changes = sum(1 for a, b in zip(baseline, shocked) if a.capacity_band != b.capacity_band)
        grade_changes = sum(1 for a, b in zip(baseline, shocked) if a.evidence_grade != b.evidence_grade)
        routing_changes = sum(1 for a, b in zip(baseline, shocked) if a.routing != b.routing)
        to_review = sum(1 for b in shocked if b.routing != "PROCEED_TO_LENDER_UNDERWRITING")

        gais_before = [a.gai for a in baseline if a.gai is not None]
        gais_after = [b.gai for b in shocked if b.gai is not None]

        example = None
        for rec, before, after in zip(sample, baseline, shocked):
            if before.capacity_band != after.capacity_band:
                example = {
                    "worker": rec.worker_id,
                    "band": f"{before.capacity_band} -> {after.capacity_band}",
                    "grade": f"{before.evidence_grade} -> {after.evidence_grade}",
                    "routing": f"{before.routing} -> {after.routing}",
                    "income_before": paise_to_inr(after.affordability.conservative_monthly_income_paise),
                    "disposable_after": paise_to_inr(after.affordability.disposable_30d_paise),
                }
                break

        results.append(ScenarioResult(
            key=scenario.key, label=scenario.label, why=scenario.why, workers=len(sample),
            band_changes=band_changes, grade_changes=grade_changes,
            routing_changes=routing_changes, to_review=to_review,
            mean_gai_before=round(sum(gais_before) / len(gais_before), 2) if gais_before else None,
            mean_gai_after=round(sum(gais_after) / len(gais_after), 2) if gais_after else None,
            example=example,
        ))
    return results
