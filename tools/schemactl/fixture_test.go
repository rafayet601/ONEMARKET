package main

import (
	"bytes"
	"encoding/json"
	"os"
	"testing"

	"onemarket/go/common/envelope"
	"onemarket/go/common/ids"
)

func TestSyntheticExecutions(t *testing.T) {
	set, err := loadSchemas(contracts)
	if err != nil {
		t.Fatal(err)
	}
	c := checker{set: set}
	compiled := c.compile()
	if len(c.findings) > 0 {
		t.Fatal(c.findings)
	}
	raw, err := os.ReadFile("../../tests/fixtures/duplicate-execution.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Inputs []json.RawMessage `json:"input_commands"`
	}
	if err := json.Unmarshal(raw, &fixture); err != nil || len(fixture.Inputs) != 2 {
		t.Fatal("missing deliveries", err)
	}
	for _, event := range fixture.Inputs {
		name, layer, err := validate(event, true, compiled)
		if err != nil || layer != "" || name != "onemarket.trade.executed.v1" {
			t.Fatal(name, layer, err)
		}
	}
}

// Check the C++ golden events against the Go envelope codec and the complete
// composite schemas. Keep integers intact when reading the pretty-printed file.
func TestSimulatorReport(t *testing.T) {
	set, err := loadSchemas(contracts)
	if err != nil {
		t.Fatal(err)
	}
	c := checker{set: set}
	compiled := c.compile()
	if len(c.findings) > 0 {
		t.Fatal(c.findings)
	}
	raw, err := os.ReadFile("../../tests/fixtures/sim/expected.json")
	if err != nil {
		t.Fatal(err)
	}
	var report struct{ Events []json.RawMessage }
	if err := json.Unmarshal(raw, &report); err != nil || len(report.Events) != 21 {
		t.Fatal("missing events", err)
	}
	key := ids.NewKey(20261212)
	for i, raw := range report.Events {
		value, err := envelope.DecodeBytes(raw, false)
		if err != nil {
			t.Fatal(err)
		}
		e, err := envelope.FromValue(value)
		if err != nil || e.SourceSeq != uint64(i+1) {
			t.Fatal(i, err)
		}
		derived, err := e.WithEventID(key)
		if err != nil || derived.EventID != e.EventID {
			t.Fatal("event identity", i, err)
		}
		b, err := e.Encode()
		if err != nil {
			t.Fatal(err)
		}
		name, layer, err := validate(b, true, compiled)
		if err != nil || layer != "" || name != e.Schema {
			t.Fatal(i, name, layer, err)
		}
	}
}

func TestMarketTicks(t *testing.T) {
	set, err := loadSchemas(contracts)
	if err != nil {
		t.Fatal(err)
	}
	c := checker{set: set}
	compiled := c.compile()
	if len(c.findings) > 0 {
		t.Fatal(c.findings)
	}
	raw, err := os.ReadFile("../../tests/fixtures/md/expected.ndjson")
	if err != nil {
		t.Fatal(err)
	}
	rows := bytes.Split(raw, []byte("\n"))
	if len(rows) != 15 || len(rows[14]) != 0 {
		t.Fatal("expected 14 tick lines")
	}
	key := ids.NewKey(20261212)
	for i, row := range rows[:14] {
		name, layer, err := validate(row, true, compiled)
		if err != nil || layer != "" || name != "onemarket.md.tick.v1" {
			t.Fatal(i, name, layer, err)
		}
		v, err := envelope.DecodeBytes(row, true)
		if err != nil {
			t.Fatal(err)
		}
		e, err := envelope.FromValue(v)
		if err != nil || e.SourceSeq != uint64(i+1) {
			t.Fatal(i, err)
		}
		derived, err := e.WithEventID(key)
		if err != nil || derived.EventID != e.EventID {
			t.Fatal("tick identity", i, err)
		}
	}
}
