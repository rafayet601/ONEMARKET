"""Real C++ historical replay, isolated slow-reader and UI evidence checks."""
import copy
import json
import os
import subprocess
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import evidence, feed
    from .test_evidence import source
else:
    import evidence
    import feed
    from test_evidence import source

ctl = feed.ctl
channel = feed.subscribers


class Subscribers(TestCase):
    @classmethod
    def setUpClass(cls):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        cls.addClassCleanup(env.stop)
        cls.journey = source()
        cls.projection = evidence.load_journey(cls.journey)
        cls.folder = cls.journey / "first/history"
        cls.pin = cls.projection["exchange"]["manifest_hash"]
        cls.meta = ctl.read_manifest(cls.folder, cls.pin, feed.PRINCIPAL)

    def test_stall_at_every_nonempty_prefix_and_exact_recovery(self):
        first = feed.build(self.journey, self.projection)
        self.assertEqual(first, feed.build(self.journey, self.projection))
        self.assertFalse(first["live_valid"])
        self.assertEqual(first["checkpoint"], 10)
        self.assertEqual(first["frames"][9]["hash"], self.meta["snapshot_hash"])
        self.assertEqual(first["frames"][3]["bids"], [[900, 100]])
        self.assertEqual(first["frames"][3]["asks"], [[1100, 10]])
        self.assertEqual(first["frames"][3]["volume"], 60)
        self.assertEqual(first["frames"][4]["volume"], 70)
        self.assertEqual(len(first["gaps"]), 20)
        for lost, probe in enumerate(first["gaps"], 2):
            self.assertEqual(probe["missing"], lost)
            self.assertEqual(probe["refused"], 22-lost)
            if lost < 21:
                self.assertEqual(probe["detected_at"], lost+1)
                self.assertEqual(probe["detected"], dict(next=lost, buffered=1, gapped=True, live_valid=False))
                self.assertEqual(probe["late"], dict(next=lost+2, buffered=0, gapped=True, live_valid=False))
            else:
                self.assertIsNone(probe["detected_at"])
                self.assertIsNone(probe["detected"])
                self.assertIsNone(probe["late"])
        result = first["frames"][-1]
        self.assertEqual(result, dict(bids=[], asks=[], trades=2, volume=70, hash=self.meta["state_hash"]))

    def test_independent_packet_loss_at_every_position_including_first_and_close(self):
        with ctl.verified_history(self.folder, self.meta) as stream:
            ticks = list(stream)
        self.assertEqual(len(ticks), 21)
        for i in range(len(ticks)):
            with self.subTest(missing=i+1):
                result = subprocess.run([ctl.BIN / "md_reconstructor/md-reconstructor", ctl.PACK, "observe"],
                                        input=b"".join(ticks[:i]+ticks[i+1:]), capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"INVALID: GAP", result.stderr)
                rows = [json.loads(line) for line in result.stdout.splitlines()]
                self.assertEqual(len(rows), len(ticks)-1)
                for j, row in enumerate(rows):
                    self.assertEqual(row, dict(next=min(j+2, i+1), gapped=j>=i,
                                              buffered=max(0, j-i+1), live_valid=False))

    def test_only_the_trusted_historical_grant_can_start_a_reader(self):
        with patch.object(channel, "distribute") as dispatch:
            for pin, user in [(self.pin, "sim-analyst"), ("0"*64, feed.PRINCIPAL)]:
                with self.assertRaises(ValueError):
                    channel.exercise(self.folder, pin, user)
            with patch.dict(os.environ, ONEMARKET_ENV="PROD"), self.assertRaisesRegex(ValueError, "SIM required"):
                channel.exercise(self.folder, self.pin, feed.PRINCIPAL)
            dispatch.assert_not_called()

    def test_no_recovery_credit_for_wrong_book_or_live_flag(self):
        true = ctl.replay(self.folder, self.pin, feed.PRINCIPAL, recover=True)
        for field, wrong in (("live_valid", True), ("state_hash", "0"*64), ("book", dict(true["book"], closed=False))):
            with patch.object(ctl, "replay", return_value=dict(true, **{field: wrong})):
                with self.assertRaisesRegex(ValueError, "recovery diverged"):
                    channel.exercise(self.folder, self.pin, feed.PRINCIPAL)

    def test_display_depth_must_match_independent_reader(self):
        bad = copy.deepcopy(self.projection)
        bad["trading"]["ticks"][0]["qty_units"] += 10
        with self.assertRaisesRegex(ValueError, "depth does not reconcile"):
            feed.build(self.journey, bad)

    def test_reject_invalid_buffers_and_latch_even_after_consumption(self):
        for invalid in (True, 0, -1, 513, None):
            with self.assertRaises(ValueError):
                channel.Delivery(invalid)
        q = channel.Delivery(2)
        for bad in (b"unframed", b"x"*2048+b"\n", 1):
            with self.assertRaises(ValueError):
                q.offer(bad)
        self.assertTrue(q.offer(b"one\n"))
        self.assertTrue(q.offer(b"two\n"))
        self.assertFalse(q.offer(b"three\n"))
        self.assertEqual(q.pop(), b"one\n")
        self.assertFalse(q.offer(b"four\n"))
        self.assertEqual(q.pop(), b"two\n")
        self.assertEqual((q.lost, q.offered, q.refused, len(q.queue)), (3, 4, 2, 0))
        with self.assertRaisesRegex(ValueError, "capacity smaller"):
            channel.exercise(self.folder, self.pin, feed.PRINCIPAL, 21)
