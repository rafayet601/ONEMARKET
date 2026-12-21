package oms

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/envelope"
	"onemarket/go/internal/runenv"
)

type Batch struct {
	Date        string
	Seed        uint64
	Start, Step int64
	Accounts    map[string]Balance
	Entitled    []string
	Controls    Controls
	Requests    []Request
	Rules       Rules
}
type Report struct {
	Decisions   []Decision
	Orders      []Order
	Balances    map[string]Balance
	Trades      []Trade
	JournalHash string
}
type command struct {
	ID     int64  `json:"command_id"`
	Order  int64  `json:"order_id"`
	Action string `json:"action"`
	Price  int64  `json:"price_ticks"`
	Qty    int64  `json:"qty_units"`
}
type event struct {
	Source, Schema string
	At             string `json:"occurred_at"`
	EventID        string `json:"event_id"`
	Seq            int64  `json:"source_seq"`
	Date           string `json:"business_date"`
	Market         string `json:"rule_set_id"`
	Payload        struct {
		ID         string `json:"trade_id"`
		Buy        string `json:"buy_order_id"`
		Sell       string `json:"sell_order_id"`
		Instrument int64  `json:"instrument_id"`
		Price      int64  `json:"price_ticks"`
		Qty        int64  `json:"qty_units"`
		Status     string
		Order      int64 `json:"order_id"`
		Command    int64 `json:"command_id"`
	}
}

// pin publishes a synced, immutable file. A retry must match it byte for byte.
func pin(dir *os.File, name string, value any, readOnly bool) error {
	data, err := json.Marshal(value)
	if err != nil {
		return err
	}
	path := filepath.Join(dir.Name(), name)
	if prior, e := os.ReadFile(path); e == nil {
		if !bytes.Equal(data, prior) {
			return fmt.Errorf("changed %s", name)
		}
		return nil
	} else if !os.IsNotExist(e) {
		return e
	}
	if readOnly {
		return fmt.Errorf("missing %s", name)
	}
	f, err := os.CreateTemp(dir.Name(), ".pending-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(data); err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	if err = os.Link(f.Name(), path); err != nil {
		return err
	}
	return dir.Sync()
}

func (s *Session) dropCopy(raw []byte, commands []command, report *Report, audit *Evidence) error {
	var result struct {
		Events []event
		Hash   string `json:"journal_hash"`
		Trades int    `json:"trades"`
	}
	if err := json.Unmarshal(raw, &result); err != nil {
		return err
	}
	n := 0
	for i, e := range result.Events {
		if e.Source != "exchange-sim" || e.Seq != int64(i+1) || e.Market != s.rules.Market || e.Date != s.date {
			return errors.New("invalid event stream")
		}
		p := e.Payload
		if audit != nil {
			at, err := envelope.ParseTime(e.At)
			if err != nil {
				return err
			}
			kind := p.Status
			if e.Schema == "onemarket.trade.executed.v1" {
				kind = "TRADE"
			}
			audit.Events = append(audit.Events, Activity{Seq: e.Seq, At: at, ID: e.EventID, Kind: kind, Order: p.Order, TradeID: p.ID})
		}
		switch e.Schema {
		case "onemarket.sim.outcome.v1":
			if n >= len(commands) || commands[n].ID != p.Command || commands[n].Order != p.Order {
				return errors.New("outcome mismatch")
			}
			if commands[n].Action == "CANCEL" {
				if p.Status == "CANCELED" {
					if err := s.Notice(p.Order, "CANCELED"); err != nil {
						return err
					}
				} else if p.Status != "NOT_OPEN" || s.live(p.Order) != nil {
					return errors.New("unconfirmed cancellation")
				}
			} else if p.Status != "ACCEPTED" {
				return errors.New("unexpected exchange rejection")
			}
			n++
		case "onemarket.trade.executed.v1":
			id := func(label string) int64 {
				if !strings.HasPrefix(label, "O-") {
					return 0
				}
				v, err := strconv.ParseInt(label[2:], 10, 64)
				if err != nil {
					return 0
				}
				return v
			}
			t := Trade{e.Source, e.Date, p.ID, e.Market, p.Instrument, id(p.Buy), id(p.Sell), p.Price, p.Qty}
			fresh, err := s.Book(t)
			if err != nil {
				return err
			}
			if fresh {
				report.Trades = append(report.Trades, t)
			}
		default:
			return errors.New("unexpected schema")
		}
	}
	if n != len(commands) || len(report.Trades) != result.Trades || len(result.Hash) != 64 {
		return errors.New("incomplete drop copy")
	}
	report.JournalHash = result.Hash
	return nil
}

