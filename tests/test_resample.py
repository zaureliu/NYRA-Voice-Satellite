import numpy as np
import pytest

from app.audio.resample import Resampler, downmix, resample


def test_downmix_stereo_mean():
    data = np.array([[1.0, 3.0], [5.0, 7.0]], dtype=np.float32)
    assert np.allclose(downmix(data), [2.0, 6.0])


def test_downmix_channel_select():
    data = np.array([[1.0, 3.0], [5.0, 7.0]], dtype=np.float32)
    assert np.allclose(downmix(data, channel=1), [3.0, 7.0])
    with pytest.raises(IndexError):
        downmix(data, channel=5)


def test_resample_identity_when_same_rate():
    x = np.ones(480, dtype=np.float32)
    out = resample(x, 16000, 16000)
    assert out.shape == x.shape and np.allclose(out, x)


def test_resampler_48k_to_16k_length_and_dc():
    r = Resampler(48000, 16000)
    assert not r.identity and (r.up, r.down) == (1, 3)
    x = np.full(4800, 0.5, dtype=np.float32)  # 100ms of DC 0.5
    y = r.process(x)
    assert abs(y.size - 1600) <= 2
    assert float(np.mean(np.abs(y - 0.5))) < 1e-3


def test_resample_sine_frequency_preserved():
    sr_from, sr_to = 44100, 16000
    t = np.arange(sr_from // 4) / sr_from
    x = (0.5 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
    y = resample(x, sr_from, sr_to)
    spec = np.abs(np.fft.rfft(y))
    peak_bin = int(np.argmax(spec))
    freqs = np.fft.rfftfreq(y.size, d=1 / sr_to)
    assert abs(freqs[peak_bin] - 220.0) < 10.0
