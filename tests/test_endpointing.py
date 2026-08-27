import time

import numpy as np

from app.speech.endpointing import SpeechSegmenter, SAMPLE_RATE
from app.events import EventBus, EventType


FRAME = np.zeros(512, dtype=np.float32)


class Collector:
    def __init__(self):
        self.events = []

    def __call__(self, event):
        self.events.append(event.type)


def make_segmenter(endpoint_ms=300, bus=None):
    return SpeechSegmenter(bus=bus, metrics=None,
                           start_threshold=0.55, end_threshold=0.38,
                           endpoint_ms=endpoint_ms)


def feed_speech(seg, seconds=1.0, prob=0.9, t0=None):
    t0 = t0 if t0 is not None else time.time()
    n = int(seconds * SAMPLE_RATE / 512)
    for i in range(n):
        seg.feed(prob, t0 + i * 512 / SAMPLE_RATE, FRAME)
    return t0 + n * 512 / SAMPLE_RATE


def feed_silence(seg, seconds=1.0, prob=0.05, t0=None):
    return feed_speech(seg, seconds, prob, t0)


def test_speech_then_endpoint_emits_segment_and_events():
    bus = EventBus()
    col = Collector()
    bus.subscribe(col)
    seg = make_segmenter(bus=bus)

    t_end_speech = feed_speech(seg, 1.0)
    result = None
    for i in range(int(0.5 * SAMPLE_RATE / 512)):  # up to 500ms silence
        result = seg.feed(0.05, t_end_speech + i * 512 / SAMPLE_RATE, FRAME)
        if result:
            break
    assert result is not None
    assert result.duration_s > 0.8 and result.audio.size > SAMPLE_RATE // 2
    assert EventType.SPEECH_START in col.events
    assert EventType.SPEECH_END in col.events


def test_false_start_discarded():
    seg = make_segmenter()
    # single high-prob frame then immediate long silence -> false start
    seg.feed(0.9, time.time(), FRAME)
    t_after = time.time() + 0.032
    for i in range(int(0.6 * SAMPLE_RATE / 512)):
        result = seg.feed(0.05, t_after + i * 512 / SAMPLE_RATE, FRAME)
    # no segment should be produced (duration < 200ms)
    assert result is None or result.duration_s == 0.0


def test_hysteresis_middle_zone_counts_as_voice():
    seg = make_segmenter(endpoint_ms=200)
    t0 = time.time()
    t = feed_speech(seg, 0.4, prob=0.9, t0=t0)
    # middle-zone probs (between end and start thresholds) must not endpoint
    for i in range(int(0.15 * SAMPLE_RATE / 512)):
        out = seg.feed(0.45, t + i * 512 / SAMPLE_RATE, FRAME)  # between .38 and .55
        assert out is None


def test_max_utterance_forces_endpoint():
    seg = make_segmenter()
    t = time.time()
    result = None
    for i in range(int((15.5) * SAMPLE_RATE / 512)):
        result = seg.feed(0.95, t + i * 512 / SAMPLE_RATE, FRAME)
        if result:
            break
    assert result is not None and result.duration_s >= 14.5
