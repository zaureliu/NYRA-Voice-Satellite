"""Input level metering: RMS dBFS, peak, clipping detection (PARTE 52/67)."""

from __future__ import annotations

import math
import threading

import numpy as np

CLIP_THRESHOLD = 0.99


def rms_dbfs(samples: np.ndarray) -> float:
    arr = np.asarray(samples, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        return -120.0
    rms = math.sqrt(float(np.mean(arr * arr)))
    if rms <= 1e-10:
        return -120.0
    return max(-120.0, 20.0 * math.log10(rms))


def peak(samples: np.ndarray) -> float:
    arr = np.asarray(samples).reshape(-1)
    return float(np.max(np.abs(arr))) if arr.size else 0.0


class LevelMeter:
    """Aggregates per-chunk levels; thread-safe snapshot for UI/diagnostics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.level_dbfs = -120.0
        self.last_peak = 0.0
        self.clip_events = 0

    def process(self, samples: np.ndarray) -> tuple[float, float]:
        level = rms_dbfs(samples)
        pk = peak(samples)
        with self._lock:
            self.level_dbfs = level
            self.last_peak = pk
            if pk >= CLIP_THRESHOLD:
                self.clip_events += 1
        return level, pk

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            return {
                "level_dbfs": round(self.level_dbfs, 1),
                "peak": round(self.last_peak, 4),
                "clip_events": self.clip_events,
            }
