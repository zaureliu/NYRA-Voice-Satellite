"""Status tab (PARTE 46/48): health rows, level meter, transcripts, controls."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .. import platform_windows as pw
from ..events import EventType
from .bridge import dot_html
from .theme import ACCENT, STATE_COLOR, TEXT_DIM


class StatusTab(QWidget):
    requestPipelineRestart = Signal()

    SUBSYSTEMS = [
        ("nyra", "NYRA"),
        ("audio.capture", "Mic"),
        ("stt", "STT"),
        ("vad", "VAD"),
        ("dsp.chain", "DSP"),
        ("audio.loopback", "Loopback"),
        ("voice.bridge", "ExtBridge"),
    ]

    def __init__(self, controller) -> None:
        super().__init__()
        self.controller = controller
        self.muted = False
        self.listening = True
        self._assistant = "IDLE"
        self._health: dict[str, tuple[str, str]] = {
            k: ("DISABLED", "") for k, _ in self.SUBSYSTEMS
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        title_row = QHBoxLayout()
        title = QLabel("NYRA Voice Satellite")
        title.setObjectName("title")
        self.overall = QLabel()
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self.overall)
        layout.addLayout(title_row)

        self.rows: dict[str, QLabel] = {}
        for key, label in self.SUBSYSTEMS:
            row = QLabel()
            row.setTextFormat(Qt.RichText)
            self.rows[key] = row
            layout.addWidget(row)

        layout.addWidget(QLabel("Input Level"))
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        layout.addWidget(self.level_bar)

        layout.addWidget(QLabel("Assistant"))
        self.assistant_lbl = QLabel(self._assistant)
        self.assistant_lbl.setObjectName("panel")
        layout.addWidget(self.assistant_lbl)

        heard_label = QLabel("Last heard")
        heard_label.setProperty("class", "dim")
        layout.addWidget(heard_label)
        self.last_heard = QLabel("—")
        self.last_heard.setWordWrap(True)
        layout.addWidget(self.last_heard)

        response_label = QLabel(f"<span style='color:{ACCENT};'>NYRA</span>")
        layout.addWidget(response_label)
        self.last_response = QLabel("—")
        self.last_response.setWordWrap(True)
        layout.addWidget(self.last_response)

        btns = QHBoxLayout()
        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(self._toggle_mute)
        self.ptt_btn = QPushButton("Push to Talk (hold)")
        self.ptt_btn.pressed.connect(lambda: self.controller.pipeline and
                                      self.controller.pipeline.set_ptt(True))
        self.ptt_btn.released.connect(lambda: self.controller.pipeline and
                                      self.controller.pipeline.set_ptt(False))
        btns.addWidget(self.mute_btn)
        btns.addWidget(self.ptt_btn)
        btns.addStretch(1)
        layout.addLayout(btns)

        self.autostart_cb = QCheckBox("Start with Windows")
        self.autostart_cb.setChecked(pw.autostart_enabled())
        self.autostart_cb.toggled.connect(self._toggle_autostart)
        layout.addWidget(self.autostart_cb)

        self.mode_lbl = QLabel()
        self.mode_lbl.setStyleSheet(f"color:{TEXT_DIM};")
        layout.addWidget(self.mode_lbl)
        layout.addStretch(1)

        # initial paint from current snapshot
        snap = controller.ctx.health.snapshot()
        for key, _ in self.SUBSYSTEMS:
            if key in snap:
                info = snap[key]
                self._health[key] = (info["state"], info["detail"])
        self._repaint_rows()
        self._set_overall()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll_level)
        self.timer.start(120)

    # ------------------------------------------------------------- wiring
    def connect_bridge(self, bridge) -> None:
        bridge.healthChanged.connect(self._on_health)
        bridge.eventReceived.connect(self._on_event)

    def _on_health(self, subsystem: str, state: str, detail: str) -> None:
        if subsystem in self.rows:
            self._health[subsystem] = (state, detail)
            self._repaint_rows()
            self._set_overall()

    def _on_event(self, etype: str, payload_json: str) -> None:
        payload = json.loads(payload_json)
        if etype == EventType.TRANSCRIPT_FINAL:
            text = str(payload.get("text", ""))
            self.last_heard.setText(f"“{text}”")
        elif etype == EventType.TRANSCRIPT_PARTIAL:
            self.last_heard.setText(f"… {payload.get('text', '')}")
        elif etype == EventType.NYRA_RESPONSE:
            text = str(payload.get("text", ""))
            self.last_response.setText(f"“{text[:400]}”")
        elif etype == EventType.NYRA_STATE:
            assistant = payload.get("assistant")
            if assistant:
                self._assistant = assistant.upper()
                self.assistant_lbl.setText(self._assistant)
            elif "state" in payload:
                pass  # connection state handled via health rows

    # ------------------------------------------------------------ helpers
    def _poll_level(self) -> None:
        pipeline = self.controller.pipeline
        dbfs = -120.0
        if pipeline is not None:
            try:
                dbfs = float(pipeline.ctx.metrics.snapshot()["gauges"]
                             .get("input_level_dbfs", -120))
            except Exception:  # noqa: BLE001
                pass
        pct = max(0, min(100, int((dbfs + 60) * 100 / 60)))
        self.level_bar.setValue(pct)

    def _repaint_rows(self) -> None:
        mode = str(self.controller.ctx.config.get("voice.mode", "always_listening"))
        self.mode_lbl.setText(
            f"mode={mode} · satellite_id={self.controller.ctx.config.get('satellite.id')}"
        )
        for key, label in self.SUBSYSTEMS:
            state, detail = self._health.get(key, ("DISABLED", ""))
            color = STATE_COLOR.get(state, TEXT_DIM)
            shown = f"{label}: {state}"
            if detail:
                shown += f" — {detail[:48]}"
            self.rows[key].setText(dot_html(color, shown))

    def _set_overall(self) -> None:
        states = [s for s, _ in self._health.values()]
        if any(s in ("FAILED",) for s in states):
            overall, color = "FAILED", STATE_COLOR["FAILED"]
        elif any(s in ("DEGRADED", "RECONNECTING") for s in states):
            overall, color = "DEGRADED", STATE_COLOR["DEGRADED"]
        elif all(s in ("READY", "CONNECTED", "DISABLED") for s in states):
            overall, color = "READY", STATE_COLOR["READY"]
        else:
            overall, color = "STARTING", STATE_COLOR["STARTING"]
        self.overall.setText(dot_html(color, overall))

    def _toggle_mute(self, checked: bool) -> None:
        self.muted = checked
        self.mute_btn.setText("Unmute" if checked else "Mute")
        if self.controller.pipeline is not None:
            self.controller.pipeline.set_muted(checked)

    def set_listening(self, enabled: bool) -> None:
        self.listening = enabled
        if self.controller.pipeline is not None:
            self.controller.pipeline.capture.set_listening(enabled)
            if not enabled:
                self.controller.pipeline.segmenter.abort()

    def refresh_mode_label(self) -> None:
        self._repaint_rows()

    def _toggle_autostart(self, checked: bool) -> None:
        ok = pw.set_autostart(checked)
        if not ok:
            self.autostart_cb.blockSignals(True)
            self.autostart_cb.setChecked(not checked)
            self.autostart_cb.blockSignals(False)
