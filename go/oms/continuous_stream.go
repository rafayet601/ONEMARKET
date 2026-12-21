package oms

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"time"

	"onemarket/go/internal/reference"
)

// These non-overlapping intervals are observations of one wave, never
// inputs to simulated clocks, replay, decisions or authoritative records.
type waveTiming struct {
	Submit    time.Duration `json:"submit"`
	RiskExit  time.Duration `json:"risk_exit"`
	Match     time.Duration `json:"match"`
	Reconcile time.Duration `json:"reconcile"`
	Prelaunch time.Duration `json:"prelaunch"`
	Commit    time.Duration `json:"commit"`
}

func (p *portfolio) applyBook(id int64, c command) ([]wireFill, error) {
	if p.timing == nil {
		return p.book.apply(id, c)
	}
	start := time.Now()
	fills, err := p.book.apply(id, c)
	p.timing.Match += time.Since(start)
	return fills, err
}

// MaxStreamFrame includes the required newline.
const MaxStreamFrame = (1 << 20) + 1

type waveStream struct {
	readFrame func() ([]byte, error)
	output    *json.Encoder
	timing    waveTiming
}

type waveFrame struct {
	Previous string `json:"previous"`
	Wave     Wave   `json:"wave"`
}

func (s *waveStream) ready(head string) error {
	return s.output.Encode(map[string]string{"ready": head})
}

func (s *waveStream) next(head string) (Wave, bool, error) {
	s.timing = waveTiming{}
	line, err := s.readFrame()
	if err == io.EOF && len(line) == 0 {
		return Wave{}, true, nil
	}
	if err != nil || len(line) == 0 || len(line) > MaxStreamFrame || line[len(line)-1] != '\n' {
		return Wave{}, false, errors.New("incomplete or oversized wave frame")
	}
	// Require exact canonical bytes for the closed type. This also rejects
	// duplicate keys, aliases, omitted fields, invalid Unicode and extra data.
	raw := line[:len(line)-1]
	var frame waveFrame
	if err := json.Unmarshal(raw, &frame); err != nil {
		return Wave{}, false, err
	}
	expected, err := reference.Canonical(frame)
	if err != nil || !bytes.Equal(expected, raw) {
		return Wave{}, false, errors.New("noncanonical wave frame")
	}
	if frame.Previous != head {
		return Wave{}, false, errors.New("stale wave head")
	}
	return frame.Wave, false, nil
}

func (s *waveStream) emit(ack Acknowledgement) error {
	return s.output.Encode(struct {
		Ack    Acknowledgement `json:"ack"`
		Timing waveTiming      `json:"timing_ns"`
	}{ack, s.timing})
}

// RunPortfolioStream holds the same exclusive lock as a file submission.
// A new connection must know the exact current receipt. Recover ambiguous
// replies via RunPortfolioFiles with the original suffix before reconnecting.
func RunPortfolioStream(opening, dir, previous string, readFrame func() ([]byte, error), output io.Writer) error {
	if readFrame == nil || output == nil {
		return errors.New("missing portfolio pipe")
	}
	var cfg PortfolioConfig
	if _, err := reference.Read(opening, &cfg); err != nil {
		return err
	}
	s := &waveStream{readFrame: readFrame, output: json.NewEncoder(output)}
	return runPortfolio(dir, "tests/fixtures/sim", "build/release/cpp", cfg, previous,
		portfolioRun{stream: s, emit: s.emit})
}

// Overlap loading a fresh executable with the previous wave's storage
// barriers. No state or requests go to this child until the next projection.
func (p *portfolio) prepareGate() {
	if p.closed || p.killed || !p.config.RiskAvailable || !p.config.MemberEnabled || !p.config.SessionEnabled {
		return
	}
	g := &batchGate{binary: p.gateway}
	p.spareSince = time.Now()
	if g.start() {
		p.spare = g
	}
}

func (p *portfolio) discardSpare() {
	if p.spare != nil {
		p.spare.abort()
		p.spare = nil
	}
}

func (p *portfolio) takeGate() *batchGate {
	if p.spare != nil {
		// Leave at least half of the 30 second lifetime for active work.
		if time.Since(p.spareSince) < 15*time.Second {
			g := p.spare
			p.spare = nil
			return g
		}
		p.discardSpare()
	}
	return &batchGate{binary: p.gateway}
}
