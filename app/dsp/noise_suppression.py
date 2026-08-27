"""Noise suppression (PARTE 10) with honest backend status machine.

Backends:
    - SpectralGateNS: real streaming spectral gating (numpy), frame-based,
      low overhead, marked quality=BASIC. Always installable.
    - RNNoise/DeepFilterNet: probed at runtime (scripts/probe_ns_backends.py);
      on this host/py3.11 no maintained Windows wheels -> UNAVAILABLE unless a
      probe proves otherwise. Never faked.

Status: AVAILABLE | ACTIVE | UNAVAILABLE | FAILED
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

import numpy as np

log = logging.getLogger(__name__)


class NoiseSuppressor(ABC):
    name = "base"
    status: str = "UNAVAILABLE"

    @abstractmethod
    def process(self, x: np.ndarray) -> np.ndarray: ...

    def describe(self) -> dict:
        return {"backend": self.name, "status": self.status}


class NullNS(NoiseSuppressor):
    name = "null"
    status = "DISABLED"

    def process(self, x):
        return x


class SpectralGateNS(NoiseSuppressor):
    """Streaming spectral gate with running per-bin noise floor estimate.

    Design: STFT 32ms/50% overlap hann; noise floor tracked via exponential
    minimum statistics; gain = max(floor, (mag - k*noise)/mag). Quality BASIC -
    reduces stationary hiss/hum; will not match RNNoise on non-stationary noise.
    """

    def __init__(self, rate: int = 16000, frame_ms: int = 20,
                 oversubtraction: float = 2.0, floor_gain: float = 0.08) -> None:
        self.rate = rate
        self.nfft = int(rate * frame_ms / 1000) // 2 * 2  # even
        self.hop = self.nfft // 2
        self.window = np.sqrt(
            np.hanning(self.nfft + 1)[: self.nfft]
        ).astype(np.float32)  # root-hann for WOLA (COLA with sum of squares)
        self.win_sq = (self.window * self.window).astype(np.float32)
        self.k = float(oversubtraction)
        self.floor = float(floor_gain)
        self._in_buf = np.zeros((self.nfft - self.hop,), dtype=np.float32)
        self._ola = None            # running overlap-add accumulator (nfft,)
        self._winsum = None         # running window-energy normalizer (nfft,)
        self._noise = None          # per-bin magnitude estimate
        self._noise_init_frames = 8
        self._frames_seen = 0
        self.status = "ACTIVE"
        log.info("SpectralGateNS ready nfft=%d hop=%d", self.nfft, self.hop)

    # ---------------------------------------------------------------- internals
    def _update_noise(self, mag: np.ndarray) -> None:
        if self._noise is None:
            # start optimistic (low floor) so strong tonal content passes;
            # per-bin minimum statistics adapt downward fast anyway.
            self._noise = 0.2 * mag
            return
        faster = np.minimum(self._noise * 1.05, mag)
        slower = self._noise * 0.97 + mag * 0.03
        self._noise = np.where(mag < self._noise, faster, slower)

    def _gain(self, mag: np.ndarray) -> np.ndarray:
        if self._frames_seen <= self._noise_init_frames:
            return np.ones_like(mag)
        clean = np.maximum(mag - self.k * self._noise, self.floor * mag)
        return clean / np.maximum(mag, 1e-10)

    def process(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return arr

        self._in_buf = np.concatenate([self._in_buf, arr])
        emitted: list[np.ndarray] = []
        safe_inv = None

        while self._in_buf.size >= self.nfft:
            frame = self._in_buf[: self.nfft]
            spec = np.fft.rfft(frame * self.window)
            mag = np.abs(spec)

            if self._frames_seen <= self._noise_init_frames:
                g = np.ones_like(mag)          # learning window: passthrough
            else:
                g = self._gain(mag)

            enhanced = np.fft.irfft(spec * g, n=self.nfft)

            if self._ola is None:
                self._ola = np.zeros(self.nfft, dtype=np.float32)
                self._winsum = np.zeros(self.nfft, dtype=np.float32)
            self._ola += enhanced * self.window
            self._winsum += self.win_sq

            # emit the oldest hop - all overlapping contributions are complete
            with np.errstate(divide="ignore"):
                inv = np.where(self._winsum[: self.hop] > 1e-8,
                               1.0 / self._winsum[: self.hop], 0.0)
            emitted.append((self._ola[: self.hop] * inv).astype(np.float32,
                                                                 copy=False))

            self._ola[:-self.hop] = self._ola[self.hop:]
            self._ola[-self.hop:] = 0.0
            self._winsum[:-self.hop] = self._winsum[self.hop:]
            self._winsum[-self.hop:] = 0.0

            self._frames_seen += 1
            self._update_noise(mag)
            self._in_buf = self._in_buf[self.hop:]

        if not emitted:
            return np.empty(0, dtype=np.float32)
        return np.concatenate(emitted)


class UnavailableNS(NoiseSuppressor):
    name = "unavailable"
    status = "UNAVAILABLE"

    def __init__(self, detail: str = "") -> None:
        self.detail = detail

    def process(self, x):
        return x

    def describe(self) -> dict:
        return {"backend": self.name, "status": self.status, "detail": self.detail}


def make_noise_suppressor(cfg, health=None, metrics=None) -> NoiseSuppressor:
    """Factory honoring config + probe results (PARTE 10 gates)."""
    enabled = bool(cfg.get("dsp.noise_suppression_enabled", False))
    backend = str(cfg.get("dsp.noise_suppression_backend", "spectral_gate"))
    if not enabled:
        ns = NullNS()
    elif backend == "spectral_gate":
        try:
            target_rate = int(cfg.get("audio.target_sample_rate", 16000))
            frame_ms = int(cfg.get("audio.frame_ms", 20))
            ns = SpectralGateNS(rate=target_rate, frame_ms=frame_ms)
        except Exception as exc:  # noqa: BLE001
            log.exception("spectral NS init failed")
            ns = UnavailableNS(f"spectral init failed: {exc}")
    else:
        ns = UnavailableNS(f"backend '{backend}' not proven on this host; "
                           f"run scripts/probe_ns_backends.py")
    if health is not None:
        from ..events import HealthState

        state = {
            "ACTIVE": HealthState.READY,
            "DISABLED": HealthState.DISABLED,
            "UNAVAILABLE": HealthState.UNAVAILABLE,
            "FAILED": HealthState.FAILED,
        }.get(ns.status, HealthState.DEGRADED)
        health.set("dsp.ns", state, ns.name)
    return ns
