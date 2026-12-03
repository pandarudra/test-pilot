"""Sliding-window counters, in process.

ponytail: one process only (like the job runner). A second API worker would have its own counters, so limits become
per worker; move to Redis or the database when you run more than one.
"""

import time
from collections import defaultdict, deque

_MAX_KEYS = 10_000


class Limiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str, window: float, now: float) -> deque[float]:
        q = self._hits[key]
        while q and q[0] <= now - window:
            q.popleft()
        return q

    def count(self, key: str, window: float) -> int:
        return len(self._recent(key, window, time.monotonic()))

    def hit(self, key: str, limit: int, window: float) -> bool:
        """Record one event; False (and not recorded) if `key` already used up `limit` events in the last `window` seconds."""
        now = time.monotonic()
        if len(self._hits) > _MAX_KEYS:
            self.prune(window, now)
        q = self._recent(key, window, now)
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def record(self, key: str, window: float) -> None:
        now = time.monotonic()
        self._recent(key, window, now).append(now)

    def prune(self, window: float, now: float | None = None) -> None:
        now = now or time.monotonic()
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - window]:
            del self._hits[k]

    def reset(self) -> None:
        self._hits.clear()


# Failed token authentications per client address; successful requests per token.
failures = Limiter()
usage = Limiter()
