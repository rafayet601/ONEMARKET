package settlement

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"onemarket/go/internal/reference"
	"onemarket/go/oms"
)

// Two lane-local order 1s belong to different accounts on opposite sides.
// The first has fills both before and during its amendment wave. The second
// crosses on replacement. Close after retrying a now-retired amendment.
func amendedPortfolio(t *testing.T) (string, portfolioScenario) {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	const bin = "../../build/release/cpp"
	if _, err := os.Stat(bin + "/exchange_sim/continuous-book"); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	var cfg oms.PortfolioConfig
	if _, err := reference.Read(portfolioOpening, &cfg); err != nil {
		t.Fatal(err)
	}
	a, b := cfg.Instruments[0], cfg.Instruments[1]
	amend := oms.Instruction{Account: "A", Key: "raise", Instrument: a, Action: "BUY", Replaces: 1, Price: 1020, Qty: 30}
	waves := []oms.Wave{
		{Requests: []oms.Instruction{
			{Account: "A", Key: "bid", Instrument: a, Action: "BUY", Price: 1000, Qty: 40},
			{Account: "B", Key: "first", Instrument: a, Action: "SELL", Price: 1000, Qty: 10},
			{Account: "C", Key: "ask", Instrument: b, Action: "SELL", Price: 1100, Qty: 40},
			{Account: "A", Key: "lower", Instrument: b, Action: "BUY", Price: 900, Qty: 30},
		}},
		{Requests: []oms.Instruction{
			{Account: "A", Key: "denied", Instrument: a, Action: "BUY", Replaces: 1, Price: 1020, Qty: 100},
			{Account: "B", Key: "second", Instrument: a, Action: "SELL", Price: 1000, Qty: 10},
			{Account: "B", Key: "third", Instrument: a, Action: "SELL", Price: 1010, Qty: 10},
			{Account: "B", Key: "fourth", Instrument: a, Action: "SELL", Price: 1015, Qty: 10},
			amend, amend,
			{Account: "C", Key: "drop", Instrument: b, Action: "SELL", Replaces: 1, Price: 900, Qty: 30},
		}},
		{Close: true, Requests: []oms.Instruction{
			{Account: "A", Key: "cancel", Instrument: a, Action: "CANCEL", Target: 7},
			amend,
		}},
	}
	archive := filepath.Join(t.TempDir(), "portfolio")
	var c portfolioScenario
	if _, err := reference.Read(portfolioScenarioPath, &c); err != nil {
		t.Fatal(err)
	}
	// Reopen the C++ workers from each pinned prefix before appending.
	c.Head = "GENESIS"
	for i, wave := range waves {
		var rec oms.WaveRecord
		if err := oms.RunContinuous(archive, "../../tests/fixtures/sim", bin, cfg, c.Head, []oms.Wave{wave},
			func(ack oms.Acknowledgement) error {
				rec, c.Head = ack.Record, ack.Head
				return nil
			}); err != nil {
			t.Fatal(err)
		}
		d := rec.Decisions
		if i == 1 && (d[0].Status != "INSUFFICIENT_CASH" || d[4].Status != "REPLACED" || d[4].Order != 7 ||
			!d[5].Retry || d[6].Status != "REPLACED" || d[6].Order != 4 || rec.Accounts[0].Held != 10200) {
			t.Fatal("unexpected amendment decisions or residual hold", rec)
		}
		if i == 2 && (d[0].Status != "CANCELED" || !d[1].Retry || rec.Live != 0) {
			t.Fatal("unexpected close", rec)
		}
	}
	c.Receipts = nil
	for _, x := range amendedExecutions {
		c.Receipts = append(c.Receipts,
			Receipt{TradeID: x.id, Leg: "CASH", Date: x.due, Cash: x.cash, Result: "READY"},
			Receipt{TradeID: x.id, Leg: "SECURITIES", Date: x.due, Shares: x.qty, Result: "READY"})
	}
	return archive, c
}

var amendedExecutions = []struct {
	id, due, seller      string
	buy, sell, qty, cash int64
}{
	{"C-123456-2-1", "2026-12-15", "B", 1, 2, 10, 10000},
	{"C-123456-3-1", "2026-12-15", "B", 1, 3, 10, 10000},
	{"C-123456-7-1", "2026-12-15", "B", 7, 4, 10, 10100},
	{"C-123456-7-2", "2026-12-15", "B", 7, 5, 10, 10150},
	{"C-123457-4-1", "2026-12-16", "C", 2, 4, 30, 27000},
}

