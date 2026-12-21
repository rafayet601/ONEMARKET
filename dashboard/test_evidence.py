"""Offline M6 dashboard evidence tests. No external service or compiler required."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

if __package__:
    from .evidence import _summaries, load_journey
else:
    from evidence import _summaries, load_journey

ROOT = Path(__file__).resolve().parents[1]


def source():
    if "ONEMARKET_JOURNEY" in os.environ:
        return Path(os.environ["ONEMARKET_JOURNEY"])
    candidates = sorted((ROOT / "build/mvp").glob("journey.*/verified.json"),
                        key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in candidates:
        if json.loads(path.read_bytes())["seed"] == 20261212:
            return path.parent
    raise RuntimeError("set ONEMARKET_JOURNEY to an existing verified default-seed M6 journey")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class JourneyEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = source()
        cls.data = load_journey(cls.source)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="M6 evidence ")
        self.addCleanup(folder.cleanup)
        # Copy only dashboard dependencies, never the onboarding vault or warehouse.
        self.run = shutil.copytree(self.source, Path(folder.name) / "copy", symlinks=True,
                                   ignore=shutil.ignore_patterns("vault", "series", "warehouse"))

    def change_both(self, relative, mutate):
        for name in ("first", "repeat"):
            path = self.run / name / relative
            raw = path.read_bytes()
            updated = mutate(raw)
            self.assertNotEqual(raw, updated)
            path.write_bytes(updated)

    def test_real_run_and_redacted_copy_match(self):
        data = self.data
        self.assertEqual(data, load_journey(self.run))
        self.assertEqual(json.loads(encode(data)), data)
        self.assertEqual(data["state_hash"], "27338676a8d97f1bab18e03e3d143029851282282f3d789837a2cbf0bd145804")
        self.assertEqual((data["label"], data["seed"], data["instrument_id"], data["business_date"]),
                         ("SYNTHETIC_REFERENCE", 20261212, 123456, "2026-12-15"))
        exchange = data["exchange"]
        self.assertEqual([exchange[k] for k in ("records", "ticks", "orders", "executions")], [51, 21, 12, 2])
        trading = data["trading"]
        self.assertEqual([t["seq"] for t in trading["ticks"]], list(range(1, 22)))
        self.assertEqual(trading["ticks"][0]["time"], "04:00:00.001")
        self.assertEqual(trading["ticks"][-1]["kind"], "CLOSE")
        self.assertEqual([(t["trade_id"], t["price_ticks"], t["qty_units"]) for t in trading["trades"]],
                         [("SIM-3", 1000, 60), ("SIM-7", 1100, 10)])
        self.assertEqual((trading["volume"], trading["turnover_minor"]), (70, 71000))
        broker = data["broker"]
        self.assertEqual([broker[k] for k in ("opening_cash_minor", "cash_minor", "held_minor", "buying_power_minor",
                                              "shares", "reserved_shares")], [101000, 41000, 0, 41000, 60, 0])
        self.assertEqual([broker[k] for k in ("requests", "routed", "retries", "rejected", "reason")],
                         [14, 12, 1, 1, "INSUFFICIENT_CASH"])
        review = data["surveillance"]
        self.assertEqual((review["action"], review["review"]), ("REVIEW_ONLY", "PENDING_HUMAN"))
        self.assertEqual([case["pattern"] for case in review["cases"]],
                         ["WASH", "SPOOFING", "LAYERING", "EXCESS_CANCEL"])
        self.assertEqual([len(c["evidence"]) for c in review["cases"]], [3, 4, 6, 8])
        self.assertEqual(review["cases"][-1]["evidence"][-1], {"seq": 26, "time": "04:00:00.024"})
        ledger = data["settlement"]
        self.assertEqual([ledger[k] for k in ("as_of", "reconciled", "settled", "pending", "exceptions",
                                              "qty_units", "cash_minor")], ["2026-12-17", True, 2, 0, 0, 70, 71000])
        self.assertEqual([(o["trade_id"], o["status"], o["cash_minor"]) for o in ledger["obligations"]],
                         [("SIM-3", "SETTLED", 60000), ("SIM-7", "SETTLED", 11000)])
        for key in ("participant", "account", "event_id", "correlation_id", "buyer", "seller", "intent_hash",
                    "positions", "owners", "client_account", "source", "trading_key", "time_ns", "key"):
            self.assertNotIn(f'"{key}":'.encode(), encode(data).lower())

    def test_access_and_publication_are_aggregate_only(self):
        data = load_journey(self.run)
        self.assertEqual(data["access"], dict(applications=1, approved_stages=5, onboarding_seconds=600,
                                              tracking_requests=2, visible_requests=2))
        self.assertTrue(all(type(value) is int for value in data["access"].values()))
        self.assertEqual(data["publication"], dict(versions=2, languages=["en", "bn"]))
        state = json.loads((self.run / "first/state.json").read_bytes())
        for section, field in (("access", "status_hash"), ("publication", "source_hash")):
            self.assertNotIn(field.encode(), encode(data))
            self.assertNotIn(state[section][field].encode(), encode(data))
        # Even a future extension of the trusted fixture must not broaden the projection.
        state["access"]["analytics"]["callbacks"] = [{"owner": "private"}]
        state["publication"]["source"] = "private"
        self.assertEqual(_summaries(state), (data["access"], data["publication"]))

    def test_malformed_reference_summaries_are_refused(self):
        state = json.loads((self.run / "first/state.json").read_bytes())
        for field, invalid in (
            ("applications", (True, 0, 2)),
            ("approved_stages", ("5", 4, 7)),
            ("onboarding_seconds", (False, -1, 600.0, 2**53)),
            ("tracking_requests", (2.0, 1, 3)),
            ("visible_requests", ("2", 1, 3)),
            ("versions", (2.0, 1, 3)),
            ("languages", ("en", ["en"], ["en", "en"], ["bn", "en"], ["en", "<script>"])),
        ):
            section = state["publication"] if field in ("versions", "languages") else state["access"]["analytics"]
            original = section[field]
            for value in invalid:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    section[field] = value
                    _summaries(state)
            section[field] = original

    def test_recomputed_witness_cannot_replace_reference(self):
        state = json.loads((self.run / "first/state.json").read_bytes())
        state["client"]["Cash"] += 1
        self.change_both("state.json", lambda _: encode(state))
        path = self.run / "verified.json"
        witness = json.loads(path.read_bytes())
        witness["state_hash"] = hashlib.sha256(encode(state)).hexdigest()
        path.write_bytes(encode(witness))
        with self.assertRaises(ValueError):
            load_journey(self.run)

    def test_witness_required_and_checked(self):
        path = self.run / "verified.json"
        path.write_bytes(path.read_bytes().replace(b"20261212", b"20261213"))
        with self.assertRaises(ValueError):
            load_journey(self.run)
        path.unlink()
        with self.assertRaises(ValueError):
            load_journey(self.run)

    def test_repeat_required_for_all_evidence(self):
        for path in (self.run / "repeat").rglob("*"):
            if not path.is_symlink() and path.is_file():
                with self.subTest(path=path.relative_to(self.run)):
                    original = path.read_bytes()
                    path.write_bytes(original + b" ")
                    try:
                        with self.assertRaises(ValueError):
                            load_journey(self.run)
                    finally:
                        path.write_bytes(original)

    def test_matching_tampering_of_both_runs_is_refused(self):
        for relative, old, new in (
            ("history/ticks.ndjson", b'"price_ticks":1000', b'"price_ticks":999'),
            ("history/snapshot.json", b'"executed_units":70', b'"executed_units":80'),
            ("history/manifest.json", b'"ticks":21', b'"ticks":20'),
            ("broker/intent.json", b'"Cash":101000', b'"Cash":0'),
            ("broker/result.json", b'"Qty":60', b'"Qty":61'),
            ("broker/receipts.json", b"INSUFFICIENT_CASH", b"ROUTED"),
            ("broker/orders.json", b'"order_id":2', b'"order_id":3'),
            ("broker/dispatched", b"true", b"false"),
            ("batch.json", b'"Cash":101000', b'"Cash":0'),
            ("scenario.json", b'"result":"READY"', b'"result":"FAILED"'),
            ("settlement.json", b'"status":"SETTLED"', b'"status":"PENDING"'),
        ):
            with self.subTest(path=relative):
                original = (self.run / "first" / relative).read_bytes()
                self.change_both(relative, lambda raw: raw.replace(old, new))
                try:
                    with self.assertRaises(ValueError):
                        load_journey(self.run)
                finally:
                    self.change_both(relative, lambda _: original)

    def test_rehashed_private_case_cannot_inject_display_text(self):
        def forge(raw):
            result = json.loads(raw)
            result["state"]["review_cases"][0]["reason"] = "<script>invalid</script>"
            result["state_hash"] = hashlib.sha256(encode(result["state"])).hexdigest()
            return encode(result)
        self.change_both("settlement.json", forge)
        with self.assertRaises(ValueError):
            load_journey(self.run)

    def test_changed_journal_and_unexpected_record_are_refused(self):
        self.change_both("broker/journal/durable.mark", lambda raw: raw[:-1])
        with self.assertRaises(ValueError):
            load_journey(self.run)
        for run in ("first", "repeat"):
            folder = self.run / run / "broker/journal"
            (folder / "durable.mark").write_bytes((self.source / run / "broker/journal/durable.mark").read_bytes())
            (folder / "unexpected").write_bytes(b"")
        with self.assertRaises(ValueError):
            load_journey(self.run)

    def test_symlink_cannot_stand_in_for_an_independent_repeat(self):
        path = self.run / "repeat/history"
        shutil.rmtree(path)
        path.symlink_to(self.run / "first/history", target_is_directory=True)
        with self.assertRaises(ValueError):
            load_journey(self.run)
