"""Fixed-capacity ring buffer used for pre-roll and segment assembly (PARTE 8/75)."""

from __future__ import annotations

import threading

import numpy as np


class RingBuffer:
    """Thread-safe float32 ring buffer of shape (capacity,)."""

    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = int(capacity)
        self._buf = np.zeros(self.capacity, dtype=np.float32)
        self._lock = threading.Lock()
        self._write = 0      # next write index
        self._filled = 0     # total valid samples (up to capacity)

    def append(self, data: np.ndarray) -> None:
        arr = np.asarray(data, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return
        with self._lock:
            n = arr.size
            if n >= self.capacity:
                self._buf[:] = arr[-self.capacity:]
                self._write = 0
                self._filled = self.capacity
                return
            end = self._write + n
            if end <= self.capacity:
                self._buf[self._write:end] = arr
            else:
                first = self.capacity - self._write
                self._buf[self._write:] = arr[:first]
                self._buf[:end - self.capacity] = arr[first:]
            self._write = end % self.capacity
            self._filled = min(self._filled + n, self.capacity)

    def tail(self, samples: int | None = None) -> np.ndarray:
        """Return most recent `samples` (or all valid) in chronological order."""
        with self._lock:
            count = self._filled if samples is None else min(samples, self._filled)
            start = (self._write - count) % self.capacity
            if start + count <= self.capacity:
                return self._buf[start:start + count].copy()
            first_part = self.capacity - start
            out = np.empty(count, dtype=np.float32)
            out[:first_part] = self._buf[start:]
            out[first_part:] = self._buf[:count - first_part]
            return out

    def clear(self) -> None:
        with self._lock:
            self._write = 0
            self._filled = 0

    @property
    def filled(self) -> int:
        with self._lock:
            return self._filled
