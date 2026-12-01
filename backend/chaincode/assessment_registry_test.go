package main

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"encoding/pem"
	"math/big"
	"strings"
	"testing"
	"time"

	"github.com/hyperledger/fabric-chaincode-go/pkg/cid"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
	pb "github.com/hyperledger/fabric-protos-go/peer"
)

const (
	assessorMSP = "GigWalaAssessorMSP"
	lenderMSP   = "LenderBankMSP"

	workerHashA = "9f2c8a1d4b6e0f3a5c7d9e1b2a4c6e8f0a1b3c5d7e9f1a2b4c6d8e0f1a3b5c7d"
	workerHashB = "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f809"
	digestA     = "aa11bb22cc33dd44ee55ff6600778899aabbccddeeff00112233445566778899"
	digestB     = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff"
)

// encodeVarint writes a protobuf base-128 length prefix.
func encodeVarint(n int) []byte {
	var out []byte
	for n >= 0x80 {
		out = append(out, byte(n)|0x80)
		n >>= 7
	}
	return append(out, byte(n))
}

// makeCreator builds a real msp.SerializedIdentity carrying a self-signed
// certificate, because cid.New validates the identity bytes as X.509.
// crypto/rand and time.Now are fine here: this is test code, not chaincode.
func makeCreator(t *testing.T, mspID string) []byte {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generate key: %v", err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(1),
		Subject:      pkix.Name{CommonName: "test-user"},
		NotBefore:    time.Now().Add(-time.Hour),
		NotAfter:     time.Now().Add(time.Hour),
	}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatalf("create certificate: %v", err)
	}
	certPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})

	// msp.SerializedIdentity{ mspid = 1, id_bytes = 2 }
	payload := []byte{}
	payload = append(payload, 0x0a, byte(len(mspID)))
	payload = append(payload, []byte(mspID)...)
	payload = append(payload, 0x12)
	payload = append(payload, encodeVarint(len(certPEM))...)
	payload = append(payload, certPEM...)
	return payload
}

func newCtx(t *testing.T, mspID string) (contractapi.TransactionContextInterface, *shimtest.MockStub) {
	t.Helper()
	stub := shimtest.NewMockStub("gigwala", nil)
	// SetEvent does a blocking send, so the channel needs a buffer in tests.
	stub.ChaincodeEventsChannel = make(chan *pb.ChaincodeEvent, 32)
	stub.TxID = "tx-" + mspID
	if mspID != "" {
		stub.Creator = makeCreator(t, mspID)
	}
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(stub)
	if mspID != "" {
		identity, err := cid.New(stub)
		if err != nil {
			t.Fatalf("build client identity: %v", err)
		}
		ctx.SetClientIdentity(identity)
	}
	return ctx, stub
}

// newCtxWithIdentity reuses one stub's state but presents a different caller.
func newCtxWithIdentity(t *testing.T, stub *shimtest.MockStub, mspID string) contractapi.TransactionContextInterface {
	t.Helper()
	stub.Creator = makeCreator(t, mspID)
	identity, err := cid.New(stub)
	if err != nil {
		t.Fatalf("build client identity: %v", err)
	}
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(stub)
	ctx.SetClientIdentity(identity)
	return ctx
}

// drainEvents empties the buffered event channel without blocking.
func drainEvents(stub *shimtest.MockStub) []*pb.ChaincodeEvent {
	out := []*pb.ChaincodeEvent{}
	for {
		select {
		case ev := <-stub.ChaincodeEventsChannel:
			out = append(out, ev)
		default:
			return out
		}
	}
}

func payload(t *testing.T, mutate func(map[string]any)) string {
	t.Helper()
	base := map[string]any{
		"assessmentId":        "GWA-TEST0001",
		"workerHash":          workerHashA,
		"featureSetVersion":   "layerB/v2.1",
		"modelVersion":        "gigwala-gai/1.0.0",
		"policyVersion":       "policy/v1.0.0",
		"featureDigest":       digestA,
		"observationStart":    "2026-08-22",
		"observationEnd":      "2026-11-19",
		"requestedLoanPaise":  "750000",
		"requestedTenureDays": 45,
		"gaiThousandths":      71190,
		"affordabilityBand":   "C2_ADEQUATE",
		"capacityBandPerCapita": "C2_ADEQUATE",
		"evidenceGrade":       "E2",
		"routing":             "PROCEED_TO_LENDER_UNDERWRITING",
		"flags":               []string{"THIN_FILE", "INCOME_SPIKE"},
		"reasonCodes":         []string{"REPAYMENT_FITS_CASH_FLOW", "INCOME_REGULAR"},
		"createdAt":           "2026-11-19T23:59:59+05:30",
	}
	if mutate != nil {
		mutate(base)
	}
	raw, err := json.Marshal(base)
	if err != nil {
		t.Fatalf("marshal payload: %v", err)
	}
	return string(raw)
}

// --- happy path ---------------------------------------------------------

func TestRecordAssessmentHappyPath(t *testing.T) {
	c := new(GigWalaContract)
	ctx, stub := newCtx(t, assessorMSP)

	record, err := c.RecordAssessment(ctx, payload(t, nil))
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if record.AssessorMSP != assessorMSP {
		t.Fatalf("assessor MSP not recorded: %q", record.AssessorMSP)
	}
	if record.RequestedLoanPaise != 750000 {
		t.Fatalf("amount parsed wrong: %d", record.RequestedLoanPaise)
	}
	if record.TxID != "tx-"+assessorMSP {
		t.Fatalf("tx id not recorded: %q", record.TxID)
	}
	// flags are sorted so identical logical input yields identical state bytes
	if strings.Join(record.Flags, ",") != "INCOME_SPIKE,THIN_FILE" {
		t.Fatalf("flags not canonicalised: %v", record.Flags)
	}

	read, err := c.ReadAssessment(ctx, "GWA-TEST0001")
	if err != nil {
		t.Fatalf("read: %v", err)
	}
	if read.FeatureDigest != digestA {
		t.Fatalf("digest mismatch: %s", read.FeatureDigest)
	}
	events := drainEvents(stub)
	if len(events) == 0 {
		t.Fatal("expected an AssessmentAnchored event")
	}
	if events[0].EventName != eventAnchored {
		t.Fatalf("unexpected event name: %s", events[0].EventName)
	}
	if !strings.Contains(string(events[0].Payload), "GWA-TEST0001") {
		t.Fatal("event payload should carry the assessment reference")
	}
	if strings.Contains(string(events[0].Payload), "test-user") {
		t.Fatal("event payload must not carry the caller identity")
	}
}

// --- idempotency --------------------------------------------------------

func TestRecordAssessmentIsIdempotent(t *testing.T) {
	c := new(GigWalaContract)
	ctx, stub := newCtx(t, assessorMSP)

	first, err := c.RecordAssessment(ctx, payload(t, nil))
	if err != nil {
		t.Fatalf("first write: %v", err)
	}
	second, err := c.RecordAssessment(ctx, payload(t, nil))
	if err != nil {
		t.Fatalf("replay should not error: %v", err)
	}
	if first.TxID != second.TxID {
		t.Fatal("replay must return the original record, not a new write")
	}
	if n := len(drainEvents(stub)); n != 1 {
		t.Fatalf("replay must not emit a second event, got %d", n)
	}
}

func TestRecordAssessmentRejectsConflictingReplay(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	if _, err := c.RecordAssessment(ctx, payload(t, nil)); err != nil {
		t.Fatalf("first write: %v", err)
	}
	_, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) { m["featureDigest"] = digestB }))
	if err == nil {
		t.Fatal("expected an error when the same id arrives with a different digest")
	}
	if !strings.Contains(err.Error(), "different digest") {
		t.Fatalf("unexpected error: %v", err)
	}
}

// --- input validation ---------------------------------------------------

func TestRecordAssessmentRejectsMalformedJSON(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(ctx, "{"); err == nil {
		t.Fatal("expected an error for malformed JSON")
	}
}

func TestRecordAssessmentRejectsEmptyPayload(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(ctx, "   "); err == nil {
		t.Fatal("expected an error for an empty payload")
	}
}

func TestRecordAssessmentRejectsPIIFields(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	for _, field := range []string{"workerId", "accountNumber", "phoneNumber", "aadhaar", "pan"} {
		t.Run(field, func(t *testing.T) {
			_, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
				m[field] = "should-never-be-on-the-ledger"
			}))
			if err == nil {
				t.Fatalf("expected %q to be rejected", field)
			}
			if !strings.Contains(err.Error(), "payload rejected") {
				t.Fatalf("unexpected error: %v", err)
			}
		})
	}
}

func TestRecordAssessmentRejectsBadHashes(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	cases := map[string]func(map[string]any){
		"short worker hash": func(m map[string]any) { m["workerHash"] = "abc123" },
		"non-hex digest":    func(m map[string]any) { m["featureDigest"] = strings.Repeat("z", 64) },
	}
	for name, mutate := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := c.RecordAssessment(ctx, payload(t, mutate)); err == nil {
				t.Fatal("expected an error")
			}
		})
	}
}

