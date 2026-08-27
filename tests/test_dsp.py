import numpy as np

from app.dsp.agc import Agc
from app.dsp.filters import DCBlocker, HighPassFilter, Limiter
from app.dsp.gate import NoiseGate

SR = 16000


def sine(freq, seconds, amp=0.5):
    t = np.arange(int(SR * seconds)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(np.square(np.asarray(x)))))


def test_dc_blocker_removes_offset():
    dcb = DCBlocker(SR)
    x = (sine(440, 0.3) + 0.3).astype(np.float32)
    y = dcb.process(x)[SR // 10:]  # skip settling
    assert abs(float(np.mean(y))) < 0.02


def test_highpass_attenuates_lowfreq_keeps_voice_band():
    hp = HighPassFilter(SR, cutoff_hz=80.0)
    low = hp.process(sine(40, 0.5))[4000:]    # skip settling (order 4 -> longer)
    high = hp.process(sine(440, 0.5))[2000:]
    assert rms(low) < 0.15 * rms(high)        # -24dB/octave at one octave below


def test_limiter_caps_peaks():
    lim = Limiter()
    x = np.array([0.0, 2.0, -3.0, 0.9], dtype=np.float32)
    y = lim.process(x)
    assert np.max(np.abs(y)) <= 0.97 + 1e-6


def test_agc_raises_quiet_signal_within_ceiling_and_no_silence_boost():
    agc = Agc(target_dbfs=-20.0, max_gain_db=20.0)
    quiet = sine(440, 1.0, amp=0.03)          # ~-30 dBFS
    out = agc.process(quiet)
    gain_used = rms(out[8000:]) / max(rms(quiet), 1e-9)
    assert 1.0 < gain_used < 10 ** (21 / 20)

    silence = np.zeros(SR, dtype=np.float32)
    before = agc.current_gain_db
    agc.process(silence)
    assert agc.current_gain_db <= before + 1e-6  # no boost on silence


def test_noise_gate_holds_through_short_gap():
    g = NoiseGate(threshold_dbfs=-50.0, hold_ms=300, frame_ms=20)
    frame = SR * 20 // 1000
    speech = sine(300, frame / SR, amp=0.2)
    quiet = np.zeros(frame, dtype=np.float32)
    g.process(speech)                       # opens
    for _ in range(10):                     # 200ms gap < hold -> stays open
        out = g.process(quiet)
        assert g.open or np.max(np.abs(out)) > 0  # not hard-cut yet
    assert g.open
    for _ in range(20):                     # another 400ms -> closes
        g.process(quiet)
    assert not g.open
