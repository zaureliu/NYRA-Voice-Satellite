"""NYRA Voice Satellite - entry point.

Modes:
    python -m app.main                GUI (default) with system tray
    python -m app.main --check        bootstrap status report and exit
    python -m app.main --listen [S]   headless voice pipeline for S seconds
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading

log = logging.getLogger(__name__)


def _run_check(ctx) -> int:  # pragma: no cover - thin wrapper
    from .config import LOG_DIR, PROJECT_ROOT

    report = {
        "project_root": str(PROJECT_ROOT),
        "logs": str(LOG_DIR),
        "satellite_id": ctx.config.get("satellite.id"),
        "health": ctx.health.snapshot(),
        "audio_inputs": [d.as_dict() for d in ctx.services.get("audio_inputs", [])],
        "audio_outputs": [d.as_dict() for d in ctx.services.get("audio_outputs", [])],
    }
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    failed = [n for n, i in ctx.health.snapshot().items() if i["state"] == "FAILED"]
    return 1 if failed else 0


def _run_listen(ctx, seconds: float, on_pipeline_started=None) -> int:
    from .pipeline import VoicePipeline

    pipeline = VoicePipeline(ctx)
    stop_holder = {"stop": False}

    def handle_sigint(signum, frame):  # noqa: ANN001
        stop_holder["stop"] = True

    signal.signal(signal.SIGINT, handle_sigint)
    pipeline.start()
    if on_pipeline_started is not None:
        try:
            on_pipeline_started()
        except Exception:  # noqa: BLE001 - bridge must not kill the pipeline run
            log.exception("voice bridge failed to start")
    try:
        waited = 0.0
        while waited < seconds and not stop_holder["stop"]:
            threading.Event().wait(1.0)
            waited += 1.0
    finally:
        pipeline.stop()
        from .bootstrap import shutdown as bs_shutdown

        bs_shutdown(ctx)

    snap = ctx.metrics.snapshot()
    out = {
        "last_transcript": getattr(pipeline, "last_transcript", None),
        "nyra_state": str(pipeline.ws.state),
        "dropped_transcripts": pipeline.nyra_http.dropped_transcripts,
        "capture_stats": {
            "frames": pipeline.capture.stats.frames,
            "overruns": pipeline.capture.stats.overruns,
            "device_resets": pipeline.capture.stats.device_resets,
        },
        "metrics": snap,
    }
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nyra-voice-satellite")
    parser.add_argument("--check", action="store_true", help="bootstrap status only")
    parser.add_argument("--listen", nargs="?", const=30.0, type=float, metavar="SECONDS",
                        help="headless voice pipeline run")
    parser.add_argument("--no-send", action="store_true", help="do not submit to NYRA")
    parser.add_argument("--tray", action="store_true", help="(GUI alias; default)")
    parser.add_argument("--workdir", default=None, help="dev helper: project root")
    parser.add_argument("--log-level", default="INFO",
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = parser.parse_args(argv)

    if args.workdir:
        sys.path.insert(0, args.workdir)

    from .bootstrap import Bootstrap
    from .bootstrap import maybe_start_bridge
    from .bootstrap import shutdown as bs_shutdown

    ctx = Bootstrap(log_level=args.log_level).run()

    if args.check:
        code = _run_check(ctx)
        bs_shutdown(ctx)
        return code
    if args.listen is not None:
        if args.no_send:
            ctx.config.set("nyra.connect_on_start", False, persist=False)

        def _start_bridge_after_pipeline() -> None:
            maybe_start_bridge(ctx)

        return _run_listen(ctx, args.listen,
                           on_pipeline_started=_start_bridge_after_pipeline)

    # ---------------------------------------------------------------- GUI
    from .platform_windows import acquire_single_instance, focus_existing_window

    if not acquire_single_instance():
        log.warning("another instance is running; focusing it")
        focus_existing_window()
        return 0

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("NYRA Voice Satellite")

    from .ui.app import MainWindow

    window = MainWindow(ctx)

    def quit_app() -> None:
        app.quit()

    window.app_quit.connect(quit_app)
    window.start()
    window.show()

    code = app.exec()
    bs_shutdown(ctx)
    return code


if __name__ == "__main__":
    sys.exit(main())
