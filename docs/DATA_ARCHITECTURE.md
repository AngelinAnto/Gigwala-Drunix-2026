# GigWala Data Architecture, Privacy Boundaries & Salt Management

This document defines data placement across **Application KeyDB**, **YugabyteDB**, **DRUNIX Fabric Private Data Collections (PDC)**, and the **DRUNIX Shared Ledger** under India's Digital Personal Data Protection (DPDP) Act, 2023.

---

## 1. KeyDB vs Hyperledger Fabric Private Data Collections

These two mechanisms serve **different layers** and must not be conflated:

| Layer | Mechanism | Who Accesses | Purpose & Lifecycle |
|---|---|---|---|
| **Off-chain Application Cache / Buffer** | **KeyDB** (`backend/app/core/keydb.py`) | GigWala Backend API only | Short-lived parsed statement transactions (`gw:transient:doc_extract:*`, TTL `900s`), reconciliation working details (`gw:transient:recon:*`, TTL `900s`), non-PII assessment cache (`gw:cache:*`, TTL `300s`), and API rate-limit counters (`gw:ratelimit:*`, TTL `60s`). Auto-purged on TTL expiry. |
| **On-network Peer Private State** | **Fabric Private Data Collections** (`deploy/drunix/collections_config.json`, `backend/chaincode/assessment_registry.go`) | Endorsing/Authorized Org Peers only (never sent to Orderer or public ledger) | Peer-to-peer private endorsement state submitted via Fabric `TransientMap`:<br>• **`AssessmentEvidencePrivate`** (`OR('Org1MSP.member')`, `blockToLive: 100`): Assessor-only verification provenance & reconciliation share (`RecordPrivateAssessmentEvidence` / `ReadPrivateAssessmentEvidence`).<br>• **`WorkerConsentVault`** (`OR('Org1MSP.member', 'Org2MSP.member')`, `blockToLive: 0`): Shared consent & masked label record (`ReadMaskedWorkerVault`), backed by on-chain private data hash (`GetPrivateDataHash`). |

*(Note: Internally, DRUNIX peers also use peer-level KeyDB instances as their transient/private-data store, configured separately in `deploy/drunix/test-network/`.)*

---

## 2. YugabyteDB (Durable Operational Application State)

YugabyteDB (`DB_BACKEND=yugabyte`, YSQL port `5433`) stores persistent relational state with ACID transactions and indexed lookups:
- `users`, `worker_profiles`, `lender_profiles`
- `consent_records` (append-only DPDP consent grants & withdrawals with version, scope, IP, timestamp)
- `uploaded_documents` & `document_reconciliations` (balance reconciliation invariants, cross-match counts, duplicate/conflict flags, provenance)
- `assessments` (4 pillars, GAI, C1–C5 bands, E1–E4 grades, routing, reason codes, canonical digest, PDF paths)
- `loan_applications`, `loans`, `repayment_schedules`, `repayment_instalments`, `schedule_revision_proposals`
- `drunix_ledger` (local tracking of `fabric_tx_id`, `fabric_block_number`, `local_audit_digest`, `pdc_evidence_hash`, and real-network failure messages)
- `audit_logs` (sensitive keys stripped) & `notifications`

SQLite (`DB_BACKEND=sqlite`) is allowed **only** in local development/test mode and is blocked when `APP_ENV=production`.

---

## 3. DRUNIX Public Shared Ledger (`assessment_registry.go`)

Only pseudonymous hashes, versions, coarse bands, and reason codes live on the shared channel (`gigwala-channel`):
- `assessmentId`, salted `workerHash` (64-hex SHA-256), `featureDigest` (64-hex SHA-256), version identifiers, `requestedLoanPaise`, `requestedTenureDays`, `gaiThousandths`, `affordabilityBand`, `capacityBandPerCapita`, `evidenceGrade`, `routing`, `flags`, `reasonCodes`, `assessorMsp`, `txId`, and later lender `decisionRef` / `decidedByMsp` (under MSP separation of duties).
- Raw bank statements, payout slips, account numbers, names, phone numbers, email addresses, and raw 63-feature vectors are rejected by `DisallowUnknownFields()` and `validate_chaincode_payload()`.

---

## 4. Pseudonymisation Salt (`GIGWALA_DATA_SALT`) & Rotation Implications

- `GIGWALA_DATA_SALT` must be injected securely via environment variables / secret manager in production (no `.salt` file is committed to Git).
- `workerHash = SHA-256(salt || worker_id)` deterministically links a worker's assessments on-chain (`QueryByWorkerHash`) without revealing identity.
- **Rotation Implications**: Changing `GIGWALA_DATA_SALT` causes newly computed `workerHash` values for existing workers to differ from historical on-chain anchors, splitting `QueryByWorkerHash` history across old and new hashes. Production salt rotation should therefore only be performed during planned key-versioned migrations (or with a salted lookup/version mapping stored off-chain in YugabyteDB).
