"""Long-term-need wants are ticked off when met, outdoor/alone time meets nature/solitude, and a full list isn't churned."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import lt_needs as L
from brain import intention_history as H


def _char(**need):
    return {"id": "a", "name": "A", "x": 5, "y": 5, "active_intentions": [], "stress": 10,
            "lt_needs": {k: {"points": 50, "frustration": v, "last_satisfied_tick": 0, "phase_offset_ticks": 0}
                         for k, v in need.items()}}


def test_satisfy_marks_done_and_removes():
    w = {"tick": 1000, "characters": {}, "buildings": []}
    c = _char(exercise=0.5)
    L.generate_lt_need_intentions(c, w)
    assert any(i["type"] == "exercise" for i in c["active_intentions"])
    H.track(c, w)
    w["tick"] = 1100
    L.satisfy_lt_need(c, "exercise", w, hobby_id="sit_ups")
    assert not any(i["type"] == "exercise" for i in c["active_intentions"])
    H.track(c, w)
    rec = c["intention_history"][-1]
    assert rec["type"] == "exercise" and rec["outcome"] == "done", rec


def test_full_list_not_churned():
    w = {"tick": 1000, "characters": {}}
    c = _char(creative=0.6)
    c["active_intentions"] = [{"type": f"x{i}", "priority": 90} for i in range(L.MAX_INTENTIONS)]
    L.generate_lt_need_intentions(c, w)
    assert not any(i["type"] == "creative_outlet" for i in c["active_intentions"])


def test_outdoors_and_alone(monkeypatch):
    import brain.actionplans.resolvers as R
    monkeypatch.setattr(R, "is_outdoors", lambda c, w: True)
    monkeypatch.setattr(R, "nobody_in_view", lambda c, w: True)
    w = {"tick": 5000, "characters": {}}
    c = _char(nature=0.5, solitude=0.5)
    L.satisfy_from_activity(c, w, {"duration": 900}, "sit_and_relax")
    assert c["lt_needs"]["nature"]["frustration"] < 0.3 and c["lt_needs"]["solitude"]["frustration"] < 0.3
    c2 = _char(solitude=0.5)
    L.satisfy_from_activity(c2, w, {"duration": 900}, "wash_dishes")
    assert c2["lt_needs"]["solitude"]["frustration"] == 0.5
    c3 = _char(solitude=0.5)
    L.satisfy_from_activity(c3, w, {"duration": 60}, "sit_and_relax")
    assert c3["lt_needs"]["solitude"]["frustration"] == 0.5
