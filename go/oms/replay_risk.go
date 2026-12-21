package oms

import (
	"errors"
	"fmt"
)

// replayRisk amortizes process startup only while reconstructing committed
// history. The worker checks each call independently. Its sequence is local
// to a process and does not participate in the journal or synthetic clock.
type replayRisk struct {
	binary          string
	gate            *batchGate
	waves, requests int
}

func (r *replayRisk) acquire(requests int) (*batchGate, error) {
	const maxReplayWaves = 128
	const gatewayFrames = 2048 // --batch bound in cpp/risk_gateway
	if requests < 0 || requests > gatewayFrames {
		return nil, errors.New("invalid risk replay group")
	}
	// Count even retries and local denials, which use no child frame.
	// Never split a wave, and never carry a subprocess across a boundary.
	if r.waves >= maxReplayWaves || requests > gatewayFrames-r.requests {
		if err := r.finish(); err != nil {
			return nil, err
		}
	}
	if r.gate == nil {
		r.gate = &batchGate{binary: r.binary}
	}
	r.waves++
	r.requests += requests
	return r.gate, nil
}

func (r *replayRisk) finish() error {
	if r.gate != nil {
		if err := r.gate.finish(); err != nil {
			r.abort()
			return fmt.Errorf("risk replay verification: %w", err)
		}
	}
	r.gate, r.waves, r.requests = nil, 0, 0
	return nil
}

func (r *replayRisk) abort() {
	if r.gate != nil {
		r.gate.abort()
	}
}
