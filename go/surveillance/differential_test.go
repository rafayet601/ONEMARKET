package surveillance

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"math/rand"
	"slices"
	"testing"

	"onemarket/go/oms"
)

// Test-only oracle from review.go before optimization.
// SHA-256 e32d21faa0438b49b727faf1e33ffa20d3153466f4c351681bd6e6cbc583f9ce
type frozenLifetime struct {
	order         oms.Order
	entry, cancel Reference
	filled        int64
	closed        bool
}
type frozenExecution struct {
	ref       Reference
	buy, sell *frozenLifetime
}
type frozenParticipant struct {
	orders []*frozenLifetime
	trades []frozenExecution
}

// Collect lifetimes only from exchange outcomes. Denied requests, retries
// and unsuccessful cancels must never inflate the numerator or denominator.
func frozenCollect(a oms.Evidence, owners []Owner) (map[string]*frozenParticipant, error) {
	groups := map[string]*frozenParticipant{}
	byAccount := map[string]*frozenParticipant{}
	for _, o := range owners {
		_, ok := a.Batch.Accounts[o.Account]
		if !ok || o.Participant == "" || byAccount[o.Account] != nil {
			return nil, errors.New("invalid owner mapping")
		}
		if groups[o.Participant] == nil {
			groups[o.Participant] = &frozenParticipant{}
		}
		byAccount[o.Account] = groups[o.Participant]
	}
	if len(byAccount) != len(a.Batch.Accounts) {
		return nil, errors.New("missing owner")
	}
	orders := map[int64]*frozenLifetime{}
	trades := 0
	var last int64
	for i, e := range a.Events {
		if e.Seq != int64(i+1) || e.At < last || e.ID == "" {
			return nil, errors.New("invalid activity sequence")
		}
		last = e.At
		ref := Reference{e.Seq, e.ID, e.At}
		switch e.Kind {
		case "ACCEPTED":
			if e.Order != int64(len(orders)+1) || e.Order > int64(len(a.Report.Orders)) {
				return nil, errors.New("unmatched acceptance")
			}
			o := a.Report.Orders[e.Order-1]
			group := byAccount[o.Account]
			if group == nil || o.ID != e.Order {
				return nil, errors.New("unknown account or order")
			}
			life := &frozenLifetime{order: o, entry: ref}
			orders[o.ID] = life
			group.orders = append(group.orders, life)
		case "TRADE":
			if trades >= len(a.Report.Trades) {
				return nil, errors.New("unmatched execution")
			}
			t := a.Report.Trades[trades]
			buy, sell := orders[t.Buy], orders[t.Sell]
			if e.TradeID != t.ID || buy == nil || sell == nil || buy.order.Side != "BUY" || sell.order.Side != "SELL" ||
				buy.cancel.Seq != 0 || sell.cancel.Seq != 0 || t.Qty <= 0 ||
				t.Qty > buy.order.Qty-buy.filled || t.Qty > sell.order.Qty-sell.filled {
				return nil, errors.New("execution evidence mismatch")
			}
			buy.filled += t.Qty
			sell.filled += t.Qty
			trade := frozenExecution{ref, buy, sell}
			b, s := byAccount[buy.order.Account], byAccount[sell.order.Account]
			b.trades = append(b.trades, trade)
			if b != s {
				s.trades = append(s.trades, trade)
			}
			trades++
		case "CANCELED", "NOT_OPEN":
			o := orders[e.Order]
			if o == nil || o.closed || (e.Kind == "NOT_OPEN") != (o.filled == o.order.Qty) {
				return nil, errors.New("cancellation evidence mismatch")
			}
			o.closed = true
			if e.Kind == "CANCELED" {
				o.cancel = ref
			}
		default:
			return nil, errors.New("unexpected activity")
		}
	}
	if trades != len(a.Report.Trades) || len(orders) != len(a.Report.Orders) {
		return nil, errors.New("incomplete activity")
	}
	for _, o := range orders {
		if !o.closed {
			return nil, errors.New("missing cancellation")
		}
	}
	return groups, nil
}

