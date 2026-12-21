package oms

import (
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"

	"onemarket/go/internal/reference"
)

const portfolioBin = "../../build/release/cpp"

func opening(t *testing.T) PortfolioConfig {
	t.Helper()
	t.Setenv("ONEMARKET_ENV", "SIM")
	var c PortfolioConfig
	if _, err := reference.Read(fixture+"portfolio.json", &c); err != nil {
		t.Fatal(err)
	}
	return c
}

func newInstruction(account, key, side string, symbol int64) Instruction {
	return Instruction{Account: account, Key: key, Instrument: symbol, Action: side, Price: 1000, Qty: 10}
}

func cancelOrder(account, key string, symbol, id int64) Instruction {
	return Instruction{Account: account, Key: key, Instrument: symbol, Action: "CANCEL", Target: id}
}

func submitWaves(dir string, c PortfolioConfig, head string, w ...Wave) ([]Acknowledgement, error) {
	var acks []Acknowledgement
	err := RunContinuous(dir, fixture, portfolioBin, c, head, w, func(a Acknowledgement) error {
		acks = append(acks, a)
		return nil
	})
	return acks, err
}

func TestContinuousRiskScope(t *testing.T) {
	cfg := opening(t)
	cfg.Accounts[1].Entitled[1] = false
	x, y := cfg.Instruments[0], cfg.Instruments[1]
	a := newInstruction("A", "1", "BUY", x)
	stale := newInstruction("A", "auto", "BUY", x)
	stale.Automated = true
	w := Wave{Requests: []Instruction{
		a, a, newInstruction("A", "1", "BUY", y), newInstruction("B", "2", "SELL", y),
		newInstruction("A", "3", "SELL", x), stale, newInstruction("A", "4", "BUY", y),
		newInstruction("A", "5", "BUY", x), newInstruction("A", "6", "BUY", y),
		cancelOrder("C", "7", x, 1), cancelOrder("A", "8", x, 1),
		newInstruction("C", "9", "SELL", y),
	}}
	stop := Wave{Kill: true, Requests: []Instruction{newInstruction("C", "10", "SELL", x), cancelOrder("A", "11", x, 2)}}
	end := Wave{Close: true, Requests: []Instruction{newInstruction("A", "12", "BUY", y), cancelOrder("A", "13", x, 2)}}
	dir := filepath.Join(t.TempDir(), "archive")
	got, err := submitWaves(dir, cfg, "GENESIS", w, stop, end)
	if err != nil {
		t.Fatal(err)
	}
	var statuses []string
	for _, a := range got {
		for _, d := range a.Record.Decisions {
			statuses = append(statuses, d.Status)
		}
	}
	want := "ROUTED ROUTED CONFLICT DENIED SELF_TRADE STALE_DATA ROUTED ROUTED RATE_LIMIT NOT_OPEN CANCELED ROUTED KILLED CANCELED KILLED NOT_OPEN"
	if strings.Join(statuses, " ") != want || !got[0].Record.Decisions[1].Retry {
		t.Fatal(statuses)
	}
	if got[0].Record.Live != 1 || got[0].Record.Accounts[0].Held != 10000 || !got[2].Record.Killed ||
		got[2].Record.Accounts[0].Cash != 90000 || got[2].Record.Accounts[0].Held != 0 || got[2].Record.Live != 0 {
		t.Fatal("unreconciled session")
	}
	replay, err := submitWaves(dir, cfg, "GENESIS", w, stop, end)
	if err != nil || !reflect.DeepEqual(replay, got) {
		t.Fatal("retry", err)
	}
	cfg.Step++
	if _, err := submitWaves(dir, cfg, got[2].Head); err == nil {
		t.Fatal("accepted new opening")
	}
}

