"""Small in-memory limits so a public demo cannot be drained by one visitor."""
import threading
import time
from collections import defaultdict, deque


class RateLimited(Exception):
    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


class Limiter:
    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._day = ""
        self._daily = 0

    def check(self, key: str, rule: str, limit: int, window: float, what: str) -> None:
        now = self._clock()
        with self._lock:
            hits = self._hits[(rule, key)]
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                wait = max(1, int(window - (now - hits[0])) + 1)
                raise RateLimited(f"Too many {what}. Please wait {_human(wait)} and try again.", wait)
            hits.append(now)
            if len(self._hits) > 5000:  # forget idle visitors
                for stale in [k for k, v in self._hits.items() if not v or now - v[-1] > window]:
                    self._hits.pop(stale, None)

    def daily(self, today: str, cap: int) -> None:
        """A shared cap that protects the model quota for everyone."""
        with self._lock:
            if today != self._day:
                self._day, self._daily = today, 0
            if self._daily >= cap:
                raise RateLimited(
                    "Quely's daily demo limit has been reached. Please try again tomorrow.", 3600
                )
            self._daily += 1


def _human(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    return f"{round(seconds / 60)} minutes"


limiter = Limiter()
