"""
GigWala DRUNIX Blockchain Adapter
Implements strict separation between:
1. REAL_NETWORK mode: Submits and evaluates transactions via the official
   Hyperledger Fabric Gateway SDK (`backend/drunix-gateway/gateway-cli.mjs`)
   over gRPC + TLS with X.509 MSP identities. NEVER fakes a 'committed' status
   if the peer/orderer is unreachable; records 'failed'/'pending' and raises
   DrunixNetworkError.
2. SIMULATION mode: Deterministic local chaincode-validated ledger for offline
   development and demos, explicitly labelled 'simulated' (never 'committed').
"""

import os
import json
import time
import shutil
import hashlib
import logging
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from app.core.database import (
    get_db_connection,
    execute_query,
    execute_one,
    record_audit,
    transaction,
)

logger = logging.getLogger("gigwala.drunix")

GATEWAY_DIR = Path(__file__).resolve().parents[2] / "drunix-gateway"
GATEWAY_SCRIPT = GATEWAY_DIR / "gateway-cli.mjs"

# Keep module constant for backward compatibility; helpers read live env dynamically
DRUNIX_MODE = os.environ.get("DRUNIX_MODE", "SIMULATION").strip().upper()
DRUNIX_CHANNEL = os.environ.get("DRUNIX_CHANNEL", "gigwala-channel")
DRUNIX_CHAINCODE = os.environ.get("DRUNIX_CHAINCODE", "assessment-registry")
DRUNIX_VERSION = "1.1.0"
DRUNIX_ASSESSOR_MSP = os.environ.get("DRUNIX_ASSESSOR_MSP", "Org1MSP")
DRUNIX_LENDER_MSP = os.environ.get("DRUNIX_LENDER_MSP", "Org2MSP")

ALLOWED_BANDS = {"C1_STRONG", "C2_ADEQUATE", "C3_TIGHT", "C4_STRETCHED", "C5_NOT_SERVICEABLE"}
ALLOWED_GRADES = {"E1", "E2", "E3", "E4"}
ALLOWED_ROUTING = {
    "PROCEED_TO_LENDER_UNDERWRITING",
    "MANUAL_REVIEW_RECOMMENDED",
    "MANUAL_REVIEW_REQUIRED_DATA_QUALITY",
    "INSUFFICIENT_EVIDENCE_MANUAL_REVIEW",
}


class DrunixNetworkError(RuntimeError):
    """Raised when DRUNIX_MODE=REAL_NETWORK cannot reach or commit on Fabric Gateway."""


def get_drunix_mode() -> str:
    return os.environ.get("DRUNIX_MODE", "SIMULATION").strip().upper()


def _resolve_node_bin() -> str:
    explicit = os.environ.get("DRUNIX_NODE_BIN", "").strip()
    if explicit and os.path.exists(explicit):
        return explicit
    nvm_node = r"C:\Users\Angelin Anto\AppData\Local\nvm\v22.19.0\node.exe"
    if os.path.exists(nvm_node):
        return nvm_node
    found = shutil.which("node")
    if found:
        return found
    raise DrunixNetworkError("Node.js runtime not found for Fabric Gateway client")


