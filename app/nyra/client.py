"""NYRA HTTP client: transcript submission + reachability probe.

Turn isolation (PARTE 34): every utterance gets a fresh turn_id; a response
whose turn_id differs from the request is discarded.
Offline behavior (PARTE 58): transcripts are dropped while disconnected -
never queued infinitely.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from ..events import EventBus, EventType, HealthRegistry, NyraConnectionState
from .protocol import SatelliteIdentity, chat_request, new_turn_id

log = logging.getLogger(__name__)


class NyraHttpClient:
    def __init__(
        self,
        config,
        bus: EventBus,
        health: HealthRegistry,
        metrics=None,
        identity: SatelliteIdentity | None = None,
    ) -> None:
        self._bus = bus
        self._health = health
        self._metrics = metrics
        self.identity = identity or SatelliteIdentity(
            satellite_id=str(config.get("satellite.id", "desktop-satellite-01")),
            display_name=str(config.get("satellite.display_name", "Desktop")),
            location=str(config.get("satellite.location", "office")),
        )
        self.http_endpoint = str(config.get("nyra.http_endpoint", "http://127.0.0.1:8000"))
        timeout = float(config.get("nyra.request_timeout_s", 120.0))
        self._http = httpx.Client(timeout=timeout)
        self.current_turn_id: str | None = None
        self.dropped_transcripts = 0
        self.last_response: dict[str, Any] | None = None
        self.synthesize = bool(config.get("voice.synthesize_on_nyra", True))

    def reachable(self) -> bool:
        try:
            resp = self._http.get(self.http_endpoint + "/api/health", timeout=5.0)
            return resp.status_code < 500
        except Exception as exc:  # noqa: BLE001
            log.debug("health probe failed: %s", exc)
            return False

    def send_transcript(self, text: str) -> dict | None:
        if not text or not text.strip():
            return None
        turn_id = new_turn_id()
        self.current_turn_id = turn_id
        body = chat_request(text, turn_id, synthesize=self.synthesize)

        t0 = time.perf_counter()
        try:
            resp = self._http.post(self.http_endpoint + "/api/chat", json=body)
        except Exception as exc:  # noqa: BLE001
            self.dropped_transcripts += 1
            log.warning("transcript send failed (%s); dropped_total=%d",
                        exc, self.dropped_transcripts)
            return None
        latency_ms = (time.perf_counter() - t0) * 1000.0
        if self._metrics is not None:
            self._metrics.observe("nyra.transport_latency", latency_ms / 1000.0)

        if resp.status_code != 200:
            log.warning("chat HTTP %d: %s", resp.status_code, resp.text[:160])
            if resp.status_code >= 500:
                self.dropped_transcripts += 1
                return None
        try:
            data = resp.json()
        except json.JSONDecodeError:
            log.warning("chat returned non-JSON body")
            return None

        # PARTE 34 - never mix turns
        if data.get("turn_id") != turn_id:
            log.info("stale response ignored sent=%s got=%s", turn_id, data.get("turn_id"))
            return None

        self.last_response = data
        response_text = data.get("response")
        if isinstance(response_text, str) and response_text:
            from .protocol import consume_response

            payload = {
                "text": response_text,
                "turn_id": turn_id,
                "latency_ms": round(latency_ms, 1),
            }
            if not consume_response(payload):
                self._bus.publish(EventType.NYRA_RESPONSE, payload)
        return data

    def close(self) -> None:
        try:
            self._http.close()
        except Exception:  # noqa: BLE001
            pass
