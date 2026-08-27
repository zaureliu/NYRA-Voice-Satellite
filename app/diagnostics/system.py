"""System resource sampler (PARTE 65): CPU/RAM gauges via psutil."""

from __future__ import annotations

import logging
import threading

import psutil

log = logging.getLogger(__name__)


class SystemMonitor:
    def __init__(self, metrics=None, interval_s: float = 5.0) -> None:
        self._metrics = metrics
        self._interval = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.cpu_percent = 0.0
        self.ram_used_gb = 0.0
        self.ram_percent = 0.0
        self._proc = psutil.Process()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        psutil.cpu_percent(interval=None)  # prime
        self._thread = threading.Thread(target=self._run, name="sysmon", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.cpu_percent = psutil.cpu_percent(interval=None)
                vm = psutil.virtual_memory()
                self.ram_used_gb = vm.used / 1024**3
                self.ram_percent = vm.percent
                proc_mb = self._proc.memory_info().rss / 1024**2
                if self._metrics is not None:
                    self._metrics.gauge("system.cpu_percent", self.cpu_percent)
                    self._metrics.gauge("system.ram_used_gb", round(self.ram_used_gb, 2))
                    self._metrics.gauge("system.ram_percent", self.ram_percent)
                    self._metrics.gauge("process.rss_mb", round(proc_mb, 1))
            except Exception:  # noqa: BLE001 - monitoring must never crash app
                log.exception("system monitor iteration failed")

    def snapshot(self) -> dict:
        return {
            "cpu_percent": round(self.cpu_percent, 1),
            "ram_used_gb": round(self.ram_used_gb, 2),
            "ram_percent": self.ram_percent,
            "process_rss_mb": round(self._proc.memory_info().rss / 1024**2, 1),
        }
