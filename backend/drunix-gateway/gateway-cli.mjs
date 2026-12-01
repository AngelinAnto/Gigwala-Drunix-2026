/**
 * GigWala DRUNIX / Hyperledger Fabric Gateway Client
 * Connects via gRPC + TLS using @hyperledger/fabric-gateway SDK.
 * Supports: version, submit-assessment, read-assessment, query-worker, submit-decision
 * Output: Single JSON line on stdout with commit status, txId, blockNumber, or structured error.
 */

import * as grpc from '@grpc/grpc-js';
import { connect, hash, signers } from '@hyperledger/fabric-gateway';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import { TextDecoder } from 'node:util';

const utf8Decoder = new TextDecoder();

async function getFirstDirFileName(dirPath) {
  const files = await fs.readdir(dirPath);
  const valid = files.filter((f) => !f.startsWith('.'));
  if (!valid.length) {
    throw new Error(`No credential files found in directory: ${dirPath}`);
  }
  return path.join(dirPath, valid[0]);
}

async function resolveCertPath(certPathOrDir) {
  const stat = await fs.stat(certPathOrDir);
  if (stat.isDirectory()) {
    return getFirstDirFileName(certPathOrDir);
  }
  return certPathOrDir;
}

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString('utf8').trim();
  return raw ? JSON.parse(raw) : {};
}

