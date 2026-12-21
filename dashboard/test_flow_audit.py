"""Audit NEXA exercise frames against an independent FIFO and cash ledger."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import patch

if __package__:
    from . import flow, market
else:
    import flow
    import market


def canonical(doc):
    # Distinguish integer amounts from floats and booleans in the wire data.
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


# Positive volumes lift asks, negative volumes hit bids. Slot 6 is reserved
# for the trader's decision. Neither the choice nor the side changes this tape.
TAPE = dict(enumerate((-20, 20, -30, 30), 2))
TAPE.update(enumerate((-300, 20, -400, 20, -550, 30, -70, 30, -30, 30, -40), 7))


@dataclass
class Order:
    number: int
    price: int
    left: int


class Queue:
    """Maintain individual orders in arrival order, aggregating only for display."""

    def __init__(self, stock, side):
        self.books = {"BUY": [], "SELL": []}
        self.side = side
        self.mine = Order(0, 0, 0)
        self.gross = self.filled = self.number = 0
        for direction, field in (("SELL", "asks"), ("BUY", "bids")):
            for price, qty in stock[field]:
                self.number += 1
                self.books[direction].append(Order(self.number, price, qty))

    def levels(self, side):
        depth = Counter()
        for order in self.books[side]:
            depth[order.price] += order.left
        return [[p, depth[p]] for p in sorted(depth, reverse=side == "BUY")]

    def cancel(self):
        self.books[self.side].remove(self.mine)
        self.mine.left = 0
        self.number += 1

    def submit(self, side, price, qty, own):
        self.number += 1
        taker = Order(self.number, price, qty)
        if own:
            self.mine = taker
        buy = side == "BUY"
        resting = self.books["SELL" if buy else "BUY"]
        trades, executions = [], []
        # Stable sorting keeps the original maker ahead at the same price.
        for maker in sorted(resting, key=lambda o: o.price, reverse=not buy):
            if not taker.left or (maker.price > price if buy else maker.price < price):
                break
            n = min(maker.left, taker.left)
            maker.left -= n
            taker.left -= n
            if not maker.left:
                resting.remove(maker)
            trader = own or maker is self.mine
            if trader:
                self.filled += n
                self.gross += maker.price * n
            trades.append(dict(side=side, price=maker.price, qty=n, own=trader))
            buyer, seller = (taker, maker) if buy else (maker, taker)
            executions.append(dict(id=f"C-123456-{taker.number}-{len(trades)}", instrument_id=123456,
                                   buy_order_id=buyer.number, sell_order_id=seller.number,
                                   price_ticks=maker.price, qty_units=n))
        if taker.left:
            self.books[side].append(taker)
        return trades, executions

    def state(self, head, trades):
        o = self.mine
        ahead = sum(x.left for x in self.books[self.side]
                    if o.left and x.price == o.price and x.number < o.number)
        buy = self.side == "BUY"
        cash = 2_500_000 + (-self.gross if buy else self.gross)
        shares = 100 + (self.filled if buy else -self.filled)
        held, reserved = (o.price * o.left, 0) if buy else (0, o.left)
        account = dict(account="TRADER", cash_minor=cash, held_minor=held,
                       shares=[shares], reserved=[reserved])
        frame = dict(head=head, bids=self.levels("BUY"), asks=self.levels("SELL"), trades=trades,
                     order=o.number, price=o.price, open=o.left, ahead=ahead,
                     gross=self.gross, filled=self.filled, cashAvailable=cash-held,
                     sharesAvailable=shares-reserved)
        return frame, account


class FlowAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs, cls.replays = {}, {}
        run = flow._run

        def observe(*args):
            raw = run(*args)  # Real controller and private workers, no stubbed receipts.
            receipts = [json.loads(line) for line in raw.splitlines()]
            if args[3] == "GENESIS":
                cls.runs[receipts[-1]["head"]] = receipts
            else:
                cls.replays[args[3]] = receipts
            return raw

        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            tape = market.build_market()
            cls.stock, = [deepcopy(s) for s in tape["instruments"] if s["symbol"] == "NEXA"]
            with patch.object(flow, "_run", observe):
                cls.result = flow.build_flow(tape)
        cls.paths = cls.result["paths"]

    def test_identical_prefixes_until_each_decision_and_fresh_final_replay(self):
        self.assertEqual((self.result["symbol"], self.result["mid"], self.result["checkpoint"]),
                         ("NEXA", 12840, 5))
        opening = self.paths["BUY-JOIN-KEEP"][0]
        self.assertEqual(len(self.paths), 14)
        self.assertEqual(len(self.runs), 14)
        self.assertEqual(self.runs.keys(), self.replays.keys())
        self.assertEqual({frames[-1]["head"] for frames in self.paths.values()}, self.runs.keys())
        for name, frames in self.paths.items():
            with self.subTest(path=name):
                self.assertEqual(len(frames), 18)
                self.assertEqual(canonical(frames[0]), canonical(opening))
                prefix = self.paths[name.rsplit("-", 1)[0] + "-KEEP"][:6]
                self.assertEqual(canonical(frames[:6]), canonical(prefix))
                last = frames[-1]["head"]
                self.assertEqual(canonical(self.replays[last]), canonical([self.runs[last][-1]]))
                if name.endswith("-KEEP"):
                    self.assertEqual(canonical(frames[6]), canonical(dict(frames[5], trades=[])))
                else:
                    self.assertNotEqual(frames[5]["head"], frames[6]["head"])

    def test_every_receipt_and_visible_frame(self):
        external = {}
        for name, frames in self.paths.items():
            side, entry, choice = name.split("-")
            buy = side == "BUY"
            limit = {"JOIN": 12835 if buy else 12845, "IMPROVE": 12840,
                     "CROSS": 12850 if buy else 12835}[entry]
            queue = Queue(self.stock, side)
            receipts = self.runs[frames[-1]["head"]]
            self.assertEqual(len(receipts), 17 if choice == "KEEP" else 18)
            previous, seq = "GENESIS", 0
            for step, frame in enumerate(frames):
                if step == 6 and choice == "KEEP":
                    continue  # The pause creates no order or receipt.
                with self.subTest(path=name, step=step):
                    ack = receipts[seq]
                    seq += 1
                    rec = ack["record"]
                    head = sha256(canonical(rec)).hexdigest()
                    self.assertEqual((rec["previous"], rec["sequence"], ack["head"]), (previous, seq, head))
                    previous = head
                    trades, executions = [], []
                    if not step:
                        seed = [(q["account"], q["instrument_id"], q["action"], q["price_ticks"], q["qty_units"])
                                for q in rec["wave"]["requests"]]
                        self.assertEqual(seed, [("MAKER", 123456, direction, p, n)
                                               for direction, field in (("SELL", "asks"), ("BUY", "bids"))
                                               for p, n in self.stock[field]])
                        decisions = [("ROUTED", i, False) for i in range(1, 17)]
                    else:
                        q, = rec["wave"]["requests"]
                        if step in TAPE:
                            amount = TAPE[step]
                            actor, action = "FLOW", "BUY" if amount > 0 else "SELL"
                            price, qty = (12855 if amount > 0 else 12830), abs(amount)
                            self.assertEqual(canonical(q), external.setdefault(step, canonical(q)))
                        elif step == 1:
                            actor, action, price, qty = "TRADER", side, limit, 100
                        else:
                            qty = queue.mine.left
                            self.assertEqual(qty, 100 if entry == "JOIN" else 50)
                            queue.cancel()
                            actor = "TRADER"
                            if choice == "CANCEL":
                                action, price, qty = "CANCEL", 0, 0
                            else:
                                action = side
                                price = (12855 if entry == "JOIN" else 12850) if buy else 12835
                        self.assertEqual((q["account"], q["action"], q["price_ticks"], q["qty_units"],
                                          q["instrument_id"]), (actor, action, price, qty, 123456))
                        if actor == "TRADER":
                            self.assertIs(q["automated"], False)
                        self.assertEqual(q["target_order"], 17 if action == "CANCEL" else 0)
                        replace = step == 6 and choice == "REPLACE"
                        self.assertEqual(q.get("replaces"), 17 if replace else None)
                        if action == "CANCEL":
                            decisions = [("CANCELED", 17, False)]
                        else:
                            trades, executions = queue.submit(action, price, qty, actor == "TRADER")
                            decisions = [("REPLACED" if replace else "ROUTED", queue.number, False)]
                    actual = [(d["status"], d["order_id"], d["retry"]) for d in rec["decisions"]]
                    self.assertEqual(canonical(actual), canonical(decisions))
                    self.assertEqual(rec["trades"], executions)
                    expected, ledger = queue.state(head, trades)
                    self.assertEqual([a for a in rec["accounts"] if a["account"] == "TRADER"], [ledger])
                    self.assertEqual(canonical(frame), canonical(expected))

    def test_signed_execution_cost_vs_arrival_midpoint(self):
        # Signed spend above the midpoint for a buy, shortfall below for a sale.
        # A cancellation has no cost assigned to shares that never traded.
        #                              filled, buy cost, sell cost in minor units
        results = {"JOIN-KEEP": (100, -500, -500), "JOIN-CANCEL": (0, 0, 0),
                   "JOIN-REPLACE": (100, 900, 500), "IMPROVE-KEEP": (100, 0, 0),
                   "IMPROVE-CANCEL": (50, 0, 0), "IMPROVE-REPLACE": (100, 350, 250),
                   "CROSS-KEEP": (100, 600, 500)}
        for strategy, (filled, buy, sell) in results.items():
            for side, cost in (("BUY", buy), ("SELL", sell)):
                with self.subTest(strategy=strategy, side=side):
                    final = self.paths[f"{side}-{strategy}"][-1]
                    signed = (final["gross"] - 12840 * filled) * (1 if side == "BUY" else -1)
                    self.assertEqual((final["filled"], final["open"], signed), (filled, 0, cost))
                    # Once all holds are released, changes in free cash and
                    # inventory at the arrival mark give the price advantage.
                    advantage = final["cashAvailable"] - 2_500_000 + (final["sharesAvailable"] - 100) * 12840
                    self.assertEqual(advantage, -cost)
