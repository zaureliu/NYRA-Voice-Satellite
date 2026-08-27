"""Lightweight metrics counters and latency timers used by the Diagnostics page."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class Metrics:
    def __init__(self, latency_window: int = 200) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, int] = defaultdict(int)
        self._latencies_ms: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=latency_window)
        )
        self._gauges: dict[str, float] = {}
        self._t0 = time.time()

    def incr(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self._counters[name] += amount

    def gauge(self, name: str, value: float) -> None:
        with self._lock:
            self._gauges[name] = value

    def observe(self, name: str, duration_s: float) -> None:
        """Record a latency sample in ms."""
        with self._lock:
            self._latencies_ms[name].append(duration_s * 1000.0)

    @staticmethod
    def _stats(samples: list[float]) -> dict[str, float] | None:
        if not samples:
            return None
        ordered = sorted(samples)
        p95_index = min(int(len(ordered) * 0.95), len(ordered) - 1)
        return {
            "n": float(len(ordered)),
            "median": ordered[len(ordered) // 2],
            "p95": ordered[p95_index],
            "min": ordered[0],
            "max": ordered[-1],
        }

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            latencies = {k: list(v) for k, v in self._latencies_ms.items()}
        return {
            "uptime_s": round(time.time() - self._t0, 1),
            "counters": counters,
            "gauges": gauges,
            "latency": {k: self._stats(v) for k, v in latencies.items()},
        }
