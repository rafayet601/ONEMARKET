// Package surveillance produces explainable review cases from private
// synthetic exchange evidence. It has no execution or enforcement interface.
package surveillance

import (
	"errors"
	"slices"

	"onemarket/go/oms"
)

type Rules struct {
	Window     int64 `json:"window_ns"`
	Large      int64 `json:"large_qty_units"`
	Levels     int   `json:"layer_levels"`
	MinCancels int   `json:"min_cancels"`
	Ratio      int64 `json:"cancel_ratio_bps"`
}
type Owner struct {
	Account     string `json:"account"`
	Participant string `json:"participant"`
}
type Reference struct {
	Seq  int64  `json:"source_seq"`
	ID   string `json:"event_id"`
	Time int64  `json:"time_ns"`
}
type Case struct {
	Pattern     string      `json:"pattern"`
	Participant string      `json:"participant"`
	RuleID      string      `json:"rule_set_id"`
	Journal     string      `json:"journal_hash"`
	Status      string      `json:"status"`
	Reason      string      `json:"reason"`
	Evidence    []Reference `json:"evidence"`
}
type lifetime struct {
	order         *oms.Order
	owner         *participant
	entry, cancel Reference
	filled        int64
	closed        bool
}
type execution struct {
	ref       Reference
	buy, sell *lifetime
}
type participant struct {
	orders  []*lifetime // entry sequence
	cancels []*lifetime // cancellation sequence, excluding NOT_OPEN
	trades  []execution
}

// Collect lifetimes only from exchange outcomes. Denied requests, retries
// and unsuccessful cancels must never inflate the numerator or denominator.
func collect(a oms.Evidence, owners []Owner) (map[string]*participant, error) {
	groups := map[string]*participant{}
	byAccount := map[string]*participant{}
	for _, o := range owners {
		_, ok := a.Batch.Accounts[o.Account]
		if !ok || o.Participant == "" || byAccount[o.Account] != nil {
			return nil, errors.New("invalid owner mapping")
		}
		if groups[o.Participant] == nil {
			groups[o.Participant] = &participant{}
		}
		byAccount[o.Account] = groups[o.Participant]
	}
	if len(byAccount) != len(a.Batch.Accounts) {
		return nil, errors.New("missing owner")
	}
	// Acceptances are required to have dense, increasing IDs. Keep a single
	// backing array so trades and cancellation lists can reference it safely.
	orders := make([]lifetime, len(a.Report.Orders))
	accepted := int64(0)
	lookup := func(id int64) *lifetime {
		if id <= 0 || id > accepted {
			return nil
		}
		return &orders[id-1]
	}
	trades := 0
	var last int64
	for i, e := range a.Events {
		if e.Seq != int64(i+1) || e.At < last || e.ID == "" {
			return nil, errors.New("invalid activity sequence")
		}
		last = e.At
		ref := Reference{e.Seq, e.ID, e.At}
		switch e.Kind {
		case "ACCEPTED":
			if e.Order != accepted+1 || e.Order > int64(len(a.Report.Orders)) {
				return nil, errors.New("unmatched acceptance")
			}
			o := &a.Report.Orders[e.Order-1]
			group := byAccount[o.Account]
			if group == nil || o.ID != e.Order {
				return nil, errors.New("unknown account or order")
			}
			accepted++
			life := &orders[o.ID-1]
			*life = lifetime{order: o, owner: group, entry: ref}
			group.orders = append(group.orders, life)
		case "TRADE":
			if trades >= len(a.Report.Trades) {
				return nil, errors.New("unmatched execution")
			}
			t := a.Report.Trades[trades]
			buy, sell := lookup(t.Buy), lookup(t.Sell)
			if e.TradeID != t.ID || buy == nil || sell == nil || buy.order.Side != "BUY" || sell.order.Side != "SELL" ||
				buy.cancel.Seq != 0 || sell.cancel.Seq != 0 || t.Qty <= 0 ||
				t.Qty > buy.order.Qty-buy.filled || t.Qty > sell.order.Qty-sell.filled {
				return nil, errors.New("execution evidence mismatch")
			}
			buy.filled += t.Qty
			sell.filled += t.Qty
			trade := execution{ref, buy, sell}
			b, s := buy.owner, sell.owner
			b.trades = append(b.trades, trade)
			if b != s {
				s.trades = append(s.trades, trade)
			}
			trades++
		case "CANCELED", "NOT_OPEN":
			o := lookup(e.Order)
			if o == nil || o.closed || (e.Kind == "NOT_OPEN") != (o.filled == o.order.Qty) {
				return nil, errors.New("cancellation evidence mismatch")
			}
			o.closed = true
			if e.Kind == "CANCELED" {
				o.cancel = ref
				o.owner.cancels = append(o.owner.cancels, o)
			}
		default:
			return nil, errors.New("unexpected activity")
		}
	}
	if trades != len(a.Report.Trades) || accepted != int64(len(a.Report.Orders)) {
		return nil, errors.New("incomplete activity")
	}
	for i := range orders {
		if !orders[i].closed {
			return nil, errors.New("missing cancellation")
		}
	}
	return groups, nil
}

