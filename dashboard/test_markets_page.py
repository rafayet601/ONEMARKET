"""The market viewer is a self-contained, non-trading page."""
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import patch

if __package__:
    from . import browser_check, market, market_stream, markets_page
else:
    import browser_check
    import market
    import market_stream
    import markets_page


class Viewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            cls.source = market.build_market()
            cls.tape = market_stream.project(cls.source)

    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def unpack(self, page):
        self.assertNotIn("/api/", page)
        self.assertNotIn("session_id", page)
        self.assertNotIn("<form", page)
        self.assertNotIn("__MARKETS_", page)
        return json.loads(page.split('id="markets-data" type="application/json">')[1].split("</script>")[0])

    def test_offline_projection_and_browser_assertions(self):
        raw = markets_page.render_offline(self.source)
        self.assertEqual(raw, markets_page.render_offline(self.source))
        self.assertIn(b"connect-src 'none'", raw)
        data = self.unpack(raw.decode())
        self.assertEqual(data["tape"], self.tape)
        self.assertEqual(data["mode"], "offline")
        self.assertNotIn("endpoint", data)
        self.assertEqual(browser_check.markets_document(raw.decode()).count("<iframe "), 5)
        passed = "<body>PASS markets 1440,1024,768,390,320</body>"
        browser_check.check(passed, markets=True)
        with self.assertRaises(ValueError):
            browser_check.check(passed)
        for err in ("", "<body>PASS markets 1440</body>", "<body>FAIL</body>"):
            with self.assertRaises(ValueError):
                browser_check.check(err, markets=True)

    def test_socket_has_no_future_frames_or_unbound_endpoint(self):
        raw = markets_page.render_socket(8766, self.tape).decode()
        self.assertIn("connect-src ws://127.0.0.1:8766/stream;", raw)
        data = self.unpack(raw)
        self.assertEqual(set(data), {"endpoint", "mode", "pin"})
        self.assertEqual(data["mode"], "socket")
        self.assertEqual(data["endpoint"], "ws://127.0.0.1:8766/stream")
        expected = [sha256(json.dumps(f, separators=(",", ":")).encode()).hexdigest() for f in self.tape["frames"]]
        self.assertEqual(data["pin"]["frames"], expected)
        for port in (True, "8766", 0, -1, 65536):
            with self.assertRaises(ValueError):
                markets_page.render_socket(port, self.tape)
        with self.assertRaises(ValueError):
            markets_page.render_socket(8766, dict(self.tape, head="0"*64))

    def test_no_other_environment_may_publish(self):
        for env in ("", "PROD", "DEV", "VENDOR-CERT"):
            with patch.dict(os.environ, ONEMARKET_ENV=env), self.assertRaises(ValueError):
                markets_page.render_offline(self.source)
            with patch.dict(os.environ, ONEMARKET_ENV=env), self.assertRaises(ValueError):
                markets_page.render_socket(8766, self.tape)
