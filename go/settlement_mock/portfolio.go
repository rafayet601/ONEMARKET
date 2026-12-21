package settlement

import (
	"errors"
	"fmt"
	"math"
	"path/filepath"
	"slices"
	"strings"

	"onemarket/go/common/envelope"
	fp "onemarket/go/common/fixedpoint"
	"onemarket/go/internal/reference"
	"onemarket/go/oms"
)

type portfolioScenario struct {
	Label      string    `json:"label"`
	AsOf       string    `json:"as_of"`
	Head       string    `json:"head"`
	Settlement string    `json:"settlement_rule_set_id"`
	Receipts   []Receipt `json:"receipts"`
}

type holding struct {
	Instrument int64 `json:"instrument_id"`
	Projected  int64 `json:"trade_qty_units"`
	Settled    int64 `json:"settled_qty_units"`
}

type portfolioPosition struct {
	Account   string    `json:"account"`
	Projected int64     `json:"trade_cash_minor"`
	Settled   int64     `json:"settled_cash_minor"`
	Holdings  []holding `json:"holdings"`
}

type portfolioLedger struct {
	Obligations []Obligation        `json:"obligations"`
	Positions   []portfolioPosition `json:"positions"`
	Exceptions  []Exception         `json:"exceptions"`
	Settled     int                 `json:"settled"`
	Pending     int                 `json:"pending"`
	Reconciled  bool                `json:"reconciled"`
}

type portfolioState struct {
	Schema     string          `json:"schema"`
	Label      string          `json:"label"`
	Date       string          `json:"business_date"`
	AsOf       string          `json:"as_of"`
	Head       string          `json:"head"`
	Settlement string          `json:"settlement_rule_set_id"`
	Scenario   string          `json:"scenario_hash"`
	Ledger     portfolioLedger `json:"ledger"`
}

type portfolioResult struct {
	Hash  string         `json:"state_hash"`
	State portfolioState `json:"state"`
}

// RunPortfolio accepts only a verified closed archive. It never trusts a
// caller-supplied projection, writes the archive or changes a broker balance.
func RunPortfolio(root, opening, archive, head, scenario string) ([]byte, error) {
	var c portfolioScenario
	id, err := reference.Read(scenario, &c)
	if err != nil {
		return nil, err
	}
	if c.Label != reference.Label || c.Head != head || c.Receipts == nil {
		return nil, errors.New("unbound portfolio scenario")
	}
	source, err := settlementSource(root, opening, archive, head)
	if err != nil {
		return nil, err
	}
	state, err := source.project(c, id)
	if err != nil {
		return nil, err
	}
	raw, err := reference.Canonical(state)
	if err != nil {
		return nil, err
	}
	return reference.Canonical(portfolioResult{reference.Hash(raw), state})
}

// The one-shot and recoverable projections must use identical source, rule
// and reconciliation checks. A receipt cannot select a different rule pack.
type portfolioSource struct {
	cfg         oms.PortfolioConfig
	head        string
	closed      []oms.AccountState
	pin         string
	markets     map[int64]portfolioMarket
	projected   accounts
	obligations []Obligation
	tradeIndex  map[string]int
}

func settlementSource(root, opening, archive, head string) (portfolioSource, error) {
	v, err := oms.VerifyPortfolio(root, opening, archive, head)
	if err != nil {
		return portfolioSource{}, err
	}
	var pack reference.Pack[Rules]
	pin, err := reference.Read(filepath.Join(root, "config/rules/syn-gross.r1.json"), &pack)
	if err != nil {
		return portfolioSource{}, err
	}
	if pack.Schema != "onemarket.rule_pack.v1" || pack.Label != reference.Label ||
		pack.Name != "syn-gross" || pack.Revision != 1 || pack.Scope != "settlement" || len(pack.Blocked) != 0 ||
		len(pack.Requires) != 1 || envelope.CheckDate(pack.Effective) != nil || pack.Effective > v.Config.Date {
		return portfolioSource{}, errors.New("invalid portfolio settlement pack")
	}
	for _, r := range v.Rules {
		if r.Market != pack.Requires[0] || r.Currency != "BDT" {
			return portfolioSource{}, errors.New("incompatible portfolio market")
		}
	}
	s := portfolioSource{pin: "sha256:" + pin}
	if err := s.prepare(v, pack.Rules); err != nil {
		return portfolioSource{}, err
	}
	return s, nil
}

