"""Examine looks for what matters (aims, whose it is, who used it), not what the thing is; traces left by use; anything
learned about someone is thought over (systems/learned_about.py); no examining mid-conversation."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.action_router as AR
import systems.learned_about as LA
import systems.reflection as RF
from systems import traces as T


def _world():
    a = {"id": "a", "name": "Pamela", "x": 1, "y": 1, "building_id": "b1", "room_id": "kitchen", "household_id": "h",
         "inventory": [], "active_intentions": [{"type": "eat_food", "priority": 60, "reason": "You're hungry."}],
         "relationships": {}}
    r = {"id": "r", "name": "Rachel", "x": 9, "y": 9, "building_id": "b1", "household_id": "h", "relationships": {},
         "inventory": [{"id": "ph1", "object_type": "phone", "template_id": "smartphone", "owner_id": "r"}]}
    d = {"id": "d", "name": "Daniel", "x": 20, "y": 20, "building_id": "b2", "relationships": {}, "inventory": []}
    return {"tick": 10000, "characters": {"a": a, "r": r, "d": d}, "props": [], "placed_items": {}, "conversations": {},
            "households": {"h": {"home_id": "b1", "storage": {"resources": []}}}}


def test_phone_action_leaves_trace():
    w = _world(); r = w["characters"]["r"]
    T.leave_trace(r, w, {"type": "phone_send_text", "target": "d", "message": "meet me at 8, don't tell Pamela"})
    tr = r["inventory"][0]["traces"][-1]
    assert tr["by"] == "r" and tr["with"] == "d" and "meet me" in tr["detail"]
    line = T.describe_trace(w, tr, "phone", viewer_id="a")
    assert "Rachel" in line and "to Daniel" in line and "meet me" in line, line
    assert T.leave_trace(r, w, {"type": "examine", "target": "ph1"}) is None


def test_examine_learns_and_reflects(monkeypatch):
    w = _world(); a, r = w["characters"]["a"], w["characters"]["r"]
    T.leave_trace(r, w, {"type": "phone_send_text", "target": "d", "message": "meet me at 8"})
    phone = r["inventory"].pop()                       # ... then set down where Pamela finds it
    phone.update(x=2, y=1, building_id="b1"); w["placed_items"]["ph1"] = phone
    seen = {}
    import llm.llm_gate as G
    monkeypatch.setattr(G, "run_llm_call", lambda coro, **k: (coro.close(), None)[1])
    monkeypatch.setattr(RF, "_submit", lambda job: seen.setdefault("jobs", []).append(job))
    import brain.agent_wake as AW
    monkeypatch.setattr(AW, "wake_at", lambda *a, **k: None)
    name, facts = AR._build_examine_facts(a, w, "ph1", {})
    assert facts["whose"] == "belongs to Rachel" and any("Daniel" in s for s in facts["signs_of_use"]), facts
    AR._resolve_examine_target(a, w, "ph1", {})
    subjects = {j["target_id"] for j in seen["jobs"] if j["kind"] == "learned"}
    assert subjects == {"r", "d"}, subjects
    assert "Rachel" in a["environment_scan"]["focused"]
    # the same thing isn't thought over twice
    n = len(seen["jobs"]); AR._resolve_examine_target(a, w, "ph1", {})
    assert len(seen["jobs"]) == n


def test_apply_learned_moves_relationship():
    w = _world(); a = w["characters"]["a"]
    req = {"subject": {"id": "r", "name": "Rachel"}, "fact": "Rachel is meeting Daniel in secret", "source": "phone",
           "believe": 0.5}
    rec = LA.apply_learned(a, w, req, {"feeling": "hurt", "thought": "She's hiding things from me.",
                                       "changes_things": True, "trust": -6, "friendship": -20, "want": "ask her about it"})
    rel = a["relationships"]["r"]
    assert rel["trust"] == -3 and rel["friendship"] == -4, rel           # clamped to 8, times belief
    assert any(i["type"] == "react_to_news" and i["target_id"] == "r" for i in a["active_intentions"])
    assert "hiding" in a["cognition"]["staged_knowledge"][-1] and rec["changes"]
    b = w["characters"]["d"]
    LA.apply_learned(b, w, req, {"thought": "Huh.", "changes_things": False, "trust": 5})
    assert "r" not in b["relationships"] or not b["relationships"]["r"].get("trust")


def test_no_examining_while_talking(monkeypatch):
    w = _world(); a = w["characters"]["a"]
    w["conversations"]["c1"] = {"active": True, "participants": ["a", "r"], "medium": "in_person"}
    called = []
    monkeypatch.setattr(AR, "_resolve_examine_target", lambda *x, **k: called.append(1) or ("x", "y"))
    monkeypatch.setattr(AR, "_not_in_sight", lambda *x: None)
    AR._route_examine(a, w, {"type": "examine", "target": "fridge1"})
    assert not called and "talking with Rachel" in a["cognition"]["staged_knowledge"][-1]
