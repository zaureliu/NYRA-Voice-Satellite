import pytest

from app.nyra.protocol import (
    PROTOCOL_NAME,
    SatelliteIdentity,
    chat_request,
    is_valid_turn_id,
    new_turn_id,
    transcript_envelope,
)


def test_turn_id_matches_nyra_regex_contract():
    tid = new_turn_id()
    assert tid.startswith("turn_")
    assert is_valid_turn_id(tid)
    assert not is_valid_turn_id("nope")
    assert not is_valid_turn_id("turn_XYZ!")  # non hex
    assert not is_valid_turn_id("turn_" + "a" * 3)  # too short (<8)


def test_chat_request_shape_and_validation():
    body = chat_request("  olá mundo  ", new_turn_id(), synthesize=False)
    assert body == {"message": "olá mundo", "synthesize": False,
                    "turn_id": body["turn_id"]}
    with pytest.raises(ValueError):
        chat_request("   ", new_turn_id())


def test_transcript_envelope_fields():
    identity = SatelliteIdentity(satellite_id="sat-1", display_name="D", location="office")
    session = "sess123"
    tid = new_turn_id()
    env = transcript_envelope(identity, session, tid, {
        "text": "Nyra, verifica o Home Assistant",
        "language": "pt",
        "final": True,
    })
    assert env["protocol"] == PROTOCOL_NAME
    for key in ("type", "satellite_id", "session_id", "turn_id", "timestamp",
                "text", "language", "final"):
        assert key in env
    with pytest.raises(ValueError):
        transcript_envelope(identity, session, "bad", {"text": "x"})


def test_hello_contains_capabilities():
    ident = SatelliteIdentity(satellite_id="sat-9", capabilities={"stt": True})
    hello = ident.hello("s1")
    assert hello["type"] == "hello" and hello["session_id"] == "s1"
    assert hello["capabilities"] == {"stt": True}