func (o *lifetime) quick(window int64) bool {
	return o.cancel.Seq != 0 && o.filled == 0 && o.cancel.Time-o.entry.Time <= window
}

// Walk back from the last entry. At each eligible order the two pointers
// identify the first later fill owned on each side. Overwrite the match
// so the earliest qualifying entry wins, even when it cancels later.
func (g *participant) spoofing(r Rules) []Reference {
	if len(g.trades) == 0 || len(g.cancels) == 0 {
		return nil
	}
	var buy, sell, match *execution
	var anchor *lifetime
	next := len(g.trades)
	for i := len(g.orders) - 1; i >= 0; i-- {
		o := g.orders[i]
		if o.order.Qty < r.Large || !o.quick(r.Window) {
			continue
		}
		for next > 0 && g.trades[next-1].ref.Seq > o.entry.Seq {
			next--
			t := &g.trades[next]
			if t.buy.owner == g {
				buy = t
			}
			if t.sell.owner == g {
				sell = t
			}
		}
		opposite := buy
		if o.order.Side == "BUY" {
			opposite = sell
		}
		if opposite != nil && opposite.ref.Seq < o.cancel.Seq {
			anchor, match = o, opposite
		}
	}
	if match == nil {
		return nil
	}
	other := match.buy
	if anchor.order.Side == "BUY" {
		other = match.sell
	}
	return []Reference{anchor.entry, other.entry, match.ref, anchor.cancel}
}

// Merge entry and cancellation sequences. A price remains active until the
// last qualifying order at that price leaves, regardless of cancel order.
func (g *participant) layering(r Rules) []Reference {
	if len(g.cancels) < r.Levels {
		return nil
	}
	active := map[string]map[int64]int{}
	next := 0
	for i, anchor := range g.orders {
		if !anchor.quick(r.Window) {
			continue
		}
		for next < len(g.cancels) && g.cancels[next].cancel.Seq < anchor.entry.Seq {
			old := g.cancels[next]
			next++
			if old.quick(r.Window) {
				levels := active[old.order.Side]
				levels[old.order.Price]--
				if levels[old.order.Price] == 0 {
					delete(levels, old.order.Price)
				}
			}
		}
		side := anchor.order.Side
		levels := active[side]
		if levels == nil {
			levels = make(map[int64]int)
			active[side] = levels
		}
		levels[anchor.order.Price]++
		if len(levels) < r.Levels {
			continue
		}
		// Materialize once, in original entry order. For duplicate levels
		// select only the oldest order still present at this exact anchor.
		refs := make([]Reference, 0, 2*r.Levels)
		for _, o := range g.orders[:i+1] {
			if o.order.Side == side && o.quick(r.Window) && o.cancel.Seq > anchor.entry.Seq && levels[o.order.Price] > 0 {
				refs = append(refs, o.entry, o.cancel)
				delete(levels, o.order.Price)
			}
		}
		return refs
	}
	return nil
}

// Review emits the first qualifying example of each pattern per participant.
// All references are exchange source sequences in the pinned session.
func Review(a oms.Evidence, owners []Owner, r Rules, ruleID string) ([]Case, error) {
	if r.Window <= 0 || r.Large <= 0 || r.Levels < 2 || r.MinCancels < 1 || r.Ratio < 1 || r.Ratio > 10000 || ruleID == "" {
		return nil, errors.New("invalid surveillance rules")
	}
	groups, err := collect(a, owners)
	if err != nil {
		return nil, err
	}
	names := make([]string, 0, len(groups))
	for name := range groups {
		names = append(names, name)
	}
	slices.Sort(names)
	cases := []Case{}
	for _, name := range names {
		g := groups[name]
		add := func(pattern, reason string, refs []Reference) {
			slices.SortFunc(refs, func(x, y Reference) int { return int(x.Seq - y.Seq) })
			cases = append(cases, Case{pattern, name, ruleID, a.Report.JournalHash, "REVIEW", reason, refs})
		}
		for _, t := range g.trades {
			if t.buy.owner == t.sell.owner {
				add("WASH", "Both sides of a fill map to one synthetic participant.", []Reference{t.buy.entry, t.sell.entry, t.ref})
				break
			}
		}
		if refs := g.spoofing(r); refs != nil {
			add("SPOOFING", "Large unfilled order canceled shortly after an opposite-side fill.", refs)
		}
		if refs := g.layering(r); refs != nil {
			add("LAYERING", "Overlapping unfilled orders at distinct prices on one side were quickly canceled.", refs)
		}
		count := len(g.cancels)
		if count >= r.MinCancels && int64(count)*10000 >= int64(len(g.orders))*r.Ratio {
			canceled := make([]Reference, 0, 2*count)
			for _, o := range g.cancels {
				canceled = append(canceled, o.entry, o.cancel)
			}
			add("EXCESS_CANCEL", "Cancellation count and share of accepted orders reached the configured limits.", canceled)
		}
	}
	return cases, nil
}
