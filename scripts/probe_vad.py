"""Probe: Silero VAD via ONNXRuntime (no torch dependency).

Downloads the official silero_vad.onnx into data/models if missing,
then runs a frame-based smoke test on synthetic audio.

Usage:
    .venv\\Scripts\\python.exe scripts\\probe_vad.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

MODEL_URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
MODEL_PATH = Path("data/models/silero_vad.onnx")
SAMPLE_RATE = 16000
FRAME = 512  # samples required by silero v5 onnx


def ensure_model() -> bool:
    if MODEL_PATH.is_file():
        return True
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {MODEL_URL}")
    import urllib.request

    try:
        with urllib.request.urlopen(MODEL_URL, timeout=30) as resp:
            data = resp.read()
        MODEL_PATH.write_bytes(data)
        print(f"saved {len(data)} bytes -> {MODEL_PATH}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"download failed: {exc}")
        return False


def main() -> int:
    if not ensure_model():
        return 1
    import onnxruntime as ort

    opts = ort.SessionOptions()
    session = ort.InferenceSession(str(MODEL_PATH), sess_options=opts,
                                   providers=["CPUExecutionProvider"])
    state = np.zeros((2, 1, 128), dtype=np.float32)
    sr = np.array(SAMPLE_RATE, dtype=np.int64)

    def prob(frame: np.ndarray) -> float:
        nonlocal state
        out, state = session.run(None, {"input": frame.reshape(1, FRAME), "state": state, "sr": sr})
        return float(out[0][0])

    rng = np.random.default_rng(3)
    silence = [prob(rng.normal(0, 1e-4, FRAME).astype(np.float32)) for _ in range(50)]
    noise = [prob(rng.normal(0, 0.02, FRAME).astype(np.float32)) for _ in range(50)]
    print(f"silence prob mean={np.mean(silence):.4f} max={max(silence):.4f}")
    print(f"white-noise prob mean={np.mean(noise):.4f} max={max(noise):.4f}")
    print("PASS (onnxruntime + silero_vad loaded and streaming)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
