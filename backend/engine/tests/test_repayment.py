import pytest

from gigwala_engine.engine import assess
from gigwala_engine.repayment import SCENARIOS, _simulate, build
from gigwala_engine.features import compute
from gigwala_engine.policy import DEFAULT_POLICY

from .conftest import SALT


def test_zero_income_week_produces_no_deduction_and_no_clearance():
    weeks, clear, total, share, zeros = _simulate(100_000, 0, 0.15, 12)
    assert clear is None
    assert total == 0
    assert all(w.deduction_paise == 0 for w in weeks)
    assert zeros == 12


def test_deduction_never_exceeds_the_cap():
    inflow = 100_000
    cap = 0.15
    weeks, clear, total, share, _ = _simulate(1_000_000, inflow, cap, 200)
    assert all(w.deduction_paise <= int(round(inflow * cap)) for w in weeks)
    assert share <= cap + 1e-9
    assert clear is not None


def test_outstanding_is_monotonic_and_ends_at_zero():
    weeks, clear, total, _, _ = _simulate(200_000, 50_000, 0.15, 100)
    balances = [w.outstanding_after_paise for w in weeks]
    assert balances == sorted(balances, reverse=True)
    assert balances[-1] == 0
    assert total == 200_000
    assert clear == len(weeks)


def test_plan_carries_all_scenarios_and_assumptions(records):
    rec = records[0]
    derived = compute(rec, DEFAULT_POLICY)
    plan = build(derived, rec.requested_loan_paise, rec.requested_tenure_days, DEFAULT_POLICY)
    assert [s.label for s in plan.scenarios] == [label for label, _ in SCENARIOS]
    assert plan.principal_paise == rec.requested_loan_paise
    text = " ".join(plan.assumptions).lower()
    assert "zero-income" in text
    assert "principal only" in text
    assert "not a forecast" in text


def test_drier_scenarios_do_not_clear_faster(records):
    rec = records[0]
    derived = compute(rec, DEFAULT_POLICY)
    plan = build(derived, rec.requested_loan_paise, rec.requested_tenure_days, DEFAULT_POLICY)
    base = next(s for s in plan.scenarios if s.label == "base_projection")
    dry = next(s for s in plan.scenarios if s.label == "dry_25pct")
    if base.weeks_to_clear is not None and dry.weeks_to_clear is not None:
        assert dry.weeks_to_clear >= base.weeks_to_clear


def test_plan_is_attached_to_the_pack(records):
    a = assess(records[0], salt=SALT)
    assert a.repayment is not None
    assert a.repayment.deduction_cap_pct == DEFAULT_POLICY.deduction_cap_pct_of_inflow
