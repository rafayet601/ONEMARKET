package oms

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"testing"
)

const fixture = "../../tests/fixtures/sim/"
const date = "2026-12-12"

var ready = Controls{true, true, true, true, true, false}
var buy = Request{"A", "b", "BUY", 123456, 1010, 100, true}
var sell = Request{"B", "s", "SELL", 123456, 1000, 60, false}

func setup(t *testing.T) *Session {
	t.Helper()
	var r Rules
	data, err := os.ReadFile(fixture + "risk.json")
	if err != nil {
		t.Fatal(err)
	}
	if err = json.Unmarshal(data, &r); err != nil {
		t.Fatal(err)
	}
	s, err := New(date, r, map[string]Balance{"A": {Cash: 101000, Shares: 100}, "B": {Shares: 60}})
	if err != nil {
		t.Fatal(err)
	}
	s.SetControls(ready)
	s.Enable("A", true)
	s.Enable("B", true)
	return s
}
func TestNoBypass(t *testing.T) {
	for _, change := range []func(*Controls, *Request){
		func(c *Controls, q *Request) { c.MemberEnabled = false },
		func(c *Controls, q *Request) { c.SessionEnabled = false },
		func(c *Controls, q *Request) { c.InstrumentEnabled = false },
		func(c *Controls, q *Request) { c.RiskAvailable = false },
		func(c *Controls, q *Request) { c.Killed = true },
		func(c *Controls, q *Request) { c.DataValid = false },
		func(c *Controls, q *Request) { q.Account = "unknown" },
		func(c *Controls, q *Request) { q.Instrument++ },
		func(c *Controls, q *Request) { q.Price++ },
		func(c *Controls, q *Request) { q.Qty-- },
		func(c *Controls, q *Request) { q.Qty += 10 },
		func(c *Controls, q *Request) { q.Key = "" },
		func(c *Controls, q *Request) { q.Side = "ADMIN" },
		func(c *Controls, q *Request) { *q = sell; q.Qty += 10 },
	} {
		s := setup(t)
		c, q := ready, buy
		change(&c, &q)
		s.SetControls(c)
		d := s.Submit(q)
		if d.Order != 0 || d.Status == "ROUTED" || d.RuleID == "" || s.Reconcile(true) != nil {
			t.Fatal(q, d)
		}
	}
	s := setup(t)
	s.Submit(buy)
	q := sell
	q.Account = "A"
	if s.Submit(q).Status != "SELF_TRADE" {
		t.Fatal("self cross")
	}
}
func TestPropertyRetry(t *testing.T) {
	s := setup(t)
	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if s.Submit(buy).Order != 1 {
				t.Error("retry")
			}
		}()
	}
	wg.Wait()
	q := buy
	q.Qty = 10
	if s.Submit(q).Status != "CONFLICT" {
		t.Fatal("conflict")
	}
	q.Key = "new"
	if s.Submit(q).Status != "INSUFFICIENT_CASH" {
		t.Fatal("overspend")
	}
	if err := s.Notice(1, "DISCONNECTED"); err != nil {
		t.Fatal(err)
	}
	balances, orders := s.Snapshot()
	if len(orders) != 1 || orders[0].Status != "UNKNOWN_PENDING_RECONCILIATION" || balances["A"].HeldCash != 101000 || s.Reconcile(true) == nil {
		t.Fatal(orders, balances)
	}
	if err := s.Notice(1, "EXPIRED"); err != nil || s.Reconcile(true) != nil {
		t.Fatal(err)
	}
}
func TestBooking(t *testing.T) {
	s := setup(t)
	s.Submit(sell)
	s.Submit(buy)
	tr := Trade{"exchange-sim", date, "T1", s.rules.Market, 123456, 2, 1, 1000, 60}
	checkBooking(t, s, tr)
}
func checkBooking(t *testing.T, s *Session, tr Trade) {
	t.Helper()
	bad := tr
	bad.Qty += 10
	if ok, err := s.Book(bad); ok || err == nil {
		t.Fatal("overfill")
	}
	if ok, err := s.Book(tr); !ok || err != nil {
		t.Fatal(err)
	}
	if ok, err := s.Book(tr); ok || err != nil || len(s.arrivals) != 3 {
		t.Fatal(err)
	}
	if ok, err := s.Book(bad); ok || err == nil {
		t.Fatal("conflicting delivery")
	}
	b, o := s.Snapshot()
	if b["A"] != (Balance{41000, 160, 40400, 0}) || b["B"] != (Balance{60000, 0, 0, 0}) || o[1].Status != "PARTIAL" || o[0].Status != "FILLED" || s.Reconcile(false) != nil {
		t.Fatal(b, o)
	}
	if err := s.Notice(2, "CANCELED"); err != nil || s.Reconcile(true) != nil {
		t.Fatal(err)
	}
}

// The Make build creates the executable before the repository unit suite.
func TestExchange(t *testing.T) {
	bin := "../../build/release/cpp/exchange_sim/exchange-sim"
	if _, err := os.Stat(bin); os.IsNotExist(err) {
		t.Skip("build exchange-sim first")
	}
	s := setup(t)
	for _, q := range []Request{sell, buy} {
		if s.Submit(q).Status != "ROUTED" {
			t.Fatal(q)
		}
	}
	_, orders := s.Snapshot()
	raw, err := os.ReadFile(fixture + "session.json")
	if err != nil {
		t.Fatal(err)
	}
	var script map[string]json.RawMessage
	if err = json.Unmarshal(raw, &script); err != nil {
		t.Fatal(err)
	}
	var commands []map[string]any
	for _, o := range orders {
		commands = append(commands, map[string]any{"action": o.Side, "order_id": o.ID, "command_id": o.ID, "price_ticks": o.Price, "qty_units": o.Qty})
	}
	script["commands"], err = json.Marshal(commands)
	if err != nil {
		t.Fatal(err)
	}
	raw, err = json.Marshal(script)
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	path := filepath.Join(dir, "script.json")
	if err = os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	run := func(mode, input string) []byte {
		cmd := exec.Command(bin, mode, input, fixture+"syn-book.r1.json", filepath.Join(dir, "journal"), "--events")
		cmd.Env = append(os.Environ(), "ONEMARKET_ENV=SIM")
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatal(err, string(out))
		}
		return out
	}
	out := run("run", path)
	if !bytes.Equal(out, run("replay", "-")) {
		t.Fatal("replay")
	}
	var report struct {
		Events []struct {
			Source, Schema string
			Date           string `json:"business_date"`
			Market         string `json:"rule_set_id"`
			Payload        struct {
				ID         string `json:"trade_id"`
				Buy        string `json:"buy_order_id"`
				Sell       string `json:"sell_order_id"`
				Instrument int64  `json:"instrument_id"`
				Price      int64  `json:"price_ticks"`
				Qty        int64  `json:"qty_units"`
			}
		}
	}
	if err = json.Unmarshal(out, &report); err != nil || len(report.Events) != 3 {
		t.Fatal(err, string(out))
	}
	e := report.Events[2]
	p := e.Payload
	if e.Schema != "onemarket.trade.executed.v1" {
		t.Fatal(e.Schema)
	}
	tr := Trade{Source: e.Source, Date: e.Date, Market: e.Market, ID: p.ID, Instrument: p.Instrument, Price: p.Price, Qty: p.Qty}
	if _, err = fmt.Sscanf(p.Buy, "O-%d", &tr.Buy); err != nil {
		t.Fatal(err)
	}
	if _, err = fmt.Sscanf(p.Sell, "O-%d", &tr.Sell); err != nil {
		t.Fatal(err)
	}
	checkBooking(t, s, tr)
}
