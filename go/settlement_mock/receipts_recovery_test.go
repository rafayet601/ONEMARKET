package settlement

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"

	"onemarket/go/internal/reference"
	"onemarket/go/oms"
)

// Exercise the same public boundary as receiptctl on every call. No cached
// source, working ledger, archive handle or decoded delivery survives a call.
type recoveryRun func(string, ...string) ([]byte, error)

func recoveryClient(opening, source, head, inbox string) recoveryRun {
	return func(parent string, inputs ...string) ([]byte, error) {
		return RunReceipts("../..", opening, source, head, inbox, parent, inputs...)
	}
}

func (run recoveryRun) require(t *testing.T, parent string, inputs ...string) []byte {
	t.Helper()
	raw, err := run(parent, inputs...)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func (run recoveryRun) refuse(t *testing.T, parent string, inputs ...string) {
	t.Helper()
	if raw, err := run(parent, inputs...); err == nil || raw != nil {
		t.Fatalf("unexpected acknowledgement from %s with %d deliveries: %v", parent, len(inputs), err)
	}
}

func recoveryAck(t *testing.T, raw []byte) receiptAck {
	t.Helper()
	var ack receiptAck
	if err := json.Unmarshal(raw, &ack); err != nil {
		t.Fatal(err)
	}
	return ack
}

func recoveryWrite(t testing.TB, path string, value any) string {
	t.Helper()
	raw, err := reference.Canonical(value)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	return reference.Hash(raw)
}

func recoveryFiles(t *testing.T, dir string) map[string]string {
	t.Helper()
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	files := make(map[string]string, len(entries))
	for _, entry := range entries {
		b, err := os.ReadFile(filepath.Join(dir, entry.Name()))
		if err != nil {
			t.Fatal(err)
		}
		files[entry.Name()] = reference.Hash(b)
	}
	return files
}

func TestReceiptRecoveryRehashedCorruption(t *testing.T) {
	source, c := closedTwoLanes(t)
	open := receiptInput(t, "open", c, "2026-12-12")
	cash := receiptInput(t, "cash", c, c.AsOf, c.Receipts[0], c.Receipts[2])
	a := receiptInput(t, "first", c, c.AsOf, c.Receipts[1])
	b := receiptInput(t, "second", c, c.AsOf, c.Receipts[3])
	next := receiptInput(t, "next", c, c.AsOf, c.Receipts[0])
	for name, change := range map[string]func(*receiptRecord){
		"ledger":                func(r *receiptRecord) { r.StateHash = reference.Hash([]byte("wrong projection")) },
		"different disposition": func(r *receiptRecord) { r.Delivery.Receipts[0].Result = "FAILED" },
		"duplicate identity":    func(r *receiptRecord) { r.Delivery.ID = "open" },
		"foreign source":        func(r *receiptRecord) { r.Delivery.Head = reference.Hash([]byte("other portfolio")) },
	} {
		t.Run(name, func(t *testing.T) {
			dir := filepath.Join(t.TempDir(), "inbox")
			run := recoveryClient(portfolioOpening, source, c.Head, dir)
			early := run.require(t, genesis, open, cash)
			tip := run.require(t, recoveryAck(t, early).Head, a, b)
			if !bytes.Equal(early, run.require(t, genesis, open, cash)) {
				t.Fatal("valid historical acknowledgement changed")
			}
			// All outer hashes, including the supplied tip, agree. Only
			// re-executing the suffix detects the forged third record.
			parent := recoveryAck(t, early).Head
			for i := 3; i <= 4; i++ {
				path := filepath.Join(dir, fmt.Sprintf("%08d.json", i))
				var rec receiptRecord
				if _, err := reference.Read(path, &rec); err != nil {
					t.Fatal(err)
				}
				if i == 3 {
					change(&rec)
				}
				rec.Previous = parent
				parent = recoveryWrite(t, path, rec)
			}
			if parent == recoveryAck(t, tip).Head {
				t.Fatal("test did not change the chain")
			}
			before := recoveryFiles(t, dir)
			run.refuse(t, genesis, open, cash)
			run.refuse(t, parent)
			run.refuse(t, parent, next)
			if !maps.Equal(before, recoveryFiles(t, dir)) {
				t.Fatal("refusal changed evidence")
			}
		})
	}
}

func TestReceiptRecoveryCompetingGroups(t *testing.T) {
	source, c := closedTwoLanes(t)
	open := receiptInput(t, "open", c, "2026-12-12")
	dir := filepath.Join(t.TempDir(), "inbox")
	run := recoveryClient(portfolioOpening, source, c.Head, dir)
	start := run.require(t, genesis, open)
	parent := recoveryAck(t, start).Head
	// Same delivery IDs on both forks. One pays B, the other pays C.
	// Compute legal snapshots before racing the same batches and retries.
	var group [2][]string
	var middle, end [2][]byte
	for i := range group {
		group[i] = []string{
			receiptInput(t, "cash", c, c.AsOf, c.Receipts[i*2]),
			receiptInput(t, "stock", c, c.AsOf, c.Receipts[i*2+1]),
		}
		clean := recoveryClient(portfolioOpening, source, c.Head, filepath.Join(t.TempDir(), "inbox"))
		middle[i] = clean.require(t, genesis, open, group[i][0])
		end[i] = clean.require(t, parent, group[i]...)
	}

	type response struct {
		raw []byte
		err error
	}
	startRace := make(chan struct{})
	var wg sync.WaitGroup
	submit := func(pin string, paths ...string) *response {
		result := new(response)
		wg.Go(func() {
			<-startRace
			result.raw, result.err = run(pin, paths...)
		})
		return result
	}
	retry, baseline := submit(genesis, open), submit(parent)
	var writes [2][2]*response
	var halfway, tip [2]*response
	for i := range group {
		for j := range writes[i] {
			writes[i][j] = submit(parent, group[i]...)
		}
		halfway[i] = submit(recoveryAck(t, middle[i]).Head)
		tip[i] = submit(recoveryAck(t, end[i]).Head)
	}
	close(startRace)
	wg.Wait()

	check := func(got *response, want []byte) {
		t.Helper()
		if want == nil {
			if got.err == nil || got.raw != nil {
				t.Fatal("conflicting or intermediate state acknowledged")
			}
		} else if got.err != nil || !bytes.Equal(got.raw, want) {
			t.Fatal("missing or inconsistent acknowledgement", got.err)
		}
	}
	// A pinned read may precede or follow the commit. No reader can
	// observe an intermediate revision of an uninterrupted group.
	checkRead := func(got *response, possible []byte) {
		t.Helper()
		if got.err != nil {
			possible = nil
		}
		check(got, possible)
	}
	check(retry, start)
	checkRead(baseline, start)
	winner := 0
	if writes[0][0].err != nil {
		winner = 1
	}
	for i := range group {
		var want []byte
		if i == winner {
			want = end[i]
		}
		for _, result := range writes[i] {
			check(result, want)
		}
		check(halfway[i], nil)
		checkRead(tip[i], want)
	}
	final := recoveryAck(t, end[winner])
	if !bytes.Equal(run.require(t, final.Head), end[winner]) || len(recoveryFiles(t, dir)) != 3 {
		t.Fatal("writer group interleaved or appended twice")
	}
	// The losing pair can still settle, once under fresh IDs.
	rest := c.Receipts[2*(1-winner) : 2*(1-winner)+2]
	again := run.require(t, final.Head, receiptInput(t, "finish", c, c.AsOf, rest...))
	if got := recoveryAck(t, again); got.Sequence != 4 || got.Projection.Hash != "dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998" {
		t.Fatal("fork recovery failed to match the clean settlement")
	}
}

// Two 512-order waves. Each ten-share sale immediately reverses in the
// trading book. A single posted leg or a duplicate transfer will put the
// settlement ledger out of balance even though every trade account ends flat.
func recoveryPortfolio512(t testing.TB, dir string) (portfolioScenario, []Receipt, []Receipt) {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	const bin = "../../build/release/cpp"
	if _, err := os.Stat(bin + "/exchange_sim/continuous-book"); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	var cfg oms.PortfolioConfig
	var c portfolioScenario
	if _, err := reference.Read(portfolioOpening, &cfg); err != nil {
		t.Fatal(err)
	}
	if _, err := reference.Read(portfolioScenarioPath, &c); err != nil {
		t.Fatal(err)
	}
	source, opening := filepath.Join(dir, "portfolio"), filepath.Join(dir, "opening.json")
	cfg.Step = 250000000
	recoveryWrite(t, opening, cfg)
	waves := []oms.Wave{{}, {Close: true}}
	first, late := make([]Receipt, 512), make([]Receipt, 512)
	for j := range first {
		lane := j / 2 % 2
		symbol := cfg.Instruments[lane]
		seller, buyer := []string{"B", "C"}[lane], "A"
		if j%2 != 0 {
			seller, buyer = buyer, seller
		}
		w := &waves[j/256]
		w.Requests = append(w.Requests,
			oms.Instruction{Account: seller, Key: fmt.Sprint(2*j + 1), Instrument: symbol, Action: "SELL", Price: 1000, Qty: 10},
			oms.Instruction{Account: buyer, Key: fmt.Sprint(2*j + 2), Instrument: symbol, Action: "BUY", Price: 1000, Qty: 10})
		id := fmt.Sprintf("C-%d-%d-1", symbol, 4*(j/4)+2*(1+j%2))
		due := []string{"2026-12-15", "2026-12-16"}[lane]
		first[j] = Receipt{id, "CASH", due, 10000, 0, "READY"}
		late[j] = Receipt{id, "SECURITIES", due, 0, 10, "READY"}
		if lane == 1 {
			first[j], late[j] = late[j], first[j]
		}
	}
	if err := oms.RunContinuous(source, "../../tests/fixtures/sim", bin, cfg, genesis, waves, func(ack oms.Acknowledgement) error {
		if len(ack.Record.Trades) != 256 {
			return fmt.Errorf("expected 256 trades in wave %d", ack.Record.Sequence)
		}
		c.Head = ack.Head
		return nil
	}); err != nil {
		t.Fatal(err)
	}

	return c, first, late
}

func TestReceiptRecoveryFullHistory(t *testing.T) {
	dir := t.TempDir()
	source, inbox, opening := filepath.Join(dir, "portfolio"), filepath.Join(dir, "inbox"), filepath.Join(dir, "opening.json")
	c, first, late := recoveryPortfolio512(t, dir)
	// One baseline, one pair, 511 first legs and 511 late counterparts.
	// Every revision changes the scenario and must have a distinct state digest.
	var inputs []string
	add := func(date string, rows ...Receipt) {
		id := fmt.Sprintf("delivery-%04d", len(inputs)+1)
		path := filepath.Join(dir, id+".json")
		d := delivery{id, c}
		d.AsOf, d.Receipts = date, append([]Receipt{}, rows...)
		recoveryWrite(t, path, d)
		inputs = append(inputs, path)
	}
	add("2026-12-12")
	add(c.AsOf, first[0], late[0])
	for _, leg := range first[1:] {
		add(c.AsOf, leg)
	}
	for _, leg := range late[1:] {
		add("2026-12-17", leg)
	}
	run := recoveryClient(opening, source, c.Head, inbox)
	early := run.require(t, genesis, inputs[:65]...)
	partial := recoveryAck(t, early)
	checkRecoveryLedger(t, partial, first, false)
	// Simulate a lost response to a committed prefix. Resume from the
	// original parent and run the remaining 959 commands under one lock.
	raw := run.require(t, genesis, inputs...)
	final := recoveryAck(t, raw)
	checkRecoveryLedger(t, final, first, true)
	before := recoveryFiles(t, inbox)
	if len(before) != 1024 {
		t.Fatalf("stored %d revisions", len(before))
	}
	seen := map[string]bool{}
	prior := genesis
	for n := 1; n <= 1024; n++ {
		name := fmt.Sprintf("%08d.json", n)
		var record receiptRecord
		if _, err := reference.Read(filepath.Join(inbox, name), &record); err != nil {
			t.Fatal(err)
		}
		if record.Sequence != n || record.Previous != prior || record.Delivery.ID != fmt.Sprintf("delivery-%04d", n) ||
			len(record.StateHash) != 64 || seen[record.StateHash] {
			t.Fatalf("broken chain or reused projection at %d", n)
		}
		seen[record.StateHash] = true
		prior = before[name]
		if n == 65 && (partial.Head != prior || partial.Projection.Hash != record.StateHash) ||
			n == 1024 && (final.Head != prior || final.Projection.Hash != record.StateHash) {
			t.Fatalf("acknowledgement does not match stored revision %d", n)
		}
	}
	c.AsOf = "2026-12-17"
	c.Receipts = append(slices.Clone(first), late...)
	slices.SortFunc(c.Receipts, func(a, b Receipt) int {
		if a.TradeID == b.TradeID {
			return strings.Compare(a.Leg, b.Leg)
		}
		return strings.Compare(a.TradeID, b.TradeID)
	})
	scenario := filepath.Join(dir, "scenario.json")
	recoveryWrite(t, scenario, c)
	oneShot, err := RunPortfolio("../..", opening, source, c.Head, scenario)
	if err != nil {
		t.Fatal(err)
	}
	var report struct{ Projection json.RawMessage }
	if err := json.Unmarshal(raw, &report); err != nil || !bytes.Equal(report.Projection, oneShot) {
		t.Fatal("final settlement differed from canonical one-shot output", err)
	}
	// A saturated archive must still open and revalidate all 1,024 records
	// for an exact retry. Only a new revision should run into the limit.
	if !bytes.Equal(early, run.require(t, genesis, inputs[:65]...)) {
		t.Fatal("earlier acknowledgement changed during full replay")
	}
	run.refuse(t, final.Head, receiptInput(t, "overflow", c, c.AsOf, first[0]))
	if !maps.Equal(before, recoveryFiles(t, inbox)) {
		t.Fatal("retry or overflow changed the full history")
	}
}

// Check both legs and every exception by trade ID. At the early checkpoint
// only A's first purchase from B has both confirmations. Its reversal and
// all other trades are still due. No partial payment can be posted.
func checkRecoveryLedger(t *testing.T, ack receiptAck, first []Receipt, complete bool) {
	t.Helper()
	l := ack.Projection.State.Ledger
	sequence, settled := 65, 1
	var paid int64 = 10
	if complete {
		sequence, settled, paid = 1024, 512, 0
	}
	if ack.Sequence != sequence || !l.Reconciled || l.Pending != 0 || l.Settled != settled ||
		len(l.Exceptions) != 512-settled || len(l.Obligations) != 512 || len(l.Positions) != 3 {
		t.Fatalf("invalid settlement counts at revision %d", ack.Sequence)
	}
	positions := []portfolioPosition{
		{"A", 100000, 100000 - 1000*paid, []holding{{123456, 0, paid}, {123457, 0, 0}}},
		{"B", 0, 1000 * paid, []holding{{123456, 60, 60 - paid}, {123457, 0, 0}}},
		{"C", 0, 0, []holding{{123456, 0, 0}, {123457, 60, 60}}},
	}
	for i, p := range positions {
		actual := l.Positions[i]
		if p.Account != actual.Account || p.Projected != actual.Projected || p.Settled != actual.Settled || !slices.Equal(p.Holdings, actual.Holdings) {
			t.Fatalf("incorrect ledger at revision %d for %s: %+v", sequence, p.Account, actual)
		}
	}
	expected := make(map[string]int, len(first))
	for i, row := range first {
		expected[row.TradeID] = i
	}
	missing := 0
	for _, o := range l.Obligations {
		index, ok := expected[o.Trade.ID]
		if !ok || o.Cash != 10000 || o.Trade.Qty != 10 || o.Due != first[index].Date {
			t.Fatalf("unknown, repeated or misvalued execution %s", o.Trade.ID)
		}
		lane := index / 2 % 2
		buyer, seller := "A", []string{"B", "C"}[lane]
		if index%2 != 0 {
			buyer, seller = seller, buyer
		}
		if o.ID != ack.Projection.State.Head+"/exchange-sim/2026-12-12/"+o.Trade.ID ||
			o.Buyer != buyer || o.Seller != seller || o.Trade.Instrument != 123456+int64(lane) {
			t.Fatal("obligation bound to wrong trade or parties", o)
		}
		delete(expected, o.Trade.ID)
		if complete || index == 0 {
			if o.Status != "SETTLED" || o.CashLeg != "READY" || o.StockLeg != "READY" {
				t.Fatal("unposted pair", o)
			}
			continue
		}
		bank, stock := "MISSING", "MISSING"
		if index < 64 {
			if first[index].Leg == "CASH" {
				bank = "READY"
			} else {
				stock = "READY"
			}
		}
		exception := Exception{o.ID, "MISSING_CONFIRMATION", "SYNTHETIC_OPERATIONS"}
		if o.Status != "EXCEPTION" || o.CashLeg != bank || o.StockLeg != stock || l.Exceptions[missing] != exception {
			t.Fatal("incorrect exception", o)
		}
		missing++
	}
}