func TestAmendedGrossReplay(t *testing.T) {
	archive, c := amendedPortfolio(t)
	path := filepath.Join(t.TempDir(), "scenario.json")
	raw, err := reference.Canonical(c)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	run := func() ([]byte, error) { return RunPortfolio("../..", portfolioOpening, archive, c.Head, path) }
	first, err := run()
	if err != nil {
		t.Fatal(err)
	}
	if again, err := run(); err != nil || !bytes.Equal(first, again) {
		t.Fatal("settlement replay diverged", err)
	}
	var out portfolioResult
	if err = json.Unmarshal(first, &out); err != nil {
		t.Fatal(err)
	}
	state, err := reference.Canonical(out.State)
	if err != nil || reference.Hash(state) != out.Hash || out.State.Head != c.Head {
		t.Fatal("unbound settlement", err)
	}
	l := out.State.Ledger
	if !l.Reconciled || l.Settled != len(amendedExecutions) || len(l.Obligations) != l.Settled ||
		l.Pending != 0 || len(l.Exceptions) != 0 || len(l.Positions) != 3 {
		t.Fatal(l)
	}
	for i, want := range amendedExecutions {
		o := l.Obligations[i]
		if o.Trade.ID != want.id || o.Trade.Buy != want.buy || o.Trade.Sell != want.sell ||
			o.Trade.Qty != want.qty || o.Seller != want.seller || o.Buyer != "A" ||
			o.Cash != want.cash || o.Due != want.due || o.Status != "SETTLED" {
			t.Fatal(i, o)
		}
	}
	for i, want := range [][3]int64{{32750, 40, 30}, {40250, 20, 0}, {27000, 0, 30}} {
		p := l.Positions[i]
		if p.Projected != want[0] || p.Settled != want[0] || p.Holdings[0].Settled != want[1] || p.Holdings[1].Settled != want[2] {
			t.Fatal(i, p)
		}
	}
	// A canonical change to the source also fails on the public replay path.
	file := filepath.Join(archive, "00000002.json")
	var rec oms.WaveRecord
	if _, err = reference.Read(file, &rec); err != nil {
		t.Fatal(err)
	}
	rec.Wave.Requests[4].Replaces = 2
	raw, err = reference.Canonical(rec)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(file, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if got, err := run(); err == nil || got != nil {
		t.Fatal("published changed amendment")
	}
}

func TestAmendedGrossEvidence(t *testing.T) {
	archive, c := amendedPortfolio(t)
	v, err := oms.VerifyPortfolio("../..", portfolioOpening, archive, c.Head)
	if err != nil {
		t.Fatal(err)
	}
	var pack reference.Pack[Rules]
	if _, err = reference.Read("../../config/rules/syn-gross.r1.json", &pack); err != nil {
		t.Fatal(err)
	}
	// Mutate after OMS verification to exercise the independent projection.
	original, err := json.Marshal(v.Records[1])
	if err != nil {
		t.Fatal(err)
	}
	for name, alter := range map[string]func(*oms.WaveRecord){
		"missing original": func(r *oms.WaveRecord) { r.Wave.Requests[4].Replaces = 0 },
		"closed original":  func(r *oms.WaveRecord) { r.Wave.Requests[4].Replaces = 2 },
		"wrong owner":      func(r *oms.WaveRecord) { r.Wave.Requests[4].Account = "B" },
		"wrong side":       func(r *oms.WaveRecord) { r.Wave.Requests[4].Action = "SELL" },
		"wrong lane":       func(r *oms.WaveRecord) { r.Wave.Requests[4].Instrument++ },
		"automated":        func(r *oms.WaveRecord) { r.Wave.Requests[4].Automated = true },
		"cancel target":    func(r *oms.WaveRecord) { r.Wave.Requests[4].Target = 1 },
		"ordinary route":   func(r *oms.WaveRecord) { r.Decisions[4].Status = "ROUTED" },
		"reused number":    func(r *oms.WaveRecord) { r.Decisions[4].Order = 1 },
		"false retry":      func(r *oms.WaveRecord) { r.Decisions[4].Retry = true },
		"retired fill":     func(r *oms.WaveRecord) { r.Trades[1].Buy = 1 },
		"future fill":      func(r *oms.WaveRecord) { r.Trades[0].Buy = 7 },
		"wrong ordinal":    func(r *oms.WaveRecord) { r.Trades[1].ID = "C-123456-7-9" },
		"duplicate fill":   func(r *oms.WaveRecord) { r.Trades = append(r.Trades, r.Trades[1]) },
	} {
		t.Run(name, func(t *testing.T) {
			var rec oms.WaveRecord
			if err := json.Unmarshal(original, &rec); err != nil {
				t.Fatal(err)
			}
			alter(&rec)
			v.Records[1] = rec
			var l portfolioLedger
			if err := l.build(v, pack.Rules, c); err == nil || l.Reconciled {
				t.Fatal("accepted invalid order evidence")
			}
		})
	}
}
