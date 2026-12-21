"""Pre-build checks of bounded historical replay. No engine or database required."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "replayctl"))
import replayctl as ctl

FIX = ctl.ROOT / "tests/fixtures/md"
USER = "sim-analyst"
HISTORY = (FIX / "expected.ndjson").read_bytes()
ROWS = HISTORY.splitlines(keepends=True)
META = json.loads((FIX / "expected.json").read_bytes())


def state(seq):
    scope = {k: META[k] for k in ("label", "source", "business_date", "instrument_id", "rule_set_id")}
    return ctl.canonical(dict(scope, last_local_seq=seq, closed=seq == len(ROWS)))


class ReplayStream(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "history"
        self.directory.mkdir()
        self.manifest = self.directory / "manifest.json"
        self.snapshot = self.directory / "snapshot.json"
        self.ticks = self.directory / "ticks.ndjson"
        self.ticks.write_bytes(HISTORY)
        self.snapshot.write_bytes(state(META["snapshot_seq"]))
        self.pin = self.publish()

    def publish(self, **updates):
        # Stand-in for the C++ book. The real archive's feed bytes and
        # history digest are used unchanged unless testing bad input.
        meta = dict(META, state_hash=ctl.digest(state(len(ROWS))),
                    snapshot_hash=ctl.digest(state(META["snapshot_seq"])))
        raw = ctl.canonical({**meta, **updates})
        self.manifest.write_bytes(raw)
        return ctl.digest(raw)

    def refused(self, **kwargs):
        with patch.object(ctl, "reconstruct") as run:
            with self.assertRaises(ValueError):
                ctl.replay(self.directory, self.pin, USER, **kwargs)
            run.assert_not_called()

    def test_prefix_and_full_replay_send_only_verified_lines_to_stdin(self):
        for end in (1, 3, len(ROWS)):
            def engine(cmd, *, stdin):
                self.assertEqual(cmd[2], "replay" if end == len(ROWS) else "checkpoint")
                self.assertEqual(stdin.tell(), 0)
                self.assertEqual(list(stdin), ROWS[:end])
                return state(end) + b"\n"

            with self.subTest(end=end), patch.object(ctl.subprocess, "check_output", side_effect=engine) as run:
                result = ctl.replay(self.directory, self.pin, USER, at=end)
                self.assertTrue(run.call_args.kwargs["stdin"].closed)
                self.assertEqual(result, dict(book=json.loads(state(end)), state_hash=ctl.digest(state(end)),
                                              live_valid=False))

    def test_recovery_never_reopens_history_or_checkpoint_after_verification(self):
        cut = META["snapshot_seq"]

        def engine(cmd, *, stdin):
            self.ticks.write_bytes(b"replaced")
            self.snapshot.write_bytes(b"replaced")
            self.assertEqual(cmd[2], "recover")
            self.assertEqual(Path(cmd[3]).read_bytes(), state(cut))
            self.assertEqual(cmd[4], ctl.digest(state(cut)))
            self.assertEqual(list(stdin), ROWS[cut:])
            return state(len(ROWS))

        with patch.object(ctl.subprocess, "check_output", side_effect=engine) as run:
            ctl.replay(self.directory, self.pin, USER, recover=True)
            self.assertFalse(Path(run.call_args.args[0][3]).exists())

    def test_subscribers_get_a_rewindable_copy_from_one_bounded_pass(self):
        meta = ctl.read_manifest(self.directory, self.pin, USER)
        archive_file = ctl._archive_file
        reads = []

        @contextmanager
        def bounded(path, limit):
            self.assertEqual((path, limit), (self.ticks, ctl.MAX_HISTORY))
            with archive_file(path, limit) as stream:
                class Reader:
                    def readline(self, size):
                        reads.append(size)
                        return stream.readline(size)
                yield Reader()

        with patch.object(ctl, "_archive_file", bounded), ctl.verified_history(self.directory, meta) as ticks:
            self.assertEqual(reads, [ctl.MAX_LINE + 1] * (len(ROWS) + 1))
            self.assertEqual(list(ticks), ROWS)
            ticks.seek(0)
            self.assertEqual(list(ticks), ROWS)
        self.assertTrue(ticks.closed)

    def test_unused_tail_and_recovery_prefix_are_hashed(self):
        # Still valid canonical events. Only the full history digest detects this change.
        for index, options in [(0, dict(recover=True)), (len(ROWS)-1, dict(at=1))]:
            changed = json.loads(ROWS[index])
            changed["event_id"] = json.loads(ROWS[2])["event_id"]
            rows = ROWS.copy()
            rows[index] = ctl.canonical(changed) + b"\n"
            self.ticks.write_bytes(b"".join(rows))
            self.refused(**options)

    def test_even_repinned_malformed_history_is_never_dispatched(self):
        first, last = ROWS[0], ROWS[-1]
        for index, bad in [
            (0, b"{}\n"), (0, b"{\n"), (0, b"x" * ctl.MAX_LINE + b"\n"), (0, first[:-1] + b"\r\n"),
            (0, first.replace(b"1010", b"1011")), (0, first.replace(b"1010", b"1e3")),
            (0, first.replace(b'"source_seq":1', b'"source_seq":true')),
            (0, first.replace(b'"source_seq":1', b'"source_seq":1,"source_seq":1')),
            (0, first.replace(b"123456", b"999999")), (0, first.replace(b"md-", b"aa-")),
            (1, first), (1, ROWS[2]), (-1, last[:-1]), (-1, last.replace(b"CLOSE", b"TRADE")),
            (-1, b""), (-1, last + last),
        ]:
            with self.subTest(index=index, bad=bad[:40]):
                rows = ROWS.copy()
                rows[index] = bad
                raw = b"".join(rows)
                self.ticks.write_bytes(raw)
                self.pin = self.publish(history_hash=ctl.digest(raw))
                self.refused(**(dict(at=1) if index == -1 else dict(recover=True)))

    def test_scope_pin_count_and_position_guards(self):
        for options in (dict(at=0), dict(at=True), dict(at=len(ROWS)+1), dict(at=1, recover=True)):
            self.refused(**options)
        with patch.dict(os.environ, ONEMARKET_ENV="PROD"):
            self.refused()
        with self.assertRaises(ValueError):
            ctl.read_manifest(self.directory, self.pin, "outsider")
        self.pin = "0" * 64
        self.refused()
        for update in (dict(schema="other"), dict(instrument_id=999999), dict(label="EXTERNAL"),
                       dict(ticks=0), dict(ticks=True), dict(ticks=ctl.MAX_TICKS+1), dict(ticks=len(ROWS)+1),
                       dict(snapshot_seq=-1), dict(snapshot_seq=len(ROWS)), dict(snapshot_seq=True)):
            with self.subTest(update=update):
                self.pin = self.publish(**update)
                self.refused(at=1)

    def test_symlinks_nonregular_and_oversized_files_are_refused(self):
        link = self.directory.parent / "alias"
        link.symlink_to(self.directory)
        with self.assertRaises(ValueError):
            ctl.read_manifest(link, self.pin, USER)
        for member in (self.manifest, self.ticks, self.snapshot):
            saved = member.with_suffix(".saved")
            member.rename(saved)
            member.symlink_to(saved)
            self.refused(recover=True)
            member.unlink()
            member.mkdir()
            self.refused(recover=True)
            member.rmdir()
            saved.rename(member)
        with self.ticks.open("wb") as stream:
            stream.truncate(ctl.MAX_HISTORY + 1)
        self.refused(at=1)

    def test_bad_snapshot_and_bad_terminal_state_are_refused(self):
        self.snapshot.write_bytes(b"damaged")
        self.refused(recover=True)
        with patch.object(ctl, "reconstruct", return_value=state(1)), self.assertRaisesRegex(ValueError, "state"):
            ctl.replay(self.directory, self.pin, USER)

    def test_warehouse_remains_independent_of_file_history(self):
        self.ticks.unlink()
        with patch.object(ctl, "warehouse", return_value=HISTORY), \
                patch.object(ctl.subprocess, "check_output", return_value=state(len(ROWS))) as run:
            ctl.replay(self.directory, self.pin, USER, clickhouse=True)
            self.assertEqual(run.call_args.kwargs, dict(input=HISTORY))
        with patch.object(ctl, "warehouse", return_value=HISTORY + ROWS[0]):
            self.refused(clickhouse=True)
