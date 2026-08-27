"""Downmix, channel select, resampling and format conversion (PARTE 7)."""

from __future__ import annotations

import math

import numpy as np
from scipy.signal import resample_poly


def downmix(data: np.ndarray, channel: int | None = None) -> np.ndarray:
    """(N, ch) -> (N,) mono float32. channel=None averages all channels."""
    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim == 1:
        return arr
    if channel is not None:
        if channel < 0 or channel >= arr.shape[1]:
            raise IndexError(f"channel {channel} out of range for {arr.shape[1]} channels")
        return arr[:, channel].copy()
    return arr.mean(axis=1, dtype=np.float32)


def _ratio(from_rate: int, to_rate: int) -> tuple[int, int]:
    g = math.gcd(int(from_rate), int(to_rate))
    return int(to_rate // g), int(from_rate // g)


def resample(data: np.ndarray, from_rate: int, to_rate: int) -> np.ndarray:
    """Polyphase resample mono float32. Returns input unchanged when rates match."""
    arr = np.asarray(data, dtype=np.float32).reshape(-1)
    if from_rate == to_rate or arr.size == 0:
        return arr
    up, down = _ratio(from_rate, to_rate)
    out = resample_poly(arr, up, down)
    return out.astype(np.float32, copy=False)


class Resampler:
    """Stateful helper keeping target rate; validates rates once."""

    def __init__(self, from_rate: int, to_rate: int) -> None:
        if from_rate <= 0 or to_rate <= 0:
            raise ValueError("rates must be positive")
        self.from_rate = int(from_rate)
        self.to_rate = int(to_rate)
        self.up, self.down = _ratio(self.from_rate, self.to_rate)
        self.identity = self.from_rate == self.to_rate

    def process(self, data: np.ndarray) -> np.ndarray:
        arr = np.asarray(data, dtype=np.float32).reshape(-1)
        if self.identity or arr.size == 0:
            return arr
        return resample_poly(arr, self.up, self.down).astype(np.float32, copy=False)


TARGET_RATE = 16000  # STT preference (PARTE 7)
