package oms

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"onemarket/go/common/canonjson"
	"onemarket/go/internal/reference"
)

func wireReader(input string) func() ([]byte, error) {
	r := bufio.NewReaderSize(strings.NewReader(input), MaxStreamFrame)
	return func() ([]byte, error) { return r.ReadSlice('\n') }
}

func wireWave(t *testing.T, previous string, w Wave) string {
	t.Helper()
	raw, err := reference.Canonical(waveFrame{previous, w})
	if err != nil {
		t.Fatal(err)
	}
	return string(raw) + "\n"
}

func TestStreamRejectsBadFrames(t *testing.T) {
	good := wireWave(t, "GENESIS", Wave{Requests: []Instruction{}, Close: true})
	for _, input := range []string{
		"\n", good[:len(good)-1], " " + good, strings.Replace(good, "GENESIS", "old", 1),
		strings.Replace(good, `"close":true`, `"close":true,"close":true`, 1),
		strings.Replace(good, `"kill":false,`, "", 1),
		strings.Replace(good, `"kill"`, `"Kill"`, 1),
		strings.Replace(good, `"requests"`, `"other":0,"requests"`, 1),
		strings.Repeat(" ", 1<<20) + good,
	} {
		s := waveStream{readFrame: wireReader(input)}
		if _, end, err := s.next("GENESIS"); err == nil || end {
			t.Fatalf("accepted malformed frame of length %d", len(input))
		}
	}
}

func TestPortfolioStreamRestartAndRetries(t *testing.T) {
	cfg := opening(t)
	first := Wave{Requests: []Instruction{newInstruction("A", "start", "BUY", cfg.Instruments[0])}}
	last := Wave{Close: true, Requests: []Instruction{newInstruction("B", "end", "SELL", cfg.Instruments[0])}}
	expected, err := submitWaves(filepath.Join(t.TempDir(), "regular"), cfg, "GENESIS", first, last)
	if err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(t.TempDir(), "streamed")
	run := func(previous, input string, fail bool) []string {
		t.Helper()
		var output bytes.Buffer
		s := &waveStream{readFrame: wireReader(input), output: json.NewEncoder(&output)}
		err := runPortfolio(dir, fixture, portfolioBin, cfg, previous, portfolioRun{stream: s, emit: s.emit})
		if fail != (err != nil) {
			t.Fatal("unexpected stream result", err)
		}
		return strings.FieldsFunc(output.String(), func(r rune) bool { return r == '\n' })
	}
	check := func(lines []string, i int) {
		t.Helper()
		var msg struct {
			Ack    Acknowledgement `json:"ack"`
			Timing waveTiming      `json:"timing_ns"`
		}
		if len(lines) != 2 || lines[0] != `{"ready":"`+expected[i].Record.Previous+`"}` ||
			json.Unmarshal([]byte(lines[1]), &msg) != nil || !reflect.DeepEqual(msg.Ack, expected[i]) ||
			msg.Timing.Submit <= 0 || msg.Timing.Match <= 0 || msg.Timing.Commit <= 0 || msg.Timing.Reconcile <= 0 {
			t.Fatal("missing readiness, timing or correct receipt", lines)
		}
	}
	a := wireWave(t, "GENESIS", first)
	b := wireWave(t, expected[0].Head, last)
	check(run("GENESIS", a+a, true), 0) // second frame has a stale head
	if lines := run("GENESIS", a, true); len(lines) != 0 {
		t.Fatal("readiness despite stale reconnect")
	}
	if lines := run(expected[0].Head, b[:len(b)-1], true); len(lines) != 1 {
		t.Fatal("truncated frame acknowledged")
	}
	check(run(expected[0].Head, b, false), 1)
	if lines := run(expected[1].Head, "", true); len(lines) != 0 {
		t.Fatal("reopened closed session")
	}
	acks, err := submitWaves(dir, cfg, "GENESIS", first, last)
	if err != nil || !reflect.DeepEqual(acks, expected) {
		t.Fatal("file retry differs after stream", err)
	}
}

