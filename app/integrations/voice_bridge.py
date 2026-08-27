"""External Voice Processor Bridge server (NYRA VoiceProcessorBridge contract).

The NYRA main app is the HTTP CLIENT: ``VoiceProcessorBridge.probe()`` does
``GET {endpoint}/health`` with a 2s timeout and negotiates capabilities from
the JSON document:

    {"name": ..., "version": ..., "healthy": bool,
     "capabilities": {"stt": bool, "tts": bool, "vad": bool,
                      "aec": bool, "ns": bool, "streaming": bool}}

This module is the SERVER side living in the Satellite.  Honest behaviour:
* capabilities reflect real subsystem health - never declared support;
* bind is loopback-only unless the operator explicitly enables Allow LAN;
* PORT_IN_USE / FAILED states are reported instead of pretending success;
* Test Bridge validates bind + self health + capabilities + NYRA handshake
  (NYRA probes us back through its own public test endpoint).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlparse

import httpx

from ..events import HealthState

log = logging.getLogger(__name__)

SATELLITE_VERSION = "0.1.0"
PROTOCOL_NAME = "nyra.voice.v1"

STATE_STOPPED = "STOPPED"
STATE_STARTING = "STARTING"
STATE_READY = "READY"
STATE_DEGRADED = "DEGRADED"
STATE_FAILED = "FAILED"
STATE_PORT_IN_USE = "PORT_IN_USE"


def is_loopback_host(host: str) -> bool:
    hostname = str(host or "").strip().lower()
    if not hostname:
        return False
    if hostname == "localhost":
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


def validate_bind_host(host: str, allow_lan: bool) -> str:
    host = str(host or "").strip() or "127.0.0.1"
    if not is_loopback_host(host) and not allow_lan:
        raise ValueError(
            f"Bind '{host}' não é loopback. Exiga explicitamente 'Allow LAN Bridge' "
            "para expor fora de 127.0.0.1."
        )
    return host


def validate_port(port: int) -> int:
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError(f"Porta inválida: {port} (use 1-65535).")
    return port


def validate_health_path(path: str) -> str:
    path = str(path or "/health").strip() or "/health"
    if not path.startswith("/") or any(c in path for c in "?# "):
        raise ValueError("Health path deve começar com '/' e não conter query/fragmento.")
    return path


class _Handler(BaseHTTPRequestHandler):
    server: "_BridgeHttpServer"

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        payload = self.server.provider()
        path = urlparse(self.path).path
        if path in {"/health", self.server.health_path}:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            body = b'{"error": "not_found"}'
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:  # silence stderr noise
        log.debug("bridge_http: %s", fmt % args)


class _BridgeHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, bind_host: str, port: int, provider, health_path: str) -> None:
        super().__init__((bind_host, port), _Handler)
        self.provider = provider
        self.health_path = health_path


class VoiceBridgeServer:
    """Owns the bridge TCP listener; supervisor restarts it when auto-reconnect."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self._lock = threading.Lock()
        self._httpd: _BridgeHttpServer | None = None
        self._serve_thread: threading.Thread | None = None
        self._supervisor_stop = threading.Event()
        self._supervisor_thread: threading.Thread | None = None
        self.state = STATE_STOPPED
        self.last_error: str = ""
        self.last_health_at: float | None = None
        self.bind_host = ""
        self.port = 0
        self.started_at: float | None = None

    # ------------------------------------------------------------ lifecycle
    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._httpd is not None:
                return self.status()
            cfg = self.ctx.config
            try:
                host = validate_bind_host(cfg.get("bridge.bind_host"),
                                          bool(cfg.get("bridge.allow_lan")))
                port = validate_port(cfg.get("bridge.port"))
                health_path = validate_health_path(cfg.get("bridge.health_path"))
                protocol = str(cfg.get("bridge.protocol") or "http").lower()
                if protocol != "http":
                    raise ValueError(f"protocolo suportado hoje: http (pedido: {protocol})")
            except ValueError as exc:
                self.state = STATE_FAILED
                self.last_error = str(exc)
                self._report_health(STATE_FAILED, self.last_error)
                log.warning("bridge start refused: %s", exc)
                return self.status()

            self.state = STATE_STARTING
            self._report_health(STATE_STARTING, "")
            try:
                self._httpd = _BridgeHttpServer(host, port, self.health_document,
                                                health_path)
            except OSError as exc:
                self.state = STATE_PORT_IN_USE
                self.last_error = f"PORT_IN_USE ({host}:{port}): {exc.strerror or exc}"
                self._report_health(STATE_PORT_IN_USE, self.last_error)
                log.warning("bridge bind failed on %s:%s", host, port)
                return self.status()

            self.bind_host = host
            self.port = port
            self.last_error = ""
            self.started_at = time.time()
            self._supervisor_stop.clear()
            self._serve_thread = threading.Thread(
                target=self._serve_loop_safe, name="voice-bridge-http", daemon=True)
            self._serve_thread.start()
            self._supervisor_thread = threading.Thread(
                target=self._supervisor_loop, name="voice-bridge-supervisor", daemon=True)
            self._supervisor_thread.start()
            self.state = STATE_READY
            self.last_health_at = time.time()
            self._report_health(STATE_READY, f"{host}:{port}")
            log.info("voice bridge READY on %s:%s%s", host, port, health_path)
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._supervisor_stop.set()
            server = self._httpd
            self._httpd = None
        if server is not None:
            try:
                server.shutdown()
            except Exception:  # noqa: BLE001
                pass
            try:
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        thread = self._serve_thread
        if thread and thread.is_alive():
            thread.join(timeout=3.0)
        sup = self._supervisor_thread
        if sup and sup.is_alive():
            sup.join(timeout=3.0)
        self._serve_thread = None
        self._supervisor_thread = None
        self.state = STATE_STOPPED
        self._report_health(STATE_STOPPED, "")
        log.info("voice bridge stopped")
        return self.status()

    def restart(self) -> dict[str, Any]:
        self.stop()
        time.sleep(0.05)
        return self.start()

    def _serve_loop_safe(self) -> None:
        try:
            assert self._httpd is not None
            self._httpd.serve_forever(poll_interval=0.2)
        except Exception:  # noqa: BLE001 - honest failure, supervisor retries
            log.exception("voice bridge serve loop crashed")
            with self._lock:
                if self.state == STATE_READY:
                    self.state = STATE_FAILED
                    self.last_error = "serve loop crashed"

    def _supervisor_loop(self) -> None:
        interval = float(self.ctx.config.get("bridge.reconnect_interval_s", 4.0))
        while not self._supervisor_stop.wait(max(1.0, interval)):
            with self._lock:
                dead = (
                    bool(self.ctx.config.get("bridge.auto_reconnect"))
                    and self._httpd is not None
                    and (self._serve_thread is None or not self._serve_thread.is_alive())
                )
                broken = (
                    bool(self.ctx.config.get("bridge.auto_reconnect"))
                    and self._httpd is None
                    and self.state in {STATE_FAILED, STATE_PORT_IN_USE}
                )
            if dead or broken:
                log.info("voice bridge auto-reconnect triggered")
                self.stop()
                self.start()

    # ------------------------------------------------------------- contract
    def _subsystem_ready(self, key: str) -> bool:
        try:
            return self.ctx.health.get(key) == HealthState.READY
        except Exception:  # noqa: BLE001
            return False

    def capabilities(self) -> dict[str, bool]:
        return {
            "stt": self._subsystem_ready("stt"),
            "vad": self._subsystem_ready("vad"),
            "ns": self._subsystem_ready("dsp.ns"),
            "aec": self._subsystem_ready("dsp.aec"),
            "wake_word": self._subsystem_ready("wake_word"),
            "streaming": False,
            "tts": False,
        }

    def health_document(self) -> dict[str, Any]:
        self.last_health_at = time.time()
        capabilities = self.capabilities()
        healthy = self.state == STATE_READY and capabilities["stt"]
        snapshot = self.ctx.health.snapshot()
        subsystem_keys = ("audio.capture", "vad", "stt", "dsp", "dsp.ns", "nyra")
        return {
            "name": "nyra-voice-satellite",
            "version": SATELLITE_VERSION,
            "protocol": PROTOCOL_NAME,
            "satellite_id": str(self.ctx.config.get("satellite.id")),
            "healthy": healthy,
            "state": self.state,
            "capabilities": capabilities,
            "subsystems": {
                key: snapshot.get(key, {"state": "DISABLED", "detail": ""})
                for key in subsystem_keys
            },
        }

    def status(self) -> dict[str, Any]:
        running = self._httpd is not None
        return {
            "state": self.state,
            "running": running,
            "bind": f"{self.bind_host}:{self.port}" if running else "",
            "endpoint": f"http://{self.bind_host}:{self.port}" if running else "",
            "protocol": str(self.ctx.config.get("bridge.protocol")),
            "capabilities": self.capabilities(),
            "last_health_at": self.last_health_at,
            "last_error": self.last_error or None,
            "uptime_s": round(time.time() - self.started_at, 1) if self.started_at else None,
        }

    def _report_health(self, state: str, detail: str) -> None:
        try:
            self.ctx.health.set("voice.bridge", state, detail)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001 - UI health must never break the bridge
            log.debug("health report skipped", exc_info=True)

    # ---------------------------------------------------------------- test
    def test(self) -> dict[str, Any]:
        """Real validation: bind, self health, capabilities, NYRA handshake."""
        timeout = float(self.ctx.config.get("bridge.request_timeout_s", 5.0))
        result: dict[str, Any] = {
            "ok": False, "bind": None, "health": None,
            "capabilities": None, "nyra_core": None,
            "nyra_handshake": None, "error": None,
        }
        status = self.status()
        result["bind"] = status["bind"]
        if not status["running"]:
            result["error"] = self.last_error or "bridge not running"
            return result

        endpoint = status["endpoint"]
        try:
            resp = httpx.get(f"{endpoint}/health", timeout=timeout)
            document = resp.json() if resp.content else {}
            ok = resp.status_code == 200 and isinstance(document.get("capabilities"), dict)
            result["health"] = "OK" if ok else f"BAD_STATUS_{resp.status_code}"
            result["capabilities"] = document.get("capabilities")
            if not ok:
                result["error"] = result["health"]
                return result
        except Exception as exc:  # noqa: BLE001
            result["health"] = type(exc).__name__
            result["error"] = f"self health failed: {type(exc).__name__}"
            return result

        nyra_endpoint = str(self.ctx.config.get("nyra.http_endpoint",
                                                "http://127.0.0.1:8000")).rstrip("/")
        try:
            resp = httpx.get(f"{nyra_endpoint}/api/health", timeout=timeout)
            result["nyra_core"] = f"HTTP {resp.status_code}"
            if resp.status_code >= 500:
                result["error"] = f"NYRA core unhealthy: {resp.status_code}"
                return result
        except Exception as exc:  # noqa: BLE001
            result["nyra_core"] = type(exc).__name__
            result["error"] = f"NYRA unreachable: {type(exc).__name__}"
            return result

        # handshake: ask NYRA to probe us through its own public bridge API.
        # Loopback binds only - the NYRA client rejects non-loopback endpoints.
        if is_loopback_host(self.bind_host):
            try:
                resp = httpx.put(
                    f"{nyra_endpoint}/api/voice-bridge/settings",
                    json={"enabled": True,
                          "endpoint": f"http://{self.bind_host}:{self.port}"},
                    timeout=timeout,
                )
                if resp.status_code < 500:
                    probe = httpx.post(f"{nyra_endpoint}/api/voice-bridge/test",
                                       timeout=timeout)
                    data = probe.json() if probe.content else {}
                    result["nyra_handshake"] = (
                        "OK" if probe.status_code < 500 and data.get("ok")
                        else f"probe_ok={bool(data.get('ok'))} http={probe.status_code}"
                    )
                else:
                    result["nyra_handshake"] = f"settings HTTP {resp.status_code}"
            except Exception as exc:  # noqa: BLE001
                result["nyra_handshake"] = f"{type(exc).__name__}"
        else:
            result["nyra_handshake"] = "SKIPPED_NON_LOOPBACK"

        result["ok"] = result["nyra_handshake"] == "OK" or \
            str(result["nyra_handshake"]).startswith("probe_ok=True")
        return result
