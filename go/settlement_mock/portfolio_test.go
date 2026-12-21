package settlement

import (
	"bytes"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"onemarket/go/internal/reference"
	"onemarket/go/oms"
)

const portfolioOpening = "../../tests/fixtures/sim/portfolio.json"
const portfolioScenarioPath = "../../tests/fixtures/posttrade/continuous.json"

// Build the public two-wave scenario from instructions. Deliberately reuse
// order IDs across lanes and retry the initial buy after its partial fill.
func closedTwoLanes(t *testing.T) (string, portfolioScenario) {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	const bin = "../../build/release/cpp"
	if _, err := os.Stat(bin + "/exchange_sim/continuous-book"); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	var cfg oms.PortfolioConfig
	var c portfolioScenario
	if _, err := reference.Read(portfolioOpening, &cfg); err != nil {
		t.Fatal(err)
	}
	if _, err := reference.Read(portfolioScenarioPath, &c); err != nil {
		t.Fatal(err)
	}
	a, b := cfg.Instruments[0], cfg.Instruments[1]
	order := func(account, key string, id int64, side string, qty int64) oms.Instruction {
		return oms.Instruction{Account: account, Key: key, Instrument: id, Action: side, Price: 1000, Qty: qty}
	}
	first := order("A", "buy-a", a, "BUY", 60)
	waves := []oms.Wave{
		{Requests: []oms.Instruction{first, order("A", "double-spend", b, "BUY", 60),
			order("B", "wrong-symbol", b, "SELL", 20), order("B", "partial", a, "SELL", 20)}},
		{Close: true, Requests: []oms.Instruction{first,
			{Account: "A", Key: "cancel-a", Instrument: a, Action: "CANCEL", Target: 1},
			order("A", "buy-b", b, "BUY", 60), order("C", "sell-b", b, "SELL", 60)}},
	}
	archive := filepath.Join(t.TempDir(), "portfolio")
	var head string
	if err := oms.RunContinuous(archive, "../../tests/fixtures/sim", bin, cfg, "GENESIS", waves, func(ack oms.Acknowledgement) error {
		head = ack.Head
		return nil
	}); err != nil || head != c.Head {
		t.Fatal(err, head)
	}
	return archive, c
}

func TestContinuousGrossReplay(t *testing.T) {
	archive, c := closedTwoLanes(t)
	run := func(path string) ([]byte, error) {
		return RunPortfolio("../..", portfolioOpening, archive, c.Head, path)
	}
	first, err := run(portfolioScenarioPath)
	if err != nil {
		t.Fatal(err)
	}
	again, err := run(portfolioScenarioPath)
	if err != nil || !bytes.Equal(first, again) {
		t.Fatal("portfolio replay", err)
	}
	var out portfolioResult
	if err := json.Unmarshal(first, &out); err != nil {
		t.Fatal(err)
	}
	l := out.State.Ledger
	if out.Hash != "dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998" ||
		!l.Reconciled || l.Settled != 2 || len(l.Obligations) != 2 || l.Obligations[0].Due != "2026-12-15" ||
		l.Obligations[1].Due != "2026-12-16" || l.Obligations[1].Seller != "C" ||
		l.Positions[0].Settled != 20000 || l.Positions[0].Holdings[0].Settled != 20 ||
		l.Positions[0].Holdings[1].Settled != 60 {
		t.Fatal(out)
	}
	for name, modify := range map[string]func(*portfolioScenario){
		"wrong head":        func(s *portfolioScenario) { s.Head = "changed" },
		"wrong rules":       func(s *portfolioScenario) { s.Settlement = "changed" },
		"leg amount":        func(s *portfolioScenario) { s.Receipts[2].Cash++ },
		"wrong due":         func(s *portfolioScenario) { s.Receipts[3].Date = "2026-12-15" },
		"unknown execution": func(s *portfolioScenario) { s.Receipts[3].TradeID = "unknown" },
		"conflicting duplicate": func(s *portfolioScenario) {
			s.Receipts = append(s.Receipts, s.Receipts[0])
			s.Receipts[0].Result = "FAILED"
		},
	} {
		t.Run(name, func(t *testing.T) {
			changed := c
			changed.Receipts = slices.Clone(c.Receipts)
			modify(&changed)
			raw, err := reference.Canonical(changed)
			if err != nil {
				t.Fatal(err)
			}
			path := filepath.Join(t.TempDir(), "case.json")
			if err = os.WriteFile(path, raw, 0600); err != nil {
				t.Fatal(err)
			}
			if got, err := run(path); err == nil || got != nil {
				t.Fatal("published invalid report", err)
			}
		})
	}
}

