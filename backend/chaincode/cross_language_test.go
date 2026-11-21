package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func bytesReader(b []byte) *bytes.Reader { return bytes.NewReader(b) }

// The Python engine emits this fixture (scripts/emit_chaincode_fixture.py).
// If either half changes the payload shape, this test fails.
const goldenPath = "../tests/fixtures/chaincode_input.json"

func loadGolden(t *testing.T) []byte {
	t.Helper()
	raw, err := os.ReadFile(filepath.Clean(goldenPath))
	if err != nil {
		t.Fatalf("read golden fixture: %v", err)
	}
	return raw
}

func TestGoldenPayloadPassesStrictDecoding(t *testing.T) {
	raw := loadGolden(t)

	decoder := json.NewDecoder(bytesReader(raw))
	decoder.DisallowUnknownFields()
	var in AssessmentInput
	if err := decoder.Decode(&in); err != nil {
		t.Fatalf("the engine's payload is rejected by the contract: %v", err)
	}
	if err := validateInput(&in); err != nil {
		t.Fatalf("the engine's payload fails contract validation: %v", err)
	}
	if in.CapacityBandPerCapita == "" {
		t.Fatal("the engine must emit capacityBandPerCapita")
	}
}

func TestGoldenPayloadAnchorsEndToEnd(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	record, err := c.RecordAssessment(ctx, string(loadGolden(t)))
	if err != nil {
		t.Fatalf("anchor the engine's own payload: %v", err)
	}
	if record.ContractVersion != ContractVersion {
		t.Fatalf("record stamped %q, want %q", record.ContractVersion, ContractVersion)
	}
	if record.CapacityBandPerCapita == "" {
		t.Fatal("capacity band per capita not persisted")
	}
	if record.AssessorMSP != assessorMSP {
		t.Fatalf("assessor not recorded: %q", record.AssessorMSP)
	}
}

func TestCapacityBandPerCapitaIsOptionalForOldClients(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	raw := payload(t, func(m map[string]any) { delete(m, "capacityBandPerCapita") })
	record, err := c.RecordAssessment(ctx, raw)
	if err != nil {
		t.Fatalf("a 1.0.0-shaped payload should still be accepted: %v", err)
	}
	if record.CapacityBandPerCapita != record.AffordabilityBand {
		t.Fatalf("missing per-capita band should fall back to the conservative one, got %q",
			record.CapacityBandPerCapita)
	}
}

func TestUnknownBandPerCapitaIsRejected(t *testing.T) {
	c := new(GigWalaContract)
	ctx, _ := newCtx(t, assessorMSP)

	_, err := c.RecordAssessment(ctx, payload(t, func(m map[string]any) {
		m["capacityBandPerCapita"] = "C9_MADE_UP"
	}))
	if err == nil {
		t.Fatal("expected an unknown per-capita band to be rejected")
	}
}