func (s portfolioSource) project(c portfolioScenario, id string) (portfolioState, error) {
	if c.Settlement != s.pin {
		return portfolioState{}, errors.New("invalid portfolio settlement pack")
	}
	state := portfolioState{Schema: "onemarket.sim.portfolio.settlement.v1", Label: reference.Label,
		Date: s.cfg.Date, AsOf: c.AsOf, Head: s.head, Settlement: c.Settlement, Scenario: id}
	if err := state.Ledger.settle(s, c); err != nil {
		return portfolioState{}, err
	}
	return state, nil
}

// Each transfer uses both participants' current shared cash balances and
// only the security being moved. Commit the paired result after both checks.
type accounts map[string]*oms.AccountState

func openingBalances(c oms.PortfolioConfig) accounts {
	out := accounts{}
	for _, a := range c.Accounts {
		out[a.ID] = &oms.AccountState{Account: a.ID, Cash: a.Cash, Shares: slices.Clone(a.Shares)}
	}
	return out
}

func (a accounts) apply(o Obligation, index int, pair balances, post func(balances) error) error {
	clear(pair)
	for _, id := range []string{o.Buyer, o.Seller} {
		b := a[id]
		if b == nil || index >= len(b.Shares) {
			return errors.New("unknown portfolio position")
		}
		pair[id] = oms.Balance{Cash: b.Cash, Shares: b.Shares[index]}
	}
	if err := post(pair); err != nil {
		return err
	}
	for _, id := range []string{o.Buyer, o.Seller} {
		a[id].Cash, a[id].Shares[index] = pair[id].Cash, pair[id].Shares
	}
	return nil
}

type portfolioMarket struct {
	index  int
	due    string
	action bool
	tick   fp.TickValue
}

type portfolioOrderID struct{ instrument, id int64 }
type counterparties struct{ buyer, seller string }

// Exchange IDs are command numbers local to each instrument. Fills are
// recorded in command order, separately from the decisions in each wave.
type portfolioOrders struct {
	commands map[int64]int64
	open     map[portfolioOrderID]oms.Instruction
}

func (p portfolioOrders) reduce(k portfolioOrderID, q oms.Instruction, qty int64) {
	q.Qty -= qty
	if q.Qty == 0 {
		delete(p.open, k)
	} else {
		p.open[k] = q
	}
}

// Resolve executions before a later amendment or cancel retires their
// order. An amendment buys or sells the requested *new remainder*.
func (p portfolioOrders) resolve(rec oms.WaveRecord, markets map[int64]portfolioMarket, rules []oms.Rules) ([]counterparties, error) {
	if len(rec.Decisions) != len(rec.Wave.Requests) {
		return nil, errors.New("missing order evidence")
	}
	parties := make([]counterparties, 0, len(rec.Trades))
	for i, d := range rec.Decisions {
		if d.Retry {
			continue
		}
		q := rec.Wave.Requests[i]
		id := q.Instrument
		switch d.Status {
		case "CANCELED":
			k := portfolioOrderID{id, q.Target}
			old, ok := p.open[k]
			if !ok || old.Account != q.Account || q.Action != "CANCEL" || d.Order != q.Target ||
				q.Replaces != 0 || q.Automated || q.Price != 0 || q.Qty != 0 {
				return nil, errors.New("invalid portfolio cancellation")
			}
			delete(p.open, k)
			p.commands[id]++
			continue
		case "REPLACED":
			k := portfolioOrderID{id, q.Replaces}
			old, ok := p.open[k]
			if !ok || old.Account != q.Account || old.Action != q.Action || q.Automated {
				return nil, errors.New("invalid portfolio replacement")
			}
			delete(p.open, k)
			p.commands[id]++ // confirmed cancellation before the fresh placement
		case "ROUTED":
			if q.Replaces != 0 {
				return nil, errors.New("missing portfolio replacement evidence")
			}
		default:
			if d.Order != 0 {
				return nil, errors.New("unrecognized portfolio order decision")
			}
			continue
		}
		m, ok := markets[id]
		p.commands[id]++
		if !ok || d.Order != p.commands[id] || q.Target != 0 || (q.Action != "BUY" && q.Action != "SELL") {
			return nil, errors.New("invalid portfolio order")
		}
		r := rules[m.index]
		if q.Price < r.Low || q.Price > r.High || q.Price%r.Tick != 0 ||
			q.Qty <= 0 || q.Qty > r.Max || q.Qty%r.Lot != 0 {
			return nil, errors.New("invalid portfolio order terms")
		}
		p.open[portfolioOrderID{id, d.Order}] = q
		for ordinal := 1; len(parties) < len(rec.Trades); ordinal++ {
			t := rec.Trades[len(parties)]
			// The incoming order always has the newer exchange ID. A later
			// command may fill this same order as a resting participant.
			if t.Instrument != id || max(t.Buy, t.Sell) != d.Order {
				break
			}
			bk, sk := portfolioOrderID{id, t.Buy}, portfolioOrderID{id, t.Sell}
			b, s := p.open[bk], p.open[sk]
			resting := b.Price
			if t.Buy == d.Order {
				resting = s.Price
			}
			if t.ID != fmt.Sprintf("C-%d-%d-%d", id, d.Order, ordinal) ||
				b.Action != "BUY" || s.Action != "SELL" || b.Account == s.Account ||
				t.Price != resting || t.Price > b.Price || t.Price < s.Price || t.Qty != min(b.Qty, s.Qty) {
				return nil, errors.New("invalid portfolio execution")
			}
			p.reduce(bk, b, t.Qty)
			p.reduce(sk, s, t.Qty)
			parties = append(parties, counterparties{b.Account, s.Account})
		}
	}
	if len(parties) != len(rec.Trades) || len(p.open) != rec.Live {
		return nil, errors.New("unmatched execution or live order count")
	}
	return parties, nil
}