func TestContinuousGrossReadiness(t *testing.T) {
	archive, c := closedTwoLanes(t)
	v, err := oms.VerifyPortfolio("../..", portfolioOpening, archive, c.Head)
	if err != nil {
		t.Fatal(err)
	}
	var pack reference.Pack[Rules]
	if _, err = reference.Read("../../config/rules/syn-gross.r1.json", &pack); err != nil {
		t.Fatal(err)
	}
	failed := slices.Clone(c.Receipts)
	failed[3].Result = "FAILED"
	for _, test := range []struct {
		date    string
		rows    []Receipt
		pending int
		reason  string
	}{
		{"2026-12-15", c.Receipts[:2], 1, ""},
		{c.AsOf, c.Receipts[:3], 0, "MISSING_CONFIRMATION"},
		{c.AsOf, failed, 0, "LEG_FAILED"},
	} {
		s := c
		s.AsOf = test.date
		s.Receipts = append(slices.Clone(test.rows), test.rows[0])
		var l portfolioLedger
		if err = l.build(v, pack.Rules, s); err != nil {
			t.Fatal(err)
		}
		a := l.Positions[0]
		if !l.Reconciled || l.Settled != 1 || l.Pending != test.pending ||
			a.Projected != 20000 || a.Settled != 80000 || a.Holdings[1].Settled != 0 ||
			l.Positions[2].Settled != 0 || l.Positions[2].Holdings[1].Settled != 60 ||
			test.reason != "" && (len(l.Exceptions) != 1 || l.Exceptions[0].Reason != test.reason) {
			t.Fatal(l)
		}
	}
	// Negative control for the independent close comparison.
	v.Records[1].Accounts[0].Shares[1]++
	var mismatch portfolioLedger
	if err = mismatch.build(v, pack.Rules, c); err == nil || mismatch.Reconciled {
		t.Fatal("missed closing discrepancy")
	}
}

func TestContinuousGrossOverflow(t *testing.T) {
	// Each unresolved movement fits independently. Summing A's cash across
	// the two symbols must fail before either sign wraps.
	for _, buy := range []bool{false, true} {
		buyer, seller := "A", "B"
		acquired, prior := []int64{1, 1}, []int64{0, 0}
		if !buy {
			buyer, seller = seller, buyer
			acquired, prior = prior, acquired
		}
		cfg := oms.PortfolioConfig{Instruments: []int64{1, 2}, Accounts: []oms.OpeningAccount{{ID: "A"}}}
		p, s := accounts{"A": {Shares: acquired}}, accounts{"A": {Shares: prior}}
		closed := []oms.AccountState{{Account: "A", Shares: acquired, Reserved: []int64{0, 0}}}
		var l portfolioLedger
		for i, cash := range []int64{math.MaxInt64, 2} {
			id := cfg.Instruments[i]
			l.Obligations = append(l.Obligations, Obligation{Buyer: buyer, Seller: seller, Cash: cash,
				Status: "PENDING", Trade: Trade{Instrument: id, Qty: 1}})
		}
		if err := l.reconcile(cfg, closed, p, s); err == nil || err.Error() != "outstanding cash overflow" || l.Reconciled {
			t.Fatal("missed cross-instrument overflow", err)
		}
	}
}
