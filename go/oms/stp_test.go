package oms

import (
	"fmt"
	"math/rand"
	"strconv"
	"testing"
)

func stpSession(t *testing.T, r Rules) *Session {
	t.Helper()
	accounts := map[string]Balance{}
	for _, id := range []string{"A", "B", "C", "counterparty"} {
		accounts[id] = Balance{Cash: 1_000_000_000, Shares: 1_000_000}
	}
	s, err := New(date, r, accounts)
	if err != nil {
		t.Fatal(err)
	}
	s.SetControls(ready)
	for id := range accounts {
		s.Enable(id, true)
	}
	return s
}

// Scan the authoritative residual orders independently of the index.
func scanSelfTrade(orders []Order, q Request) bool {
	for i := range orders {
		o := &orders[i]
		if o.Remaining > 0 && o.Account == q.Account && o.Instrument == q.Instrument && o.Side != q.Side &&
			(q.Side == "BUY" && q.Price >= o.Price || q.Side == "SELL" && q.Price <= o.Price) {
			return true
		}
	}
	return false
}

func checkSTPLevels(t *testing.T, s *Session, step int, live []int64) []int64 {
	t.Helper()
	type price struct {
		key   stpKey
		ticks int64
	}
	counts := make(map[price]int)
	live = live[:0]
	for i := range s.orders {
		o := &s.orders[i]
		if o.Remaining > 0 {
			live = append(live, o.ID)
			counts[price{stpKey{o.Account, o.Side == "BUY"}, o.Price}]++
		}
	}
	for key, prices := range s.stp {
		side := prices.many
		if side == nil {
			k := price{key, prices.price}
			if prices.orders <= 0 || prices.orders != counts[k] {
				t.Fatalf("step %d: %v expected %d orders, got %d", step, k, counts[k], prices.orders)
			}
			delete(counts, k)
			continue
		}
		if side.bids != key.bids || side.Len() == 0 || len(side.byPrice) != side.Len() {
			t.Fatalf("step %d: invalid side %v", step, key)
		}
		for i, level := range side.levels {
			k := price{key, level.price}
			if level.position != i || side.byPrice[level.price] != level || level.orders <= 0 ||
				level.orders != counts[k] || i > 0 && side.Less(i, (i-1)/2) {
				t.Fatalf("step %d: inconsistent level %v at %d, expected %d orders, got %+v", step, k, i, counts[k], level)
			}
			delete(counts, k)
		}
	}
	if len(counts) != 0 {
		t.Fatalf("step %d: missing levels %v", step, counts)
	}
	if err := s.Reconcile(false); err != nil {
		t.Fatalf("step %d: %v", step, err)
	}
	return live
}

