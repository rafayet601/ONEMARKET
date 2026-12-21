package settlement

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"reflect"
	"strings"
	"testing"

	"onemarket/go/oms"
)

func fixture(t *testing.T, n int) (oms.Evidence, Rules, []Receipt) {
	t.Helper()
	load := func(path string, v any) {
		raw, err := os.ReadFile("../../" + path)
		if err != nil {
			t.Fatal(err)
		}
		if err = json.Unmarshal(raw, v); err != nil {
			t.Fatal(err)
		}
	}
	var b oms.Batch
	var cfg struct{ Rules Rules }
	load("tests/fixtures/sim/batch.json", &b)
	load("config/rules/syn-gross.r1.json", &cfg)
	qty := int64(n) * 10
	b.Accounts = map[string]oms.Balance{"A": {Cash: qty * 1000}, "B": {Shares: qty}}
	buy, sell := b.Requests[1], b.Requests[0]
	buy.Qty, sell.Qty = qty, qty
	buy.Price = 1000
	r := oms.Report{JournalHash: strings.Repeat("a", 64), Balances: map[string]oms.Balance{"A": {Shares: qty}, "B": {Cash: qty * 1000}},
		Orders: []oms.Order{{Request: sell, ID: 1, Status: "FILLED"}, {Request: buy, ID: 2, Status: "FILLED"}}}
	var rows []Receipt
	for i := 0; i < n; i++ {
		id := fmt.Sprintf("SIM-%d", i+3)
		r.Trades = append(r.Trades, oms.Trade{Source: "exchange-sim", Date: b.Date, ID: id, Market: b.Rules.Market, Instrument: b.Rules.Instrument, Buy: 2, Sell: 1, Price: 1000, Qty: 10})
		rows = append(rows, Receipt{id, "CASH", "2026-12-15", 10000, 0, "READY"}, Receipt{id, "SECURITIES", "2026-12-15", 0, 10, "READY"})
	}
	return oms.Evidence{Batch: b, Report: r}, cfg.Rules, rows
}

func TestPropertyOneDisposition(t *testing.T) {
	for n := 1; n <= 100; n++ {
		a, r, rows := fixture(t, n)
		a.Report.Trades = append(a.Report.Trades, a.Report.Trades...)
		failed := 0
		for i := 1; i < len(rows); i += 6 {
			rows[i].Result = "FAILED"
			failed++
		}
		rows = append(rows, rows...)
		l, err := Calculate(a, r, "2026-12-15", rows)
		if err != nil || !l.Reconciled || len(l.Obligations) != n || l.Settled != n-failed || len(l.Exceptions) != failed || l.Pending != 0 {
			t.Fatal(n, l, err)
		}
		if l.Positions[0].SettledCash != int64(failed)*10000 || l.Positions[0].SettledShares != int64(n-failed)*10 {
			t.Fatal(l.Positions)
		}
		ids := map[string]bool{}
		for _, o := range l.Obligations {
			if ids[o.ID] || o.Cash != 10000 || o.Trade.Qty != 10 {
				t.Fatal(o)
			}
			ids[o.ID] = true
		}
		again, err := Calculate(a, r, "2026-12-15", rows)
		if err != nil || !reflect.DeepEqual(again, l) {
			t.Fatal("drift", n, err)
		}
	}
}

