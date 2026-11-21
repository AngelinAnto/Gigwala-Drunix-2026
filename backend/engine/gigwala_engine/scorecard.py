"""Deterministic four-pillar scorecard.

This produces the GigWala Assessment Index (GAI), 0-100. It is an *index of
evidence strength and affordability*, not a credit score, not a probability of
default, and not an approval. The points maps below are policy choices.

A pillar whose inputs are missing scores None; the composite renormalises over
the pillars that do have evidence. If more than half the weight is missing, the
composite is None and the pack routes to manual review.
"""

from __future__ import annotations

from typing import Sequence

from .contracts import PillarScore, WorkerRecord
from .features import Derived
from .policy import Policy

PILLAR_NAMES = (
    "earnings_capacity",
    "income_regularity",
    "stability_concentration",
    "commitment_capacity",
)


def piecewise(x: float | None, points: Sequence[tuple[float, float]]) -> float | None:
    """Linear interpolation across (x, points) knots, clamped at both ends."""
    if x is None:
        return None
    pts = sorted(points, key=lambda p: p[0])
    if x <= pts[0][0]:
        return float(pts[0][1])
    if x >= pts[-1][0]:
        return float(pts[-1][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return float(y1)
            t = (x - x0) / (x1 - x0)
            return float(y0 + t * (y1 - y0))
    return float(pts[-1][1])


# --- knot tables (policy choices) ---------------------------------------
_LOAN_TO_INCOME = [(0.0, 100), (0.5, 92), (1.0, 80), (2.0, 62), (3.0, 45), (5.0, 22), (8.0, 5)]
_ACTIVE_DAYS = [(0.0, 0), (0.2, 30), (0.4, 60), (0.6, 80), (0.8, 95), (1.0, 100)]
_WEEKLY_CV = [(0.0, 100), (0.25, 95), (0.5, 80), (0.8, 60), (1.2, 35), (2.0, 10), (3.5, 0)]
_INCOME_GAP = [(0.0, 100), (3, 95), (7, 80), (14, 55), (21, 30), (30, 10), (45, 0)]
_TOP_SOURCE = [(0.0, 100), (0.4, 95), (0.6, 80), (0.8, 55), (0.95, 25), (1.0, 10)]
_HISTORY = [(0.0, 0), (1, 30), (2, 55), (3, 75), (6, 95), (12, 100)]
_OBLIGATION = [(0.0, 100), (0.1, 90), (0.2, 70), (0.35, 45), (0.5, 20), (0.7, 5)]
_POST_LOAN_BUFFER = [(-0.2, 0), (0.0, 25), (0.1, 55), (0.2, 75), (0.3, 90), (0.5, 100)]


def _wavg(parts: Sequence[tuple[float | None, float]]) -> float | None:
    num = 0.0
    den = 0.0
    for value, weight in parts:
        if value is None:
            continue
        num += value * weight
        den += weight
    if den == 0:
        return None
    return num / den


def earnings_capacity(record: WorkerRecord, d: Derived) -> PillarScore:
    points = piecewise(d.loan_to_monthly_income, _LOAN_TO_INCOME)
    notes = ()
    if d.loan_to_monthly_income is None:
        notes = ("no verified income in the window",)
    elif d.loan_to_monthly_income > 3.0:
        notes = ("requested amount exceeds three months of verified income",)
    return PillarScore(
        name="earnings_capacity",
        points=points,
        weight=0.0,  # set by caller from policy
        components=(
            ("loan_to_monthly_income", d.loan_to_monthly_income),
            ("conservative_monthly_income_inr", d.conservative_monthly_income_paise / 100),
            ("verified_income_30d_inr", d.verified_income_30d_paise / 100),
            ("verified_income_90d_inr", d.verified_income_90d_paise / 100),
        ),
        notes=notes,
    )


def income_regularity(record: WorkerRecord, d: Derived) -> PillarScore:
    days_pts = piecewise(d.active_day_share_30d, _ACTIVE_DAYS)
    cv_pts = piecewise(d.weekly_income_cv, _WEEKLY_CV)
    gap_pts = piecewise(d.max_income_gap_days, _INCOME_GAP)
    points = _wavg(((days_pts, 0.40), (cv_pts, 0.35), (gap_pts, 0.25)))
    notes = ()
    if d.max_income_gap_days is None:
        notes = ("no verified income dates, so gap and volatility are unmeasured",)
    return PillarScore(
        name="income_regularity",
        points=points,
        weight=0.0,
        components=(
            ("active_day_share_30d", d.active_day_share_30d),
            ("weekly_income_cv_90d", d.weekly_income_cv),
            ("max_income_gap_days_90d", d.max_income_gap_days),
        ),
        notes=notes,
    )


def stability_concentration(record: WorkerRecord, d: Derived) -> PillarScore:
    top_pts = piecewise(d.top_platform_income_share, _TOP_SOURCE)
    hist_pts = piecewise(d.months_of_history, _HISTORY)
    week_pts = piecewise(d.active_week_share_90d, _ACTIVE_DAYS)
    points = _wavg(((top_pts, 0.40), (hist_pts, 0.35), (week_pts, 0.25)))
    notes = ()
    if d.top_platform_income_share is None:
        notes = ("platform concentration not measurable (single or non-platform source)",)
    return PillarScore(
        name="stability_concentration",
        points=points,
        weight=0.0,
        components=(
            ("top_platform_income_share_90d", d.top_platform_income_share),
            ("months_of_history", d.months_of_history),
            ("active_week_share_90d", d.active_week_share_90d),
        ),
        notes=notes,
    )


def commitment_capacity(record: WorkerRecord, d: Derived) -> PillarScore:
    ob_pts = piecewise(d.obligation_ratio, _OBLIGATION)
    buf_pts = piecewise(d.post_loan_buffer_ratio, _POST_LOAN_BUFFER)
    points = _wavg(((ob_pts, 0.45), (buf_pts, 0.55)))
    notes = ()
    if d.post_loan_buffer_ratio is None:
        notes = ("no verified income, so post-loan buffer is unmeasured",)
    return PillarScore(
        name="commitment_capacity",
        points=points,
        weight=0.0,
        components=(
            ("obligation_ratio", d.obligation_ratio),
            ("post_loan_buffer_ratio", d.post_loan_buffer_ratio),
            ("disposable_30d_inr", d.disposable_30d_paise / 100),
            ("proposed_instalment_30d_inr", d.proposed_instalment_30d_paise / 100),
        ),
        notes=notes,
    )


def score(record: WorkerRecord, d: Derived, policy: Policy) -> tuple[tuple[PillarScore, ...], float | None]:
    weights = policy.pillar_weights
    weight_map = {
        "earnings_capacity": weights.earnings_capacity,
        "income_regularity": weights.income_regularity,
        "stability_concentration": weights.stability_concentration,
        "commitment_capacity": weights.commitment_capacity,
    }
    raw = (
        earnings_capacity(record, d),
        income_regularity(record, d),
        stability_concentration(record, d),
        commitment_capacity(record, d),
    )
    pillars = tuple(
        PillarScore(
            name=p.name,
            points=p.points,
            weight=weight_map[p.name],
            components=p.components,
            notes=p.notes,
        )
        for p in raw
    )

    available_weight = sum(p.weight for p in pillars if p.available)
    if available_weight < 0.5:
        return pillars, None
    gai = sum(p.points * p.weight for p in pillars if p.available) / available_weight
    return pillars, round(gai, 2)
