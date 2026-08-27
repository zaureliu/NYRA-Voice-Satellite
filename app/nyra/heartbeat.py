"""WS state stream: maps NYRA EventBus broadcasts to satellite states (PARTE 36/37)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_S = 15.0
RECV_TIMEOUT_S = 30.0
HANDSHAKE_TIMEOUT_S = 6.0
PROTOCOL_NAME = "nyra.voice.v1"

# NYRA event type -> satellite assistant state (PARTE 36)
EVENT_STATE_MAP = {
    "USER_TEXT_RECEIVED": "LISTENING",
    "USER_SPEECH_START": "LISTENING",
    "STT_STARTED": "TRANSCRIBING",
    "LLM_PROCESSING": "THINKING",
    "TOOL_EXECUTION": "TOOL_EXECUTION",
    "SENTENCE_READY": "SPEAKING",
    "TTS_STARTED": "SPEAKING",
    "TTS_FINISHED": "IDLE",
    "CONVERSATION_STATE_CHANGED": None,  # payload-driven below
}


async def _send_json(ws, payload: dict) -> None:
    await ws.send(json.dumps(payload))


async def run_ws_session(
    ws_endpoint: str,
    on_state: Callable[[str], Awaitable[None]],
    on_response: Callable[[dict], Awaitable[None]],
    stop_event,
    hello: dict | None = None,
    commands=None,
) -> bool:
    """Single WS session under the nyra.voice.v1 contract.

    Sends HELLO and waits HELLO_ACK (Apêndice PRO E); returns True when the
    handshake completed. Raises on disconnect; supervisor reconnects.
    """
    import asyncio
    import websockets

    async with websockets.connect(ws_endpoint, open_timeout=5, ping_interval=None) as ws:
        raw = await asyncio_wait_for(ws.recv(), timeout=10)
        ack = json.loads(raw)
        if ack.get("type") != "CONNECTED":
            raise RuntimeError(f"unexpected handshake: {ack}")

        handshake_ok = False
        if hello:
            try:
                await _send_json(ws, hello)
                first = json.loads(await asyncio_wait_for(ws.recv(), timeout=HANDSHAKE_TIMEOUT_S))
                if first.get("type") == "hello_ack":
                    handshake_ok = True
            except Exception as exc:  # noqa: BLE001 - servidor antigo pode ignorar hello
                log.info("hello_ack not confirmed (%s); continuing", type(exc).__name__)
        else:
            handshake_ok = True
        await on_state("CONNECTED")

        sender_task: Any | None = None
        if commands is not None:
            async def _sender() -> None:
                while True:
                    message = await commands.get()
                    if message is None:
                        return
                    try:
                        await _send_json(ws, message)
                    except Exception:  # noqa: BLE001 - socket morto encerra a sessão
                        return

            sender_task = asyncio.ensure_future(_sender())

        ping_task: Any | None = None
        ping_sent_at = 0.0

        try:
            while not stop_event.is_set():
                # heartbeat: one awaited ping/pong roundtrip at a time
                if time.perf_counter() - ping_sent_at > HEARTBEAT_INTERVAL_S and \
                        (ping_task is None or ping_task.done()):
                    ping_sent_at = time.perf_counter()
                    t0 = time.perf_counter()

                    async def _ping_roundtrip(t0: float = t0) -> float:
                        await ws.ping()
                        return (time.perf_counter() - t0) * 1000.0

                    ping_task = asyncio.ensure_future(_ping_roundtrip())

                try:
                    message = await asyncio_wait_for(ws.recv(), timeout=RECV_TIMEOUT_S)
                except TimeoutError:
                    continue

                if ping_task is not None and ping_task.done():
                    try:
                        rtt_ms = ping_task.result()
                    except Exception as exc:  # noqa: BLE001
                        raise ConnectionError(f"heartbeat pong failed: {exc}") from exc
                    await on_state(f"RTT:{rtt_ms:.1f}")

                await _handle_message(message, on_state, on_response)
        finally:
            if sender_task is not None:
                sender_task.cancel()
        return handshake_ok


async def _handle_message(
    raw: str | bytes,
    on_state: Callable[[str], Awaitable[None]],
    on_response: Callable[[dict], Awaitable[None]],
) -> None:
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return
    etype = str(event.get("type", ""))
    payload = event.get("payload") or {}

    if etype in {"hello_ack", "heartbeat_ack"}:
        return
    if etype == "NYRA_RESPONSE":
        text = payload.get("response") or payload.get("text")
        if isinstance(text, str) and text:
            await on_response({"text": text, "source": "ws"})
        return
    if etype == "ERROR":
        detail = str(payload)[:160]
        await on_state(f"ERROR:{detail}")
        return

    mapped = EVENT_STATE_MAP.get(etype, None)
    if etype == "CONVERSATION_STATE_CHANGED":
        state_value = payload.get("state") or payload.get("new_state")
        if state_value:
            await on_state(str(state_value).upper())
        return
    if mapped:
        await on_state(mapped)


async def asyncio_wait_for(awaitable, timeout: float):
    import asyncio

    return await asyncio.wait_for(awaitable, timeout=timeout)


__all__ = ["run_ws_session", "HEARTBEAT_INTERVAL_S", "PROTOCOL_NAME"]
