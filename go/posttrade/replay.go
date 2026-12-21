// Package posttrade verifies one closed synthetic session, then runs two
// independent, read-only projections of its private exchange evidence.
package posttrade

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"

	"onemarket/go/common/envelope"
	"onemarket/go/internal/reference"
	"onemarket/go/internal/runenv"
	"onemarket/go/oms"
	settlement "onemarket/go/settlement_mock"
	"onemarket/go/surveillance"
)

const label = "SYNTHETIC_REFERENCE"

type pack[T any] = reference.Pack[T]

type scenario struct {
	Label        string               `json:"label"`
	AsOf         string               `json:"as_of"`
	Intent       string               `json:"intent_hash"`
	Journal      string               `json:"journal_hash"`
	Settlement   string               `json:"settlement_rule_set_id"`
	Surveillance string               `json:"surveillance_rule_set_id"`
	Owners       []surveillance.Owner `json:"owners"`
	Receipts     []settlement.Receipt `json:"receipts"`
}
type State struct {
	Schema       string              `json:"schema"`
	Label        string              `json:"label"`
	Date         string              `json:"business_date"`
	AsOf         string              `json:"as_of"`
	Intent       string              `json:"intent_hash"`
	Journal      string              `json:"journal_hash"`
	Scenario     string              `json:"scenario_hash"`
	Market       string              `json:"market_rule_set_id"`
	Settlement   string              `json:"settlement_rule_set_id"`
	Surveillance string              `json:"surveillance_rule_set_id"`
	Ledger       settlement.Ledger   `json:"ledger"`
	Cases        []surveillance.Case `json:"review_cases"`
}
type Result struct {
	Hash  string `json:"state_hash"`
	State State  `json:"state"`
}

func canonical(v any) ([]byte, error)           { return reference.Canonical(v) }
func hash(data []byte) string                   { return reference.Hash(data) }
func read(path string, out any) (string, error) { return reference.Read(path, out) }

func load[T any](dir, name, scope, pin string, a oms.Evidence) (T, error) {
	var p pack[T]
	var zero T
	digest, err := read(filepath.Join(dir, name+".r1.json"), &p)
	if err != nil {
		return zero, err
	}
	if pin != "sha256:"+digest || p.Schema != "onemarket.rule_pack.v1" || p.Name != name || p.Revision != 1 ||
		p.Label != label || p.Scope != scope || len(p.Blocked) != 0 || len(p.Requires) != 1 || p.Requires[0] != a.Batch.Rules.Market ||
		envelope.CheckDate(p.Effective) != nil || p.Effective > a.Batch.Date {
		return zero, fmt.Errorf("refused %s rules", scope)
	}
	return p.Rules, nil
}

// Run never creates or repairs a broker session. Scope is one pinned
// journal. No output is available on an evidence or reconciliation error.
func Run(root, session, input string) ([]byte, error) {
	if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
		return nil, err
	}
	var c scenario
	id, err := read(input, &c)
	if err != nil {
		return nil, err
	}
	a, err := oms.VerifyCompleted(session, filepath.Join(root, "tests/fixtures/sim/syn-book.r1.json"), filepath.Join(root, "build/release/cpp"))
	if err != nil {
		return nil, err
	}
	if c.Label != label || c.Intent != a.IntentHash || c.Journal != a.Report.JournalHash {
		return nil, errors.New("scenario does not match verified session")
	}
	dir := filepath.Join(root, "config/rules")
	gross, err := load[settlement.Rules](dir, "syn-gross", "settlement", c.Settlement, a)
	if err != nil {
		return nil, err
	}
	review, err := load[surveillance.Rules](dir, "syn-review", "surveillance", c.Surveillance, a)
	if err != nil {
		return nil, err
	}
	ledger, err := settlement.Calculate(a, gross, c.AsOf, c.Receipts)
	if err != nil {
		return nil, err
	}
	cases, err := surveillance.Review(a, c.Owners, review, c.Surveillance)
	if err != nil {
		return nil, err
	}
	state := State{Schema: "onemarket.posttrade.state.v1", Label: label, Date: a.Batch.Date, AsOf: c.AsOf,
		Intent: c.Intent, Journal: c.Journal, Scenario: id, Market: a.Batch.Rules.Market, Settlement: c.Settlement,
		Surveillance: c.Surveillance, Ledger: ledger, Cases: cases}
	raw, err := canonical(state)
	if err != nil {
		return nil, err
	}
	return canonical(Result{hash(raw), state})
}
