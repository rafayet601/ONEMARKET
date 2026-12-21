"""Compare every indexed read with an incremental walk of the controller fills."""
from copy import deepcopy
import os
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import developer_api, market, market_stream
else:
    import developer_api
    import market
    import market_stream


def clock(day, minute, second):
    return f"{day}T{minute//60:02d}:{minute%60:02d}:{second:02d}+06:00"


def record(bars, day, trade, minutes):
    # Group actual fill times independently of the reader's sequence indexing.
    bucket = trade["minute"] // minutes * minutes
    start = clock(day, bucket, 0)
    price = trade["price"]
    if not bars or bars[-1]["start"] != start:
        bars.append(dict(start=start, open_minor=price, high_minor=price, low_minor=price, volume=0))
    bar = bars[-1]
    bar["high_minor"] = max(price, bar["high_minor"])
    bar["low_minor"] = min(price, bar["low_minor"])
    bar["close_minor"] = price
    bar["volume"] += trade["qty"]
    # This fixture's final scheduled print each minute is at second 56.
    bar["partial"] = (trade["minute"], trade["second"]) != (bucket + minutes - 1, 56)


class IndexedReads(TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.source = market.build_market()
        cls.tape = market_stream.project(cls.source)

    def test_every_prefix_matches_controller_trades(self):
        api = developer_api.Replay(self.tape)
        day = self.source["date"]
        items = {item["symbol"]: item for item in self.source["instruments"]}
        order = ["VELA", "ORBT", "AXIS", "NEXA", "FLUX"]
        self.assertEqual(set(order), set(items))
        self.assertEqual({len(item["tape"]) for item in items.values()}, {720})
        quotes = {s: dict(symbol=s, previous_minor=items[s]["previous"], volume=0, turnover_minor=0)
                  for s in order}
        intervals = (1, 5, 15)
        history = {(s, width): [] for s in order for width in intervals}
        for n in range(1, 721):
            with self.subTest(sequence=n):
                snapshot = api.get(f"/api/v1/quotes?symbols={','.join(order)}&at={n}")
                for symbol in order:
                    fill = items[symbol]["tape"][n-1]
                    stamp = clock(day, fill["minute"], fill["second"])
                    self.assertEqual((snapshot["sequence"], snapshot["event_time"]), (n, stamp))
                    quote = quotes[symbol]
                    quote["last_minor"] = fill["price"]
                    quote["volume"] += fill["qty"]
                    quote["turnover_minor"] += fill["qty"] * fill["price"]
                    for width in intervals:
                        bars = history[symbol, width]
                        record(bars, day, fill, width)
                        path = f"/api/v1/candles?symbol={symbol}&interval={width}m&at={n}"
                        reply = api.get(path)
                        self.assertEqual((reply["symbol"], reply["interval"], reply["sequence"],
                                          reply["event_time"]), (symbol, f"{width}m", n, stamp))
                        self.assertEqual(reply["candles"], bars, path)
                        self.assertIs(reply["candles"][-1]["partial"], bars[-1]["partial"])
                self.assertEqual(snapshot["quotes"], [quotes[s] for s in order])
                order.append(order.pop(0))

    def test_caller_cannot_change_another_readers_results(self):
        tape = deepcopy(self.tape)
        api = developer_api.Replay(tape)
        pristine = developer_api.Replay(self.tape)
        tape["symbols"][0]["previous"] = 0
        tape["frames"][718][1][0] = 0
        paths = ["/v1/quotes?symbols=NEXA,AXIS&at=719"]
        paths.extend(f"/v1/candles?symbol=NEXA&interval={width}m&at=719" for width in (1, 5, 15))
        for path in paths:
            with self.subTest(path=path):
                expected = pristine.get(path)
                held = api.get(path)
                edited = api.get(path)
                rows = edited["candles"] if "candles" in edited else edited["quotes"]
                rows[0].clear()
                rows[-1]["volume"] = 0
                rows.clear()
                self.assertEqual(held, expected)
                for n in (720, 1, 719):
                    query = path.replace("at=719", f"at={n}")
                    self.assertEqual(api.get(query), pristine.get(query))
                self.assertEqual(held, expected)
