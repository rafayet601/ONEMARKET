package oms

import (
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"sort"
	"strings"
	"testing"
)

// Replay two actual makers and then report a plausible but wrong match.
// Even the OPEN digest agrees with the wrong residuals, so reconciliation
// of the resulting balances alone would not detect these bad executions.
func faultyExecutionWorker(t *testing.T, prefix WaveRecord, incoming Instruction, wrong []wireFill) string {
	t.Helper()
	var script strings.Builder
	script.WriteString("read -r second_market\necho READY\n")
	reply := func(request, response string) {
		fmt.Fprintf(&script, "read -r command\n[ \"$command\" = '%s' ] || exit 1\necho '%s'\n", request, response)
	}
	orders := append(slices.Clone(prefix.Wave.Requests), incoming)
	for i, order := range orders {
		if i == 2 {
			reply("OPEN", "OPEN "+prefix.Open)
			reply("CHECK", "CHECK "+prefix.Book)
		}
		cmd := fmt.Sprintf("%d %d %d %s %d %d", order.Instrument, i+1, i+1, order.Action, order.Price, order.Qty)
		result := fmt.Sprintf("%d %d ACCEPTED ", order.Instrument, i+1)
		if i < 2 {
			reply(cmd, result+"0")
			continue
		}
		result += fmt.Sprint(len(wrong))
		for _, f := range wrong {
			result += fmt.Sprintf(" %d %d %d %d", f.Buy, f.Sell, f.Price, f.Qty)
			orders[f.Buy-1].Qty -= f.Qty
			orders[f.Sell-1].Qty -= f.Qty
		}
		reply(cmd, result)
	}
	open := sha256.New()
	open.Write([]byte("onemarket.open.v1"))
	for i, o := range orders {
		if o.Qty > 0 {
			var bid int64
			if o.Action == "BUY" {
				bid = 1
			}
			if err := binary.Write(open, binary.LittleEndian, [5]int64{o.Instrument, int64(i + 1), bid, o.Price, o.Qty}); err != nil {
				t.Fatal(err)
			}
		}
	}
	reply("OPEN", fmt.Sprintf("OPEN %x", open.Sum(nil)))
	reply("CHECK", "CHECK "+prefix.Book)

	bin := t.TempDir()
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
	if err := os.Symlink(fakeBook(t, script.String()), filepath.Join(bin, "exchange_sim", "continuous-book")); err != nil {
		t.Fatal(err)
	}
	return bin
}

func TestContinuousExecutionDisagreementNeverPublishes(t *testing.T) {
	cfg := opening(t)
	id := cfg.Instruments[0]
	for _, side := range []string{"BUY", "SELL"} {
		maker, taker, opposite, best := "B", "A", "SELL", int64(995)
		if side == "SELL" {
			maker, taker, opposite, best = "A", "B", "BUY", 1005
		}
		for _, tc := range []struct {
			name                string
			first, second, take int64
			wrong, correct      []int64
		}{
			{"skipped best price", 1000, best, 10, []int64{1}, []int64{2}},
			{"skipped FIFO peer", 1000, 1000, 10, []int64{2}, []int64{1}},
			{"omitted whole sweep", best, 1000, 20, nil, []int64{1, 2}},
			{"omitted partial last maker", best, 1000, 20, []int64{1}, []int64{1, 2}},
		} {
			t.Run(side+"/"+tc.name, func(t *testing.T) {
				a := newInstruction(maker, "first", opposite, id)
				b := newInstruction(maker, "second", opposite, id)
				in := newInstruction(taker, "incoming", side, id)
				a.Price, b.Price, b.Qty, in.Qty = tc.first, tc.second, 20, tc.take
				dir := filepath.Join(t.TempDir(), "archive")
				prefix, err := submitWaves(dir, cfg, "GENESIS", Wave{Requests: []Instruction{a, b}})
				if err != nil {
					t.Fatal(err)
				}
				head := prefix[0].Head
				fill := func(order int64) wireFill {
					f := wireFill{3, order, prefix[0].Record.Wave.Requests[order-1].Price, 10}
					if side == "SELL" {
						f.Buy, f.Sell = f.Sell, f.Buy
					}
					return f
				}
				var wrong []wireFill
				for _, order := range tc.wrong {
					wrong = append(wrong, fill(order))
				}
				bin := faultyExecutionWorker(t, prefix[0].Record, in, wrong)
				wave := Wave{Requests: []Instruction{in}}
				err = RunContinuous(dir, fixture, bin, cfg, head, []Wave{wave}, func(Acknowledgement) error {
					t.Fatal("acknowledged a faulty execution")
					return nil
				})
				if !errors.Is(err, errExecutionMismatch) {
					t.Fatal("expected price-time refusal", err)
				}
				if got, err := submitWaves(dir, cfg, head); err != nil || !reflect.DeepEqual(got, prefix) {
					t.Fatal("previous receipt changed", err)
				}
				got, err := submitWaves(dir, cfg, head, wave)
				if err != nil || len(got) != 1 || len(got[0].Record.Trades) != len(tc.correct) {
					t.Fatal("real worker retry", err, got)
				}
				for i, order := range tc.correct {
					trade := got[0].Record.Trades[i]
					if (wireFill{trade.Buy, trade.Sell, trade.Price, trade.Qty}) != fill(order) {
						t.Fatal("wrong retry trade", trade)
					}
				}
				if again, err := submitWaves(dir, cfg, head, wave); err != nil || !reflect.DeepEqual(again, got) {
					t.Fatal("retry was not idempotent", err)
				}
			})
		}
	}
}

