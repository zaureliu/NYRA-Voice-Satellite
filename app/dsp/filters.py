"""Basic streaming filters (PARTE 14): DC removal, high-pass, soft limiter.

All stages are stateful across frames and operate on float32 mono @ any rate.
Overhead target: well under 1ms per 20ms frame.
"""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt


class DCBlocker:
    """One-pole DC blocker: y[n] = x[n] - x[n-1] + R*y[n-1]."""

    def __init__(self, rate: int, cutoff_hz: float = 30.0) -> None:
        self.r = float(np.exp(-2.0 * np.pi * cutoff_hz / rate))
        self._x_prev = 0.0
        self._y_prev = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return arr
        y = np.empty_like(arr)
        r = self.r
        xp, yp = self._x_prev, self._y_prev
        for i in range(arr.size):
            xi = arr[i]
            yi = xi - xp + r * yp
            y[i] = yi
            xp, yp = xi, yi
        self._x_prev, self._y_prev = xp, yp
        return y


class HighPassFilter:
    """Butterworth high-pass (4th order), stateful (sosfilt with steady zi)."""

    def __init__(self, rate: int, cutoff_hz: float = 80.0, order: int = 4) -> None:
        self.sos = butter(order, max(1.0, min(cutoff_hz, rate * 0.45)),
                          btype="highpass", fs=rate, output="sos")
        from scipy.signal import sosfilt_zi

        self._zi = sosfilt_zi(self.sos)

    def process(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return arr
        y, self._zi = sosfilt(self.sos, arr, zi=self._zi)
        return y.astype(np.float32, copy=False)


class Limiter:
    """Soft limiter with gentle knee; prevents clipping after AGC."""

    def __init__(self, ceiling: float = 0.97) -> None:
        self.ceiling = float(ceiling)

    def process(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32).reshape(-1)
        c = self.ceiling
        # smooth tanh-ish limiting only above threshold to keep normal audio intact
        out = arr.copy()
        mask_hi = np.abs(out) > c * 0.8
        if mask_hi.any():
            excess = out[mask_hi]
            out[mask_hi] = np.sign(excess) * (
                c * 0.8 + (c - c * 0.8) * np.tanh(excess / (c * 0.25))
            )
        return np.clip(out, -c, c)
