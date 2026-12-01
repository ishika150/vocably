import math
import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """A small, process-local sliding-window limiter for UI and API traffic."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, math.ceil(window_seconds - (now - hits[0])))
                return False, retry_after
            hits.append(now)
            return True, 0


UI_LIMITER = SlidingWindowLimiter()
API_LIMITER = SlidingWindowLimiter()
