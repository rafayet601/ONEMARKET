"""In-process sandbox admission checks with a controlled monotonic clock."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from .sandbox_access import Access, AccessError
else:
    from sandbox_access import Access, AccessError


SECOND = 1_000_000_000


class SandboxAccess(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        self.now = 125 * SECOND + 123
        self.access = Access(limit=2, monotonic_ns=lambda: self.now)
        self.key = self.access.issue()
        self.headers = ["Bearer " + self.key]

    def denied(self, headers, retry=None):
        with self.assertRaises(AccessError) as caught:
            self.access.authorize(headers)
        error = caught.exception
        expected = (401, "invalid_key") if retry is None else (429, "rate_limited")
        self.assertEqual((error.status, error.code), expected)
        self.assertEqual(error.args, (error.code,))
        self.assertEqual(error.retry_after, retry)
        if retry is not None:
            self.assertIs(type(error.retry_after), int)

    def test_only_digest_retained_and_no_shared_keys(self):
        self.assertTrue(self.key.startswith("om_sim_") and len(self.key) == 71)
        self.assertTrue(self.access._digest == sha256(self.key.encode("ascii")).digest())
        self.assertFalse(self.key in repr(vars(self.access)))
        other = Access()
        with self.assertRaises(AccessError):
            other.authorize(self.headers)
        other.issue()
        with self.assertRaises(AccessError):
            other.authorize(self.headers)
        self.assertIsNone(self.access.authorize(self.headers))

    def test_exact_bearer_and_invalid_values_do_not_charge_quota(self):
        value = self.headers[0]
        wrong = value[:-1] + ("0" if value[-1] != "0" else "1")
        for headers in (None, [], value, (value,), [None], [value.encode()], [value, value], ["", value],
                        [value + ", " + value], [self.key], [wrong], [value[:-1]], ["bearer " + self.key],
                        ["Bearer  " + self.key], [" " + value], [value + " "], [value + "\r\n"], [value + "é"]):
            self.denied(headers)
        self.assertIsNone(self.access.authorize(self.headers))
        self.assertIsNone(self.access.authorize(self.headers))
        self.denied([wrong])
        self.denied(self.headers, retry=60)

    def test_rolling_window_and_retry_round_up(self):
        self.access.authorize(self.headers)
        self.now += 10 * SECOND
        self.access.authorize(self.headers)
        self.denied(self.headers, retry=50)
        self.now += 50 * SECOND - 1
        self.denied(self.headers, retry=1)
        self.now += 1
        self.access.authorize(self.headers)
        self.denied(self.headers, retry=10)
        self.now += 10 * SECOND
        self.access.authorize(self.headers)
        self.denied(self.headers, retry=50)

    def test_rotation_and_revocation_reset_quota(self):
        self.access.authorize(self.headers)
        self.access.authorize(self.headers)
        self.denied(self.headers, retry=60)
        replacement = ["Bearer " + self.access.issue()]
        self.denied(self.headers)
        self.assertIsNone(self.access.authorize(replacement))
        self.access.revoke()
        self.access.revoke()
        self.denied(replacement)
        self.denied(self.headers)
        self.assertIsNone(self.access.authorize(["Bearer " + self.access.issue()]))

    def test_expiry_has_priority_over_quota_and_cannot_slide(self):
        self.now += 3600 * SECOND - 1
        self.access.authorize(self.headers)
        self.access.authorize(self.headers)
        self.denied(self.headers, retry=60)
        self.now += 1
        self.denied(self.headers)
        self.assertIsNone(self.access._digest)
        self.now += 3600 * SECOND
        self.denied(self.headers)
        self.assertIsNone(self.access.authorize(["Bearer " + self.access.issue()]))

    def test_default_limit_and_concurrent_admission(self):
        self.access = Access(monotonic_ns=lambda: self.now)
        headers = ["Bearer " + self.access.issue()]
        for _ in range(59):
            self.access.authorize(headers)
        ready = Barrier(8, timeout=10)

        def admit(_):
            ready.wait()
            try:
                return self.access.authorize(headers)
            except AccessError as error:
                return error.status, error.retry_after

        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(admit, range(8)))
        self.assertCountEqual(results, [None] + [(429, 60)] * 7)
        self.now += 60 * SECOND
        self.assertIsNone(self.access.authorize(headers))

    def test_sim_only_and_no_implicit_reactivation(self):
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"):
            with self.assertRaises(ValueError):
                Access()
            with self.assertRaises(ValueError):
                self.access.issue()
            self.denied(self.headers)
        self.denied(self.headers)
        self.assertIsNone(self.access.authorize(["Bearer " + self.access.issue()]))

    def test_invalid_quota_or_clock(self):
        for limit in (0, -1, True, None, "60"):
            with self.assertRaises(ValueError):
                Access(limit=limit)
        with self.assertRaises(ValueError):
            Access(monotonic_ns=None)
