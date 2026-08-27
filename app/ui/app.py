"""Main window + application controller (PARTE 46/47/54)."""

from __future__ import annotations

import logging

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QLabel,
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QTabWidget,
)

from .. import platform_windows as pw
from .bridge import EventBridge
from .dashboard import StatusTab
from .diagnostics import DiagnosticsTab
from .settings import AudioTab, ConnectionTab, VoiceTab
from .theme import stylesheet
from .tray import TrayController

log = logging.getLogger(__name__)


class Controller:
    """Owns bootstrap context + pipeline lifecycle; single shutdown path."""

    def __init__(self, ctx, window) -> None:
        self.ctx = ctx
        self.window = window
        self.pipeline = None
        self._shutting_down = False

    # ------------------------------------------------------------------ api
    def start_pipeline(self) -> None:
        if self.pipeline is not None:
            return
        from ..pipeline import VoicePipeline

        self.pipeline = VoicePipeline(self.ctx)
        self.pipeline.start()
        log.info("pipeline started (controller)")

    def restart_pipeline(self) -> None:
        if self.pipeline is None:
            self.start_pipeline()
            return
        log.info("restarting pipeline (settings changed)")
        self.pipeline.stop()
        self.pipeline = None
        self.start_pipeline()

    def reconnect_nyra(self) -> None:
        pipeline = self.pipeline
        if pipeline is None:
            return
        pipeline.ws.stop()
        pipeline.ws.start()

    def set_send_to_nyra(self, enabled: bool) -> None:
        self.ctx.config.set("nyra.connect_on_start", enabled, persist=True)
        if self.pipeline is not None:
            self.pipeline.send_to_nyra = enabled

    # ------------------------------------------------------------- bridge api
    def _bridge_server(self):
        return self.ctx.services.get("voice_bridge")

    def start_pipeline(self) -> None:
        if self.pipeline is not None:
            return
        from ..pipeline import VoicePipeline

        self.pipeline = VoicePipeline(self.ctx)
        self.pipeline.start()
        log.info("pipeline started (controller)")
        from ..bootstrap import maybe_start_bridge

        maybe_start_bridge(self.ctx)

    def start_bridge(self) -> str:
        from ..bootstrap import stop_bridge
        from ..integrations.voice_bridge import VoiceBridgeServer

        server = self._bridge_server()
        if server is None:
            stop_bridge(self.ctx)
            server = VoiceBridgeServer(self.ctx)
            self.ctx.services["voice_bridge"] = server
        else:
            server.stop()
        status = server.start()
        if server.state == "READY" and not bool(self.ctx.config.get("bridge.enabled")):
            # explicit Start click is an explicit intent to run the bridge
            self.ctx.config.set("bridge.enabled", True)
        return str(status.get("state"))

    def stop_bridge(self) -> str:
        from ..bootstrap import stop_bridge

        stop_bridge(self.ctx)
        return "STOPPED"

    def restart_bridge(self) -> str:
        server = self._bridge_server()
        if server is None:
            return self.start_bridge()
        status = server.restart()
        return str(status.get("state"))

    def run_bridge_test(self) -> dict:
        server = self._bridge_server()
        if server is None or not server.status().get("running"):
            return {"ok": False, "error": "bridge not running"}
        return server.test()

    def reset_bridge_defaults(self) -> None:
        from ..config import DEFAULTS

        for key, value in DEFAULTS["bridge"].items():
            self.ctx.config.set(f"bridge.{key}", value, persist=False)
        self.ctx.config.save()

    def shutdown_app(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        log.info("shutdown requested")
        try:
            from ..bootstrap import stop_bridge

            stop_bridge(self.ctx)
            if self.pipeline is not None:
                self.pipeline.stop()
                self.pipeline = None
        finally:
            if self.ctx.config.dirty:
                self.ctx.config.save()
            from ..bootstrap import shutdown as bs_shutdown

            bs_shutdown(self.ctx)
        self.window.app_quit.emit()


class MainWindow(QMainWindow):
    from PySide6.QtCore import Signal as _Sig  # local alias to keep imports tight

    app_quit = _Sig()

    def __init__(self, ctx) -> None:
        super().__init__()
        self.setWindowTitle(pw.WINDOW_TITLE)
        self.resize(520, 640)
        self.setStyleSheet(stylesheet())
        self.ctx = ctx
        self.controller = Controller(ctx, self)
        self.bridge = EventBridge(ctx.bus)

        tabs = QTabWidget()
        self.status_tab = StatusTab(self.controller)
        self.audio_tab = AudioTab(self.controller)
        self.voice_tab = VoiceTab(self.controller)
        self.connection_tab = ConnectionTab(self.controller)
        self.diagnostics_tab = DiagnosticsTab(self.controller)
        for tab in (self.status_tab, self.audio_tab, self.voice_tab,
                    self.connection_tab, self.diagnostics_tab):
            tabs.addTab(tab, type(tab).__name__.removesuffix("Tab"))
        self.setCentralWidget(tabs)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("starting…")

        # wiring
        self.status_tab.connect_bridge(self.bridge)
        self.audio_tab.applyRequested.connect(self.controller.restart_pipeline)
        self.voice_tab.applyRequested.connect(
            lambda: (self.status_tab.refresh_mode_label(),
                     self.controller.restart_pipeline()))
        self.connection_tab.reconnectRequested.connect(self._apply_and_reconnect)
        self.bridge.healthChanged.connect(self._on_health_statusbar)
        self.bridge.eventReceived.connect(self._on_event_statusbar)

        self.tray = TrayController(self)

        self.quit_action = QAction("Exit", self)

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self.controller.start_pipeline()
        self.tray.show()
        self.status_bar.showMessage("running")

    def closeEvent(self, event) -> None:  # noqa: N802
        # PARTE 53: closing hides to tray; Exit via tray/menu ends fully.
        if self.controller._shutting_down:
            event.accept()
            return
        event.ignore()
        self.hide()
        self.tray.tray.showMessage(
            "NYRA Voice Satellite", "Still listening - use tray Exit to quit.",
            QSystemTrayIcon.MessageIcon.Information, 2500,
        )
        from PySide6.QtWidgets import QSystemTrayIcon

        _ = QSystemTrayIcon  # keep reference stable for lints

    # --------------------------------------------------------------- helpers
    def _apply_and_reconnect(self) -> None:
        self.connection_tab.apply_endpoints()
        pipeline = self.controller.pipeline
        if pipeline is not None:
            pipeline.http_endpoint = self.connection_tab.http_edit.text().rstrip("/")
            pipeline.nyra_http.http_endpoint = pipeline.http_endpoint
            pipeline.ws_endpoint = self.connection_tab.ws_edit.text().strip()
            pipeline.ws.ws_endpoint = pipeline.ws_endpoint
        self.controller.reconnect_nyra()

    def _on_health_statusbar(self, subsystem: str, state: str, detail: str) -> None:
        short = {"nyra": "nyra", "audio.capture": "mic"}.get(subsystem, subsystem)
        self.status_bar.showMessage(f"{short}: {state} {detail}".strip())

    def _on_event_statusbar(self, etype: str, payload_json: str) -> None:
        if etype == "error":
            try:
                import json

                detail = json.loads(payload_json).get("detail", "")
            except Exception:  # noqa: BLE001
                detail = ""
            QMessageBox.warning(self, "Satellite error", detail or "Unknown error")
