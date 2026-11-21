import pytest

from gigwala_engine import scorecard
from gigwala_engine.features import compute
from gigwala_engine.policy import DEFAULT_POLICY


def test_piecewise_interpolates_and_clamps():
    knots = [(0.0, 100.0), (1.0, 0.0)]
    assert scorecard.piecewise(0.5, knots) == pytest.approx(50.0)
    assert scorecard.piecewise(-3.0, knots) == 100.0
    assert scorecard.piecewise(9.0, knots) == 0.0
    assert scorecard.piecewise(None, knots) is None


def test_piecewise_handles_unsorted_knots():
    assert scorecard.piecewise(0.5, [(1.0, 0.0), (0.0, 100.0)]) == pytest.approx(50.0)


def test_weighted_average_skips_missing_components():
    assert scorecard._wavg(((80.0, 0.5), (None, 0.5))) == pytest.approx(80.0)
    assert scorecard._wavg(((None, 1.0),)) is None


def test_pillar_scores_stay_in_range(records):
    for rec in records:
        derived = compute(rec, DEFAULT_POLICY)
        pillars, gai = scorecard.score(rec, derived, DEFAULT_POLICY)
        assert len(pillars) == 4
        for pillar in pillars:
            if pillar.points is not None:
                assert 0.0 <= pillar.points <= 100.0
        if gai is not None:
            assert 0.0 <= gai <= 100.0


def test_pillar_weights_come_from_policy(records):
    derived = compute(records[0], DEFAULT_POLICY)
    pillars, _ = scorecard.score(records[0], derived, DEFAULT_POLICY)
    assert sum(p.weight for p in pillars) == pytest.approx(1.0)
    assert {p.name for p in pillars} == set(scorecard.PILLAR_NAMES)


def test_no_income_leaves_the_composite_unscored(records):
    from tests.conftest import zero_income_record

    rec = zero_income_record(records[0])
    derived = compute(rec, DEFAULT_POLICY)
    pillars, gai = scorecard.score(rec, derived, DEFAULT_POLICY)
    assert gai is None
    assert sum(p.weight for p in pillars if p.available) < 0.5
