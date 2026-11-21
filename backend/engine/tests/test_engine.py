import pytest
from dataclasses import replace

from gigwala_engine.digest import canonical_json
from gigwala_engine.engine import (
    DISCLAIMER,
    FEATURESET_VERSION,
    MODEL_VERSION,
    ROUTING,
    assess,
    assess_batch,
)
from gigwala_engine.policy import DEFAULT_POLICY

from .conftest import SALT, zero_income_record

FORBIDDEN_WORDS = ("APPROV", "REJECT", "DECLIN", "ELIGIB", "SANCTION", "DECISION:")


def test_assessment_is_deterministic(record):
    first = assess(record, DEFAULT_POLICY, salt=SALT)
    second = assess(record, DEFAULT_POLICY, salt=SALT)
    assert first.assessment_id == second.assessment_id
    assert first.feature_digest == second.feature_digest
    assert canonical_json(first.to_payload()) == canonical_json(second.to_payload())


def test_identical_features_for_different_workers_do_not_collide(record):
    a = assess(record, DEFAULT_POLICY, salt=SALT)
    b = assess(replace(record, worker_id="GW_SYN_OTHER"), DEFAULT_POLICY, salt=SALT)
    assert a.feature_digest == b.feature_digest
    assert a.assessment_id != b.assessment_id


def test_versions_are_stamped(record):
    a = assess(record, DEFAULT_POLICY, salt=SALT)
    assert a.featureset_version == FEATURESET_VERSION
    assert a.model_version == MODEL_VERSION
    assert a.policy_version == DEFAULT_POLICY.version


def test_routing_is_never_a_lending_decision(records):
    for a in assess_batch(records, DEFAULT_POLICY, salt=SALT):
        assert a.routing in ROUTING
        for word in FORBIDDEN_WORDS:
            assert word not in a.routing.upper()
            assert word not in a.capacity_band.upper()


def test_non_complete_coverage_always_routes_to_a_human(records):
    for rec, a in zip(records, assess_batch(records, DEFAULT_POLICY, salt=SALT)):
        flag = rec.text("data_quality_flag")
        if flag and flag != "COMPLETE":
            assert a.routing == "MANUAL_REVIEW_REQUIRED_DATA_QUALITY"


def test_complete_coverage_with_income_is_always_scored(records):
    for rec, a in zip(records, assess_batch(records, DEFAULT_POLICY, salt=SALT)):
        if rec.text("data_quality_flag") == "COMPLETE" and a.evidence_grade != "E4":
            assert a.gai is not None


def test_zero_income_is_reported_not_scored(record):
    rec = zero_income_record(record)
    a = assess(rec, DEFAULT_POLICY, salt=SALT)
    assert a.gai is None
    assert "NO_VERIFIED_INCOME" in a.flags
    assert a.evidence_grade == "E4"
    assert "NO_VERIFIED_INCOME" in [r.code for r in a.reason_codes]


def test_boundary_loan_of_one_paise(record):
    a = assess(replace(record, requested_loan_paise=1), DEFAULT_POLICY, salt=SALT)
    assert a.requested_loan_paise == 1
    assert a.affordability.proposed_instalment_paise >= 0


def test_disclaimer_travels_with_the_pack(record):
    a = assess(record, DEFAULT_POLICY, salt=SALT)
    assert a.disclaimer == DISCLAIMER
    assert "bank or NBFC" in a.to_row()["disclaimer"]


def test_salt_is_required(record):
    with pytest.raises(ValueError, match="salt"):
        assess(record, DEFAULT_POLICY, salt="")


def test_evidence_grade_and_flags_are_consistent(records):
    for a in assess_batch(records, DEFAULT_POLICY, salt=SALT):
        if a.evidence_grade == "E4":
            assert a.gai is None or "NO_VERIFIED_INCOME" not in a.flags
        assert len(a.reason_codes) <= 8


def test_repayment_plan_can_be_switched_off(record):
    a = assess(record, DEFAULT_POLICY, salt=SALT, include_repayment=False)
    assert a.repayment is None
