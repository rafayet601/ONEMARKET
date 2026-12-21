// Package settlement implements paired, gross SYNTHETIC_REFERENCE settlement.
// A simulation never writes to an OMS, bank or ownership system.
package settlement

import (
	"errors"
	"fmt"
	"math"
	"slices"

	"onemarket/go/common/envelope"
	fp "onemarket/go/common/fixedpoint"
	"onemarket/go/oms"
)

type Instrument struct {
	ID      int64    `json:"instrument_id"`
	Days    int      `json:"business_days"`
	Actions []string `json:"corporate_action_dates"`
}
type Rules struct {
	Calendar    []string     `json:"business_dates"`
	Instruments []Instrument `json:"instruments"`
	Netting     bool         `json:"scrip_netting_enabled"`
}

func (r Rules) Schedule(id int64, date string) (string, bool, error) {
	if r.Netting {
		return "", false, errors.New("scrip netting disabled (U-007)")
	}
	for i, d := range r.Calendar {
		if envelope.CheckDate(d) != nil || i > 0 && r.Calendar[i-1] >= d {
			return "", false, errors.New("invalid business calendar")
		}
	}
	start, ok := slices.BinarySearch(r.Calendar, date)
	if !ok {
		return "", false, errors.New("missing trade date")
	}
	seen := map[int64]bool{}
	var inst Instrument
	for _, v := range r.Instruments {
		if v.ID <= 0 || seen[v.ID] || (v.Days != 2 && v.Days != 3) {
			return "", false, errors.New("unknown instrument rule or gated cycle (U-006)")
		}
		seen[v.ID] = true
		for _, d := range v.Actions {
			if envelope.CheckDate(d) != nil {
				return "", false, errors.New("invalid corporate action date")
			}
		}
		if v.ID == id {
			inst = v
		}
	}
	if !seen[id] || inst.Days >= len(r.Calendar)-start {
		return "", false, errors.New("missing instrument or insufficient calendar")
	}
	due := businessDay(r.Calendar, start, inst.Days)
	for _, d := range inst.Actions {
		if date < d && d <= due {
			return due, true, nil
		}
	}
	return due, false, nil
}

// The schedule gate validates both the cycle and the calendar bounds.
func businessDay(calendar []string, start, days int) string { return calendar[start+days] }

// A fixture receipt records readiness of just one leg. Neither stub
// transfers assets independently. All quantities and amounts are exact.
type Receipt struct {
	TradeID string `json:"trade_id"`
	Leg     string `json:"leg"`
	Date    string `json:"date"`
	Cash    int64  `json:"cash_minor"`
	Shares  int64  `json:"qty_units"`
	Result  string `json:"result"`
}
type Trade struct {
	ID         string `json:"trade_id"`
	Source     string `json:"source"`
	Date       string `json:"business_date"`
	Instrument int64  `json:"instrument_id"`
	Buy        int64  `json:"buy_order_id"`
	Sell       int64  `json:"sell_order_id"`
	Price      int64  `json:"price_ticks"`
	Qty        int64  `json:"qty_units"`
}
type Obligation struct {
	ID       string `json:"obligation_id"`
	Trade    Trade  `json:"trade"`
	Buyer    string `json:"buyer"`
	Seller   string `json:"seller"`
	Due      string `json:"due_date"`
	Currency string `json:"currency"`
	Cash     int64  `json:"cash_minor"`
	CashLeg  string `json:"bank_stub"`
	StockLeg string `json:"depository_stub"`
	Status   string `json:"status"`
}
type Exception struct {
	ID     string `json:"obligation_id"`
	Reason string `json:"reason"`
	Owner  string `json:"owner"`
}
type Position struct {
	Account         string `json:"account"`
	ProjectedCash   int64  `json:"trade_cash_minor"`
	ProjectedShares int64  `json:"trade_qty_units"`
	SettledCash     int64  `json:"settled_cash_minor"`
	SettledShares   int64  `json:"settled_qty_units"`
}
type Ledger struct {
	Obligations []Obligation `json:"obligations"`
	Positions   []Position   `json:"positions"`
	Exceptions  []Exception  `json:"exceptions"`
	Settled     int          `json:"settled"`
	Pending     int          `json:"pending"`
	Reconciled  bool         `json:"reconciled"`
}

type balances map[string]oms.Balance

func (b balances) post(o Obligation) error {
	buy, sell := b[o.Buyer], b[o.Seller]
	if buy.Cash < o.Cash || sell.Shares < o.Trade.Qty {
		return errors.New("insufficient resources")
	}
	if o.Buyer == o.Seller {
		return nil
	}
	if sell.Cash > math.MaxInt64-o.Cash || buy.Shares > math.MaxInt64-o.Trade.Qty {
		return errors.New("position overflow")
	}
	buy.Cash -= o.Cash
	sell.Cash += o.Cash
	buy.Shares += o.Trade.Qty
	sell.Shares -= o.Trade.Qty
	b[o.Buyer], b[o.Seller] = buy, sell
	return nil
}

