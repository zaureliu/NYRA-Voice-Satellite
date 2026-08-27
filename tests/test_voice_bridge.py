"""External Voice Processor Bridge: contrato real com a NYRA principal.

NYRA (cliente) faz GET /health e negocia capabilities; aqui validamos o
servidor do Satellite: bind loopback-only, health document honesto,
PORT_IN_USE, ciclo start/stop/restart, persistência e defaults.
"""

from __future__ import annotations

import httpx

from app.config import Config
from app.events import HealthState
from app.bootstrap import build_context
from app.integrations.voice_bridge import (
    STATE_FAILED,
    STATE_PORT_IN_USE,
    STATE_READY,
    STATE_STOPPED,
    VoiceBridgeServer,
    is_loopback_host,
)


def make_ctx(tmp_path, **bridge_overrides):
    local = tmp_path / "settings.local.json"
    cfg = Config.load(local_path=local)
    for key, value in bridge_overrides.items():
        cfg.set(f"bridge.{key}", value, persist=False)
    ctx = build_context(cfg)
    return ctx


def test_loopback_guard():
    assert is_loopback_host("127.0.0.1")
    assert is_loopback_host("localhost")
    assert not is_loopback_host("192.168.0.10")
    assert not is_loopback_host("0.0.0.0")


def test_bind_requires_explicit_lan_opt_in(tmp_path):
    ctx = make_ctx(tmp_path, bind_host="0.0.0.0", allow_lan=False)
    server = VoiceBridgeServer(ctx)
    status = server.start()
    assert server.state == STATE_FAILED
    assert "Allow LAN" in server.last_error or "loopback" in server.last_error
    assert status["running"] is False


def test_start_stop_health_contract(tmp_path):
    ctx = make_ctx(tmp_path, port=8977 + 37)  # avoid colliding with real NYRA setup
    ctx.health.set("stt", HealthState.READY)
    server = VoiceBridgeServer(ctx)
    try:
        status = server.start()
        assert status["running"] is True
        assert server.state == STATE_READY

        resp = httpx.get(f"http://127.0.0.1:{server.port}/health", timeout=3.0)
        document = resp.json()
        assert resp.status_code == 200
        # contract expected by VoiceProcessorBridge.probe()
        for key in ("name", "version", "healthy", "capabilities"):
            assert key in document
        caps = document["capabilities"]
        for key in ("stt", "tts", "vad", "aec", "ns", "streaming"):
            assert isinstance(caps[key], bool)
        assert caps["stt"] is True          # we set stt READY above
        assert document["healthy"] is True  # READY state + stt ready
        assert document["protocol"] == "nyra.voice.v1"
        assert document["subsystems"]["stt"]["state"] == "READY"
        assert caps["vad"] is False          # VAD has not reported READY
        assert caps["streaming"] is False   # honest: no streaming support yet
        assert caps["tts"] is False         # nyra_internal TTS by default
    finally:
        server.stop()
    assert server.state == STATE_STOPPED


def test_healthy_false_when_stt_not_ready(tmp_path):
    ctx = make_ctx(tmp_path, port=8977 + 38)
    server = VoiceBridgeServer(ctx)
    try:
        server.start()
        document = httpx.get(f"http://127.0.0.1:{server.port}/health",
                             timeout=3.0).json()
        assert document["capabilities"]["stt"] is False
        assert document["healthy"] is False
    finally:
        server.stop()


def test_port_conflict_reports_port_in_use(tmp_path):
    first = VoiceBridgeServer(make_ctx(tmp_path, port=8977 + 39))
    second = VoiceBridgeServer(make_ctx(tmp_path / "b", port=8977 + 39))
    try:
        first.start()
        second.start()
        assert second.state == STATE_PORT_IN_USE
        assert "PORT_IN_USE" in second.last_error
    finally:
        first.stop()
        second.stop()


def test_unknown_path_404(tmp_path):
    server = VoiceBridgeServer(make_ctx(tmp_path, port=8977 + 40))
    try:
        server.start()
        resp = httpx.get(f"http://127.0.0.1:{server.port}/nope", timeout=3.0)
        assert resp.status_code == 404
    finally:
        server.stop()


def test_restart_rebinds(tmp_path):
    server = VoiceBridgeServer(make_ctx(tmp_path, port=8977 + 41))
    try:
        server.start()
        port = server.port
        server.restart()
        assert server.state == STATE_READY
        assert server.port == port
        resp = httpx.get(f"http://127.0.0.1:{port}/health", timeout=3.0)
        assert resp.status_code == 200
    finally:
        server.stop()


def test_bridge_config_persists(tmp_path):
    local = tmp_path / "settings.local.json"
    cfg = Config.load(local_path=local)
    cfg.set("bridge.enabled", True)
    cfg.set("bridge.port", 9001)
    cfg.set("bridge.bind_host", "127.0.0.1")
    cfg.set("bridge.auto_start", True)

    reloaded = Config.load(local_path=local)
    assert reloaded.get("bridge.enabled") is True
    assert reloaded.get("bridge.port") == 9001
    assert reloaded.get("bridge.auto_start") is True
    # unset keys fall back to shipped defaults
    assert reloaded.get("bridge.request_timeout_s") == 5.0


def test_defaults_match_nyra_contract(tmp_path):
    cfg = Config.load(local_path=tmp_path / "local.json")
    assert cfg.get("bridge.bind_host") == "127.0.0.1"
    from app.config import DEFAULTS

    bridge = DEFAULTS["bridge"]
    assert bridge["enabled"] is True
    assert bridge["bind_host"] == "127.0.0.1"
    assert bridge["port"] == 8977
    assert bridge["protocol"] == "http"
    assert bridge["health_path"] == "/health"
    assert bridge["allow_lan"] is False
    assert bridge["auto_start"] is True
    assert bridge["auto_reconnect"] is True
    assert 3.0 <= float(bridge["reconnect_interval_s"]) <= 5.0
    assert float(bridge["request_timeout_s"]) == 5.0


def test_maybe_start_bridge_respects_enabled_and_autostart(tmp_path):
    from app.bootstrap import maybe_start_bridge, stop_bridge

    ctx = make_ctx(tmp_path, enabled=False)
    maybe_start_bridge(ctx)
    assert ctx.services.get("voice_bridge") is None

    ctx2 = make_ctx(tmp_path / "b", enabled=True, auto_start=False, port=8977 + 42)
    maybe_start_bridge(ctx2)
    assert ctx2.services.get("voice_bridge") is None

    ctx3 = make_ctx(tmp_path / "c", enabled=True, auto_start=True, port=8977 + 43)
    maybe_start_bridge(ctx3)
    server = ctx3.services.get("voice_bridge")
    assert server is not None and server.state == STATE_READY
    stop_bridge(ctx3)
    assert ctx3.services.get("voice_bridge") is None
    assert server.state == STATE_STOPPED
