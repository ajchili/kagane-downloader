"""
Request pacing and HTTP 429 backoff, shared across threads.

Each host gets one RateLimiter, so all download threads together stay under
the configured request rate. When the server answers 429, the limiter for that
host is paused for every thread, not just the one that got the response.
"""

import random
import threading
import time
from typing import Optional
from urllib.parse import urlparse

DEFAULT_MIN_INTERVAL = 0.5   # seconds between requests to the same host
BACKOFF_BASE = 2.0           # first wait after a 429 with no Retry-After
BACKOFF_MAX = 120.0          # never wait longer than this per attempt
MAX_RATE_LIMIT_RETRIES = 6   # 429 retries, counted separately from other errors


class RateLimiter:
    def __init__(self, min_interval: float = DEFAULT_MIN_INTERVAL):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next_allowed = 0.0
        self._paused_until = 0.0

    def wait(self) -> None:
        """Block until this thread may send its next request."""
        while True:
            with self._lock:
                now = time.monotonic()
                start = max(now, self._next_allowed, self._paused_until)
                self._next_allowed = start + self.min_interval
            delay = start - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            # A 429 may have paused the host while this thread was waiting for
            # its slot; if so, queue up again behind the pause.
            with self._lock:
                if time.monotonic() >= self._paused_until:
                    return

    def pause(self, seconds: float) -> None:
        """Hold off every thread's next request for at least `seconds`."""
        with self._lock:
            until = time.monotonic() + seconds
            self._paused_until = max(self._paused_until, until)
            self._next_allowed = max(self._next_allowed, self._paused_until)


_limiters: dict[str, RateLimiter] = {}
_limiters_lock = threading.Lock()
_min_interval = DEFAULT_MIN_INTERVAL


def configure(min_interval: float) -> None:
    """Set the per-host request gap (applies to existing and new limiters)."""
    global _min_interval
    with _limiters_lock:
        _min_interval = max(0.0, float(min_interval))
        for limiter in _limiters.values():
            limiter.min_interval = _min_interval


def for_url(url: str) -> RateLimiter:
    host = urlparse(url).netloc.lower()
    with _limiters_lock:
        limiter = _limiters.get(host)
        if limiter is None:
            limiter = _limiters[host] = RateLimiter(_min_interval)
        return limiter


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Retry-After in seconds (only the delta-seconds form is supported)."""
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        return None


def backoff_delay(attempt: int, retry_after: Optional[float] = None) -> float:
    """Seconds to wait after the `attempt`-th (0-based) 429 response."""
    if retry_after is not None:
        return min(retry_after, BACKOFF_MAX) + random.uniform(0, 1)
    delay = min(BACKOFF_BASE * (2 ** attempt), BACKOFF_MAX)
    return delay + random.uniform(0, delay / 2)


class RateLimited(Exception):
    """Raised when a host keeps answering 429 after all backoff retries."""
