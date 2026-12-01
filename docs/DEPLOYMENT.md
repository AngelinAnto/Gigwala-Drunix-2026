# GigWala Deployment & Infrastructure Guide

## 1. Local Development Mode (No Docker / External Services Needed)

1. Copy `.env.example` to `.env`:
   - Keep `APP_ENV=development`, `DB_BACKEND=sqlite`, `KEYDB_MODE=memory`, `DRUNIX_MODE=SIMULATION`.
2. Run database migrations & seed synthetic demo accounts:
   ```powershell
   cd gigwala\backend
   python app/core/database.py
   python seed_demo.py
   ```
3. Start backend & frontend:
   ```powershell
   python app/server.py
   # In another terminal:
   cd ..\frontend
   npm run dev
   ```

---

## 2. Production / Full Infrastructure Mode (YugabyteDB + KeyDB + DRUNIX Fabric Gateway)

### Step A: Start YugabyteDB & KeyDB
```bash
cd gigwala/deploy
docker compose -f docker-compose.infra.yml up -d yugabyte keydb
```

### Step B: Start DRUNIX Hyperledger Fabric Network & Deploy Chaincode
1. Ensure DRUNIX peer, committing peer, validation service (VSCC), and orderer containers are running on channel `gigwala-channel` (see `teammate-ref/drunix-network/test-network/`).
2. Package & deploy `backend/chaincode/assessment_registry.go` as chaincode `assessment-registry` with Org1 (`GigWalaAssessorMSP` / `Org1MSP`) and Org2 (`CitiLenderMSP` / `Org2MSP`).
3. Install Node dependencies for the Fabric Gateway bridge:
   ```bash
   cd gigwala/backend/drunix-gateway
   npm install --omit=dev
   ```

### Step C: Configure `.env` for Production
Set all required variables from `.env.example`:
- `APP_ENV=production`
- `GIGWALA_SECRET_KEY=<at least 32 random chars>`
- `GIGWALA_DATA_SALT=<at least 16 random chars>`
- `CORS_ALLOWED_ORIGINS=https://your-domain.example` (never `*`)
- `DB_BACKEND=yugabyte` + `YB_HOST`, `YB_PORT=5433`, `YB_USER`, `YB_PASSWORD`, `YB_DATABASE`
- `KEYDB_MODE=keydb` + `KEYDB_HOST`, `KEYDB_PORT=6479`, `KEYDB_PASSWORD`
- `DRUNIX_MODE=REAL_NETWORK` + `DRUNIX_PEER_ENDPOINT`, `DRUNIX_PEER_HOST_ALIAS`, `DRUNIX_TLS_CERT_PATH`, `DRUNIX_CERT_DIR`, `DRUNIX_KEY_DIR`, plus Lender MSP paths (`DRUNIX_LENDER_*`).

### Step D: Run SQL Migrations (and Optional SQLite -> YugabyteDB Data Migration)
```bash
cd gigwala/backend
python app/core/database.py
# Optional if migrating existing local SQLite data:
python scripts/migrate_sqlite_to_yugabyte.py gigwala.db
```

### Step E: Provision Admin & Lender Accounts Securely
Public `/api/auth/register` creates **worker** accounts only. Provision privileged accounts via CLI:
```bash
python scripts/provision_user.py --role admin --email admin@yourorg.in --password "<StrongPass123>" --name "System Admin"
python scripts/provision_user.py --role lender --email lender@bank.in --password "<StrongPass123>" --name "Credit Officer" --institution "Partner Bank"
```

### Step F: Verify `/api/health`
`GET http://localhost:8000/api/health` checks live YugabyteDB connectivity, KeyDB `PING`, and DRUNIX Gateway `GetContractVersion`.
