"""Qt bridge: forwards EventBus events (worker threads) into Qt signals."""

from __future__ import annotations

import json

from PySide6.QtCore import QObject, Signal

from ..events import Event, EventType


class EventBridge(QObject):
    """Subscribe once to the app EventBus; UI widgets connect to Qt signals.

    Cross-thread signal emission is delivered via queued connection on the
    GUI thread - safe by construction.
    """

    eventReceived = Signal(str, str)          # (event_type_str, payload_json)
    healthChanged = Signal(str, str, str)     # (subsystem, state, detail)

    def __init__(self, bus) -> None:
        super().__init__()
        self._bus = bus
        bus.subscribe(self._on_event)

    def _on_event(self, event: Event) -> None:
        if event.type == EventType.STATE_CHANGED:
            self.healthChanged.emit(
                str(event.payload.get("subsystem", "")),
                str(event.payload.get("to", "")),
                str(event.payload.get("detail", "")),
            )
            return
        try:
            payload = json.dumps(event.payload, ensure_ascii=False)
        except (TypeError, ValueError):
            payload = "{}"
        self.eventReceived.emit(str(event.type), payload)


def dot_html(color: str, label: str) -> str:
    """Status line: colored dot + text; never color-only (PARTE 86)."""
    return f'<span style="color:{color};">●</span> {label}'
