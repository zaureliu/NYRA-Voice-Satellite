"""Application lifecycle: ordered startup and clean shutdown.

Startup order (PARTE 97):
    logging -> config -> metrics -> device scan -> (capture, vad, stt, nyra...)
Shutdown (PARTE 54):
    stop capture/DSP/VAD/STT -> close NYRA -> flush config/log -> exit
"""

from __future__ import annotations

import atexit
import logging
from dataclasses import dataclass, field

from .config import Config
from .events import EventBus, HealthRegistry, HealthState
from .diagnostics.logging import setup_logging
from .diagnostics.metrics import Metrics

log = logging.getLogger(__name__)


@dataclass
class AppContext:
    """Shared context handed to every subsystem."""

    config: Config
    bus: EventBus
    health: HealthRegistry
    metrics: Metrics
    services: dict[str, object] = field(default_factory=dict)


def build_context(config: Config | None = None) -> AppContext:
    cfg = config or Config.load()
    bus = EventBus()
    return AppContext(
        config=cfg,
        bus=bus,
        health=HealthRegistry(bus),
        metrics=Metrics(),
    )


class Bootstrap:
    def __init__(self, log_level: str = "INFO", console: bool = True) -> None:
        self.log_level = log_level
        self.console = console

    def run(self) -> AppContext:
        setup_logging(self.log_level, console=self.console)
        log.info("=== NYRA Voice Satellite bootstrap ===")

        ctx = build_context()
        ctx.health.set("core", HealthState.STARTING)
        atexit.register(self._atexit_flush, ctx)

        # The bridge is an independent local service.  Bind it before probing
        # audio or starting STT so NYRA can always observe the Satellite's real
        # (possibly degraded) processor state through /health.
        try:
            maybe_start_bridge(ctx)
        except Exception as exc:  # noqa: BLE001 - audio must still be allowed to start
            ctx.health.set("voice.bridge", HealthState.FAILED, str(exc))
            log.exception("voice bridge bootstrap failed")

        devices_in, devices_out = self._scan_audio(ctx)
        ctx.services["audio_inputs"] = devices_in
        ctx.services["audio_outputs"] = devices_out

        ctx.health.set("core", HealthState.READY)
        log.info(
            "bootstrap complete: %d inputs, %d outputs",
            len(devices_in),
            len(devices_out),
        )
        return ctx

    def _scan_audio(self, ctx: AppContext):
        from .audio.devices import enumerate_devices

        ctx.health.set("audio.devices", HealthState.STARTING)
        inputs, outputs = enumerate_devices()
        if inputs:
            state = HealthState.READY
            detail = f"{len(inputs)} input(s), {len(outputs)} output(s)"
        else:
            state = HealthState.FAILED
            detail = "no audio endpoints found"
        ctx.health.set("audio.devices", state, detail)
        for dev in inputs + outputs:
            log.info("device: %s [%s] default=%s", dev.name, dev.device_id, dev.is_default)
        return inputs, outputs

    @staticmethod
    def _atexit_flush(ctx: AppContext) -> None:
        try:
            if ctx.config.dirty:
                ctx.config.save()
        except Exception:  # noqa: BLE001
            pass


def maybe_start_bridge(ctx: AppContext) -> None:
    """Start the External Voice Processor Bridge when enabled + auto_start."""
    cfg = ctx.config
    if ctx.services.get("voice_bridge") is not None:
        return
    if not bool(cfg.get("bridge.enabled")) or not bool(cfg.get("bridge.auto_start", True)):
        log.info("voice bridge disabled (enabled=%s auto_start=%s)",
                 cfg.get("bridge.enabled"), cfg.get("bridge.auto_start"))
        return
    from .integrations.voice_bridge import VoiceBridgeServer

    server = VoiceBridgeServer(ctx)
    server.start()
    ctx.services["voice_bridge"] = server


def stop_bridge(ctx: AppContext) -> None:
    server = ctx.services.pop("voice_bridge", None)
    if server is not None:
        try:
            server.stop()
        except Exception:  # noqa: BLE001
            log.exception("failed to stop voice bridge")


def shutdown(ctx: AppContext) -> None:
    """Deterministic shutdown of owned services (extend as subsystems land)."""
    stop_bridge(ctx)
    closer = getattr(ctx.services.get("nyra_client"), "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:  # noqa: BLE001
            log.exception("failed to close nyra client")
    if ctx.config.dirty:
        ctx.config.save()
    log.info("shutdown complete")
