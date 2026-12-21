"""Negative checks for cross-instrument identity and private route evidence."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_multi as multi


class RouteEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "ONEMARKET_ENV" not in os.environ:
            os.environ["ONEMARKET_ENV"] = "SIM"
            cls.addClassCleanup(os.environ.pop, "ONEMARKET_ENV")
        case = multi.read(multi.FIX / "multi.json")
        expected = multi.read(multi.FIX / "multi-expected.json")
        plans, _ = multi.route(case, expected)
        cls.case, cls.plans = case, plans
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            evidence = multi.seal(root, case, plans)
            if evidence != expected["durable"]:
                raise ValueError("durable baseline changed")
            cls.reports = {i: multi.read(root / f"{i}.events.json") for i in plans}
            cls.inputs = {i: list(multi.input_envelopes(root / str(i))) for i in plans}

    def test_cross_stream_uuid_collision(self):
        prior, instrument = tuple(self.plans)[:2]
        for event_id in (self.inputs[prior][0]["event_id"], self.reports[prior]["events"][0]["event_id"]):
            with self.assertRaises(ValueError):
                multi.check_events(self.reports[prior], self.case, prior, self.plans[prior],
                                   self.inputs[prior], {event_id}, set())
        report = copy.deepcopy(self.reports[instrument])
        report["events"][0]["event_id"] = self.inputs[prior][0]["event_id"]
        ids, trades = set(), set()
        multi.check_events(self.reports[prior], self.case, prior, self.plans[prior],
                           self.inputs[prior], ids, trades)
        with self.assertRaises(ValueError):
            multi.check_events(report, self.case, instrument, self.plans[instrument],
                               self.inputs[instrument], ids, trades)

    def test_fill_scope_and_correlation(self):
        instrument = next(iter(self.plans))
        for field in ("instrument_id", "price_ticks", "qty_units", "correlation_id"):
            report = copy.deepcopy(self.reports[instrument])
            trade = next(e for e in report["events"] if "trade_id" in e["payload"])
            if field == "correlation_id":
                trade[field] = report["events"][0][field]
            else:
                trade["payload"][field] += 1
            with self.assertRaises(ValueError):
                multi.check_events(report, self.case, instrument, self.plans[instrument],
                                   self.inputs[instrument], set(), set())
