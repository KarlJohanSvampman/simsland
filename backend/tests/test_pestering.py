"""Pestered: the same person at you again and again, and it boils over fast (the user, 2026-12-15).
Run: python -m pytest -q tests/test_pestering.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.pestering as PS                                # noqa: E402


def _w(age_by=40, age_to=40):
    a = {"id": "a", "name": "Pamela Martinez", "first_name": "Pamela", "age": age_by}
    b = {"id": "b", "name": "Daniel Martinez", "first_name": "Daniel", "age": age_to, "traits": []}
    return {"tick": 1000, "characters": {"a": a, "b": b}}, a, b


def test_escalates(monkeypatch):
    said, events, grievances = [], [], []
    monkeypatch.setattr("systems.incidental_speech.fire_incidental",
                        lambda c, kind, text, world, target_id=None, tone="normal": said.append((c["id"], text, tone)))
    monkeypatch.setattr("core.event_bus.emit", lambda name, data: events.append((name, data)))
    monkeypatch.setattr("systems.grievances.add_grievance", lambda c, by, kind, world, **k: grievances.append((by, kind)))
    monkeypatch.setattr("brain.memory.store_memory", lambda *a, **k: None)
    monkeypatch.setattr("brain.agent_wake.wake", lambda *a, **k: None)
    w, a, b = _w()
    steps = []
    for i in range(7):
        w["tick"] += 30
        steps.append(PS.note(w, a, b, "calling their name", random.Random(i)))
    assert steps == [0, 0, 3, 4, 5, 6, 6]
    assert said and said[0][0] == "b"
    assert not grievances, "repeated contact must not manufacture an insult/threat grievance"
    assert any(n == "impulsive_outburst" and d["act_type"] == "property_damage" and d["because_of"] == "a" for n, d in events)
    assert b["impulse_state"]["anger_pressure"] > 0.7


def test_spread_out_is_fine(monkeypatch):
    monkeypatch.setattr("brain.agent_wake.wake", lambda *a, **k: None)
    w, a, b = _w()
    for _ in range(6):
        w["tick"] += PS.WINDOW_S
        assert PS.note(w, a, b, "talking") == 0


def test_no_lashing_out_at_a_small_child(monkeypatch):
    events = []
    monkeypatch.setattr("systems.incidental_speech.fire_incidental", lambda *a, **k: None)
    monkeypatch.setattr("core.event_bus.emit", lambda name, data: events.append(name))
    monkeypatch.setattr("systems.grievances.add_grievance", lambda *a, **k: None)
    monkeypatch.setattr("brain.memory.store_memory", lambda *a, **k: None)
    monkeypatch.setattr("brain.agent_wake.wake", lambda *a, **k: None)
    w, a, b = _w(age_by=6)
    for _ in range(8):
        w["tick"] += 20
        PS.note(w, a, b, "waking them")
    assert "impulsive_outburst" not in events


def test_asleep_doesnt_count():
    """Calls, texts, knocks and words at someone asleep aren't noticed: only being woken counts (2026-12-16)."""
    from systems import pestering as PE
    w = {"tick": 1000, "characters": {}}
    a = {"id": "a", "name": "Rebecca Carter", "age": 34}
    b = {"id": "b", "name": "Anthony Carter", "age": 36, "activity": {"type": "sleep"}}
    for i in range(8):
        w["tick"] += 30
        assert PE.note(w, a, b, "starting another conversation") == 0
        assert PE.note(w, a, b, "calling") == 0
    assert not (b.get("_pestered") or {}).get("a")
    b["activity"] = None                                  # woken up: now it counts
    steps = [PE.note(w, a, b, "waking them") for _ in range(3)]
    assert steps[-1] == 3, steps
