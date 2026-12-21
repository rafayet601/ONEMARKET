package oms

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func loadBatch(t testing.TB) Batch {
	data, err := os.ReadFile(fixture + "batch.json")
	if err != nil {
		t.Fatal(err)
	}
	var b Batch
	if err = json.Unmarshal(data, &b); err != nil {
		t.Fatal(err)
	}
	return b
}
func TestBatchRecovery(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	bin := "../../build/release/cpp"
	if _, err := os.Stat(bin + "/risk_gateway/risk-gateway"); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	pack := fixture + "syn-book.r1.json"
	b := loadBatch(t)
	dir := t.TempDir()
	first, err := RunBatch(dir, pack, bin, b)
	if err != nil {
		t.Fatal(err)
	}
	if len(first.Trades) != 1 || first.Decisions[1] != first.Decisions[2] || first.Decisions[3].Status != "INSUFFICIENT_CASH" || first.Balances["A"] != (Balance{Cash: 41000, Shares: 60}) {
		t.Fatal(first)
	}
	again, err := RunBatch(dir, pack, bin, b)
	if err != nil || !reflect.DeepEqual(first, again) {
		t.Fatal("recovery", err)
	}
	b.Rules.Minor++
	if _, err = RunBatch(dir, pack, bin, b); err == nil {
		t.Fatal("mutable intent")
	}
	b.Rules.Minor--
	if err = os.Rename(filepath.Join(dir, "journal"), filepath.Join(dir, "lost")); err != nil {
		t.Fatal(err)
	}
	if _, err = RunBatch(dir, pack, bin, b); err == nil {
		t.Fatal("rerouted after journal loss")
	}
	if _, err = RunBatch(t.TempDir(), pack, "missing", b); err == nil {
		t.Fatal("gateway bypass")
	}
	t.Setenv("ONEMARKET_ENV", "PROD")
	if _, err = RunBatch(t.TempDir(), pack, bin, b); err == nil {
		t.Fatal("environment")
	}
}
func TestGatewayRejects(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	bin := "../../build/release/cpp/risk_gateway/risk-gateway"
	if _, err := os.Stat(bin); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	id := setup(t).ruleID
	for _, args := range []string{"BUY 1000 10 100 20000 5 10 100000 1 9999 0 1 1 1", "SELL 1000 10 100 20000 5 10 100000 1 0 9 1 1 1", "BUY 1000 10 100 20000 5 10 100000 1 10000 0 1 1 0", "BUY 1000 10 100 20000 5 10 100000 1 10000 0 0 1 1"} {
		cmd := exec.Command(bin)
		cmd.Stdin = strings.NewReader(id + " " + args)
		out, err := cmd.Output()
		if err != nil || string(out) != id+" DENY\n" {
			t.Fatal(args, string(out), err)
		}
	}
}
func TestPropertyRisk(t *testing.T) {
	for n := int64(1); n <= 50; n++ {
		b := loadBatch(t)
		b.Rules.Limit = n
		s, err := New(b.Date, b.Rules, b.Accounts)
		if err != nil {
			t.Fatal(err)
		}
		s.SetControls(ready)
		s.Enable("A", true)
		b.Rules.Low = 9999
		q := buy
		q.Price = 100
		q.Qty = 10
		for i := int64(0); i < n; i++ {
			q.Key = fmt.Sprint(i)
			d := s.Submit(q)
			if d.Order == 0 || d.RuleID != s.ruleID || s.Reconcile(false) != nil {
				t.Fatal(d)
			}
		}
		q.Key = "limited"
		if s.Submit(q).Status != "RATE_LIMIT" {
			t.Fatal("rate")
		}
		if s.Advance(s.rules.Window) != nil || s.Advance(0) == nil {
			t.Fatal("clock")
		}
		q.Key = "next"
		if s.Submit(q).Order == 0 {
			t.Fatal("reset")
		}
		s.Enable("A", false)
		q.Key = "disabled"
		if s.Submit(q).Status != "DENIED" {
			t.Fatal("account")
		}
		c := ready
		c.Killed = true
		s.SetControls(c)
		q.Key = "kill"
		if s.Submit(q).Status != "KILLED" {
			t.Fatal("kill")
		}
		if s.Notice(1, "SANCTION") == nil {
			t.Fatal("surveillance mutation")
		}
		_, orders := s.Snapshot()
		for _, o := range orders {
			if s.Notice(o.ID, "EXPIRED") != nil {
				t.Fatal(o)
			}
		}
		if err = s.Reconcile(true); err != nil {
			t.Fatal(err)
		}
	}
}

