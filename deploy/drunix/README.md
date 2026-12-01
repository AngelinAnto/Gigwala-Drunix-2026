# DRUNIX / Hyperledger Fabric Real-Network Deployment Guide

This folder contains reproducible Docker Compose definitions, channel configuration (`configtx/configtx.yaml`), cryptogen identity templates (`cryptogen/`), Private Data Collection definitions (`collections_config.json`), and deployment scripts for running GigWala against a live DRUNIX network.

---

## Architecture Overview

| Component | Container / Host | Port | Role |
|---|---|---|---|
| **Orderer (Raft)** | `orderer.example.com` | `7050` | Orders transactions into blocks |
| **Org1 Lite Peer (Assessor Gateway)** | `lp1.org1` (`peer0.org1.example.com`) | `7051` | Endorses assessor proposals (`Org1MSP`), Gateway entry point |
| **Org1 Committing Peer** | `cp.org1` (`peer1.org1.example.com`) | `7061` | Validates & commits blocks to ledger + YugabyteDB |
| **Org1 Validation Service** | `vs1.org1` | `7071` | Stateless signature/endorsement verification |
| **Org2 Lite Peer (Lender Gateway)** | `lp1.org2` (`peer0.org2.example.com`) | `9051` | Endorses lender decision proposals (`Org2MSP`) |
| **Org2 Committing Peer** | `cp.org2` (`peer1.org2.example.com`) | `9061` | Validates & commits blocks for Org2 |
| **Org2 Validation Service** | `vs1.org2` | `9071` | Stateless validation for Org2 |
| **Peer State DB (YugabyteDB)** | `yugabyte-org1`, `yugabyte-org2` | `5433` / `5123` | Peer world state SQL storage |
| **Peer Transient Store (KeyDB)** | `hlf_keydb_org1msp`, `hlf_keydb_org2msp` | `6479` / `6389` | Peer private-data collection transient store |

> **Application DB & KeyDB vs Peer State DB & Peer KeyDB:**
> GigWala's application backend connects to your application YugabyteDB (`YB_HOST`/`YB_PORT`) and application KeyDB (`KEYDB_HOST`/`KEYDB_PORT`), while DRUNIX peers use their own YugabyteDB & KeyDB containers internally for ledger state and Fabric PDC transient storage.

---

## Prerequisites (Linux / WSL2 Ubuntu)
1. Docker & Docker Compose v2 (`npcioss/drunix-peer:1.0.0`, `npcioss/drunix-orderer:1.0.0`, `npcioss/drunix-vscc:1.0.0`, `yugabytedb/yugabyte`, `eqalpha/keydb`).
2. Hyperledger Fabric CLI binaries (`cryptogen`, `configtxgen`, `peer`, `osnadmin`) matching Fabric/DRUNIX v2.5+ capabilities, plus `jq` and Go 1.21+.
3. Node.js 22+ with dependencies installed in `backend/drunix-gateway/`.

---

## Step-by-Step Deployment

### 1. Generate Crypto Materials, Start Peers, Create Channel & Deploy Chaincode
```bash
cd deploy/drunix
chmod +x setup_drunix_network.sh test-network/network.sh test-network/scripts/*.sh
./setup_drunix_network.sh
```
This script:
1. Generates X.509 MSP identities & TLS certs for `OrdererMSP`, `Org1MSP` (`GigWala Assessor`), and `Org2MSP` (`Lender`) without committing private keys to git.
2. Starts peer YugabyteDB and KeyDB containers.
3. Starts the Orderer, Lite Peers, Committing Peers, and Validation Services.
4. Creates `gigwala-channel` via `configtxgen` + `osnadmin` and joins all peers.
5. Packages and deploys `backend/chaincode/assessment_registry.go` (`assessment-registry`) with `--collections-config deploy/drunix/collections_config.json` and endorsement policy `OR('Org1MSP.peer','Org2MSP.peer')`.

### 2. Private Data Collections (`collections_config.json`)
- **`AssessmentEvidencePrivate`** (`OR('Org1MSP.member')`, `blockToLive: 100`): Assessor-only private verification metadata submitted via Fabric `TransientMap` (`evidence_metadata`). Purged automatically after 100 blocks.
- **`WorkerConsentVault`** (`OR('Org1MSP.member', 'Org2MSP.member')`, `blockToLive: 0`): Shared consent/masked-label vault readable via `ReadMaskedWorkerVault` by authorized Org1/Org2 peers.

### 3. Configure GigWala Backend `.env`
Use the printed paths from `setup_drunix_network.sh` for:
- `DRUNIX_MODE=REAL_NETWORK`
- `DRUNIX_CHANNEL=gigwala-channel`
- `DRUNIX_CHAINCODE=assessment-registry`
- `DRUNIX_ASSESSOR_MSP=Org1MSP` + `DRUNIX_PEER_ENDPOINT=localhost:7051` + `DRUNIX_TLS_CERT_PATH` / `DRUNIX_CERT_DIR` / `DRUNIX_KEY_DIR`
- `DRUNIX_LENDER_MSP=Org2MSP` + `DRUNIX_LENDER_PEER_ENDPOINT=localhost:9051` + `DRUNIX_LENDER_TLS_CERT_PATH` / `DRUNIX_LENDER_CERT_DIR` / `DRUNIX_LENDER_KEY_DIR`

### 4. Tear Down
```bash
cd deploy/drunix/test-network
./network.sh down
```