// frozenReview emits the first qualifying example of each pattern per frozenParticipant.
// All references are exchange source sequences in the pinned session.
func frozenReview(a oms.Evidence, owners []Owner, r Rules, ruleID string) ([]Case, error) {
	if r.Window <= 0 || r.Large <= 0 || r.Levels < 2 || r.MinCancels < 1 || r.Ratio < 1 || r.Ratio > 10000 || ruleID == "" {
		return nil, errors.New("invalid surveillance rules")
	}
	groups, err := frozenCollect(a, owners)
	if err != nil {
		return nil, err
	}
	names := make([]string, 0, len(groups))
	for name := range groups {
		names = append(names, name)
	}
	slices.Sort(names)
	cases := []Case{}
	for _, name := range names {
		g := groups[name]
		add := func(pattern, reason string, refs []Reference) {
			slices.SortFunc(refs, func(x, y Reference) int { return int(x.Seq - y.Seq) })
			cases = append(cases, Case{pattern, name, ruleID, a.Report.JournalHash, "REVIEW", reason, refs})
		}
		owned := map[int64]bool{}
		var quick []*frozenLifetime
		var canceled []Reference
		for _, o := range g.orders {
			owned[o.order.ID] = true
			if o.cancel.Seq != 0 {
				canceled = append(canceled, o.entry, o.cancel)
				if o.filled == 0 && o.cancel.Time-o.entry.Time <= r.Window {
					quick = append(quick, o)
				}
			}
		}
		for _, t := range g.trades {
			if owned[t.buy.order.ID] && owned[t.sell.order.ID] {
				add("WASH", "Both sides of a fill map to one synthetic participant.", []Reference{t.buy.entry, t.sell.entry, t.ref})
				break
			}
		}
	spoof:
		for _, o := range quick {
			if o.order.Qty < r.Large {
				continue
			}
			for _, t := range g.trades {
				opposite := t.buy
				if o.order.Side == "BUY" {
					opposite = t.sell
				}
				if owned[opposite.order.ID] && o.entry.Seq < t.ref.Seq && t.ref.Seq < o.cancel.Seq {
					add("SPOOFING", "Large unfilled order canceled shortly after an opposite-side fill.", []Reference{o.entry, opposite.entry, t.ref, o.cancel})
					break spoof
				}
			}
		}
		// At a common instant (the last entry), all selected orders must
		// still be resting. Count distinct price levels on just one side.
	layer:
		for _, anchor := range quick {
			levels := map[int64]bool{}
			var refs []Reference
			for _, o := range quick {
				if o.entry.Seq > anchor.entry.Seq {
					break
				}
				if o.order.Side != anchor.order.Side || o.cancel.Seq <= anchor.entry.Seq || levels[o.order.Price] {
					continue
				}
				levels[o.order.Price] = true
				refs = append(refs, o.entry, o.cancel)
				if len(levels) >= r.Levels {
					add("LAYERING", "Overlapping unfilled orders at distinct prices on one side were quickly canceled.", refs)
					break layer
				}
			}
		}
		count := len(canceled) / 2
		if count >= r.MinCancels && int64(count)*10000 >= int64(len(g.orders))*r.Ratio {
			add("EXCESS_CANCEL", "Cancellation count and share of accepted orders reached the configured limits.", canceled)
		}
	}
	return cases, nil
}

