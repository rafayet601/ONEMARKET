"""Read-only, in-process acceptance example for the five-symbol SIM replay."""
from copy import deepcopy
from datetime import datetime

if __package__:
    from .developer_api import Replay
else:
    from developer_api import Replay


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _minute(timestamp):
    return datetime.fromisoformat(timestamp).replace(second=0).isoformat()


class Watchlist:
    """Consume single-update responses. Only explicit replay can clear a gap."""

    def __init__(self, api):
        symbols = [item["symbol"] for item in api.get("/v1/instruments")["instruments"]]
        self.symbols = ",".join(symbols)
        first = api.get(f"/v1/quotes?symbols={self.symbols}&at=1")
        self.session, self.cursor = first["session"], first["cursor"]
        self.sequence, self.time = 1, first["event_time"]
        self.quotes, self.bars = first["quotes"], {sym: [] for sym in symbols}
        self.last = self.ahead = None
        # The first quote represents exactly one execution per symbol.
        for quote in self.quotes:
            self._bar(quote["symbol"], quote["last_minor"], quote["volume"])

    def _bar(self, symbol, price, qty):
        bars = self.bars[symbol]
        start = _minute(self.time)
        if not bars or bars[-1]["start"] != start:
            bars.append(dict(start=start, open_minor=price, high_minor=price, low_minor=price, volume=0))
        bar = bars[-1]
        bar.update(high_minor=max(bar["high_minor"], price), low_minor=min(bar["low_minor"], price),
                   close_minor=price, volume=bar["volume"] + qty, partial=self.sequence % 4 != 0)

    def read(self, api, cursor=None):
        return api.get(f"/v1/updates?symbols={self.symbols}&cursor={cursor or self.cursor}&limit=1")

    def accept(self, page):
        _check(page["session"] == self.session, "session changed")
        update, = page["updates"]
        trades = update["trades"]
        _check([t["symbol"] for t in trades] == list(self.bars), "symbol scope changed")
        n = update["sequence"]
        _check(type(n) is int and self.sequence <= n <= 720, "invalid sequence")
        if n == self.sequence:
            _check(page == self.last, "conflicting repeat")
            return False
        if self.ahead or n != self.sequence + 1:
            if not self.ahead:
                self.ahead = deepcopy(page)
            elif n == self.ahead["updates"][0]["sequence"]:
                _check(page == self.ahead, "conflicting repeat")
            return False
        _check(all(type(t[key]) is int and t[key] > 0 for t in trades
                   for key in ("price_minor", "quantity")), "invalid price or quantity")
        self.sequence, self.time, self.cursor = n, update["event_time"], page["cursor"]
        for q, trade in zip(self.quotes, trades):
            price, qty = trade["price_minor"], trade["quantity"]
            q["last_minor"] = price
            q["volume"] += qty
            q["turnover_minor"] += price * qty
            self._bar(q["symbol"], price, qty)
        self.last = deepcopy(page)
        return True

    def advance(self, api, end):
        while self.sequence < end:
            _check(self.accept(self.read(api)), "non-contiguous replay")

    def recover(self, api):
        # Keep the frozen picture intact until the entire missing range agrees.
        _check(self.ahead is not None, "no gap to recover")
        staged = deepcopy(self)
        staged.ahead = None
        staged.advance(api, self.ahead["updates"][0]["sequence"])
        _check(staged.last == self.ahead, "replay disagrees with observed update")
        return staged

    def reconcile(self, api):
        snap = api.get(f"/v1/quotes?symbols={self.symbols}&at={self.sequence}")
        _check((snap["session"], snap["cursor"], snap["event_time"], snap["quotes"]) ==
               (self.session, self.cursor, self.time, self.quotes), "quote mismatch")
        for symbol, bars in self.bars.items():
            direct = api.get(f"/v1/candles?symbol={symbol}&interval=1m&at={self.sequence}")
            _check(direct["session"] == self.session and direct["candles"] == bars, f"{symbol} candle mismatch")


def demo(api):
    book = Watchlist(api)
    book.advance(api, 240)
    book.reconcile(api)
    nexa = next(q for q in book.quotes if q["symbol"] == "NEXA")
    price, volume = nexa["last_minor"], nexa["volume"]
    book.advance(api, 242)
    book.reconcile(api)
    delta = nexa["volume"] - volume
    _check(price == nexa["last_minor"] == 12575 and delta == 1710, "unexpected NEXA trades")
    print(f"240 → 242   NEXA stayed at BDT {price // 100}.{price % 100:02d} while {delta:,} shares traded.")

    book.advance(api, 255)
    book.reconcile(api)
    withheld = book.read(api)
    early = book.read(api, withheld["cursor"])
    for _ in range(2):
        _check(not book.accept(early) and book.sequence == 255, "published across a gap")
        book.reconcile(api)
    print("255         Withheld 256. Received 257 twice. Watchlist and chart frozen at 255.")

    book = book.recover(api)
    _check(book.sequence == 257 and not book.accept(early), "duplicate applied")
    book.reconcile(api)
    print("257         Replayed 256 and 257 once. Quotes and one-minute candles match.")

    book.advance(api, 720)
    book.reconcile(api)
    tail = book.read(api)
    _check(tail["complete"] and not tail["updates"] and tail["cursor"] == book.cursor, "unexpected tail")
    totals = (book.sequence * len(book.quotes), sum(map(len, book.bars.values())),
              sum(q["volume"] for q in book.quotes), sum(q["turnover_minor"] for q in book.quotes))
    _check(totals == (3600, 900, 4961260, 52830121600), "closing totals disagree")
    print(f"720         Reconciled {totals[0]:,} trades, {totals[1]} candles and {totals[2]:,} shares.")
    return book


if __name__ == "__main__":
    print("OneMarket · SYNTHETIC_REFERENCE · SIM · Offline replay")
    demo(Replay.build())
