"""Disconnect real local byte streams without relying on a network listener."""
from contextlib import contextmanager
from http.client import HTTPResponse
import os
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import practice as api
    from .test_practice import market, ticket
else:
    import practice as api
    from test_practice import market, ticket


class Transport(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "store"

    @contextmanager
    def desk(self):
        with api.Store(self.root) as store, api.Practice(market(), streaming=True, store=store) as desk:
            desk.start()
            self.handler = api._handler(b"SIM", desk)
            yield desk

    def post(self, route, payload, session_id=None, keys=(), disconnect=False, partial=False):
        # An anonymous socket pair exercises the production HTTP parser and
        # actual disconnects. Only the accepted address and port are fixtures.
        body = api._encode(payload)
        header = ("POST /api/" + route + " HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n"
                  "Origin: http://127.0.0.1:8765\r\nContent-Type: application/json\r\n"
                  f"Content-Length: {len(body)}\r\n")
        if session_id:
            header += f"X-Practice-Session: {session_id}\r\n"
        for key in keys:
            header += f"Idempotency-Key: {key}\r\n"
        writer, peer = socket.socketpair()
        with writer, peer:
            writer.settimeout(5)
            writer.sendall((header + "\r\n").encode() + (body[:-1] if partial else body))
            writer.shutdown(socket.SHUT_WR)
            if disconnect:
                writer.close()
            try:
                self.handler(peer, (api.HOST, 12345), SimpleNamespace(server_port=8765))
            except (BrokenPipeError, ConnectionResetError):
                if disconnect:
                    return
                raise
            if disconnect:
                return
            with HTTPResponse(writer) as response:
                response.begin()
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return response.status, api._decode(response.read())

    def test_disconnect_after_request_and_late_receipt_do_not_duplicate_fill(self):
        with self.desk() as desk:
            sid = desk.session_id
            order = ticket(desk.current(), "lost", price_ticks=1005, qty_units=360)
            self.post("order", order, sid, ["lost"], disconnect=True)
            expected = desk.current()
            self.assertEqual(expected["orders"][0]["filled_units"], 350)
        with self.desk() as desk:
            code, recovered = self.post("order", order, sid, ["lost"])
            self.assertEqual((code, recovered["head"], recovered["sequence"]), (200, expected["head"], 2))
            self.assertTrue(recovered["retained"])
            self.assertEqual(recovered["trades"], expected["trades"])
            stop = dict(action="HALT", head=recovered["head"])
            self.post("order", stop, sid, ["HALT/" + stop["head"]], disconnect=True)
        with self.desk() as desk:
            code, current = self.post("session", {})
            self.assertEqual(code, 200)
            self.assertTrue(current["halted"])
            self.assertEqual(current["account"]["held_minor"], 0)
            self.assertEqual(current["trades"], expected["trades"])
            self.assertEqual(current["sequence"], 3)
            code, late = self.post("order", order, sid, ["lost"])
            self.assertEqual(code, 200)
            self.assertEqual(late.pop("prior_receipt"), dict(head=expected["head"], sequence=2,
                                                              decision=expected["decision"]))
            self.assertEqual(late, current)
            self.assertEqual(self.post("order", dict(order, qty_units=10), sid, ["lost"])[0], 409)
            self.assertEqual(self.post("order", ticket(current, "new"), sid, ["new"])[0], 409)
            self.assertEqual(len(desk._records), 3)

    def test_truncated_duplicate_missing_and_conflicting_keys_never_post(self):
        with self.desk() as desk:
            initial, sid = desk.current(), desk.session_id
            order = ticket(initial, "limit")
            for keys in ([], ["other"], ["limit", "limit"]):
                self.assertEqual(self.post("order", order, sid, keys)[0], 400)
            self.assertEqual(self.post("order", order, sid, ["limit"], partial=True)[0], 400)
            self.assertEqual(desk.current(), initial)
            code, result = self.post("order", order, sid, ["limit"])
            self.assertEqual(code, 200)
            self.assertEqual(self.post("order", ticket(result, "limit"), sid, ["limit"])[0], 409)
            self.assertEqual(self.post("order", ticket(result, "limit", qty_units=30), sid, ["limit"])[0], 409)
            self.assertEqual(len(desk._records), 2)

    def test_duplicate_reset_after_lost_reply_cannot_reset_new_generation(self):
        with self.desk() as desk:
            old = desk.session_id
            request = dict(head=desk.current()["head"])
            key = "RESET/" + request["head"]
            self.assertEqual(self.post("reset", request, old)[0], 400)
            self.post("reset", request, old, [key], disconnect=True)
            new = desk.session_id
            self.assertNotEqual(new, old)
        with self.desk() as desk:
            self.assertEqual(desk.session_id, new)
            self.assertEqual(self.post("reset", request, old, [key])[0], 409)
            self.assertEqual(self.post("session", {})[1]["session_id"], new)
            self.assertEqual(len([p for p in self.root.iterdir() if p.is_dir()]), 2)

    def test_storage_uncertainty_is_visible_and_prevents_retry(self):
        with self.desk() as desk:
            sid = desk.session_id
            order = ticket(desk.current(), "hold")
            with patch.object(desk._store, "commit", side_effect=OSError("disk")):
                code, error = self.post("order", order, sid, ["hold"])
            self.assertEqual(code, 503)
            self.assertTrue(error["storage_fenced"])
            self.assertEqual(self.post("order", order, sid, ["hold"])[0], 503)
            self.assertEqual(self.post("session", {})[0], 503)
        with self.desk() as desk:
            self.assertEqual(desk.current()["orders"], [])
