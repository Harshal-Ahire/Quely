"""Structured logs, request timing and a small in-memory stats page. Optional Sentry."""
import json
import logging
import statistics
import threading
import time
import uuid
from collections import deque
from contextvars import ContextVar

from .. import config

request_id: ContextVar[str] = ContextVar("request_id", default="-")

_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id.get(),
        }
        payload.update({k: v for k, v in record.__dict__.items() if k not in _RESERVED})
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        JsonFormatter() if config.LOG_JSON else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(config.LOG_LEVEL)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)  # our own request log replaces it


def init_sentry() -> bool:
    if not config.SENTRY_DSN:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logging.getLogger("quely").warning("SENTRY_DSN is set but sentry-sdk is not installed")
        return False
    sentry_sdk.init(
        dsn=config.SENTRY_DSN, release=config.RELEASE or None, send_default_pii=False,
        traces_sample_rate=0.0,
    )
    return True


class Stats:
    """Counters that answer "is it healthy?" without an external service."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = time.time()
        self.counts: dict[str, int] = {}
        self.latency: dict[str, deque] = {}

    def count(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self.counts[name] = self.counts.get(name, 0) + amount

    def timing(self, name: str, seconds: float) -> None:
        with self._lock:
            self.latency.setdefault(name, deque(maxlen=300)).append(seconds)

    def snapshot(self) -> dict:
        with self._lock:
            timings = {}
            for name, values in self.latency.items():
                ordered = sorted(values)
                timings[name] = {
                    "samples": len(ordered),
                    "p50_ms": round(statistics.median(ordered) * 1000),
                    "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] * 1000),
                }
            return {
                "uptime_seconds": round(time.time() - self.started),
                "release": config.RELEASE or None,
                "counts": dict(self.counts),
                "latency": timings,
            }


stats = Stats()


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]
