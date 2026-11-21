import json
import pathlib

import pytest

from gigwala_engine.engine import assess
from gigwala_engine.policy import Policy

from .conftest import SALT

HCES = pathlib.Path(__file__).resolve().parents[1] / "gigwala_engine" / "hces_attribution.json"


def test_hces_artifact_is_present_and_sourced():
    data = json.loads(HCES.read_text(encoding="utf-8"))
    assert data["households"] > 100_000
    assert "HCES" in data["source"]
    bounds = data["bounds"]
    assert 0 < bounds["per_capita_lower_bound"] <= bounds["sole_earner_upper_bound"] == 1.0
    assert data["per_capita_attribution"]["weighted_median"] == pytest.approx(
        bounds["per_capita_lower_bound"], abs=1e-4
    )


def test_policy_default_uses_the_hces_lower_bound():
    policy = Policy()
    artifact = json.loads(HCES.read_text(encoding="utf-8"))
    assert policy.per_capita_attribution == pytest.approx(
        artifact["bounds"]["per_capita_lower_bound"], abs=1e-4
    )
    # conservative default: the sole-earner end
    assert policy.household_spend_attribution == 1.0


def test_per_capita_must_not_exceed_the_sole_earner_bound():
    with pytest.raises(ValueError, match="per_capita_attribution"):
        Policy(household_spend_attribution=0.5, per_capita_attribution=0.8)


def test_range_reports_both_ends(record):
    a = assess(record, salt=SALT)
    assert a.capacity_band_per_capita is not None
    assert a.affordability.attribution_used == 1.0


def test_per_capita_band_is_never_worse_than_the_sole_earner_band(records):
    order = ["C1_STRONG", "C2_ADEQUATE", "C3_TIGHT", "C4_STRETCHED", "C5_NOT_SERVICEABLE"]
    for rec in records:
        a = assess(rec, salt=SALT)
        if a.capacity_band_per_capita is None:
            continue
        assert order.index(a.capacity_band_per_capita) <= order.index(a.capacity_band)


def test_sensitive_band_raises_a_flag_and_a_reason(records):
    sensitive = [
        a for a in (assess(r, salt=SALT) for r in records)
        if a.capacity_band_per_capita not in (None, a.capacity_band)
    ]
    assert sensitive, "fixture should contain at least one attribution-sensitive worker"
    for a in sensitive:
        assert "BAND_SENSITIVE_TO_HOUSEHOLD_ATTRIBUTION" in a.flags
        assert "HOUSEHOLD_ATTRIBUTION_SENSITIVE" in [r.code for r in a.reason_codes]


def test_range_can_be_switched_off(record):
    a = assess(record, Policy(report_attribution_range=False), salt=SALT)
    assert a.capacity_band_per_capita is None
