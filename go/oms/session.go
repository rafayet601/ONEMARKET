// Package oms models a single offline SYNTHETIC_REFERENCE trading session.
package oms

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"math"
	"sync"

	"onemarket/go/common/canonjson"
	"onemarket/go/common/envelope"
	fp "onemarket/go/common/fixedpoint"
)

type Rules struct {
	Label      string `json:"label"`
	Effective  string `json:"effective_from"`
	Market     string `json:"market_rule_set_id"`
	Instrument int64  `json:"instrument_id"`
	Low        int64  `json:"min_price_ticks"`
	High       int64  `json:"max_price_ticks"`
	Tick       int64  `json:"tick"`
	Lot        int64  `json:"lot"`
	Max        int64  `json:"max_qty_units"`
	Minor      int64  `json:"tick_value_minor"`
	Currency   string `json:"currency"`
	Window     int64  `json:"window_ns"`
	Limit      int64  `json:"attempt_limit"`
	STP        bool   `json:"self_trade_prevention"`
}
type Balance struct{ Cash, Shares, HeldCash, HeldShares int64 }
type Request struct {
	Account, Key, Side     string
	Instrument, Price, Qty int64
	Automated              bool
}
type Decision struct {
	Order          int64
	Status, RuleID string
}
type Order struct {
	Request
	ID, Remaining int64
	Status        string
}
type Controls struct{ MemberEnabled, SessionEnabled, InstrumentEnabled, RiskAvailable, DataValid, Killed bool }
type Trade struct {
	Source, Date, ID, Market          string
	Instrument, Buy, Sell, Price, Qty int64
}
type clientKey struct{ account, key string }
type receipt struct {
	request Request
	result  Decision
}
type tradeKey struct{ source, date, id string }

type funds struct{ cash, held int64 }

type counter struct{ window, count int64 }
type Session struct {
	clock                      int64
	rates                      map[string]counter
	gate                       func(Request, Balance) bool
	mu                         sync.Mutex
	rules                      Rules
	ruleID, date               string
	tick                       fp.TickValue
	controls                   Controls
	enabled                    map[string]bool
	balances                   map[string]Balance
	shared                     map[string]funds // private lanes only, serialized by the portfolio owner
	stp                        stpIndex
	receipts                   map[clientKey]receipt
	orders                     []Order
	booked                     map[tradeKey]Trade
	arrivals                   []Trade
	initialCash, initialShares int64
}

func New(date string, r Rules, accounts map[string]Balance) (*Session, error) {
	if r.Window <= 0 || r.Limit <= 0 || r.Label != "SYNTHETIC_REFERENCE" || envelope.CheckDate(date) != nil || envelope.CheckDate(r.Effective) != nil || r.Effective > date || r.Instrument <= 0 || r.Low <= 0 || r.High < r.Low || r.Lot <= 0 || r.Tick <= 0 || r.Max <= 0 || len(r.Market) != 71 || r.Market[:7] != "sha256:" {
		return nil, errors.New("invalid synthetic rules")
	}
	for _, ch := range r.Market[7:] {
		if !(ch >= '0' && ch <= '9' || ch >= 'a' && ch <= 'f') {
			return nil, errors.New("invalid market digest")
		}
	}
	currency, err := fp.NewCurrency(r.Currency)
	if err != nil {
		return nil, err
	}
	tick, err := fp.NewTickValue(r.Minor, currency)
	if err != nil {
		return nil, err
	}
	raw, err := json.Marshal(r)
	if err != nil {
		return nil, err
	}
	value, err := canonjson.Parse(raw)
	if err != nil {
		return nil, err
	}
	raw, err = canonjson.Encode(value)
	if err != nil {
		return nil, err
	}
	s := &Session{
		date: date, rules: r, tick: tick, ruleID: fmt.Sprintf("sha256:%x", sha256.Sum256(raw)),
		balances: make(map[string]Balance, len(accounts)),
		enabled:  make(map[string]bool, len(accounts)),
		rates:    map[string]counter{},
		receipts: map[clientKey]receipt{},
		booked:   map[tradeKey]Trade{},
	}
	if r.STP {
		s.stp = make(stpIndex)
	}
	for id, b := range accounts {
		if id == "" || b.Cash < 0 || b.Shares < 0 || b.HeldCash != 0 || b.HeldShares != 0 || b.Cash > math.MaxInt64-s.initialCash || b.Shares > math.MaxInt64-s.initialShares {
			return nil, errors.New("invalid opening balances")
		}
		s.initialCash += b.Cash
		s.initialShares += b.Shares
		s.balances[id] = b
	}
	return s, nil
}
func (s *Session) SetControls(c Controls) { s.mu.Lock(); defer s.mu.Unlock(); s.controls = c }
func (s *Session) Enable(account string, on bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := s.balances[account]; ok {
		s.enabled[account] = on
	}
}
func (s *Session) cost(price, qty int64) (int64, error) {
	total, err := fp.Notional(fp.NewPriceTicks(price), fp.NewQtyUnits(qty), s.tick)
	if err != nil {
		return 0, err
	}
	amount, err := total.Narrow()
	return amount.Minor(), err
}

