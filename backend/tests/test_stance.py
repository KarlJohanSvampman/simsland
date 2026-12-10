"""Sitting and leaning as posture: seats near things, comfort in conversations (tired, frail, partner seated, a host
offering a seat), getting up to walk, corners/doorframes for leaning, whereabouts not cutting off a sit."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import stance as S


def _world():
    chair = {"id": "ch1", "template": "armchair", "x": 3, "y": 3, "building_id": "b",
             "anchors": [{"name": "anchor_sit", "interaction": "sit"}]}
    sofa = {"id": "so1", "template": "sofa", "x": 9, "y": 3, "building_id": "b",
            "anchors": [{"name": "anchor_sit_1", "interaction": "sit"}]}
    tv = {"id": "tv1", "template": "tv", "x": 10, "y": 5, "building_id": "b", "anchors": []}
    a = {"id": "a", "name": "Anthony", "age": 36, "x": 2, "y": 3, "building_id": "b", "household_id": "h1",
         "posture": "standing", "body": {"fatigue": 10}}
    g = {"id": "g", "name": "Guest", "age": 40, "x": 4, "y": 4, "building_id": "b", "household_id": "h2",
         "posture": "standing", "body": {"fatigue": 10}}
    return {"tick": 1000, "props": [chair, sofa, tv], "characters": {"a": a, "g": g},
            "households": {"h1": {"building_id": "b"}, "h2": {}}, "conversations": {}, "walls": {}}, a, g


def _quiet(monkeypatch):
    import systems.posture as P
    monkeypatch.setattr(P, "set_posture", lambda c, w, p: c.__setitem__("posture", p))
    import systems.privacy as PV
    monkeypatch.setattr(PV, "prop_room", lambda w, p: None)
    monkeypatch.setattr("systems.props.may_use_fixture", lambda c, w, p: True)


def test_seat_near_things(monkeypatch):
    _quiet(monkeypatch)
    w, a, g = _world()
    assert S.seat_for(a, w)[0]["id"] == "ch1"
    tv = w["props"][2]
    assert S.seat_for(a, w, near=tv, radius=S.VIEW_RADIUS)[0]["id"] == "so1"
    w["props"][1]["anchors"][0]["occupied_by"] = "x"
    assert S.seat_for(a, w, near=tv, radius=3) is None


def test_sit_adjacent_then_get_up_frees_it(monkeypatch):
    _quiet(monkeypatch)
    w, a, g = _world()
    assert S.sit(a, w, S.seat_for(a, w)) and a["posture"] == "sitting_seat" and a["seat_prop_id"] == "ch1"
    assert not a.get("activity")                                     # sitting is not an activity
    assert S.get_up(a, w) and a["posture"] == "standing"
    assert w["props"][0]["anchors"][0]["occupied_by"] is None and "seat_prop_id" not in a


def test_conversation_partner_seated_makes_sitting_likely(monkeypatch):
    _quiet(monkeypatch)
    w, a, g = _world()
    w["conversations"]["c1"] = {"active": True, "participants": ["a", "g"], "started_at": 990}
    base = S.sit_chance(g, w, [a])
    a["posture"] = "sitting_seat"
    assert S.sit_chance(g, w, [a]) > base + 0.3
    kid = dict(g, age=7)
    assert S.sit_chance(kid, w, []) > S.sit_chance(dict(g), w, [])


def test_host_offers_a_seat(monkeypatch):
    _quiet(monkeypatch)
    w, a, g = _world()
    w["conversations"]["c1"] = {"active": True, "participants": ["a", "g"], "started_at": 900}
    a.update(posture="sitting_seat", seat_prop_id="ch1")
    w["props"][0]["anchors"][0]["occupied_by"] = "a"
    w["props"].append({"id": "ch2", "template": "chair", "x": 4, "y": 5, "building_id": "b",
                       "anchors": [{"name": "anchor_sit", "interaction": "sit"}]})
    said = []
    monkeypatch.setattr("systems.incidental_speech.fire_incidental", lambda c, t, line, w, target_id=None: said.append(line))
    g["_stand_since"] = 900
    did = S.comfort(g, w, random.Random(1))
    assert said and did == "sit" and g["posture"] == "sitting_seat" and g["seat_prop_id"] == "ch2"


def test_walking_gets_them_up(monkeypatch):
    _quiet(monkeypatch)
    w, a, g = _world()
    S.sit(a, w, S.seat_for(a, w))
    import core.active_loops as AL
    monkeypatch.setattr(AL, "add", lambda *x, **k: None)
    from systems.movement import start_moving
    a["move_target"] = {"x": 9, "y": 9, "target_id": "kitchen"}
    start_moving(a, w)
    assert a["posture"] == "standing" and "seat_prop_id" not in a


def test_corner_and_doorframe_preferred():
    from systems import walls as W
    plain = {"id": "w1", "x": 5, "y": 5, "orientation": "h", "building_id": "b"}
    corner = {"id": "w2", "x": 6, "y": 7, "orientation": "h", "building_id": "b"}
    corner_v = {"id": "w3", "x": 7, "y": 7, "orientation": "v", "building_id": "b"}
    allw = [plain, corner, corner_v]
    assert W.lean_score({}, corner, 5, 6, set(), allw) < W.lean_score({}, plain, 5, 6, set(), allw)
    assert W.lean_score({}, plain, 5, 6, {(5, 4)}, allw) < W.lean_score({}, plain, 5, 6, set(), allw)


def test_lying_talks_and_gets_up_when_heated_or_told(monkeypatch):
    _quiet(monkeypatch)
    monkeypatch.setattr("systems.occupancy.interrupt_activity", lambda c, w, reason=None, outcome=None: c.__setitem__("activity", None))
    w, a, g = _world()
    a.update(posture="lying", activity={"type": "lie_down"}, emotional_temperature=30, traits=["patient"])
    conv = {"id": "c1", "active": True, "participants": ["a", "g"], "history": [
        {"tick": 990, "speaker": "g", "utterance": "Did you see the game?"}]}
    w["conversations"]["c1"] = conv
    assert S.get_up_from_lying(a, w) is None and a["posture"] == "lying"           # talks lying down
    conv["history"].append({"tick": 995, "speaker": "g", "utterance": "Get up, this is serious."})
    assert S.get_up_from_lying(a, w) and a["posture"] == "standing"
    b = dict(a, id="b", posture="lying", activity={"type": "lie_down"}, traits=["short_tempered"], _getup_seen=[])
    w["characters"]["b"] = b
    w["conversations"]["c2"] = {"id": "c2", "active": True, "participants": ["b", "g"], "history": [
        {"tick": 996, "speaker": "g", "utterance": "Get up!"}]}
    del w["conversations"]["c1"]
    assert S.get_up_from_lying(b, w) is None and b["posture"] == "lying"            # refuses to be ordered about
    b["emotional_temperature"] = 80
    assert S.get_up_from_lying(b, w) and b["posture"] == "standing"                 # but it got heated


def test_asleep_is_not_lying_awake():
    w, a, g = _world()
    a.update(posture="lying", activity={"type": "sleep"})
    assert not S.lying_awake(a)
