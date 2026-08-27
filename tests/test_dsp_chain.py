import numpy as np
import pytest

from app.dsp.noise_suppression import SpectralGateNS, make_noise_suppressor
from app.dsp.pipeline import DspChain


def sine(freq, seconds, amp=0.5, sr=16000):
    t = np.arange(int(sr * seconds)) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


class _Cfg(dict):
    def get(self, key, default=None):
        node = super().get(key, default)
        if "." in key:
            parts = key.split(".")
            root = super().get(parts[0])
            if isinstance(root, dict):
                out = root
                for p in parts[1:]:
                    if not isinstance(out, dict) or p not in out:
                        return default
                    out = out[p]
                return out
        return node


def feed_streaming(ns, x, frame=320):
    outs = []
    for i in range(0, x.size - frame + 1, frame):
        outs.append(ns.process(x[i:i + frame]))
    return np.concatenate(outs) if outs else np.zeros(0, dtype=np.float32)


def test_spectral_ns_reduces_stationary_noise():
    ns = SpectralGateNS(rate=16000)
    noise = (np.random.default_rng(2).normal(0, 0.02, 16000 * 2)).astype(np.float32)
    signal = sine(1000, 2.0, amp=0.25)
    noisy = (signal + noise).astype(np.float32)

    out = feed_streaming(ns, noisy)

    # measure high-band noise energy: residual after removing the tone via FFT notch
    def tone_band_energy(v):
        spec = np.abs(np.fft.rfft(v))
        peak_bin = int(np.argmax(spec))
        e = spec.copy()
        lo, hi = max(peak_bin - 8, 0), min(peak_bin + 9, e.size)
        e[lo:hi] = 0
        return float(np.mean(e))

    in_residual = tone_band_energy(noisy)
    out_residual = tone_band_energy(out)
    assert out_residual < in_residual  # stationary noise reduced


def test_spectral_ns_passes_transients_reduces_noise():
    """Stationary tone is 'noise' for any spectral subtractor; what must
    survive is transient/onset content riding above the tracked floor."""
    ns = SpectralGateNS(rate=16000)
    rng = np.random.default_rng(9)
    sr = 16000
    noise = (rng.normal(0, 0.02, sr)).astype(np.float32)
    burst = np.zeros_like(noise)
    t_burst = np.arange(2400) / sr
    burst[8000:10400] = (0.3 * np.sin(2 * np.pi * 900 * t_burst)
                         * (0.5 + 0.5 * np.sin(2 * np.pi * 12 * t_burst))).astype(np.float32)
    full = (noise + burst).astype(np.float32)

    out = feed_streaming(ns, full)

    def rms(v):
        v = np.asarray(v)
        return float(np.sqrt(np.mean(np.square(v))))

    warm_in, warm_out = rms(full[1000:7000]), rms(out[1000:7000])
    burst_in, burst_out = rms(full[8500:10200]), rms(out[8500:10200])
    tail_in, tail_out = rms(full[11000:15500]), rms(out[11000:15500])

    assert warm_out < 0.8 * warm_in          # stationary hiss attenuated
    assert tail_out < 0.7 * tail_in          # floor keeps suppressing after burst
    assert burst_out > 0.6 * burst_in        # onset largely survives
    assert burst_out > 5.0 * max(tail_out, 1e-6)


def test_spectral_ns_identity_during_learning_window():
    ns = SpectralGateNS(rate=16000)
    x = sine(300, 0.05, amp=0.2)          # <= init frames
    out = feed_streaming(ns, x)
    core = out[out.size // 3: 2 * out.size // 3]
    base = x[x.size // 3: x.size // 3 + core.size]
    ratio = np.sqrt(np.mean(core ** 2)) / max(np.sqrt(np.mean(base ** 2)), 1e-9)
    assert 0.8 < ratio < 1.25             # WOLA reconstructs when g==1


def test_factory_respects_config_flags():
    cfg_off = _Cfg(dsp={"noise_suppression_enabled": False,
                        "noise_suppression_backend": "spectral_gate"})
    ns_off = make_noise_suppressor(cfg_off)
    assert ns_off.status == "DISABLED"

    cfg_on = _Cfg(dsp={"noise_suppression_enabled": True,
                       "noise_suppression_backend": "spectral_gate"})
    ns_on = make_noise_suppressor(cfg_on)
    assert ns_on.status == "ACTIVE"

    cfg_unknown = _Cfg(dsp={"noise_suppression_enabled": True,
                            "noise_suppression_backend": "rnnoise"})
    ns_u = make_noise_suppressor(cfg_unknown)
    assert ns_u.status == "UNAVAILABLE"  # honest until proven (PARTE 10)


def test_dsp_chain_order_and_passthrough_latency():
    cfg = _Cfg(dsp={
        "dc_blocker_enabled": True, "high_pass_enabled": True,
        "noise_suppression_enabled": True, "agc_enabled": True,
        "noise_gate_enabled": True,
        "noise_gate_threshold_dbfs": -60.0,   # keep gate open for this test
        "agc_max_gain_db": 6.0,
    })
    chain = DspChain(cfg, rate=16000, frame_ms=20)
    names = [s for s, _ in chain.stages]
    assert names.index("highpass") < names.index("ns") < \
        names.index("agc") < names.index("gate") < names.index("limiter")

    x = sine(300, 0.4, amp=0.05)
    import time as _t
    worst = 0.0
    y_parts = []
    for i in range(0, x.size - 320 + 1, 320):
        t0 = _t.perf_counter()
        y = chain.process(x[i:i + 320])
        worst = max(worst, (_t.perf_counter() - t0) * 1000)
        y_parts.append(y)
    assert worst < 15.0          # per-20ms-frame budget (target <20-30ms PARTE 64)
    assert sum(p.size for p in y_parts) >= x.size * 0.9
