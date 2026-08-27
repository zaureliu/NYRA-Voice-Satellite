"""AGC (PARTE 12): target RMS with hard gain ceiling and noise-floor guard.

- never boosts silence/noise floor (gain-up only when above floor)
- never attenuates below unity
- smooth attack/release to avoid pumping
"""

from __future__ import annotations

import numpy as np

from ..audio.meter import rms_dbfs


class Agc:
    def __init__(
        self,
        target_dbfs: float = -20.0,
        max_gain_db: float = 20.0,
        noise_floor_dbfs: float = -55.0,
        frame_ms: int = 20,
    ) -> None:
        self.target = float(target_dbfs)
        self.max_gain = float(max_gain_db)
        self.noise_floor = float(noise_floor_dbfs)
        # per-frame smoothing constants (~50ms attack, ~1s release)
        self.attack = float(np.exp(-frame_ms / 50.0))
        self.release = float(np.exp(-frame_ms / 1000.0))
        self._gain_db = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return arr
        level = rms_dbfs(arr)

        if level <= self.noise_floor or level < -90.0:
            # do not adapt on silence; let existing gain decay slowly toward 0
            self._gain_db *= self.release
        else:
            needed_db = min(self.max_gain, max(0.0, self.target - level))
            if needed_db > self._gain_db:
                a = self.attack
                self._gain_db = needed_db + (self._gain_db - needed_db) * a
            else:
                r = self.release
                self._gain_db = needed_db + (self._gain_db - needed_db) * r

        gain = float(10.0 ** (self._gain_db / 20.0))
        out = arr * gain
        peak = np.max(np.abs(out)) if out.size else 0.0
        if peak > 0.99:  # safety normalize instead of clipping
            out *= 0.99 / peak
        return out.astype(np.float32, copy=False)

    @property
    def current_gain_db(self) -> float:
        return round(self._gain_db, 2)
