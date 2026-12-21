"""Real HTTP parsing and concurrent SIM admission using connected sockets."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPResponse
from io import StringIO
import json
import os
from select import select
import socket
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import developer_api as api, read_server
    from .sandbox_access import Access
else:
    import developer_api as api
    import read_server
    from sandbox_access import Access


PATH = "/api/v1/quotes?symbols=NEXA,ORBT&at=255"
LAST_LINE = b"\r\n"


def headers(key=None):
    auth = "" if key is None else "Authorization: Bearer " + key + "\r\n"
    return (f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1:8767\r\n" + auth).encode()


class ReaderServer(TestCase):
    @classmethod
    def setUpClass(cls):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        cls.addClassCleanup(env.stop)
        cls.replay = api.Replay.build()

    def server(self, access=None):
        server = read_server.HTTPServer((api.HOST, api.PORT), api.handler(self.replay, access),
                                        bind_and_activate=False)
        server.server_port = api.PORT
        self.addCleanup(server.server_close)
        return server

    def connect(self, server, message=b""):
        client, peer = socket.socketpair()
        self.addCleanup(client.close)
        client.settimeout(5)
        if message:
            client.sendall(message)
        server.process_request(peer, (api.HOST, 12345))
        return client

    def reply(self, client):
        with HTTPResponse(client) as response:
            response.begin()
            self.assertEqual(response.getheader("Connection"), "close")
            result = response.status, json.loads(response.read())
        self.assertEqual(client.recv(1), b"")
        return result

    def counts(self, server, **expected):
        stats = server.stats()
        self.assertTrue(all(type(n) is int and n >= 0 for n in stats.values()))
        self.assertEqual(stats["admitted"], sum(stats[k] for k in (
            "active", "completed", "timed_out", "errors", "interrupted", "disconnected")))
        self.assertLessEqual(stats["peak"], 4)
        for name, count in expected.items():
            self.assertEqual(stats[name], count, stats)

    def test_partial_request_allows_parallel_read_and_only_one_get_per_connection(self):
        access = Access(limit=2)
        start = headers(access.issue())
        server = self.server(access)
        first = self.connect(server, start)
        complete = start + LAST_LINE
        other = self.connect(server, complete + complete)
        self.assertEqual(self.reply(other), self.replay.respond(PATH))
        self.counts(server, active=1, peak=2, completed=1)
        first.sendall(LAST_LINE)
        self.assertEqual(self.reply(first), self.replay.respond(PATH))
        self.assertEqual(self.reply(self.connect(server, complete))[0], 429)
        self.counts(server, admitted=3, active=0, completed=3, refused=0)

    def test_saturation_and_unterminated_headers_do_not_consume_quota(self):
        access = Access(limit=1)
        start = headers(access.issue())
        server = self.server(access)
        clients = [self.connect(server, start) for _ in range(4)]
        self.assertEqual(self.connect(server).recv(1), b"")
        self.counts(server, admitted=4, active=4, peak=4, refused=1)
        # All required header values are present but there is no empty line.
        clients[0].shutdown(socket.SHUT_WR)
        self.assertEqual(clients[0].recv(1), b"")
        self.assertEqual(self.reply(self.connect(server, start + LAST_LINE)), self.replay.respond(PATH))
        for client in clients[1:]:
            client.sendall(LAST_LINE)
            self.assertEqual(self.reply(client)[0], 429)
        self.counts(server, active=0, peak=4, disconnected=1, completed=4, refused=1)

    def test_workers_share_one_quota(self):
        access = Access(limit=2)
        server = self.server(access)
        start = headers(access.issue())
        clients = [self.connect(server, start) for _ in range(4)]
        for client in clients:
            client.sendall(LAST_LINE)
        self.assertCountEqual([self.reply(c)[0] for c in clients], [200, 200, 429, 429])
        self.counts(server, completed=4, refused=0, active=0)

    def test_rotation_expiry_and_revocation_apply_to_connections_already_open(self):
        now = 0
        access = Access(monotonic_ns=lambda: now)
        server = self.server(access)
        first = self.connect(server, headers(access.issue()))
        next_key = access.issue()
        first.sendall(LAST_LINE)
        self.assertEqual(self.reply(first)[0], 401)
        second = self.connect(server, headers(next_key))
        now = 3_600_000_000_000
        second.sendall(LAST_LINE)
        self.assertEqual(self.reply(second)[0], 401)
        third = self.connect(server, headers(access.issue()))
        access.revoke()
        third.sendall(LAST_LINE)
        self.assertEqual(self.reply(third)[0], 401)
        self.counts(server, active=0, completed=3)

    def test_deferred_request_does_not_consume_quota_after_buffering_headers(self):
        access = Access(limit=1)
        request = headers(access.issue()) + LAST_LINE
        server = self.server(access)
        handler = server.RequestHandlerClass
        dispatch = handler.do_GET
        now = 0

        def delayed(reader):
            nonlocal now
            now += read_server.DEADLINE_SECONDS * 1_000_000_000
            dispatch(reader)

        with patch.object(read_server, "monotonic_ns", lambda: now), patch.object(handler, "do_GET", delayed):
            self.assertEqual(self.connect(server, request).recv(1), b"")
        self.counts(server, timed_out=1, active=0)
        self.assertEqual(self.reply(self.connect(server, request)), self.replay.respond(PATH))

    def test_trickling_bytes_cannot_extend_deadline_or_authorize_partial_headers(self):
        access = Access(limit=1)
        server = self.server(access)
        start = headers(access.issue())
        with patch.object(read_server, "DEADLINE_SECONDS", 0.25):
            slow = self.connect(server, start + b"X-Slow: ")
        # Send another byte every 25 ms, well inside the handler's idle timeout.
        for _ in range(60):
            if select([slow], [], [], 0.025)[0]:
                break
            try:
                slow.sendall(b"x")
            except ConnectionError:
                break
        else:
            self.fail("The header read outlived its absolute deadline")
        try:
            self.assertEqual(slow.recv(1), b"")
        except ConnectionResetError:
            pass  # A final byte can race with the deadline.
        self.counts(server, admitted=1, timed_out=1, active=0, errors=0)
        self.assertEqual(self.reply(self.connect(server, start + LAST_LINE))[0], 200)

    def test_worker_start_failure_closes_the_socket_and_joins_partial_pool(self):
        started = []
        start = Thread.start

        def limited(thread):
            if len(started) == 2:
                raise RuntimeError("thread limit")
            start(thread)
            started.append(thread)

        with patch.object(Thread, "start", limited), \
                patch.object(read_server.HTTPServer, "server_close", autospec=True,
                             side_effect=read_server.HTTPServer.server_close) as close:
            with self.assertRaisesRegex(RuntimeError, "thread limit"):
                self.server()
        self.assertEqual(len(started), 2)
        self.assertFalse(any(t.is_alive() for t in started))
        self.assertEqual(close.call_args.args[0].fileno(), -1)

    def test_full_capacity_does_not_need_any_new_threads_after_start(self):
        server = self.server()
        with patch.object(Thread, "start", side_effect=RuntimeError("thread limit")) as start:
            clients = [self.connect(server, headers()) for _ in range(read_server.MAX_READERS)]
            for client in clients:
                client.sendall(LAST_LINE)
                self.assertEqual(self.reply(client), self.replay.respond(PATH))
            start.assert_not_called()
        self.counts(server, active=0, peak=read_server.MAX_READERS, errors=0,
                    completed=read_server.MAX_READERS)

    def test_handler_and_submit_failure_release_capacity_without_request_logs(self):
        access = Access()
        private = access.issue()
        server = self.server(access)
        message = headers(private) + LAST_LINE
        log = StringIO()
        with redirect_stderr(log), redirect_stdout(log):
            with patch.object(server._pool, "submit", side_effect=RuntimeError(private)):
                self.assertEqual(self.connect(server).recv(1), b"")
            with patch.object(self.replay, "respond", side_effect=ValueError(private)):
                self.assertEqual(self.connect(server, message).recv(1), b"")
            self.assertEqual(self.reply(self.connect(server, message)), self.replay.respond(PATH))
        self.assertEqual(log.getvalue(), "")
        self.counts(server, active=0, errors=2, completed=1)
        snapshot = server.stats()
        snapshot["errors"] = 0
        self.counts(server, errors=2)

    def test_shutdown_interrupts_incomplete_reads_and_denies_new_work(self):
        server = self.server()
        with patch.object(read_server, "DEADLINE_SECONDS", 30):
            clients = [self.connect(server, headers()) for _ in range(4)]
        server.shutdown()
        self.counts(server, active=0, interrupted=4, completed=0, errors=0, timed_out=0)
        self.assertEqual(self.connect(server).recv(1), b"")
        self.counts(server, refused=1)
        server.server_close()
        self.assertEqual(server.fileno(), -1)
        for client in clients:
            try:
                self.assertEqual(client.recv(1), b"")
            except ConnectionResetError:
                pass

    def test_close_racing_submission_joins_without_admitting_more(self):
        server = self.server()
        inside, release = Event(), Event()
        submit = server._pool.submit

        def delayed(*args):
            inside.set()
            if not release.wait(5):
                raise RuntimeError("Submission was never released")
            return submit(*args)

        client, peer = socket.socketpair()
        self.addCleanup(client.close)
        with patch.object(server._pool, "submit", side_effect=delayed), ThreadPoolExecutor(2) as workers:
            start = workers.submit(server.process_request, peer, (api.HOST, 12345))
            self.assertTrue(inside.wait(5))
            stop = workers.submit(server.server_close)
            release.set()
            start.result(timeout=5)
            stop.result(timeout=5)
        self.counts(server, active=0, admitted=1, interrupted=1)
        self.assertEqual(self.connect(server).recv(1), b"")
        self.counts(server, refused=1)

    def test_shutdown_joins_the_serving_loop_and_interrupts_pending_io(self):
        server = self.server()
        self.assertIs(api.HTTPServer, read_server.HTTPServer)
        # Give the real selector a readable descriptor and return a connected
        # peer instead of calling accept(). No TCP listener is required.
        trigger, ready = socket.socketpair()
        client, peer = socket.socketpair()
        for sock in (trigger, ready, client, peer):
            sock.settimeout(5)
            self.addCleanup(sock.close)

        def accept():
            ready.recv(1)
            return peer, (api.HOST, 12345)

        with patch.object(server, "fileno", ready.fileno), patch.object(server, "get_request", accept), \
                ThreadPoolExecutor(1) as workers:
            loop = workers.submit(server.serve_forever, 0.01)
            try:
                pending = self.connect(server)
                client.sendall(headers() + LAST_LINE)
                trigger.sendall(b"*")
                self.assertEqual(self.reply(client), self.replay.respond(PATH))
            finally:
                server.shutdown()
            loop.result(timeout=5)
        self.counts(server, active=0, completed=1, interrupted=1)
        self.assertEqual(pending.recv(1), b"")
