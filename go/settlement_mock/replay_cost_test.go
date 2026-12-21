package settlement

import (
	"bytes"
	"fmt"
	"path/filepath"
	"slices"
	"testing"

	"onemarket/go/internal/reference"
	"onemarket/go/oms"
)

// Same 512 trades, 63-leg bursts and duplicate as the original Python trial.
// Time 20 advances including one unchanged projection, excluding source
// verification and disk writes.
func BenchmarkReceiptProjection512(b *testing.B) {
	dir := b.TempDir()
	c, first, late := recoveryPortfolio512(b, dir)
	s, err := settlementSource("../..", filepath.Join(dir, "opening.json"), filepath.Join(dir, "portfolio"), c.Head)
	if err != nil {
		b.Fatal(err)
	}
	c.Receipts, c.AsOf = []Receipt{}, s.cfg.Date
	batches := []delivery{{"open", c}}
	add := func(name, date string, rows []Receipt) {
		for i := 0; i < len(rows); i += 63 {
			c.Receipts, c.AsOf = rows[i:min(i+63, len(rows))], date
			batches = append(batches, delivery{fmt.Sprintf("%s-%d", name, i), c})
			if len(batches) == 2 {
				batches = append(batches, delivery{"duplicate", c})
			}
		}
	}
	add("first", "2026-12-16", first)
	add("delayed", "2026-12-17", late)
	if len(batches) != 20 {
		b.Fatal("unexpected revision count")
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		h := receiptHistory{source: s, seen: map[string]bool{}, legs: map[legKey]Receipt{}}
		for _, d := range batches {
			if _, err := h.advance(d); err != nil {
				b.Fatal(err)
			}
		}
		if h.last.Hash != "ea1a7c45d1a5a1c97a6b7c9a0d1a0243d1ffc8e3fd2ac0fbf0e1f93bb9c23267" {
			b.Fatal("changed 512-trade settlement", h.last.Hash)
		}
	}
}

// Keep the original ledger test harness exercising both stages, including
// the negative controls that deliberately mutate the verified close.
func (l *portfolioLedger) build(v oms.VerifiedPortfolio, rules Rules, c portfolioScenario) error {
	s := portfolioSource{}
	if err := s.prepare(v, rules); err != nil {
		return err
	}
	return l.settle(s, c)
}

func TestReceiptPrefixParity(t *testing.T) {
	archive, c := closedTwoLanes(t)
	source, err := settlementSource("../..", portfolioOpening, archive, c.Head)
	if err != nil {
		t.Fatal(err)
	}
	canonical := func(v any) []byte {
		t.Helper()
		raw, err := reference.Canonical(v)
		if err != nil {
			t.Fatal(err)
		}
		return raw
	}
	// Every permutation of the fixture's four due legs, including both
	// orderings of each pair. Original fixture order is canonical.
	legs := c.Receipts
	if len(legs) != 4 {
		t.Fatal("expected four confirmations")
	}
	var permutations int
	var visit func([]int)
	visit = func(order []int) {
		if len(order) < len(legs) {
			for i := range legs {
				if !slices.Contains(order, i) {
					visit(append(order, i))
				}
			}
			return
		}
		permutations++
		h := receiptHistory{source: source, seen: map[string]bool{}, legs: map[legKey]Receipt{}}
		var saved []receiptAck
		var expected [][]byte
		for i := 0; i <= len(order); i++ {
			d := delivery{fmt.Sprintf("rev-%d", i), c}
			d.Receipts = []Receipt{}
			if i == 0 {
				d.AsOf = source.cfg.Date
			} else {
				d.Receipts = []Receipt{legs[order[i-1]]}
			}
			got, err := h.advance(d)
			if err != nil {
				t.Fatal(err)
			}
			sc := d.portfolioScenario
			sc.Receipts = []Receipt{}
			for j, r := range legs {
				if slices.Contains(order[:i], j) {
					sc.Receipts = append(sc.Receipts, r)
				}
			}
			raw := canonical(sc)
			encoded, err := appendScenario(nil, sc)
			if err != nil || !bytes.Equal(raw, encoded) {
				t.Fatalf("scenario %v: %v", order[:i], err)
			}
			state, err := source.project(sc, reference.Hash(raw))
			if err != nil {
				t.Fatal(err)
			}
			want := portfolioResult{reference.Hash(canonical(state)), state}
			saved = append(saved, receiptAck{"receipt", i + 1, got})
			expected = append(expected, canonical(receiptAck{"receipt", i + 1, want}))
		}
		// A late conflict and the final, fully settled projection must not
		// mutate any already returned ledger, balance or serialized bytes.
		bad := delivery{"conflict", c}
		bad.Receipts = []Receipt{legs[0]}
		bad.Receipts[0].Cash++
		if _, err := h.advance(bad); err == nil {
			t.Fatal("accepted conflict")
		}
		for j, ack := range saved {
			actual, err := appendAck(nil, ack)
			if err != nil || !bytes.Equal(expected[j], actual) || !bytes.Equal(expected[j], canonical(ack)) {
				t.Fatalf("prefix %v changed after replay: %v", order[:j], err)
			}
		}
	}
	visit(nil)
	if permutations != 24 {
		t.Fatal(permutations)
	}
}

func TestReceiptDateOnly(t *testing.T) {
	archive, c := closedTwoLanes(t)
	s, err := settlementSource("../..", portfolioOpening, archive, c.Head)
	if err != nil {
		t.Fatal(err)
	}
	h := receiptHistory{source: s, seen: map[string]bool{}, legs: map[legKey]Receipt{}}
	c.Receipts = []Receipt{}
	c.AsOf = s.cfg.Date
	open, err := h.advance(delivery{"open", c})
	if err != nil || open.State.Ledger.Pending != 2 {
		t.Fatal("open", err, open)
	}
	saved, err := reference.Canonical(open)
	if err != nil {
		t.Fatal(err)
	}
	c.AsOf = "2026-12-15"
	due, err := h.advance(delivery{"due", c})
	l := due.State.Ledger
	if err != nil || due.Hash == open.Hash || l.Pending != 1 || l.Settled != 0 || len(l.Exceptions) != 1 ||
		l.Exceptions[0].Reason != "MISSING_CONFIRMATION" || !l.Reconciled {
		t.Fatal("due", err, due)
	}
	c.AsOf = s.cfg.Date
	if _, err := h.advance(delivery{"backdate", c}); err == nil {
		t.Fatal("backdated empty delivery")
	}
	if raw, err := reference.Canonical(open); err != nil || !bytes.Equal(raw, saved) {
		t.Fatal("changed baseline", err)
	}
}
