"""WASAPI loopback monitor (PARTE 4.5/41): watches what the speakers play.

Purpose: playback activity reference for self-listening protection and future
barge-in decisions. Nothing captured here is ever written to disk (PARTE 0.6).

Publishes gauges:
    loopback.level_dbfs   current output level
    loopback.playback_active  1.0/0.0 with hysteresis
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from ..audio.meter import rms_dbfs
from ..events import EventBus, HealthRegistry, HealthState

log = logging.getLogger(__name__)

ACTIVE_ON_DBFS = -45.0     # start calling it playback above this
ACTIVE_OFF_DBFS = -52.0    # hysteresis off threshold


class LoopbackMonitor:
    def __init__(self, bus: EventBus | None = None, health: HealthRegistry | None = None,
                 metrics=None) -> None:
        self._bus = bus
        self._health = health
        self._metrics = metrics
        self.playback_active = False
        self.level_dbfs = -120.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._restarts_left = 2

    def start(self) -> bool:
        try:
            import soundcard as sc

            speaker = sc.default_speaker()
            mic = sc.get_microphone(speaker.id, include_loopback=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("loopback unavailable on this host: %s", exc)
            if self._health is not None:
                self._health.set("audio.loopback", HealthState.UNAVAILABLE,
                                 str(exc)[:80])
            return False

        self._stop.clear()
        self._thread = threading.Thread(target=self._run_safe,
                                        args=(mic.id,), name="loopback", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    # ------------------------------------------------------------- internals
    def _set_health(self, state: HealthState, detail: str = "") -> None:
        if self._health is not None:
            self._health.set("audio.loopback", state, detail)

    def _metric(self, name: str, amount: int = 1) -> None:
        if self._metrics is not None:
            self._metrics.incr(name, amount)

    def _run_safe(self, mic_id) -> None:
        while not self._stop.is_set() and self._restarts_left >= 0:
            try:
                self._run(mic_id)
                return
            except Exception as exc:  # noqa: BLE001
                self._restarts_left -= 1
                self._metric("loopback.device_resets")
                self._set_health(HealthState.DEGRADED,
                                 f"restart ({self._restarts_left} left): {type(exc).__name__}")
                log.exception("loopback crashed; restarts left=%d", self._restarts_left)
                self._stop.wait(1.0)
        if self._restarts_left < 0:
            self._set_health(HealthState.FAILED, "restart limit reached")

    def _run(self, mic_id) -> None:
        import soundcard as sc

        rate = 16000
        block = rate // 10  # 100ms chunks are plenty for activity detection
        with sc.get_microphone(mic_id, include_loopback=True).recorder(
            samplerate=rate, channels=min(2, max(1, 2)), blocksize=block
        ) as rec:
            log.info("loopback monitoring started")
            self._set_health(HealthState.READY)
            while not self._stop.is_set():
                data = rec.record(numframes=block)
                mono = data.mean(axis=1, dtype=np.float32) if data.ndim > 1 else data.reshape(-1)
                level = rms_dbfs(mono)
                self.level_dbfs = level
                if not self.playback_active and level > ACTIVE_ON_DBFS:
                    self.playback_active = True
                    log.debug("playback started (%.1f dBFS)", level)
                elif self.playback_active and level < ACTIVE_OFF_DBFS:
                    self.playback_active = False
                    log.debug("playback stopped")
                if self._metrics is not None:
                    self._metrics.gauge("loopback.level_dbfs", level)
                    self._metrics.gauge("loopback.playback_active",
                                        1.0 if self.playback_active else 0.0)
