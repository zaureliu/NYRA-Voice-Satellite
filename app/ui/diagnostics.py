"""Diagnostics tab (PARTE 52/68/93): live metrics, device lab, support bundle."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

METRIC_LABELS = [
    ("input_level_dbfs", "Input level (dBFS)"),
    ("loopback.level_dbfs", "Loopback level (dBFS)"),
    ("system.cpu_percent", "CPU (%)"),
    ("system.ram_used_gb", "RAM used (GB)"),
    ("process.rss_mb", "Process RSS (MB)"),
]


class DiagnosticsTab(QWidget):
    def __init__(self, controller) -> None:
        super().__init__()
        self.controller = controller
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Metric", "Value"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        btns = QHBoxLayout()
        bundle_btn = QPushButton("Generate support bundle")
        bundle_btn.clicked.connect(self._make_bundle)
        scan_btn = QPushButton("Scan audio devices")
        scan_btn.clicked.connect(self._scan_devices)
        btns.addWidget(bundle_btn)
        btns.addWidget(scan_btn)
        btns.addStretch(1)
        layout.addLayout(btns)

        self.info_lbl = QLabel()
        self.info_lbl.setWordWrap(True)
        layout.addWidget(self.info_lbl)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(2000)
        self._refresh()

    def _refresh(self) -> None:
        pipeline = self.controller.pipeline
        rows: list[tuple[str, str]] = []
        if pipeline is not None:
            snap = pipeline.ctx.metrics.snapshot()
            gauges = snap.get("gauges", {})
            latency = snap.get("latency", {})
            counters = snap.get("counters", {})

            for key, label in METRIC_LABELS:
                val = gauges.get(key)
                rows.append((label, f"{val:.1f}" if isinstance(val, (int, float)) else "—"))

            for name in ("dsp.latency", "vad.frame_latency", "stt.latency",
                         "nyra.transport_latency", "speech_end_to_transcript"):
                stats = latency.get(name)
                if stats:
                    rows.append((name, f"median {stats['median']:.1f} ms · "
                                       f"p95 {stats['p95']:.1f} ms · n={int(stats['n'])}"))
            cap = getattr(pipeline.capture, "stats", None)
            if cap:
                rows.append(("Capture frames / overruns / resets",
                             f"{cap.frames} / {cap.overruns} / {cap.device_resets}"))
            rows.append(("Self-listen suppressed", str(counters.get("selflisten.suppressed", 0))))
            rows.append(("Wake triggers", str(counters.get("wake.triggers", 0))))
            rows.append(("Barge-in events", str(counters.get("bargein.events", 0))))

        self.table.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.table.setItem(i, 0, QTableWidgetItem(k))
            item = QTableWidgetItem(v)
            item.setToolTip(v)
            self.table.setItem(i, 1, item)

    def _make_bundle(self) -> None:
        from ..diagnostics.support_bundle import write_bundle

        ctx = self.controller.ctx
        path = write_bundle(ctx)
        self.info_lbl.setText(f"support bundle written:\n{path}")

    def _scan_devices(self) -> None:
        from ..audio.devices import enumerate_devices

        inputs, outputs = enumerate_devices()
        lines = ["inputs:"]
        lines += [f"  {d.name} @{int(d.default_sample_rate)}Hz ch={d.channels}"
                  f"{' (default)' if d.is_default else ''}" for d in inputs]
        lines.append("outputs:")
        lines += [f"  {d.name}" for d in outputs]
        self.info_lbl.setText("\n".join(lines[:24]))
