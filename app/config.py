"""Versioned configuration management.

Layering (later wins):
    1. built-in DEFAULTS (this module)
    2. config/default.json   (shipped defaults, versioned in repo)
    3. config/settings.local.json (machine-local overrides, gitignored)
    4. environment variables prefixed NYVS_

Rules (master prompt PARTE 60):
    - no plaintext secrets
    - persistence of transcripts OFF by default
    - localhost only by default
"""

from __future__ import annotations

import copy
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import CONFIG_DIR, DATA_DIR, LOG_DIR, ROOT as PROJECT_ROOT

log = logging.getLogger(__name__)

CONFIG_VERSION = 1
ENV_PREFIX = "NYVS_"


DEFAULTS: dict[str, Any] = {
    "version": CONFIG_VERSION,
    "satellite": {
        "id": "desktop-satellite-01",
        "display_name": "Desktop",
        "location": "office",
    },
    "nyra": {
        # PARTE 42: localhost only by default. LAN authenticated is future work.
        "http_endpoint": "http://127.0.0.1:8000",
        "ws_endpoint": "ws://127.0.0.1:8000/api/ws",
        "connect_on_start": True,
        "reconnect_backoff_s_min": 1.0,
        "reconnect_backoff_s_max": 30.0,
        "request_timeout_s": 200.0,  # NYRA local LLM can take ~3min/turn (qwen3:8b CPU)
    },
    "audio": {
        "input_device_id": None,       # None = system default
        "output_device_id": None,
        "backend_mode": "shared",      # shared | exclusive | auto
        "sample_rate_capture": 48000,
        "target_sample_rate": 16000,   # STT preference (PARTE 7)
        "channels": 1,
        "frame_ms": 20,                # PARTE 8 target 10-20ms frames
        "profile": "balanced",         # low_latency | balanced | max_quality | custom
        "loopback_monitor_enabled": True,   # PARTE 4.5/41 - internal only
    },
    "dsp": {
        "dc_blocker_enabled": True,
        "high_pass_enabled": True,
        "noise_suppression_enabled": False,
        "noise_suppression_backend": "spectral_gate",
        "aec_enabled": False,          # only when a real backend reports READY
        "agc_enabled": False,
        "agc_target_dbfs": -20.0,
        "agc_max_gain_db": 20.0,
        "agc_noise_floor_dbfs": -55.0,
        "noise_gate_enabled": False,
        "noise_gate_threshold_dbfs": -50.0,
        "noise_gate_hold_ms": 300,
    },
    "voice": {
        "mode": "always_listening",    # push_to_talk | wake_word | always_listening
        "language": "pt",              # PARTE 28 default pt
        "stt_model": "base",           # chosen at first-run based on hardware
        "stt_device": "cpu",           # AMD GPU -> no CUDA on Windows (PARTE 26)
        "stt_compute_type": "int8",
        "beam_size": 5,
        "partials_enabled": True,
        "endpointing_ms": 400,         # PARTE 17 Balanced 350-500ms
        "wake_word_enabled": False,
        "wake_word_name": "nyra",
        "wake_word_aliases": [],       # e.g. ["naira"] for mishearings
        "wake_word_model_path": None,  # custom openWakeWord .onnx when trained
        "wake_word_threshold": 0.5,
        "wake_match_threshold": 0.72,
        "wake_cooldown_s": 2.0,
        "followup_window_s": 30.0,
        "suppress_during_speaking": True,   # PARTE 41 self-listening protection
    },
    "playback": {
        "tts_mode": "nyra_internal",   # PARTE 38 default NYRA internal TTS
    },
    "bridge": {
        # External Voice Processor Bridge (NYRA VoiceProcessorBridge contract):
        # NYRA polls GET http://<bind>:<port>/health and negotiates capabilities.
        "enabled": True,
        "bind_host": "127.0.0.1",      # loopback only by default (never LAN)
        "port": 8977,                  # NYRA default endpoint
        "protocol": "http",            # only http is really supported today
        "health_path": "/health",      # fixed by the real NYRA client contract
        "auto_start": True,
        "auto_reconnect": True,
        "reconnect_interval_s": 4.0,
        "request_timeout_s": 5.0,
        "fallback_internal": True,     # NYRA keeps internal voice when we are down
        "allow_lan": False,            # explicit opt-in required for non-loopback
    },
    "privacy": {
        # PARTE 0.6: raw audio is NEVER persisted by default.
        "persist_transcripts": False,
        "save_raw_audio": False,
        "debug_transcript_logging": False,
    },
}

# Audio profile presets (PARTE 6).
PROFILE_PRESETS: dict[str, dict[str, Any]] = {
    "low_latency": {
        "audio": {"frame_ms": 10},
        "voice": {"beam_size": 1, "endpointing_ms": 300, "partials_enabled": True},
        "dsp": {"noise_suppression_enabled": False},
    },
    "balanced": {
        "audio": {"frame_ms": 20},
        "voice": {"beam_size": 5, "endpointing_ms": 400, "partials_enabled": True},
    },
    "max_quality": {
        "audio": {"frame_ms": 20},
        "voice": {"beam_size": 5, "endpointing_ms": 550, "partials_enabled": True},
        "dsp": {"noise_suppression_enabled": True},
    },
}


@dataclass
class Config:
    """Loaded configuration with typed accessors and safe persistence."""

    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))
    local_path: Path = CONFIG_DIR / "settings.local.json"
    dirty: bool = False

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, local_path: Path | None = None) -> "Config":
        cfg = cls()
        if local_path is not None:
            cfg.local_path = local_path
        cfg.data = _merge(cfg.data, _read_json(CONFIG_DIR / "default.json"))
        cfg.data = _merge(cfg.data, _read_json(cfg.local_path))
        cfg._apply_env()
        return cfg

    def _apply_env(self) -> None:
        """Apply NYVS_ env vars using dotted keys, e.g. NYVS_VOICE_LANGUAGE=pt."""
        for raw_key, raw_value in os.environ.items():
            if not raw_key.startswith(ENV_PREFIX):
                continue
            dotted = raw_key[len(ENV_PREFIX):].lower().replace("__", ".")
            node = self.data
            parts = dotted.split(".")
            for part in parts[:-1]:
                if not isinstance(node, dict) or part not in node:
                    break
                node = node[part]
            else:
                leaf = parts[-1]
                if isinstance(node, dict) and leaf in node:
                    current = node[leaf]
                    try:
                        node[leaf] = (
                            type(current)(raw_value) if current is not None else raw_value
                        )
                    except (TypeError, ValueError):
                        node[leaf] = raw_value

    # ------------------------------------------------------------- accessors
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any, persist: bool = True) -> None:
        node = self.data
        parts = dotted.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
        self.dirty = True
        if persist:
            self.save()

    # ------------------------------------------------------------ persistence
    def save(self) -> None:
        self.local_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.data, indent=2, ensure_ascii=False)
        tmp_path = self.local_path.with_suffix(".tmp")
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.local_path)
        self.dirty = False
        log.debug("config saved to %s", self.local_path)

    def apply_profile(self, profile: str) -> bool:
        """Apply an audio profile preset on top of current values (PARTE 6)."""
        preset = PROFILE_PRESETS.get(profile)
        if preset is None:
            return False
        self.data["audio"]["profile"] = profile
        self.data = _merge(self.data, copy.deepcopy(preset))
        self.save()
        return True

    def sanitized_snapshot(self) -> dict[str, Any]:
        """Safe-to-share view for support bundles (PARTE 93): no secrets ever stored anyway."""
        return copy.deepcopy(self.data)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("could not read config %s: %s", path, exc)
    return {}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged
