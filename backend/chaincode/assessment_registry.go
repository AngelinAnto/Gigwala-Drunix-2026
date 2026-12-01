// Package main implements the GigWala assessment-anchor contract.
//
// What lives on the ledger: hashes, version pointers, a coarse affordability
// band, reason codes, and the repayment obligation. What never lives here:
// raw transactions, names, account numbers, phone numbers, or the feature
// vector itself.
//
// Determinism: no wall clock, no randomness, no network, no environment reads.
// The timestamp is supplied by the client and validated here.
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"strings"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

const (
	// 1.1.0 adds capacityBandPerCapita. Readers tolerate 1.0.0 records, which
	// simply carry an empty value; writers always stamp the current version.
	ContractVersion           = "1.1.0"
	DocTypeAssessment         = "assessment"
	assessmentIndex           = "assessment~workerHash~assessmentId"
	eventAnchored             = "AssessmentAnchored"
	eventDecision             = "DecisionReferenceAnchored"
	eventPrivateEvidence      = "PrivateEvidenceAnchored"
	CollectionEvidencePrivate = "AssessmentEvidencePrivate"
	CollectionConsentVault    = "WorkerConsentVault"
)

// GigWalaContract holds assessment anchors and repayment obligations.
type GigWalaContract struct {
	contractapi.Contract
}

// Assessment is the on-chain record. Every field is a hash, a version, a code
// or an amount -- never personal data.
type Assessment struct {
	AssessmentID        string   `json:"assessmentId"`
	WorkerHash          string   `json:"workerHash"`
	FeatureSetVersion   string   `json:"featureSetVersion"`
	ModelVersion        string   `json:"modelVersion"`
	PolicyVersion       string   `json:"policyVersion"`
	FeatureDigest       string   `json:"featureDigest"`
	ObservationStart    string   `json:"observationStart"`
	ObservationEnd      string   `json:"observationEnd"`
	RequestedLoanPaise  int64    `json:"requestedLoanPaise"`
	RequestedTenureDays int64    `json:"requestedTenureDays"`
	GAIThousandths      int64    `json:"gaiThousandths"`
	AffordabilityBand   string   `json:"affordabilityBand"`
	CapacityBandPerCapita string `json:"capacityBandPerCapita"`
	EvidenceGrade       string   `json:"evidenceGrade"`
	Routing             string   `json:"routing"`
	Flags               []string `json:"flags"`
	ReasonCodes         []string `json:"reasonCodes"`
	CreatedAt           string   `json:"createdAt"`
	AssessorMSP         string   `json:"assessorMsp"`
	TxID                string   `json:"txId"`
	DecisionRef         string   `json:"decisionRef,omitempty"`
	DecidedByMSP        string   `json:"decidedByMsp,omitempty"`
	DecidedAt           string   `json:"decidedAt,omitempty"`
	DocType             string   `json:"docType"`
	ContractVersion     string   `json:"contractVersion"`
}

// AssessmentInput is the closed payload the off-chain engine submits. Unknown
// fields are rejected, so a field that should never reach the ledger becomes a
// hard error instead of a silent write.
type AssessmentInput struct {
	AssessmentID        string   `json:"assessmentId"`
	WorkerHash          string   `json:"workerHash"`
	FeatureSetVersion   string   `json:"featureSetVersion"`
	ModelVersion        string   `json:"modelVersion"`
	PolicyVersion       string   `json:"policyVersion"`
	FeatureDigest       string   `json:"featureDigest"`
	ObservationStart    string   `json:"observationStart"`
	ObservationEnd      string   `json:"observationEnd"`
	RequestedLoanPaise  string   `json:"requestedLoanPaise"`
	RequestedTenureDays int64    `json:"requestedTenureDays"`
	GAIThousandths      int64    `json:"gaiThousandths"`
	AffordabilityBand   string   `json:"affordabilityBand"`
	CapacityBandPerCapita string `json:"capacityBandPerCapita"`
	EvidenceGrade       string   `json:"evidenceGrade"`
	Routing             string   `json:"routing"`
	Flags               []string `json:"flags"`
	ReasonCodes         []string `json:"reasonCodes"`
	CreatedAt           string   `json:"createdAt"`
}

var (
	allowedBands = map[string]bool{
		"C1_STRONG": true, "C2_ADEQUATE": true, "C3_TIGHT": true,
		"C4_STRETCHED": true, "C5_NOT_SERVICEABLE": true,
	}
	allowedGrades = map[string]bool{"E1": true, "E2": true, "E3": true, "E4": true}
	allowedRouting = map[string]bool{
		"PROCEED_TO_LENDER_UNDERWRITING":       true,
		"MANUAL_REVIEW_RECOMMENDED":            true,
		"MANUAL_REVIEW_REQUIRED_DATA_QUALITY":  true,
		"INSUFFICIENT_EVIDENCE_MANUAL_REVIEW":  true,
	}
)

// ---------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------

func requireNonEmpty(field, value string) error {
	if strings.TrimSpace(value) == "" {
		return fmt.Errorf("%s must not be empty", field)
	}
	return nil
}

// isHex64 accepts only a lowercase or uppercase 64-character hex digest.
func isHex64(field, value string) error {
	if len(value) != 64 {
		return fmt.Errorf("%s must be a 64-character sha256 hex digest", field)
	}
	if _, err := hex.DecodeString(value); err != nil {
		return fmt.Errorf("%s must be hexadecimal", field)
	}
	return nil
}

// parseAmountPaise accepts a non-negative integer string of paise. Rejects
// signs, exponents and decimals so two peers can never round differently.
func parseAmountPaise(field, value string) (int64, error) {
	if strings.TrimSpace(value) == "" {
		return 0, fmt.Errorf("%s must not be empty", field)
	}
	if strings.ContainsAny(value, "+-.eE") {
		return 0, fmt.Errorf("%s must be a plain non-negative integer of paise", field)
	}
	amount, err := strconv.ParseInt(value, 10, 64)
	if err != nil {
		return 0, fmt.Errorf("%s is not a valid integer: %v", field, err)
	}
	if amount < 0 {
		return 0, fmt.Errorf("%s must not be negative", field)
	}
	return amount, nil
}

// requireCallerMSP reads the invoking identity's MSP. Chaincode enforces this
// itself rather than trusting the gateway.
func requireCallerMSP(ctx contractapi.TransactionContextInterface, allowed ...string) (string, error) {
	identity := ctx.GetClientIdentity()
	if identity == nil {
		return "", fmt.Errorf("caller identity unavailable")
	}
	mspID, err := identity.GetMSPID()
	if err != nil {
		return "", fmt.Errorf("caller identity unavailable: %v", err)
	}
	if len(allowed) == 0 {
		return mspID, nil
	}
	for _, a := range allowed {
		if a == mspID {
			return mspID, nil
		}
	}
	return "", fmt.Errorf("caller MSP %q is not authorised for this operation", mspID)
}

// canonicalJSON sorts keys so a digest is identical on every peer.
func canonicalJSON(v any) ([]byte, error) {
	raw, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	var generic any
	if err := json.Unmarshal(raw, &generic); err != nil {
		return nil, err
	}
	return json.Marshal(sortKeys(generic))
}

func sortKeys(v any) any {
	switch t := v.(type) {
	case map[string]any:
		keys := make([]string, 0, len(t))
		for k := range t {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		ordered := make(map[string]any, len(t))
		for _, k := range keys {
			ordered[k] = sortKeys(t[k])
		}
		return ordered
	case []any:
		out := make([]any, len(t))
		for i, item := range t {
			out[i] = sortKeys(item)
		}
		return out
	default:
		return v
	}
}

func recordKey(assessmentID string) string { return "assessment~" + assessmentID }

// ---------------------------------------------------------------------------
// transactions
// ---------------------------------------------------------------------------

// RecordAssessment anchors one evidence pack. Idempotent on assessmentId: the
// same payload twice is a no-op, a different payload under the same id is an
// error.
func (c *GigWalaContract) RecordAssessment(ctx contractapi.TransactionContextInterface, payload string) (*Assessment, error) {
	if err := requireNonEmpty("payload", payload); err != nil {
		return nil, err
	}

	assessorMSP, err := requireCallerMSP(ctx)
	if err != nil {
		return nil, err
	}

	decoder := json.NewDecoder(strings.NewReader(payload))
	decoder.DisallowUnknownFields()
	var in AssessmentInput
	if err := decoder.Decode(&in); err != nil {
		return nil, fmt.Errorf("payload rejected: %v (on-chain records carry hashes, versions and codes only)", err)
	}

	if err := validateInput(&in); err != nil {
		return nil, err
	}

	loanPaise, err := parseAmountPaise("requestedLoanPaise", in.RequestedLoanPaise)
	if err != nil {
		return nil, err
	}

	// Optional: clients that predate 1.1.0 omit it, and the conservative band
	// stands in for both ends.
	bandPerCapita := in.CapacityBandPerCapita
	if bandPerCapita == "" {
		bandPerCapita = in.AffordabilityBand
	}

	record := &Assessment{
		AssessmentID:        in.AssessmentID,
		WorkerHash:          in.WorkerHash,
		FeatureSetVersion:   in.FeatureSetVersion,
		ModelVersion:        in.ModelVersion,
		PolicyVersion:       in.PolicyVersion,
		FeatureDigest:       in.FeatureDigest,
		ObservationStart:    in.ObservationStart,
		ObservationEnd:      in.ObservationEnd,
		RequestedLoanPaise:  loanPaise,
		RequestedTenureDays: in.RequestedTenureDays,
		GAIThousandths:      in.GAIThousandths,
		AffordabilityBand:   in.AffordabilityBand,
		CapacityBandPerCapita: bandPerCapita,
		EvidenceGrade:       in.EvidenceGrade,
		Routing:             in.Routing,
		Flags:               sortedCopy(in.Flags),
		ReasonCodes:         sortedCopy(in.ReasonCodes),
		CreatedAt:           in.CreatedAt,
		AssessorMSP:         assessorMSP,
		TxID:                ctx.GetStub().GetTxID(),
		DocType:             DocTypeAssessment,
		ContractVersion:     ContractVersion,
	}

	key := recordKey(in.AssessmentID)
	existing, err := ctx.GetStub().GetState(key)
	if err != nil {
		return nil, fmt.Errorf("read state: %v", err)
	}
	if existing != nil {
		var prior Assessment
		if err := json.Unmarshal(existing, &prior); err != nil {
			return nil, fmt.Errorf("corrupt existing record: %v", err)
		}
		if prior.FeatureDigest == record.FeatureDigest && prior.PolicyVersion == record.PolicyVersion {
			return &prior, nil // idempotent replay
		}
		return nil, fmt.Errorf("assessment %s already anchored with a different digest", in.AssessmentID)
	}

	encoded, err := json.Marshal(record)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState(key, encoded); err != nil {
		return nil, fmt.Errorf("write state: %v", err)
	}

	indexKey, err := ctx.GetStub().CreateCompositeKey(assessmentIndex, []string{record.WorkerHash, record.AssessmentID})
	if err != nil {
		return nil, fmt.Errorf("composite key: %v", err)
	}
	if err := ctx.GetStub().PutState(indexKey, []byte{0x00}); err != nil {
		return nil, fmt.Errorf("write index: %v", err)
	}

	event := map[string]any{
		"assessmentId":      record.AssessmentID,
		"workerHash":        record.WorkerHash,
		"featureDigest":     record.FeatureDigest,
		"affordabilityBand": record.AffordabilityBand,
		"evidenceGrade":     record.EvidenceGrade,
		"routing":           record.Routing,
	}
	eventBytes, err := canonicalJSON(event)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().SetEvent(eventAnchored, eventBytes); err != nil {
		return nil, fmt.Errorf("emit event: %v", err)
	}
	return record, nil
}

// ReadAssessment returns one anchored pack.
func (c *GigWalaContract) ReadAssessment(ctx contractapi.TransactionContextInterface, assessmentID string) (*Assessment, error) {
	if err := requireNonEmpty("assessmentId", assessmentID); err != nil {
		return nil, err
	}
	if _, err := requireCallerMSP(ctx); err != nil {
		return nil, err
	}
	raw, err := ctx.GetStub().GetState(recordKey(assessmentID))
	if err != nil {
		return nil, fmt.Errorf("read state: %v", err)
	}
	if raw == nil {
		return nil, fmt.Errorf("assessment %s not found", assessmentID)
	}
	var record Assessment
	if err := json.Unmarshal(raw, &record); err != nil {
		return nil, fmt.Errorf("corrupt record: %v", err)
	}
	return &record, nil
}

// QueryByWorkerHash lists every assessment anchored for one salted worker hash.
func (c *GigWalaContract) QueryByWorkerHash(ctx contractapi.TransactionContextInterface, workerHash string) ([]*Assessment, error) {
	if err := isHex64("workerHash", workerHash); err != nil {
		return nil, err
	}
	if _, err := requireCallerMSP(ctx); err != nil {
		return nil, err
	}
	iterator, err := ctx.GetStub().GetStateByPartialCompositeKey(assessmentIndex, []string{workerHash})
	if err != nil {
		return nil, fmt.Errorf("range query: %v", err)
	}
	defer iterator.Close()

	results := []*Assessment{}
	for iterator.HasNext() {
		item, err := iterator.Next()
		if err != nil {
			return nil, fmt.Errorf("iterate: %v", err)
		}
		_, parts, err := ctx.GetStub().SplitCompositeKey(item.Key)
		if err != nil || len(parts) < 2 {
			continue
		}
		raw, err := ctx.GetStub().GetState(recordKey(parts[1]))
		if err != nil || raw == nil {
			continue
		}
		var record Assessment
		if err := json.Unmarshal(raw, &record); err != nil {
			continue
		}
		results = append(results, &record)
	}
	return results, nil
}

// RecordDecisionReference anchors the lender's own decision reference. GigWala
// never records the decision itself, only that one was taken and where to find
// it, so the underwriting call stays provably with the lender.
func (c *GigWalaContract) RecordDecisionReference(
	ctx contractapi.TransactionContextInterface,
	assessmentID, decisionRef, decidedAt string,
) (*Assessment, error) {
	if err := requireNonEmpty("assessmentId", assessmentID); err != nil {
		return nil, err
	}
	if err := requireNonEmpty("decisionRef", decisionRef); err != nil {
		return nil, err
	}
	if err := requireNonEmpty("decidedAt", decidedAt); err != nil {
		return nil, err
	}
	mspID, err := requireCallerMSP(ctx)
	if err != nil {
		return nil, err
	}

	raw, err := ctx.GetStub().GetState(recordKey(assessmentID))
	if err != nil {
		return nil, fmt.Errorf("read state: %v", err)
	}
	if raw == nil {
		return nil, fmt.Errorf("assessment %s not found", assessmentID)
	}
	var record Assessment
	if err := json.Unmarshal(raw, &record); err != nil {
		return nil, fmt.Errorf("corrupt record: %v", err)
	}
	if record.DecisionRef != "" {
		return nil, fmt.Errorf("assessment %s already carries decision reference %s", assessmentID, record.DecisionRef)
	}
	// Separation of duties, enforced here rather than left to the gateway: the
	// organisation that produced the evidence cannot also anchor the lending
	// decision taken on it.
	if mspID == record.AssessorMSP {
		return nil, fmt.Errorf("caller MSP %q produced this assessment and may not anchor the decision on it", mspID)
	}

	record.DecisionRef = decisionRef
	record.DecidedByMSP = mspID
	record.DecidedAt = decidedAt

	encoded, err := json.Marshal(record)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState(recordKey(assessmentID), encoded); err != nil {
		return nil, fmt.Errorf("write state: %v", err)
	}
	eventBytes, err := canonicalJSON(map[string]any{
		"assessmentId": record.AssessmentID,
		"decisionRef":  record.DecisionRef,
		"decidedByMsp": record.DecidedByMSP,
	})
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().SetEvent(eventDecision, eventBytes); err != nil {
		return nil, fmt.Errorf("emit event: %v", err)
	}
	return &record, nil
}

// GetContractVersion reports the state schema version this contract writes.
func (c *GigWalaContract) GetContractVersion(ctx contractapi.TransactionContextInterface) (string, error) {
	return ContractVersion, nil
}

// ---------------------------------------------------------------------------
// Hyperledger Fabric Private Data Collections (PDC)
// Distinct from off-chain KeyDB caching: transient inputs never reach the
// Orderer or public ledger state; peers endorse and store private bytes inside
// collection-level KeyDB/StateDB scoped by collections_config.json MSP rules.
// ---------------------------------------------------------------------------

// PrivateEvidenceMetadata is stored ONLY inside AssessmentEvidencePrivate (Org1MSP only).
type PrivateEvidenceMetadata struct {
	AssessmentID        string `json:"assessmentId"`
	WorkerHash          string `json:"workerHash"`
	ReconciliationState string `json:"reconciliationStatus"`
	VerifiedShareBps    int64  `json:"verifiedShareBps"`
	EvidenceSource      string `json:"evidenceSource"`
	ProvenanceDigest    string `json:"provenanceDigest"`
	AssessorMSP         string `json:"assessorMsp"`
	RecordedAt          string `json:"recordedAt"`
}

// MaskedVaultSummary is returned across authorized orgs (Org1MSP & Org2MSP) from WorkerConsentVault.
type MaskedVaultSummary struct {
	WorkerHash     string `json:"workerHash"`
	MaskedLabel    string `json:"maskedLabel"`
	ConsentVersion string `json:"consentVersion"`
	ConsentGranted bool   `json:"consentGranted"`
	PrivateHashHex string `json:"privateHashHex"`
}

// RecordPrivateAssessmentEvidence stores sensitive verification provenance in
// AssessmentEvidencePrivate via Fabric TransientMap ("evidence_metadata").
// Only Assessor MSP (Org1MSP / GigWalaAssessorMSP) can write or read this collection.
func (c *GigWalaContract) RecordPrivateAssessmentEvidence(
	ctx contractapi.TransactionContextInterface,
	assessmentID string,
) (string, error) {
	if err := requireNonEmpty("assessmentId", assessmentID); err != nil {
		return "", err
	}
	mspID, err := requireCallerMSP(ctx, "Org1MSP", "GigWalaAssessorMSP")
	if err != nil {
		return "", err
	}

	transient, err := ctx.GetStub().GetTransient()
	if err != nil {
		return "", fmt.Errorf("read transient map: %v", err)
	}
	rawEvidence, ok := transient["evidence_metadata"]
	if !ok || len(rawEvidence) == 0 {
		return "", fmt.Errorf("transient key 'evidence_metadata' is required for PDC storage")
	}

	var meta PrivateEvidenceMetadata
	if err := json.Unmarshal(rawEvidence, &meta); err != nil {
		return "", fmt.Errorf("invalid evidence_metadata JSON: %v", err)
	}
	if meta.AssessmentID != "" && meta.AssessmentID != assessmentID {
		return "", fmt.Errorf("transient assessmentId %q does not match argument %q", meta.AssessmentID, assessmentID)
	}
	meta.AssessmentID = assessmentID
	meta.AssessorMSP = mspID

	encoded, err := json.Marshal(meta)
	if err != nil {
		return "", err
	}
	if err := ctx.GetStub().PutPrivateData(CollectionEvidencePrivate, assessmentID, encoded); err != nil {
		return "", fmt.Errorf("put private evidence (%s): %v", CollectionEvidencePrivate, err)
	}

	sum := sha256.Sum256(encoded)
	pdcHash := hex.EncodeToString(sum[:])

	// Optional identity/consent vault transient record for Org1MSP + Org2MSP masked queries
	if vaultBytes, hasVault := transient["identity_vault"]; hasVault && len(vaultBytes) > 0 && meta.WorkerHash != "" {
		if err := ctx.GetStub().PutPrivateData(CollectionConsentVault, meta.WorkerHash, vaultBytes); err != nil {
			return "", fmt.Errorf("put consent vault (%s): %v", CollectionConsentVault, err)
		}
	}

	if err := ctx.GetStub().SetEvent(eventPrivateEvidence, []byte(pdcHash)); err != nil {
		return "", fmt.Errorf("emit private evidence event: %v", err)
	}
	return pdcHash, nil
}

// ReadPrivateAssessmentEvidence retrieves private evidence metadata from AssessmentEvidencePrivate.
// Restricted to Assessor MSP (Org1MSP / GigWalaAssessorMSP).
func (c *GigWalaContract) ReadPrivateAssessmentEvidence(
	ctx contractapi.TransactionContextInterface,
	assessmentID string,
) (*PrivateEvidenceMetadata, error) {
	if err := requireNonEmpty("assessmentId", assessmentID); err != nil {
		return nil, err
	}
	if _, err := requireCallerMSP(ctx, "Org1MSP", "GigWalaAssessorMSP"); err != nil {
		return nil, err
	}
	raw, err := ctx.GetStub().GetPrivateData(CollectionEvidencePrivate, assessmentID)
	if err != nil {
		return nil, fmt.Errorf("read private evidence: %v", err)
	}
	if len(raw) == 0 {
		return nil, fmt.Errorf("private evidence for %s not found or expired", assessmentID)
	}
	var meta PrivateEvidenceMetadata
	if err := json.Unmarshal(raw, &meta); err != nil {
		return nil, fmt.Errorf("corrupt private evidence: %v", err)
	}
	return &meta, nil
}

// ReadMaskedWorkerVault exposes only masked consent & pseudonymous verification metadata
// from WorkerConsentVault to authorized assessor or lender orgs (never raw PII).
func (c *GigWalaContract) ReadMaskedWorkerVault(
	ctx contractapi.TransactionContextInterface,
	workerHash string,
) (*MaskedVaultSummary, error) {
	if err := isHex64("workerHash", workerHash); err != nil {
		return nil, err
	}
	if _, err := requireCallerMSP(ctx, "Org1MSP", "Org2MSP", "GigWalaAssessorMSP", "LenderBankMSP", "CitiLenderMSP"); err != nil {
		return nil, err
	}
	raw, err := ctx.GetStub().GetPrivateData(CollectionConsentVault, workerHash)
	if err != nil {
		return nil, fmt.Errorf("read consent vault: %v", err)
	}
	if len(raw) == 0 {
		return nil, fmt.Errorf("vault record for workerHash %s not found", workerHash)
	}
	var vault struct {
		DisplayInitials string `json:"displayInitials"`
		ConsentVersion  string `json:"consentVersion"`
		ConsentGranted  bool   `json:"consentGranted"`
	}
	if err := json.Unmarshal(raw, &vault); err != nil {
		return nil, fmt.Errorf("corrupt consent vault payload: %v", err)
	}
	hashBytes, err := ctx.GetStub().GetPrivateDataHash(CollectionConsentVault, workerHash)
	hashHex := ""
	if err == nil && len(hashBytes) > 0 {
		hashHex = hex.EncodeToString(hashBytes)
	}
	masked := "W***"
	if len(vault.DisplayInitials) > 0 {
		masked = vault.DisplayInitials[:1] + "***"
	}
	return &MaskedVaultSummary{
		WorkerHash:     workerHash,
		MaskedLabel:    masked,
		ConsentVersion: vault.ConsentVersion,
		ConsentGranted: vault.ConsentGranted,
		PrivateHashHex: hashHex,
	}, nil
}

func validateInput(in *AssessmentInput) error {
	checks := []struct{ field, value string }{
		{"assessmentId", in.AssessmentID},
		{"workerHash", in.WorkerHash},
		{"featureSetVersion", in.FeatureSetVersion},
		{"modelVersion", in.ModelVersion},
		{"policyVersion", in.PolicyVersion},
		{"featureDigest", in.FeatureDigest},
		{"observationStart", in.ObservationStart},
		{"observationEnd", in.ObservationEnd},
		{"affordabilityBand", in.AffordabilityBand},
		{"evidenceGrade", in.EvidenceGrade},
		{"routing", in.Routing},
		{"createdAt", in.CreatedAt},
	}
	for _, chk := range checks {
		if err := requireNonEmpty(chk.field, chk.value); err != nil {
			return err
		}
	}
	if err := isHex64("workerHash", in.WorkerHash); err != nil {
		return err
	}
	if err := isHex64("featureDigest", in.FeatureDigest); err != nil {
		return err
	}
	if !allowedBands[in.AffordabilityBand] {
		return fmt.Errorf("affordabilityBand %q is not a known band", in.AffordabilityBand)
	}
	if in.CapacityBandPerCapita != "" && !allowedBands[in.CapacityBandPerCapita] {
		return fmt.Errorf("capacityBandPerCapita %q is not a known band", in.CapacityBandPerCapita)
	}
	if !allowedGrades[in.EvidenceGrade] {
		return fmt.Errorf("evidenceGrade %q is not a known grade", in.EvidenceGrade)
	}
	if !allowedRouting[in.Routing] {
		return fmt.Errorf("routing %q is not a known routing value", in.Routing)
	}
	if in.GAIThousandths < 0 || in.GAIThousandths > 100000 {
		return fmt.Errorf("gaiThousandths must be between 0 and 100000")
	}
	if in.RequestedTenureDays <= 0 {
		return fmt.Errorf("requestedTenureDays must be positive")
	}
	if in.ObservationEnd < in.ObservationStart {
		return fmt.Errorf("observationEnd precedes observationStart")
	}
	return nil
}

func sortedCopy(in []string) []string {
	if in == nil {
		return []string{}
	}
	out := make([]string, len(in))
	copy(out, in)
	sort.Strings(out)
	return out
}

func main() {
	contract := new(GigWalaContract)
	contract.Name = "GigWalaAssessmentRegistry"
	contract.Info.Version = ContractVersion
	chaincode, err := contractapi.NewChaincode(contract)
	if err != nil {
		panic(fmt.Sprintf("create chaincode: %v", err))
	}
	if err := chaincode.Start(); err != nil {
		panic(fmt.Sprintf("start chaincode: %v", err))
	}
}

// digestOf is used by tests and by callers that want to re-derive a digest.
func digestOf(v any) (string, error) {
	canonical, err := canonicalJSON(v)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(canonical)
	return hex.EncodeToString(sum[:]), nil
}