func TestContinuousCommitAndRollback(t *testing.T) {
	cfg := opening(t)
	x, y := cfg.Instruments[0], cfg.Instruments[1]
	dir := filepath.Join(t.TempDir(), "archive")
	a := newInstruction("B", "maker", "SELL", x)
	a.Price = 995
	maker := Wave{Requests: []Instruction{a}}
	bad := Wave{Close: true, Requests: []Instruction{}}
	good := Wave{Close: true, Requests: []Instruction{newInstruction("A", "bid", "BUY", x),
		newInstruction("B", "proceeds", "BUY", y), cancelOrder("B", "cancel", y, 1)}}
	good.Requests[1].Price = 995
	got, err := submitWaves(dir, cfg, "GENESIS", maker, bad)
	if err == nil || len(got) != 1 || got[0].Record.Accounts[1].Reserved[0] != 10 {
		t.Fatal("non-atomic close", err)
	}
	sent := errors.New("lost acknowledgement")
	err = RunContinuous(dir, fixture, portfolioBin, cfg, got[0].Head, []Wave{good}, func(Acknowledgement) error { return sent })
	if !errors.Is(err, sent) {
		t.Fatal(err)
	}
	restored, err := submitWaves(dir, cfg, "GENESIS", maker, good)
	if err != nil || len(restored) != 2 || !reflect.DeepEqual(restored[0], got[0]) {
		t.Fatal("retry lost durable data", err)
	}
	rec := restored[1].Record
	if len(rec.Trades) != 1 || rec.Accounts[0].Cash != 90050 || rec.Accounts[1].Cash != 9950 ||
		rec.Accounts[0].Held != 0 || rec.Decisions[1].Status != "ROUTED" || rec.Decisions[2].Status != "CANCELED" {
		t.Fatal("maker price or cross-symbol proceeds", rec)
	}
	if err := os.Rename(filepath.Join(dir, "00000002.json"), filepath.Join(t.TempDir(), "removed")); err != nil {
		t.Fatal(err)
	}
	for _, w := range [][]Wave{nil, {good}} {
		if acks, err := submitWaves(dir, cfg, restored[1].Head, w...); err == nil || len(acks) != 0 {
			t.Fatal("lost tail accepted")
		}
	}
}

func TestContinuousConcurrentWriters(t *testing.T) {
	cfg := opening(t)
	dir := filepath.Join(t.TempDir(), "archive")
	start := make(chan struct{})
	var wg sync.WaitGroup
	results := make(chan []Acknowledgement, 2)
	for _, id := range cfg.Instruments {
		wg.Add(1)
		go func() {
			defer wg.Done()
			<-start
			q := newInstruction("A", "same-key", "BUY", id)
			q.Qty = 100
			acks, err := submitWaves(dir, cfg, "GENESIS", Wave{Requests: []Instruction{q}})
			if err != nil && !strings.Contains(err.Error(), "conflicting retry") {
				t.Error(err)
			}
			results <- acks
		}()
	}
	close(start)
	wg.Wait()
	close(results)
	var all []Acknowledgement
	for row := range results {
		all = append(all, row...)
	}
	if len(all) != 1 || all[0].Record.Accounts[0].Held != 100000 {
		t.Fatal("writer fencing failed", all)
	}
	again, err := submitWaves(dir, cfg, all[0].Head)
	if err != nil || !reflect.DeepEqual(again, all) {
		t.Fatal("winner not durable", err)
	}
}

func TestContinuousInvalidInput(t *testing.T) {
	for _, mutate := range []func(*PortfolioConfig){
		func(c *PortfolioConfig) { c.Accounts[1].Cash = math.MaxInt64 },
		func(c *PortfolioConfig) { c.Accounts[2].Shares[0] = -10 },
		func(c *PortfolioConfig) { c.Accounts[2].Shares[0] = math.MaxInt64 },
		func(c *PortfolioConfig) { c.Accounts[1].ID = "A" },
		func(c *PortfolioConfig) { c.Accounts[1].Entitled = nil },
		func(c *PortfolioConfig) { c.Instruments[1] = c.Instruments[0] },
		func(c *PortfolioConfig) { c.Date = "2025-01-01" },
		func(c *PortfolioConfig) { c.Step = 0 },
		func(c *PortfolioConfig) { c.Label = "unknown" },
	} {
		cfg := opening(t)
		mutate(&cfg)
		if acks, err := submitWaves(filepath.Join(t.TempDir(), "archive"), cfg, "GENESIS", Wave{Close: true, Requests: []Instruction{}}); err == nil || len(acks) != 0 {
			t.Fatal("invalid opening accepted")
		}
	}
	cfg := opening(t)
	t.Setenv("ONEMARKET_ENV", "PROD")
	if _, err := submitWaves(filepath.Join(t.TempDir(), "archive"), cfg, "GENESIS", Wave{Close: true, Requests: []Instruction{}}); err == nil {
		t.Fatal("environment")
	}
}

