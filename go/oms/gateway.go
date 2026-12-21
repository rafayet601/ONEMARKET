package oms

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"io"
	"os/exec"
	"strconv"
	"time"
)

// A private, lazy child for one offline batch. No worker survives a failure.
// Submit holds the session lock through each synchronous decision.
type batchGate struct {
	binary   string
	cmd      *exec.Cmd
	cancel   context.CancelFunc
	input    io.WriteCloser
	output   *bufio.Reader
	sequence int
	frame    [512]byte // private to the gate, reused under serialized admission
}

func (g *batchGate) start() bool {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	cmd := exec.CommandContext(ctx, g.binary, "--batch")
	in, err := cmd.StdinPipe()
	if err != nil {
		cancel()
		return false
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		in.Close()
		cancel()
		return false
	}
	if err = cmd.Start(); err != nil {
		in.Close()
		out.Close()
		cancel()
		return false
	}
	g.cmd, g.cancel, g.input, g.output = cmd, cancel, in, bufio.NewReader(out)
	return true
}

func (g *batchGate) check(s *Session, q Request, b Balance) bool {
	if g.cmd == nil && !g.start() {
		return false
	}
	// Build the expected echo around the request. Only the request goes
	// to the worker. The ordinal and final decision are independently checked.
	g.sequence++
	frame := strconv.AppendInt(g.frame[:0], int64(g.sequence), 10)
	frame = append(frame, ' ')
	start := len(frame)
	frame = append(frame, s.ruleID...)
	frame = append(frame, ' ')
	frame = append(frame, q.Side...)
	r, c := s.rules, s.controls
	for _, v := range [...]int64{q.Price, q.Qty, r.Low, r.High, r.Tick, r.Lot, r.Max, r.Minor,
		b.Cash - b.HeldCash, b.Shares - b.HeldShares} {
		frame = strconv.AppendInt(append(frame, ' '), v, 10)
	}
	for _, enabled := range [...]bool{
		c.MemberEnabled && c.SessionEnabled && c.InstrumentEnabled && s.enabled[q.Account] && q.Instrument == r.Instrument,
		!q.Automated || c.DataValid,
		!c.Killed && c.RiskAvailable,
	} {
		if enabled {
			frame = append(frame, ' ', '1')
		} else {
			frame = append(frame, ' ', '0')
		}
	}
	frame = append(frame, '\n')
	if n, err := g.input.Write(frame[start:]); err != nil || n != len(frame)-start {
		return false
	}
	frame[len(frame)-1] = ' '
	frame = append(frame, s.ruleID...)
	frame = append(frame, " ALLOW\n"...)
	response, err := g.output.ReadSlice('\n')
	return err == nil && bytes.Equal(response, frame)
}

func (g *batchGate) abort() {
	if g.cmd != nil {
		g.cancel()
		g.input.Close()
		g.cmd.Wait()
		g.cmd = nil
	}
}

// A valid prefix is insufficient. No dispatch until the child has exited
// successfully and consumed exactly the submitted frames.
func (g *batchGate) finish() error {
	if g.cmd == nil {
		return nil
	}
	if err := g.input.Close(); err != nil {
		return err
	}
	if _, err := g.output.ReadByte(); err != io.EOF {
		return errors.New("unexpected risk gateway output")
	}
	err := g.cmd.Wait()
	g.cancel()
	g.cmd = nil
	return err
}

func (s *Session) gateway(g *batchGate) func(Request, Balance) bool {
	return func(q Request, b Balance) bool {
		return g.check(s, q, b)
	}
}
