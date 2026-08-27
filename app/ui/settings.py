"""Audio / Voice / Connection tabs (PARTE 49-51): real persisted controls only."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

STT_MODELS = ["tiny", "base", "small"]
LANGS = [("pt", "Português (pt)"), ("auto", "Auto-detect")]
MODES = [
    ("always_listening", "Always Listening"),
    ("wake_word", "Wake Word"),
    ("push_to_talk", "Push to Talk"),
]
PROFILES = ["low_latency", "balanced", "max_quality"]


class AudioTab(QWidget):
    applyRequested = Signal()

    def __init__(self, controller) -> None:
        super().__init__()
        self.controller = controller
        cfg = controller.ctx.config
        form = QFormLayout(self)
        form.setContentsMargins(12, 12, 12, 12)

        self.input_combo = QComboBox()
        self._fill_inputs()
        current = cfg.get("audio.input_device_id")
        if current:
            idx = self.input_combo.findData(current)
            self.input_combo.setCurrentIndex(max(0, idx))
        form.addRow("Input device", self.input_combo)

        self.profile_combo = QComboBox()
        self.profile_combo.addItems(PROFILES)
        self.profile_combo.setCurrentText(str(cfg.get("audio.profile")))
        form.addRow("Profile", self.profile_combo)

        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(10, 40)
        self.frame_spin.setSuffix(" ms")
        self.frame_spin.setValue(int(cfg.get("audio.frame_ms", 20)))
        form.addRow("Frame size", self.frame_spin)

        self.ns_cb = QCheckBox("Noise suppression (spectral gate, BASIC)")
        self.ns_cb.setChecked(bool(cfg.get("dsp.noise_suppression_enabled")))
        form.addRow("", self.ns_cb)

        self.agc_cb = QCheckBox("AGC (target -20 dBFS)")
        self.agc_cb.setChecked(bool(cfg.get("dsp.agc_enabled")))
        form.addRow("", self.agc_cb)

        self.gate_cb = QCheckBox("Noise gate")
        self.gate_cb.setChecked(bool(cfg.get("dsp.noise_gate_enabled")))
        form.addRow("", self.gate_cb)

        self.loopback_cb = QCheckBox("Loopback monitor (self-listening guard)")
        self.loopback_cb.setChecked(bool(cfg.get("audio.loopback_monitor_enabled", True)))
        form.addRow("", self.loopback_cb)

        note = QLabel("Changes take effect after pipeline restart.")
        note.setProperty("class", "dim")
        form.addRow(note)

        row = QHBoxLayout()
        self.apply_btn = QPushButton("Apply & restart pipeline")
        self.apply_btn.clicked.connect(self._apply)
        rescan = QPushButton("Rescan devices")
        rescan.clicked.connect(self._fill_inputs)
        row.addWidget(self.apply_btn)
        row.addWidget(rescan)
        row.addStretch(1)
        form.addRow(row)

    def _fill_inputs(self) -> None:
        from ..audio.devices import enumerate_devices

        inputs, _ = enumerate_devices()
        self.controller.ctx.services["audio_inputs"] = inputs
        self.input_combo.blockSignals(True)
        self.input_combo.clear()
        default_idx = 0
        for i, dev in enumerate(inputs):
            label = f"{dev.name} [{dev.backend.value}]"
            self.input_combo.addItem(label, dev.device_id)
            if dev.is_default:
                default_idx = i
        cfg_id = self.controller.ctx.config.get("audio.input_device_id")
        idx = self.input_combo.findData(cfg_id) if cfg_id else -1
        self.input_combo.setCurrentIndex(idx if idx >= 0 else default_idx)
        self.input_combo.blockSignals(False)

    def _apply(self) -> None:
        cfg = self.controller.ctx.config
        data = self.input_combo.currentData()
        cfg.set("audio.input_device_id", data, persist=True)
        profile = self.profile_combo.currentText()
        cfg.apply_profile(profile)
        # keep explicit frame spin authoritative over preset
        cfg.set("audio.frame_ms", int(self.frame_spin.value()))
        cfg.set("dsp.noise_suppression_enabled", self.ns_cb.isChecked())
        cfg.set("dsp.agc_enabled", self.agc_cb.isChecked())
        cfg.set("dsp.noise_gate_enabled", self.gate_cb.isChecked())
        cfg.set("audio.loopback_monitor_enabled", self.loopback_cb.isChecked())
        self.applyRequested.emit()


class VoiceTab(QWidget):
    applyRequested = Signal()

    def __init__(self, controller) -> None:
        super().__init__()
        self.controller = controller
        cfg = controller.ctx.config
        form = QFormLayout(self)
        form.setContentsMargins(12, 12, 12, 12)

        self.mode_combo = QComboBox()
        for value, label in MODES:
            self.mode_combo.addItem(label, value)
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(
            str(cfg.get("voice.mode")))))
        form.addRow("Mode", self.mode_combo)

        self.wake_cb = QCheckBox("Wake word enabled (keyword fallback)")
        self.wake_cb.setChecked(bool(cfg.get("voice.wake_word_enabled")))
        form.addRow("", self.wake_cb)

        self.wake_name = QComboBox()
        self.wake_name.setEditable(True)
        self.wake_name.addItems(["nyra"])
        self.wake_name.setCurrentText(str(cfg.get("voice.wake_word_name")))
        form.addRow("Wake word", self.wake_name)

        self.followup = QDoubleSpinBox()
        self.followup.setRange(0.0, 300.0)
        self.followup.setSuffix(" s")
        self.followup.setValue(float(cfg.get("voice.followup_window_s", 30)))
        form.addRow("Follow-up window", self.followup)

        self.endpointing = QSpinBox()
        self.endpointing.setRange(150, 1500)
        self.endpointing.setSuffix(" ms")
        self.endpointing.setValue(int(cfg.get("voice.endpointing_ms", 400)))
        form.addRow("Endpointing (final silence)", self.endpointing)

        self.lang_combo = QComboBox()
        for value, label in LANGS:
            self.lang_combo.addItem(label, value)
        self.lang_combo.setCurrentIndex(max(0, self.lang_combo.findData(
            str(cfg.get("voice.language")))))
        form.addRow("Language", self.lang_combo)

        self.model_combo = QComboBox()
        self.model_combo.addItems(STT_MODELS)
        self.model_combo.setCurrentText(str(cfg.get("voice.stt_model")))
        form.addRow("STT model", self.model_combo)

        self.partials_cb = QCheckBox("Partial transcripts (UI feedback only)")
        self.partials_cb.setChecked(bool(cfg.get("voice.partials_enabled", True)))
        form.addRow("", self.partials_cb)

        note = QLabel("Model change re-downloads once (~size on screen) then caches.")
        note.setProperty("class", "dim")
        form.addRow(note)

        btn_row = QHBoxLayout()
        apply = QPushButton("Apply & restart pipeline")
        apply.clicked.connect(self._apply)
        btn_row.addWidget(apply)
        btn_row.addStretch(1)
        form.addRow(btn_row)

    def _apply(self) -> None:
        cfg = self.controller.ctx.config
        cfg.set("voice.mode", str(self.mode_combo.currentData()))
        cfg.set("voice.wake_word_enabled", self.wake_cb.isChecked())
        cfg.set("voice.wake_word_name", self.wake_name.currentText().strip() or "nyra")
        cfg.set("voice.followup_window_s", float(self.followup.value()))
        cfg.set("voice.endpointing_ms", int(self.endpointing.value()))
        cfg.set("voice.language", str(self.lang_combo.currentData()))
        cfg.set("voice.stt_model", self.model_combo.currentText())
        cfg.set("voice.partials_enabled", self.partials_cb.isChecked())
        self.applyRequested.emit()


class ConnectionTab(QWidget):
    reconnectRequested = Signal()

    def __init__(self, controller) -> None:
        super().__init__()
        self.controller = controller
        cfg = controller.ctx.config
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(form)

        self.http_edit = QLineEdit(str(cfg.get("nyra.http_endpoint")))
        form.addRow("NYRA HTTP endpoint", self.http_edit)
        self.ws_edit = QLineEdit(str(cfg.get("nyra.ws_endpoint")))
        form.addRow("NYRA WS endpoint", self.ws_edit)

        proto_lbl = QLabel("nyra.voice.v1 (chat + ws bridge)")
        proto_lbl.setProperty("class", "dim")
        form.addRow("Protocol", proto_lbl)

        sat_lbl = QLabel(str(cfg.get("satellite.id")))
        form.addRow("Satellite ID", sat_lbl)

        self.auto_cb = QCheckBox("Connect to NYRA on start")
        self.auto_cb.setChecked(bool(cfg.get("nyra.connect_on_start", True)))
        self.auto_cb.toggled.connect(
            lambda v: self.controller.ctx.config.set("nyra.connect_on_start", bool(v))
        )
        form.addRow("", self.auto_cb)

        state_row = QHBoxLayout()
        self.state_lbl = QLabel("—")
        test_btn = QPushButton("Test Connection")
        test_btn.clicked.connect(self._test_connection)
        reconnect_btn = QPushButton("Reconnect NYRA")
        reconnect_btn.clicked.connect(self.reconnectRequested.emit)
        state_row.addWidget(self.state_lbl)
        state_row.addWidget(test_btn)
        state_row.addWidget(reconnect_btn)
        state_row.addStretch(1)
        form.addRow("Connection state", state_row)

        # ------------------------------------------------ External bridge
        outer.addWidget(self._build_bridge_section(cfg))

        outer.addStretch(1)

    # ------------------------------------------------------------ bridge UI
    def _build_bridge_section(self, cfg) -> QWidget:
        group = QGroupBox("External Voice Processor Bridge")
        form = QFormLayout(group)

        self.bridge_enabled = QCheckBox("Bridge Enabled")
        self.bridge_enabled.setChecked(bool(cfg.get("bridge.enabled")))
        form.addRow("", self.bridge_enabled)

        self.bridge_host = QLineEdit(str(cfg.get("bridge.bind_host")))
        form.addRow("Bind Host", self.bridge_host)

        self.bridge_port = QSpinBox()
        self.bridge_port.setRange(1, 65535)
        self.bridge_port.setValue(int(cfg.get("bridge.port", 8977)))
        form.addRow("Port", self.bridge_port)

        self.bridge_proto = QComboBox()
        self.bridge_proto.addItem("http (NYRA VoiceProcessorBridge)", "http")
        form.addRow("Protocol", self.bridge_proto)

        self.bridge_health_path = QLineEdit(str(cfg.get("bridge.health_path", "/health")))
        form.addRow("Health Path", self.bridge_health_path)

        self.bridge_auto_start = QCheckBox("Auto Start Bridge")
        self.bridge_auto_start.setChecked(bool(cfg.get("bridge.auto_start", True)))
        form.addRow("", self.bridge_auto_start)

        self.bridge_auto_reconnect = QCheckBox("Auto Reconnect")
        self.bridge_auto_reconnect.setChecked(bool(cfg.get("bridge.auto_reconnect", True)))
        form.addRow("", self.bridge_auto_reconnect)

        self.bridge_reconnect_s = QDoubleSpinBox()
        self.bridge_reconnect_s.setRange(1.0, 60.0)
        self.bridge_reconnect_s.setSuffix(" s")
        self.bridge_reconnect_s.setValue(float(cfg.get("bridge.reconnect_interval_s", 4.0)))
        form.addRow("Reconnect Interval", self.bridge_reconnect_s)

        self.bridge_timeout = QDoubleSpinBox()
        self.bridge_timeout.setRange(1.0, 30.0)
        self.bridge_timeout.setSuffix(" s")
        self.bridge_timeout.setValue(float(cfg.get("bridge.request_timeout_s", 5.0)))
        form.addRow("Request Timeout", self.bridge_timeout)

        self.bridge_fallback = QCheckBox("Fallback to Internal Voice when offline")
        self.bridge_fallback.setChecked(bool(cfg.get("bridge.fallback_internal", True)))
        form.addRow("", self.bridge_fallback)

        self.bridge_allow_lan = QCheckBox(
            "Allow LAN Bridge (required for non-loopback bind; default OFF)")
        self.bridge_allow_lan.setChecked(bool(cfg.get("bridge.allow_lan", False)))
        form.addRow("", self.bridge_allow_lan)

        btns = QHBoxLayout()
        save_btn = QPushButton("Save")
        save_btn.clicked.connect(lambda: self._bridge_command("save"))
        start_btn = QPushButton("Start Bridge")
        start_btn.clicked.connect(lambda: self._bridge_command("start"))
        stop_btn = QPushButton("Stop Bridge")
        stop_btn.clicked.connect(lambda: self._bridge_command("stop"))
        restart_btn = QPushButton("Restart Bridge")
        restart_btn.clicked.connect(lambda: self._bridge_command("restart"))
        test_btn = QPushButton("Test Bridge")
        test_btn.clicked.connect(lambda: self._bridge_command("test"))
        reset_btn = QPushButton("Reset Defaults")
        reset_btn.clicked.connect(self._reset_bridge_defaults)
        for btn in (save_btn, start_btn, stop_btn, restart_btn, test_btn, reset_btn):
            btns.addWidget(btn)
        btns.addStretch(1)
        form.addRow(btns)

        status_title = QLabel("Status")
        status_title.setProperty("class", "dim")
        form.addRow(status_title)
        self.bridge_status_lbl = QLabel("—")
        self.bridge_status_lbl.setTextFormat(Qt.RichText)
        self.bridge_status_lbl.setWordWrap(True)
        form.addRow("", self.bridge_status_lbl)
        self.bridge_test_lbl = QLabel("")
        self.bridge_test_lbl.setProperty("class", "dim")
        self.bridge_test_lbl.setWordWrap(True)
        form.addRow("", self.bridge_test_lbl)

        self._test_holder: dict | None = None
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._refresh_bridge_status)
        self._poll_timer.start(2000)
        return group

    def _collect_bridge_fields(self) -> dict:
        return {
            "enabled": bool(self.bridge_enabled.isChecked()),
            "bind_host": self.bridge_host.text().strip() or "127.0.0.1",
            "port": int(self.bridge_port.value()),
            "protocol": str(self.bridge_proto.currentData()),
            "health_path": self.bridge_health_path.text().strip() or "/health",
            "auto_start": bool(self.bridge_auto_start.isChecked()),
            "auto_reconnect": bool(self.bridge_auto_reconnect.isChecked()),
            "reconnect_interval_s": float(self.bridge_reconnect_s.value()),
            "request_timeout_s": float(self.bridge_timeout.value()),
            "fallback_internal": bool(self.bridge_fallback.isChecked()),
            "allow_lan": bool(self.bridge_allow_lan.isChecked()),
        }

    def _save_bridge_fields(self) -> str | None:
        from ..integrations.voice_bridge import (
            validate_bind_host,
            validate_health_path,
            validate_port,
        )

        cfg = self.controller.ctx.config
        fields = self._collect_bridge_fields()
        try:
            validate_bind_host(fields["bind_host"], fields["allow_lan"])
            validate_port(fields["port"])
            validate_health_path(fields["health_path"])
        except ValueError as exc:
            self._set_bridge_test_text(f"<span style='color:#ff6b6b;'>{exc}</span>")
            return str(exc)
        for key, value in fields.items():
            cfg.set(f"bridge.{key}", value, persist=False)
        cfg.save()
        self._set_bridge_test_text("saved")
        return None

    def _reset_bridge_defaults(self) -> None:
        self.controller.reset_bridge_defaults()
        cfg = self.controller.ctx.config
        self.bridge_enabled.setChecked(bool(cfg.get("bridge.enabled")))
        self.bridge_host.setText(str(cfg.get("bridge.bind_host")))
        self.bridge_port.setValue(int(cfg.get("bridge.port")))
        self.bridge_proto.setCurrentIndex(0)
        self.bridge_health_path.setText(str(cfg.get("bridge.health_path")))
        self.bridge_auto_start.setChecked(bool(cfg.get("bridge.auto_start")))
        self.bridge_auto_reconnect.setChecked(bool(cfg.get("bridge.auto_reconnect")))
        self.bridge_reconnect_s.setValue(float(cfg.get("bridge.reconnect_interval_s")))
        self.bridge_timeout.setValue(float(cfg.get("bridge.request_timeout_s")))
        self.bridge_fallback.setChecked(bool(cfg.get("bridge.fallback_internal")))
        self.bridge_allow_lan.setChecked(bool(cfg.get("bridge.allow_lan")))
        self._set_bridge_test_text("defaults restored")

    def _bridge_command(self, command: str) -> None:
        if command == "save":
            self._save_bridge_fields()
            return
        if command == "test":
            if self._save_bridge_fields():
                return
            server = self.controller._bridge_server()
            if server is None or not server.status().get("running"):
                self._test_holder = {"result": {
                    "ok": False,
                    "error": "bridge not running - press Start Bridge first",
                    "capabilities": {},
                }}
            else:
                self._set_bridge_test_text("testing…")
                self._test_holder = {}
                threading.Thread(target=self._run_bridge_test,
                                 args=(self._test_holder,), daemon=True).start()
            return
        if self._save_bridge_fields():
            return
        actions = {
            "start": self.controller.start_bridge,
            "stop": self.controller.stop_bridge,
            "restart": self.controller.restart_bridge,
        }
        action = actions.get(command)
        if action is not None:
            action()
            self._refresh_bridge_status(force=True)

    def _run_bridge_test(self, holder: dict) -> None:
        holder["result"] = self.controller.run_bridge_test()

    def _set_bridge_test_text(self, text: str) -> None:
        self.bridge_test_lbl.setText(text)

    def _refresh_bridge_status(self, force: bool = False) -> None:
        from .theme import ERR, OK, TEXT_DIM, WARN

        controller = self.controller
        pipeline = getattr(controller, "pipeline", None)
        core_state = "DISCONNECTED"
        if pipeline is not None and getattr(pipeline, "ws", None) is not None:
            core_state = str(pipeline.ws.state)
        elif bool(controller.ctx.config.get("nyra.connect_on_start", True)):
            core_state = "CONNECTING"

        server = controller._bridge_server()
        color_map = {
            "READY": OK, "STARTING": WARN, "DEGRADED": WARN,
            "FAILED": ERR, "PORT_IN_USE": ERR,
            "STOPPED": TEXT_DIM,
        }
        if server is None:
            enabled = bool(controller.ctx.config.get("bridge.enabled"))
            state_txt = "DISABLED" if not enabled else "STOPPED"
            state_color = TEXT_DIM
            bind_txt = (f"{controller.ctx.config.get('bridge.bind_host')}:"
                        f"{controller.ctx.config.get('bridge.port')}")
            caps_txt = "—"
            last_health = "—"
            last_error = ""
        else:
            status = server.status()
            state_txt = str(status["state"])
            state_color = color_map.get(state_txt, TEXT_DIM)
            bind_txt = status["bind"] or \
                f"{controller.ctx.config.get('bridge.bind_host')}:" \
                f"{controller.ctx.config.get('bridge.port')}"
            caps = [k for k, v in (status["capabilities"] or {}).items() if v]
            caps_txt = ", ".join(caps) if caps else "—"
            import time as _time

            last_health = (_time.strftime("%H:%M:%S", _time.localtime(
                status["last_health_at"])) if status["last_health_at"] else "—")
            last_error = str(status.get("last_error") or "")

        nyra_color = OK if core_state in ("CONNECTED",) else (
            WARN if core_state in ("CONNECTING", "RECONNECTING") else ERR)
        html = (
            f"<span style='color:{nyra_color};'>●</span> NYRA Core: {core_state} &nbsp; "
            f"<span style='color:{state_color};'>●</span> External Bridge: {state_txt}<br>"
            f"Bind: {bind_txt} · Protocol: "
            f"{controller.ctx.config.get('bridge.protocol', 'http')}<br>"
            f"Capabilities: {caps_txt} · Last Health: {last_health}"
        )
        if last_error:
            html += f"<br><span style='color:{ERR};'>Last Error: {last_error}</span>"
        self.bridge_status_lbl.setText(html)

        if self._test_holder is not None and "result" in self._test_holder:
            result = self._test_holder.pop("result")
            ok = bool(result.get("ok"))
            color = OK if ok else ERR
            summary = (
                f"<span style='color:{color};'>{('PASS' if ok else 'FAIL')}</span> "
                f"health={result.get('health')} · nyra={result.get('nyra_core')} · "
                f"handshake={result.get('nyra_handshake')} · caps="
                f"{[k for k, v in (result.get('capabilities') or {}).items() if v]}"
            )
            if result.get("error"):
                summary += f" · error={result['error']}"
            self.bridge_test_lbl.setText(summary)
            self._test_holder = None

    def _test_connection(self) -> None:
        import httpx

        url = self.http_edit.text().rstrip("/")
        try:
            resp = httpx.get(url + "/api/health", timeout=5.0)
            ok = resp.status_code < 500
            detail = f"HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, type(exc).__name__
        from .theme import OK, ERR

        color = OK if ok else ERR
        self.state_lbl.setText(f"<span style='color:{color};'>●</span> {detail}")

    def apply_endpoints(self) -> None:
        cfg = self.controller.ctx.config
        cfg.set("nyra.http_endpoint", self.http_edit.text().strip())
        cfg.set("nyra.ws_endpoint", self.ws_edit.text().strip())

    def set_state_text(self, text: str) -> None:
        self.state_lbl.setText(text)