def _gateway_config(role: str = "assessor") -> Dict[str, Any]:
    channel = os.environ.get("DRUNIX_CHANNEL", DRUNIX_CHANNEL)
    chaincode = os.environ.get("DRUNIX_CHAINCODE", DRUNIX_CHAINCODE)
    timeout_ms = int(os.environ.get("DRUNIX_GATEWAY_TIMEOUT_MS", "15000"))

    if role == "lender":
        return {
            "channelName": channel,
            "chaincodeName": chaincode,
            "mspId": os.environ.get("DRUNIX_LENDER_MSP", DRUNIX_LENDER_MSP),
            "peerEndpoint": os.environ.get("DRUNIX_LENDER_PEER_ENDPOINT") or os.environ.get("DRUNIX_PEER_ENDPOINT", ""),
            "peerHostAlias": os.environ.get("DRUNIX_LENDER_PEER_HOST_ALIAS") or os.environ.get("DRUNIX_PEER_HOST_ALIAS", ""),
            "tlsCertPath": os.environ.get("DRUNIX_LENDER_TLS_CERT_PATH") or os.environ.get("DRUNIX_TLS_CERT_PATH", ""),
            "certDir": os.environ.get("DRUNIX_LENDER_CERT_DIR", ""),
            "keyDir": os.environ.get("DRUNIX_LENDER_KEY_DIR", ""),
            "timeoutMs": timeout_ms,
        }

    return {
        "channelName": channel,
        "chaincodeName": chaincode,
        "mspId": os.environ.get("DRUNIX_ASSESSOR_MSP", DRUNIX_ASSESSOR_MSP),
        "peerEndpoint": os.environ.get("DRUNIX_PEER_ENDPOINT", ""),
        "peerHostAlias": os.environ.get("DRUNIX_PEER_HOST_ALIAS", ""),
        "tlsCertPath": os.environ.get("DRUNIX_TLS_CERT_PATH", ""),
        "certDir": os.environ.get("DRUNIX_CERT_DIR", ""),
        "keyDir": os.environ.get("DRUNIX_KEY_DIR", ""),
        "timeoutMs": timeout_ms,
    }


def _invoke_gateway(command: str, body: Dict[str, Any], role: str = "assessor") -> Dict[str, Any]:
    """Invoke the Node @hyperledger/fabric-gateway CLI against the real DRUNIX peer."""
    if not GATEWAY_SCRIPT.exists():
        raise DrunixNetworkError(f"Fabric Gateway bridge script not found at {GATEWAY_SCRIPT}")

    cfg = _gateway_config(role)
    missing = [k for k in ("peerEndpoint", "tlsCertPath", "certDir", "keyDir") if not cfg.get(k)]
    if missing:
        raise DrunixNetworkError(
            f"DRUNIX_MODE=REAL_NETWORK missing required config for {role}: {', '.join(missing)}"
        )

    for path_key in ("tlsCertPath", "certDir", "keyDir"):
        if not os.path.exists(cfg[path_key]):
            raise DrunixNetworkError(
                f"DRUNIX Fabric identity/TLS path does not exist ({path_key}={cfg[path_key]})"
            )

    node_bin = _resolve_node_bin()
    req_payload = {**cfg, **body}

    try:
        proc = subprocess.run(
            [node_bin, str(GATEWAY_SCRIPT), command],
            input=json.dumps(req_payload),
            capture_output=True,
            text=True,
            timeout=max(5.0, cfg["timeoutMs"] / 1000.0 + 15.0),
            cwd=str(GATEWAY_DIR),
        )
    except subprocess.TimeoutExpired as exc:
        raise DrunixNetworkError(f"Fabric Gateway timed out during {command}: {exc}") from exc
    except Exception as exc:
        raise DrunixNetworkError(f"Failed to launch Fabric Gateway client: {exc}") from exc

    raw_out = (proc.stdout or "").strip()
    raw_err = (proc.stderr or "").strip()

    if proc.returncode != 0:
        err_msg = raw_err or raw_out or f"Gateway exited with code {proc.returncode}"
        try:
            err_json = json.loads(err_msg.splitlines()[-1])
            err_msg = err_json.get("error", err_msg)
        except Exception:
            pass
        raise DrunixNetworkError(f"Fabric Gateway {command} failed: {err_msg}")

    try:
        parsed = json.loads(raw_out.splitlines()[-1])
    except Exception as exc:
        raise DrunixNetworkError(f"Invalid JSON from Fabric Gateway: {raw_out[:300]}") from exc

    if not parsed.get("ok"):
        raise DrunixNetworkError(parsed.get("error", "Unknown Fabric Gateway error"))
    return parsed


def _is_hex64(s: str) -> bool:
    if not isinstance(s, str) or len(s) != 64:
        return False
    try:
        int(s, 16)
        return True
    except ValueError:
        return False


