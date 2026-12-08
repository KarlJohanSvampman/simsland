"""Pairwise social urges no longer flood the intention list; broken-commitment talk is a conversation intention;
hygiene nagging is rationed and settles; a dirtier room is a more pressing clean."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import social_intentions as SI
from systems import social_odor as SO


def test_urges_capped(monkeypatch):
    c = {"id": "a", "relationships": {f"p{i}": {} for i in range(8)},
         "active_intentions": [{"type": "clean_zone", "priority": 45}]}
    w = {"tick": 1, "characters": {f"p{i}": {"id": f"p{i}"} for i in range(8)}}

    def fake(c, other, world):
        for t in ("gossip", "contact_person", "visit_person", "seek_comfort"):
            SI.add_social_intention(c, {"type": t, "target_id": other["id"], "priority": 90, "reason": "x"})
    monkeypatch.setattr(SI, "generate_social_intentions", fake)
    SI.update_social_intentions(c, w)
    urges = [i for i in c["active_intentions"] if i["type"] in SI.URGE_TYPES]
    assert len(urges) == SI.URGE_SLOTS and len({i["type"] for i in urges}) == SI.URGE_SLOTS
    assert all(i["priority"] <= SI.URGE_MAX_PRIORITY and i["source"] == "social_urge" for i in urges)
    assert any(i["type"] == "clean_zone" for i in c["active_intentions"])
    SI.update_social_intentions(c, w)                      # stable, not growing
    assert len([i for i in c["active_intentions"] if i["type"] in SI.URGE_TYPES]) == SI.URGE_SLOTS
    from brain import intention_history as H
    H.track(c, w)
    assert all(not k.startswith(("gossip", "contact_person")) for k in c["_intention_seen"])


def test_inquire_is_a_conversation_intention():
    from systems import social_memory as SM
    c, o = {"id": "a", "social_intentions": []}, {"id": "b", "name": "Bob"}
    SM._maybe_inquire(c, o, {"commitment": "the dishes"}, {"tick": 1, "characters": {}})
    assert not c.get("active_intentions")
    assert c["social_intentions"][0]["intention"] == "resolve_tension" and c["social_intentions"][0]["target_id"] == "b"


def test_hygiene_rationed_and_settled():
    w = {"tick": 1000, "characters": {}}
    c = {"id": "a", "household_id": "h", "x": 0, "y": 0, "relationships": {}, "active_intentions": []}
    mate = {"id": "m", "household_id": "h", "x": 1, "y": 0, "body": {"odor": 80}}
    stranger = {"id": "s", "household_id": "z", "x": 1, "y": 1, "body": {"odor": 80}}
    w["characters"] = {"a": c, "m": mate, "s": stranger}
    assert SO._may_suggest(c, "m", w) and not SO._may_suggest(c, "m", w)       # once per cooldown
    assert not SO._may_suggest(c, "s", w)                                      # not a stranger
    c["active_intentions"] = [{"type": "suggest_hygiene", "target_id": "m"}]
    SO.settle_hygiene_intentions(c, w)
    assert c["active_intentions"]                                              # still smelly, still here
    mate["x"] = 40
    SO.settle_hygiene_intentions(c, w)
    assert not c["active_intentions"]
    c["active_intentions"] = [{"type": "suggest_hygiene", "target_id": "m"}]
    mate.update(x=1, body={"odor": 5})
    SO.settle_hygiene_intentions(c, w)
    assert not c["active_intentions"] and c["_intention_done"]


def test_clean_priority_scales(monkeypatch):
    from systems import chores as CH
    import systems.family_roles as FR
    monkeypatch.setattr(FR, "is_child", lambda c: False)
    monkeypatch.setattr(CH, "worst_zone_below_threshold", lambda w, c: "z1")
    monkeypatch.setattr(CH, "_wants_to_nag", lambda c: False)
    out = {}
    for level in (39, 5):
        monkeypatch.setattr(CH, "get_room_cleanliness", lambda w, z, lv=level: lv)
        c = {"id": "a", "cleanliness_threshold": 40, "active_intentions": []}
        CH.maybe_react_to_mess(c, {"tick": 1, "characters": {}})
        out[level] = c["active_intentions"][0]["priority"]
    assert out[39] < 50 and out[5] >= 75


def test_fed_child_is_done():
    from systems import child_care as CC
    from brain import intention_history as H
    p = {"id": "p", "active_intentions": [{"type": "feed_child_k", "child_id": "k"}]}
    k = {"id": "k", "household_id": "h"}
    w = {"tick": 5, "characters": {"p": p, "k": k}, "households": {"h": {"members": ["p", "k"]}}}
    H.track(p, w)
    CC._drop_for_parents(w, k, "feed_child_k")
    w["tick"] = 6
    H.track(p, w)
    assert p["intention_history"][-1]["outcome"] == "done"


def test_old_inquiry_retired(monkeypatch):
    monkeypatch.setattr(SI, "generate_social_intentions", lambda c, o, w: None)
    c = {"id": "a", "relationships": {"b": {}}, "social_intentions": [],
         "active_intentions": [{"type": "inquire_about_contract", "target_id": "b", "priority": 35, "reason": "missed x"}]}
    SI.update_social_intentions(c, {"tick": 1, "characters": {"b": {"id": "b"}}})
    assert not c["active_intentions"] and c["social_intentions"][0]["intention"] == "resolve_tension"

def test_escalation_ceiling_and_lapse():
    from brain import intentions as I
    c = {"id": "a", "active_intentions": [
        {"type": "express_concern", "category": "social", "priority": 40, "deadline_tick": 0, "target_id": "b"},
        {"type": "eat_food", "category": "survival", "priority": 80, "deadline_tick": 0},
        {"type": "clean_zone", "category": "chores", "priority": 60, "deadline_tick": 0}]}
    w = {"tick": 0, "characters": {}}
    for n in range(1, 8):
        w["tick"] = n * 100000
        for i in c["active_intentions"]:
            i["deadline_tick"] = w["tick"] - 1
        I.check_intention_deadlines(c, w)
    by = {i["type"]: i for i in c["active_intentions"]}
    assert "express_concern" not in by                               # let go once red and still ignored
    assert by["eat_food"]["priority"] == 100 and by["clean_zone"]["priority"] == 85
