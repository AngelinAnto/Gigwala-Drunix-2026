# AssessmentRegistry chaincode

Anchors GigWala evidence packs on DRUNIX and records the lender's decision
reference. It stores hashes, version pointers, a coarse band and codes. It never
stores a worker identifier, an account number, a name, or the feature vector.

## Build and test

```bash
go build ./...
go test ./...
```

`MockStub` proves contract logic, validation, idempotency and event emission.
It does **not** enforce endorsement policy or private-data distribution — that
needs a local network with at least two organisations.

## State

| key | value |
|---|---|
| `assessment~<assessmentId>` | the record JSON |
| `assessment~workerHash~assessmentId` | composite index (value `0x00`), for `QueryByWorkerHash` |

## Transactions

| function | who | what it enforces |
|---|---|---|
| `RecordAssessment(payload)` | assessor org | closed payload (unknown fields rejected), 64-hex hashes, plain-integer paise, known band/grade/routing enums, GAI 0..100000, idempotent on `assessmentId` |
| `ReadAssessment(assessmentId)` | any member | exists, resolvable identity |
| `QueryByWorkerHash(workerHash)` | any member | 64-hex hash, composite-key range only |
| `RecordDecisionReference(assessmentId, decisionRef, decidedAt)` | lender org | one decision per assessment; **caller MSP must differ from the assessor MSP** |
| `GetContractVersion()` | any | reports `1.0.0` |

## Deliberate design points

- **No clock, no randomness, no network, no env reads.** `createdAt` and
  `decidedAt` arrive from the client and are validated, not read from the node.
- **Unknown fields are a hard error.** `json.Decoder.DisallowUnknownFields` means
  a `workerId` or `accountNumber` slipped into a payload is rejected rather than
  silently written to an immutable ledger.
- **Separation of duties is in the contract, not the gateway.** The organisation
  that produced the evidence cannot anchor the decision taken on it.
- **Flags and reason codes are sorted** before writing, so two peers that receive
  the same logical payload produce byte-identical state.
- **Amounts are integer paise strings**, so no two peers can round differently.

## Sandbox note

This tree was built where `gopkg.in`, `golang.org` and `google.golang.org` are
unreachable, so `go.mod` carries `replace` directives pointing at GitHub mirrors,
and `third_party/go-genproto/googleapis/rpc` is a pruned local copy of the gRPC
protobuf submodule. On a normally networked machine, delete the `replace` block
and the `third_party` directory, then run `go mod tidy`.
