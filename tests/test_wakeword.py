import time

import pytest

from app.speech.wakeword import (
    TranscriptKeywordWake,
    WakeDecision,
    normalize_text,
)


def make_wake(**kw):
    defaults = dict(name="nyra", aliases=["naira"], threshold=0.72,
                    cooldown_s=2.0, followup_window_s=30.0)
    defaults.update(kw)
    return TranscriptKeywordWake(**defaults)


def test_normalize_accents_and_case():
    assert normalize_text("  NýRA! ") == "nyra"
    assert normalize_text("Água") == "agua"


def test_wake_match_exact_and_fuzzy():
    w = make_wake()
    now = time.time()
    dec, cleaned, info = w.evaluate("Nyra, verifica o Home Assistant", now)
    assert dec == WakeDecision.SEND_REMAINDER and info["wake"]
    assert cleaned.startswith("verifica")

    # fuzzy mishearing via alias
    w2 = make_wake()
    dec2, _, info2 = w2.evaluate("Naira, que horas são", now + 10)
    assert dec2 == WakeDecision.SEND_REMAINDER and info2["wake"]


def test_cooldown_blocks_immediate_repeat_then_recovers():
    w = make_wake(cooldown_s=5.0)
    t0 = 1000.0
    d1, _, _ = w.evaluate("nyra status", t0)
    d2, _, info2 = w.evaluate("nyra status again", t0 + 1.0)
    d3, _, _ = w.evaluate("nyra third", t0 + 6.0)
    assert d1 == WakeDecision.SEND_REMAINDER
    assert d2 == WakeDecision.SUPPRESS and info2.get("cooldown_repeat")
    assert d3 == WakeDecision.SEND_REMAINDER


def test_followup_window_allows_plain_speech_then_expires():
    w = make_wake(followup_window_s=30.0)
    t0 = 500.0
    first, _, _ = w.evaluate("nyra abre o painel", t0)
    second, _, i2 = w.evaluate("e mostra os gráficos", t0 + 5)   # no wake word
    third, _, i3 = w.evaluate("fecha tudo", t0 + 45)             # window over
    assert first == WakeDecision.SEND_REMAINDER
    assert second == WakeDecision.SEND_FULL and i2.get("followup")
    assert third == WakeDecision.SUPPRESS


def test_unrelated_phrase_suppressed_in_wake_mode():
    w = make_wake()
    dec, _, info = w.evaluate("verifica o Home Assistant", time.time())
    assert dec == WakeDecision.SUPPRESS and not info["wake"]


def test_strip_wake_variants():
    w = make_wake()
    assert w.strip_wake("Nyra, verifica") .lower().startswith("verifica")
    assert "nyra" not in normalize_text(w.strip_wake("NYRA! status"))