func TestRouteDisconnect(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	bin, err := filepath.Abs("../../build/release/cpp")
	if err != nil {
		t.Fatal(err)
	}
	fault := filepath.Join(bin, "exchange_sim", "sim-fault-test")
	if _, err = os.Stat(fault); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	inject := t.TempDir()
	if err = os.Mkdir(filepath.Join(inject, "exchange_sim"), 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.Symlink(fault, filepath.Join(inject, "exchange_sim", "exchange-sim")); err != nil {
		t.Fatal(err)
	}
	if err = os.Symlink(filepath.Join(bin, "risk_gateway"), filepath.Join(inject, "risk_gateway")); err != nil {
		t.Fatal(err)
	}
	b := loadBatch(t)
	dir := t.TempDir()
	pack := fixture + "syn-book.r1.json"
	t.Setenv("SIM_TEST_CRASH", "after-mark-6")
	pending, err := RunBatch(dir, pack, inject, b)
	if err == nil || len(pending.Orders) != 2 || pending.Orders[0].Status != "UNKNOWN_PENDING_RECONCILIATION" || pending.Balances["A"].HeldCash != 101000 || pending.Balances["B"].HeldShares != 60 {
		t.Fatal(err, pending)
	}
	recovered, err := RunBatch(dir, pack, bin, b)
	if err != nil || len(recovered.Trades) != 1 || recovered.Balances["A"].Cash != 41000 || recovered.Balances["B"].Shares != 0 {
		t.Fatal(err, recovered)
	}
}

// Each iteration exercises the full risk profile at a different size.
func TestPropertyInvariants(t *testing.T) {
	for qty := int64(10); qty <= 500; qty += 10 {
		b := loadBatch(t)
		b.Accounts["A"] = Balance{Cash: qty * 1000, Shares: qty}
		b.Accounts["B"] = Balance{Shares: qty}
		s, err := New(b.Date, b.Rules, b.Accounts)
		if err != nil {
			t.Fatal(err)
		}
		c := ready
		s.SetControls(c)
		s.Enable("A", true)
		q := Request{"A", "buy", "BUY", b.Rules.Instrument, 1000, qty, true}
		check := func(q Request, status string) {
			d := s.Submit(q)
			if d.Status != status || d.RuleID == "" || d.RuleID != s.ruleID {
				t.Fatal(q, d, status)
			}
			if err := s.Reconcile(false); err != nil {
				t.Fatal(err)
			}
		}
		// RI-03, RI-04, RI-05, RI-08 and RI-09
		invalid := q
		invalid.Price++
		invalid.Key = "tick"
		check(invalid, "INVALID_ORDER")
		ask := q
		ask.Account = "B"
		ask.Side = "SELL"
		check(ask, "DENIED")
		s.Enable("B", true)
		check(ask, "DENIED") // A retry retains the pre-entitlement decision.
		ask.Key = "new-sell"
		c.Killed = true
		s.SetControls(c)
		invalid.Key = "kill"
		check(invalid, "KILLED")
		c.Killed = false
		c.DataValid = false
		s.SetControls(c)
		invalid.Key = "data"
		check(invalid, "STALE_DATA")
		s.SetControls(ready)
		b.Rules.Max = 0
		check(q, "ROUTED")
		// RI-01, RI-02 and RI-06
		q.Key = "more"
		check(q, "INSUFFICIENT_CASH")
		own := ask
		own.Account = "A"
		own.Key = "cross"
		check(own, "SELF_TRADE")
		check(ask, "ROUTED")
		ask.Key = "more"
		check(ask, "INSUFFICIENT_SHARES")
		// RI-10: an alert is never an authorized order disposition.
		if s.Notice(1, "SURVEILLANCE_ALERT") == nil {
			t.Fatal("alert mutated order")
		}
		// RI-07
		tr := Trade{"exchange-sim", date, "match", s.rules.Market, q.Instrument, 1, 2, 1000, qty}
		if ok, err := s.Book(tr); err != nil || !ok {
			t.Fatal(err)
		}
		if err = s.Reconcile(true); err != nil {
			t.Fatal(err)
		}
	}
}

func TestMissingEvidence(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	bin := "../../build/release/cpp"
	if _, err := os.Stat(bin + "/risk_gateway/risk-gateway"); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	b := loadBatch(t)
	pack := fixture + "syn-book.r1.json"
	dir := t.TempDir()
	if _, err := RunBatch(dir, pack, bin, b); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"intent.json", "orders.json", "receipts.json", "dispatched", "journal"} {
		original := filepath.Join(dir, name)
		moved := original + ".lost"
		if err := os.Rename(original, moved); err != nil {
			t.Fatal(err)
		}
		if _, err := RunBatch(dir, pack, bin, b); err == nil {
			t.Fatal("accepted missing", name)
		}
		if _, err := os.Stat(original); !os.IsNotExist(err) {
			t.Fatal("regenerated", name)
		}
		if err := os.Rename(moved, original); err != nil {
			t.Fatal(err)
		}
	}
	b.Start += 20*60*60*1000000000 - 1
	dir = t.TempDir()
	if _, err := RunBatch(dir, pack, bin, b); err == nil {
		t.Fatal("accepted crossing midnight")
	}
	if _, err := os.Stat(filepath.Join(dir, "dispatched")); !os.IsNotExist(err) {
		t.Fatal("dispatched invalid session")
	}
}

func TestHistoricalBatchCannotAutomate(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	b := loadBatch(t)
	b.Requests = b.Requests[:1]
	b.Requests[0].Automated = true
	b.Controls.DataValid = true
	dir := t.TempDir()
	for i := 0; i < 2; i++ {
		out, err := RunBatch(dir, fixture+"syn-book.r1.json", "missing", b)
		if err != nil || out.Decisions[0].Status != "STALE_DATA" || len(out.Orders) != 0 || out.Balances["B"].HeldShares != 0 {
			t.Fatal(out, err)
		}
	}
	if _, err := os.Stat(filepath.Join(dir, "dispatched")); !os.IsNotExist(err) {
		t.Fatal("automated dispatch")
	}
}

// A complete dispatch bundle can look internally consistent yet belong to a
// different session. An all-denied batch must never inherit that evidence.
func TestDeniedBatchRejectsForeignDispatch(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	b := loadBatch(t)
	b.Entitled = nil
	dir := t.TempDir()
	pack := fixture + "syn-book.r1.json"
	bin := "../../build/release/cpp"
	if _, err := RunBatch(dir, pack, bin, b); err != nil {
		t.Fatal(err)
	}
	if _, err := VerifyCompleted(dir, pack, bin); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(dir, "journal"), 0700); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"orders.json", "dispatched"} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("true"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := VerifyCompleted(dir, pack, bin); err == nil {
		t.Error("verified foreign dispatch")
	}
	if _, err := RunBatch(dir, pack, bin, b); err == nil {
		t.Error("resumed foreign dispatch")
	}
}