// prepare reconstructs the immutable execution side once per verified
// portfolio. Neither a receipt nor a retry can change this evidence.
func (s *portfolioSource) prepare(v oms.VerifiedPortfolio, rules Rules) error {
	cfg := v.Config
	if len(v.Records) == 0 || len(cfg.Instruments) != len(v.Rules) {
		return errors.New("invalid portfolio evidence")
	}
	last := v.Records[len(v.Records)-1]
	if !last.Wave.Close || last.Live != 0 || len(last.Accounts) != len(cfg.Accounts) {
		return errors.New("unclosed portfolio")
	}
	markets := map[int64]portfolioMarket{}
	for i, r := range v.Rules {
		due, action, err := rules.Schedule(r.Instrument, cfg.Date)
		if err != nil {
			return err
		}
		if r.Instrument != cfg.Instruments[i] || r.Tick <= 0 || r.Lot <= 0 {
			return errors.New("unaligned portfolio rules")
		}
		cur, err := fp.NewCurrency(r.Currency)
		if err != nil {
			return err
		}
		tick, err := fp.NewTickValue(r.Minor, cur)
		if err != nil {
			return err
		}
		markets[r.Instrument] = portfolioMarket{i, due, action, tick}
	}
	projected := openingBalances(cfg)
	obligations := []Obligation{}
	orders := portfolioOrders{map[int64]int64{}, map[portfolioOrderID]oms.Instruction{}}
	tradeIndex := map[string]int{}
	pair := balances{}
	for _, rec := range v.Records {
		parties, err := orders.resolve(rec, markets, v.Rules)
		if err != nil {
			return err
		}
		for i, t := range rec.Trades {
			m, ok := markets[t.Instrument]
			if _, seen := tradeIndex[t.ID]; !ok || seen || t.ID == "" {
				return errors.New("unmatched or repeated portfolio trade")
			}
			tradeIndex[t.ID] = len(obligations)
			r := v.Rules[m.index]
			total, err := fp.Notional(fp.NewPriceTicks(t.Price), fp.NewQtyUnits(t.Qty), m.tick)
			if err != nil {
				return err
			}
			cash, err := total.Narrow()
			if err != nil {
				return err
			}
			o := Obligation{ID: fmt.Sprintf("%s/exchange-sim/%s/%s", v.Head, cfg.Date, t.ID),
				Trade: Trade{t.ID, "exchange-sim", cfg.Date, t.Instrument, t.Buy, t.Sell, t.Price, t.Qty},
				Buyer: parties[i].buyer, Seller: parties[i].seller, Due: m.due, Currency: r.Currency, Cash: cash.Minor()}
			if err = projected.apply(o, m.index, pair, func(pair balances) error { return pair.post(o) }); err != nil {
				return err
			}
			obligations = append(obligations, o)
		}
	}

	// Sort only the settlement work, leaving the execution projection intact.
	slices.SortStableFunc(obligations, func(a, b Obligation) int { return strings.Compare(a.Due, b.Due) })
	for i := range obligations {
		tradeIndex[obligations[i].Trade.ID] = i
	}
	s.tradeIndex = tradeIndex
	// Keep only the close, not every request, event and account snapshot.
	s.cfg, s.head, s.closed = cfg, v.Head, last.Accounts
	s.markets, s.projected, s.obligations = markets, projected, obligations
	return nil
}

