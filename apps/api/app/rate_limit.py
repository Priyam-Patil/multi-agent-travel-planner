"""Bound public planning requests before a shared rate-limit store is introduced."""

from collections import defaultdict, deque
from time import monotonic


class SlidingWindowLimiter:
    def __init__(self, limit: int = 8, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        now = monotonic() if now is None else now
        queue = self.hits[key]
        while queue and queue[0] <= now - self.window_seconds:
            queue.popleft()
        if len(queue) >= self.limit:
            return False, max(1, int(queue[0] + self.window_seconds - now) + 1)
        queue.append(now)
        return True, 0


planner_limiter = SlidingWindowLimiter()
