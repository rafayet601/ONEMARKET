"""Optional one-key admission control for a local SIM replay server."""
from collections import deque
from hashlib import sha256
from hmac import compare_digest
import os
import re
import secrets
from threading import Lock
import time


DEFAULT_LIMIT = 60
WINDOW_SECONDS = 60
LIFETIME_SECONDS = 3600
_SECOND = 1_000_000_000
_AUTHORIZATION = re.compile(r"Bearer (om_sim_[0-9a-f]{64})")


class AccessError(Exception):
    def __init__(self, retry_after=None):
        self.retry_after = retry_after
        self.status, self.code = (401, "invalid_key") if retry_after is None else (429, "rate_limited")
        super().__init__(self.code)


def _require_sim():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise ValueError("Sandbox access requires ONEMARKET_ENV=SIM.")


class Access:
    """A server owns one instance. Rotation replaces its key and quota atomically."""

    def __init__(self, *, limit=DEFAULT_LIMIT, monotonic_ns=time.monotonic_ns):
        _require_sim()
        if type(limit) is not int or limit < 1 or not callable(monotonic_ns):
            raise ValueError("Invalid sandbox quota or clock.")
        self._limit = limit
        self._clock = monotonic_ns
        self._lock = Lock()
        self._digest = None
        self._expires = 0
        self._admissions = deque()

    def issue(self):
        with self._lock:
            _require_sim()
            key = "om_sim_" + secrets.token_hex(32)
            self._expires = self._clock() + LIFETIME_SECONDS * _SECOND
            self._digest = sha256(key.encode("ascii")).digest()
            self._admissions.clear()
            return key

    def _clear(self):
        self._digest = None
        self._expires = 0
        self._admissions.clear()

    def revoke(self):
        with self._lock:
            self._clear()

    def authorize(self, headers):
        """Return None on admission. Pass all Authorization values without joining."""
        with self._lock:
            now = self._clock()
            if os.environ.get("ONEMARKET_ENV") != "SIM" or now >= self._expires:
                self._clear()
            if (self._digest is None or type(headers) is not list or len(headers) != 1
                    or type(headers[0]) is not str):
                raise AccessError()
            match = _AUTHORIZATION.fullmatch(headers[0])
            if not match or not compare_digest(sha256(match[1].encode("ascii")).digest(), self._digest):
                raise AccessError()

            cutoff = now - WINDOW_SECONDS * _SECOND
            while self._admissions and self._admissions[0] <= cutoff:
                self._admissions.popleft()
            if len(self._admissions) >= self._limit:
                # The first admission expires strictly after now. Round up even for 1 ns.
                remaining = self._admissions[0] - cutoff
                raise AccessError((remaining + _SECOND - 1) // _SECOND)
            self._admissions.append(now)
