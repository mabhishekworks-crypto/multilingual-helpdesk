"""In-memory sliding-window rate limiter for public endpoints.

Used by the ticket form (POST /submit) and staff sign-in (POST /login).

Design
  * Keyed by client address. Each key keeps the timestamps of its recent hits.
  * Sign-in counts only FAILED attempts, so a correct password is never blocked
    by earlier typos, and a brute-force attempt is slowed down.
  * State lives in this process. A server restart clears it, which is acceptable
    for a single-process demonstration. It is not a distributed limit.

Limits are set with environment variables (defaults shown):
  RATE_LIMIT_SUBMIT_PER_MINUTE=60
  RATE_LIMIT_LOGIN_FAILURES_PER_MINUTE=20
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:  # type hint only; keeps this module free of a runtime FastAPI dependency
    from fastapi import Request


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, q: deque[float], now: float) -> None:
        while q and now - q[0] >= self.window:
            q.popleft()

    def retry_after(self, key: str) -> float:
        """Seconds until `key` may hit again; 0.0 if it may hit now. Does not record a hit."""
        now = self._clock()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return 0.0
            self._prune(q, now)
            if len(q) < self.limit:
                return 0.0
            return max(0.0, self.window - (now - q[0]))

    def hit(self, key: str) -> None:
        """Record one hit for `key`."""
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            self._prune(q, now)
            q.append(now)
            if len(self._hits) > 10_000:          # keep memory bounded
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                    del self._hits[k]

    def check(self, key: str) -> float:
        """Record a hit if allowed. Returns 0.0 when allowed, else seconds to wait."""
        wait = self.retry_after(key)
        if wait == 0.0:
            self.hit(key)
        return wait


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if value >= 1 else default


SUBMIT_LIMITER = RateLimiter(_env_int("RATE_LIMIT_SUBMIT_PER_MINUTE", 60))
LOGIN_FAILURE_LIMITER = RateLimiter(_env_int("RATE_LIMIT_LOGIN_FAILURES_PER_MINUTE", 20))


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"