func TestPropertySTPLifecycle(t *testing.T) {
	r := loadBatch(t).Rules
	r.Limit = 10_000
	for _, seed := range []int64{20261212, 20261213, 20261214} {
		t.Run(strconv.FormatInt(seed, 10), func(t *testing.T) {
			rng := rand.New(rand.NewSource(seed))
			s := stpSession(t, r)
			var live []int64
			for step := 0; step < 1500; step++ {
				key := strconv.Itoa(step)
				switch action := rng.Intn(10); {
				case len(live) == 0 || action < 5:
					// A narrow price range exercises repeated best and non-best levels.
					q := Request{[]string{"A", "B", "C"}[rng.Intn(3)], key, []string{"BUY", "SELL"}[rng.Intn(2)],
						r.Instrument, 1000 + r.Tick*(rng.Int63n(17)-8), r.Lot * (1 + rng.Int63n(5)), false}
					want := Decision{int64(len(s.orders)) + 1, "ROUTED", s.ruleID}
					if scanSelfTrade(s.orders, q) {
						want.Order, want.Status = 0, "SELF_TRADE"
					}
					if got := s.Submit(q); got != want || s.Submit(q) != want {
						t.Fatalf("step %d: %+v got %+v, want %+v on first submit and retry", step, q, got, want)
					}
				case action < 8:
					o := s.orders[live[rng.Intn(len(live))]-1]
					status := []string{"DISCONNECTED", "CANCELED", "REJECTED", "EXPIRED"}[rng.Intn(4)]
					rejectPartial := status == "REJECTED" && o.Remaining != o.Qty
					if err := s.Notice(o.ID, status); (err != nil) != rejectPartial {
						t.Fatalf("step %d: notice %s for %+v: %v", step, status, o, err)
					}
				default:
					// A dedicated counterparty always fills its whole order. The
					// original order gets one tick of price improvement.
					o := s.orders[live[rng.Intn(len(live))]-1]
					q := Request{"counterparty", key, "SELL", r.Instrument, o.Price - r.Tick,
						r.Lot * (1 + rng.Int63n(o.Remaining/r.Lot)), false}
					if o.Side == "SELL" {
						q.Side, q.Price = "BUY", o.Price+r.Tick
					}
					d := s.Submit(q)
					if d.Status != "ROUTED" {
						t.Fatalf("step %d: counterparty %+v", step, d)
					}
					tr := Trade{"exchange-sim", date, key, r.Market, r.Instrument, o.ID, d.Order, q.Price, q.Qty}
					if o.Side == "SELL" {
						tr.Buy, tr.Sell = tr.Sell, tr.Buy
					}
					if ok, err := s.Book(tr); !ok || err != nil {
						t.Fatalf("step %d: booking failed: %v", step, err)
					}
					if ok, err := s.Book(tr); ok || err != nil {
						t.Fatalf("step %d: duplicate booking: %v", step, err)
					}
				}
				live = checkSTPLevels(t, s, step, live)
			}
			for _, id := range live {
				if err := s.Notice(id, "CANCELED"); err != nil {
					t.Fatal(err)
				}
			}
			if len(s.stp) != 0 || s.Reconcile(true) != nil {
				t.Fatal("exposure left at close")
			}
		})
	}
}

func TestSTPDisconnectedDuplicatePrice(t *testing.T) {
	r := loadBatch(t).Rules
	r.Limit = 20
	s := stpSession(t, r)
	// The duplicate count must survive promotion from one price to a heap.
	for i, price := range []int64{1000, 1000, 995} {
		q := Request{"A", strconv.Itoa(i), "BUY", r.Instrument, price, 30, false}
		if s.Submit(q).Order != int64(i+1) {
			t.Fatal(q)
		}
	}
	if err := s.Notice(2, "EXPIRED"); err != nil {
		t.Fatal(err)
	}
	if err := s.Notice(1, "DISCONNECTED"); err != nil {
		t.Fatal(err)
	}
	q := Request{"B", "sell", "SELL", r.Instrument, 1000, 10, false}
	if s.Submit(q).Order != 4 {
		t.Fatal("another account must be able to cross")
	}
	tr := Trade{"exchange-sim", date, "T", r.Market, r.Instrument, 1, 4, 1000, 10}
	if ok, err := s.Book(tr); !ok || err != nil {
		t.Fatal(err)
	}
	if s.Notice(1, "REJECTED") == nil || s.orders[0].Status != "UNKNOWN_PENDING_RECONCILIATION" {
		t.Fatal("partial fill must remain unresolved")
	}
	q.Account = "A"
	if s.Submit(q).Status != "SELF_TRADE" {
		t.Fatal("remaining best bid must still block equality")
	}
	if err := s.Notice(1, "CANCELED"); err != nil {
		t.Fatal(err)
	}
	if s.Submit(q).Status != "SELF_TRADE" {
		t.Fatal("original receipt changed")
	}
	q.Key = "fresh"
	if s.Submit(q).Status != "ROUTED" || s.Reconcile(false) != nil {
		t.Fatal("next bid should permit a sale at 1000")
	}
}

