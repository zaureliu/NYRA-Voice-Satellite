import threading

from app.events import EventBus, Event, EventType, HealthRegistry, HealthState


def test_pubsub_delivers_and_isolates_failures():
    bus = EventBus()
    got = []
    bad_calls = []

    def good(event):
        got.append(event.type)

    def bad(event):
        bad_calls.append(1)
        raise RuntimeError("boom")

    bus.subscribe(bad)
    bus.subscribe(good)
    bus.publish(EventType.SPEECH_START, {"x": 1})

    assert got == [EventType.SPEECH_START]
    assert len(bad_calls) == 1  # bad handler didn't kill delivery


def test_health_registry_transitions_publish():
    bus = EventBus()
    seen = []
    bus.subscribe(lambda e: seen.append((e.payload["subsystem"], e.payload["to"])))
    hr = HealthRegistry(bus)
    hr.set("stt", HealthState.STARTING)
    hr.set("stt", HealthState.READY, "base/cpu")
    assert ("stt", str(HealthState.STARTING)) in seen
    assert ("stt", str(HealthState.READY)) in seen
    assert hr.snapshot()["stt"]["state"] == str(HealthState.READY)


def test_event_history_bounded():
    bus = EventBus(history_size=5)
    for i in range(10):
        bus.publish(EventType.ERROR, {"i": i})
    history = list(bus._history)
    assert len(history) == 5