func TestContinuousRollover(t *testing.T) {
	cfg := opening(t)
	cfg.Step = 1000000000
	x := cfg.Instruments[0]
	// Carry a maker across the 4096th command, then fill it. Cancellation
	// numbers create holes between broker order IDs and exchange IDs.
	waves := make([]Wave, 9)
	for i := range waves {
		waves[i].Requests = []Instruction{}
	}
	maker := newInstruction("B", "maker", "SELL", x)
	maker.Price = 1010
	waves[0].Requests = append(waves[0].Requests, maker)
	for i := 2; i <= 4097; i++ {
		q := newInstruction("A", fmt.Sprint(i), "BUY", x)
		if i%2 != 0 {
			q = cancelOrder("A", q.Key, x, int64(i-1))
		}
		w := &waves[(i-1)/512]
		w.Requests = append(w.Requests, q)
	}
	bid := newInstruction("A", "finish", "BUY", x)
	bid.Price = 1020
	waves[8].Requests = append(waves[8].Requests, bid)
	waves[8].Close = true
	dir := filepath.Join(t.TempDir(), "archive")
	rows, err := submitWaves(dir, cfg, "GENESIS", waves...)
	if err != nil {
		t.Fatal(err)
	}
	last := rows[8]
	if last.Record.Live != 0 || len(last.Record.Trades) != 1 || last.Record.Trades[0].Sell != 1 ||
		last.Record.Trades[0].Buy != 4098 || last.Record.Accounts[0].Cash != 89900 {
		t.Fatal(last)
	}
	again, err := submitWaves(dir, cfg, last.Head)
	if err != nil || !reflect.DeepEqual(again[0], last) {
		t.Fatal("replay", err)
	}
}

func TestContinuousExitCapacity(t *testing.T) {
	cfg := opening(t)
	p, err := startPortfolio(cfg, fixture, portfolioBin)
	if err != nil {
		t.Fatal(err)
	}
	defer p.book.abort()
	p.count = maxRequests - 2
	wave := Wave{Requests: []Instruction{newInstruction("A", "first", "BUY", 123456), newInstruction("B", "second", "SELL", 123456)}}
	if _, err = p.project(100, "previous", wave); err == nil || !strings.Contains(err.Error(), "capacity") {
		t.Fatal("unclosable session", err)
	}
}

func TestContinuousRiskChildMustExitCleanly(t *testing.T) {
	cfg := opening(t)
	bin := t.TempDir()
	for _, d := range []string{"exchange_sim", "risk_gateway"} {
		if err := os.Mkdir(filepath.Join(bin, d), 0700); err != nil {
			t.Fatal(err)
		}
	}
	src, err := filepath.Abs(filepath.Join(portfolioBin, "exchange_sim", "continuous-book"))
	if err != nil {
		t.Fatal(err)
	}
	if err = os.Symlink(src, filepath.Join(bin, "exchange_sim", "continuous-book")); err != nil {
		t.Fatal(err)
	}
	script := `#!/bin/sh
IFS= read -r line
rule=${line%% *}
echo "1 $line $rule ALLOW"
exit 7
`
	if err = os.WriteFile(filepath.Join(bin, "risk_gateway", "risk-gateway"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(t.TempDir(), "archive")
	wave := Wave{Requests: []Instruction{newInstruction("A", "attempt", "BUY", 123456)}}
	err = RunContinuous(dir, fixture, bin, cfg, "GENESIS", []Wave{wave}, func(Acknowledgement) error { t.Fatal("premature publication"); return nil })
	entries, readErr := os.ReadDir(dir)
	if err == nil || !strings.Contains(err.Error(), "exit status 7") || readErr != nil || len(entries) != 0 {
		t.Fatal("unverified gateway", err, readErr, entries)
	}
}
