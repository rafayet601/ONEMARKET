import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import matrix


BOUNDARIES = [("before-sync-6", 1), ("after-sync-6", 1), ("after-mark-6", 6),
              ("before-sync-27", 1), ("after-mark-27", 27), ("after-mark-51", 51)]


class Traceability(unittest.TestCase):
    def test_missing_duplicate_and_unapproved(self):
        rows = matrix.load()
        self.assertEqual(len(rows), 22)
        for alternate in [rows[:-1], rows + rows[:1],
                          [dict(rows[0], status="DONE"), *rows[1:]],
                          [dict(rows[0], test_path="../unknown"), *rows[1:]],
                          [dict(rows[0], check="not_a_test"), *rows[1:]]]:
            with self.assertRaises(ValueError):
                matrix.validate(alternate)

    def test_single_incident_cannot_stand_for_both_holds(self):
        rows = matrix.load()
        hold = next(row for row in rows if row["requirement_id"] == "REQ-SC-001")
        hold["evidence"] = hold["test_path"]
        with self.assertRaisesRegex(ValueError, "both service and tool holds"):
            matrix.validate(rows)

    def test_no_evidence_from_skipped_checks(self):
        for row in matrix.load():
            if row["suite"] == "incident":
                self.assertEqual(matrix.verify_check(row, ""), "HELD")
                continue
            with self.assertRaises(ValueError):
                matrix.verify_check(row, "")
            if row["suite"] == "go":
                with self.assertRaises(ValueError):
                    matrix.verify_check(row, "--- SKIP: " + row["check"] + " (0s)")

    def test_skipped_subtests_and_incomplete_summaries(self):
        parent = "--- PASS: TestPropertyRetry (0.01s)\n"
        self.assertTrue(matrix.complete_suite("go", parent))
        self.assertFalse(matrix.complete_suite("go", parent + "    --- SKIP: TestPropertyRetry/child (0.01s)"))
        self.assertFalse(matrix.complete_suite("go", parent + "testing: warning: no tests to run"))
        self.assertFalse(matrix.complete_suite("go", parent + "ok pkg 0.010s [no tests to run]"))

    def test_unittest_requires_complete_clean_summary(self):
        line = "test_one (test_example.Suite) ... ok\n"
        clean = line + "\n------\nRan 1 test in 0.023s\n\nOK\n"
        for key in ("acceptance", "replica", "tool-controls"):
            self.assertTrue(matrix.complete_suite(key, clean))
            self.assertTrue(matrix.complete_suite(key, clean.replace("... ok", "... logging\nok") + "buffered\n"))
            for bad in (line, clean + clean, clean.replace("OK", ""), clean.replace("OK", "OK (skipped=1)"),
                        clean.replace("OK", "OK (expected failures=1)"), clean.replace("1 test", "2 tests"),
                        clean.replace("... ok", "..."), clean.replace("1 test", "0 tests")):
                with self.subTest(key=key, log=bad):
                    self.assertFalse(matrix.complete_suite(key, bad))

    def test_cpp_requires_complete_suite_coverage(self):
        def log(names):
            lines = [f"{n}/{len(names)} Test #{n}: {name} .... Passed 0.01 sec" for n, name in enumerate(names, 1)]
            return "\n".join(lines + [f"100% tests passed out of {len(names)}"])

        summary = log(sorted(matrix.CPP_REQUIRED))
        self.assertTrue(matrix.complete_suite("cpp", summary))
        self.assertFalse(matrix.complete_suite("cpp", log(["exchange_recovery", "md_replay"])))
        self.assertFalse(matrix.complete_suite("cpp", summary.replace("book_unit", "other")))
        self.assertFalse(matrix.complete_suite("cpp", summary.replace("out of 20", "out of 1")))
        self.assertFalse(matrix.complete_suite("cpp", summary.replace("0.01", "1.2.3")))
        for bad in ("***Skipped", "***Not Run (Disabled)", "1: [doctest] test cases: 1 | 1 skipped"):
            self.assertFalse(matrix.complete_suite("cpp", bad + "\n" + summary))
        self.assertFalse(matrix.complete_suite("cpp", "100% tests passed out of 0"))

    def test_cpp_requires_complete_observation_and_matching_pass(self):
        for row in matrix.load():
            if row["suite"] != "cpp":
                continue
            test, message = matrix.CPP_EVIDENCE[row["test_path"]]
            result = f" 2/20 Test  #2: {test} ........   Passed    0.01 sec"
            log = f"2: {message}\n{result}"
            self.assertEqual(matrix.verify_check(row, log), "VERIFIED_SIM")
            for bad in (row["check"], message, f"2: failed {message}\n{result}", log.replace("#2", "#3"),
                        log.replace("Passed", "Failed"), log.replace(test, "other"), log + f"\n2: {message}",
                        log.replace("105/105", "104/105").replace("27 kills", "0 kills")):
                with self.subTest(log=bad), self.assertRaises(ValueError):
                    matrix.verify_check(row, bad)


class CertificationEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = self.root / "build/mvp/journey.example"
        self.run.mkdir(parents=True)
        self.golden = matrix.read(matrix.GOLDEN)
        mark = bytes(16) + (51).to_bytes(8, "little") + bytes.fromhex(self.golden["journal_hash"]) + bytes(8)
        self.journal = {"durable.mark": mark, "0000000000000000.journal": b"synthetic"}
        self.golden["market"]["journal_files"] = {k: matrix.digest(v) for k, v in self.journal.items()}
        self.witness = dict(label=matrix.LABEL, seed=self.golden["seed"],
                            journal_hash=self.golden["journal_hash"], state_hash=matrix.identity(self.golden))
        self.message = "Verified " + matrix.encode(self.witness).decode() + " in build/mvp/journey.example"
        matrix.write(self.run / "verified.json", self.witness)
        for name in ("first", "repeat"):
            state = self.run.joinpath(name, "state.json")
            state.parent.mkdir()
            matrix.write(state, self.golden)
        root = patch.object(matrix, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_observed_state_and_witness_must_agree(self):
        self.assertEqual(matrix.observed_journey(self.message, set(), self.golden), self.witness["state_hash"])
        for name in ("first", "repeat"):
            state = self.run.joinpath(name, "state.json")
            state.write_bytes(matrix.encode(dict(self.golden, seed=0)))
            with self.assertRaisesRegex(ValueError, "state differs"):
                matrix.observed_journey(self.message, set(), self.golden)
            state.write_bytes(matrix.encode(self.golden))
        (self.run / "verified.json").write_bytes(matrix.encode(dict(self.witness, journal_hash="0"*64)))
        with self.assertRaisesRegex(ValueError, "witness mismatch"):
            matrix.observed_journey(self.message, set(), self.golden)

    def test_missing_duplicate_wrong_and_reused_witness(self):
        for message in ("successful exit", self.message + "\n" + self.message,
                        self.message.replace(self.witness["state_hash"], "0"*64),
                        self.message.replace("journey.example", "../../other")):
            with self.subTest(message=message), self.assertRaises(ValueError):
                matrix.observed_journey(message, set(), self.golden)
        with self.assertRaisesRegex(ValueError, "reused"):
            matrix.observed_journey(self.message, {self.run}, self.golden)

    def campaign(self):
        self.crash = self.run.with_name("crash.example")
        results = [dict(kill=point, durable_record=seq, recovered_records=51,
                        journal_hash=self.witness["journal_hash"], state_hash=self.witness["state_hash"])
                   for point, seq in BOUNDARIES]
        for name in ["reference", *(point for point, seq in BOUNDARIES)]:
            journal = self.crash.joinpath(name, "broker/journal")
            journal.mkdir(parents=True)
            self.crash.joinpath(name, "state.json").write_bytes(matrix.encode(self.golden))
            for filename, data in self.journal.items():
                journal.joinpath(filename).write_bytes(data)
        witness = dict(label=matrix.LABEL, seed=self.golden["seed"], crashes=results)
        matrix.write(self.crash.joinpath("verified.json"), witness)
        lines = [f"{point} durable {seq} restored 51" for point, seq in BOUNDARIES]
        return "\n".join([*lines, "Verified crash campaign in build/mvp/crash.example"])

    def test_fresh_and_complete_crash_log_required(self):
        log = self.campaign()
        state_hash = self.witness["state_hash"]
        matrix.observed_crashes(log, set(), self.golden, state_hash)
        for bad in ("done", log.split("\n", 1)[1], log + "\n" + log,
                    log.replace("after-sync-6", "before-sync-6"), log.replace("durable 27", "durable 26"),
                    log.replace("restored 51", "restored 50"), log.replace("crash.example", "../other")):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                matrix.observed_crashes(bad, set(), self.golden, state_hash)
        with self.assertRaisesRegex(ValueError, "reused"):
            matrix.observed_crashes(log, {self.crash}, self.golden, state_hash)

    def test_crash_witness_requires_each_boundary_and_both_hashes(self):
        log = self.campaign()
        path = self.crash.joinpath("verified.json")
        expected = matrix.read(path)
        rows = expected["crashes"]
        changes = [dict(seed=0), dict(label="OTHER"), dict(crashes=rows[:-1]),
                   dict(crashes=[rows[1], *rows[1:]]), dict(crashes=rows[::-1])]
        for edit in (dict(durable_record=True), dict(durable_record=2), dict(recovered_records=50),
                     dict(journal_hash="0"*64), dict(state_hash="0"*64)):
            changes.append(dict(crashes=[dict(rows[0], **edit), *rows[1:]]))
        for change in changes:
            path.write_bytes(matrix.encode(dict(expected, **change)))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "witness mismatch"):
                matrix.observed_crashes(log, set(), self.golden, self.witness["state_hash"])

    def test_crash_artifacts_must_match_verified_journey(self):
        log = self.campaign()
        for name in ["reference", *(point for point, seq in BOUNDARIES)]:
            for filename in ("state.json", "broker/journal/durable.mark", "broker/journal/0000000000000000.journal"):
                path = self.crash.joinpath(name, filename)
                original = path.read_bytes()
                path.write_bytes(b"{}")
                with self.subTest(path=path), self.assertRaises(ValueError):
                    matrix.observed_crashes(log, set(), self.golden, self.witness["state_hash"])
                path.write_bytes(original)
        mark = self.crash.joinpath("after-mark-51/broker/journal/durable.mark")
        mark.unlink()
        mark.symlink_to(self.crash.joinpath("reference/broker/journal/durable.mark"))
        with self.assertRaisesRegex(ValueError, "invalid recovery file"):
            matrix.observed_crashes(log, set(), self.golden, self.witness["state_hash"])

    def test_pinned_mark_must_include_final_record_and_journal_hash(self):
        self.campaign()
        directory = self.crash.joinpath("after-mark-51")
        mark = self.journal["durable.mark"]
        for bad in (mark[:-1], mark[:16] + bytes(8) + mark[24:], mark[:24] + bytes(32) + mark[56:]):
            directory.joinpath("broker/journal/durable.mark").write_bytes(bad)
            self.golden["market"]["journal_files"]["durable.mark"] = matrix.digest(bad)
            with self.assertRaisesRegex(ValueError, "bad final mark"):
                matrix.restored_journal(directory, self.golden)

    def test_changed_inputs_or_log_prevent_publication(self):
        # Run only the report assembly with a synthetic subprocess. Use private
        # copies so changes cannot affect another certification in progress.
        copies = {}
        for name in ("PROFILE", "GOLDEN", "SPEC", "MATRIX"):
            path = getattr(matrix, name)
            copies[name] = self.root.joinpath(path.name)
            copies[name].write_bytes(path.read_bytes())
        copies["GOLDEN"].write_bytes(matrix.encode(self.golden))
        initial = self.root / "pending"
        self.run.rename(initial)

        def run(cmd, *, stdout, **kwargs):
            if cmd == "journey":
                initial.rename(self.run)
                stdout.write(self.message.encode())
            elif cmd == "crashes":
                stdout.write(self.campaign().encode())
            else:
                if key == "campaign":
                    self.crash.joinpath("verified.json").write_bytes(b"{}")
                else:
                    path = Path(stdout.name).with_name("journey.log") if key == "log" else copies[key]
                    path.write_bytes(path.read_bytes() + b"\n")
                stdout.write(b"done")
            return matrix.subprocess.CompletedProcess(cmd, 0)

        with patch.multiple(matrix, **copies), patch.dict(os.environ, ONEMARKET_ENV="SIM"), \
                patch.object(matrix, "validate", return_value=[]), patch.object(matrix.os, "umask"), \
                patch.object(matrix, "commands", return_value={k: k for k in ("journey", "crashes", "load")}), \
                patch.object(matrix.subprocess, "run", side_effect=run), patch("builtins.print"):
            for key in (*copies, "log", "campaign"):
                reason = "witness mismatch" if key == "campaign" else "changed during run"
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, reason):
                    matrix.certify()
                self.run.rename(initial)
                self.crash.rename(self.root.joinpath(key))
                self.assertFalse(list(self.root.rglob("report.json")))
