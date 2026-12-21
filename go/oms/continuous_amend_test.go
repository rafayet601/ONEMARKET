package oms

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func amend(old Instruction, key string, order, price, qty int64) Instruction {
	old.Key, old.Replaces, old.Price, old.Qty = key, order, price, qty
	return old
}

func decisions(t *testing.T, rec WaveRecord, want string) {
	t.Helper()
	var statuses []string
	for _, d := range rec.Decisions {
		statuses = append(statuses, d.Status)
	}
	if got := strings.Join(statuses, " "); got != want {
		t.Fatalf("wave %d: got %q, want %q", rec.Sequence, got, want)
	}
}

func TestAmendPartialCrossAndRetry(t *testing.T) {
	cfg := opening(t)
	cfg.Accounts[0].Cash = 60000
	cfg.Accounts[2].Shares[0] = 60
	x := cfg.Instruments[0]
	bid := newInstruction("A", "original", "BUY", x)
	bid.Price, bid.Qty = 995, 60
	sell := newInstruction("B", "first", "SELL", x)
	sell.Price, sell.Qty = 990, 20
	ask := newInstruction("C", "second", "SELL", x)
	ask.Qty = 20
	// A has 40100 cash after the first fill. Only 39800 remains held.
	// Crediting the original 59700 would erroneously admit the first change.
	oversize := amend(bid, "oversize", 1, 1000, 50)
	change := amend(bid, "change", 1, 1000, 40)
	conflict := change
	conflict.Replaces = 5
	w := Wave{Requests: []Instruction{bid, sell, ask, oversize, change, change, conflict,
		amend(bid, "late", 1, 1000, 10), cancelOrder("A", "old", x, 1)}}
	final := newInstruction("B", "final", "SELL", x)
	final.Qty = 20
	closeWave := Wave{Close: true, Requests: []Instruction{final}}
	dir := filepath.Join(t.TempDir(), "archive")
	got, err := submitWaves(dir, cfg, "GENESIS", w, closeWave)
	if err != nil {
		t.Fatal(err)
	}
	r := got[0].Record
	decisions(t, r, "ROUTED ROUTED ROUTED INSUFFICIENT_CASH REPLACED REPLACED CONFLICT NOT_OPEN NOT_OPEN")
	if r.Decisions[4].Order != 5 || r.Decisions[4].Retry || !r.Decisions[5].Retry || r.Decisions[5].Order != 5 {
		t.Fatal("incorrect replacement receipt", r.Decisions)
	}
	want := []Execution{{"C-123456-2-1", x, 1, 2, 995, 20}, {"C-123456-5-1", x, 5, 3, 1000, 20}}
	if !reflect.DeepEqual(r.Trades, want) || r.Live != 1 ||
		r.Accounts[0].Cash != 20100 || r.Accounts[0].Held != 20000 || r.Accounts[0].Shares[0] != 40 ||
		r.Accounts[1].Cash != 19900 || r.Accounts[2].Cash != 20000 {
		t.Fatal("incorrect partial execution or residual", r)
	}
	end := got[1].Record
	if end.Live != 0 || len(end.Trades) != 1 || end.Trades[0].Buy != 5 || end.Trades[0].Sell != 6 ||
		end.Accounts[0].Cash != 100 || end.Accounts[0].Held != 0 || end.Accounts[0].Shares[0] != 60 {
		t.Fatal("wrong closing trade", end)
	}
	if again, err := submitWaves(dir, cfg, "GENESIS", w, closeWave); err != nil || !reflect.DeepEqual(again, got) {
		t.Fatal("amendment replay drift", err)
	}
}

