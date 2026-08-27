import time

import numpy as np

from app.speech.partials import PartialPolicy
from app.speech.vad import FRAME_SIZE, VadFramePump


def test_partial_policy_rate_limits():
    p = PartialPolicy(enabled=True, min_interval_s=1.2, min_speech_s=0.8)
    assert not p.should_emit(0.5)               # too early in speech
    t = time.time()
    assert p.should_emit(1.0, now=t)            # first emit ok
    assert not p.should_emit(2.0, now=t + 0.5)  # inside interval
    assert p.should_emit(2.0, now=t + 1.3)      # interval passed


def test_partial_policy_disabled_and_cap():
    off = PartialPolicy(enabled=False)
    assert not off.should_emit(5.0)
    capped = PartialPolicy(enabled=True, max_buffer_s=10.0)
    assert not capped.should_emit(11.0)


class StubVad:
    def __init__(self):
        self.calls = []

    def probability(self, frame):
        self.calls.append(frame.copy())
        return float(np.mean(frame))


def test_vad_frame_pump_frames_exact():
    stub = StubVad()
    pump = VadFramePump(stub)
    x = np.ones(FRAME_SIZE * 2 + 100, dtype=np.float32)
    frames = pump.process_chunk(x)
    assert len(frames) == 2
    assert [o for o, _ in frames] == [0, FRAME_SIZE]
    assert len(stub.calls) == 2

    # remainder (100 ones) accumulates into next chunk of zeros -> one frame,
    # mean = 100/512
    frames2 = pump.process_chunk(np.zeros(FRAME_SIZE - 100, dtype=np.float32))
    assert len(frames2) == 1
    assert abs(frames2[0][1] - 100.0 / FRAME_SIZE) < 1e-6
