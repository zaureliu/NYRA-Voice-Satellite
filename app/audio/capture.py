"""Continuous microphone capture thread (WASAPI shared primary, PARTE 3.2/8).

Produces float32 chunks of shape (frame_samples, channels) on a bounded queue.
On overrun the oldest chunk is dropped and counted (never blocks the callback
path). Device loss triggers DEVICE_LOST; a fallback device is tried once.
Raw audio is never persisted (PARTE 0.6).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass

import numpy as np

from ..events import EventBus, HealthRegistry, HealthState
from .devices import AudioDeviceInfo, find_device

log = logging.getLogger(__name__)


@dataclass
class CaptureStats:
    frames: int = 0
    dropped_chunks: int = 0
    overruns: int = 0
    underruns: int = 0
    device_resets: int = 0


class MicrophoneCapture:
    def __init__(
        self,
        inputs: list[AudioDeviceInfo],
        config,
        out_queue: "queue.Queue[tuple[np.ndarray, float]]",
        bus: EventBus | None = None,
        metrics=None,
        health: HealthRegistry | None = None,
    ) -> None:
        self._inputs = inputs
        self._config = config
        self._out = out_queue
        self._bus = bus
        self._metrics = metrics
        self._health = health

        self.frame_ms = int(config.get("audio.frame_ms", 20))
        self.sample_rate = int(config.get("audio.sample_rate_capture", 48000))
        self.stats = CaptureStats()
        self.current_device: AudioDeviceInfo | None = None

        self._stop = threading.Event()
        self._muted = threading.Event()
        self._listening = threading.Event()
        self._thread: threading.Thread | None = None
        self._restarts_left = 3

    # ------------------------------------------------------------------ api
    def start(self) -> bool:
        if self._inputs:
            self._listening.set()
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run_with_restarts, name="capture", daemon=True
            )
            self._thread.start()
            return True
        if self._health is not None:
            from ..events import HealthState

            self._health.set("audio.capture", HealthState.FAILED, "no input devices")
        return False

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def set_muted(self, muted: bool) -> None:
        (self._muted.set if muted else self._muted.clear)()

    def set_listening(self, enabled: bool) -> None:
        (self._listening.set if enabled else self._listening.clear)()

    @property
    def muted(self) -> bool:
        return self._muted.is_set()

    # ------------------------------------------------------------- internals
    def _publish_health(self, state: HealthState, detail: str = "") -> None:
        if self._health is not None:
            self._health.set("audio.capture", state, detail)

    def _metric(self, name: str, amount: int = 1) -> None:
        if self._metrics is not None:
            self._metrics.incr(name, amount)

    def _emit(self, event_type, payload: dict) -> None:
        if self._bus is not None:
            self._bus.publish(event_type, payload)

    def _run_with_restarts(self) -> None:
        while not self._stop.is_set() and self._restarts_left >= 0:
            try:
                self._run_loop()
                return  # clean stop
            except Exception as exc:  # noqa: BLE001 - worker must not kill app (PARTE 62)
                self._restarts_left -= 1
                self._metric("capture.device_resets")
                self._publish_health(
                    HealthState.DEGRADED,
                    f"restart ({self._restarts_left} left): {type(exc).__name__}: {exc}",
                )
                log.exception("capture crashed; restarts left=%d", self._restarts_left)
                time.sleep(1.0)
        if self._restarts_left < 0:
            self._publish_health(HealthState.FAILED, "capture restart limit reached")

    def _open_recorder(self):
        """Open a recorder honoring configured device with one fallback pass."""
        import soundcard as sc

        preferred = find_device(self._config.get("audio.input_device_id"), self._inputs)
        candidates: list[AudioDeviceInfo] = []
        if preferred is not None:
            candidates.append(preferred)
        for dev in self._inputs:
            if dev.device_id != getattr(preferred, "device_id", None):
                candidates.append(dev)

        last_error: Exception | None = None
        for info in candidates[:4]:  # do not open every endpoint (PARTE 68)
            try:
                mic = sc.get_microphone(info.device_id.removeprefix("sc|"), include_loopback=False)
                if mic is None:
                    continue
                rec = mic.recorder(
                    samplerate=self.sample_rate,
                    channels=min(2, max(1, info.channels)),
                    blocksize=max(64, int(self.sample_rate * self.frame_ms / 1000)),
                )
                self.current_device = info
                return rec
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                log.warning("failed to open %s: %s", info.name, exc)
        raise RuntimeError(f"no capture device could be opened: {last_error}")

    def _run_loop(self) -> None:
        frame_samples = max(64, int(self.sample_rate * self.frame_ms / 1000))
        with self._open_recorder() as rec:
            device_name = self.current_device.name if self.current_device else "?"
            log.info("capture started: '%s' @%dHz frame=%dms",
                     device_name, self.sample_rate, self.frame_ms)
            self._publish_health(HealthState.READY, device_name)
            while not self._stop.is_set():
                try:
                    chunk = rec.record(numframes=frame_samples)
                except Exception as exc:  # noqa: BLE001
                    self._metric("capture.device_resets")
                    raise RuntimeError(f"record failed: {exc}") from exc

                t_capture = time.time()
                self.stats.frames += 1
                if self._muted.is_set() or not self._listening.is_set():
                    continue  # discard early; nothing downstream sees it

                payload = np.asarray(chunk, dtype=np.float32)
                try:
                    self._out.put_nowait((payload, t_capture))
                except queue.Full:
                    self.stats.overruns += 1
                    self._metric("audio.buffer_overruns")
                    try:
                        self._out.get_nowait()  # drop oldest
                        self.stats.dropped_chunks += 1
                        self._metric("audio.frames_dropped")
                        self._out.put_nowait((payload, t_capture))
                    except (queue.Full, queue.Empty):
                        pass