func TestSTPInstrumentAndRiskIsolation(t *testing.T) {
	r := loadBatch(t).Rules
	r.Limit = 4
	a := stpSession(t, r)
	r.Instrument++
	b := stpSession(t, r)
	// Portfolio lanes share cash and rates, but never price levels.
	a.shared = map[string]funds{"A": {cash: 100_000}}
	b.shared, b.rates = a.shared, a.rates
	q := Request{"A", "buy", "BUY", a.rules.Instrument, 1000, 10, false}
	if a.Submit(q).Status != "ROUTED" {
		t.Fatal(q)
	}
	q.Side, q.Key = "SELL", "cross"
	calls := 0
	a.gate = func(Request, Balance) bool { calls++; return false }
	if a.Submit(q).Status != "SELF_TRADE" || calls != 0 {
		t.Fatal("self-trade must precede the gateway")
	}
	q.Instrument = b.rules.Instrument
	if b.Submit(q).Status != "ROUTED" {
		t.Fatal("another instrument must not interfere")
	}
	q.Key, q.Side, q.Price, q.Instrument = "gate", "BUY", 1010, a.rules.Instrument
	if a.Submit(q).Status != "GATE_DENIED" || calls != 1 || a.shared["A"].held != 10_000 {
		t.Fatal("gateway denial changed collateral")
	}
	q.Key, q.Side = "rate", "SELL"
	if a.stp.crosses(q) || a.Submit(q).Status != "RATE_LIMIT" {
		t.Fatal("denied order entered index or rate accounting changed")
	}
	r.STP = false
	disabled := stpSession(t, r)
	q.Instrument = r.Instrument
	if disabled.Submit(q).Status != "ROUTED" {
		t.Fatal(q)
	}
	q.Key, q.Side = "other", "BUY"
	if disabled.Submit(q).Status != "ROUTED" || len(disabled.stp) != 0 {
		t.Fatal("disabled rule changed routing")
	}
}

// Reproduce the former active-ID scan. The noncrossing buy forces a complete
// traversal regardless of Go's map iteration order. All sell prices are unique.
func BenchmarkSTP(b *testing.B) {
	for _, depth := range []int{1, 16, 256, 2048} {
		b.Run(fmt.Sprintf("depth=%d", depth), func(b *testing.B) {
			active := map[string]map[int64]struct{}{"A": {}}
			orders := make([]Order, depth)
			index := make(stpIndex)
			for i := range orders {
				id := int64(i + 1)
				q := Request{"A", strconv.Itoa(i), "SELL", 123456, 1000 + id*5, 10, false}
				orders[i] = Order{q, id, q.Qty, "ROUTED"}
				active[q.Account][id] = struct{}{}
				index.add(q)
			}
			q := Request{"A", "check", "BUY", 123456, 1000, 10, false}
			b.Run("scan", func(b *testing.B) {
				b.ReportAllocs()
				for b.Loop() {
					for id := range active[q.Account] {
						o := &orders[id-1]
						if o.Side != q.Side && (q.Side == "BUY" && q.Price >= o.Price || q.Side == "SELL" && q.Price <= o.Price) {
							b.Fatal("unexpected cross")
						}
					}
				}
			})
			b.Run("index", func(b *testing.B) {
				b.ReportAllocs()
				for b.Loop() {
					if index.crosses(q) {
						b.Fatal("unexpected cross")
					}
				}
			})
			// Expose the extra maintenance cost when the best level closes
			// and a new order arrives at the same price.
			b.Run("active-update", func(b *testing.B) {
				b.ReportAllocs()
				for b.Loop() {
					delete(active[q.Account], 1)
					active[q.Account][1] = struct{}{}
				}
			})
			b.Run("index-update", func(b *testing.B) {
				b.ReportAllocs()
				for b.Loop() {
					index.remove(orders[0].Request)
					index.add(orders[0].Request)
				}
			})
		})
	}
}
