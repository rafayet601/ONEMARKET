"""Portable checks of the independent receipt workload and timing boundaries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench_receipts as bench


class ReceiptBenchmark(unittest.TestCase):
    def setUp(self):
        self.config = bench.read(bench.OPENING)
        self.batches, self.orders = bench.schedule("a" * 64, 8, 3)

    def test_both_lanes_distinct_executions_and_unique_legs(self):
        self.assertEqual(bench.workload(128, 15), 20)
        self.assertEqual(len(self.batches), 8)
        self.assertEqual(len({row["delivery_id"] for row in self.batches}), 8)
        self.assertEqual(self.batches[1]["receipts"], self.batches[2]["receipts"])
        self.assertEqual([o["trade"]["trade_id"] for o in self.orders],
                         [f"C-{symbol}-{i}-1" for symbol in (123456, 123457) for i in (2, 4, 6, 8)])
        archive, replies, scenario, result = bench.expected(self.config, self.batches, self.orders)
        legs = [(r["trade_id"], r["leg"]) for r in scenario["receipts"]]
        self.assertEqual(legs, sorted(set(legs)))
        self.assertEqual(len(legs), 16)
        self.assertEqual(result["state"]["ledger"]["settled"], 8)
        prior = bench.GENESIS
        for i, ((head, _), raw) in enumerate(zip(replies, archive.values()), 1):
            record = json.loads(raw)
            self.assertEqual((record["previous"], record["sequence"], bench.digest(raw)), (prior, i, head))
            prior = head
        self.assertNotEqual(replies[1], replies[2])
        self.assertEqual(json.loads(archive["00000002.json"])["state_hash"],
                         json.loads(archive["00000003.json"])["state_hash"])

    def test_partial_burst_posts_only_complete_pairs(self):
        # The first delayed burst completes two opposite trades on the first
        # instrument and one A purchase from C on the second.
        _, _, final, _ = bench.expected(self.config, self.batches, self.orders)
        for end, pending, exceptions, settled in ((1, 8, 0, 0), (5, 0, 8, 0), (6, 0, 5, 3)):
            receipts = [leg for batch in self.batches[:end] for leg in batch["receipts"]]
            state = dict(final, as_of=self.batches[end-1]["as_of"], receipts=receipts)
            ledger = bench.project(self.config, self.orders, state)["state"]["ledger"]
            self.assertEqual((ledger["pending"], len(ledger["exceptions"]), ledger["settled"]),
                             (pending, exceptions, settled))
            rows = ledger["positions"]
            self.assertEqual(sum(r["settled_cash_minor"] for r in rows), 100000)
            self.assertEqual([sum(r["holdings"][i]["settled_qty_units"] for r in rows) for i in (0, 1)], [60, 60])
            self.assertEqual([r["settled_cash_minor"] for r in rows],
                             [90000, 0, 10000] if end == 6 else [100000, 0, 0])

    def test_conflict_truncation_and_result_drift_abort_measurement(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            bench.expected(self.config, self.batches[:-1], self.orders)
        self.batches[2]["receipts"] = [dict(self.batches[1]["receipts"][0], result="FAILED")]
        with self.assertRaisesRegex(ValueError, "conflicting"):
            bench.expected(self.config, self.batches, self.orders)
        with patch.object(bench.subprocess, "check_output", return_value=b"changed"), self.assertRaises(ValueError):
            bench.measure(["synthetic"], bench.digest(b"expected"))

    def test_grouping_never_changes_inputs_or_charges_recovery_to_delivery(self):
        archive, replies, _, _ = bench.expected(self.config, self.batches, self.orders)
        paths = [str(i) for i in range(8)]
        for grouped, count in ((True, 1), (False, 8)):
            with tempfile.TemporaryDirectory() as tmp, patch.object(bench, "files", return_value=archive), \
                    patch.object(bench, "measure", return_value=100) as measure:
                row = bench.sample(Path(tmp) / "inbox", "cli", ["opening", "portfolio", "pin"],
                                   paths, archive, replies, grouped)
                calls = [call.args[0] for call in measure.call_args_list]
                self.assertEqual(len(calls), count + 2)
                self.assertEqual([p for call in calls[:count] for p in call[6:]], paths)
                self.assertEqual(calls[-2][5:], [replies[-1][0]])
                self.assertEqual(calls[-1][5:], [replies[-2][0], paths[-1]])
                totals = bench.summarize([row], 8)
                self.assertEqual((totals["offered"], totals["completed"], totals["invocations"]), (8, 8, count))
                self.assertEqual(totals["elapsed_ns"], count*100)

    def test_bad_workload_and_non_sim_fail_before_any_process(self):
        for args in ((0, 1), (6, 2), (516, 2), (512, 1), (8, 0), (8, 513)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                bench.workload(*args)
        with patch.dict(bench.os.environ, ONEMARKET_ENV="DEV"), patch.object(bench.subprocess, "check_output") as cli:
            with self.assertRaisesRegex(ValueError, "SIM required"):
                bench.run(Path("unused"), 1, 8, 3)
            cli.assert_not_called()

    def test_exact_revisions_span_both_dates_and_add_new_legs(self):
        for count in (4, 63, 64, 128, 256, 1024):
            with self.subTest(count=count):
                batches, orders = bench.schedule("a"*64, 512, revisions=count)
                self.assertEqual(len(batches), count)
                self.assertEqual(len({d["delivery_id"] for d in batches}), count)
                self.assertEqual(batches[0]["receipts"], [])
                seen, sizes = set(), {"2026-12-16": [], "2026-12-17": []}
                repeated = 0
                for index, batch in enumerate(batches[1:], 1):
                    date = "2026-12-16" if index <= count//2 else "2026-12-17"
                    self.assertEqual(batch["as_of"], date)
                    self.assertLessEqual(len(batch["receipts"]), 512)
                    keys = {(r["trade_id"], r["leg"]) for r in batch["receipts"]}
                    self.assertEqual(len(keys), len(batch["receipts"]))
                    self.assertTrue(keys - seen)
                    sizes[date].append(len(keys - seen))
                    repeated += len(keys & seen)
                    seen.update(keys)
                for parts in sizes.values():
                    self.assertEqual(sum(parts), 512)
                    self.assertLessEqual(max(parts) - min(parts), 1)
                self.assertEqual(repeated, 1)
                self.assertEqual(seen, {(o["trade"]["trade_id"], leg) for o in orders
                                        for leg in ("CASH", "SECURITIES")})

    def test_exact_oracle_distinct_prefixes_and_same_final_settlement(self):
        *_, original = bench.expected(self.config, self.batches, self.orders)
        heads = set()
        for count in range(4, 18):
            batches, orders = bench.schedule("a"*64, 8, revisions=count)
            archive, replies, _, result = bench.expected(self.config, batches, orders, changing=True)
            self.assertEqual(result, original)
            self.assertEqual(len({json.loads(rec)["state_hash"] for rec in archive.values()}), count)
            heads.add(replies[-1][0])
        self.assertEqual(len(heads), 14)
        with self.assertRaisesRegex(ValueError, "fresh legs"):
            bench.expected(self.config, self.batches, self.orders, changing=True)

    def test_exact_bounds_and_grouped_command_size(self):
        for trades, count in ((512, 3), (512, 1025), (8, 18)):
            with self.assertRaises(ValueError):
                bench.workload(trades, revisions=count)
        with self.assertRaises(ValueError):
            bench.workload(512, 15, revisions=64)
        base = Path("build/receipts/bench.abcdefgh")
        paths = [base / f"delivery-{i}.json" for i in range(1, 1025)]
        command = [bench.RECEIPTS, base / "opening.json", base / "portfolio", "a"*64,
                   base / "reference_grouped-10", bench.GENESIS, *paths]
        with patch.object(bench.subprocess, "check_output", return_value=b"ok") as process:
            bench.measure(command, bench.digest(b"ok"))
            with self.assertRaisesRegex(ValueError, "argv"):
                bench.measure([*command, "x"*65536], bench.digest(b"ok"))
            process.assert_called_once()

    def test_grouped_only_report_omits_single_delivery_timings(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("exchange_sim/continuous-book", "risk_gateway/risk-gateway"):
                binary = folder.joinpath(name)
                binary.parent.mkdir()
                binary.touch()
            reference = folder / "reference"
            reference.touch()
            timing = dict(commands_ns=[100], delivery_ns=100, replay_ns=200, last_retry_ns=300)
            with patch.dict(bench.os.environ, ONEMARKET_ENV="SIM"), patch.object(bench, "CPP", folder), \
                    patch.multiple(bench, CLI=reference, RECEIPTS=reference, SETTLE=reference), \
                    patch.object(bench.subprocess, "check_output", return_value=b"verified"), \
                    patch.object(bench, "verify", return_value=("a"*64, 1)), patch.object(bench, "files", return_value={}), \
                    patch.object(bench, "host", return_value={}), patch.object(bench, "measure", return_value=400), \
                    patch.object(bench, "sample", return_value=timing) as sample:
                relative = Path(bench.os.path.relpath(reference))
                report = bench.run(folder, 2, 8, revisions=16, reference=relative, grouped_only=True)
            self.assertEqual([s["mode"] for s in report["samples"]],
                             ["grouped", "reference_grouped", "reference_grouped", "grouped"])
            self.assertEqual(set(report["summary"]), {"grouped", "reference_grouped"})
            self.assertTrue(all(call.args[-1] for call in sample.call_args_list))
            for call in sample.call_args_list[1:3]:
                self.assertEqual(call.args[1], reference.resolve(strict=True))
            self.assertTrue(report["grouped_only"])
            self.assertEqual((report["revisions"], report["opening_revisions"], report["changing_revisions"],
                              report["distinct_state_hashes"], report["repeated_legs"]), (16, 1, 15, 16, 1))
            self.assertEqual(report["one_shot_ns"], [400, 400])
