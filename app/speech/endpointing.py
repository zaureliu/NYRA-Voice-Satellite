"""Speech segmenter: VAD hysteresis + endpointing + pre-roll (PARTE 16/17).

Consumes (prob, timestamp, mono_frame) triples in stream order and emits
SpeechSegment objects when endpointing criteria are met. Emits speech.start /
speech.end through the event bus with timestamps and latency metrics.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from ..audio.stream import RingBuffer
from ..events import EventBus, EventType

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MAX_UTTERANCE_S = 15.0     # hard cap; forces endpoint
PRE_ROLL_MS = 300


@dataclass
class SpeechSegment:
    audio: np.ndarray            # mono float32 @16k
    speech_start_ts: float       # wall clock of first voiced frame
    speech_end_ts: float         # wall clock of endpoint decision
    duration_s: float


class SpeechSegmenter:
    def __init__(
        self,
        bus: EventBus | None = None,
        metrics=None,
        start_threshold: float = 0.55,
        end_threshold: float = 0.38,
        endpoint_ms: int = 400,
    ) -> None:
        self._bus = bus
        self._metrics = metrics
        self.start_threshold = start_threshold
        self.end_threshold = end_threshold
        self.endpoint_ms = int(endpoint_ms)

        self.pre_roll = RingBuffer(SAMPLE_RATE * PRE_ROLL_MS // 1000)
        self.active = RingBuffer(SAMPLE_RATE * MAX_UTTERANCE_S)
        self._in_speech = False
        self._silence_since: float | None = None
        self._speech_started: float | None = None
        self._voiced_seen = False

    # ------------------------------------------------------------------ feed
    def feed(self, prob: float, ts: float, frame: np.ndarray) -> SpeechSegment | None:
        """Process one FRAME_SIZE frame; returns a segment when utterance ends."""
        segment = None
        if not self._in_speech:
            self.pre_roll.append(frame)
            if prob >= self.start_threshold:
                self._begin_speech(ts)
                self.active.append(frame)  # include the triggering frame
                self._voiced_seen = True
        else:
            self.active.append(frame)
            if prob >= self.start_threshold:
                self._voiced_seen = True
                self._silence_since = None
            elif prob < self.end_threshold:
                if self._silence_since is None:
                    self._silence_since = ts
                silence_ms = (ts - self._silence_since) * 1000.0
                if silence_ms >= self.endpoint_ms:
                    segment = self._end_speech(ts)
                    return segment
            else:  # hysteresis middle zone counts as voice
                self._silence_since = None
                self._voiced_seen = True

            elapsed = ts - (self._speech_started or ts)
            if elapsed >= MAX_UTTERANCE_S:
                segment = self._end_speech(ts, forced=True)
        return segment

    # ------------------------------------------------------------- internals
    def _begin_speech(self, ts: float) -> None:
        self._in_speech = True
        self._speech_started = ts
        self._silence_since = None
        self._voiced_seen = False
        self.active.clear()
        pre = self.pre_roll.tail()
        if pre.size:
            self.active.append(pre)
        if self._metrics is not None:
            self._metrics.gauge("vad.speaking", 1.0)
        self._emit(EventType.SPEECH_START, {"timestamp": ts})

    def _end_speech(self, ts: float, forced: bool = False) -> SpeechSegment:
        audio = self.active.tail()
        started = self._speech_started or ts
        self._in_speech = False
        self._silence_since = None
        self.pre_roll.clear()
        self.active.clear()

        duration = audio.size / SAMPLE_RATE
        if duration < 0.2 or not self._voiced_seen:
            # false start (PARTE 16 metric)
            if self._metrics is not None:
                self._metrics.incr("vad.false_starts")
            self._emit(EventType.SPEECH_END, {"timestamp": ts, "false_start": True})
            return SpeechSegment(
                audio=np.zeros((0,), dtype=np.float32),
                speech_start_ts=started,
                speech_end_ts=ts,
                duration_s=0.0,
            )

        if self._metrics is not None:
            self._metrics.observe("vad.endpoint_latency", ts - started)
            self._metrics.gauge("vad.speaking", 0.0)
        self._emit(
            EventType.SPEECH_END,
            {"timestamp": ts, "duration_s": round(duration, 3), "forced": forced},
        )
        return SpeechSegment(
            audio=audio.astype(np.float32, copy=False),
            speech_start_ts=started,
            speech_end_ts=ts,
            duration_s=duration,
        )

    def _emit(self, event_type: EventType, payload: dict) -> None:
        if self._bus is not None:
            self._bus.publish(event_type, payload)

    def abort(self) -> None:
        """Discard any in-flight utterance (e.g. mute during speech)."""
        self._in_speech = False
        self._silence_since = None
        self.active.clear()
        self.pre_roll.clear()


def make_segmenter(bus: EventBus | None, metrics, endpoint_ms: int) -> SpeechSegmenter:
    return SpeechSegmenter(bus=bus, metrics=metrics, endpoint_ms=endpoint_ms)
