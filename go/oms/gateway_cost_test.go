package oms

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"os/exec"
	"strings"
	"testing"
)

// This in-memory pipe checks the exact write and supplies the reply. It
// isolates framing from scheduling, process setup and the C++ decision.
type frameSink struct {
	want  string
	short bool
}

func (w frameSink) Write(p []byte) (int, error) {
	if string(p) != w.want {
		return 0, fmt.Errorf("unexpected risk frame %q", p)
	}
	if w.short {
		return len(p) - 1, nil
	}
	return len(p), nil
}

// The original formatter uses io.WriteString. Keep its sink allocation-free, too.
func (w frameSink) WriteString(s string) (int, error) {
	if s != w.want {
		return 0, fmt.Errorf("unexpected risk frame %q", s)
	}
	if w.short {
		return len(s) - 1, nil
	}
	return len(s), nil
}
func (w frameSink) Close() error { return nil }

// Independent reference for the original wire format.
func referenceFrame(s *Session, q Request, b Balance, seq int) (string, string) {
	r, c := s.rules, s.controls
	flag := func(on bool) int {
		if on {
			return 1
		}
		return 0
	}
	input := fmt.Sprintln(s.ruleID, q.Side, q.Price, q.Qty, r.Low, r.High, r.Tick, r.Lot, r.Max, r.Minor,
		b.Cash-b.HeldCash, b.Shares-b.HeldShares,
		flag(c.MemberEnabled && c.SessionEnabled && c.InstrumentEnabled && s.enabled[q.Account] && q.Instrument == r.Instrument),
		flag(!q.Automated || c.DataValid), flag(!c.Killed && c.RiskAvailable))
	return input, fmt.Sprintf("%d %s %s ALLOW\n", seq, strings.TrimSuffix(input, "\n"), s.ruleID)
}

func TestRiskFrameBytes(t *testing.T) {
	s := setup(t)
	g := &batchGate{cmd: &exec.Cmd{}}
	check := s.gateway(g)
	b := Balance{Cash: math.MaxInt64, HeldCash: 45, Shares: 91, HeldShares: 51}
	// Invoke the private transport directly to cover control values that
	// Submit would refuse locally. No decision is booked.
	for i := 1; i <= 2048; i++ {
		c := func(bit uint) bool { return i&(1<<bit) != 0 }
		s.controls = Controls{c(0), c(1), c(2), c(3), c(4), c(5)}
		q := buy
		if c(6) {
			q = sell
		}
		if c(7) {
			q.Instrument++
		}
		if c(8) {
			q.Price, q.Qty = math.MinInt64, math.MaxInt64
		}
		s.enabled[q.Account] = c(9)
		q.Automated = c(10)
		input, reply := referenceFrame(s, q, b, i)
		g.input = frameSink{want: input}
		g.output = bufio.NewReader(strings.NewReader(reply))
		if !check(q, b) {
			t.Fatalf("frame %d differs", i)
		}
	}
}

func TestRiskFrameMismatch(t *testing.T) {
	s := setup(t)
	b := s.balance(buy.Account)
	input, reply := referenceFrame(s, buy, b, 1)
	short := &batchGate{cmd: &exec.Cmd{}, input: frameSink{want: input, short: true}, output: bufio.NewReader(strings.NewReader(reply))}
	if s.gateway(short)(buy, b) {
		t.Fatal("accepted a short write")
	}
	for _, tc := range []struct{ name, response string }{
		{"denial", strings.TrimSuffix(reply, "ALLOW\n") + "DENY\n"},
		{"partial EOF", strings.TrimSuffix(reply, "\n")},
		{"oversized", strings.TrimSuffix(reply, "\n") + strings.Repeat(" ", 4096) + "\n"},
	} {
		g := &batchGate{cmd: &exec.Cmd{}, input: frameSink{want: input}, output: bufio.NewReader(strings.NewReader(tc.response))}
		if s.gateway(g)(buy, b) {
			t.Errorf("accepted %s", tc.name)
		}
	}
	for i := range reply {
		bad := []byte(reply)
		bad[i] ^= 1
		g := &batchGate{cmd: &exec.Cmd{}, input: frameSink{want: input}, output: bufio.NewReader(bytes.NewReader(bad))}
		if s.gateway(g)(buy, b) {
			t.Fatalf("accepted changed byte %d", i)
		}
	}
}

func BenchmarkRiskFraming(b *testing.B) {
	raw, err := os.ReadFile(fixture + "risk.json")
	if err != nil {
		b.Fatal(err)
	}
	var r Rules
	if err := json.Unmarshal(raw, &r); err != nil {
		b.Fatal(err)
	}
	balance := Balance{Cash: 101000, Shares: 100}
	s, err := New(date, r, map[string]Balance{buy.Account: balance})
	if err != nil {
		b.Fatal(err)
	}
	s.SetControls(ready)
	s.Enable(buy.Account, true)
	input, reply := referenceFrame(s, buy, balance, 1234)
	reader := strings.NewReader(reply)
	g := &batchGate{cmd: &exec.Cmd{}, input: frameSink{want: input}, output: bufio.NewReader(reader)}
	check := s.gateway(g)
	b.ReportAllocs()
	for b.Loop() {
		reader.Reset(reply)
		g.output.Reset(reader)
		g.sequence = 1233
		if !check(buy, balance) {
			b.Fatal("invalid reply")
		}
	}
}
