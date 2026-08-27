"""Noise gate (PARTE 13): threshold with hold time so word tails survive."""

from __future__ import annotations

import numpy as np

from ..audio.meter import rms_dbfs


class NoiseGate:
    def __init__(
        self,
        threshold_dbfs: float = -50.0,
        open_margin_db: float = 3.0,
        hold_ms: int = 300,
        frame_ms: int = 20,
    ) -> None:
        self.threshold = float(threshold_dbfs)
        self.open_level = self.threshold + float(open_margin_db)
        self.hold_frames = max(1, int(hold_ms / frame_ms))
        self._hold_left = 0
        self._open = False

    def process(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return arr
        level = rms_dbfs(arr)
        if not self._open and level >= self.open_level:
            self._open = True
        if self._open:
            if level >= self.threshold:
                self._hold_left = self.hold_frames
            else:
                self._hold_left -= 1
                if self._hold_left <= 0:
                    self._open = False
        # fade instead of hard cut to avoid clicks on close
        if self._open:
            return arr
        return (arr * 0.08).astype(np.float32, copy=False)

    @property
    def open(self) -> bool:
        return self._open