func TestAmendResetsPriorityAndReservesOnlySellRemainder(t *testing.T) {
	cfg := opening(t)
	cfg.Accounts[2].Shares[0] = 60
	x := cfg.Instruments[0]
	sell := newInstruction("B", "original", "SELL", x)
	sell.Qty = 60
	other := newInstruction("C", "second", "SELL", x)
	buy := newInstruction("A", "first", "BUY", x)
	buy.Qty = 20
	more := newInstruction("A", "second", "BUY", x)
	more.Qty = 20
	rows, err := submitWaves(filepath.Join(t.TempDir(), "archive"), cfg, "GENESIS",
		Wave{Requests: []Instruction{sell, other, buy, amend(sell, "over", 1, 1000, 50)}},
		Wave{Requests: []Instruction{amend(sell, "less", 1, 1000, 30), more}},
		Wave{Requests: []Instruction{amend(sell, "more", 5, 1010, 30)}})
	if err != nil {
		t.Fatal(err)
	}
	first, second, last := rows[0].Record, rows[1].Record, rows[2].Record
	decisions(t, first, "ROUTED ROUTED ROUTED INSUFFICIENT_SHARES")
	decisions(t, second, "REPLACED ROUTED")
	decisions(t, last, "REPLACED")
	if first.Accounts[1].Reserved[0] != 40 || second.Decisions[0].Order != 5 ||
		len(second.Trades) != 2 || second.Trades[0].Sell != 2 || second.Trades[1].Sell != 5 ||
		second.Accounts[1].Reserved[0] != 20 || last.Accounts[1].Reserved[0] != 30 ||
		last.Accounts[1].Shares[0] != 30 || last.Decisions[0].Order != 8 {
		t.Fatal("sell holds or priority", rows)
	}
}

func TestAmendDenialPreservesPriorityAndHolds(t *testing.T) {
	cfg := opening(t)
	cfg.Accounts[0].Shares[0] = 20
	cfg.Accounts[2].Cash = 10000
	cfg.Step = 1000000000
	x, y := cfg.Instruments[0], cfg.Instruments[1]
	first := newInstruction("A", "first", "BUY", x)
	first.Qty = 100
	other := newInstruction("C", "second", "BUY", x)
	ask := newInstruction("A", "ask", "SELL", x)
	ask.Price = 1010
	wrongSide := amend(ask, "side", 1, 1010, 10)
	foreign := amend(other, "foreign", 1, 1000, 10)
	wrongLane := amend(first, "lane", 1, 1000, 10)
	wrongLane.Instrument = y
	auto := amend(first, "auto", 1, 1000, 10)
	auto.Automated = true
	badCancel := cancelOrder("A", "cancel", x, 1)
	badCancel.Replaces = 1
	target := amend(first, "target", 1, 1000, 10)
	target.Target = 1
	rows, err := submitWaves(filepath.Join(t.TempDir(), "archive"), cfg, "GENESIS",
		Wave{Requests: []Instruction{first, other, ask}},
		Wave{Requests: []Instruction{wrongSide, foreign, wrongLane, auto, badCancel, target,
			amend(first, "negative", -1, 1000, 10), amend(first, "lot", 1, 1000, 15),
			amend(first, "tick", 1, 1001, 10), amend(first, "cross", 1, 1010, 10)}},
		Wave{Requests: []Instruction{newInstruction("B", "fill", "SELL", x)}},
		Wave{Kill: true, Requests: []Instruction{amend(first, "kill", 1, 995, 10)}},
		Wave{Close: true, Requests: []Instruction{cancelOrder("A", "one", x, 1), cancelOrder("C", "two", x, 2),
			cancelOrder("A", "three", x, 3)}})
	if err != nil {
		t.Fatal(err)
	}
	a, b, c, d := rows[0].Record, rows[1].Record, rows[2].Record, rows[3].Record
	decisions(t, b, "INVALID_ORDER NOT_OPEN NOT_OPEN INVALID_ORDER INVALID_ORDER INVALID_ORDER INVALID_ORDER INVALID_ORDER INVALID_ORDER SELF_TRADE")
	decisions(t, d, "KILLED")
	decisions(t, rows[4].Record, "CANCELED CANCELED CANCELED")
	if a.Book != b.Book || a.Open != b.Open || !reflect.DeepEqual(a.Accounts, b.Accounts) ||
		len(c.Trades) != 1 || c.Trades[0].Buy != 1 || c.Trades[0].Sell != 4 ||
		d.Open != c.Open || d.Book != c.Book || !reflect.DeepEqual(c.Accounts, d.Accounts) {
		t.Fatal("denial changed original exposure or priority", rows)
	}
}

