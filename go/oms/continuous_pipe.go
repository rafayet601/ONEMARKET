package oms

import (
	"bufio"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"time"

	"onemarket/go/internal/runenv"
)

type wireFill struct{ Buy, Sell, Price, Qty int64 }

// Exactly one private child and one outstanding operation at a time. Each
// operation has a deadline, but a healthy idle worker has no lifetime limit.
type bookPipe struct {
	cmd     *exec.Cmd
	input   io.WriteCloser
	output  io.ReadCloser
	reader  *bufio.Reader
	rules   map[int64]Rules
	timeout time.Duration
	closed  bool
}

const maxBookFills = 4096

func startBook(binary string, rules []Rules) (*bookPipe, error) {
	if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
		return nil, err
	}
	if !strings.ContainsRune(binary, os.PathSeparator) || len(rules) == 0 || len(rules) > 1024 {
		return nil, errors.New("invalid book executable path or market count")
	}
	p := &bookPipe{cmd: exec.Command(binary), rules: make(map[int64]Rules), timeout: 10 * time.Second}
	var header strings.Builder
	fmt.Fprintln(&header, "SYNTHETIC_REFERENCE", len(rules))
	for _, r := range rules {
		_, duplicate := p.rules[r.Instrument]
		if duplicate || r.Label != "SYNTHETIC_REFERENCE" || r.Instrument <= 0 ||
			r.Low <= 0 || r.High < r.Low || r.Lot <= 0 || r.Tick <= 0 || r.Max <= 0 || r.Max > 1_000_000_000_000 {
			return nil, errors.New("invalid continuous book rules")
		}
		p.rules[r.Instrument] = r
		fmt.Fprintln(&header, r.Instrument, r.Low, r.High, r.Tick, r.Lot, r.Max)
	}
	var err error
	if p.input, err = p.cmd.StdinPipe(); err != nil {
		return nil, err
	}
	if p.output, err = p.cmd.StdoutPipe(); err != nil {
		p.input.Close()
		return nil, err
	}
	if err = p.cmd.Start(); err != nil {
		p.input.Close()
		p.output.Close()
		return nil, err
	}
	// Up to four 19-digit positive int64 values plus separators per fill.
	p.reader = bufio.NewReaderSize(p.output, 128+maxBookFills*80)
	line, err := p.request(header.String())
	if err != nil {
		return nil, err
	}
	if line != "READY" {
		p.abort()
		return nil, errors.New("unexpected continuous book greeting")
	}
	return p, nil
}

// interrupt can run on the watchdog goroutine. Only the controller calls
// Wait, after reading the terminal frame or interrupting a failed operation.
func (p *bookPipe) interrupt() {
	p.cmd.Process.Kill()
	p.input.Close()
	p.output.Close()
}

func (p *bookPipe) abort() {
	if p != nil && !p.closed {
		p.interrupt()
		p.cmd.Wait()
		p.closed = true
	}
}

func (p *bookPipe) request(frame string) (string, error) {
	if p.closed {
		return "", errors.New("continuous book closed")
	}
	timer := time.AfterFunc(p.timeout, p.interrupt)
	_, err := io.WriteString(p.input, frame)
	var raw []byte
	if err == nil {
		raw, err = p.reader.ReadSlice('\n')
	}
	if !timer.Stop() {
		err = os.ErrDeadlineExceeded
	}
	if err != nil || p.reader.Buffered() != 0 {
		p.abort()
		if err != nil {
			return "", fmt.Errorf("continuous book request: %w", err)
		}
		return "", errors.New("unsolicited continuous book output")
	}
	return string(raw[:len(raw)-1]), nil
}

func (p *bookPipe) finish() error {
	if p.closed {
		return errors.New("continuous book already closed")
	}
	timer := time.AfterFunc(p.timeout, p.interrupt)
	err := p.input.Close()
	if err == nil {
		if _, end := p.reader.ReadByte(); end != io.EOF {
			err = errors.New("missing clean EOF from continuous book")
		}
	}
	if err != nil {
		p.abort()
	} else {
		err = p.cmd.Wait()
		p.closed = true
	}
	if !timer.Stop() {
		return os.ErrDeadlineExceeded
	}
	return err
}