// A leg references the input only for the duration of this projection.
// Treat any unknown trade or contradictory repeat as a failed projection.
type receiptPair struct{ cash, stock *Receipt }

func (s portfolioSource) indexLegs(c portfolioScenario) ([]receiptPair, error) {
	pairs := make([]receiptPair, len(s.obligations))
	for i := range c.Receipts {
		r := &c.Receipts[i]
		index, ok := s.tradeIndex[r.TradeID]
		if !ok || !r.valid(s.obligations[index].Due, c.AsOf) {
			return nil, errors.New("invalid or unmatched portfolio response")
		}
		next := &pairs[index].cash
		if r.Leg == "SECURITIES" {
			next = &pairs[index].stock
		}
		if *next != nil && **next != *r {
			return nil, errors.New("conflicting leg confirmation")
		}
		*next = r
	}
	return pairs, nil
}

func (l *portfolioLedger) settle(s portfolioSource, c portfolioScenario) error {
	cfg := s.cfg
	if s.obligations == nil || s.head != c.Head || envelope.CheckDate(c.AsOf) != nil || c.AsOf < cfg.Date {
		return errors.New("invalid portfolio evidence or as-of date")
	}
	// A previous projection may still be owed to a retrying caller.
	// Never share mutable leg status or balances between revisions.
	*l = portfolioLedger{Obligations: slices.Clone(s.obligations)}
	settled := openingBalances(cfg)
	pairs, err := s.indexLegs(c)
	if err != nil {
		return err
	}
	pair := balances{}
	counts := Ledger{Exceptions: []Exception{}}
	for i := range l.Obligations {
		o := &l.Obligations[i]
		m := s.markets[o.Trade.Instrument]
		var cash, stock Receipt
		if pairs[i].cash != nil {
			cash = *pairs[i].cash
		}
		if pairs[i].stock != nil {
			stock = *pairs[i].stock
		}
		err = settled.apply(*o, m.index, pair, func(pair balances) error {
			return counts.applyLegs(o, cash, stock, m.action, c.AsOf, pair)
		})
		if err != nil {
			return err
		}
	}
	if counts.Pending+counts.Settled+len(counts.Exceptions) != len(l.Obligations) {
		return errors.New("unmatched portfolio response or disposition")
	}
	l.Settled, l.Pending, l.Exceptions = counts.Settled, counts.Pending, counts.Exceptions
	return l.reconcile(cfg, s.closed, s.projected, settled)
}

func (l *portfolioLedger) reconcile(cfg oms.PortfolioConfig, closed []oms.AccountState, projected, settled accounts) error {
	// Independently derive the unposted changes from the final dispositions.
	// Retain due-date order within each instrument without copying obligations.
	outstanding := make(map[int64]balances, len(cfg.Instruments))
	for _, id := range cfg.Instruments {
		outstanding[id] = balances{}
	}
	for _, o := range l.Obligations {
		moves, ok := outstanding[o.Trade.Instrument]
		if !ok {
			return errors.New("unknown settlement instrument")
		}
		if o.Status == "SETTLED" {
			continue
		}
		if o.Status != "EXCEPTION" && o.Status != "PENDING" {
			return errors.New("missing settlement disposition")
		}
		if err := moves.recordMovement(o); err != nil {
			return err
		}
	}
	for i, a := range cfg.Accounts {
		p, s, actual := projected[a.ID], settled[a.ID], closed[i]
		if actual.Account != a.ID || actual.Cash != p.Cash || actual.Held != 0 || !slices.Equal(actual.Shares, p.Shares) ||
			len(actual.Reserved) != len(cfg.Instruments) || len(p.Shares) != len(cfg.Instruments) {
			return errors.New("portfolio projection mismatch")
		}
		pos := portfolioPosition{Account: a.ID, Projected: p.Cash, Settled: s.Cash}
		var cash int64
		for j, id := range cfg.Instruments {
			move := outstanding[id][a.ID]
			if actual.Reserved[j] != 0 || p.Shares[j]-s.Shares[j] != move.Shares {
				return errors.New("outstanding shares mismatch")
			}
			if (move.Cash > 0 && cash > math.MaxInt64-move.Cash) ||
				(move.Cash < 0 && cash < math.MinInt64-move.Cash) {
				return errors.New("outstanding cash overflow")
			}
			cash += move.Cash
			pos.Holdings = append(pos.Holdings, holding{id, p.Shares[j], s.Shares[j]})
		}
		if p.Cash-s.Cash != cash {
			return errors.New("outstanding cash mismatch")
		}
		l.Positions = append(l.Positions, pos)
	}
	l.Reconciled = true
	return nil
}
