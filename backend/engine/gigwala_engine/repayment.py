"""Income-linked repayment schedule.

Shape: percentage-of-inflow deduction against a schedule cap, with the
remainder carried as tenure extension rather than capitalised arrears.

The numbers this module needs (the cap, the extension limit) are lender policy
values. The module never invents an interest rate: it schedules principal and
says so.
"""

from __future__ import annotations

from .contracts import RepaymentPlan, RepaymentWeek, ScenarioSummary
from .features import Derived
from .policy import Policy

SCENARIOS: tuple[tuple[str, float], ...] = (
    ("base_projection", 1.00),
    ("dry_60pct", 0.60),
    ("dry_25pct", 0.25),
    ("surge_140pct", 1.40),
)


def _simulate(
    principal_paise: int,
    weekly_inflow_paise: int,
    cap_pct: float,
    max_weeks: int,
) -> tuple[list[RepaymentWeek], int | None, int, float, int]:
    outstanding = principal_paise
    total = 0
    max_share = 0.0
    zero_weeks = 0
    weeks: list[RepaymentWeek] = []

    for week in range(1, max_weeks + 1):
        if outstanding <= 0:
            break
        if weekly_inflow_paise <= 0:
            deduction = 0
            zero_weeks += 1
            share = 0.0
        else:
            deduction = min(int(round(weekly_inflow_paise * cap_pct)), outstanding)
            share = deduction / weekly_inflow_paise
        outstanding -= deduction
        total += deduction
        max_share = max(max_share, share)
        weeks.append(
            RepaymentWeek(
                week=week,
                projected_inflow_paise=weekly_inflow_paise,
                deduction_paise=deduction,
                outstanding_after_paise=outstanding,
                shortfall_carried_paise=0,
            )
        )

    weeks_to_clear = weeks[-1].week if outstanding <= 0 and weeks else None
    return weeks, weeks_to_clear, total, max_share, zero_weeks


def build(d: Derived, requested_loan_paise: int, tenure_days: int, policy: Policy) -> RepaymentPlan:
    tenure_weeks = max(1, (tenure_days + 6) // 7)
    weekly_inflow = (d.conservative_monthly_income_paise * 12) // 52
    max_weeks = tenure_weeks + policy.max_tenure_extension_weeks

    base_weeks, weeks_to_clear, total, max_share, zero_weeks = _simulate(
        requested_loan_paise, weekly_inflow, policy.deduction_cap_pct_of_inflow, max_weeks
    )

    scenarios: list[ScenarioSummary] = []
    for label, multiplier in SCENARIOS:
        _, clear, tot, share, zeros = _simulate(
            requested_loan_paise,
            int(round(weekly_inflow * multiplier)),
            policy.deduction_cap_pct_of_inflow,
            max_weeks,
        )
        scenarios.append(
            ScenarioSummary(
                label=label,
                inflow_multiplier=multiplier,
                weeks_to_clear=clear,
                total_deducted_paise=tot,
                max_deduction_share=round(share, 4),
                zero_income_weeks=zeros,
            )
        )

    return RepaymentPlan(
        principal_paise=requested_loan_paise,
        tenure_weeks=tenure_weeks,
        deduction_cap_pct=policy.deduction_cap_pct_of_inflow,
        projected_weekly_inflow_paise=weekly_inflow,
        weeks=tuple(base_weeks),
        scenarios=tuple(scenarios),
        assumptions=(
            "Projection holds the trailing 90-day mean weekly verified inflow flat; it is not a forecast.",
            f"Deduction is capped at {policy.deduction_cap_pct_of_inflow:.0%} of that week's inflow; the cap is a lender policy value, not a regulatory figure.",
            "Principal only: interest, fees and taxes are applied by the lender outside this schedule.",
            "A zero-income week produces zero deduction and extends tenure; no penalty accrual is modelled.",
            "The debit mandate and its execution sit with the regulated payment system; this schedule records the obligation and its settlement.",
            "A sustained dry spell that outlasts the extension limit needs a defined failure path: this schedule does not resolve it.",
        ),
    )
