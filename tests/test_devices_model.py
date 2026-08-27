import pytest

from app.audio.devices import AudioDeviceInfo, DeviceType, AudioBackend, find_device


def dev(name, is_default=False, did=None):
    return AudioDeviceInfo(
        name=name, device_id=did or f"sc|{name}", device_type=DeviceType.INPUT,
        backend=AudioBackend.WASAPI, channels=2,
        default_sample_rate=48000.0, is_default=is_default,
    )


def test_find_by_id():
    a, b = dev("a"), dev("b")
    assert find_device("sc|b", [a, b]) is b


def test_find_prefers_configured_then_default_then_first():
    d1 = dev("x")
    d2 = dev("d", is_default=True)
    assert find_device(None, [d1, d2]) is d2          # default wins
    assert find_device(None, [d1]) is d1              # fallback first
    assert find_device("sc|missing", [d1]) is d1      # stale id -> default/first
    assert find_device(None, []) is None