func TestContinuousExecutionCapacityAndRotation(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	r := loadBatch(t).Rules
	worker, err := startBook(filepath.Join(portfolioBin, "exchange_sim", "continuous-book"), []Rules{r})
	if err != nil {
		t.Fatal(err)
	}
	defer worker.abort()
	index := newExecutionBook()
	apply := func(c command) []wireFill {
		t.Helper()
		fills, err := worker.apply(r.Instrument, c)
		if err != nil {
			t.Fatal(c, err)
		}
		if err := index.verify(c, fills); err != nil {
			t.Fatal(c, err)
		}
		return fills
	}
	const n = 4096
	var offers []command
	for id := int64(1); id <= n; id++ {
		c := command{id, id, "SELL", 1000 + 5*(id%5), 10}
		apply(c)
		offers = append(offers, c)
	}
	// A full worker refuses even an order that could empty the book. Inspect
	// that wire reply directly since the portfolio would abort the wave.
	full := command{n + 1, n + 1, "BUY", 1020, 10 * n}
	raw, err := worker.request(fmt.Sprintln(r.Instrument, full.ID, full.Order, full.Action, full.Price, full.Qty))
	if err != nil || raw != fmt.Sprint(r.Instrument, " 4097 FULL 0") {
		t.Fatal("unexpected capacity response", err, raw)
	}
	if index.verify(full, nil) == nil || index.live() != n {
		t.Fatal("accepted over-capacity create")
	}
	// The first successful cancellation rotates the worker. A fresh maker
	// at the best price must still queue behind all surviving peers.
	cancel := func(id int64, at int) {
		t.Helper()
		c := offers[at]
		if _, err := worker.apply(r.Instrument, command{id, c.Order, "CANCEL", 0, 0}); err != nil {
			t.Fatal(err)
		}
		o := Order{Request: Request{Side: c.Action, Price: c.Price}, Remaining: c.Qty}
		if err := index.cancel(c.Order, &o); err != nil {
			t.Fatal(err)
		}
		offers = slices.Delete(offers, at, at+1)
	}
	cancel(n+1, 1022)
	fresh := command{n + 2, n + 2, "SELL", 1000, 10}
	apply(fresh)
	offers = append(offers, fresh)
	cancel(n+3, 2221)
	fills := apply(command{n + 4, n + 4, "BUY", 1020, 10 * (n - 1)})
	if index.live() != 0 || len(index.asks.slots) != 0 || len(fills) != len(offers) {
		t.Fatal("incomplete closing sweep", index.live(), len(fills))
	}
	sort.SliceStable(offers, func(i, j int) bool { return offers[i].Price < offers[j].Price })
	for i, offer := range offers {
		if fills[i] != (wireFill{n + 4, offer.Order, offer.Price, offer.Qty}) {
			t.Fatal("priority after rotation", i, fills[i], offer)
		}
	}
	if err := worker.finish(); err != nil {
		t.Fatal(err)
	}
}
