package surveillance

import (
	"encoding/json"
	"fmt"
	"os"
	"testing"

	"onemarket/go/internal/reference"
	"onemarket/go/oms"
)

type reviewInput struct {
	Evidence oms.Evidence
	Owners   []Owner
	Rules    Rules
	ID       string
}

// These generated traces exercise Review directly. Only verifiedReview
// below obtains its evidence from a replayed synthetic exchange session.
type reviewTrace struct {
	reviewInput
	remaining []int64
}

func newTrace(owners ...Owner) *reviewTrace {
	q := &reviewTrace{}
	q.Owners = owners
	q.ID = "generated-test-rules"
	q.Evidence.Report.JournalHash = "generated-test-journal"
	q.Evidence.Batch.Accounts = make(map[string]oms.Balance)
	for _, owner := range owners {
		q.Evidence.Batch.Accounts[owner.Account] = oms.Balance{Cash: 100_000_000_000, Shares: 1_000_000}
	}
	return q
}

func (q *reviewTrace) event(kind string, id int64, trade string) {
	seq := int64(len(q.Evidence.Events) + 1)
	q.Evidence.Events = append(q.Evidence.Events, oms.Activity{
		Seq: seq, At: seq * 1000, Kind: kind, ID: fmt.Sprint("event-", seq), Order: id, TradeID: trade,
	})
}

func (q *reviewTrace) enter(account, side string, price, qty int64) int64 {
	id := int64(len(q.remaining) + 1)
	order := oms.Order{ID: id, Request: oms.Request{Account: account, Key: fmt.Sprint(id),
		Side: side, Instrument: 123456, Price: price, Qty: qty}}
	q.Evidence.Report.Orders = append(q.Evidence.Report.Orders, order)
	q.remaining = append(q.remaining, qty)
	q.event("ACCEPTED", id, "")
	return id
}

func (q *reviewTrace) fill(buy, sell, qty int64) {
	id := fmt.Sprint("trade-", len(q.Evidence.Report.Trades)+1)
	price := q.Evidence.Report.Orders[min(buy, sell)-1].Price
	q.Evidence.Report.Trades = append(q.Evidence.Report.Trades, oms.Trade{
		ID: id, Instrument: 123456, Buy: buy, Sell: sell, Qty: qty, Price: price,
	})
	q.remaining[buy-1] -= qty
	q.remaining[sell-1] -= qty
	q.event("TRADE", 0, id)
}

func (q *reviewTrace) close(id int64) {
	kind := "CANCELED"
	if q.remaining[id-1] == 0 {
		kind = "NOT_OPEN"
	}
	q.Evidence.Report.Orders[id-1].Status = kind
	q.event(kind, id, "")
}

func reviewPack(t testing.TB) (reference.Pack[Rules], string) {
	t.Helper()
	var pack reference.Pack[Rules]
	hash, err := reference.Read("../../config/rules/syn-review.r1.json", &pack)
	if err != nil {
		t.Fatal(err)
	}
	return pack, "sha256:" + hash
}

var workloads = []string{"Trading", "NoMatch", "CancelHeavy"}

func generatedReview(t testing.TB, kind string, n int) reviewInput {
	t.Helper()
	q := newTrace(Owner{"A", "A"}, Owner{"B", "B"})
	pack, id := reviewPack(t)
	q.Rules, q.ID = pack.Rules, id
	switch kind {
	case "Trading":
		// Cross pairs at several prices. One quarter of the bids
		// retain ten shares which are canceled before the next cross.
		for i := range n / 2 {
			price, qty := int64(1000+i%5*5), int64(10+i%8*10)
			extra := int64(0)
			if i%4 == 0 {
				extra = 10
			}
			buy := q.enter("A", "BUY", price, qty+extra)
			sell := q.enter("B", "SELL", price, qty)
			q.fill(buy, sell, qty)
			q.close(buy)
			q.close(sell)
		}
		return q.reviewInput
	case "NoMatch":
		// A has many large, short-lived bids and many buy fills, but
		// never a sell fill. Two price levels and a 2/3 cancellation
		// ratio remain below the pinned review thresholds.
		for i := range n / 2 {
			q.enter("A", "BUY", int64(980+5*(i%2)), 100)
		}
		for range n / 4 {
			buy := q.enter("A", "BUY", 1000, 10)
			sell := q.enter("B", "SELL", 1000, 10)
			q.fill(buy, sell, 10)
		}
	case "CancelHeavy":
		// Only the last order adds a third level. Emit the full
		// cancellation case as well as the three oldest representatives.
		for i := range n - 1 {
			q.enter("A", "BUY", int64(980+5*(i%2)), 100)
		}
		q.enter("A", "BUY", 990, 100)
	default:
		t.Fatalf("unknown workload %q", kind)
	}
	for i := range n {
		q.close(int64(i + 1))
	}
	return q.reviewInput
}

