package oms

import (
	"strconv"
	"testing"
)

func TestSnapshotOwnership(t *testing.T) {
	var empty Session
	if balances, orders := empty.Snapshot(); balances == nil || len(balances) != 0 || orders != nil {
		t.Fatal("changed empty snapshot")
	}
	for _, shared := range []bool{false, true} {
		s := setup(t)
		want := Balance{Cash: 101000, HeldCash: 101000, Shares: 100}
		if shared {
			want.Cash = 120000
			s.shared = map[string]funds{"A": {cash: want.Cash}}
		}
		if d := s.Submit(buy); d.Status != "ROUTED" {
			t.Fatal(d)
		}
		balances, orders := s.Snapshot()
		delete(balances, "A")
		orders[0].Remaining = 0
		again, live := s.Snapshot()
		if again["A"] != want || live[0].Remaining != buy.Qty {
			t.Fatalf("shared=%v: balances %v orders %v", shared, again, live)
		}
	}
}

// Exercise construction, local admission and a full snapshot. Keep account
// generation outside the timer. This excludes child processes and durability.
func BenchmarkSessionAccounts(b *testing.B) {
	rules := loadBatch(b).Rules
	for _, n := range []int{2, 2048} {
		b.Run(strconv.Itoa(n), func(b *testing.B) {
			opening := make(map[string]Balance, n)
			requests := make([]Request, n)
			for i := range requests {
				q := buy
				q.Account = strconv.Itoa(i)
				opening[q.Account] = Balance{Cash: 101000}
				requests[i] = q
			}
			b.ReportAllocs()
			for b.Loop() {
				s, err := New(date, rules, opening)
				if err != nil {
					b.Fatal(err)
				}
				s.SetControls(ready)
				for i, q := range requests {
					s.Enable(q.Account, true)
					d := s.Submit(q)
					if d.Order != int64(i+1) || d.Status != "ROUTED" || d.RuleID != s.ruleID {
						b.Fatal(d)
					}
				}
				balances, orders := s.Snapshot()
				if len(orders) != n || len(balances) != n || balances["0"].HeldCash != 101000 {
					b.Fatal("incomplete session")
				}
			}
		})
	}
}