type legKey struct{ trade, leg string }

func (r Receipt) valid(due, asOf string) bool {
	return r.Date == due && r.Date <= asOf && (r.Result == "READY" || r.Result == "FAILED") &&
		(r.Leg == "CASH" && r.Cash > 0 && r.Shares == 0 || r.Leg == "SECURITIES" && r.Shares > 0 && r.Cash == 0)
}

func confirmations(rows []Receipt, due, asOf string) (map[legKey]Receipt, error) {
	m := make(map[legKey]Receipt)
	for _, r := range rows {
		k := legKey{r.TradeID, r.Leg}
		if old, ok := m[k]; ok && old != r {
			return nil, errors.New("conflicting leg confirmation")
		}
		if !r.valid(due, asOf) {
			return nil, errors.New("invalid synthetic response")
		}
		m[k] = r
	}
	return m, nil
}

func (l *Ledger) disposition(o *Obligation, responses map[legKey]Receipt, action bool, asOf string, settled balances) error {
	cashKey, stockKey := legKey{o.Trade.ID, "CASH"}, legKey{o.Trade.ID, "SECURITIES"}
	c, s := responses[cashKey], responses[stockKey]
	delete(responses, cashKey)
	delete(responses, stockKey)
	return l.applyLegs(o, c, s, action, asOf, settled)
}

// Both input paths validate the leg type before this point. Only the zero
// value represents a missing confirmation.
func (l *Ledger) applyLegs(o *Obligation, c, s Receipt, action bool, asOf string, settled balances) error {
	bank, depository := c.Leg != "", s.Leg != ""
	if bank && c.Cash != o.Cash || depository && s.Shares != o.Trade.Qty {
		return errors.New("leg amount mismatch")
	}
	o.CashLeg, o.StockLeg = "MISSING", "MISSING"
	if bank {
		o.CashLeg = c.Result
	}
	if depository {
		o.StockLeg = s.Result
	}
	reason := ""
	switch {
	case action:
		reason = "CORPORATE_ACTION_REVIEW"
	case asOf < o.Due:
		o.Status = "PENDING"
		l.Pending++
		return nil
	case c.Result == "FAILED" || s.Result == "FAILED":
		reason = "LEG_FAILED"
	case !bank || !depository:
		reason = "MISSING_CONFIRMATION"
	default:
		if err := settled.post(*o); err != nil {
			return err
		}
		o.Status = "SETTLED"
		l.Settled++
		return nil
	}
	o.Status = "EXCEPTION"
	l.Exceptions = append(l.Exceptions, Exception{o.ID, reason, "SYNTHETIC_OPERATIONS"})
	return nil
}

// Calculate takes completed OMS evidence only. Every error discards the
// candidate ledger, including any entries processed before a late discrepancy.
func Calculate(a oms.Evidence, rules Rules, asOf string, receipts []Receipt) (Ledger, error) {
	var l Ledger
	if err := l.build(a, rules, asOf, receipts); err != nil {
		return Ledger{}, err
	}
	return l, nil
}

