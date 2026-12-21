"""Reopen retained single-writer practice through the real SIM controller."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import practice as api, recovery
    from .test_practice import market, ticket
else:
    import practice as api
    import recovery
    from test_practice import market, ticket


class Retained(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "desk"
        self.path = self.root / "session.json"

    @contextmanager
    def desk(self, streaming=True, quotes=None):
        with api.Store(self.root) as store, api.Practice(quotes or market(), streaming=streaming, store=store) as desk:
            yield desk

    def refused(self, quotes=None):
        before = self.path.read_bytes()
        with self.desk(quotes=quotes) as desk:
            with self.assertRaisesRegex(api.PracticeError, "failed verification"):
                desk.start()
            self.assertTrue(desk._fenced)
            self.assertIsNone(desk._worker)
            with self.assertRaisesRegex(api.PracticeError, "Storage uncertain"):
                desk.reset()
        self.assertEqual(self.path.read_bytes(), before)

    def seed(self):
        with self.desk() as desk:
            first = desk.start()
            order = ticket(first, "sweep", price_ticks=1005, qty_units=360)
            bought = desk.order(order)
            return desk._folder, order, bought

    def test_pointer_changed_while_open_refuses_refresh_retry_reset_and_new_writes(self):
        with self.desk() as desk:
            first = desk.start()
            stale = self.path.read_bytes()
            order = ticket(first, "sweep", price_ticks=1005, qty_units=360)
            bought = desk.order(order)
            self.path.write_bytes(stale)
            for action in (desk.current, lambda: desk.order(order), desk.reset,
                           lambda: desk.order(ticket(bought, "another"))):
                with self.assertRaises(api.PracticeError) as err:
                    action()
                self.assertEqual(err.exception.status, 503)
            self.assertTrue(desk._fenced)
            self.assertIsNone(desk._worker)
            self.assertEqual(stale, self.path.read_bytes())
        self.refused()

    def test_reopen_partial_and_release_both_lanes_with_one_cancel(self):
        folder, order, bought = self.seed()
        with self.desk(streaming=False) as desk:
            with self.assertRaisesRegex(api.PracticeError, "Resume"):
                desk.reset()
            self.assertEqual(desk.start(), bought)
            retained = self.path.read_bytes()
            self.assertEqual(desk.order(order), bought)
            self.assertEqual(self.path.read_bytes(), retained)
            sell = desk.order(ticket(bought, "sell", action="SELL", instrument_id=123457, qty_units=50))
            self.assertEqual(sell["account"]["reserved"], [0, 50, 0, 0, 0])
            self.assertEqual(sell["account"]["held_minor"], 10050)
            sid = desk.session_id
        with self.desk() as desk:
            self.assertEqual(desk.start(), sell)
            self.assertEqual(desk.session_id, sid)
            batch = dict(head=sell["head"], action="CANCEL_ALL")
            after = desk.order(batch)
            self.assertEqual(after["account"], dict(sell["account"], held_minor=0, reserved=[0]*5))
            self.assertEqual(after["trades"], bought["trades"])
        with self.desk() as desk:
            self.assertEqual(desk.start(), after)
            self.assertEqual(desk.order(batch), after)
            self.assertEqual(len(list((folder / "archive").glob("*.json"))), 4)
            reopened = desk.reset_at({"head": after["head"]})
            self.assertNotEqual(desk.session_id, sid)
            self.assertNotEqual(folder, desk._folder)
            self.assertTrue((folder / "archive" / "00000004.json").is_file())
        with self.desk() as desk:
            self.assertEqual(desk.start(), reopened)
            self.assertEqual(reopened["orders"], [])

    def test_unpublished_intent_cannot_be_replaced_or_discarded(self):
        with self.desk() as desk:
            first = desk.start()
            order = ticket(first)
            with patch.object(desk, "_run", side_effect=TimeoutError):
                with self.assertRaisesRegex(api.PracticeError, "Receipt unavailable"):
                    desk.order(order)
        with self.desk() as desk:
            self.assertEqual(desk.start(), dict(first, pending=order))
            with self.assertRaisesRegex(api.PracticeError, "pending"):
                desk.reset_at({"head": first["head"]})
            for change in [dict(order, key="changed"), dict(order, qty_units=20), dict(head=first["head"], action="HALT")]:
                with self.assertRaisesRegex(api.PracticeError, "pending"):
                    desk.order(change)
            final = desk.order(order)
            self.assertEqual(final["account"]["held_minor"], 10000)
        with self.desk() as desk:
            self.assertEqual(desk.start(), final)

    def test_intent_sync_failure_prevents_any_submission(self):
        with self.desk() as desk:
            opened = desk.start()
            with patch.object(desk._store, "commit", side_effect=OSError("sync")), patch.object(desk, "_run") as run:
                with self.assertRaises(api.PracticeError):
                    desk.order(ticket(opened))
                run.assert_not_called()
            self.assertTrue(desk._fenced)
            with self.assertRaisesRegex(api.PracticeError, "Storage uncertain"):
                desk.current()
        with self.desk() as desk:
            self.assertEqual(desk.start(), opened)

    def test_confirmation_fails_on_each_side_of_pointer_replace(self):
        for replaced in (False, True):
            with self.subTest(replaced=replaced), self.desk() as desk:
                desk.start()
                initial = desk.reset()
                order = ticket(initial, price_ticks=1005, qty_units=360)
                commit = desk._store.commit

                def fail(raw):
                    if api._decode(raw)["data"]["pending"] is not None:
                        return commit(raw)
                    if replaced:
                        commit(raw)
                    raise OSError("uncertain directory sync")

                with patch.object(desk._store, "commit", side_effect=fail):
                    with self.assertRaises(api.PracticeError):
                        desk.order(order)
                self.assertTrue(desk._fenced)
                self.assertIsNone(desk._worker)
                with self.assertRaisesRegex(api.PracticeError, "Storage uncertain"):
                    desk.order(order)
            with self.desk() as desk:
                restored = desk.start()
                self.assertEqual(restored["orders"][0]["filled_units"], 350)
                self.assertEqual(restored["account"]["held_minor"], 10050)
                self.assertEqual(desk.order(order), restored)
                self.assertEqual(len(desk._records), 2)

    def test_failed_previous_worker_close_cannot_publish_reset(self):
        with self.desk() as desk:
            before = desk.order(ticket(desk.start()))
            original = self.path.read_bytes()
            with patch.object(desk._worker, "close", side_effect=OSError("wait failed")):
                with self.assertRaises(api.PracticeError):
                    desk.reset()
            self.assertEqual(self.path.read_bytes(), original)
        with self.desk() as desk:
            self.assertEqual(desk.start(), before)

    def test_wrong_market_pointer_checksum_and_receipt_binding(self):
        _, _, bought = self.seed()
        self.refused(dict(market(), source="changed-market"))
        original = self.path.read_bytes()
        data = api._decode(original)["data"]
        for raw in (original+b" ", original.replace(b'"sequence":2', b'"sequence":1'), b'{"data":{}, "data":{}}'):
            self.path.write_bytes(raw)
            self.refused()
        for change in (dict(sequence=True), dict(last=None), dict(last=dict(data["last"], key="new")),
                       dict(head="f"*64), dict(pending=ticket(bought, account="MAKER")), dict(generation="../")):
            updated = dict(data, **change)
            self.path.write_bytes(api._encode(dict(data=updated, sha256=sha256(api._encode(updated)).hexdigest())))
            self.refused()
        self.path.write_bytes(original)
        with self.desk() as desk:
            self.assertEqual(desk.start(), bought)

    def test_truncation_and_unannounced_or_inconsistent_suffix(self):
        folder, _, bought = self.seed()
        before = self.path.read_bytes()
        with self.desk() as desk:
            desk.start()
            desk.order(ticket(bought, "next"))
        after = self.path.read_bytes()
        self.path.write_bytes(before)
        self.refused()
        data = api._decode(before)["data"]
        data["pending"] = ticket(bought, "different")
        self.path.write_bytes(api._encode(dict(data=data, sha256=sha256(api._encode(data)).hexdigest())))
        self.refused()
        self.path.write_bytes(after)
        (folder / "archive" / "00000003.json").unlink()
        self.refused()

    def test_real_replay_refuses_forged_cash_even_with_rehashed_pointer(self):
        folder, _, _ = self.seed()
        path = folder / "archive" / "00000002.json"
        record = api._decode(path.read_bytes())
        record["accounts"][-1]["cash_minor"] += 1
        raw = api._encode(record)
        path.write_bytes(raw)
        data = api._decode(self.path.read_bytes())["data"]
        data["head"] = sha256(raw).hexdigest()
        self.path.write_bytes(api._encode(dict(data=data, sha256=sha256(api._encode(data)).hexdigest())))
        self.refused()

    def test_orphaned_writer_blocks_inspection_until_unlock(self):
        folder, _, bought = self.seed()
        fd = os.open(folder / "archive", os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with patch.object(api, "CONTROLLER_TIMEOUT", 0):
                self.refused()
            with self.desk() as desk:
                def release(_):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                with patch.object(recovery.time, "sleep", side_effect=release) as retry:
                    self.assertEqual(desk.start(), bought)
                    retry.assert_called_once()
        finally:
            os.close(fd)