func TestStreamFailedDelivery(t *testing.T) {
	cfg := opening(t)
	dir := filepath.Join(t.TempDir(), "lost")
	w := Wave{Requests: []Instruction{newInstruction("A", "start", "BUY", cfg.Instruments[0])}}
	a := wireWave(t, "GENESIS", w)
	s := &waveStream{readFrame: wireReader(a + a), output: json.NewEncoder(&bytes.Buffer{})}
	lost := errors.New("output pipe lost")
	err := runPortfolio(dir, fixture, portfolioBin, cfg, "GENESIS",
		portfolioRun{stream: s, emit: func(Acknowledgement) error { return lost }})
	entries, readErr := os.ReadDir(dir)
	if !errors.Is(err, lost) || readErr != nil || len(entries) != 1 {
		t.Fatal("lost receipt did not stop at one commit", err, readErr)
	}
	if acks, err := submitWaves(dir, cfg, "GENESIS", w); err != nil || len(acks) != 1 ||
		acks[0].Record.Live != 1 || acks[0].Record.Accounts[0].Held != 10000 {
		t.Fatal("cannot recover single reservation", err)
	}
}

func TestStreamPreparedRiskGate(t *testing.T) {
	cfg := opening(t)
	bad := filepath.Join(t.TempDir(), "failed-gate")
	// Return a plausible decision and fail at the mandatory terminal check.
	if err := os.WriteFile(bad, []byte(`#!/bin/sh
IFS= read -r line
rule=${line%% *}
echo "1 $line $rule ALLOW"
exit 7
`), 0700); err != nil {
		t.Fatal(err)
	}
	for _, mode := range []string{"fail", "stale", "cancel", "idle"} {
		t.Run(mode, func(t *testing.T) {
			p, err := startPortfolio(cfg, fixture, portfolioBin)
			if err != nil {
				t.Fatal(err)
			}
			defer p.book.abort()
			defer p.discardSpare()
			id := cfg.Instruments[0]
			w := Wave{Requests: []Instruction{newInstruction("A", "first", "BUY", id)}}
			if _, err := p.project(1, "GENESIS", w); err != nil {
				t.Fatal(err)
			}
			good := p.gateway
			p.gateway = bad
			p.prepareGate()
			spare := p.spare
			if spare == nil || spare.sequence != 0 {
				t.Fatal("missing or used spare")
			}
			p.gateway = good
			next := Wave{Close: true, Requests: []Instruction{newInstruction("B", "second", "SELL", id)}}
			switch mode {
			case "idle":
				p.discardSpare()
			case "stale":
				p.spareSince = time.Now().Add(-time.Minute)
			case "cancel":
				next = Wave{Kill: true, Close: true, Requests: []Instruction{cancelOrder("A", "abort", id, 1)}}
			}
			if mode != "idle" {
				r, err := p.project(2, "previous", next)
				if mode == "fail" {
					if err == nil || !strings.Contains(err.Error(), "exit status 7") || spare.sequence != 1 || p.closed {
						t.Fatal("accepted failed risk worker", err)
					}
				} else if err != nil || r.Live != 0 || !p.closed || spare.sequence != 0 {
					t.Fatal("bad retirement or cancel", err)
				}
			}
			if p.spare != nil || spare.cmd != nil {
				t.Fatal("unreaped spare")
			}
		})
	}
}

// Check every accepted frame against the independent OM-CJSON reader. In
// particular, Go's ordinary JSON decoder accepts some invalid Unicode and
// duplicate fields that must never select a different synthetic instruction.
func FuzzPortfolioFrame(f *testing.F) {
	const valid = `{"previous":"GENESIS","wave":{"close":true,"kill":false,"requests":[]}}`
	for _, raw := range []string{
		valid + "\n", valid, "", "\n", "{}\n",
		strings.Replace(valid, "GENESIS", "stale", 1) + "\n",
		strings.Replace(valid, `"kill":false`, `"kill":true,"kill":false`, 1) + "\n",
		strings.Replace(valid, "[]", `[{"account":"\ud800"}]`, 1) + "\n",
	} {
		f.Add([]byte(raw))
	}
	f.Fuzz(func(t *testing.T, raw []byte) {
		s := waveStream{readFrame: func() ([]byte, error) { return raw, nil }}
		w, end, err := s.next("GENESIS")
		if err != nil {
			return
		}
		if end || len(raw) > MaxStreamFrame || !bytes.HasSuffix(raw, []byte{'\n'}) {
			t.Fatal("accepted invalid frame boundary")
		}
		if _, err := canonjson.ParseCanonical(raw[:len(raw)-1]); err != nil {
			t.Fatal("accepted noncanonical bytes", err)
		}
		if wireWave(t, "GENESIS", w) != string(raw) {
			t.Fatal("frame changed after decoding")
		}
	})
}
