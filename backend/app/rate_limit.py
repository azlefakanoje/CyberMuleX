"""In-process sliding-window rate limiter for sign-in endpoints.

State lives in memory of one API process: it resets on restart and is not shared between instances or
workers (the Render service runs one uvicorn process). The database-backed account lockout in
app/auth_service.py is the control that persists.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional

MAX_TRACKED_KEYS = 50_000  # bound memory under a flood of distinct keys


@dataclass(frozen=True)
class LimitResult:
    allowed: bool
    retry_after: int  # seconds until another attempt is allowed (0 when allowed)
    newly_blocked: bool  # True only for the first rejected attempt of a blocking period (audit once)


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = {}
        self._blocked_notified: Dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, window: float, now: float) -> Deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= MAX_TRACKED_KEYS:
                self._evict(now)
            hits = self._hits[key] = deque()
        while hits and hits[0] <= now - window:
            hits.popleft()
        return hits

    def _evict(self, now: float) -> None:
        # Drop keys whose newest hit is oldest; keeps the structure bounded without a background task.
        for key in sorted(self._hits, key=lambda k: self._hits[k][-1] if self._hits[k] else 0.0)[: MAX_TRACKED_KEYS // 10]:
            self._hits.pop(key, None)
            self._blocked_notified.pop(key, None)

    def check(self, key: str, limit: int, window: float, now: Optional[float] = None) -> LimitResult:
        """Is another event allowed for `key`? Does not record anything."""
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._prune(key, window, now)
            if len(hits) < limit:
                self._blocked_notified.pop(key, None)
                return LimitResult(True, 0, False)
            retry = max(1, int(hits[0] + window - now + 0.999))
            first = key not in self._blocked_notified
            self._blocked_notified[key] = now
            return LimitResult(False, retry, first)

    def record(self, key: str, window: float, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._prune(key, window, now).append(now)

    def hit(self, key: str, limit: int, window: float, now: Optional[float] = None) -> LimitResult:
        """check() and, when allowed, record() atomically."""
        now = time.monotonic() if now is None else now
        result = self.check(key, limit, window, now)
        if result.allowed:
            self.record(key, window, now)
        return result

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._blocked_notified.clear()


# One limiter per concern; keys are prefixed ("ip:", "user:").
sign_in_limiter = SlidingWindowLimiter()
