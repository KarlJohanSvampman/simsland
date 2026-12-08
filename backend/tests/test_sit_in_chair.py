"""Sitting in a chair: interact "sit" on an armchair seats them (on arrival); a refused move tells them why."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.action_router as AR


def _world():
    chair = {"id": "ch", "template": "armchair", "x": 5, "y": 5, "building_id": "h",
             "anchors": [{"name": "anchor_sit", "interaction": "sit", "x": 0, "y": 1}]}
    c = {"id": "d", "name": "Daniel", "x": 5, "y": 6, "posture": "standing", "alive": True}
    return {"tick": 10, "props": {"ch": chair}, "characters": {"d": c}, "definitions": {}}, c, chair


def test_sits_when_there(monkeypatch):
    w, c, chair = _world()
    monkeypatch.setattr("systems.props.prop_distance", lambda c, p: 1)
    AR._route_interact(c, w, {"type": "interact", "target": "ch", "interaction": "sit"}, {})
    assert c["posture"] == "sitting_seat" and c["activity"]["anchor_name"] == "anchor_sit"
    assert chair["anchors"][0]["occupied_by"] == "d"


def test_walks_standing_then_sits_by_anchor(monkeypatch):
    w, c, chair = _world()
    monkeypatch.setattr("systems.props.prop_distance", lambda c, p: 9)
    monkeypatch.setattr("systems.navigation.plan_character_route", lambda w, c, x, y: False)
    c["posture"] = "sitting_seat"
    AR._route_interact(c, w, {"type": "interact", "target": "ch", "interaction": "sit"}, {})
    assert c["posture"] == "standing" and c["activity"]["phase"] == "walking"
    assert c["activity"]["anchor_name"].startswith("anchor_sit")      # activities.py sits them on arrival


def test_busy_move_says_why(monkeypatch):
    w, c, chair = _world()
    said = []
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda c, w, k, d: said.append(d["line"]))
    c["activity"] = {"type": "interact", "interaction": "sit", "target_id": "ch", "anchor_name": "anchor_sit"}
    AR._route_move(c, w, {"type": "move", "target": "ch"})
    AR._route_move(c, w, {"type": "move", "target": "kitchen"})
    assert "already there" in said[0] and "stand up" in said[1]
    AR._route_stand_up(c, w, {})
    assert c["activity"] is None and c["posture"] == "standing"