func TestAmendCrossInstrumentCashAndRate(t *testing.T) {
	cfg := opening(t)
	x, y := cfg.Instruments[0], cfg.Instruments[1]
	a, b := newInstruction("A", "x", "BUY", x), newInstruction("A", "y", "BUY", y)
	a.Qty, b.Qty = 60, 40
	over := amend(a, "over", 1, 1000, 70)
	rows, err := submitWaves(filepath.Join(t.TempDir(), "archive"), cfg, "GENESIS",
		Wave{Requests: []Instruction{a, b, over, over}},
		Wave{Requests: []Instruction{amend(a, "less", 1, 1000, 20), amend(b, "limit", 1, 1000, 10), over}})
	if err != nil {
		t.Fatal(err)
	}
	first, second := rows[0].Record, rows[1].Record
	decisions(t, first, "ROUTED ROUTED INSUFFICIENT_CASH INSUFFICIENT_CASH")
	decisions(t, second, "REPLACED RATE_LIMIT INSUFFICIENT_CASH")
	if !first.Decisions[3].Retry || !second.Decisions[2].Retry || first.Accounts[0].Held != 100000 ||
		second.Accounts[0].Held != 60000 || second.Live != 2 || second.Decisions[0].Order != 3 {
		t.Fatal("invalid collateral or retry behavior", rows)
	}
}

func TestAmendPublicationAndLostAcknowledgement(t *testing.T) {
	cfg := opening(t)
	x := cfg.Instruments[0]
	first := newInstruction("A", "first", "BUY", x)
	replacement := Wave{Requests: []Instruction{amend(first, "new", 1, 995, 30)}}
	dir := filepath.Join(t.TempDir(), "archive")
	prefix, err := submitWaves(dir, cfg, "GENESIS", Wave{Requests: []Instruction{first}})
	if err != nil {
		t.Fatal(err)
	}
	head := prefix[0].Head
	bad := replacement
	bad.Close = true
	if got, err := submitWaves(dir, cfg, head, bad); err == nil || len(got) != 0 {
		t.Fatal("failed amendment wave published", err)
	}
	if again, err := submitWaves(dir, cfg, head); err != nil || !reflect.DeepEqual(again, prefix) {
		t.Fatal("original not intact", err)
	}
	lost := errors.New("lost acknowledgement")
	var saved Acknowledgement
	err = RunContinuous(dir, fixture, portfolioBin, cfg, head, []Wave{replacement}, func(a Acknowledgement) error {
		saved = a
		return lost
	})
	if !errors.Is(err, lost) || saved.Record.Sequence != 2 || saved.Record.Decisions[0].Order != 3 {
		t.Fatal("unexpected publication", err)
	}
	if got, err := submitWaves(dir, cfg, head, replacement); err != nil || !reflect.DeepEqual(got, []Acknowledgement{saved}) {
		t.Fatal("ambiguous retry", err)
	}
	if got, err := submitWaves(dir, cfg, head, bad); err == nil || len(got) != 0 {
		t.Fatal("stale conflicting suffix", err)
	}
	if files, err := os.ReadDir(dir); err != nil || len(files) != 2 {
		t.Fatal("unexpected intermediate receipt", err, files)
	}
}

func TestAmendMissingRiskWorkerNeverCancels(t *testing.T) {
	cfg := opening(t)
	x := cfg.Instruments[0]
	p, err := startPortfolio(cfg, fixture, portfolioBin)
	if err != nil {
		t.Fatal(err)
	}
	defer p.book.abort()
	bid := newInstruction("A", "first", "BUY", x)
	initial, err := p.project(1, "GENESIS", Wave{Requests: []Instruction{bid}})
	if err != nil {
		t.Fatal(err)
	}
	p.gateway = filepath.Join(t.TempDir(), "missing")
	_, err = p.project(2, "previous", Wave{Requests: []Instruction{amend(bid, "new", 1, 995, 20)}})
	if err == nil || !strings.Contains(err.Error(), "risk worker unavailable") {
		t.Fatal("missing mandatory replacement risk check", err)
	}
	unchanged := WaveRecord{}
	if err := p.reconcile(&unchanged); err != nil || unchanged.Open != initial.Open || unchanged.Book != initial.Book ||
		!reflect.DeepEqual(unchanged.Accounts, initial.Accounts) {
		t.Fatal("cancellation before replacement risk check", err)
	}
}