def validate_chaincode_payload(payload: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Strictly enforce Go chaincode AssessmentRegistry rules (no PII, closed key set)."""
    required_keys = [
        "assessmentId", "workerHash", "featureSetVersion", "modelVersion",
        "policyVersion", "featureDigest", "observationStart", "observationEnd",
        "requestedLoanPaise", "requestedTenureDays", "gaiThousandths",
        "affordabilityBand", "evidenceGrade", "routing", "flags",
        "reasonCodes", "createdAt",
    ]
    allowed_keys = set(required_keys) | {"capacityBandPerCapita"}

    for k in required_keys:
        if k not in payload:
            return False, f"Missing required chaincode field: {k}"

    extra = set(payload.keys()) - allowed_keys
    if extra:
        return False, f"Unknown fields disallowed on-chain: {sorted(extra)}"

    forbidden = ["worker_id", "workerId", "name", "phone", "account_number", "pan", "aadhaar", "email", "upi"]
    for f in forbidden:
        if f in payload:
            return False, f"Security Violation: PII field '{f}' detected in on-chain payload"

    if not _is_hex64(payload["workerHash"]):
        return False, "workerHash must be a 64-char SHA256 hex string"
    if not _is_hex64(payload["featureDigest"]):
        return False, "featureDigest must be a 64-char SHA256 hex string"

    if payload["affordabilityBand"] not in ALLOWED_BANDS:
        return False, f"Invalid affordabilityBand: {payload['affordabilityBand']}"
    if payload["evidenceGrade"] not in ALLOWED_GRADES:
        return False, f"Invalid evidenceGrade: {payload['evidenceGrade']}"
    if payload["routing"] not in ALLOWED_ROUTING:
        return False, f"Invalid routing: {payload['routing']}"

    return True, None


def get_latest_block_info() -> Tuple[int, str]:
    row = execute_one("SELECT block_number, local_audit_digest, block_hash FROM drunix_ledger ORDER BY block_number DESC LIMIT 1")
    if row:
        digest = row.get("local_audit_digest") or row.get("block_hash") or ("0" * 64)
        return int(row["block_number"]), str(digest)
    return 0, "0" * 64


def anchor_assessment(payload: Dict[str, Any], assessor_msp: Optional[str] = None) -> Dict[str, Any]:
    """
    Submits assessment to DRUNIX ledger.
    - In REAL_NETWORK mode: submits to Fabric Gateway (`RecordAssessment`), waits for commit status.
      If Gateway fails/is unreachable, records 'failed' status (NEVER 'committed') and raises DrunixNetworkError.
    - In SIMULATION mode: validates payload against Go rules and writes to local simulated ledger.
    """
    valid, err = validate_chaincode_payload(payload)
    if not valid:
        raise ValueError(f"DRUNIX Chaincode Validation Failed: {err}")

    mode = get_drunix_mode()
    channel = os.environ.get("DRUNIX_CHANNEL", DRUNIX_CHANNEL)
    msp = assessor_msp or os.environ.get("DRUNIX_ASSESSOR_MSP", DRUNIX_ASSESSOR_MSP)
    now = datetime.now(timezone.utc).isoformat()
    payload_json = json.dumps(payload, sort_keys=True)

    if mode == "REAL_NETWORK":
        peer_ep = os.environ.get("DRUNIX_PEER_ENDPOINT", "")
        try:
            gw_res = _invoke_gateway("submit-assessment", {"payload": payload_json}, role="assessor")
            tx_id = gw_res["txId"]
            block_num = int(gw_res.get("blockNumber") or 0)
            _, prev_audit_digest = get_latest_block_info()
            local_audit_digest = hashlib.sha256(f"{prev_audit_digest}:{tx_id}:{payload_json}".encode("utf-8")).hexdigest()
            status = "committed"

            with transaction() as conn:
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO drunix_ledger (
                        id, assessment_id, worker_hash, feature_digest, tx_id,
                        block_number, prev_block_hash, block_hash,
                        fabric_tx_id, fabric_block_number, local_audit_digest,
                        channel, assessor_msp, affordability_band, evidence_grade, routing,
                        status, network_mode, gateway_endpoint, raw_payload_json, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'REAL_NETWORK', ?, ?, ?)
                """, (
                    f"blk_real_{tx_id[:16]}",
                    payload["assessmentId"],
                    payload["workerHash"],
                    payload["featureDigest"],
                    tx_id,
                    block_num,
                    prev_audit_digest,
                    "",  # Never store a locally computed hash as the Fabric block hash
                    tx_id,
                    block_num,
                    local_audit_digest,
                    channel,
                    msp,
                    payload["affordabilityBand"],
                    payload["evidenceGrade"],
                    payload["routing"],
                    status,
                    peer_ep,
                    payload_json,
                    now,
                ))
                cur.execute("""
                    UPDATE assessments SET drunix_status = ?, drunix_tx_id = ?, drunix_block_height = ?
                    WHERE id = ?
                """, (status, tx_id, block_num, payload["assessmentId"]))

            record_audit(
                action="DRUNIX_ANCHOR_ASSESSMENT",
                entity_type="drunix_ledger",
                entity_id=tx_id,
                details={
                    "assessmentId": payload["assessmentId"],
                    "fabricTxId": tx_id,
                    "fabricBlockNumber": block_num,
                    "localAuditDigest": local_audit_digest,
                    "mode": "REAL_NETWORK",
                    "status": status,
                },
            )
            return {
                "status": "committed",
                "is_simulation": False,
                "network_mode": "REAL_NETWORK",
                "txId": tx_id,
                "fabricTxId": tx_id,
                "blockNumber": block_num,
                "fabricBlockNumber": block_num,
                "blockHash": None,
                "localAuditDigest": local_audit_digest,
                "channel": channel,
                "assessorMsp": msp,
                "gatewayEndpoint": peer_ep,
                "anchoredAt": now,
            }
        except Exception as exc:
            err_tx = "failed_" + hashlib.sha256(f"{payload['assessmentId']}:{time.time()}".encode()).hexdigest()[:24]
            prev_num, prev_hash = get_latest_block_info()
            try:
                with transaction() as conn:
                    cur = conn.cursor()
                    cur.execute("""
                        INSERT INTO drunix_ledger (
                            id, assessment_id, worker_hash, feature_digest, tx_id,
                            block_number, prev_block_hash, block_hash, channel,
                            assessor_msp, affordability_band, evidence_grade, routing,
                            status, network_mode, gateway_endpoint, error_message, raw_payload_json, timestamp
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'failed', 'REAL_NETWORK', ?, ?, ?, ?)
                    """, (
                        f"blk_fail_{int(time.time() * 1000)}",
                        payload["assessmentId"],
                        payload["workerHash"],
                        payload["featureDigest"],
                        err_tx,
                        prev_num,
                        prev_hash,
                        prev_hash,
                        channel,
                        msp,
                        payload["affordabilityBand"],
                        payload["evidenceGrade"],
                        payload["routing"],
                        peer_ep,
                        str(exc),
                        payload_json,
                        now,
                    ))
                    cur.execute(
                        "UPDATE assessments SET drunix_status = 'failed' WHERE id = ?",
                        (payload["assessmentId"],),
                    )
            except Exception as db_exc:
                logger.error("Could not persist failed DRUNIX attempt: %s", db_exc)

            record_audit(
                action="DRUNIX_ANCHOR_FAILED",
                entity_type="drunix_ledger",
                entity_id=payload["assessmentId"],
                details={"error": str(exc), "mode": "REAL_NETWORK"},
            )
            raise DrunixNetworkError(str(exc)) from exc

    # SIMULATION mode (explicitly marked simulated, never 'committed' or real Fabric block)
    prev_block_num, prev_audit_hash = get_latest_block_info()
    new_block_num = prev_block_num + 1
    tx_input = f"{payload['assessmentId']}:{payload['featureDigest']}:{new_block_num}:{time.time()}"
    tx_id = "sim_tx_0x" + hashlib.sha256(tx_input.encode("utf-8")).hexdigest()[:48]
    block_content = f"{prev_audit_hash}:{tx_id}:{payload_json}"
    local_audit_digest = hashlib.sha256(block_content.encode("utf-8")).hexdigest()
    status = "simulated"

    with transaction() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO drunix_ledger (
                id, assessment_id, worker_hash, feature_digest, tx_id,
                block_number, prev_block_hash, block_hash,
                fabric_tx_id, fabric_block_number, local_audit_digest,
                channel, assessor_msp, affordability_band, evidence_grade, routing,
                status, network_mode, raw_payload_json, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, 'SIMULATION', ?, ?)
        """, (
            f"blk_sim_{new_block_num}_{int(time.time() * 1000)}",
            payload["assessmentId"],
            payload["workerHash"],
            payload["featureDigest"],
            tx_id,
            new_block_num,
            prev_audit_hash,
            "",  # Not a real Fabric block hash
            local_audit_digest,
            channel,
            msp,
            payload["affordabilityBand"],
            payload["evidenceGrade"],
            payload["routing"],
            status,
            payload_json,
            now,
        ))
        cur.execute("""
            UPDATE assessments SET drunix_status = ?, drunix_tx_id = ?, drunix_block_height = ?
            WHERE id = ?
        """, (status, tx_id, new_block_num, payload["assessmentId"]))

    record_audit(
        action="DRUNIX_ANCHOR_ASSESSMENT",
        entity_type="drunix_ledger",
        entity_id=tx_id,
        details={"assessmentId": payload["assessmentId"], "simSequence": new_block_num, "localAuditDigest": local_audit_digest, "mode": "SIMULATION", "status": status},
    )

    return {
        "status": "simulated",
        "is_simulation": True,
        "network_mode": "SIMULATION",
        "txId": tx_id,
        "fabricTxId": None,
        "blockNumber": new_block_num,
        "fabricBlockNumber": None,
        "blockHash": None,
        "localAuditDigest": local_audit_digest,
        "channel": channel,
        "assessorMsp": msp,
        "anchoredAt": now,
    }


def anchor_private_evidence(
    assessment_id: str,
    worker_hash: str,
    evidence_metadata: Dict[str, Any],
    vault_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Submits private verification metadata to Hyperledger Fabric Private Data Collections
    (`AssessmentEvidencePrivate` for Org1MSP, `WorkerConsentVault` for Org1MSP+Org2MSP)
    via transient data (distinct from off-chain KeyDB TTL storage).
    """
    mode = get_drunix_mode()
    payload_bytes = json.dumps(evidence_metadata, sort_keys=True).encode("utf-8")
    pdc_hash = hashlib.sha256(payload_bytes).hexdigest()

    if mode == "REAL_NETWORK":
        gw_res = _invoke_gateway(
            "submit-private-evidence",
            {
                "assessmentId": assessment_id,
                "evidenceMetadata": evidence_metadata,
                "identityVault": vault_metadata,
            },
            role="assessor",
        )
        with transaction() as conn:
            conn.execute(
                "UPDATE drunix_ledger SET pdc_evidence_hash = ? WHERE assessment_id = ?",
                (gw_res.get("pdcHash") or pdc_hash, assessment_id),
            )
        record_audit(
            action="DRUNIX_PDC_EVIDENCE_STORED",
            entity_type="drunix_pdc",
            entity_id=assessment_id,
            details={"collection": "AssessmentEvidencePrivate", "pdcHash": gw_res.get("pdcHash"), "txId": gw_res.get("txId"), "mode": "REAL_NETWORK"},
        )
        return {
            "status": "committed",
            "is_simulation": False,
            "collection": "AssessmentEvidencePrivate",
            "pdcHash": gw_res.get("pdcHash") or pdc_hash,
            "fabricTxId": gw_res.get("txId"),
            "fabricBlockNumber": gw_res.get("blockNumber"),
        }

    with transaction() as conn:
        conn.execute(
            "UPDATE drunix_ledger SET pdc_evidence_hash = ? WHERE assessment_id = ?",
            (pdc_hash, assessment_id),
        )
    return {
        "status": "simulated",
        "is_simulation": True,
        "collection": "AssessmentEvidencePrivate (simulated)",
        "pdcHash": pdc_hash,
    }


