# GigWala — DRUNIX Credit Assessment & Repayment Platform

**GigWala** helps platform gig workers establish verifiable financial credibility and helps participating banks/NBFCs underwrite micro-credit using cross-reconciled earnings evidence, a deterministic 63-feature assessment engine, and **DRUNIX (Hyperledger Fabric)** tamper-evident anchoring.

> **Platform Scope Notice:** GigWala is a credit-assessment and repayment-tracking platform. It is **NOT** a bank, NBFC, lender, UPI PSP, or payment processor. All lending decisions are made exclusively by authorized lenders. Uploaded document verification is strictly distinguished from direct bank/UPI API integrations.

---

## Architecture Overview

```text
gigwala/
├── backend/
│   ├── app/
│   │   ├── core/
│   │   │   ├── config.py          Env validation, strict production security guards
│   │   │   ├── database.py        YugabyteDB (psycopg2 pool) + SQLite (dev-only) & migrations
│   │   │   ├── keydb.py           KeyDB TTL transient store & rate limiting (or memory in dev)
│   │   │   └── security.py        PBKDF2-HMAC-SHA256 + JWT (live DB role parity enforced)
│   │   ├── drunix/
│   │   │   └── adapter.py         Fabric Gateway (REAL_NETWORK) vs local SIMULATION + PDC
│   │   ├── services/
│   │   │   ├── document_service.py    Bank + payout parsing, reference/date matching, dup/conflict checks
│   │   │   ├── assessment_service.py  63-feature engine integration + ReportLab PDFs + PDC
│   │   │   └── loan_service.py        Lender-authorized underwriting, schedules & revisions
│   │   └── server.py              Tornado REST API (RBAC, IDOR checks, CORS allowlist, audit log)
│   ├── chaincode/                 Go smart contract (AssessmentRegistry + Fabric PDC)
│   ├── drunix-gateway/            Node.js @hyperledger/fabric-gateway gRPC+TLS bridge
│   ├── engine/                    Preserved 63-feature assessment engine & statement parsers
│   ├── migrations/                Versioned SQL migrations (YugabyteDB & SQLite compatible)
│   ├── scripts/
│   │   ├── migrate_sqlite_to_yugabyte.py  Verified ACID migration utility
│   │   └── provision_user.py              Interactive CLI provisioning for admin/lender accounts
│   ├── seed_demo.py               Synthetic 5-persona local demo seeder (dev/test only)
│   └── tests/                     API, security, reconciliation, DB/KeyDB/DRUNIX & real-infra tests
├── deploy/
│   ├── docker-compose.infra.yml   YugabyteDB + KeyDB + Backend containers
│   └── drunix/                    DRUNIX network compose, configtx, cryptogen, PDC & deploy script
├── docs/
│   ├── DATA_ARCHITECTURE.md       KeyDB vs YugabyteDB vs Fabric PDC vs Public Ledger boundaries
│   └── DEPLOYMENT.md              Local dev & production deployment guide
└── frontend/                      React 19 + Vite 7 + Tailwind v4 SPA + Node tests
```

---

## Quick Start (Local Development Mode)

Local dev mode uses `DB_BACKEND=sqlite`, `KEYDB_MODE=memory`, and `DRUNIX_MODE=SIMULATION`.

### 1. Backend Setup
```bash
cd backend
python -m venv .venv
# Activate venv, then install dependencies:
pip install -r requirements.txt

# Run SQL migrations and (optional) seed synthetic demo personas
python app/core/database.py
python seed_demo.py

# Start API server on http://localhost:8000
python app/server.py
```

### 2. Frontend Setup
Requires **Node.js 22+**:
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### Demo Credentials (After `seed_demo.py`)
| Role | Email | Password | Scenario |
|---|---|---|---|
| Worker A | `selvi@gigwala.demo` | `Worker123!` | Reconciled bank + payout slips, active loan |
| Worker B | `karthik@gigwala.demo` | `Worker123!` | Bank-only evidence (`E4`, manual review) |
| Worker C | `rajesh@gigwala.demo` | `Worker123!` | Overdue instalment + pending revision |
| Lender | `citi.lender@gigwala.demo` | `Lender123!` | Assigned Citi underwriter |
| Admin | `admin@gigwala.demo` | `Admin123!` | Platform analytics, DRUNIX Explorer, audit trail |

---

## Configuration, Database & DRUNIX Modes

Copy `.env.example` to `.env` (never commit `.env` or real keys):

