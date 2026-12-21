package surveillance

import (
	"fmt"
	"reflect"
	"testing"

	"onemarket/go/oms"
)

func checkWindowCase(t *testing.T, a oms.Evidence, owners []Owner, rules Rules, pattern string, seqs ...int64) {
	t.Helper()
	cases, err := Review(a, owners, rules, "synthetic-window")
	if err != nil {
		t.Fatal(err)
	}
	if len(seqs) == 0 {
		if len(cases) != 0 {
			t.Fatal("unexpected evidence", cases)
		}
		return
	}
	var refs []Reference
	for _, seq := range seqs {
		e := a.Events[seq-1]
		refs = append(refs, Reference{Seq: seq, ID: e.ID, Time: e.At})
	}
	if len(cases) != 1 || cases[0].Pattern != pattern || cases[0].Participant != "P" ||
		cases[0].Status != "REVIEW" || !reflect.DeepEqual(cases[0].Evidence, refs) {
		t.Fatalf("got %+v, want %s citing %+v", cases, pattern, refs)
	}
}

func TestWindowOldestEligibleDuplicateAtFirstAnchor(t *testing.T) {
	a := sample([]int64{1000, 1000, 1000, 1005, 1010}, true)
	// Order 1 leaves just before the third price arrives at sequence 6.
	// Orders 2 and 3 overlap there, and the younger one cancels first.
	times := []int64{5, 5, 6, 6, 6, 6, 15, 15, 15, 15}
	for i, id := range []int64{1, 2, 3, 4, -1, 5, -4, -3, -5, -2} {
		e := &a.Events[i]
		e.At, e.Kind, e.Order = times[i], "ACCEPTED", id
		if id < 0 {
			e.Kind, e.Order = "CANCELED", -id
		}
	}
	owners := []Owner{{"A", "P"}}
	r := Rules{Window: 10, Large: 100, Levels: 3, MinCancels: 6, Ratio: 10000}
	checkWindowCase(t, a, owners, r, "LAYERING", 2, 4, 6, 7, 9, 10)
	r.Window--
	checkWindowCase(t, a, owners, r, "LAYERING", 3, 4, 6, 7, 8, 9)
	r.Window--
	checkWindowCase(t, a, owners, r, "")
}

func TestWindowEarliestEntryBeforeEarliestOppositeFill(t *testing.T) {
	owners := []Owner{{"A", "P"}, {"B", "P"}, {"C", "Q"}}
	a := oms.Evidence{Batch: oms.Batch{Accounts: map[string]oms.Balance{"A": {}, "B": {}, "C": {}}}}
	event := func(kind string, order int64, trade string) {
		seq := int64(len(a.Events) + 1)
		a.Events = append(a.Events, oms.Activity{Seq: seq, At: 42, ID: fmt.Sprint("e", seq),
			Kind: kind, Order: order, TradeID: trade})
	}
	enter := func(account, side string, qty int64) {
		id := int64(len(a.Report.Orders) + 1)
		q := oms.Request{Account: account, Side: side, Price: 1000, Qty: qty}
		a.Report.Orders = append(a.Report.Orders, oms.Order{ID: id, Request: q})
		event("ACCEPTED", id, "")
	}
	fill := func(buy, sell int64, id string) {
		a.Report.Trades = append(a.Report.Trades, oms.Trade{ID: id, Buy: buy, Sell: sell, Qty: 10})
		event("TRADE", 0, id)
	}
	enter("A", "BUY", 100)
	enter("A", "SELL", 100)
	enter("B", "BUY", 10)
	enter("C", "SELL", 10)
	fill(3, 4, "first")
	enter("B", "SELL", 20)
	enter("C", "BUY", 20)
	fill(6, 5, "second")
	fill(6, 5, "third")
	event("CANCELED", 2, "")
	event("CANCELED", 1, "")
	for i := int64(3); i <= 6; i++ {
		event("NOT_OPEN", i, "")
	}
	// Both large orders qualify at the same timestamp. Entry 1 wins even
	// though entry 2 sees an opposite fill earlier, at sequence 5.
	r := Rules{Window: 1, Large: 100, Levels: 2, MinCancels: 3, Ratio: 10000}
	checkWindowCase(t, a, owners, r, "SPOOFING", 1, 6, 8, 11)
	a.Report.Orders[0].Qty--
	checkWindowCase(t, a, owners, r, "SPOOFING", 2, 3, 5, 10)
}
