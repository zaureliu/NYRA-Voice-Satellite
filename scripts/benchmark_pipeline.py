"""Pipeline benchmark across audio profiles (PARTE 64/73).

Runs the generated PT-BR fixture through DSP+VAD+STT per profile preset,
collects median/p95 latencies, RTF and process RSS, then rewrites the results
table in docs/performance.md between BEGIN/END markers. Bounded runtime.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
import wave
from pathlib import Path

import numpy as np
import psutil

sys.path.insert(0, ".")

FIXTURE = Path("data/cache/fixtures/speech_ptbr.wav")
DOC = Path("docs/performance.md")
PROFILES = ("low_latency", "balanced", "max_quality")


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32767


class ProfileCfg(dict):
    def get(self, key, default=None):
        if "." in key:
            parts = key.split(".")
            node = self
            for p in parts:
                if not isinstance(node, dict) or p not in node:
                    return default
                node = node[p]
            return node
        return super().get(key, default)


def profile_cfg(name: str, base: dict) -> ProfileCfg:
    import json

    presets = json.loads(Path("config/profiles.json").read_text(encoding="utf-8"))
    merged = json.loads(json.dumps(base))
    for section, values in (presets.get("profiles", {}).get(name, {}) or {}).items():
        if isinstance(values, dict):
            merged.setdefault(section, {}).update(values)
        else:
            merged[section] = values
    merged.setdefault("audio", {})["target_sample_rate"] = 16000
    merged.setdefault("audio", {})["sample_rate_capture"] = 48000
    merged["audio"]["frame_ms"] = 10 if name == "low_latency" else 20
    merged["dsp"]["noise_suppression_enabled"] = name == "max_quality"
    return ProfileCfg(merged)


def bench_profile(name: str, audio: np.ndarray, engine, repeats: int = 3) -> dict:
    from app.dsp.pipeline import DspChain
    from app.speech.endpointing import SpeechSegmenter
    from app.speech.vad import SileroVad, VadFramePump

    cfg = profile_cfg(name, {"voice": {}, "dsp": {}})
    frame_ms = int(cfg.get("audio.frame_ms"))
    chain = DspChain(cfg, rate=16000, frame_ms=frame_ms)
    vad = VadFramePump(SileroVad())
    seg = SpeechSegmenter(endpoint_ms=int(cfg.get("voice.endpointing_ms", 400)))

    proc = psutil.Process()
    rss0 = proc.memory_info().rss / 1024**2

    dsp_ms, vad_us, seg_durs = [], [], []
    t_end = None
    segments = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        for i in range(0, audio.size - 512 + 1, 512):
            chunk = audio[i:i + 512]
            d0 = time.perf_counter()
            processed = chain.process(chunk)
            dsp_ms.append((time.perf_counter() - d0) * 1000 / max(1, chunk.size / 16000 * 1000) * frame_ms)
            v0 = time.perf_counter()
            for off, prob in vad.process_chunk(processed):
                s = seg.feed(prob, t0 + (i + off) / 16000.0,
                             processed[off:off + 512])
                if s is not None and s.audio.size:
                    segments.append(s)
                    t_end = time.perf_counter()
            vad_us.append((time.perf_counter() - v0) * 1e6 / max(1, processed.size / 512))

    stt_lat, rtfs = [], []
    for s in segments[-repeats * 2:]:
        r = engine.transcribe(s.audio, language="pt",
                              beam_size=int(cfg.get("voice.beam_size", 5)))
        stt_lat.append(r.latency_ms)
        rtfs.append(r.rtf)

    rss1 = proc.memory_info().rss / 1024**2
    return {
        "profile": name,
        "frame_ms": frame_ms,
        "beam": int(cfg.get("voice.beam_size", 5)),
        "endpointing_ms": int(cfg.get("voice.endpointing_ms", 400)),
        "stages": " ".join(s for s, _ in chain.stages),
        "dsp_median_ms": round(statistics.median(dsp_ms), 2) if dsp_ms else -1,
        "dsp_p95_ms": round(np.percentile(dsp_ms, 95), 2) if dsp_ms else -1,
        "vad_median_us": round(statistics.median(vad_us), 1) if vad_us else -1,
        "segments": len(segments),
        "stt_median_ms": round(statistics.median(stt_lat), 0) if stt_lat else -1,
        "rtf": round(float(np.mean(rtfs)), 2) if rtfs else -1,
        "rss_delta_mb": round(rss1 - rss0, 1),
        "cpu_percent": psutil.cpu_percent(interval=0.2),
    }


def render(rows: list[dict]) -> str:
    lines = [
        "| profile | frame | beam | endpoint | stages | dsp/frame median/p95 | "
        "vad/frame | stt median | RTF | RSS delta |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['profile']} | {r['frame_ms']}ms | {r['beam']} | "
            f"{r['endpointing_ms']}ms | `{r['stages']}` | "
            f"{r['dsp_median_ms']} / {r['dsp_p95_ms']} ms | "
            f"{r['vad_median_us']} µs | {r['stt_median_ms']} ms | {r['rtf']} | "
            f"{r['rss_delta_mb']} MB |"
        )
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="base")
    args = parser.parse_args()

    if not FIXTURE.is_file():
        print("run scripts/gen_fixtures.py first")
        return 1
    audio = load_wav(FIXTURE)

    from app.speech.stt import FasterWhisperEngine

    engine = FasterWhisperEngine(model_name=args.model)
    engine.load()

    rows = [bench_profile(p, audio, engine, repeats=3) for p in PROFILES]
    table = render(rows)

    header = (
        f"# Performance (PARTE 64/73)\n\n"
        f"Measured on this host, fixture `speech_ptbr.wav`, model `{args.model}`, CPU int8.\n"
        f"Generated by scripts/benchmark_pipeline.py — targets are PARTE 64, not guarantees.\n"
    )
    footer = (
        "\n## Targets (PARTE 64)\n\n"
        "- dsp/frame < 20–30 ms · VAD reaction < 100 ms · endpointing 350–500 ms (balanced)\n"
        "- speech-end → transcript ≤ 800 ms median (hardware permitting)\n\n"
        "## Notes\n\n- STT median here is decode-only; live path adds endpointing wait.\n"
    )
    DOC.write_text(header + "\n" + table + "\n" + footer, encoding="utf-8")
    print(table)
    print(f"\nwritten -> {DOC}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
