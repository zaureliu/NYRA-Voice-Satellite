"""Probe: enumerate audio devices via both backends and attempt a short real capture.

Usage:
    .venv\\Scripts\\python.exe scripts\\probe_audio_devices.py [--capture-ms 2000]

Never writes captured audio to disk (PARTE 0.6).
"""

from __future__ import annotations

import argparse
import math
import sys

sys.path.insert(0, ".")


def probe_sounddevice() -> None:
    print("=== sounddevice / PortAudio host APIs ===")
    try:
        import sounddevice as sd

        for i, api in enumerate(sd.query_hostapis()):
            print(f"  [{i}] {api['name']} default_in={api['default_input_device']} "
                  f"default_out={api['default_output_device']}")
        print("  --- devices ---")
        for i, dev in enumerate(sd.query_devices()):
            role = "IN " if dev["max_input_channels"] else "OUT"
            print(f"  [{i}] {role} ch={dev['max_input_channels']:>2}/{dev['max_output_channels']:<2} "
                  f"@{int(dev['default_samplerate'])} host={dev['hostapi']} {dev['name']}")
    except Exception as exc:  # noqa: BLE001
        print(f"  FAILED: {exc}")


def rms_dbfs(samples) -> float:
    if len(samples) == 0:
        return -120.0
    rms = math.sqrt(sum(float(s) * float(s) for s in samples) / len(samples))
    return max(-120.0, 20.0 * math.log10(rms) if rms > 0 else -120.0)


def probe_capture(capture_ms: int) -> int:
    print("\n=== real capture probe (WASAPI shared, 2s per candidate) ===")
    try:
        import numpy as np
        import soundcard as sc
    except Exception as exc:  # noqa: BLE001
        print(f"  FAILED import: {exc}")
        return 1

    mics = sc.all_microphones(include_loopback=False)
    candidates = []
    default = sc.default_microphone()
    if default:
        candidates.append(default)
    candidates.extend(m for m in mics if m.id != getattr(default, "id", None))

    results = {}
    for mic in candidates[:4]:  # limit: avoid opening every endpoint at once (PARTE 68)
        try:
            rate = int(getattr(mic, "samplerate", 48000)) or 48000
            frames = int(rate * capture_ms / 1000)
            with mic.recorder(samplerate=rate, channels=1, blocksize=frames) as rec:
                data = rec.record(numframes=frames)
            peak = float(np.max(np.abs(data)))
            level = float(rms_dbfs(data[:, 0]) if data.ndim > 1 else rms_dbfs(data))
            status = "SIGNAL" if peak > 0.01 else "silence"
            print(f"  OK   '{mic.name}' rate={rate} peak={peak:.4f} rms_dbfs={level:.1f} -> {status}")
            results[mic.name] = (peak, level)
        except Exception as exc:  # noqa: BLE001
            print(f"  FAIL '{mic.name}': {type(exc).__name__}: {exc}")
            results[mic.name] = None

    ok = [n for n, r in results.items() if r is not None]
    print(f"\ncapture succeeded on {len(ok)}/{len(results)} probed inputs")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-ms", type=int, default=2000)
    args = parser.parse_args()

    probe_sounddevice()
    return probe_capture(args.capture_ms)


if __name__ == "__main__":
    sys.exit(main())
