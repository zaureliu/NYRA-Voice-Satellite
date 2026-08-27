"""Audio device discovery and model.

Backends:
    - SoundCard (WASAPI native via comtypes) - primary on Windows
    - sounddevice/PortAudio - fallback + extra metadata

Device IDs are stable strings: "<backend>|<index>" is avoided; we prefer
soundcard's id when available so selection survives reboots.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

log = logging.getLogger(__name__)


class DeviceType(StrEnum):
    INPUT = "input"
    OUTPUT = "output"


class AudioBackend(StrEnum):
    WASAPI = "wasapi"
    PORTAUDIO_WASAPI = "portaudio-wasapi"
    PORTAUDIO_WMME = "portaudio-wmme"
    UNKNOWN = "unknown"


@dataclass
class AudioDeviceInfo:
    name: str
    device_id: str
    device_type: DeviceType
    backend: AudioBackend
    channels: int = 0
    default_sample_rate: float = 0.0
    is_default: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "id": self.device_id,
            "type": str(self.device_type),
            "backend": str(self.backend),
            "channels": self.channels,
            "default_sample_rate": self.default_sample_rate,
            "is_default": self.is_default,
        }


def enumerate_devices() -> tuple[list[AudioDeviceInfo], list[AudioDeviceInfo]]:
    """Return (inputs, outputs). Never raises - returns empty lists on backend failure."""
    inputs: list[AudioDeviceInfo] = []
    outputs: list[AudioDeviceInfo] = []
    try:
        inputs, outputs = _enumerate_soundcard()
        if inputs or outputs:
            return inputs, outputs
    except Exception:  # noqa: BLE001
        log.exception("soundcard (WASAPI) enumeration failed")
    try:
        inputs_sd, outputs_sd = _enumerate_sounddevice()
        return inputs_sd, outputs_sd
    except Exception:  # noqa: BLE001
        log.exception("sounddevice enumeration failed")
    return [], []


def _enumerate_soundcard() -> tuple[list[AudioDeviceInfo], list[AudioDeviceInfo]]:
    import soundcard as sc  # local import: optional at probe time

    inputs: list[AudioDeviceInfo] = []
    outputs: list[AudioDeviceInfo] = []
    default_mic_id = getattr(sc.default_microphone(), "id", None)
    default_spk_id = getattr(sc.default_speaker(), "id", None)

    for mic in sc.all_microphones(include_loopback=False):
        inputs.append(
            AudioDeviceInfo(
                name=mic.name,
                device_id=f"sc|{mic.id}",
                device_type=DeviceType.INPUT,
                backend=AudioBackend.WASAPI,
                channels=max(1, int(getattr(mic, "channels", 1))),
                default_sample_rate=float(getattr(mic, "samplerate", 48000)),
                is_default=(mic.id == default_mic_id),
                raw={"isloopback": False},
            )
        )
    for spk in sc.all_speakers():
        outputs.append(
            AudioDeviceInfo(
                name=spk.name,
                device_id=f"sc|{spk.id}",
                device_type=DeviceType.OUTPUT,
                backend=AudioBackend.WASAPI,
                channels=max(1, int(getattr(spk, "channels", 2))),
                default_sample_rate=float(getattr(spk, "samplerate", 48000)),
                is_default=(spk.id == default_spk_id),
            )
        )
    return inputs, outputs


def _enumerate_sounddevice() -> tuple[list[AudioDeviceInfo], list[AudioDeviceInfo]]:
    import sounddevice as sd

    inputs: list[AudioDeviceInfo] = []
    outputs: list[AudioDeviceInfo] = []
    try:
        hostapi_wasapi = next(
            (i for i, h in enumerate(sd.query_hostapis()) if "WASAPI" in h["name"].upper()),
            None,
        )
    except Exception:  # noqa: BLE001
        hostapi_wasapi = None
    default_input = sd.default.device[0]
    default_output = sd.default.device[1]

    for index, dev in enumerate(sd.query_devices()):
        max_in = int(dev.get("max_input_channels", 0))
        max_out = int(dev.get("max_output_channels", 0))
        backend = AudioBackend.PORTAUDIO_WASAPI
        if hostapi_wasapi is None or dev.get("hostapi") != hostapi_wasapi:
            backend = AudioBackend.PORTAUDIO_WMME
        info = AudioDeviceInfo(
            name=str(dev.get("name", f"device {index}")),
            device_id=f"sd|{index}",
            device_type=DeviceType.INPUT if max_in else DeviceType.OUTPUT,
            backend=backend,
            channels=max_in or max_out,
            default_sample_rate=float(dev.get("default_samplerate", 48000)),
            is_default=(index == default_input or index == default_output),
            raw={"hostapi_index": int(dev.get("hostapi", -1))},
        )
        if max_in:
            inputs.append(info)
        elif max_out:
            outputs.append(info)
    return inputs, outputs


def find_device(device_id: str | None, inputs: list[AudioDeviceInfo]) -> AudioDeviceInfo | None:
    """Resolve configured id; None means 'prefer system default'."""
    if device_id:
        for dev in inputs:
            if dev.device_id == device_id:
                return dev
    defaults = [dev for dev in inputs if dev.is_default]
    return defaults[0] if defaults else (inputs[0] if inputs else None)
