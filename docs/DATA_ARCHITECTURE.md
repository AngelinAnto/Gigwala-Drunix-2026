# GigWala Data Architecture & Privacy Boundaries

This document defines the exact placement of data across **KeyDB**, **YugabyteDB**, and the **DRUNIX Ledger** (Hyperledger Fabric) in compliance with India's Digital Personal Data Protection (DPDP) Act, 2023.

---

## 1. KeyDB (Transient & Private Temporary Storage — TTL-Expiring)

KeyDB is used exclusively for short-lived, sensitive, or volatile data with mandatory expiration (TTL):

| Key Pattern | Default TTL | Contents | Purpose |
|---|---:|---|---|
| `gw:transient:doc_extract:<doc_id>` | `900s` (15m) | Parsed & redacted statement transactions (`transaction_id`, `date`, `amount_inr`, `reference`, `account_token`) | Temporary matching buffer during cross-reconciliation; auto-purged |
| `gw:transient:recon:<worker_id>:<recon_id>` | `900s` (15m) | Detailed matched/unmatched/duplicate/conflict line items | Short-lived verification inspection without permanent raw transaction retention |
| `gw:cache:assessment:<assessment_id>` | `300s` (5m) | Non-PII summary (`gai`, `capacity_band`, `evidence_grade`, `feature_digest`) | Fast read cache |
| `gw:ratelimit:<scope>:<client>` | `60s` (1m) | Sliding/fixed request counters | API brute-force & upload flood protection |

- Raw account numbers, IFSC codes, phone numbers, UPI IDs, and card numbers are redacted before entering transient buffers.
- In production (`APP_ENV=production`), `KEYDB_MODE=keydb` is enforced with password authentication (`--requirepass`) and optional TLS (`KEYDB_TLS=true`). No silent fallback to memory is allowed.

---

## 2. YugabyteDB (Durable Operational Application State)

YugabyteDB (`DB_BACKEND=yugabyte` over YSQL port `5433`) stores persistent platform state with ACID transactions and indexed queries:

- **`users`**: Authentication identities (`id`, `email`, PBKDF2 `password_hash`, `role`, `is_active`).
- **`worker_profiles` & `lender_profiles`**: Profile metadata, current DPDP consent status (`consent_given`, `consent_timestamp`, `consent_version`).
- **`consent_records`**: Immutable history of every consent grant and withdrawal (`consent_version`, `consent_scope`, `ip_address`, `recorded_at`).
- **`uploaded_documents` & `document_reconciliations`**: File metadata, mathematical balance check outputs (`opening_balance`, `closing_balance`, `reconciliation_gap`), cross-reconciliation counts (`matched_count`, `duplicate_count`, `unmatched_count`, `conflicting_count`), provenance, and KeyDB transient pointer.
- **`assessments`**: 4-pillar scores, GAI, C1–C5 capacity bands, E1–E4 evidence grades, routing, reason codes, canonical feature digest, PDF report paths, and DRUNIX transaction metadata.
- **`loan_applications`, `loans`, `repayment_schedules`, `repayment_instalments`, `schedule_revision_proposals`**: Underwriting workflow, lender-defined terms, lender-attested external payment confirmations, overdue flags, and revision history.
- **`drunix_ledger`**: Local mirror of submitted/committed/failed DRUNIX anchor references and error diagnostics.
- **`audit_logs` & `notifications`**: Sanitized non-PII event log (sensitive keys stripped) and user notifications.

SQLite (`DB_BACKEND=sqlite`) is supported **only** for local development/testing and is blocked when `APP_ENV=production`.

---

## 3. DRUNIX Shared Ledger (`backend/chaincode/assessment_registry.go`)

Only pseudonymous cryptographic proofs and risk codes are submitted to the Hyperledger Fabric channel (`gigwala-channel`, chaincode `assessment-registry`):

- **Stored on-chain**: `assessmentId`, salted `workerHash` (64-char hex), `featureDigest` (SHA-256 of canonical 63-feature vector), `featureSetVersion`, `modelVersion`, `policyVersion`, `observationStart`, `observationEnd`, `requestedLoanPaise`, `requestedTenureDays`, `gaiThousandths`, `affordabilityBand`, `capacityBandPerCapita`, `evidenceGrade`, `routing`, `flags`, `reasonCodes`, `assessorMsp`, `txId`, and later `decisionRef` / `decidedByMsp` (anchored by the Lender MSP under separation of duties).
- **Never stored on-chain**: Raw bank statements, raw payout slips, account numbers, names, phone numbers, email addresses, UPI handles, Aadhaar/PAN, or raw 63-feature values (`AssessmentInput` enforces `DisallowUnknownFields()` and Python `validate_chaincode_payload` explicitly rejects PII keys).
