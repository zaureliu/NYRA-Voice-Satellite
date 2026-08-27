"""Partial transcription policy (PARTE 27).

Partials are UI-only feedback. They must never trigger NYRA actions and are
rate-limited to protect CPU on the realtime path.
"""

from __future__ import annotations

import time


class PartialPolicy:
    def __init__(self, enabled: bool = True, min_interval_s: float = 1.2,
                 min_speech_s: float = 0.8, max_buffer_s: float = 10.0) -> None:
        self.enabled = enabled
        self.min_interval_s = min_interval_s
        self.min_speech_s = min_speech_s
        self.max_buffer_s = max_buffer_s
        self._last_emit = 0.0

    def should_emit(self, speech_elapsed_s: float, now: float | None = None) -> bool:
        if not self.enabled or speech_elapsed_s < self.min_speech_s:
            return False
        if speech_elapsed_s > self.max_buffer_s:
            return False
        now = now if now is not None else time.time()
        if now - self._last_emit >= self.min_interval_s:
            self._last_emit = now
            return True
        return False

    def reset(self) -> None:
        self._last_emit = 0.0