func TestRecordAssessmentRejectsBadAmounts(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	cases := map[string]string{
		"negative":   "-100",
		"decimal":    "100.50",
		"exponent":   "1e5",
		"plus sign":  "+100",
		"not a num":  "abc",
		"empty":      "",
	}
	for name, amount := range cases {
		t.Run(name, func(t *testing.T) {
			_, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
				m["requestedLoanPaise"] = amount
			}))
			if err == nil {
				t.Fatalf("expected %q to be rejected", amount)
			}
		})
	}
}

func TestRecordAssessmentAcceptsBoundaryAmounts(t *testing.T) {
	c := new(GigWalaContract)
	for _, amount := range []string{"0", "1"} {
		ctx, _ := newCtx(t, assessorMSP)
		if _, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
			m["requestedLoanPaise"] = amount
			m["assessmentId"] = "GWA-BOUNDARY-" + amount
		})); err != nil {
			t.Fatalf("amount %q should be accepted: %v", amount, err)
		}
	}
}

func TestRecordAssessmentRejectsUnknownEnum(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	if _, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
		m["routing"] = "APPROVED" // must never be a routing value
	})); err == nil {
		t.Fatal("expected an unknown routing value to be rejected")
	}
	if _, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
		m["gaiThousandths"] = 150000
	})); err == nil {
		t.Fatal("expected an out-of-range GAI to be rejected")
	}
}

func TestRecordAssessmentRejectsMissingField(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
		delete(m, "featureDigest")
	})); err == nil {
		t.Fatal("expected a missing featureDigest to be rejected")
	}
}

// --- identity -----------------------------------------------------------

func TestRecordAssessmentRequiresCallerIdentity(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, "") // no creator bytes
	if _, err := c.RecordAssessment(ctx, payload(t, nil)); err == nil {
		t.Fatal("expected an error when the caller identity cannot be resolved")
	}
}

func TestReadAssessmentUnknownID(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)
	if _, err := c.ReadAssessment(ctx, "GWA-DOES-NOT-EXIST"); err == nil {
		t.Fatal("expected not-found error")
	}
}

// --- query --------------------------------------------------------------

func TestQueryByWorkerHash(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	for _, id := range []string{"GWA-Q1", "GWA-Q2"} {
		if _, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
			m["assessmentId"] = id
		})); err != nil {
			t.Fatalf("seed %s: %v", id, err)
		}
	}
	if _, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
		m["assessmentId"] = "GWA-Q3"
		m["workerHash"] = workerHashB
	})); err != nil {
		t.Fatalf("seed other worker: %v", err)
	}

	got, err := c.QueryByWorkerHash(ctx, workerHashA)
	if err != nil {
		t.Fatalf("query: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("expected 2 assessments for worker A, got %d", len(got))
	}
	if _, err := c.QueryByWorkerHash(ctx, "nothex"); err == nil {
		t.Fatal("expected an error for a malformed worker hash")
	}
}

// --- decision reference / separation of duties --------------------------

func TestRecordDecisionReference(t *testing.T) {
	c := new(GigWalaContract)
	assessorCtx, stub := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(assessorCtx, payload(t, nil)); err != nil {
		t.Fatalf("seed: %v", err)
	}

	lenderCtx := newCtxWithIdentity(t, stub, lenderMSP)
	record, err := c.RecordDecisionReference(lenderCtx, "GWA-TEST0001", "LND/DEC/2026/000123", "2026-11-20T10:00:00+05:30")
	if err != nil {
		t.Fatalf("anchor decision ref: %v", err)
	}
	if record.DecisionRef != "LND/DEC/2026/000123" || record.DecidedByMSP != lenderMSP {
		t.Fatalf("decision reference not recorded: %+v", record)
	}
	// the evidence itself must be untouched
	if record.FeatureDigest != digestA || record.AffordabilityBand != "C2_ADEQUATE" {
		t.Fatal("anchoring a decision must not alter the assessment")
	}

	if _, err := c.RecordDecisionReference(lenderCtx, "GWA-TEST0001", "LND/DEC/2026/000999", "2026-11-21T10:00:00+05:30"); err == nil {
		t.Fatal("expected a second decision reference to be rejected")
	}
}

func TestAssessorCannotAnchorTheDecision(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(ctx, payload(t, nil)); err != nil {
		t.Fatalf("seed: %v", err)
	}
	_, err := c.RecordDecisionReference(ctx, "GWA-TEST0001", "LND/DEC/2026/000123", "2026-11-20T10:00:00+05:30")
	if err == nil {
		t.Fatal("the assessor must not be able to anchor the lender's decision")
	}
	if !strings.Contains(err.Error(), "may not anchor") {
		t.Fatalf("expected the separation-of-duties rule, got: %v", err)
	}
}

// --- determinism --------------------------------------------------------

