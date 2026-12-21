package oms

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestBookPipeRealWorker(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	const binary = "../../build/release/cpp/exchange_sim/continuous-book"
	if _, err := os.Stat(binary); os.IsNotExist(err) {
		t.Skip("make build required")
	}
	a := loadBatch(t).Rules
	b := a
	b.Instrument++
	p, err := startBook(binary, []Rules{a, b})
	if err != nil {
		t.Fatal(err)
	}
	defer p.abort()
	before, err := p.digest("OPEN")
	if err != nil {
		t.Fatal(err)
	}
	// One valid sweep can exceed the default 64 KiB scanner limit.
	const n = 4095
	for i := int64(1); i <= n; i++ {
		got, err := p.apply(a.Instrument, command{i, i, "SELL", 1000, 10})
		if err != nil || len(got) != 0 {
			t.Fatal(i, got, err)
		}
	}
	if _, err = p.apply(b.Instrument, command{1, 1, "BUY", 1010, 10}); err != nil {
		t.Fatal(err)
	}
	fills, err := p.apply(a.Instrument, command{n + 1, n + 1, "BUY", 1010, n * 10})
	if err != nil || len(fills) != n {
		t.Fatal(len(fills), err)
	}
	for i, f := range fills {
		if f != (wireFill{n + 1, int64(i) + 1, 1000, 10}) {
			t.Fatal(i, f)
		}
	}
	if _, err = p.apply(b.Instrument, command{2, 1, "CANCEL", 0, 0}); err != nil {
		t.Fatal(err)
	}
	if after, err := p.digest("OPEN"); err != nil || after != before {
		t.Fatal("unreleased exposure", after, err)
	}
	if _, err = p.digest("CHECK"); err != nil {
		t.Fatal(err)
	}
	if err = p.finish(); err != nil {
		t.Fatal(err)
	}
	p.abort()
}

func TestBookPipeRejectsDisagreement(t *testing.T) {
	r := loadBatch(t).Rules
	r.Instrument = 9
	c := command{4, 4, "BUY", 1010, 20}
	for _, reply := range []string{
		"", "9 4 ACCEPTED", "9 5 ACCEPTED 0", "8 4 ACCEPTED 0", "9 4 CANCELED 0",
		"9 4 STALE 0", "9 4 ACCEPTED 00", "9 4 ACCEPTED +0", "9 4 ACCEPTED 0 ",
		"9 4 ACCEPTED 1", "9 4 ACCEPTED 4097", "9 4 ACCEPTED 0 4 2 1000 10",
		"9 4 ACCEPTED 1 3 2 1000 10", "9 4 ACCEPTED 1 4 4 1000 10",
		"9 4 ACCEPTED 1 4 5 1000 10", "9 4 ACCEPTED 1 4 0 1000 10",
		"9 4 ACCEPTED 1 4 2 995 -1", "9 4 ACCEPTED 1 4 2 995 0",
		"9 4 ACCEPTED 1 4 2 995 15", "9 4 ACCEPTED 1 4 2 995 30",
		"9 4 ACCEPTED 1 4 2 999 10", "9 4 ACCEPTED 1 4 2 1015 10",
		"9 4 ACCEPTED 1 4 2 0 10", "9 4 ACCEPTED 1 4 2 9223372036854775808 10",
		"9 4 ACCEPTED 2 4 2 1000 10 4 1 1000 10",
		"9 4 ACCEPTED 2 4 2 1000 10 4 3 995 10",
		"9 4 ACCEPTED 2 4 2 1000 10 4 2 1005 10",
		"9 4 ACCEPTED 2 4 1 1000 10 4 2 1000 20",
	} {
		if _, err := parseBookReply(r, c, reply); err == nil {
			t.Fatalf("accepted %q", reply)
		}
	}
	c = command{4, 1, "CANCEL", 0, 0}
	for _, reply := range []string{"9 4 CANCELED 1 4 2 1000 10", "9 4 ACCEPTED 0"} {
		if _, err := parseBookReply(r, c, reply); err == nil {
			t.Fatal(reply)
		}
	}
	c = command{4, 4, "SELL", 995, 30}
	if _, err := parseBookReply(r, c, "9 4 ACCEPTED 1 2 4 990 10"); err == nil {
		t.Fatal("accepted below-limit sell")
	}
	if got, err := parseBookReply(r, c, "9 4 ACCEPTED 2 2 4 1010 10 1 4 1000 10"); err != nil || len(got) != 2 {
		t.Fatal(got, err)
	}
}

func fakeBook(t *testing.T, script string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "test-book")
	if err := os.WriteFile(path, []byte("#!/bin/sh\nread -r header\nread -r market\n"+script+"\n"), 0700); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestBookPipeProtocolFailures(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	r := loadBatch(t).Rules
	unready := fakeBook(t, "echo DISCONNECTED")
	if p, err := startBook(unready, []Rules{r}); err == nil {
		p.abort()
		t.Fatal("accepted bad greeting")
	}
	for name, script := range map[string]string{
		"partial":   fmt.Sprintf("printf '%d 1 ACCEPTED 0'", r.Instrument),
		"wrong":     "echo '9 1 ACCEPTED 0'",
		"oversized": "printf '%0330000d\\n' 0",
		"timeout":   "exec sleep 10",
	} {
		t.Run(name, func(t *testing.T) {
			p, err := startBook(fakeBook(t, "echo READY\nread -r cmd\n"+script), []Rules{r})
			if err != nil {
				t.Fatal(err)
			}
			defer p.abort()
			p.timeout = 100 * time.Millisecond
			_, err = p.apply(r.Instrument, command{1, 1, "BUY", 1000, 10})
			if err == nil || !p.closed || (name == "timeout" && !errors.Is(err, os.ErrDeadlineExceeded)) {
				t.Fatal("unhandled worker failure", err)
			}
			p.abort()
		})
	}
	for _, reply := range []string{"OPEN 123", "CHECK " + strings.Repeat("a", 64), "OPEN " + strings.Repeat("A", 64), "OPEN " + strings.Repeat("g", 64)} {
		p, err := startBook(fakeBook(t, "echo READY\nread -r request\necho '"+reply+"'"), []Rules{r})
		if err != nil {
			t.Fatal(err)
		}
		if _, err = p.digest("OPEN"); err == nil {
			p.abort()
			t.Fatal("bad digest", reply)
		}
	}
}

func TestBookPipeCleanShutdownRequired(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	r := loadBatch(t).Rules
	for _, script := range []string{"echo trailing", "exit 1", "exec sleep 10", "exec 1>&-; exec sleep 10"} {
		p, err := startBook(fakeBook(t, "echo READY\nread -r eof\n"+script), []Rules{r})
		if err != nil {
			t.Fatal(err)
		}
		p.timeout = 100 * time.Millisecond
		if err := p.finish(); err == nil {
			t.Fatal("ignored failed exit", script)
		}
		p.abort()
	}
}

func TestBookPipeConfiguration(t *testing.T) {
	t.Setenv("ONEMARKET_ENV", "SIM")
	r := loadBatch(t).Rules
	path := fakeBook(t, "echo READY")
	bad := r
	bad.Tick = 0
	for _, rules := range [][]Rules{nil, {r, r}, {bad}} {
		if p, err := startBook(path, rules); err == nil {
			p.abort()
			t.Fatal("invalid market config")
		}
	}
	t.Setenv("ONEMARKET_ENV", "PROD")
	if p, err := startBook(path, []Rules{r}); err == nil {
		p.abort()
		t.Fatal("environment bypass")
	}
}