// Existing evidence must be a possible prefix of the publication order.
// Never reconstruct missing pre-dispatch evidence from a caller's new input.
func inspectSession(d *os.File) (bool, error) {
	entries, err := d.ReadDir(-1)
	if err != nil {
		return false, err
	}
	seen := map[string]bool{}
	for _, entry := range entries {
		name := entry.Name()
		switch name {
		case "journal":
			if !entry.IsDir() {
				return false, errors.New("invalid journal directory")
			}
		case "intent.json", "receipts.json", "orders.json", "dispatched", "unknown.json", "result.json":
			if !entry.Type().IsRegular() {
				return false, fmt.Errorf("invalid session file %s", name)
			}
		default:
			continue
		}
		seen[name] = true
	}
	completed := seen["result.json"]
	if (len(seen) > 0 && !seen["intent.json"]) ||
		((completed || seen["orders.json"]) && !seen["receipts.json"]) ||
		(seen["dispatched"] && !seen["orders.json"]) ||
		(seen["journal"] != seen["dispatched"]) ||
		((seen["unknown.json"] || (completed && seen["orders.json"])) && !seen["journal"]) {
		return false, errors.New("incomplete session evidence")
	}
	return completed, nil
}

// RunBatch owns one directory per trading session. Reopening a directory
// reconstructs holds and receipts from immutable intent and exchange evidence.
func RunBatch(dir, pack, bin string, b Batch) (Report, error) {
	return runBatch(dir, pack, bin, b, nil)
}

// Activity is a private journal reference, never a public feed message.
type Activity struct {
	Seq, At, Order    int64
	ID, Kind, TradeID string
}

type Evidence struct {
	Batch      Batch
	IntentHash string
	Report     Report
	Events     []Activity
}

// VerifyCompleted replays a finished session with all pre-dispatch gates.
// It cannot start, resume or repair a session. Pin checks under the lock
// must match the exact intent bytes read here.
func VerifyCompleted(dir, pack, bin string) (Evidence, error) {
	var a Evidence
	path := filepath.Join(dir, "intent.json")
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 8<<20 {
		return a, errors.New("missing or invalid intent")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return a, err
	}
	if err = json.Unmarshal(raw, &a.Batch); err != nil {
		return a, err
	}
	encoded, err := json.Marshal(a.Batch)
	if err != nil || !bytes.Equal(encoded, raw) {
		return Evidence{}, errors.New("noncanonical OMS intent")
	}
	a.IntentHash = fmt.Sprintf("%x", sha256.Sum256(raw))
	a.Report, err = runBatch(dir, pack, bin, a.Batch, &a)
	if err != nil {
		return Evidence{}, err
	}
	return a, nil
}