def anchor_decision_reference(assessment_id: str, decision_ref: str, lender_msp: Optional[str] = None) -> Dict[str, Any]:
    """
    Anchors lender's decision reference.
    Enforces MSP separation of duties (Go contract rejects same MSP as assessor).
    """
    now = datetime.now(timezone.utc).isoformat()
    msp = lender_msp or os.environ.get("DRUNIX_LENDER_MSP", DRUNIX_LENDER_MSP)
    mode = get_drunix_mode()

    row = execute_one("SELECT * FROM drunix_ledger WHERE assessment_id = ? ORDER BY block_number DESC LIMIT 1", (assessment_id,))
    if not row:
        raise ValueError(f"No DRUNIX ledger record found for assessment {assessment_id}")
    if msp == row.get("assessor_msp"):
        raise ValueError(f"MSP separation of duties violation: {msp} cannot decide on its own assessment")

    if mode == "REAL_NETWORK":
        gw_res = _invoke_gateway(
            "submit-decision",
            {"assessmentId": assessment_id, "decisionRef": decision_ref, "decidedAt": now},
            role="lender",
        )
        with transaction() as conn:
            conn.execute(
                "UPDATE drunix_ledger SET decision_ref = ?, decided_by_msp = ?, decided_at = ? WHERE assessment_id = ?",
                (decision_ref, msp, now, assessment_id),
            )
        record_audit(
            action="DRUNIX_ANCHOR_DECISION",
            entity_type="drunix_ledger",
            entity_id=assessment_id,
            details={"decisionRef": decision_ref, "decidedByMsp": msp, "mode": "REAL_NETWORK", "txId": gw_res.get("txId")},
        )
        return {
            "assessmentId": assessment_id,
            "decisionRef": decision_ref,
            "decidedByMsp": msp,
            "decidedAt": now,
            "txId": gw_res.get("txId"),
            "committed": True,
            "is_simulation": False,
            "updated": True,
        }

    with transaction() as conn:
        conn.execute(
            "UPDATE drunix_ledger SET decision_ref = ?, decided_by_msp = ?, decided_at = ? WHERE assessment_id = ?",
            (decision_ref, msp, now, assessment_id),
        )

    record_audit(
        action="DRUNIX_ANCHOR_DECISION",
        entity_type="drunix_ledger",
        entity_id=assessment_id,
        details={"decisionRef": decision_ref, "decidedByMsp": msp, "mode": "SIMULATION"},
    )
    return {
        "assessmentId": assessment_id,
        "decisionRef": decision_ref,
        "decidedByMsp": msp,
        "decidedAt": now,
        "committed": False,
        "is_simulation": True,
        "updated": True,
    }


