package oms

import (
	"container/heap"
	"errors"
)

// One private index per instrument. The controller sends only creates and
// cancels. An amendment gets a new exchange number, and worker rotations
// preserve the relative order of those numbers among surviving makers.
type executionBook struct {
	bids, asks makerQueue
}

func newExecutionBook() executionBook {
	return executionBook{bids: makerQueue{bids: true}}
}

func (b *executionBook) side(action string) *makerQueue {
	if action == "BUY" {
		return &b.bids
	}
	return &b.asks
}

func (b *executionBook) live() int { return b.bids.Len() + b.asks.Len() }

func (b *executionBook) cancel(id int64, o *Order) error {
	q := b.side(o.Side)
	if !q.matches(id, o) {
		return errors.New("execution index disagrees with cancellation")
	}
	heap.Remove(q, q.slots[id])
	return nil
}

var errExecutionMismatch = errors.New("continuous fills disagree with price-time matching")

// Derive the complete sweep from authorized commands, including whether any
// crossing maker is left after the final reported fill. Only verified replies
// can reach accounting. As with the worker, discard this projection on error.
func (b *executionBook) verify(c command, fills []wireFill) error {
	if b.live() >= maxBookFills {
		return errors.New("continuous book capacity exceeded")
	}
	buy := c.Action == "BUY"
	own, opposite := &b.bids, &b.asks
	if !buy {
		own, opposite = opposite, own
	}
	remaining := c.Qty
	for remaining > 0 && opposite.Len() > 0 {
		maker := &opposite.orders[0]
		if (buy && maker.price > c.Price) || (!buy && maker.price < c.Price) {
			break
		}
		qty := min(remaining, maker.qty)
		want := wireFill{c.Order, maker.id, maker.price, qty}
		if !buy {
			want.Buy, want.Sell = want.Sell, want.Buy
		}
		if len(fills) == 0 || fills[0] != want {
			return errExecutionMismatch
		}
		fills = fills[1:]
		remaining -= qty
		maker.qty -= qty
		if maker.qty == 0 {
			heap.Pop(opposite)
		}
	}
	if len(fills) != 0 {
		return errExecutionMismatch
	}
	if remaining > 0 {
		heap.Push(own, restingMaker{c.Order, c.Price, remaining})
	}
	return nil
}

type restingMaker struct{ id, price, qty int64 }

// Keep only live makers and their heap positions. An arbitrary cancellation
// removes its entry immediately, even if it was far from the best price.
type makerQueue struct {
	bids   bool
	orders []restingMaker
	slots  map[int64]int
}

func (q *makerQueue) matches(id int64, o *Order) bool {
	i, ok := q.slots[id]
	return ok && q.orders[i] == (restingMaker{id, o.Price, o.Remaining})
}

func (q *makerQueue) Len() int { return len(q.orders) }
func (q *makerQueue) Less(i, j int) bool {
	a, b := q.orders[i], q.orders[j]
	if a.price == b.price {
		return a.id < b.id
	}
	if q.bids {
		return a.price > b.price
	}
	return a.price < b.price
}
func (q *makerQueue) Swap(i, j int) {
	q.orders[i], q.orders[j] = q.orders[j], q.orders[i]
	q.slots[q.orders[i].id], q.slots[q.orders[j].id] = i, j
}
func (q *makerQueue) Push(value any) {
	maker := value.(restingMaker)
	if q.slots == nil {
		q.slots = make(map[int64]int)
	}
	q.slots[maker.id] = len(q.orders)
	q.orders = append(q.orders, maker)
}
func (q *makerQueue) Pop() any {
	last := len(q.orders) - 1
	maker := q.orders[last]
	q.orders = q.orders[:last]
	delete(q.slots, maker.id)
	return maker
}
