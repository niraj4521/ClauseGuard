import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """In-process per-key limiter. Resets on restart; not shared across workers."""

    def __init__(self, max_calls: int, window_s: float = 3600.0, clock=time.monotonic):
        self.max_calls, self.window_s, self._clock = max_calls, window_s, clock
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] >= self.window_s:
                q.popleft()
            if len(q) >= self.max_calls:
                return False
            q.append(now)
            return True