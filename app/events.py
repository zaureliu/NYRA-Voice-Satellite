"""Health model + in-process event bus.

Health states per subsystem (PARTE 63) and a tiny synchronous pub/sub used
by pipeline stages and the UI layer.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable

log = logging.getLogger(__name__)


class HealthState(StrEnum):
    DISABLED = "DISABLED"
    STARTING = "STARTING"
    READY = "READY"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"
    DISCONNECTED = "DISCONNECTED"


class NyraConnectionState(StrEnum):
    # PARTE 32 UI status vocabulary
    CONNECTED = "CONNECTED"
    CONNECTING = "CONNECTING"
    RECONNECTING = "RECONNECTING"
    DISCONNECTED = "DISCONNECTED"
    INCOMPATIBLE = "INCOMPATIBLE"


class EventType(StrEnum):
    # internal satellite events (distinct from NYRA bus events)
    STATE_CHANGED = "state.changed"
    DEVICE_LOST = "audio.device.lost"
    DEVICE_RESTORED = "audio.device.restored"
    SPEECH_START = "speech.start"
    SPEECH_END = "speech.end"
    TRANSCRIPT_PARTIAL = "transcript.partial"   # UI only - never triggers NYRA action
    TRANSCRIPT_FINAL = "transcript.final"
    WAKE_DETECTED = "wake.detected"
    BARGE_IN = "barge.in"
    NYRA_STATE = "nyra.state"                    # LISTENING/THINKING/SPEAKING/...
    NYRA_RESPONSE = "nyra.response"
    ERROR = "error"


@dataclass
class Event:
    type: EventType
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


Handler = Callable[[Event], None]


class EventBus:
    """Small thread-safe synchronous pub/sub with bounded history."""

    def __init__(self, history_size: int = 200) -> None:
        self._lock = threading.Lock()
        self._handlers: list[Handler] = []
        self._history: deque[Event] = deque(maxlen=history_size)

    def subscribe(self, handler: Handler) -> None:
        with self._lock:
            self._handlers.append(handler)

    def unsubscribe(self, handler: Handler) -> None:
        with self._lock:
            if handler in self._handlers:
                self._handlers.remove(handler)

    def publish(self, event: Event | EventType, payload: dict[str, Any] | None = None) -> None:
        if isinstance(event, EventType):
            event = Event(type=event, payload=payload or {})
        with self._lock:
            self._history.append(event)
            handlers = list(self._handlers)
        for handler in handlers:
            try:
                handler(event)
            except Exception:  # noqa: BLE001 - one bad subscriber must not kill publishers
                log.exception("event handler failed for %s", event.type)


class HealthRegistry:
    """Tracks subsystem health for the Status page / support bundle."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._lock = threading.Lock()
        self._states: dict[str, tuple[HealthState, str]] = {}

    def set(self, subsystem: str, state: HealthState, detail: str = "") -> None:
        with self._lock:
            previous = self._states.get(subsystem, (HealthState.DISABLED, ""))[0]
            self._states[subsystem] = (state, detail)
        log.info("health %s: %s -> %s %s", subsystem, previous, state, detail)
        self._bus.publish(
            EventType.STATE_CHANGED,
            {"subsystem": subsystem, "from": str(previous), "to": str(state), "detail": detail},
        )

    def get(self, subsystem: str) -> HealthState:
        with self._lock:
            return self._states.get(subsystem, HealthState.DISABLED)[0]

    def snapshot(self) -> dict[str, dict[str, str]]:
        with self._lock:
            return {
                name: {"state": str(state), "detail": detail}
                for name, (state, detail) in self._states.items()
            }