async function main() {
  const cmd = process.argv[2];
  const input = await readStdin();

  const {
    channelName = process.env.DRUNIX_CHANNEL || 'gigwala-channel',
    chaincodeName = process.env.DRUNIX_CHAINCODE || 'assessment-registry',
    mspId = process.env.DRUNIX_ASSESSOR_MSP || 'Org1MSP',
    peerEndpoint = process.env.DRUNIX_PEER_ENDPOINT || 'localhost:7051',
    peerHostAlias = process.env.DRUNIX_PEER_HOST_ALIAS || 'peer0.org1.example.com',
    tlsCertPath = process.env.DRUNIX_TLS_CERT_PATH,
    certDir = process.env.DRUNIX_CERT_DIR,
    keyDir = process.env.DRUNIX_KEY_DIR,
    timeoutMs = parseInt(process.env.DRUNIX_GATEWAY_TIMEOUT_MS || '15000', 10),
  } = input;

  if (!tlsCertPath || !certDir || !keyDir) {
    throw new Error(
      'Missing Fabric Gateway identity configuration (tlsCertPath, certDir, keyDir are required for REAL_NETWORK)'
    );
  }

  const tlsRootCert = await fs.readFile(tlsCertPath);
  const certFile = await resolveCertPath(certDir);
  const keyFile = await resolveCertPath(keyDir);

  const credentials = await fs.readFile(certFile);
  const privateKeyPem = await fs.readFile(keyFile);
  const privateKey = crypto.createPrivateKey(privateKeyPem);

  const tlsCredentials = grpc.credentials.createSsl(tlsRootCert);
  const client = new grpc.Client(peerEndpoint, tlsCredentials, {
    'grpc.ssl_target_name_override': peerHostAlias,
  });

  const gateway = connect({
    client,
    identity: { mspId, credentials },
    signer: signers.newPrivateKeySigner(privateKey),
    hash: hash.sha256,
    evaluateOptions: () => ({ deadline: Date.now() + timeoutMs }),
    endorseOptions: () => ({ deadline: Date.now() + timeoutMs }),
    submitOptions: () => ({ deadline: Date.now() + timeoutMs }),
    commitStatusOptions: () => ({ deadline: Date.now() + Math.max(timeoutMs, 30000) }),
  });

  try {
    const network = gateway.getNetwork(channelName);
    const contract = network.getContract(chaincodeName);

    if (cmd === 'version') {
      const resBytes = await contract.evaluateTransaction('GetContractVersion');
      const version = utf8Decoder.decode(resBytes);
      console.log(JSON.stringify({ ok: true, contractVersion: version, peerEndpoint, channelName, mspId }));
      return;
    }

    if (cmd === 'submit-assessment') {
      const payloadJson = typeof input.payload === 'string' ? input.payload : JSON.stringify(input.payload);
      const commit = await contract.submitAsync('RecordAssessment', {
        arguments: [payloadJson],
      });
      const resultText = utf8Decoder.decode(commit.getResult());
      const status = await commit.getStatus();
      if (!status.successful) {
        throw new Error(`Fabric commit failed for tx ${status.transactionId} with status code ${status.code}`);
      }
      console.log(
        JSON.stringify({
          ok: true,
          committed: true,
          txId: status.transactionId,
          blockNumber: Number(status.blockNumber),
          commitCode: status.code,
          result: resultText ? JSON.parse(resultText) : null,
        })
      );
      return;
    }

    if (cmd === 'read-assessment') {
      const resBytes = await contract.evaluateTransaction('ReadAssessment', input.assessmentId);
      const record = JSON.parse(utf8Decoder.decode(resBytes));
      console.log(JSON.stringify({ ok: true, record }));
      return;
    }

    if (cmd === 'query-worker') {
      const resBytes = await contract.evaluateTransaction('QueryByWorkerHash', input.workerHash);
      const records = JSON.parse(utf8Decoder.decode(resBytes));
      console.log(JSON.stringify({ ok: true, records }));
      return;
    }

    if (cmd === 'submit-private-evidence') {
      const transientData = {};
      if (input.evidenceMetadata) {
        transientData.evidence_metadata = Buffer.from(
          typeof input.evidenceMetadata === 'string'
            ? input.evidenceMetadata
            : JSON.stringify(input.evidenceMetadata)
        );
      }
      if (input.identityVault) {
        transientData.identity_vault = Buffer.from(
          typeof input.identityVault === 'string'
            ? input.identityVault
            : JSON.stringify(input.identityVault)
        );
      }
      const commit = await contract.submitAsync('RecordPrivateAssessmentEvidence', {
        arguments: [input.assessmentId],
        transientData,
      });
      const pdcHash = utf8Decoder.decode(commit.getResult());
      const status = await commit.getStatus();
      if (!status.successful) {
        throw new Error(`Fabric PDC commit failed for tx ${status.transactionId} with code ${status.code}`);
      }
      console.log(
        JSON.stringify({
          ok: true,
          committed: true,
          txId: status.transactionId,
          blockNumber: Number(status.blockNumber),
          pdcHash,
        })
      );
      return;
    }

    if (cmd === 'read-private-evidence') {
      const resBytes = await contract.evaluateTransaction('ReadPrivateAssessmentEvidence', input.assessmentId);
      console.log(JSON.stringify({ ok: true, evidence: JSON.parse(utf8Decoder.decode(resBytes)) }));
      return;
    }

    if (cmd === 'read-masked-vault') {
      const resBytes = await contract.evaluateTransaction('ReadMaskedWorkerVault', input.workerHash);
      console.log(JSON.stringify({ ok: true, vault: JSON.parse(utf8Decoder.decode(resBytes)) }));
      return;
    }

    if (cmd === 'submit-decision') {
      const { assessmentId, decisionRef, decidedAt } = input;
      const commit = await contract.submitAsync('RecordDecisionReference', {
        arguments: [assessmentId, decisionRef, decidedAt],
      });
      const resultText = utf8Decoder.decode(commit.getResult());
      const status = await commit.getStatus();
      if (!status.successful) {
        throw new Error(`Fabric commit failed for decision tx ${status.transactionId} with code ${status.code}`);
      }
      console.log(
        JSON.stringify({
          ok: true,
          committed: true,
          txId: status.transactionId,
          blockNumber: Number(status.blockNumber),
          commitCode: status.code,
          result: resultText ? JSON.parse(resultText) : null,
        })
      );
      return;
    }

    throw new Error(`Unknown gateway command: ${cmd}`);
  } finally {
    gateway.close();
    client.close();
  }
}

main().catch((err) => {
  console.error(JSON.stringify({ ok: false, error: err?.message || String(err) }));
  process.exit(1);
});
