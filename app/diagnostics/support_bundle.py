"""Support bundle (PARTE 93): sanitized diagnostics JSON - never audio/secrets."""

from __future__ import annotations

import json
import logging
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)


def build_bundle(ctx, extra: dict | None = None) -> dict:
    """Collect safe-to-share state from an AppContext."""
    bundle = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "protocol": "nyra.voice.v1",
        "platform": {
            "os": f"{platform.system()} {platform.release()} build {platform.version()}",
            "python": sys.version.split()[0],
            "machine": platform.machine(),
        },
        "satellite": {
            "id": ctx.config.get("satellite.id"),
            "display_name": ctx.config.get("satellite.display_name"),
        },
        "config": ctx.config.sanitized_snapshot(),   # no secrets are stored by design
        "health": ctx.health.snapshot(),
        "metrics": ctx.metrics.snapshot(),
        "audio_devices": [
            d.as_dict() for d in
            list(ctx.services.get("audio_inputs", [])) +
            list(ctx.services.get("audio_outputs", []))
        ],
    }
    try:
        import faster_whisper  # noqa: F401

        import importlib.metadata as md

        bundle["versions"] = {
            "faster-whisper": md.version("faster-whisper"),
            "ctranslate2": md.version("ctranslate2"),
            "onnxruntime": md.version("onnxruntime"),
            "pyside6": md.version("PySide6", default="n/a"),
            "soundcard": md.version("SoundCard"),
            "openwakeword": md.version("openwakeword", default="not installed"),
        }
    except Exception as exc:  # noqa: BLE001
        bundle["versions"] = {"error": str(exc)}

    if extra:
        bundle.update(extra)
    return bundle


def write_bundle(ctx, out_dir: Path | None = None) -> Path:
    out_dir = out_dir or Path("logs")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"support_bundle_{stamp}.json"
    payload = json.dumps(build_bundle(ctx), indent=2, ensure_ascii=False)
    path.write_text(payload, encoding="utf-8")
    log.info("support bundle written: %s (%d bytes)", path, len(payload))
    return path
