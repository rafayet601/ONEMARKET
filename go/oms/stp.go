package oms

import "container/heap"

// One index per instrument, protected by Session.mu. Only validated requests
// reach the index. Disconnected orders remain live until an authoritative close.
type stpIndex map[stpKey]stpPrices

type stpKey struct {
	account string
	bids    bool
}

// Keep one distinct price inline. Promote to a heap when a second price
// arrives, then keep that heap until the side empties to avoid churn.
type stpPrices struct {
	price  int64
	orders int
	many   *stpSide
}

func (x stpIndex) crosses(q Request) bool {
	opposite, ok := x[stpKey{q.Account, q.Side == "SELL"}]
	if !ok {
		return false
	}
	best := opposite.price
	if opposite.many != nil {
		best = opposite.many.levels[0].price
	}
	if q.Side == "BUY" {
		return q.Price >= best
	}
	return q.Price <= best
}

func (x stpIndex) add(q Request) {
	key := stpKey{q.Account, q.Side == "BUY"}
	prices := x[key]
	if prices.many == nil {
		if prices.orders == 0 || prices.price == q.Price {
			x[key] = stpPrices{price: q.Price, orders: prices.orders + 1}
			return
		}
		prices.many = &stpSide{bids: key.bids, byPrice: make(map[int64]*stpLevel)}
		prices.many.add(prices.price, prices.orders)
		x[key] = stpPrices{many: prices.many}
	}
	prices.many.add(q.Price, 1)
}

func (s *stpSide) add(price int64, orders int) {
	level := s.byPrice[price]
	if level == nil {
		level = &stpLevel{price: price}
		s.byPrice[price] = level
		heap.Push(s, level)
	}
	level.orders += orders
}

func (x stpIndex) remove(q Request) {
	key := stpKey{q.Account, q.Side == "BUY"}
	prices := x[key]
	side := prices.many
	if side == nil {
		if prices.orders == 1 {
			delete(x, key)
		} else {
			prices.orders--
			x[key] = prices
		}
		return
	}
	level := side.byPrice[q.Price]
	level.orders--
	if level.orders == 0 {
		heap.Remove(side, level.position)
		delete(side.byPrice, q.Price)
		if side.Len() == 0 {
			delete(x, key)
		}
	}
}

type stpLevel struct {
	price            int64
	orders, position int
}

// The heap root is the highest bid or lowest offer. Track positions so any
// final fill or notice can remove its price without scanning other levels.
type stpSide struct {
	bids    bool
	levels  []*stpLevel
	byPrice map[int64]*stpLevel
}

func (s *stpSide) Len() int { return len(s.levels) }
func (s *stpSide) Less(i, j int) bool {
	if s.bids {
		return s.levels[i].price > s.levels[j].price
	}
	return s.levels[i].price < s.levels[j].price
}
func (s *stpSide) Swap(i, j int) {
	s.levels[i], s.levels[j] = s.levels[j], s.levels[i]
	s.levels[i].position, s.levels[j].position = i, j
}
func (s *stpSide) Push(v any) {
	level := v.(*stpLevel)
	level.position = len(s.levels)
	s.levels = append(s.levels, level)
}
func (s *stpSide) Pop() any {
	last := len(s.levels) - 1
	level := s.levels[last]
	s.levels[last] = nil
	s.levels = s.levels[:last]
	return level
}