def evaluate_assessment_on_chain(assessment_id: str) -> Dict[str, Any]:
    """Queries live chaincode in REAL_NETWORK mode or local simulation table in SIMULATION mode."""
    if get_drunix_mode() == "REAL_NETWORK":
        res = _invoke_gateway("read-assessment", {"assessmentId": assessment_id}, role="assessor")
        return {"source": "REAL_NETWORK", "record": res["record"]}
    row = execute_one("SELECT * FROM drunix_ledger WHERE assessment_id = ? ORDER BY block_number DESC LIMIT 1", (assessment_id,))
    if not row:
        raise ValueError(f"Assessment {assessment_id} not found on local simulation ledger")
    return {"source": "SIMULATION", "record": row.get("raw_payload_json")}


def verify_feature_digest_on_chain(assessment_id: str, current_digest: str) -> Dict[str, Any]:
    """Verifies off-chain feature digest against on-chain (or simulated) anchor."""
    mode = get_drunix_mode()
    if mode == "REAL_NETWORK":
        try:
            res = _invoke_gateway("read-assessment", {"assessmentId": assessment_id}, role="assessor")
            rec = res["record"]
            anchored_digest = rec["featureDigest"]
            matches = (anchored_digest == current_digest)
            local_row = execute_one("SELECT block_number, fabric_block_number, fabric_tx_id, local_audit_digest, channel, timestamp FROM drunix_ledger WHERE assessment_id = ?", (assessment_id,))
            return {
                "verified": matches,
                "tampered": not matches,
                "source": "REAL_NETWORK",
                "is_simulation": False,
                "status": "committed",
                "assessmentId": assessment_id,
                "anchoredDigest": anchored_digest,
                "stored_digest": anchored_digest,
                "computed_digest": current_digest,
                "submittedDigest": current_digest,
                "txId": rec.get("txId"),
                "fabricTxId": rec.get("txId"),
                "blockNumber": local_row.get("fabric_block_number") if local_row else None,
                "fabricBlockNumber": local_row.get("fabric_block_number") if local_row else None,
                "localAuditDigest": local_row.get("local_audit_digest") if local_row else None,
                "channel": os.environ.get("DRUNIX_CHANNEL", DRUNIX_CHANNEL),
                "timestamp": rec.get("createdAt"),
            }
        except Exception as exc:
            return {
                "verified": False,
                "tampered": False,
                "source": "REAL_NETWORK",
                "is_simulation": False,
                "status": "failed",
                "error": str(exc),
                "reason": f"Real DRUNIX network query failed: {exc}",
            }

    row = execute_one("SELECT * FROM drunix_ledger WHERE assessment_id = ? ORDER BY block_number DESC LIMIT 1", (assessment_id,))
    if not row:
        return {
            "verified": False,
            "tampered": False,
            "source": "SIMULATION",
            "is_simulation": True,
            "reason": "Assessment not anchored on local simulation ledger",
        }

    anchored_digest = row["feature_digest"]
    matches = (anchored_digest == current_digest)
    return {
        "verified": matches,
        "tampered": not matches,
        "source": "SIMULATION",
        "is_simulation": True,
        "assessmentId": assessment_id,
        "anchoredDigest": anchored_digest,
        "stored_digest": anchored_digest,
        "computed_digest": current_digest,
        "submittedDigest": current_digest,
        "blockNumber": row["block_number"],
        "fabricBlockNumber": row.get("fabric_block_number"),
        "localAuditDigest": row.get("local_audit_digest") or row.get("block_hash"),
        "txId": row["tx_id"],
        "fabricTxId": row.get("fabric_tx_id"),
        "status": row["status"],
        "channel": row["channel"],
        "timestamp": row["timestamp"],
    }