func runBatch(dir, pack, bin string, b Batch, audit *Evidence) (Report, error) {
	var out Report
	if _, err := runenv.Parse(os.Getenv("ONEMARKET_ENV")); err != nil {
		return out, err
	}
	if len(b.Requests) == 0 || len(b.Requests) > 2048 || b.Step < 1 || b.Step > 1000000000 {
		return out, errors.New("invalid batch bounds")
	}
	// Check the actual end below once the number of routed orders is known.
	if b.Start < 0 || time.Unix(0, b.Start).UTC().Format(time.DateOnly) != b.Date {
		return out, errors.New("invalid session start")
	}
	data, err := os.ReadFile(pack)
	if err != nil {
		return out, err
	}
	v, err := canonjson.Parse(data)
	if err != nil {
		return out, err
	}
	canonical, err := canonjson.Encode(v)
	if err != nil {
		return out, err
	}
	if fmt.Sprintf("sha256:%x", sha256.Sum256(canonical)) != b.Rules.Market {
		return out, errors.New("market digest mismatch")
	}
	var market struct{ Rules Rules }
	if err = json.Unmarshal(data, &market); err != nil {
		return out, err
	}
	m, r := market.Rules, b.Rules
	if m.Low != r.Low || m.High != r.High || m.Tick != r.Tick || m.Lot != r.Lot || m.Max != r.Max {
		return out, errors.New("risk and market rules disagree")
	}
	s, err := New(b.Date, r, b.Accounts)
	if err != nil {
		return out, err
	}
	d, err := os.Open(dir)
	if err != nil {
		return out, err
	}
	defer d.Close()
	if err = syscall.Flock(int(d.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return out, err
	}
	completed, err := inspectSession(d)
	if err != nil {
		return out, err
	}
	if audit != nil && !completed {
		return out, errors.New("post-trade requires a completed session")
	}
	verify := func(name string, v any) error { return pin(d, name, v, audit != nil) }
	if audit == nil {
		parent, err := os.Open(filepath.Dir(filepath.Clean(dir)))
		if err != nil {
			return out, err
		}
		err = parent.Sync()
		parent.Close()
		if err != nil {
			return out, err
		}
	}
	if err = verify("intent.json", b); err != nil {
		return out, err
	}
	// This runner only has historical data. A user-supplied flag cannot
	// establish freshness for an automated order (RI-08).
	controls := b.Controls
	controls.DataValid = false
	s.SetControls(controls)
	for _, a := range b.Entitled {
		s.Enable(a, true)
	}
	gate := &batchGate{binary: filepath.Join(bin, "risk_gateway", "risk-gateway")}
	defer gate.abort()
	s.gate = s.gateway(gate)
	for i, q := range b.Requests {
		if err = s.Advance(int64(i) * b.Step); err != nil {
			return out, err
		}
		decision := s.Submit(q)
		if decision.Status == "GATE_DENIED" {
			return out, errors.New("risk gateway unavailable or disagrees")
		}
		out.Decisions = append(out.Decisions, decision)
	}
	if err = gate.finish(); err != nil {
		return out, err
	}
	if err = verify("receipts.json", out.Decisions); err != nil {
		return out, err
	}
	var commands []command
	for _, o := range s.orders {
		commands = append(commands, command{o.ID, o.ID, o.Side, o.Price, o.Qty})
	}
	for _, o := range s.orders {
		commands = append(commands, command{int64(len(commands) + 1), o.ID, "CANCEL", 0, 0})
	}
	if len(commands) == 0 {
		// inspectSession requires orders.json for every dispatch or journal.
		if _, err := os.Lstat(filepath.Join(dir, "orders.json")); !os.IsNotExist(err) {
			return out, errors.New("unexpected dispatch evidence for unsubmitted batch")
		}
	} else {
		end := b.Start + int64(len(commands))*b.Step
		if end < b.Start || time.Unix(0, end).UTC().Format(time.DateOnly) != b.Date {
			return out, errors.New("session clock crosses business date")
		}
		if completed {
			if _, err = os.Lstat(filepath.Join(dir, "dispatched")); err != nil {
				return out, errors.New("missing dispatch evidence")
			}
		}
		script := map[string]any{"label": r.Label, "master_seed": b.Seed, "business_date": b.Date, "start_time_ns": b.Start, "step_ns": b.Step, "instrument_id": r.Instrument, "rule_set_id": r.Market, "commands": commands}
		if err = verify("orders.json", script); err != nil {
			return out, err
		}
		journal := filepath.Join(dir, "journal")
		mode := "run"
		if _, e := os.Stat(journal); e == nil {
			mode = "resume"
			if completed {
				mode = "replay"
			}
		} else if !os.IsNotExist(e) {
			return out, e
		} else if _, e = os.Stat(filepath.Join(dir, "dispatched")); !os.IsNotExist(e) {
			return out, errors.New("missing journal after dispatch")
		}
		if audit != nil && mode != "replay" {
			return out, errors.New("missing archived exchange")
		}
		if err = verify("dispatched", true); err != nil {
			return out, err
		}
		invoke := func(action, input string) ([]byte, error) {
			// All commands in this bounded offline batch are already available.
			// Share flushes without waiting for future arrivals. Only a verified
			// replay after the final mark can release fills to the ledger.
			args := []string{action, input, pack, journal, "--events"}
			if action != "replay" {
				args = append(args, "--commit-groups=64")
			}
			return exec.Command(filepath.Join(bin, "exchange_sim", "exchange-sim"), args...).Output()
		}
		raw, err := invoke(mode, filepath.Join(dir, "orders.json"))
		if err != nil {
			if completed {
				return out, fmt.Errorf("completed journal verification: %w", err)
			}
			for _, o := range s.orders {
				if e := s.Notice(o.ID, "DISCONNECTED"); e != nil {
					return out, e
				}
			}
			out.Balances, out.Orders = s.Snapshot()
			if e := verify("unknown.json", out); e != nil {
				return out, e
			}
			return out, fmt.Errorf("UNKNOWN_PENDING_RECONCILIATION: %w", err)
		}
		replay, err := invoke("replay", "-")
		if err != nil || !bytes.Equal(raw, replay) {
			return out, errors.New("exchange replay mismatch")
		}
		if err = s.dropCopy(replay, commands, &out, audit); err != nil {
			return out, err
		}
	}
	if err = s.Reconcile(true); err != nil {
		return out, err
	}
	out.Balances, out.Orders = s.Snapshot()
	return out, verify("result.json", out)
}
