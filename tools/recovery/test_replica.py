"""Exercise independent local processes against real completed exchange journals."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SCRIPT = HERE / "replica.py"
SIM = PROJECT / "build/release/cpp/exchange_sim/exchange-sim"
FIX = PROJECT / "tests/fixtures/sim"
ENV = dict(os.environ, ONEMARKET_ENV="SIM")


class ReplicaDrill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.journals = []
        cls.reports = {}
        for symbol in (123456, 123457):
            scenario = json.loads((FIX / "session.json").read_bytes())
            scenario["instrument_id"] = symbol
            path = cls.base / str(symbol)
            source = cls.base / f"{symbol}.json"
            source.write_text(json.dumps(scenario))
            cls.reports[symbol] = subprocess.check_output(
                [SIM, "run", source, FIX / "syn-book.r1.json", path, "--events"], env=ENV)
            cls.journals.extend(["--journal", f"{symbol}={path}"])

    def setUp(self):
        root = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(root.cleanup)
        self.root = Path(root.name) / "witness and replicas"

    def command(self, action, *args):
        return [sys.executable, SCRIPT, action, self.root, *map(str, args)]

    def call(self, *args):
        return json.loads(subprocess.check_output(self.command(*args), env=ENV, timeout=15))

    def refuse(self, *args, env=ENV):
        result = subprocess.run(self.command(*args), capture_output=True, env=env, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"replica drill refused", result.stderr)
        self.assertEqual(result.stdout, b"")

    def publish(self, previous=None):
        extra = ["--previous", previous] if previous else []
        return self.call("publish", "primary", 1, *self.journals, *extra)["pin"]

    def test_recover_without_primary_and_fence_after_failback(self):
        pin = self.publish()
        self.refuse("promote", "standby", 1, pin)
        self.call("replicate", pin)
        self.call("replicate", pin)
        self.refuse("promote", "standby", 1, "0"*64)
        self.refuse("promote", "primary", 1, pin)
        (self.root / "primary").rename(self.root / "offline")
        target = self.call("promote", "standby", 1, pin)
        self.assertEqual((target["writer"], target["term"]), ("standby", 2))
        for symbol, report in self.reports.items():
            result = subprocess.check_output(self.command("replay", "standby", pin, symbol), env=ENV)
            self.assertEqual(result, report)
        self.refuse("replay", "standby", pin, 11)
        self.refuse("publish", "primary", 1, "--previous", pin, *self.journals)
        newer = self.call("publish", "standby", 2, "--previous", pin, *self.journals)
        self.assertEqual(newer["generation"], 2)
        self.call("replicate", newer["pin"])
        again = self.call("promote", "primary", 2, newer["pin"])
        self.assertEqual(again["term"], 3)
        self.refuse("publish", "primary", 1, "--previous", newer["pin"], *self.journals)

    def test_lag_and_symbol_coverage(self):
        first = self.publish()
        self.call("replicate", first)
        self.refuse("publish", "primary", 1, "--previous", first, *self.journals[:2])
        second = self.publish(first)
        self.assertNotEqual(first, second)
        self.refuse("promote", "standby", 1, first)
        self.refuse("promote", "standby", 1, second)
        self.refuse("replicate", first)
        self.refuse("publish", "primary", 1, "--previous", first, *self.journals)
        self.assertEqual(self.call("verify", "primary", second)["pin"], second)

    def test_no_false_success_on_corruption(self):
        pin = self.publish()
        self.call("replicate", pin)
        journal = self.root / "standby" / pin / "123456"
        snapshot = next(journal.glob("*.omsnap"))
        snapshot.write_bytes(b"broken snapshot")
        self.refuse("promote", "standby", 1, pin)
        self.refuse("replicate", pin)
        # Even the unaffected instrument cannot be published from a partial bundle.
        snapshot.unlink()
        self.refuse("replay", "standby", pin, 123457)
        (journal / "durable.mark").write_bytes(b"")
        self.refuse("verify", "standby", pin)
        self.assertEqual(self.call("status")["term"], 1)
        (self.root / "witness.json").write_bytes(b"{}")
        self.refuse("publish", "primary", 1, *self.journals)
        self.refuse("promote", "standby", 1, pin)

    def test_reject_bad_routes_and_environment(self):
        self.refuse("publish", "primary", 1, *self.journals, env=dict(ENV, ONEMARKET_ENV="PROD"))
        self.assertFalse(self.root.exists())
        self.refuse("publish", "primary", 1, "--journal", f"32={self.base / '123456'}")
        self.refuse("publish", "primary", 1, "--journal", f"../32={self.base / '123456'}")
        self.refuse("publish", "primary", 1, *self.journals, *self.journals)
        self.assertIsNone(self.call("status")["pin"])
        self.assertTrue(self.publish())

    def test_racing_promotion_and_old_writer_are_serialized(self):
        pin = self.publish()
        self.call("replicate", pin)
        commands = [self.command("promote", "standby", 1, pin),
                    self.command("publish", "primary", 1, "--previous", pin, *self.journals)]
        processes = [subprocess.Popen(c, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                     for c in commands]
        results = [p.communicate(timeout=15) for p in processes]
        self.assertEqual(sorted(p.returncode for p in processes), [0, 1])
        winner = self.call("status")
        self.assertEqual([json.loads(out) for out, _ in results if out], [winner])
        self.assertIn((winner["term"], winner["generation"]), [(1, 2), (2, 1)])
        self.call("verify", winner["writer"], winner["pin"])

    def test_failed_write_keeps_committed_bundle_and_fence(self):
        pin = self.publish()
        script = """
import errno, replica, sys
def fail(*args):
    raise OSError(errno.ENOSPC, "injected disk full")
replica.create_file = fail
try:
    replica.transact(replica.parse())
except OSError as err:
    if err.errno == errno.ENOSPC:
        sys.exit(7)
    raise
"""
        def fault(*args):
            result = subprocess.run([sys.executable, "-c", script, *self.command(*args)[2:]],
                                    cwd=HERE, env=ENV, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(self.call("verify", "primary", pin)["term"], 1)

        fault("publish", "primary", 1, "--previous", pin, *self.journals)
        fault("replicate", pin)
        self.refuse("promote", "standby", 1, pin)
        self.call("replicate", pin)
        fault("promote", "standby", 1, pin)

    def kill(self, method, when, *args):
        # The fault exists only in this subprocess, never in the shipped CLI.
        script = '''
import os, signal, sys
import replica
method, when = sys.argv[1:3]
del sys.argv[1:3]
original = getattr(os, method)
def crash(*args):
    if when == "after":
        original(*args)
    os.kill(os.getpid(), signal.SIGKILL)
setattr(os, method, crash)
replica.transact(replica.parse())
'''
        result = subprocess.run([sys.executable, "-c", script, method, when,
                                 *self.command(*args)[2:]], cwd=HERE,
                                env=ENV, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, -signal.SIGKILL, result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_crash_boundaries(self):
        pin = self.publish()
        self.kill("rename", "before", "replicate", pin)
        self.refuse("promote", "standby", 1, pin)
        self.kill("rename", "after", "replicate", pin)
        self.call("replicate", pin)
        self.kill("replace", "before", "publish", "primary", 1,
                  "--previous", pin, *self.journals)
        self.assertEqual(self.call("status")["pin"], pin)
        self.kill("replace", "before", "promote", "standby", 1, pin)
        self.assertEqual(self.call("status")["term"], 1)
        self.kill("replace", "after", "promote", "standby", 1, pin)
        self.assertEqual(self.call("verify", "standby", pin)["term"], 2)
        self.refuse("publish", "primary", 1, "--previous", pin, *self.journals)
