import json

from app.config import Config


def test_defaults_load(tmp_path):
    cfg = Config.load(local_path=tmp_path / "local.json")
    assert cfg.get("audio.profile") == "balanced"
    assert cfg.get("voice.language") == "pt"


def test_profile_apply_ranges(tmp_path):
    local = tmp_path / "local.json"
    cfg = Config.load(local_path=local)
    assert cfg.apply_profile("low_latency")
    assert cfg.get("voice.beam_size") == 1
    assert cfg.get("voice.endpointing_ms") in range(250, 351)

    assert cfg.apply_profile("max_quality")
    assert cfg.get("voice.endpointing_ms") >= 500
    # presets must not leak across profiles via persisted file
    fresh = Config.load(local_path=local)
    assert fresh.get("voice.endpointing_ms") >= 500

    assert cfg.apply_profile("does_not_exist") is False


def test_set_persists_to_local(tmp_path):
    local = tmp_path / "settings.local.json"
    cfg = Config.load(local_path=local)
    cfg.set("voice.endpointing_ms", 333)
    data = json.loads(local.read_text(encoding="utf-8"))
    assert data["voice"]["endpointing_ms"] == 333


def test_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("NYVS_AUDIO__FRAME_MS", "10")
    cfg = Config.load(local_path=tmp_path / "local.json")
    assert cfg.get("audio.frame_ms") == 10