// Single-book sessions own their full balances. Private portfolio lanes
// own only shares and draw cash from one shared account ledger.
func (s *Session) balance(account string) Balance {
	b := s.balances[account]
	if s.shared != nil {
		f := s.shared[account]
		b.Cash, b.HeldCash = f.cash, f.held
	}
	return b
}

func (s *Session) storeBalance(account string, b Balance) {
	if s.shared != nil {
		s.shared[account] = funds{b.Cash, b.HeldCash}
		b.Cash, b.HeldCash = 0, 0
	}
	s.balances[account] = b
}

// authorize calculates a proposed reservation on a private balance copy.
// Both risk checks see the same available funds before the proposed hold.
func (s *Session) authorize(q Request, b *Balance) string {
	c, r := s.controls, s.rules
	switch {
	case c.Killed:
		return "KILLED"
	case !c.RiskAvailable:
		return "RISK_UNAVAILABLE"
	case !c.MemberEnabled || !c.SessionEnabled || !c.InstrumentEnabled || !s.enabled[q.Account] || q.Instrument != r.Instrument:
		return "DENIED"
	case q.Automated && !c.DataValid:
		return "STALE_DATA"
	case q.Side != "BUY" && q.Side != "SELL" || q.Price < r.Low || q.Price > r.High || q.Price%r.Tick != 0 || q.Qty <= 0 || q.Qty > r.Max || q.Qty%r.Lot != 0:
		return "INVALID_ORDER"
	}
	bucket := s.rates[q.Account]
	if w := s.clock / r.Window; bucket.window != w {
		bucket = counter{window: w}
	}
	if bucket.count >= r.Limit {
		return "RATE_LIMIT"
	}
	bucket.count++
	s.rates[q.Account] = bucket
	if r.STP && s.stp.crosses(q) {
		return "SELF_TRADE"
	}
	available := *b
	if q.Side == "BUY" {
		hold, err := s.cost(q.Price, q.Qty)
		if err != nil || hold > b.Cash-b.HeldCash {
			return "INSUFFICIENT_CASH"
		}
		b.HeldCash += hold
	} else {
		if q.Qty > b.Shares-b.HeldShares {
			return "INSUFFICIENT_SHARES"
		}
		b.HeldShares += q.Qty
	}
	if s.gate != nil && !s.gate(q, available) {
		return "GATE_DENIED"
	}
	return "ROUTED"
}

// accept installs an authorized reservation and assigns a fresh broker ID.
// The caller holds the session lock or owns the private portfolio lane.
func (s *Session) accept(q Request, b Balance) int64 {
	s.storeBalance(q.Account, b)
	id := int64(len(s.orders)) + 1
	s.orders = append(s.orders, Order{q, id, q.Qty, "ROUTED"})
	if s.rules.STP {
		s.stp.add(q)
	}
	return id
}

// Submit handles standalone orders. The lock covers check and reservation.
func (s *Session) Submit(q Request) Decision {
	s.mu.Lock()
	defer s.mu.Unlock()
	d := Decision{RuleID: s.ruleID}
	if q.Key == "" {
		d.Status = "MISSING_KEY"
		return d
	}
	k := clientKey{q.Account, q.Key}
	if old, ok := s.receipts[k]; ok {
		if old.request == q {
			return old.result
		}
		d.Status = "CONFLICT"
		return d
	}
	b := s.balance(q.Account)
	d.Status = s.authorize(q, &b)
	if d.Status == "ROUTED" {
		d.Order = s.accept(q, b)
	}
	s.receipts[k] = receipt{q, d}
	return d
}
func (s *Session) live(id int64) *Order {
	if id < 1 || id > int64(len(s.orders)) || s.orders[id-1].Remaining == 0 {
		return nil
	}
	return &s.orders[id-1]
}

// released computes the balance after canceling only this order's remainder.
// This is also used to authorize amendments before a confirmed release.
func (s *Session) released(o *Order) (Balance, error) {
	b := s.balance(o.Account)
	if o.Side == "BUY" {
		release, err := s.cost(o.Price, o.Remaining)
		if err != nil || release > b.HeldCash {
			return Balance{}, errors.New("invalid cash release")
		}
		b.HeldCash -= release
	} else {
		if o.Remaining > b.HeldShares {
			return Balance{}, errors.New("invalid share release")
		}
		b.HeldShares -= o.Remaining
	}
	return b, nil
}

