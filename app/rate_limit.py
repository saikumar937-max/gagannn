"""Simple thread-safe in-memory rate limiter for write endpoints."""

import math
import threading
import time
from collections import defaultdict, deque


class InMemoryRateLimiter:
    """Sliding-window rate limiter keyed by client identifier and route bucket."""

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int]:
        """Record a request if under quota; return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            queue = self._hits[key]
            while queue and queue[0] <= cutoff:
                queue.popleft()
            if len(queue) >= self.max_requests:
                retry_after = max(1, math.ceil(self.window_seconds - (now - queue[0])))
                return False, retry_after
            queue.append(now)
            return True, 0

    def reset(self) -> None:
        """Clear all recorded rate-limit buckets (useful in tests)."""
        with self._lock:
            self._hits.clear()
