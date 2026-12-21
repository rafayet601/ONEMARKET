"""Pairing, timestamp and executable checks for the 100-maker probe."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare_book as bench


class BookComparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.old, self.new = Path(temp.name) / "old", Path(temp.name) / "new"
        self.old.write_bytes(b"old")
        self.new.write_bytes(b"new")
        cpp = self.old.parent / "cpp"
        replace = patch.object(bench, "CPP", cpp)
        replace.start()
        self.addCleanup(replace.stop)
        self.commands = cpp.parent / "compile_commands.json"
        self.commands.write_text('[{"file":"/bench/book_probe.cpp","command":"c++ -O3 probe"}]')
        self.pin = bench.digest(b"old")
        self.trace = b"".join(f"{i*1000} {i*1000+10} {i*1000+(41 if i%200<100 else 83)}\n".encode()
                              for i in range(bench.COUNT))

    def test_pair_order_and_independent_times(self):
        with patch.object(bench, "CASES", (("match", 1_000_000, 1),)), \
                patch.object(bench, "host", return_value=dict(compiler="c++", compile_command="c++ -O3")), \
                patch.object(bench.subprocess, "check_output", return_value=self.trace) as execute:
            report = bench.compare(self.old, self.new, 2)
            self.assertEqual(report["builds"]["baseline"], dict(sha256=self.pin, status="unavailable"))
            self.assertEqual([c.args[0][0].name for c in execute.call_args_list], ["old", "new", "new", "old"])
            for call in execute.call_args_list:
                self.assertTrue(call.kwargs["input"].endswith(b" 1000000 1 match\n"))
            self.assertEqual([r["pair"] for r in report["trials"]], [1, 1, 2, 2])
            for r in report["trials"]:
                self.assertEqual(r["completed"], 4000)
                self.assertEqual(r["first_total_ns"], 31 * 2000)
                self.assertEqual(r["second_total_ns"], 73 * 2000)
                self.assertEqual(r["second_service_ns"]["p99"], 73)
                self.assertEqual(r["response_ns"]["p99"], 83)
                self.assertEqual(r["wait_ns"]["max"], 10)
                self.assertEqual(r["trace_sha256"], bench.digest(self.trace))

    def test_compiler_records_follow_the_executables(self):
        saved = self.old.parent / "saved book"
        with patch.object(bench, "host", return_value=dict(compiler="v1", compile_command="c++ -O3 book")):
            bench.save_baseline(self.old, saved)
            with self.assertRaises(FileExistsError):
                bench.save_baseline(self.new, saved)
        self.assertEqual(saved.read_bytes(), b"old")
        self.commands.write_text('[{"file":"/bench/book_probe.cpp","command":"c++ -O2 probe"}]')
        with patch.object(bench, "CASES", ()), \
                patch.object(bench, "host", return_value=dict(compiler="v2", compile_command="c++ -O2 book")):
            builds = bench.compare(saved, self.new, 2)["builds"]
            for key, version, flag in (("baseline", "v1", "-O3"), ("candidate", "v2", "-O2")):
                self.assertEqual(builds[key]["compiler"], version)
                self.assertEqual(builds[key]["compile_command"], f"c++ {flag} book")
                self.assertEqual(builds[key]["probe_compile_command"], f"c++ {flag} probe")
            saved.write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "mismatched baseline metadata"):
                bench.compare(saved, self.new, 2)

    def test_refuse_unbalanced_identical_missing_shifted_and_replaced(self):
        for count in [0, 3, 102]:
            with self.assertRaisesRegex(ValueError, "even number"):
                bench.compare(self.old, self.new, count)
        with self.assertRaisesRegex(ValueError, "identical"):
            bench.compare(self.old, self.old, 2)
        for bad in (self.trace.split(b"\n", 1)[1:], [b"9" + self.trace], [self.trace.replace(b"0 10 41\n", b"0 50 41\n")]):
            with patch.object(bench.subprocess, "check_output", return_value=bad[0]), self.assertRaises(ValueError):
                bench.run(self.old, self.pin, b"", 1_000_000, 1)

        def changed(*args, **kwargs):
            self.old.write_bytes(b"drift")
            return self.trace

        with patch.object(bench.subprocess, "check_output", side_effect=changed) as execute:
            for stage in ("during", "before"):
                with self.assertRaisesRegex(ValueError, stage):
                    bench.run(self.old, self.pin, b"", 1_000_000, 1)
            execute.assert_called_once()
