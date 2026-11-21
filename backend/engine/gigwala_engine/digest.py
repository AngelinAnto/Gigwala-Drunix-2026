"""Canonical serialisation and hashing.

The digest is what the ledger anchors. Two runs on the same features must
produce the same bytes, or the lender cannot verify anything later.
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from typing import Any, Mapping

_QUANTUM = Decimal("0.000001")


def _canonical_number(value: float) -> str | float | int:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    # repr() is the shortest round-trippable form; quantise so that
    # 0.1+0.2 and 0.3 hash identically after rounding at the boundary.
    return format(Decimal(repr(float(value))).quantize(_QUANTUM), "f")


def normalise(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {str(k): normalise(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [normalise(v) for v in obj]
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (int, float)):
        return _canonical_number(obj) if isinstance(obj, float) else obj
    return obj


def canonical_json(obj: Any) -> str:
    """Stable JSON: sorted keys, no whitespace, fixed-precision floats."""
    return json.dumps(normalise(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def feature_digest(features: Mapping[str, Any], featureset_version: str) -> str:
    return sha256_hex(
        canonical_json({"featureset_version": featureset_version, "features": dict(features)})
    )


def worker_hash(worker_id: str, salt: str) -> str:
    """Salted hash. The salt lives off-chain so the hash resists a dictionary
    attack against a guessable identifier."""
    if not salt:
        raise ValueError("salt is required: an unsalted worker hash is reversible")
    return sha256_hex(f"{salt}|{worker_id}")


def assessment_id(
    feature_dgst: str, worker_hash_hex: str, policy_version: str, model_version: str
) -> str:
    """Deterministic per (worker, evidence, versions): re-running the same
    assessment yields the same id, so a retried write on the ledger is an
    idempotent no-op rather than a duplicate. The worker hash is part of the
    input so two workers with identical feature vectors cannot collide."""
    return "GWA-" + sha256_hex(canonical_json({
        "feature_digest": feature_dgst,
        "worker_hash": worker_hash_hex,
        "policy_version": policy_version,
        "model_version": model_version,
    }))[:24].upper()
