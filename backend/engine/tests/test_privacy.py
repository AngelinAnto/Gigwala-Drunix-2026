from gigwala_engine.digest import canonical_json
from gigwala_engine.engine import assess

from .conftest import SALT

ALLOWED_PAYLOAD_KEYS = {
    "assessment_id",
    "worker_hash",
    "featureset_version",
    "model_version",
    "policy_version",
    "feature_digest",
    "observation_start",
    "observation_end",
    "requested_loan_paise",
    "requested_tenure_days",
    "gai",
    "capacity_band",
    "capacity_band_per_capita",
    "evidence_grade",
    "routing",
    "flags",
    "reason_codes",
    "affordability",
    "created_at",
}

FORBIDDEN_SUBSTRINGS = (
    "worker_id",
    "narration",
    "counterparty",
    "account",
    "phone",
    "aadhaar",
    "pan_",
    "platform_id",
    "gw_syn",
)


def test_payload_carries_no_worker_identifier(record):
    a = assess(record, salt=SALT)
    payload = a.to_payload()
    assert "worker_id" not in payload
    assert record.worker_id not in canonical_json(payload)


def test_payload_key_set_is_closed(record):
    payload = assess(record, salt=SALT).to_payload()
    assert set(payload) == ALLOWED_PAYLOAD_KEYS


def test_payload_has_no_raw_identifiers(record):
    text = canonical_json(assess(record, salt=SALT).to_payload()).lower()
    for token in FORBIDDEN_SUBSTRINGS:
        assert token not in text, f"{token} leaked into the on-chain payload"


def test_worker_hash_is_salted_hex(record):
    a = assess(record, salt=SALT)
    assert len(a.worker_hash) == 64
    assert a.worker_hash != record.worker_id
    int(a.worker_hash, 16)  # raises if not hex


def test_analyst_row_leaves_worker_id_for_the_batch_runner(record):
    # to_row() never carries the identifier itself; the CLI fills it from the
    # input row so the payload stays clean.
    a = assess(record, salt=SALT)
    row = a.to_row()
    assert row["worker_id"] is None
    assert len(row["worker_hash"]) == 64


def test_reason_codes_carry_no_identifiers(record):
    a = assess(record, salt=SALT)
    for code in a.reason_codes:
        assert record.worker_id not in code.worker_text
        assert record.worker_id not in code.lender_text
