package surveillance

import (
	"fmt"
	"reflect"
	"testing"

	"onemarket/go/oms"
)

func sample(prices []int64, overlap bool) oms.Evidence {
	a := oms.Evidence{Batch: oms.Batch{Accounts: map[string]oms.Balance{"A": {}}}, Report: oms.Report{JournalHash: "synthetic-journal"}}
	add := func(kind string, id int64) {
		seq := int64(len(a.Events) + 1)
		a.Events = append(a.Events, oms.Activity{Seq: seq, At: seq * 10, ID: fmt.Sprint("event-", seq), Kind: kind, Order: id})
	}
	for i, p := range prices {
		id := int64(i + 1)
		a.Report.Orders = append(a.Report.Orders, oms.Order{ID: id, Request: oms.Request{Account: "A", Side: "BUY", Price: p, Qty: 10}})
		add("ACCEPTED", id)
		if !overlap {
			add("CANCELED", id)
		}
	}
	if overlap {
		for i := range prices {
			add("CANCELED", int64(i+1))
		}
	}
	return a
}

func TestPropertyLayers(t *testing.T) {
	owners := []Owner{{"A", "subscriber"}}
	for n := 2; n <= 50; n++ {
		prices := make([]int64, n)
		for i := range prices {
			prices[i] = int64(1000 + i*5)
		}
		for _, scenario := range []string{"overlap", "one_price", "nonoverlap", "late", "mixed"} {
			r := Rules{Window: int64(n) * 10, Large: 1000, Levels: n, MinCancels: n + 1, Ratio: 10000}
			a := sample(prices, scenario != "nonoverlap")
			switch scenario {
			case "one_price":
				a.Report.Orders[0].Price = prices[1]
			case "late":
				r.Window--
			case "mixed":
				a.Report.Orders[0].Side = "SELL"
			}
			cases, err := Review(a, owners, r, "test")
			if err != nil {
				t.Fatal(err)
			}
			if scenario == "overlap" {
				if len(cases) != 1 || cases[0].Pattern != "LAYERING" || len(cases[0].Evidence) != 2*n {
					t.Fatal(n, cases)
				}
			} else if len(cases) > 0 {
				t.Fatal("false positive", scenario, n)
			}
			again, err := Review(a, owners, r, "test")
			if err != nil || !reflect.DeepEqual(cases, again) {
				t.Fatal("replay", err)
			}
		}
	}
}

func TestInvalidEvidenceAndRules(t *testing.T) {
	for i := 0; i < 6; i++ {
		a := sample([]int64{1000, 1005}, true)
		r := Rules{Window: 30, Large: 10, Levels: 2, MinCancels: 2, Ratio: 10000}
		owners := []Owner{{"A", "subscriber"}}
		switch i {
		case 0:
			r.Ratio++
		case 1:
			a.Events[2].At = 0
		case 2:
			a.Events = a.Events[:3]
		case 3:
			a.Events[3].Order = 1
		case 4:
			owners = append(owners, owners...)
		case 5:
			a.Events[0].Kind = "SANCTION"
		}
		if cases, err := Review(a, owners, r, "test"); err == nil || len(cases) > 0 {
			t.Fatal("accepted invalid evidence", i)
		}
	}
}