func reviewBytes(t testing.TB, value any) []byte {
	t.Helper()
	raw, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func assertSameJSON(t testing.TB, got, want any) {
	t.Helper()
	x, y := reviewBytes(t, got), reviewBytes(t, want)
	if !bytes.Equal(x, y) {
		t.Fatalf("review output differs\n got: %.1000s\nwant: %.1000s", x, y)
	}
}

func compareReview(t testing.TB, q reviewInput, invalid bool) []Case {
	t.Helper()
	before := reviewBytes(t, q)
	want, oldErr := frozenReview(q.Evidence, q.Owners, q.Rules, q.ID)
	got, err := Review(q.Evidence, q.Owners, q.Rules, q.ID)
	if (oldErr != nil) != invalid || (err != nil) != invalid ||
		(invalid && (err.Error() != oldErr.Error() || got != nil)) {
		t.Fatalf("unexpected review errors: frozen=%v current=%v invalid=%v", oldErr, err, invalid)
	}
	assertSameJSON(t, got, want)
	if !bytes.Equal(before, reviewBytes(t, q)) {
		t.Fatal("review mutated its inputs")
	}
	return got
}

func TestReviewVerifiedEquivalence(t *testing.T) {
	for _, name := range []string{"review", "clean"} {
		t.Run(name, func(t *testing.T) { verifiedReview(t, name) })
	}
}

func TestReviewWorkloadEquivalence(t *testing.T) {
	for _, kind := range workloads {
		for _, n := range []int{128, 512, 2048} {
			t.Run(fmt.Sprintf("%s/%d", kind, n), func(t *testing.T) {
				q := generatedReview(t, kind, n)
				got := compareReview(t, q, false)
				if len(q.Evidence.Report.Orders) != n {
					t.Fatal("incorrect workload size")
				}
				if kind == "CancelHeavy" {
					if len(got) != 2 || got[0].Pattern != "LAYERING" || got[0].Evidence[2].Seq != int64(n) ||
						got[1].Pattern != "EXCESS_CANCEL" || len(got[1].Evidence) != 2*n {
						t.Fatal("missing last-anchor layering or full cancellation evidence")
					}
				} else if len(got) != 0 {
					t.Fatal("unexpected review case")
				}
			})
		}
	}
}

func tiedTrace() reviewInput {
	q := newTrace(Owner{"a", "shared"}, Owner{"b", "shared"})
	q.Rules = Rules{Window: 5, Large: 100, Levels: 3, MinCancels: 4, Ratio: 6666}
	first := q.enter("a", "BUY", 980, 100)
	second := q.enter("b", "BUY", 980, 100)
	third := q.enter("a", "BUY", 990, 10)
	q.close(first) // The second order must now represent the same price.
	fourth := q.enter("b", "BUY", 995, 10)
	buy := q.enter("a", "BUY", 1000, 10)
	sell := q.enter("b", "SELL", 1000, 10)
	q.fill(buy, sell, 10)
	for _, id := range []int64{sell, buy, fourth, third, second} {
		q.close(id)
	}
	for i := range q.Evidence.Events {
		q.Evidence.Events[i].At = 42
	}
	q.Evidence.Events[12].At += q.Rules.Window
	return q.reviewInput
}

func TestReviewSameTimeAndInclusiveWindow(t *testing.T) {
	q := tiedTrace()
	got := compareReview(t, q, false)
	var patterns []string
	var sequences [][]int64
	for _, c := range got {
		patterns = append(patterns, c.Pattern)
		var seq []int64
		for _, ref := range c.Evidence {
			seq = append(seq, ref.Seq)
		}
		sequences = append(sequences, seq)
	}
	assertSameJSON(t, patterns, []string{"WASH", "SPOOFING", "LAYERING", "EXCESS_CANCEL"})
	assertSameJSON(t, sequences, [][]int64{{6, 7, 8}, {2, 7, 8, 13}, {2, 3, 5, 11, 12, 13}, {1, 2, 3, 4, 5, 11, 12, 13}})
	// Exclude the second bid by one nanosecond and move just above 4/6.
	q.Rules.Window--
	q.Rules.Ratio++
	if cases := compareReview(t, q, false); len(cases) != 1 || cases[0].Pattern != "WASH" {
		t.Fatal("window or cancellation threshold")
	}
}

func randomReview(seed int64) reviewInput {
	r := rand.New(rand.NewSource(seed))
	q := newTrace(Owner{"a", "z"}, Owner{"b", "z"}, Owner{"c", "x"}, Owner{"d", "y"})
	r.Shuffle(len(q.Owners), func(i, j int) { q.Owners[i], q.Owners[j] = q.Owners[j], q.Owners[i] })
	q.Rules = Rules{Window: int64(1 + r.Intn(50)), Large: int64(10 + r.Intn(100)), Levels: 2 + r.Intn(6),
		MinCancels: 1 + r.Intn(10), Ratio: int64(1 + r.Intn(10000))}
	// Cancellable liquidity rests away from the 1000 crossing price.
	// Partial fills, complete fills and owner matches are interleaved.
	var open []int64
	closeRandom := func() {
		i := r.Intn(len(open))
		q.close(open[i])
		open[i] = open[len(open)-1]
		open = open[:len(open)-1]
	}
	for range r.Intn(150) {
		a := r.Intn(len(q.Owners))
		account := q.Owners[a].Account
		switch r.Intn(5) {
		case 0:
			if len(open) > 0 {
				closeRandom()
			}
		case 1:
			other := q.Owners[(a+1+r.Intn(len(q.Owners)-1))%len(q.Owners)].Account
			qty := int64(10 * (1 + r.Intn(5)))
			buy := q.enter(account, "BUY", 1000, qty+int64(10*r.Intn(2)))
			sell := q.enter(other, "SELL", 1000, qty)
			q.fill(buy, sell, qty)
			q.close(sell)
			q.close(buy)
		default:
			side, sign := "BUY", int64(-1)
			if r.Intn(2) == 0 {
				side, sign = "SELL", 1
			}
			price := 1000 + sign*int64(5*(1+r.Intn(4)))
			open = append(open, q.enter(account, side, price, int64(10*(1+r.Intn(12)))))
		}
	}
	for len(open) != 0 {
		closeRandom()
	}
	var now int64
	for i := range q.Evidence.Events {
		now += int64(r.Intn(3))
		q.Evidence.Events[i].At = now
	}
	return q.reviewInput
}

func TestReviewRandomEquivalence(t *testing.T) {
	for seed := range 256 {
		t.Run(fmt.Sprintf("seed-%d", seed), func(t *testing.T) {
			compareReview(t, randomReview(int64(seed)), false)
		})
	}
}

func TestReviewInvalidEquivalence(t *testing.T) {
	for name, breakInput := range map[string]func(*reviewInput){
		"missing_owner":       func(q *reviewInput) { q.Owners = q.Owners[1:] },
		"duplicate_owner":     func(q *reviewInput) { q.Owners[1] = q.Owners[0] },
		"seq_gap":             func(q *reviewInput) { q.Evidence.Events[2].Seq++ },
		"reverse_time":        func(q *reviewInput) { q.Evidence.Events[1].At-- },
		"unknown_event":       func(q *reviewInput) { q.Evidence.Events[1].Kind = "INVALID" },
		"empty_event_id":      func(q *reviewInput) { q.Evidence.Events[0].ID = "" },
		"future_acceptance":   func(q *reviewInput) { q.Evidence.Events[0].Order = 2 },
		"wrong_order_id":      func(q *reviewInput) { q.Evidence.Report.Orders[0].ID++ },
		"future_cancel":       func(q *reviewInput) { q.Evidence.Events[3].Order = 4 },
		"negative_cancel":     func(q *reviewInput) { q.Evidence.Events[3].Order = -1 },
		"extra_cancel":        func(q *reviewInput) { q.Evidence.Events[12].Order = 1 },
		"zero_buy":            func(q *reviewInput) { q.Evidence.Report.Trades[0].Buy = 0 },
		"unknown_sell":        func(q *reviewInput) { q.Evidence.Report.Trades[0].Sell = 1 << 62 },
		"canceled_buy":        func(q *reviewInput) { q.Evidence.Report.Trades[0].Buy = 1 },
		"wrong_trade_id":      func(q *reviewInput) { q.Evidence.Events[7].TradeID = "" },
		"overfill":            func(q *reviewInput) { q.Evidence.Report.Trades[0].Qty++ },
		"unmatched_execution": func(q *reviewInput) { q.Evidence.Report.Trades = nil },
		"incomplete_history":  func(q *reviewInput) { q.Evidence.Events = q.Evidence.Events[:3] },
		"missing_cancel":      func(q *reviewInput) { q.Evidence.Events = q.Evidence.Events[:12] },
		"window":              func(q *reviewInput) { q.Rules.Window = 0 },
		"levels":              func(q *reviewInput) { q.Rules.Levels = 1 },
		"ratio":               func(q *reviewInput) { q.Rules.Ratio = 10001 },
		"rule_id":             func(q *reviewInput) { q.ID = "" },
	} {
		t.Run(name, func(t *testing.T) {
			q := tiedTrace()
			breakInput(&q)
			compareReview(t, q, true)
		})
	}
}
