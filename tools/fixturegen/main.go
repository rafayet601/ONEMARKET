// Command fixturegen emits one canonical synthetic trade-delivery fixture.
// It runs offline and does not open a journal or activate rules.
package main

import (
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"fmt"
	"os"

	cj "onemarket/go/common/canonjson"
	"onemarket/go/common/envelope"
	"onemarket/go/common/ids"
	"onemarket/go/common/prng"
)

//go:embed scenario.json
var scenario []byte

type config struct {
	Seed       uint64 `json:"master_seed"`
	Date       string `json:"business_date"`
	Start      int64  `json:"start_time_ns"`
	Instrument uint64 `json:"instrument_id"`
	MinPrice   int64  `json:"min_price_ticks"`
	MaxPrice   int64  `json:"max_price_ticks"`
	MaxQty     int64  `json:"max_qty_units"`
	RuleID     string `json:"rule_set_id"`
}

func canonical(v any) ([]byte, error) {
	b, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	value, err := cj.Parse(b)
	if err != nil {
		return nil, err
	}
	return cj.Encode(value)
}

func generate(c config) ([]byte, error) {
	if c.Instrument == 0 || c.MinPrice < 1 || c.MaxQty < 1 || c.Start < 0 {
		return nil, fmt.Errorf("invalid scenario bounds")
	}
	rng, err := prng.New(c.Seed, "fixture.executions")
	if err != nil {
		return nil, err
	}
	price, err := rng.Range(c.MinPrice, c.MaxPrice)
	if err != nil {
		return nil, err
	}
	qty, err := rng.Range(1, c.MaxQty)
	if err != nil {
		return nil, err
	}
	key := ids.NewKey(c.Seed)
	const source = "exchange-sim"
	correlation, err := key.Derive(ids.DomainCorrelation, source, 1, c.Start)
	if err != nil {
		return nil, err
	}
	payload := cj.NewObject(
		cj.Member{Key: "trade_id", Value: cj.NewString("SIM-1")},
		cj.Member{Key: "buy_order_id", Value: cj.NewString("BUY-1")},
		cj.Member{Key: "sell_order_id", Value: cj.NewString("SELL-1")},
		cj.Member{Key: "instrument_id", Value: cj.NewUint64(c.Instrument)},
		cj.Member{Key: "price_ticks", Value: cj.NewInt64(price)},
		cj.Member{Key: "qty_units", Value: cj.NewInt64(qty)})
	e, err := (envelope.Envelope{Schema: "onemarket.trade.executed.v1", Source: source, SourceSeq: 1,
		BusinessDate: c.Date, OccurredAtNS: c.Start, RuleSetID: c.RuleID, CorrelationID: correlation, Payload: payload}).WithEventID(key)
	if err != nil {
		return nil, err
	}
	event, err := e.Encode()
	if err != nil {
		return nil, err
	}
	// Two deliveries of the same event must contribute one execution.
	trade := json.RawMessage(event)
	state, err := canonical(map[string]any{"schema": "onemarket.fixture.state.v1", "last_local_seq": 2,
		"last_logical_time_ns": c.Start, "next_source_seq": 2, "executions": []json.RawMessage{trade}})
	if err != nil {
		return nil, err
	}
	return canonical(map[string]any{
		"schema": "onemarket.fixture.duplicate_execution.v1", "label": "SYNTHETIC_REFERENCE", "config": c,
		"input_commands": []json.RawMessage{trade, trade}, "expected_event_journal": []json.RawMessage{trade},
		"expected_state": json.RawMessage(state), "expected_state_hash": fmt.Sprintf("%x", sha256.Sum256(state)),
		"expected_reconciliation": map[string]int64{"deliveries": 2, "duplicates": 1, "executions": 1, "qty_units": qty}})
}

func run() error {
	if env, ok := os.LookupEnv("ONEMARKET_ENV"); ok && env != "SIM" && env != "DEV" {
		return fmt.Errorf("environment not permitted")
	}
	var c config
	if err := json.Unmarshal(scenario, &c); err != nil {
		return err
	}
	out, err := generate(c)
	if err != nil {
		return err
	}
	_, err = os.Stdout.Write(out)
	return err
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
