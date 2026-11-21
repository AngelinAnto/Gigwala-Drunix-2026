"""The Python half and the Go half must agree on the payload shape.

The contract decodes with DisallowUnknownFields, so one renamed key silently
breaks every submission. These tests pin the contract.
"""
import json
import pathlib

from gigwala_engine.engine import assess

from .conftest import FIXTURE

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "chaincode_input.json"
GO_SOURCE = ROOT / "chaincode" / "assessment_registry.go"

# Must match AssessmentInput in assessment_registry.go exactly.
EXPECTED_KEYS = {
    "assessmentId",
    "workerHash",
    "featureSetVersion",
    "modelVersion",
    "policyVersion",
    "featureDigest",
    "observationStart",
    "observationEnd",
    "requestedLoanPaise",
    "requestedTenureDays",
    "gaiThousandths",
    "affordabilityBand",
    "capacityBandPerCapita",
    "evidenceGrade",
    "routing",
    "flags",
    "reasonCodes",
    "createdAt",
}


def test_chaincode_input_key_set_is_exact(record):
    payload = assess(record, salt="golden-fixture-salt").to_chaincode_input()
    assert set(payload) == EXPECTED_KEYS


def test_every_expected_key_exists_in_the_go_source():
    source = GO_SOURCE.read_text(encoding="utf-8")
    struct_block = source.split("type AssessmentInput struct {")[1].split("}")[0]
    for key in EXPECTED_KEYS:
        assert f'json:"{key}"' in struct_block, f"{key} is not in AssessmentInput"


def test_golden_payload_matches_the_engine(record):
    committed = json.loads(GOLDEN.read_text(encoding="utf-8"))
    current = assess(record, salt="golden-fixture-salt").to_chaincode_input()
    assert current == committed, "engine output drifted from the committed fixture"


def test_amounts_are_plain_integers_and_gai_is_bounded(record):
    payload = assess(record, salt="golden-fixture-salt").to_chaincode_input()
    assert isinstance(payload["requestedLoanPaise"], str)
    assert payload["requestedLoanPaise"].isdigit()
    assert 0 <= payload["gaiThousandths"] <= 100000
    assert payload["requestedTenureDays"] > 0


def test_flags_and_reason_codes_are_lists_of_strings(record):
    payload = assess(record, salt="golden-fixture-salt").to_chaincode_input()
    assert all(isinstance(f, str) for f in payload["flags"])
    assert all(isinstance(c, str) for c in payload["reasonCodes"])
