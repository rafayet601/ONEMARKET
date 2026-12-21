package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"testing"

	"onemarket/go/common/canonjson"
)

func TestDuplicateExecution(t *testing.T) {
	var c config
	if err := json.Unmarshal(scenario, &c); err != nil {
		t.Fatal(err)
	}
	golden, err := os.ReadFile("../../tests/fixtures/duplicate-execution.json")
	if err != nil {
		t.Fatal(err)
	}
	for range 3 {
		got, err := generate(c)
		if err != nil || !bytes.Equal(got, golden) {
			t.Fatalf("fixture drift: %x, %v", sha256.Sum256(got), err)
		}
	}
	if _, err := canonjson.ParseCanonical(golden); err != nil {
		t.Fatal(err)
	}
	var f struct {
		Inputs  []json.RawMessage `json:"input_commands"`
		Journal []json.RawMessage `json:"expected_event_journal"`
		State   json.RawMessage   `json:"expected_state"`
		Hash    string            `json:"expected_state_hash"`
		Counts  map[string]int64  `json:"expected_reconciliation"`
	}
	if err := json.Unmarshal(golden, &f); err != nil {
		t.Fatal(err)
	}
	if len(f.Inputs) != 2 || len(f.Journal) != 1 || !bytes.Equal(f.Inputs[0], f.Inputs[1]) || !bytes.Equal(f.Inputs[0], f.Journal[0]) {
		t.Fatal("duplicate delivery must produce a single execution")
	}
	var state struct{ Executions []json.RawMessage }
	if err := json.Unmarshal(f.State, &state); err != nil || len(state.Executions) != 1 || !bytes.Equal(state.Executions[0], f.Journal[0]) || fmt.Sprintf("%x", sha256.Sum256(f.State)) != f.Hash {
		t.Fatal("state mismatch")
	}
	if f.Counts["deliveries"] != 2 || f.Counts["duplicates"] != 1 || f.Counts["executions"] != 1 || f.Counts["qty_units"] != 74 {
		t.Fatal(f.Counts)
	}
	c.Seed++
	if alt, err := generate(c); err != nil || bytes.Equal(alt, golden) {
		t.Fatal("seed must change output", err)
	}
	c.MaxPrice = c.MinPrice - 1
	if _, err := generate(c); err == nil {
		t.Fatal("invalid price interval accepted")
	}
}

func TestRuleReference(t *testing.T) {
	var c config
	if err := json.Unmarshal(scenario, &c); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile("../../contracts/events/test-vectors/rule-pack.v1.json")
	if err != nil {
		t.Fatal(err)
	}
	var rules struct {
		Packs []struct {
			Canonical string
			Pack      struct{ Name string }
		}
	}
	if err := json.Unmarshal(raw, &rules); err != nil {
		t.Fatal(err)
	}
	for _, r := range rules.Packs {
		if r.Pack.Name == "syn-market-base" && fmt.Sprintf("sha256:%x", sha256.Sum256([]byte(r.Canonical))) == c.RuleID {
			return
		}
	}
	t.Fatal("fixture must reference the synthetic base pack")
}