func TestAmendFailureAfterCancelCannotPublish(t *testing.T) {
	cfg := opening(t)
	x := cfg.Instruments[0]
	first := newInstruction("A", "first", "BUY", x)
	dir := filepath.Join(t.TempDir(), "archive")
	prefix, err := submitWaves(dir, cfg, "GENESIS", Wave{Requests: []Instruction{first}})
	if err != nil {
		t.Fatal(err)
	}
	// Replay the real prefix. The scripted book confirms the old order's
	// cancellation but refuses the authorized replacement in the private wave.
	bin := t.TempDir()
	script := fmt.Sprintf(`read -r second_market
echo READY
read -r command
[ "$command" = "123456 1 1 BUY 1000 10" ] || exit 1
echo "123456 1 ACCEPTED 0"
read -r command
echo "OPEN %s"
read -r command
echo "CHECK %s"
read -r command
[ "$command" = "123456 2 1 CANCEL 0 0" ] || exit 1
echo "123456 2 CANCELED 0"
read -r command
[ "$command" = "123456 3 3 BUY 995 30" ] || exit 1
echo "123456 3 REFUSED 0"`, prefix[0].Record.Open, prefix[0].Record.Book)
	risk, err := filepath.Abs(filepath.Join(portfolioBin, "risk_gateway"))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(risk, filepath.Join(bin, "risk_gateway")); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(bin, "exchange_sim"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(fakeBook(t, script), filepath.Join(bin, "exchange_sim", "continuous-book")); err != nil {
		t.Fatal(err)
	}
	change := Wave{Requests: []Instruction{amend(first, "new", 1, 995, 30)}}
	err = RunContinuous(dir, fixture, bin, cfg, prefix[0].Head, []Wave{change}, func(Acknowledgement) error {
		t.Fatal("published a half-completed amendment")
		return nil
	})
	if err == nil || !strings.Contains(err.Error(), "did not accept order") {
		t.Fatal("failed to reach replacement refusal", err)
	}
	if got, err := submitWaves(dir, cfg, prefix[0].Head); err != nil || !reflect.DeepEqual(got, prefix) {
		t.Fatal("original order lost", err)
	}
	if got, err := submitWaves(dir, cfg, prefix[0].Head, change); err != nil ||
		len(got) != 1 || got[0].Record.Decisions[0].Order != 3 || got[0].Record.Accounts[0].Held != 29850 {
		t.Fatal("could not retry original request", err, got)
	}
}

func TestAmendOptionalWireField(t *testing.T) {
	w := Wave{Requests: []Instruction{newInstruction("A", "first", "BUY", 123456)}}
	input := wireWave(t, "GENESIS", w)
	if strings.Contains(input, "replaces") {
		t.Fatal("legacy instruction bytes changed", input)
	}
	for _, invalid := range []string{"0", "null", "false"} {
		s := waveStream{readFrame: wireReader(strings.Replace(input, `"target_order"`, `"replaces":`+invalid+`,"target_order"`, 1))}
		if _, _, err := s.next("GENESIS"); err == nil {
			t.Fatal("accepted a noncanonical amendment", invalid)
		}
	}
	w.Requests[0].Replaces = 1
	s := waveStream{readFrame: wireReader(wireWave(t, "GENESIS", w))}
	if got, end, err := s.next("GENESIS"); err != nil || end || !reflect.DeepEqual(got, w) {
		t.Fatal("amendment wire round trip", err)
	}
}
