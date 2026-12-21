"""Exercise the real SIM receipt chain behind the read-only desk timeline."""
from hashlib import sha256
import json
import os
import subprocess
import unittest
from unittest.mock import patch

if __package__:
    from . import market, scenario
else:
    import market
    import scenario


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class ReceiptTimeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.revisions = []
        run = scenario._run

        def capture(*args):
            raw = run(*args)
            if args[0].name == "receiptctl" and len(args) == 7:
                cls.revisions.append((args[4] / f"{len(cls.revisions)+1:08d}.json").read_bytes())
            return raw

        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            cls.market = market.build_market()
            with patch.object(scenario, "_run", capture):
                cls.desk = scenario.build_scenario(cls.market)

    def test_raw_revision_chain_and_economic_identity(self):
        timeline = self.desk["timeline"]
        self.assertEqual(len(self.revisions), 5)
        self.assertEqual(len(timeline), 5)
        self.assertEqual(len({a["head"] for a in timeline}), 5)
        previous, legs, deliveries = "GENESIS", {}, []
        for seq, (raw, ack) in enumerate(zip(self.revisions, timeline), 1):
            rec = json.loads(raw)
            self.assertEqual(canonical(rec), raw)
            self.assertEqual((rec["previous"], rec["sequence"], ack["sequence"]), (previous, seq, seq))
            previous = sha256(raw).hexdigest()
            self.assertEqual(ack["head"], previous)
            projection = ack["projection"]
            state = projection["state"]
            self.assertEqual(rec["state_hash"], sha256(canonical(state)).hexdigest())
            self.assertEqual(projection["state_hash"], rec["state_hash"])
            delivery = rec["delivery"]
            deliveries.append(delivery)
            self.assertEqual(delivery["head"], self.desk["head"])
            self.assertEqual(state["head"], self.desk["head"])
            for leg in delivery["receipts"]:
                key = leg["trade_id"], leg["leg"]
                self.assertEqual(legs.setdefault(key, leg), leg)
            cumulative = dict(delivery, receipts=[legs[k] for k in sorted(legs)])
            del cumulative["delivery_id"]
            self.assertEqual(state["scenario_hash"], sha256(canonical(cumulative)).hexdigest())
        self.assertEqual(len({d["delivery_id"] for d in deliveries}), 5)
        self.assertEqual([[r["leg"] for r in d["receipts"]] for d in deliveries],
                         [[], ["CASH", "CASH"], ["CASH"], ["SECURITIES"], ["SECURITIES"]])
        self.assertEqual(deliveries[2]["receipts"], deliveries[1]["receipts"][:1])
        self.assertEqual(timeline[1]["projection"], timeline[2]["projection"])
        self.assertEqual(canonical(timeline[-1]["projection"]), canonical(self.desk["settlement"]))

    def test_paired_transfers_and_open_exceptions(self):
        states = [a["projection"]["state"] for a in self.desk["timeline"]]
        self.assertEqual([s["as_of"] for s in states], ["2026-12-12"] + ["2026-12-15"]*4)
        ledgers = [s["ledger"] for s in states]
        self.assertEqual([(l["pending"], l["settled"], len(l["exceptions"])) for l in ledgers],
                         [(2, 0, 0), (0, 0, 2), (0, 0, 2), (0, 1, 1), (0, 2, 0)])
        positions = [(2500000, 100)]*3 + [(1729600, 160), (2114650, 130)]
        for ledger, expected in zip(ledgers, positions):
            self.assertIs(ledger["reconciled"], True)
            maker, trader = ledger["positions"]
            qty = trader["holdings"][0]
            self.assertEqual((trader["trade_cash_minor"], qty["trade_qty_units"]), (2114650, 130))
            self.assertEqual((trader["settled_cash_minor"], qty["settled_qty_units"]), expected)
            self.assertEqual(maker["settled_cash_minor"] + trader["settled_cash_minor"], 100002500000)
            self.assertEqual(maker["holdings"][0]["settled_qty_units"] + qty["settled_qty_units"], 1000100)
            missing = []
            for o in ledger["obligations"]:
                if o["status"] == "EXCEPTION":
                    self.assertEqual((o["bank_stub"], o["depository_stub"]), ("READY", "MISSING"))
                    missing.append(dict(obligation_id=o["obligation_id"], reason="MISSING_CONFIRMATION",
                                        owner="SYNTHETIC_OPERATIONS"))
            self.assertEqual(ledger["exceptions"], missing)

    def test_rehashed_partial_credit_and_divergent_replay_are_refused(self):
        run = scenario._run

        def corrupt(*args):
            raw = run(*args)
            if args[0].name != "receiptctl":
                return raw
            if len(args) == 6:
                return b"{}\n" if fault == "replay" else raw
            ack = json.loads(raw)
            if ack["sequence"] != 3:
                return raw
            path = args[4] / "00000003.json"
            if fault == "revision":
                path.write_bytes(path.read_bytes() + b"\n")
            elif fault == "projection":
                projection = ack["projection"]
                projection["state"]["ledger"]["positions"][1]["settled_cash_minor"] -= 770400
                projection["state_hash"] = sha256(canonical(projection["state"])).hexdigest()
                raw = canonical(ack) + b"\n"
            return raw

        for fault in ("revision", "projection", "replay"):
            with self.subTest(fault=fault), patch.dict(os.environ, ONEMARKET_ENV="SIM"), \
                    patch.object(scenario, "_run", corrupt), self.assertRaisesRegex(ValueError, "receipt " + fault):
                scenario.build_scenario(self.market)

    def test_conflicting_duplicate_cannot_publish(self):
        run = scenario._run
        attempted = []

        def challenge(*args):
            if args[0].name == "receiptctl" and len(args) == 7 and not attempted:
                delivery = json.loads(args[-1].read_bytes())
                if delivery["delivery_id"] == "cash-repeat":
                    delivery["receipts"][0]["cash_minor"] += 1
                    bad = args[-1].with_name("conflicting.json")
                    bad.write_bytes(canonical(delivery))
                    result = subprocess.run([*args[:-1], bad], cwd=market.ROOT, input=b"", capture_output=True,
                                            timeout=30, env={"ONEMARKET_ENV": "SIM"})
                    self.assertEqual((result.returncode, result.stdout), (1, b""))
                    self.assertIn(b"conflicting leg confirmation", result.stderr)
                    self.assertEqual(len(list(args[4].iterdir())), 2)
                    attempted.append(True)
            return run(*args)

        with patch.dict(os.environ, ONEMARKET_ENV="SIM"), patch.object(scenario, "_run", challenge):
            self.assertEqual(scenario.build_scenario(self.market), self.desk)
        self.assertEqual(attempted, [True])


if __name__ == "__main__":
    unittest.main()