func TestSettlementBoundaries(t *testing.T) {
	a, r, rows := fixture(t, 1)
	for _, v := range []struct {
		at      string
		rows    []Receipt
		reason  string
		pending int
	}{
		{"2026-12-12", nil, "", 1}, {"2026-12-15", rows[:1], "MISSING_CONFIRMATION", 0},
		{"2026-12-16", nil, "MISSING_CONFIRMATION", 0},
	} {
		l, err := Calculate(a, r, v.at, v.rows)
		if err != nil || l.Pending != v.pending || l.Settled != 0 || l.Positions[0].SettledCash != 10000 {
			t.Fatal(v, l, err)
		}
		if v.reason != "" && (len(l.Exceptions) != 1 || l.Exceptions[0].Reason != v.reason) {
			t.Fatal(l.Exceptions)
		}
	}
	for _, id := range []int64{123457, 123458} {
		a.Batch.Rules.Instrument = id
		a.Report.Trades[0].Instrument = id
		for i := range a.Report.Orders {
			a.Report.Orders[i].Instrument = id
		}
		date := "2026-12-16"
		if id == 123458 {
			date = "2026-12-15"
		}
		for i := range rows {
			rows[i].Date = date
		}
		l, err := Calculate(a, r, date, rows)
		if err != nil || l.Obligations[0].Due != date {
			t.Fatal(l, err)
		}
		if id == 123457 && l.Settled != 1 {
			t.Fatal(l)
		}
		if id == 123458 && (len(l.Exceptions) != 1 || l.Exceptions[0].Reason != "CORPORATE_ACTION_REVIEW" || l.Settled != 0) {
			t.Fatal(l)
		}
	}
}

func TestSettlementRefusals(t *testing.T) {
	for i := 0; i < 15; i++ {
		a, r, rows := fixture(t, 2)
		switch i {
		case 0:
			rows[2].Cash++
		case 1:
			rows[3].Shares++
		case 2:
			rows[3].Date = a.Batch.Date
		case 3:
			rows[3].TradeID = "unknown"
		case 4:
			rows[2].Result = "UNRECOGNIZED"
		case 5:
			rows = append(rows, rows[1])
			rows[4].Result = "FAILED"
		case 6:
			a.Report.Trades[1].ID = a.Report.Trades[0].ID
			a.Report.Trades[1].Price++
		case 7:
			a.Report.Balances["A"] = oms.Balance{Shares: 19}
		case 8:
			a.Report.Orders[0].Remaining = 10
		case 9:
			a.Report.Trades = a.Report.Trades[:1]
			rows = rows[:2]
		case 10:
			r.Instruments[0].Days = 1
		case 11:
			r.Netting = true
		case 12:
			r.Calendar[1] = r.Calendar[0]
		case 13:
			r.Calendar = r.Calendar[:2]
		case 14:
			a.Batch.Rules.Minor = math.MaxInt64
		}
		if out, err := Calculate(a, r, "2026-12-15", rows); err == nil || !reflect.DeepEqual(out, Ledger{}) {
			t.Fatal("published invalid input", i, out, err)
		}
	}
}

func TestInactiveCalculationOnly(t *testing.T) {
	_, r, _ := fixture(t, 1)
	for _, name := range []string{"syn-settlement-t1-inactive", "syn-scrip-netting-inactive"} {
		raw, err := os.ReadFile("../../config/rules/" + name + ".r1.json")
		if err != nil {
			t.Fatal(err)
		}
		var p struct {
			Date  string   `json:"effective_from"`
			Gates []string `json:"blocked_by"`
			Rules struct {
				Days int  `json:"settlement_cycle_business_days"`
				Net  bool `json:"scrip_netting_enabled"`
			}
		}
		if json.Unmarshal(raw, &p) != nil || p.Date != "9999-12-31" || len(p.Gates) != 1 {
			t.Fatal(p)
		}
		if name == "syn-settlement-t1-inactive" {
			if p.Gates[0] != "U-006" || p.Rules.Days != 1 || businessDay(r.Calendar, 0, p.Rules.Days) != "2026-12-13" {
				t.Fatal(p)
			}
		} else {
			if p.Gates[0] != "U-007" || !p.Rules.Net {
				t.Fatal(p)
			}
			legs := []Obligation{{Buyer: "A", Seller: "B", Trade: Trade{Qty: 70}}, {Buyer: "B", Seller: "A", Trade: Trade{Qty: 30}}}
			net, err := changes(legs)
			if err != nil || net["A"].Shares != 40 || net["B"].Shares != -40 {
				t.Fatal(net, err)
			}
		}
	}
}