def get_ledger_blocks(limit: int = 50) -> List[Dict[str, Any]]:
    return execute_query("SELECT * FROM drunix_ledger ORDER BY block_number DESC LIMIT ?", (limit,))


def check_drunix_health() -> Dict[str, Any]:
    """Reports authentic DRUNIX connectivity status without faking peers."""
    mode = get_drunix_mode()
    channel = os.environ.get("DRUNIX_CHANNEL", DRUNIX_CHANNEL)
    chaincode = os.environ.get("DRUNIX_CHAINCODE", DRUNIX_CHAINCODE)

    if mode == "SIMULATION":
        return {
            "mode": "SIMULATION",
            "is_simulation": True,
            "connected": False,
            "channel": channel,
            "chaincode": chaincode,
            "peer_endpoint": None,
            "note": "Running in local simulation mode. Configure DRUNIX_MODE=REAL_NETWORK and Fabric Gateway certs for live peer connectivity.",
        }

    cfg = _gateway_config("assessor")
    try:
        res = _invoke_gateway("version", {}, role="assessor")
        return {
            "mode": "REAL_NETWORK",
            "is_simulation": False,
            "connected": True,
            "channel": channel,
            "chaincode": chaincode,
            "contract_version": res.get("contractVersion"),
            "peer_endpoint": cfg.get("peerEndpoint"),
            "msp_id": cfg.get("mspId"),
        }
    except Exception as exc:
        return {
            "mode": "REAL_NETWORK",
            "is_simulation": False,
            "connected": False,
            "channel": channel,
            "chaincode": chaincode,
            "peer_endpoint": cfg.get("peerEndpoint") or None,
            "error": str(exc),
        }
