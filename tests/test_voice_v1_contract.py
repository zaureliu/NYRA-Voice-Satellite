"""nyra.voice.v1: handshake hello/hello_ack + dedup de respostas HTTP/WS."""
from __future__ import annotations

import asyncio
import json

import pytest

from app.nyra.protocol import RESPONSE_DEDUP, ResponseDedup, chat_request, new_turn_id


def test_dedup_same_turn_and_text_once():
    dedup = ResponseDedup()
    turn = new_turn_id()
    assert dedup.seen("Olá, tudo bem?", turn) is False
    assert dedup.seen("Olá, tudo bem?", turn) is True  # duplicado
    assert dedup.seen("Outra resposta", turn) is False


def test_dedup_different_text_not_duplicate():
    dedup = ResponseDedup()
    assert dedup.seen("alpha", None) is False
    assert dedup.seen("beta", None) is False


def test_ws_session_sends_hello_and_accepts_ack(monkeypatch):
    """run_ws_session envia hello e confirma handshake com hello_ack."""
    from app.nyra import heartbeat

    class FakeWS:
        def __init__(self, inbox):
            self._inbox = list(inbox)
            self.sent = []

        async def send(self, raw):
            self.sent.append(json.loads(raw))

        async def ping(self):
            return None

        async def recv(self):
            if self._inbox:
                return self._inbox.pop(0)
            await asyncio.sleep(0.02)
            return json.dumps({"type": "heartbeat_ack"})

    class FakeCtx:
        def __init__(self, ws):
            self._ws = ws

        async def __aenter__(self):
            return self._ws

        async def __aexit__(self, *args):
            return False

    states = []

    async def on_state(s):
        states.append(s)

    async def on_response(p):
        pass

    ws = FakeWS([
        json.dumps({"type": "CONNECTED"}),
        json.dumps({"type": "hello_ack", "protocol": "nyra.voice.v1"}),
    ])
    import websockets as _websockets

    monkeypatch.setattr(_websockets, "connect", lambda *a, **k: FakeCtx(ws))
    stop = asyncio.Event()

    async def scenario():
        task = asyncio.ensure_future(heartbeat.run_ws_session(
            "ws://test", on_state, on_response, stop,
            hello={"type": "hello", "protocol": "nyra.voice.v1"},
        ))
        await asyncio.sleep(0.15)
        stop.set()
        return await asyncio.wait_for(task, timeout=2), ws

    ok, fake_ws = asyncio.run(scenario())
    assert ok is True
    assert any(m.get("type") == "hello" for m in fake_ws.sent)
    assert "CONNECTED" in states


def test_chat_request_shape_unchanged():
    body = chat_request("teste", new_turn_id())
    assert set(body) == {"message", "synthesize", "turn_id"}