func (p *bookPipe) digest(kind string) (string, error) {
	if kind != "CHECK" && kind != "OPEN" {
		p.abort()
		return "", errors.New("unknown book digest")
	}
	reply, err := p.request(kind + "\n")
	if err != nil {
		return "", err
	}
	value, ok := strings.CutPrefix(reply, kind+" ")
	if !ok || len(value) != 64 || strings.Trim(value, "0123456789abcdef") != "" {
		p.abort()
		return "", errors.New("invalid continuous book digest")
	}
	return value, nil
}

func (p *bookPipe) apply(instrument int64, c command) ([]wireFill, error) {
	r, ok := p.rules[instrument]
	cancel := c.Action == "CANCEL" && c.Order < c.ID && c.Price == 0 && c.Qty == 0
	create := (c.Action == "BUY" || c.Action == "SELL") && c.Order == c.ID && ok &&
		c.Price >= r.Low && c.Price <= r.High && c.Price%r.Tick == 0 &&
		c.Qty > 0 && c.Qty <= r.Max && c.Qty%r.Lot == 0
	if !ok || c.Order <= 0 || (!cancel && !create) {
		p.abort()
		return nil, errors.New("invalid continuous book command")
	}
	reply, err := p.request(fmt.Sprintln(instrument, c.ID, c.Order, c.Action, c.Price, c.Qty))
	if err != nil {
		return nil, err
	}
	fills, err := parseBookReply(r, c, reply)
	if err != nil {
		p.abort()
	}
	return fills, err
}

// Accept only canonical decimal integers. -1 is never a valid wire value.
func bookNumber(s string) int64 {
	if s == "" || s[0] < '0' || s[0] > '9' || (s[0] == '0' && len(s) > 1) {
		return -1
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return -1
	}
	return n
}

func parseBookReply(r Rules, c command, line string) ([]wireFill, error) {
	parts := strings.Split(line, " ")
	if len(parts) < 4 || bookNumber(parts[0]) != r.Instrument || bookNumber(parts[1]) != c.ID {
		return nil, errors.New("continuous book response identity mismatch")
	}
	count := bookNumber(parts[3])
	if count < 0 || count > maxBookFills || len(parts) != 4+4*int(count) {
		return nil, errors.New("invalid continuous book fill count")
	}
	if c.Action == "CANCEL" {
		if parts[2] != "CANCELED" || count != 0 {
			return nil, errors.New("continuous book cancellation disagrees")
		}
		return nil, nil
	}
	if parts[2] != "ACCEPTED" {
		return nil, errors.New("continuous book did not accept order")
	}
	var fills []wireFill
	if count > 0 {
		fills = make([]wireFill, 0, count)
	}
	remaining := c.Qty
	seen := make(map[int64]bool)
	var priorPrice, priorID int64
	for i := 4; i < len(parts); i += 4 {
		f := wireFill{bookNumber(parts[i]), bookNumber(parts[i+1]), bookNumber(parts[i+2]), bookNumber(parts[i+3])}
		taker, maker := f.Buy, f.Sell
		buy := c.Action == "BUY"
		if !buy {
			taker, maker = maker, taker
		}
		if taker != c.Order || maker <= 0 || maker >= c.Order || seen[maker] ||
			f.Qty <= 0 || f.Qty > remaining || f.Qty%r.Lot != 0 ||
			f.Price < r.Low || f.Price > r.High || f.Price%r.Tick != 0 ||
			(buy && f.Price > c.Price) || (!buy && f.Price < c.Price) {
			return nil, errors.New("invalid continuous book fill")
		}
		// New order IDs are lane-local sequence numbers. This controller
		// supports new orders and cancels, so IDs order makers at a price.
		if priorID != 0 && ((buy && f.Price < priorPrice) || (!buy && f.Price > priorPrice) ||
			(f.Price == priorPrice && maker <= priorID)) {
			return nil, errors.New("out-of-order continuous book fills")
		}
		priorPrice, priorID = f.Price, maker
		remaining -= f.Qty
		seen[maker] = true
		fills = append(fills, f)
	}
	return fills, nil
}
