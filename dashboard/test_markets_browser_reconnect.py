"""Offline checks of the browser reconnect harness. No listener or browser."""
import asyncio
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote

if __package__:
    from . import markets_browser_reconnect as harness
else:
    import dashboard.markets_browser_reconnect as harness


class BrowserReconnect(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            cls.tape = harness.server.market_stream.project(harness.server.market.build_market())

    async def test_explicit_loopback_and_sim_required(self):
        with patch.object(harness.server, "_listen", side_effect=AssertionError("unexpected listener")):
            for mode, flag in [("DEV", "1"), ("SIM", "0")]:
                with patch.dict(os.environ, ONEMARKET_ENV=mode, ONEMARKET_TEST_LOOPBACK=flag):
                    with self.assertRaises(ValueError):
                        await harness.run()

    async def test_real_prefix_totals_and_missing_or_changed_observations(self):
        paths = ["/stream", "/stream?after=241"]
        rows = harness.expected(self.tape)
        self.assertEqual(rows[-1], [242, "Playing", "Recoveries 1", "", False,
                                    "1,701,230", "180,369,341.50", "125.75", "1,710"])
        harness.check(self.tape, paths, rows)
        for missing in range(len(rows)):
            with self.assertRaises(ValueError):
                harness.check(self.tape, paths, rows[:missing] + rows[missing+1:])
        with self.assertRaises(ValueError):
            harness.check(self.tape, ["/stream", "/stream?after=240"], rows)
        rows[3][-1] = "1,710"  # Future candle leaked while verifying a snapshot.
        with self.assertRaises(ValueError):
            harness.check(self.tape, paths, rows)

    async def test_interruption_only_on_first_stream_and_result_navigation(self):
        result = asyncio.get_running_loop().create_future()
        page = b"<body><script>let viewer=true;</script></body>"
        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            site = harness.probe(result)(8766, self.tape, page)
        self.assertIn(site.prefix, site.page)
        self.assertEqual(site.policy.count("'sha256-"), 2)
        received, closed = [], []

        async def consume(viewer, conn, start, messages):
            for msg in messages:
                received.append(msg)

        async def close(code, reason):
            closed.append(code)

        with patch.object(harness.server._Viewer, "_play", consume):
            for path in ["/stream", "/stream?after=241"]:
                peer = SimpleNamespace(request=SimpleNamespace(path=path), close=close)
                await site._play(peer, 240, iter([241, 242]))
        self.assertEqual((received, closed), ([241, 241, 242], [1012]))
        rows = harness.expected(self.tape)
        request = SimpleNamespace(path=site.prefix + quote(json.dumps(rows)))
        with patch.object(harness.server._Viewer, "request", return_value=SimpleNamespace(status_code=404)):
            site.request(None, request)
        tape, paths, payload = result.result()
        harness.check(tape, paths, json.loads(payload))
