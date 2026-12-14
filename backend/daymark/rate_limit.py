from collections import OrderedDict
from hashlib import sha256
from math import ceil
from threading import Lock
from time import monotonic


class IntegrationRateLimit:
    """Bound per-process traffic to bearer-token endpoints before database authentication."""

    def __init__(self):
        self.buckets = OrderedDict()
        self.lock = Lock()

    def check_recovery(self, email):
        with self.lock:
            return self._take(("recovery", sha256(email.encode()).digest()), 1, monotonic())

    def check_login(self, peer):
        with self.lock:
            current = monotonic()
            return self._take(("login", peer), 12, current) or self._take(("login-total",), 60, current)

    def check(self, peer, bearer):
        current = monotonic()
        has_bearer = bearer.lower().startswith("bearer ") and 7 < len(bearer) <= 200
        with self.lock:
            retry = self._take(("peer", peer), 600 if has_bearer else 60, current)
            if retry or not has_bearer:
                return retry
            digest = sha256(bearer[7:].encode()).digest()
            return self._take(("credential", digest), 120, current)

    def _take(self, key, limit, current):
        if key not in self.buckets and len(self.buckets) >= 4096:
            self.buckets.popitem(last=False)
        count, reset = self.buckets.get(key, (0, current + 60))
        if current >= reset:
            count, reset = 0, current + 60
        self.buckets[key] = (count + 1, reset)
        self.buckets.move_to_end(key)
        return ceil(reset - current) if count >= limit else 0
