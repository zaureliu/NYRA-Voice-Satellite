"""Probe: open raw mic devices via PortAudio WDM-KS and measure live levels.

Usage:
    .venv\\Scripts\\python.exe scripts\\probe_mics_ks.py [--seconds 3]
"""

from __future__ import annotations

import argparse
import math
import sys

import numpy as np
import sounddevice as sd


def rms_dbfs(x: np.ndarray) -> float:
    if x.size == 0:
        return -120.0
    rms = math.sqrt(float(np.mean(np.square(x.astype(np.float64)))))
    return max(-120.0, 20.0 * math.log10(rms) if rms > 0 else -120.0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=3.0)
    args = parser.parse_args()

    devices = sd.query_devices()
    candidates = [
        i for i, d in enumerate(devices)
        if d["max_input_channels"] > 0 and (
            "Microfone" in str(d["name"]) or "Mic input" in str(d["name"])
        )
    ]
    if not candidates:
        print("no mic-capable devices found")
        return 1

    exit_code = 1
    for idx in candidates:
        dev = devices[idx]
        name = dev["name"]
        rate = int(dev["default_samplerate"])
        try:
            chunks: list[np.ndarray] = []

            def cb(indata, frames, time_info, status) -> None:  # noqa: ANN001
                chunks.append(indata.copy())

            with sd.InputStream(device=idx, samplerate=rate, channels=1, dtype="float32",
                                blocksize=0, callback=cb):
                sd.sleep(int(args.seconds * 1000))
            data = np.concatenate(chunks) if chunks else np.zeros((0, 1), dtype=np.float32)
            peak = float(np.max(np.abs(data)))
            level = rms_dbfs(data)
            status = "LIVE SIGNAL" if peak > 0.001 else "near-silence"
            print(f"OK   [{idx}] {name} @{rate}Hz peak={peak:.5f} rms={level:.1f} dBFS -> {status}")
            exit_code = 0
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL [{idx}] {name}: {type(exc).__name__}: {exc}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
