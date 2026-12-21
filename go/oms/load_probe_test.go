package oms

import (
	"encoding/json"
	"fmt"
	"os"
	"testing"
	"time"

	"onemarket/go/internal/runenv"
)

// This probe lives in the test binary so the private risk worker never needs
// a benchmark mode in the broker. Deadlines are independent of completions.
func TestOpenLoopRisk(t *testing.T) {
	emit := os.Getenv("ONEMARKET_PROBE") == "samples"
	if emit {
		if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
			t.Fatal(err)
		}
	} else {
		t.Setenv("ONEMARKET_ENV", "SIM")
	}
	const count = 2000
	for _, scenario := range []struct {
		name, want  string
		rate, burst int64
	}{
		{"oms_risk", "ROUTED", 20000, 1},
		{"oms_warm", "ROUTED", 20000, 1},
		{"opening_burst", "ROUTED", 20000, 50},
		{"risk_reject", "INSUFFICIENT_CASH", 100000, 1},
		{"reconnect_retry", "ROUTED", 100000, 1},
		{"risk_outage", "RISK_UNAVAILABLE", 100000, 1},
	} {
		b := loadBatch(t)
		controls := b.Controls
		controls.DataValid = false
		controls.RiskAvailable = scenario.name != "risk_outage"
		qs := make([]Request, count)
		samples := make([][3]int64, count)
		accounts := make(map[string]Balance)
		for i := range qs {
			q := b.Requests[1]
			q.Account = fmt.Sprintf("client%d", i)
			if scenario.name == "reconnect_retry" {
				q.Account = "reconnecting"
			}
			accounts[q.Account] = b.Accounts["A"]
			if scenario.name == "risk_reject" {
				accounts[q.Account] = Balance{}
			}
			qs[i] = q
			samples[i][0] = int64(i) / scenario.burst * scenario.burst * int64(time.Second) / scenario.rate
		}
		if scenario.name == "oms_warm" {
			accounts["warmup"] = b.Accounts["A"]
		}
		s, err := New(b.Date, b.Rules, accounts)
		if err != nil {
			t.Fatal(err)
		}
		s.SetControls(controls)
		for client := range accounts {
			s.Enable(client, true)
		}
		gate := &batchGate{binary: "../../build/release/cpp/risk_gateway/risk-gateway"}
		defer gate.abort()
		s.gate = s.gateway(gate)
		var warmup int
		var setupNS int64
		if scenario.name == "oms_warm" {
			q := qs[0]
			q.Account = "warmup"
			start := time.Now()
			if first := s.Submit(q); first.Order != 1 || first.Status != "ROUTED" {
				t.Fatal(first)
			}
			setupNS = time.Since(start).Nanoseconds()
			warmup = 1
		}
		epoch := time.Now()
		for i, q := range qs {
			row := &samples[i]
			for time.Since(epoch).Nanoseconds() < row[0] {
			}
			row[1] = time.Since(epoch).Nanoseconds()
			if err = s.Advance(row[0]); err != nil {
				t.Fatal(err)
			}
			d := s.Submit(q)
			row[2] = time.Since(epoch).Nanoseconds()
			expected := int64(0)
			if scenario.want == "ROUTED" {
				expected = int64(i+warmup) + 1
			}
			if scenario.name == "reconnect_retry" {
				expected = 1
			}
			if d.Status != scenario.want || d.Order != expected || d.RuleID != s.ruleID {
				t.Fatal(scenario.name, i, d)
			}
		}
		if err = gate.finish(); err != nil {
			t.Fatal(err)
		}
		routed := 0
		if scenario.want == "ROUTED" {
			routed = len(accounts)
		}
		if gate.sequence != routed || len(s.orders) != routed || len(s.receipts) != len(accounts) || s.Reconcile(false) != nil {
			t.Fatal("wrong order, hold, receipt or gateway count", scenario.name)
		}
		if emit {
			raw, err := json.Marshal(samples)
			if err != nil {
				t.Fatal(err)
			}
			fmt.Printf("SAMPLES %s %d %d %d %d %s\n", scenario.name, scenario.rate, scenario.burst, routed-warmup, setupNS, raw)
		}
	}
}