func verifiedReview(t testing.TB, name string) reviewInput {
	t.Helper()
	const fixtures = "../../tests/fixtures/posttrade/"
	const market = "../../tests/fixtures/sim/syn-book.r1.json"
	const bin = "../../build/release/cpp"
	t.Setenv("ONEMARKET_ENV", "SIM")
	if _, err := os.Stat(bin + "/exchange_sim/exchange-sim"); os.IsNotExist(err) {
		t.Skip("local exchange build required for verified fixtures")
	}
	read := func(path string, out any) {
		t.Helper()
		raw, err := os.ReadFile(fixtures + path)
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(raw, out); err != nil {
			t.Fatal(err)
		}
	}
	var scenario struct {
		Label   string
		Owners  []Owner
		Intent  string `json:"intent_hash"`
		Journal string `json:"journal_hash"`
		ID      string `json:"surveillance_rule_set_id"`
	}
	var golden struct {
		State struct {
			Cases []Case `json:"review_cases"`
		}
	}
	read(name+".json", &scenario)
	read("expected-"+name+".json", &golden)
	var batch oms.Batch
	if name == "review" {
		read("activity.json", &batch)
	} else {
		read("../sim/batch.json", &batch)
	}
	dir := t.TempDir()
	if _, err := oms.RunBatch(dir, market, bin, batch); err != nil {
		t.Fatal(err)
	}
	a, err := oms.VerifyCompleted(dir, market, bin)
	if err != nil {
		t.Fatal(err)
	}
	pack, id := reviewPack(t)
	if scenario.Label != reference.Label || a.IntentHash != scenario.Intent || a.Report.JournalHash != scenario.Journal ||
		id != scenario.ID || pack.Label != reference.Label || pack.Effective > batch.Date ||
		len(pack.Requires) != 1 || pack.Requires[0] != batch.Rules.Market {
		t.Fatal("fixture identity or dated review pack mismatch")
	}
	q := reviewInput{a, scenario.Owners, pack.Rules, id}
	got := compareReview(t, q, false)
	assertSameJSON(t, got, golden.State.Cases)
	return q
}

// Inputs, golden checks and private exchange replay are outside the timer.
// Each iteration includes collection, validation, search and evidence emission.
func runReviewPair(b *testing.B, q reviewInput) {
	for _, impl := range []struct {
		name string
		run  func(oms.Evidence, []Owner, Rules, string) ([]Case, error)
	}{{"Frozen", frozenReview}, {"Current", Review}} {
		b.Run(impl.name, func(b *testing.B) {
			b.ReportAllocs()
			for b.Loop() {
				if _, err := impl.run(q.Evidence, q.Owners, q.Rules, q.ID); err != nil {
					b.Fatal(err)
				}
			}
		})
	}
}

func BenchmarkReview(b *testing.B) {
	for _, kind := range workloads {
		for _, n := range []int{128, 512, 2048} {
			b.Run(fmt.Sprintf("%s/%d", kind, n), func(b *testing.B) {
				q := generatedReview(b, kind, n)
				compareReview(b, q, false)
				runReviewPair(b, q)
			})
		}
	}
}

func BenchmarkReviewVerified(b *testing.B) {
	for _, name := range []string{"review", "clean"} {
		b.Run(name, func(b *testing.B) {
			runReviewPair(b, verifiedReview(b, name))
		})
	}
}