func (l *Ledger) build(a oms.Evidence, rules Rules, asOf string, receipts []Receipt) error {
	b, r := a.Batch, a.Report
	m := b.Rules
	if _, err := oms.New(b.Date, m, b.Accounts); err != nil {
		return err
	}
	if envelope.CheckDate(asOf) != nil || asOf < b.Date {
		return errors.New("invalid as-of date")
	}
	due, action, err := rules.Schedule(m.Instrument, b.Date)
	if err != nil {
		return err
	}
	responses, err := confirmations(receipts, due, asOf)
	if err != nil {
		return err
	}
	currency, err := fp.NewCurrency(m.Currency)
	if err != nil {
		return err
	}
	tick, err := fp.NewTickValue(m.Minor, currency)
	if err != nil {
		return err
	}
	l.Obligations = []Obligation{}
	l.Exceptions = []Exception{}
	l.Positions = []Position{}
	projected, settled := balances{}, balances{}
	var accounts []string
	for id, v := range b.Accounts {
		projected[id], settled[id] = v, v
		accounts = append(accounts, id)
	}
	slices.Sort(accounts)
	orders := map[int64]oms.Order{}
	remaining := map[int64]int64{}
	for i, o := range r.Orders {
		_, ok := b.Accounts[o.Account]
		if !ok || o.ID != int64(i+1) || o.Instrument != m.Instrument || o.Remaining != 0 ||
			o.Qty <= 0 || o.Qty > m.Max || o.Qty%m.Lot != 0 || o.Price < m.Low || o.Price > m.High || o.Price%m.Tick != 0 ||
			(o.Side != "BUY" && o.Side != "SELL") {
			return errors.New("invalid broker order")
		}
		orders[o.ID], remaining[o.ID] = o, o.Qty
	}
	seen := map[string]oms.Trade{}
	for _, t := range r.Trades {
		if prior, ok := seen[t.ID]; ok {
			if prior != t {
				return errors.New("conflicting execution")
			}
			continue
		}
		buyer, seller := orders[t.Buy], orders[t.Sell]
		if len(r.JournalHash) != 64 || t.Source != "exchange-sim" || t.ID == "" || t.Date != b.Date || t.Market != m.Market ||
			t.Instrument != m.Instrument || buyer.Side != "BUY" || seller.Side != "SELL" || t.Price > buyer.Price ||
			t.Price < seller.Price || t.Price%m.Tick != 0 || t.Qty <= 0 || t.Qty%m.Lot != 0 ||
			t.Qty > remaining[t.Buy] || t.Qty > remaining[t.Sell] || m.STP && buyer.Account == seller.Account {
			return errors.New("unmatched or invalid execution")
		}
		seen[t.ID] = t
		remaining[t.Buy] -= t.Qty
		remaining[t.Sell] -= t.Qty
		total, err := fp.Notional(fp.NewPriceTicks(t.Price), fp.NewQtyUnits(t.Qty), tick)
		if err != nil {
			return err
		}
		money, err := total.Narrow()
		if err != nil {
			return err
		}
		o := Obligation{
			ID:    fmt.Sprintf("%s/%s/%s/%s", r.JournalHash, t.Source, t.Date, t.ID),
			Trade: Trade{t.ID, t.Source, t.Date, t.Instrument, t.Buy, t.Sell, t.Price, t.Qty},
			Buyer: buyer.Account, Seller: seller.Account, Due: due, Currency: m.Currency, Cash: money.Minor(),
		}
		if err = projected.post(o); err != nil {
			return err
		}
		if err = l.disposition(&o, responses, action, asOf, settled); err != nil {
			return err
		}
		l.Obligations = append(l.Obligations, o)
	}
	for _, o := range r.Orders {
		if !(remaining[o.ID] == 0 && o.Status == "FILLED" || remaining[o.ID] > 0 && o.Status == "CANCELED") {
			return errors.New("order disposition mismatch")
		}
	}
	if len(responses) != 0 || len(accounts) != len(r.Balances) || len(seen) != l.Pending+l.Settled+len(l.Exceptions) {
		return errors.New("unmatched receipt, account or disposition")
	}
	var unresolved []Obligation
	for _, o := range l.Obligations {
		if o.Status != "SETTLED" {
			unresolved = append(unresolved, o)
		}
	}
	outstanding, err := changes(unresolved)
	if err != nil {
		return err
	}
	for _, id := range accounts {
		p, s := projected[id], settled[id]
		if p.Cash-s.Cash != outstanding[id].Cash || p.Shares-s.Shares != outstanding[id].Shares {
			return errors.New("outstanding settlement mismatch")
		}
		if actual, ok := r.Balances[id]; !ok || actual != p {
			return errors.New("portfolio reconciliation mismatch")
		}
		l.Positions = append(l.Positions, Position{id, p.Cash, p.Shares, s.Cash, s.Shares})
	}
	l.Reconciled = true
	return nil
}

// changes is a second, signed view for reconciliation. It never replaces
// gross instructions. One batch has a single instrument, currency and due day.
func changes(rows []Obligation) (map[string]oms.Balance, error) {
	totals := balances{}
	for _, o := range rows {
		if err := totals.recordMovement(o); err != nil {
			return nil, err
		}
	}
	return totals, nil
}

func (totals balances) recordMovement(o Obligation) error {
	plus := func(a, b int64) (int64, error) {
		if (b > 0 && a > math.MaxInt64-b) || (b < 0 && a < math.MinInt64-b) {
			return 0, errors.New("net movement overflow")
		}
		return a + b, nil
	}
	move := func(account string, cash, shares int64) error {
		v := totals[account]
		var err error
		if v.Cash, err = plus(v.Cash, cash); err != nil {
			return err
		}
		if v.Shares, err = plus(v.Shares, shares); err != nil {
			return err
		}
		totals[account] = v
		return nil
	}
	if err := move(o.Buyer, -o.Cash, o.Trade.Qty); err != nil {
		return err
	}
	return move(o.Seller, o.Cash, -o.Trade.Qty)
}
