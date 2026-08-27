"""nyra.voice.v1 protocol envelope (PARTE 30/31/33/34/44).

The NYRA main app has no satellite registration protocol yet, so the wire
contract is:
    - transcript submission  -> POST /api/chat  (turn_id client-generated)
    - states/responses       -> WS /api/ws broadcast events

This module builds the versioned envelope used in satellite logs, support
bundles and future native protocol upgrades. It also owns turn_id generation
and the regex contract enforced by NYRA (^turn_[0-9a-f]{8,64}$).
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

PROTOCOL_NAME = "nyra.voice.v1"
TURN_ID_RE = re.compile(r"^turn_[0-9a-f]{8,64}$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_turn_id() -> str:
    return f"turn_{uuid.uuid4().hex}"


def is_valid_turn_id(turn_id: str) -> bool:
    return bool(TURN_ID_RE.match(turn_id or ""))


@dataclass
class SatelliteIdentity:
    satellite_id: str
    display_name: str = "Desktop"
    location: str = "office"
    capabilities: dict = field(default_factory=dict)

    def hello(self, session_id: str) -> dict:
        return {
            "protocol": PROTOCOL_NAME,
            "type": "hello",
            "satellite_id": self.satellite_id,
            "display_name": self.display_name,
            "location": self.location,
            "session_id": session_id,
            "timestamp": now_iso(),
            "capabilities": self.capabilities,
        }


def transcript_envelope(
    identity: SatelliteIdentity,
    session_id: str,
    turn_id: str,
    payload: dict,
) -> dict:
    """Full transcript.final envelope (PARTE 33 fields)."""
    if not is_valid_turn_id(turn_id):
        raise ValueError(f"invalid turn_id: {turn_id!r}")
    return {
        "protocol": PROTOCOL_NAME,
        "type": "transcript.final",
        "satellite_id": identity.satellite_id,
        "session_id": session_id,
        "turn_id": turn_id,
        "timestamp": now_iso(),
        **payload,
    }


def chat_request(text: str, turn_id: str, synthesize: bool = True) -> dict:
    """Body for POST /api/chat as documented in docs/nyra-integration.md."""
    if not text or not text.strip():
        raise ValueError("empty transcript")
    return {"message": text.strip(), "synthesize": synthesize, "turn_id": turn_id}


class ResponseDedup:
    """Janela curta de respostas vistas: HTTP reply + WS echo = UMA exibição."""

    def __init__(self, window_s: float = 10.0, max_items: int = 32) -> None:
        self.window_s = window_s
        self.max_items = max_items
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def seen(self, text: str, turn_id: str | None = None) -> bool:
        key = f"{turn_id or ''}|{' '.join((text or '').split())[:200]}"
        now = time.time()
        with self._lock:
            for stale_key in [k for k, ts in self._seen.items() if now - ts > self.window_s]:
                del self._seen[stale_key]
            if key in self._seen:
                return True
            self._seen[key] = now
            while len(self._seen) > self.max_items:
                self._seen.pop(next(iter(self._seen)))
            return False


RESPONSE_DEDUP = ResponseDedup()


def consume_response(payload: dict) -> bool:
    """True quando a resposta já foi exibida por outro canal (dedup)."""
    text = str(payload.get("text") or "")
    return RESPONSE_DEDUP.seen(text, payload.get("turn_id"))