// Notice accepts a transport disconnect or authoritative exchange disposition.
// A local cancellation request alone must never release collateral.
func (s *Session) Notice(id int64, status string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	o := s.live(id)
	if o == nil {
		return errors.New("order not open")
	}
	switch status {
	case "DISCONNECTED":
		o.Status = "UNKNOWN_PENDING_RECONCILIATION"
		return nil
	case "CANCELED", "EXPIRED", "REJECTED":
		if status == "REJECTED" && o.Remaining != o.Qty {
			return errors.New("cannot reject partially filled order")
		}
	default:
		return errors.New("unknown notice")
	}
	b, err := s.released(o)
	if err != nil {
		return err
	}
	s.storeBalance(o.Account, b)
	o.Remaining = 0
	if s.rules.STP {
		s.stp.remove(o.Request)
	}
	o.Status = status
	return nil
}

// Book records every delivery. A duplicate returns false without posting again.
func (s *Session) Book(t Trade) (bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.arrivals = append(s.arrivals, t)
	k := tradeKey{t.Source, t.Date, t.ID}
	if old, ok := s.booked[k]; ok {
		if old != t {
			return false, errors.New("conflicting trade identity")
		}
		return false, nil
	}
	buy, sell := s.live(t.Buy), s.live(t.Sell)
	if t.Source != "exchange-sim" || t.Date != s.date || t.ID == "" || t.Market != s.rules.Market || t.Instrument != s.rules.Instrument || buy == nil || sell == nil || buy.Side != "BUY" || sell.Side != "SELL" || t.Price > buy.Price || t.Price < sell.Price || t.Price%s.rules.Tick != 0 || t.Qty <= 0 || t.Qty%s.rules.Lot != 0 || t.Qty > buy.Remaining || t.Qty > sell.Remaining {
		return false, errors.New("invalid execution")
	}
	paid, err := s.cost(t.Price, t.Qty)
	if err != nil {
		return false, err
	}
	release, err := s.cost(buy.Price, t.Qty)
	if err != nil {
		return false, err
	}
	// Closed system: opening aggregate bounds also bound every transfer.
	b := s.balance(buy.Account)
	b.HeldCash -= release
	b.Cash -= paid
	b.Shares += t.Qty
	s.storeBalance(buy.Account, b)
	a := s.balance(sell.Account)
	a.HeldShares -= t.Qty
	a.Shares -= t.Qty
	a.Cash += paid
	s.storeBalance(sell.Account, a)
	for _, o := range []*Order{buy, sell} {
		o.Remaining -= t.Qty
		if o.Remaining == 0 {
			if s.rules.STP {
				s.stp.remove(o.Request)
			}
			o.Status = "FILLED"
		} else if o.Status != "UNKNOWN_PENDING_RECONCILIATION" {
			o.Status = "PARTIAL"
		}
	}
	s.booked[k] = t
	return true, nil
}
func (s *Session) Snapshot() (map[string]Balance, []Order) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out map[string]Balance
	if s.shared == nil && s.balances != nil {
		// Each standalone balance already contains both cash and shares.
		out = maps.Clone(s.balances)
	} else {
		out = make(map[string]Balance, len(s.balances))
		for k := range s.balances {
			out[k] = s.balance(k)
		}
	}
	return out, append([]Order(nil), s.orders...)
}

// Reconcile reconstructs holds independently from the open quantities.
func (s *Session) Reconcile(end bool) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var cash, shares int64
	expected := map[string]Balance{}
	for _, o := range s.orders {
		if o.Remaining == 0 {
			continue
		}
		if end {
			return errors.New("open or unresolved order")
		}
		b := expected[o.Account]
		if o.Side == "BUY" {
			v, err := s.cost(o.Price, o.Remaining)
			if err != nil {
				return err
			}
			b.HeldCash += v
		} else {
			b.HeldShares += o.Remaining
		}
		expected[o.Account] = b
	}
	for id, b := range s.balances {
		e := expected[id]
		if b.HeldCash != e.HeldCash || b.HeldShares != e.HeldShares || b.HeldCash > b.Cash || b.HeldShares > b.Shares {
			return errors.New("reservation mismatch")
		}
		cash += b.Cash
		shares += b.Shares
	}
	if cash != s.initialCash || shares != s.initialShares {
		return errors.New("resource mismatch")
	}
	return nil
}

// Advance uses logical nanoseconds only. A stale clock cannot reset a window.
func (s *Session) Advance(ns int64) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if ns < s.clock {
		return errors.New("clock regression")
	}
	s.clock = ns
	return nil
}
