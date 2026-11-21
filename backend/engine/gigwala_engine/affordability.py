"""Affordability view: what the verified cash flow can service.

The output is a capacity band the lender's own policy engine consumes. It is
not an offer, a limit or an approval.
"""

from __future__ import annotations

from .contracts import Affordability
from .features import Derived
from .policy import Policy

BANDS = ("C1_STRONG", "C2_ADEQUATE", "C3_TIGHT", "C4_STRETCHED", "C5_NOT_SERVICEABLE")

_COVERAGE_KNOTS = ((1.5, "C1_STRONG"), (1.0, "C2_ADEQUATE"), (0.7, "C3_TIGHT"), (0.4, "C4_STRETCHED"))


def band_from_coverage(coverage: float | None) -> str:
    if coverage is None:
        return "C5_NOT_SERVICEABLE"
    for threshold, band in _COVERAGE_KNOTS:
        if coverage >= threshold:
            return band
    return "C5_NOT_SERVICEABLE"


def compute(d: Derived, policy: Policy, attribution: float | None = None) -> Affordability:
    buffer_reserve = int(round(d.conservative_monthly_income_paise * policy.min_buffer_share_of_income))
    headroom = d.disposable_30d_paise - buffer_reserve

    # Second ceiling: total obligations (existing + proposed) as a share of
    # verified income must stay under the policy DTI ceiling.
    dti_capacity = int(round(d.conservative_monthly_income_paise * policy.dti_ceiling)) - d.existing_obligations_30d_paise

    max_instalment = max(0, min(headroom, dti_capacity))
    coverage = (
        max_instalment / d.proposed_instalment_30d_paise if d.proposed_instalment_30d_paise > 0 else None
    )

    return Affordability(
        conservative_monthly_income_paise=d.conservative_monthly_income_paise,
        monthly_income_from_90d_paise=d.monthly_income_from_90d_paise,
        essential_outflow_30d_paise=d.essential_outflow_30d_paise,
        existing_obligations_30d_paise=d.existing_obligations_30d_paise,
        disposable_30d_paise=d.disposable_30d_paise,
        buffer_reserve_paise=buffer_reserve,
        max_sustainable_instalment_paise=max_instalment,
        proposed_instalment_paise=d.proposed_instalment_30d_paise,
        coverage_ratio=round(coverage, 4) if coverage is not None else None,
        obligation_ratio=round(d.obligation_ratio, 4) if d.obligation_ratio is not None else None,
        capacity_band=band_from_coverage(coverage),
        attribution_used=(
            policy.household_spend_attribution if attribution is None else attribution
        ),
    )
