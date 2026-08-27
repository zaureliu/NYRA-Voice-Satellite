"""Gate B test: transcribe generated PT-BR speech fixtures and report accuracy.

Usage:
    .venv\\Scripts\\python.exe scripts\\test_stt_fixture.py [--model base]
"""

from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")

FIXTURES = Path("data/cache/fixtures")
PHRASE = "Nyra, verifica o Home Assistant"
KEYWORDS = ("nyra", "home", "assistant")


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    return data.astype(np.float32) / 32767.0


def score(text: str) -> tuple[int, int]:
    low = text.lower()
    hits = sum(1 for k in KEYWORDS if k in low)
    return hits, len(KEYWORDS)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="base")
    args = parser.parse_args()

    from app.speech.stt import FasterWhisperEngine

    engine = FasterWhisperEngine(model_name=args.model)
    engine.load()

    failures = 0
    for name in ("speech_ptbr.wav", "speech_plus_noise.wav"):
        path = FIXTURES / name
        if not path.is_file():
            print(f"missing fixture {path}; run scripts/gen_fixtures.py first")
            return 1
        audio = load_wav(path)
        result = engine.transcribe(audio, language="pt", beam_size=5)
        hits, total = score(result.text)
        ok = hits >= 2
        if not ok:
            failures += 1
        status = "PASS" if ok else "WEAK"
        print(f"[{status}] {name}: '{result.text}' "
              f"(keywords {hits}/{total}, rtf={result.rtf:.2f}, "
              f"latency={result.latency_ms:.0f}ms, lang={result.language})")

    # silence must produce empty transcript
    silence = load_wav(FIXTURES / "silence.wav")
    r = engine.transcribe(silence, language="pt", beam_size=1)
    print(f"silence -> '{r.text.strip()}' (should be empty)")
    if r.text.strip():
        failures += 1

    print("GATE B:", "PASS" if failures == 0 else "FAIL")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
