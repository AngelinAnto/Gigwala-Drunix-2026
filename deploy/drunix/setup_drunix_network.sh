#!/usr/bin/env bash
# Reproducible DRUNIX Network + GigWala AssessmentRegistry Deployment Script
# Targets Ubuntu / WSL2 / Linux with Docker, Fabric binaries, and Go installed.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
TEST_NET="${SCRIPT_DIR}/test-network"
CHAINCODE_DIR="${REPO_ROOT}/backend/chaincode"
COLL_CONFIG="${SCRIPT_DIR}/collections_config.json"
CHANNEL_NAME="${DRUNIX_CHANNEL:-gigwala-channel}"
CC_NAME="${DRUNIX_CHAINCODE:-assessment-registry}"
CC_VERSION="${CC_VERSION:-1.1.0}"
CC_SEQUENCE="${CC_SEQUENCE:-1}"

if [ -z "${FABRIC_BIN_PATH:-}" ]; then
  echo "WARNING: FABRIC_BIN_PATH not set. Expecting peer, orderer, configtxgen, cryptogen, osnadmin on PATH."
else
  export PATH="${FABRIC_BIN_PATH}:${PATH}"
fi

export FABRIC_CFG_PATH="${SCRIPT_DIR}/config"

cd "${TEST_NET}"

echo "[1/5] Generating MSP identities & TLS certificates with cryptogen..."
rm -rf organizations/ordererOrganizations organizations/peerOrganizations channel-artifacts
cryptogen generate --config=./organizations/cryptogen/crypto-config-orderer.yaml --output="organizations"
cryptogen generate --config=./organizations/cryptogen/crypto-config-org1.yaml --output="organizations"
cryptogen generate --config=./organizations/cryptogen/crypto-config-org2.yaml --output="organizations"

echo "[2/5] Starting YugabyteDB + KeyDB peer state/transient containers..."
docker compose -f ./scripts/yugabyte/compose.yaml up -d
echo "Waiting 15s for YugabyteDB peer state nodes to initialize..."
sleep 15

echo "[3/5] Starting DRUNIX Orderer, Lite Peers (lp1.org1/lp1.org2), Committing Peers (cp.org1/cp.org2), and Validation Services (vs1.org1/vs1.org2)..."
DOCKER_SOCK="${DOCKER_SOCK:-/var/run/docker.sock}" docker compose -f ./compose/compose-test-net.yaml up -d
sleep 5

echo "[4/5] Creating channel '${CHANNEL_NAME}' and joining Org1 + Org2 peers..."
./scripts/createChannel.sh "${CHANNEL_NAME}" 3 5 false

echo "[5/5] Packaging, approving, and committing Go chaincode '${CC_NAME}' with PDC config..."
./scripts/deployCC.sh \
  "${CHANNEL_NAME}" \
  "${CC_NAME}" \
  "${CHAINCODE_DIR}" \
  "go" \
  "${CC_VERSION}" \
  "${CC_SEQUENCE}" \
  "NA" \
  "OR('Org1MSP.peer','Org2MSP.peer')" \
  "${COLL_CONFIG}"

echo ""
echo "========================================================================"
echo "DRUNIX Network & Chaincode Deployment Complete!"
echo "Configure your backend .env with:"
echo "  DRUNIX_MODE=REAL_NETWORK"
echo "  DRUNIX_CHANNEL=${CHANNEL_NAME}"
echo "  DRUNIX_CHAINCODE=${CC_NAME}"
echo "  DRUNIX_ASSESSOR_MSP=Org1MSP"
echo "  DRUNIX_PEER_ENDPOINT=localhost:7051"
echo "  DRUNIX_PEER_HOST_ALIAS=peer0.org1.example.com"
echo "  DRUNIX_TLS_CERT_PATH=${TEST_NET}/organizations/peerOrganizations/org1.example.com/peers/peer0.org1.example.com/tls/ca.crt"
echo "  DRUNIX_CERT_DIR=${TEST_NET}/organizations/peerOrganizations/org1.example.com/users/User1@org1.example.com/msp/signcerts"
echo "  DRUNIX_KEY_DIR=${TEST_NET}/organizations/peerOrganizations/org1.example.com/users/User1@org1.example.com/msp/keystore"
echo "  DRUNIX_LENDER_MSP=Org2MSP"
echo "  DRUNIX_LENDER_PEER_ENDPOINT=localhost:9051"
echo "  DRUNIX_LENDER_PEER_HOST_ALIAS=peer0.org2.example.com"
echo "  DRUNIX_LENDER_TLS_CERT_PATH=${TEST_NET}/organizations/peerOrganizations/org2.example.com/peers/peer0.org2.example.com/tls/ca.crt"
echo "  DRUNIX_LENDER_CERT_DIR=${TEST_NET}/organizations/peerOrganizations/org2.example.com/users/User1@org2.example.com/msp/signcerts"
echo "  DRUNIX_LENDER_KEY_DIR=${TEST_NET}/organizations/peerOrganizations/org2.example.com/users/User1@org2.example.com/msp/keystore"
echo "========================================================================"
