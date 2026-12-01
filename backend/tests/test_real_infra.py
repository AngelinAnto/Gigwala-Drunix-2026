"""
Real-Infrastructure Integration Tests (YugabyteDB, KeyDB, DRUNIX Fabric Gateway)
Skipped automatically unless RUN_REAL_INFRA_TESTS=1 with running services configured.
Never substitutes mocks for real integration checks.
"""

import os
import sys
from pathlib import Path
from datetime import datetime, timezone
import pytest

backend_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_dir))

pytestmark = pytest.mark.real_infra


def _require_env(flag: str):
    if os.environ.get("RUN_REAL_INFRA_TESTS") != "1":
        pytest.skip("RUN_REAL_INFRA_TESTS=1 not set; skipping live infrastructure tests")
    if flag and os.environ.get(flag) != "1":
        pytest.skip(f"{flag}=1 not set")


def test_real_yugabytedb_connectivity_and_migrations():
    _require_env("TEST_REAL_YUGABYTE")
    os.environ["DB_BACKEND"] = "yugabyte"
    from app.core.database import reset_yb_pool, run_migrations, check_db_health
    reset_yb_pool()
    run_migrations()
    health = check_db_health()
    assert health["healthy"] is True
    assert health["backend"] == "yugabyte"


def test_real_keydb_roundtrip_and_ttl():
    _require_env("TEST_REAL_KEYDB")
    os.environ["KEYDB_MODE"] = "keydb"
    from app.core.keydb import reset_keydb_client, set_transient_json, get_transient_json, get_ttl, check_keydb_health
    reset_keydb_client()
    health = check_keydb_health()
    assert health["healthy"] is True
    assert health["is_real_keydb"] is True

    key = "gw:realtest:probe"
    set_transient_json(key, {"ok": True}, ttl_seconds=15)
    assert get_transient_json(key) == {"ok": True}
    assert 0 < get_ttl(key) <= 15


def test_real_drunix_fabric_gateway_submit_and_verify():
    _require_env("TEST_REAL_DRUNIX")
    os.environ["DRUNIX_MODE"] = "REAL_NETWORK"
    from app.drunix.adapter import check_drunix_health, anchor_assessment, verify_feature_digest_on_chain

    health = check_drunix_health()
    assert health["connected"] is True

    aid = f"GWA-LIVE-{int(datetime.now().timestamp())}"
    digest = "e" * 64
    res = anchor_assessment({
        "assessmentId": aid,
        "workerHash": "f" * 64,
        "featureSetVersion": "layerB/v2.1",
        "modelVersion": "gigwala-gai/1.0.0",
        "policyVersion": "policy/v1.1.0",
        "featureDigest": digest,
        "observationStart": "2026-08-01",
        "observationEnd": "2026-11-01",
        "requestedLoanPaise": "1500000",
        "requestedTenureDays": 84,
        "gaiThousandths": 80000,
        "affordabilityBand": "C2_ADEQUATE",
        "capacityBandPerCapita": "C1_STRONG",
        "evidenceGrade": "E1",
        "routing": "PROCEED_TO_LENDER_UNDERWRITING",
        "flags": ["COMPLETE"],
        "reasonCodes": ["OK"],
        "createdAt": datetime.now(timezone.utc).isoformat(),
    })
    assert res["status"] == "committed"
    assert res["is_simulation"] is False

    verif = verify_feature_digest_on_chain(aid, digest)
    assert verif["verified"] is True
    assert verif["source"] == "REAL_NETWORK"
