"""Full pipeline E2E with generated speech + optional real NYRA submission.

Feeds data/cache/fixtures/speech_ptbr.wav through the SAME runtime stages as
the live pipeline (VAD frame pump -> SpeechSegmenter -> FasterWhisperEngine),
then submits transcript.final to the real NYRA /api/chat if reachable.

This proves Gate B+C wiring end-to-end without requiring someone to speak.
The physical microphone leg itself was validated separately (probe_mics_ks).

Usage:
    .venv\\Scripts\\python.exe scripts\\e2e_full_pipeline.py [--model base] [--no-send]
"""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")

from app.config import Config
from app.events import EventBus, EventType
from app.speech.endpointing import SpeechSegmenter
from app.speech.stt import FasterWhisperEngine
from app.speech.vad import SileroVad, VadFramePump

FIXTURE = Path("data/cache/fixtures/speech_ptbr.wav")


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    return data.astype(np.float32) / 32767.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="base")
    parser.add_argument("--no-send", action="store_true")
    args = parser.parse_args()

    if not FIXTURE.is_file():
        print("run scripts/gen_fixtures.py first")
        return 1
    audio = load_wav(FIXTURE)

    # --- runtime stages -----------------------------------------------------
    cfg = Config.load()
    bus = EventBus()
    responses: list[str] = []
    finals: list[dict] = []
    bus.subscribe(lambda e: responses.append(e.payload["text"])
                  if e.type == EventType.NYRA_RESPONSE else None)
    bus.subscribe(lambda e: finals.append(e.payload)
                  if e.type == EventType.TRANSCRIPT_FINAL else None)

    vad_pump = VadFramePump(SileroVad())
    segmenter = SpeechSegmenter(endpoint_ms=int(cfg.get("voice.endpointing_ms", 400)))

    engine = FasterWhisperEngine(model_name=args.model)
    engine.load()

    t_start = time.time()
    segments: list = []
    for i in range(0, audio.size - 512, 512):
        frame_ts = t_start + i / 16000.0
        for offset, prob in vad_pump.process_chunk(audio[i:i + 512]):
            seg = segmenter.feed(prob, frame_ts,
                                 audio[i + offset:i + offset + 512])
            if seg is not None and seg.audio.size:
                segments.append(seg)

    if not segments:
        print("FAIL: VAD produced no segment from speech fixture")
        return 1
    print(f"VAD: {len(segments)} segment(s), "
          f"durations={[round(s.duration_s, 2) for s in segments]}")

    results = []
    for seg in segments:
        r = engine.transcribe(seg.audio, language="pt",
                              beam_size=int(cfg.get("voice.beam_size", 5)))
        results.append(r)
        total_ms = r.latency_ms
        print(f"transcript.final: '{r.text}' (rtf={r.rtf:.2f}, "
              f"stt_latency={total_ms:.0f}ms)")

    text = " ".join(r.text for r in results if r.text)
    low = text.lower()
    keywords_hit = sum(k in low for k in ("nyra", "home", "assistant"))
    gate_b = keywords_hit >= 2 and bool(text.strip())
    print(f"GATE B (fixture): {'PASS' if gate_b else 'FAIL'} "
          f"(keywords {keywords_hit}/3)")

    if args.no_send:
        print("GATE C: SKIPPED (--no-send)")
        return 0 if gate_b else 1

    # --- Gate C: real NYRA --------------------------------------------------
    from app.events import HealthRegistry, HealthState
    from app.nyra.client import NyraHttpClient
    from app.diagnostics.metrics import Metrics

    health = HealthRegistry(bus)
    metrics = Metrics()
    client = NyraHttpClient(cfg, bus, health, metrics)
    if not client.reachable():
        print("GATE C: FAIL - NYRA unreachable")
        return 1
    health.set("nyra", HealthState.READY)
    t0 = time.perf_counter()
    data = client.send_transcript(text)
    elapsed = (time.perf_counter() - t0) * 1000
    if not data:
        print("GATE C: FAIL - transcript rejected/dropped")
        return 1
    reply = str(data.get("response", ""))[:200]
    print(f"GATE C: PASS - turn={data.get('turn_id', '')[:16]}... "
          f"transport={elapsed:.0f}ms")
    print(f"NYRA response: {reply}")
    client.close()
    return 0 if gate_b else 1


if __name__ == "__main__":
    sys.exit(main())
