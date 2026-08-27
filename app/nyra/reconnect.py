"""WS supervisor: reconnect with backoff, fresh session, stable identity (PARTE 32/59)."""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import uuid
import time

from ..events import EventBus, EventType, NyraConnectionState
from .heartbeat import PROTOCOL_NAME, run_ws_session

log = logging.getLogger(__name__)

SATELLITE_VERSION = "0.1.0"


class WsSupervisor:
    def __init__(
        self,
        ws_endpoint: str,
        bus: EventBus,
        on_state_change=None,
        backoff_min: float = 1.0,
        backoff_max: float = 30.0,
        satellite_id: str = "satellite-local",
        health=None,
    ) -> None:
        self.ws_endpoint = ws_endpoint
        self._bus = bus
        self._on_state_change = on_state_change
        self._backoff = max(0.5, backoff_min)
        self.backoff_min = max(0.5, backoff_min)
        self.backoff_max = float(backoff_max)
        self.satellite_id = satellite_id
        self.health = health

        self.session_id = uuid.uuid4().hex
        self.last_rtt_ms: float | None = None
        self.reconnects = 0
        self.handshake_ok = False
        self.state = NyraConnectionState.DISCONNECTED

        # nyra.voice.v1: comandos (barge-in/tts.stop) enviáveis de qualquer thread
        self._commands: queue.Queue[dict | None] = queue.Queue()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._aq: asyncio.Queue[dict | None] | None = None

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._bus.subscribe(self._on_bus_event)

    # ------------------------------------------------------------------ api
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._forever, name="nyra-ws", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.send_command(None)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)

    def send_command(self, message: dict | None) -> None:
        """Enfileira uma mensagem nyra.voice.v1 para a sessão WS ativa."""
        loop = self._loop
        async_q = self._aq
        if loop is None or async_q is None:
            return
        try:
            loop.call_soon_threadsafe(async_q.put_nowait, message)
        except RuntimeError:
            pass

    def _on_bus_event(self, event) -> None:
        if event.type == EventType.BARGE_IN and self.state == NyraConnectionState.CONNECTED:
            self.send_command({
                "type": "voice.barge_in",
                "protocol": PROTOCOL_NAME,
                "satellite_id": self.satellite_id,
                "session_id": self.session_id,
                "timestamp": time.time(),
            })

    # ------------------------------------------------------------- internals
    def _set_health(self, state) -> None:
        if self.health is None:
            return
        try:
            from ..events import HealthState

            mapping = {
                NyraConnectionState.CONNECTED: HealthState.READY,
                NyraConnectionState.RECONNECTING: HealthState.DEGRADED,
            }
            target = mapping.get(state, HealthState.DISCONNECTED)
            self.health.set("nyra", target, f"ws {state}")
        except Exception:  # noqa: BLE001
            pass

    def _set_state(self, state: NyraConnectionState, detail: str = "") -> None:
        changed = state != self.state
        if not changed and not detail.startswith("RTT"):
            return
        if changed:
            log.info("nyra ws: %s -> %s %s", self.state, state, detail)
            self.state = state
            self._bus.publish(EventType.NYRA_STATE, {"state": str(state), "detail": detail})
            self._set_health(state)
        if self._on_state_change:
            try:
                self._on_state_change(state, detail)
            except Exception:  # noqa: BLE001
                pass

    def _forever(self) -> None:
        backoff = self.backoff_min
        connected_before = False
        while not self._stop.is_set():
            self.session_id = uuid.uuid4().hex  # fresh transport session per connect
            self.handshake_ok = False
            self._set_state(NyraConnectionState.CONNECTING, "connecting")
            try:
                asyncio.run(self._session())
                connected_before = True
                backoff = self.backoff_min  # sessão saudável zera o backoff
            except Exception as exc:  # noqa: BLE001
                log.warning("ws session ended: %s: %s", type(exc).__name__, str(exc)[:120])
            if self._stop.is_set():
                break
            self.reconnects += 1
            self._set_state(NyraConnectionState.RECONNECTING,
                            f"retry in {backoff:.0f}s (n={self.reconnects})")
            if self._stop.wait(backoff):
                break
            if not connected_before:
                backoff = min(self.backoff_max, backoff * 2)
        self._set_state(NyraConnectionState.DISCONNECTED, "stopped")

    async def _session(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._aq: asyncio.Queue[dict | None] = asyncio.Queue()

        async def on_state(state_str: str) -> None:
            if state_str.startswith("RTT:"):
                try:
                    self.last_rtt_ms = float(state_str.split(":", 1)[1])
                except ValueError:
                    pass
                return
            state_map = {
                "CONNECTED": NyraConnectionState.CONNECTED,
            }
            if state_str in state_map:
                self._set_state(state_map[state_str], "handshake ok")
            elif state_str.startswith("ERROR:"):
                self._bus.publish(EventType.ERROR, {"source": "nyra", "detail": state_str[6:]})
            else:
                # assistant states THINKING/SPEAKING/etc - forward for UI (PARTE 36)
                self._bus.publish(EventType.NYRA_STATE, {"assistant": state_str})

        async def on_response(payload: dict) -> None:
            from .protocol import consume_response

            payload = dict(payload)
            if consume_response(payload):
                return  # duplicado HTTP+WS: exibe uma única vez
            self._bus.publish(EventType.NYRA_RESPONSE, payload)

        hello = {
            "type": "hello",
            "protocol": PROTOCOL_NAME,
            "protocol_version": 1,
            "satellite_version": SATELLITE_VERSION,
            "satellite_id": self.satellite_id,
            "session_id": self.session_id,
            "capabilities": {
                "stt": True, "vad": True, "dsp": True, "wake": True,
                "tts_playback": False, "streaming_audio": False,
            },
        }
        try:
            self.handshake_ok = await run_ws_session(
                self.ws_endpoint, on_state, on_response, self._stop,
                hello=hello, commands=self._aq,
            )
        finally:
            self._loop = None
            self._aq = None