func TestCanonicalJSONIsOrderIndependent(t *testing.T) {
	a := map[string]any{"b": 2, "a": map[string]any{"y": 1, "x": 2}}
	b := map[string]any{"a": map[string]any{"x": 2, "y": 1}, "b": 2}

	left, err := canonicalJSON(a)
	if err != nil {
		t.Fatalf("canonical a: %v", err)
	}
	right, err := canonicalJSON(b)
	if err != nil {
		t.Fatalf("canonical b: %v", err)
	}
	if string(left) != string(right) {
		t.Fatalf("canonical form differs by key order:\n%s\n%s", left, right)
	}
	leftDigest, _ := digestOf(a)
	rightDigest, _ := digestOf(b)
	if leftDigest != rightDigest {
		t.Fatal("digest differs by key order")
	}
}

func TestFlagOrderDoesNotChangeState(t *testing.T) {
	c := new(GigWalaContract)

	ctxA, stubA := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(ctxA, payload(t, func(m map[string]any) {
		m["flags"] = []string{"THIN_FILE", "INCOME_SPIKE"}
	})); err != nil {
		t.Fatalf("write A: %v", err)
	}
	ctxB, stubB := newCtx(t, assessorMSP)
	if _, err := c.RecordAssessment(ctxB, payload(t, func(m map[string]any) {
		m["flags"] = []string{"INCOME_SPIKE", "THIN_FILE"}
	})); err != nil {
		t.Fatalf("write B: %v", err)
	}

	key := recordKey("GWA-TEST0001")
	if string(stubA.State[key]) != string(stubB.State[key]) {
		t.Fatal("state bytes differ when only the flag order changed")
	}
}

func TestContractVersionIsStamped(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)
	record, err := c.RecordAssessment(ctx, payload(t, nil))
	if err != nil {
		t.Fatalf("write: %v", err)
	}
	if record.ContractVersion != ContractVersion || record.DocType != DocTypeAssessment {
		t.Fatalf("record not stamped: %+v", record)
	}
}


func TestPrivateDataCollectionsEnforceMSPAndTransient(t *testing.T) {
	c := new(GigWalaContract)
	ctx, stub := newCtx(t, assessorMSP)

	// Missing transient data must fail
	if _, err := c.RecordPrivateAssessmentEvidence(ctx, "GWA-PDC-01"); err == nil {
		t.Fatal("expected error when transient map is empty")
	}

	evBytes, _ := json.Marshal(PrivateEvidenceMetadata{
		AssessmentID:        "GWA-PDC-01",
		WorkerHash:          workerHashA,
		ReconciliationState: "verified",
		VerifiedShareBps:    9800,
		EvidenceSource:      "UPLOADED_DOCUMENT_RECONCILIATION",
		ProvenanceDigest:    digestA,
		RecordedAt:          "2026-11-01T10:00:00Z",
	})
	vaultBytes, _ := json.Marshal(map[string]any{
		"displayInitials": "Selvi",
		"consentVersion":  "DPDP-2023-v1",
		"consentGranted":  true,
	})
	stub.TransientMap = map[string][]byte{
		"evidence_metadata": evBytes,
		"identity_vault":    vaultBytes,
	}

	pdcHash, err := c.RecordPrivateAssessmentEvidence(ctx, "GWA-PDC-01")
	if err != nil {
		t.Fatalf("record private evidence: %v", err)
	}
	if len(pdcHash) != 64 {
		t.Fatalf("expected 64-char sha256 PDC hash, got %q", pdcHash)
	}

	// Assessor MSP can read private evidence
	gotEv, err := c.ReadPrivateAssessmentEvidence(ctx, "GWA-PDC-01")
	if err != nil {
		t.Fatalf("assessor read private evidence: %v", err)
	}
	if gotEv.ReconciliationState != "verified" || gotEv.VerifiedShareBps != 9800 {
		t.Fatalf("unexpected private evidence: %+v", gotEv)
	}

	// Lender MSP CANNOT write or read AssessmentEvidencePrivate (Org1 only)
	lenderCtx := newCtxWithIdentity(t, stub, lenderMSP)
	if _, err := c.ReadPrivateAssessmentEvidence(lenderCtx, "GWA-PDC-01"); err == nil || !strings.Contains(err.Error(), "not authorised") {
		t.Fatalf("lender must not read assessor-only private evidence, got: %v", err)
	}

	// Lender MSP CAN read masked WorkerConsentVault (returns masked label + hash, never full name)
	maskedVault, err := c.ReadMaskedWorkerVault(lenderCtx, workerHashA)
	if err != nil {
		t.Fatalf("lender read masked vault: %v", err)
	}
	if maskedVault.MaskedLabel != "S***" || !maskedVault.ConsentGranted {
		t.Fatalf("unexpected masked vault: %+v", maskedVault)
	}
}
