"""Modular DSP chain in recommended order (PARTE 9), with per-stage latency.

Order: DC -> high-pass -> noise suppression -> AGC -> gate -> limiter
Stages are enabled via config; disabled stages are skipped (never fake).
"""

from __future__ import annotations

import logging
import time

import numpy as np

from ..events import HealthRegistry, HealthState
from .agc import Agc
from .filters import DCBlocker, HighPassFilter, Limiter
from .gate import NoiseGate
from .noise_suppression import NoiseSuppressor, make_noise_suppressor

log = logging.getLogger(__name__)


class DspChain:
    def __init__(self, cfg, rate: int, frame_ms: int,
                 health: HealthRegistry | None = None) -> None:
        self.cfg = cfg
        self.rate = int(rate)
        self.frame_ms = int(frame_ms)
        self._health = health
        self.stages: list[tuple[str, object]] = []

        if bool(cfg.get("dsp.dc_blocker_enabled", True)):
            self.stages.append(("dc", DCBlocker(self.rate)))
        if bool(cfg.get("dsp.high_pass_enabled", True)):
            self.stages.append(("highpass", HighPassFilter(self.rate)))
        self.ns: NoiseSuppressor = make_noise_suppressor(cfg, health=health)
        if getattr(self.ns, "status", "DISABLED") not in ("DISABLED",):
            self.stages.append(("ns", self.ns))
        if bool(cfg.get("dsp.agc_enabled", False)):
            self.stages.append((
                "agc",
                Agc(
                    target_dbfs=float(cfg.get("dsp.agc_target_dbfs", -20.0)),
                    max_gain_db=float(cfg.get("dsp.agc_max_gain_db", 20.0)),
                    noise_floor_dbfs=float(cfg.get("dsp.agc_noise_floor_dbfs", -55.0)),
                    frame_ms=frame_ms,
                ),
            ))
        if bool(cfg.get("dsp.noise_gate_enabled", False)):
            self.stages.append((
                "gate",
                NoiseGate(
                    threshold_dbfs=float(cfg.get("dsp.noise_gate_threshold_dbfs", -50.0)),
                    hold_ms=int(cfg.get("dsp.noise_gate_hold_ms", 300)),
                    frame_ms=frame_ms,
                ),
            ))
        self.stages.append(("limiter", Limiter()))

        names = [n for n, _ in self.stages]
        log.info("dsp chain @%dHz: %s", self.rate, " -> ".join(names))
        if health is not None:
            health.set("dsp.chain", HealthState.READY, " + ".join(names))

    def process(self, x: np.ndarray) -> np.ndarray:
        out = np.asarray(x, dtype=np.float32).reshape(-1)
        for _name, stage in self.stages:
            out = stage.process(out)
        return out.astype(np.float32, copy=False)

    def describe(self) -> list[dict]:
        desc = []
        for name, stage in self.stages:
            item: dict = {"stage": name}
            if hasattr(stage, "describe"):
                item.update(stage.describe())
            if hasattr(stage, "current_gain_db"):
                item["gain_db"] = stage.current_gain_db
            if hasattr(stage, "open"):
                item["open"] = stage.open
            desc.append(item)
        return desc
