"""Probe: faster-whisper runtime validation on this host.

Downloads/loads the configured model, transcribes a synthetic tone-free silence
buffer (no copyrighted audio), reports device/compute type and RTF of a dummy run.

Usage:
    .venv\\Scripts\\python.exe scripts\\probe_stt.py [--model tiny] [--seconds 2]
"""

from __future__ import annotations

import argparse
import sys
import time

import numpy as np


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="tiny")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    args = parser.parse_args()

    print(f"loading faster-whisper model={args.model} device={args.device} compute={args.compute_type}")
    t0 = time.perf_counter()
    from faster_whisper import WhisperModel  # noqa: import probe
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute_type)
    print(f"model loaded in {time.perf_counter() - t0:.1f}s")

    sr = 16000
    audio = (np.random.default_rng(7).normal(0, 1e-4, sr * 2)).astype(np.float32)
    t1 = time.perf_counter()
    segments, info = model.transcribe(audio, language="pt", beam_size=1)
    text = " ".join(s.text for s in segments)
    elapsed = time.perf_counter() - t1
    audio_dur = len(audio) / sr
    rtf = elapsed / audio_dur if audio_dur else float("inf")
    print(f"transcribe ok: lang={info.language} p={info.language_probability:.2f} "
          f"audio={audio_dur:.1f}s took={elapsed:.2f}s RTF={rtf:.2f} text='{text.strip()}'")
    print("PASS" if rtf < 1 else "DEGRADED (RTF >= 1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