- **Database (`DB_BACKEND`)**:
  - `yugabyte` (required when `APP_ENV=production`): Connects to YugabyteDB YSQL via `psycopg2` connection pool; fails closed (`DatabaseUnavailableError`) if unreachable.
  - `sqlite` (dev/test only): Local WAL database. Use `python scripts/migrate_sqlite_to_yugabyte.py` to migrate records with row-count and checksum verification.
- **Transient & Private Off-Chain Data (`KEYDB_MODE`)**:
  - `keydb` (required in production): Connects to KeyDB with password/TLS and mandatory TTLs (`KEYDB_TRANSIENT_TTL_SECONDS`, `KEYDB_CACHE_TTL_SECONDS`). Fails closed if unreachable.
  - `memory` (dev/test only): In-process TTL store.
- **DRUNIX Mode (`DRUNIX_MODE`)**:
  - `REAL_NETWORK` (required in production): Connects via `backend/drunix-gateway/` (`@hyperledger/fabric-gateway`) to peers/orderer over TLS using X.509 MSP identities. Records real `fabric_tx_id` and `fabric_block_number` from `commit.getStatus()`, submits sensitive verification metadata via Fabric Private Data Collections (`collections_config.json`), and records `failed` (never `committed`) if the peer is unreachable.
  - `SIMULATION` (dev/test only): Runs deterministic local payload validation and simulated ledger entries clearly labelled `simulated`.

See [deploy/drunix/README.md](deploy/drunix/README.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for bringing up the real DRUNIX network, YugabyteDB, KeyDB, and deploying `assessment_registry.go`.

---

## Security Requirements

- **Role Assignment**: Public `/api/auth/register` creates `worker` accounts only (`403` for `admin`/`lender`). Privileged accounts must be created via `python scripts/provision_user.py` (uses interactive `getpass` prompt) or admin API (`ADMIN_PROVISION_TOKEN` required for HTTP `admin` creation).
- **Live JWT Role Enforcement**: `require_auth()` verifies the JWT role against the live `users` table on every request so demoted/modified users cannot retain stale permissions.
- **Explicit DPDP Consent**: Default consent is `false` at registration; document processing, assessment execution, and loan submission require active consent (`consent_records` audit history + withdrawal supported).
- **IDOR & Lender Scoping**: Workers access only their own data/PDFs; lenders access only assigned applications/loans; admins cannot view raw worker financials or approve loans.
- **Secrets & Salt**: `APP_ENV=production` refuses startup without strong `GIGWALA_SECRET_KEY` (>= 32 chars) and `GIGWALA_DATA_SALT` (>= 16 chars). No `.salt` file is committed to Git; see [docs/DATA_ARCHITECTURE.md](docs/DATA_ARCHITECTURE.md) for salt rotation implications.
- **CORS & Rate Limiting**: Strict `CORS_ALLOWED_ORIGINS` allowlist and sliding/fixed-window rate limiting on auth, upload, and assessment endpoints.

---

## Assessment Engine & Financial Verification

- **4 Scorecard Pillars (0–100 GAI)**: Earnings Capacity (30%), Income Regularity (25%), Stability / Concentration (15%), Commitment Capacity (30%), plus C1–C5 affordability bands and E1–E4 evidence grades.
- **Cross-Document Reconciliation**: Bank statements validate `opening + credits - debits == closing`; platform payout slips are matched against bank credits by bank reference/UTR (primary) or unique date ±3d + amount ±₹1 (supporting), detecting duplicates, conflicts, and unmatched claims.
- **Important Notice**: GigWala does not claim direct live bank/UPI provider verification without an integrated licensed AA/PSP adapter. The GAI ML model uses synthetic benchmarks and has not been validated against real-world loan outcomes.

---

## Testing

```bash
# 1. Backend unit, security, reconciliation & failure-mode tests
cd backend
pytest tests/ -v

# 2. Real infrastructure tests (requires live YugabyteDB, KeyDB, DRUNIX Fabric Gateway)
RUN_REAL_INFRA_TESTS=1 TEST_REAL_YUGABYTE=1 TEST_REAL_KEYDB=1 TEST_REAL_DRUNIX=1 pytest tests/test_real_infra.py -v

# 3. Assessment engine tests
cd engine
pytest tests/ -q

# 4. Go chaincode unit tests (requires Go 1.21+)
cd ../chaincode
go test -v ./...

# 5. Frontend tests & production build (requires Node.js 22+)
cd ../../frontend
npm test
npm run build
```
