package settlement

import (
	"testing"

	"onemarket/go/oms"
)

func TestReconcileRejectsInvalidRoundTrip(t *testing.T) {
	// The two movements cancel. A totals-only check would miss both defects.
	cfg := oms.PortfolioConfig{Instruments: []int64{1}, Accounts: []oms.OpeningAccount{{ID: "A"}, {ID: "B"}}}
	closed := []oms.AccountState{
		{Account: "A", Cash: 10, Shares: []int64{0}, Reserved: []int64{0}},
		{Account: "B", Shares: []int64{1}, Reserved: []int64{0}},
	}
	flat := accounts{"A": {Cash: 10, Shares: []int64{0}}, "B": {Shares: []int64{1}}}
	for _, tc := range []struct {
		name       string
		instrument int64
		status     string
		wantErr    string
	}{
		{"pending", 1, "PENDING", ""},
		{"missing disposition", 1, "", "missing settlement disposition"},
		{"leg result as disposition", 1, "READY", "missing settlement disposition"},
		{"unknown pending instrument", 2, "PENDING", "unknown settlement instrument"},
		{"unknown settled instrument", 2, "SETTLED", "unknown settlement instrument"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			l := portfolioLedger{Obligations: []Obligation{
				{Buyer: "A", Seller: "B", Cash: 10, Status: tc.status, Trade: Trade{ID: "out", Instrument: tc.instrument, Qty: 1}},
				{Buyer: "B", Seller: "A", Cash: 10, Status: tc.status, Trade: Trade{ID: "back", Instrument: tc.instrument, Qty: 1}},
			}}
			err := l.reconcile(cfg, closed, flat, flat)
			if tc.wantErr == "" {
				if err != nil || !l.Reconciled || len(l.Positions) != len(closed) {
					t.Fatal("valid round trip failed", err, l)
				}
			} else if err == nil || err.Error() != tc.wantErr || l.Reconciled || len(l.Positions) != 0 {
				t.Fatal("invalid round trip", err, l)
			}
		})
	}
}

func TestIndexLegsRejectsPrematureConfirmation(t *testing.T) {
	// A correctly dated second leg cannot be used before its own due date.
	s := portfolioSource{
		obligations: []Obligation{
			{Trade: Trade{ID: "early"}, Due: "2026-12-15"},
			{Trade: Trade{ID: "late"}, Due: "2026-12-16"},
		},
		tradeIndex: map[string]int{"early": 0, "late": 1},
	}
	c := portfolioScenario{AsOf: "2026-12-15", Receipts: []Receipt{
		{TradeID: "early", Date: "2026-12-15", Leg: "CASH", Cash: 10, Result: "READY"},
		{TradeID: "late", Date: "2026-12-16", Leg: "SECURITIES", Shares: 1, Result: "READY"},
	}}
	if got, err := s.indexLegs(c); err == nil || got != nil {
		t.Fatal("published partial or premature confirmations", got, err)
	}
	c.AsOf = "2026-12-16"
	got, err := s.indexLegs(c)
	if err != nil || len(got) != 2 || got[0].cash == nil || *got[0].cash != c.Receipts[0] ||
		got[1].stock == nil || *got[1].stock != c.Receipts[1] || got[0].stock != nil || got[1].cash != nil {
		t.Fatal("confirmation assigned to wrong trade or leg", got, err)
	}
}
