"""Long-run stability test (PARTE 83): background listening with periodic sampling.

Usage:
    .venv\\Scripts\\python.exe scripts\\longrun.py --minutes 15 [--report logs\\longrun_report.json]

Samples every 30s: process RSS, threads, handles, capture counters,
nyra reconnects. Writes a JSON report with PASS/FAIL verdict.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")

import psutil


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=15.0)
    parser.add_argument("--no-send", action="store_true", default=True)
    parser.add_argument("--report", default="logs/longrun_report.json")
    args = parser.parse_args()

    from app.bootstrap import Bootstrap
    from app.pipeline import VoicePipeline

    ctx = Bootstrap(log_level="INFO", console=False).run()
    ctx.config.set("nyra.connect_on_start", True, persist=False)
    pipeline = VoicePipeline(ctx)
    pipeline.start()

    proc = psutil.Process()
    samples: list[dict] = []
    t_start = time.time()
    deadline = t_start + args.minutes * 60

    print(f"long-run started for {args.minutes:.0f} min")
    crashed = False
    try:
        while time.time() < deadline:
            time.sleep(30)
            try:
                io_ok = pipeline.capture.stats.frames > 0
            except Exception:  # noqa: BLE001
                io_ok = False
                crashed = True
                break
            samples.append({
                "t_s": round(time.time() - t_start, 1),
                "rss_mb": round(proc.memory_info().rss / 1024**2, 1),
                "threads": proc.num_threads(),
                "handles": proc.num_handles(),
                "capture_frames": pipeline.capture.stats.frames,
                "overruns": pipeline.capture.stats.overruns,
                "device_resets": pipeline.capture.stats.device_resets,
                "ws_reconnects": pipeline.ws.reconnects,
                "nyra_state": str(pipeline.ws.state),
                "dropped_transcripts": pipeline.nyra_http.dropped_transcripts,
            })
            s = samples[-1]
            print(f"[{s['t_s']:>6}s] rss={s['rss_mb']}MB thr={s['threads']} "
                  f"hdl={s['handles']} frames={s['capture_frames']} "
                  f"ws={s['nyra_state']}")
    finally:
        pipeline.stop()
        from app.bootstrap import shutdown as bs_shutdown

        bs_shutdown(ctx)

    first, last = (samples[0], samples[-1]) if samples else ({}, {})
    rss_growth = (last.get("rss_mb", 0) - first.get("rss_mb", 0)) if len(samples) >= 2 else 0
    total_overruns = last.get("overruns", 0)
    total_resets = last.get("device_resets", 0)
    passed = (not crashed and len(samples) >= max(1, int(args.minutes * 2)) - 1
              and rss_growth < 150 and total_overruns == 0)

    report = {
        "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t_start)),
        "duration_min": round((time.time() - t_start) / 60, 1),
        "samples": samples,
        "summary": {
            "crashed": crashed,
            "rss_growth_mb": rss_growth,
            "overruns": total_overruns,
            "device_resets": total_resets,
            "ws_reconnects": last.get("ws_reconnects", 0),
            "dropped_transcripts": last.get("dropped_transcripts", 0),
            "final_nyra_state": last.get("nyra_state", "n/a"),
        },
        "pass": passed,
    }
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"LONG-RUN: {'PASS' if passed else 'FAIL'} -> {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
