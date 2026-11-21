import pytest

from gigwala_engine.digest import (
    assessment_id,
    canonical_json,
    feature_digest,
    sha256_hex,
    worker_hash,
)

HEX = "a" * 64


def test_canonical_json_sorts_keys():
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_canonical_json_is_nesting_order_independent():
    left = {"outer": {"y": 1, "x": [1, 2]}, "z": 0}
    right = {"z": 0, "outer": {"x": [1, 2], "y": 1}}
    assert canonical_json(left) == canonical_json(right)


def test_canonical_json_quantises_float_noise():
    assert canonical_json({"x": 0.1 + 0.2}) == canonical_json({"x": 0.3})


def test_canonical_json_handles_nan():
    assert canonical_json({"x": float("nan")}) == '{"x":"NaN"}'


def test_feature_digest_is_stable_and_version_sensitive():
    features = {"a": 1, "b": 2.5}
    assert feature_digest(features, "v1") == feature_digest({"b": 2.5, "a": 1}, "v1")
    assert feature_digest(features, "v1") != feature_digest(features, "v2")


def test_worker_hash_requires_a_salt():
    with pytest.raises(ValueError, match="salt"):
        worker_hash("GW_SYN_V2_0002", "")


def test_worker_hash_is_salted_and_irreversible():
    a = worker_hash("GW_SYN_V2_0002", "salt-one")
    b = worker_hash("GW_SYN_V2_0002", "salt-two")
    assert a != b
    assert a != "GW_SYN_V2_0002"
    assert len(a) == 64 and a == worker_hash("GW_SYN_V2_0002", "salt-one")


def test_assessment_id_is_deterministic_and_worker_scoped():
    first = assessment_id(HEX, "b" * 64, "policy/v1.0.0", "model/1")
    again = assessment_id(HEX, "b" * 64, "policy/v1.0.0", "model/1")
    other_worker = assessment_id(HEX, "c" * 64, "policy/v1.0.0", "model/1")
    other_policy = assessment_id(HEX, "b" * 64, "policy/v2.0.0", "model/1")

    assert first == again
    assert first.startswith("GWA-") and len(first) == 28
    assert len({first, other_worker, other_policy}) == 3


def test_sha256_hex_length():
    assert len(sha256_hex("x")) == 64
