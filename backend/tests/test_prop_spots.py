"""People stand at things, not in them (the user, 2026-12-29). Run: python -m pytest -q tests/test_prop_spots.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.prop_spots as S   # noqa: E402

DEFS = {"prop_templates": {
    "oven_stove": {"footprint": [{"dx": 0, "dy": 0}, {"dx": 1, "dy": 0}], "anchors": [{"name": "anchor_cook", "interaction": "cook"}]},
    "counter": {}, "ceiling_light": {"ceiling_mounted": True}, "chair": {}, "register": {}}}


def world(*props, **chars):
    ps = [dict({"id": f"p{i}", "rotation": 0}, template=t, x=x, y=y) for i, (t, x, y) in enumerate(props)]
    ground = {f"{x},{y}": {"walkable": True} for x in range(20) for y in range(20)}
    return {"tick": 10, "props": ps, "definitions": DEFS, "buildings": [], "world_tile_lookup": ground,
            "characters": {k: dict({"id": k, "posture": "standing"}, **v) for k, v in chars.items()}}


COOK = {"name": "anchor_cook", "interaction": "cook"}


def test_in_front_of_the_stove():
    w = world(("oven_stove", 5, 5))
    assert S.standing_spot(w, w["props"][0], COOK) == (5, 6)
    w = world(("oven_stove", 5, 5), ("counter", 5, 6))                               # something in front: beside it
    assert S.standing_spot(w, w["props"][0], COOK) == (4, 5)
    w["props"][0]["rotation"] = 180
    assert S.standing_spot(w, w["props"][0], COOK) == (5, 4)


def test_a_spot_the_prop_gives_stays():
    w = world(("register", 5, 5))
    assert S.standing_spot(w, w["props"][0], {"name": "x", "interaction": "checkout", "dx": 0, "dy": 1}) == (5, 6)


def test_sat_on_slept_in_and_lamps():
    w = world(("chair", 5, 5), ("ceiling_light", 8, 8))
    assert S.standing_spot(w, w["props"][0], {"name": "anchor_sit", "interaction": "sit"}) == (5, 5)
    assert S.standing_spot(w, w["props"][1], {"name": "a", "interaction": "toggle_light"}) == (8, 8)


def test_boxed_in_stays_where_it_was():
    w = world(("counter", 5, 5), *[("counter", 5 + a, 5 + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b])
    assert S.standing_spot(w, w["props"][0], COOK) == (5, 5)


def test_out_of_it(monkeypatch):
    import systems.movement as M
    import systems.navigation as N
    walked = []
    monkeypatch.setattr(N, "plan_character_route", lambda w, c, x, y: walked.append((c["id"], x, y)) or True)
    monkeypatch.setattr(M, "start_moving", lambda c, w: c.update(is_moving=True))
    cooking = {"type": "cook_recipe", "phase": "using", "target_id": "p0"}
    w = world(("oven_stove", 5, 5), ("chair", 9, 9), ("chair", 12, 12), cook=dict(x=5, y=5, activity=cooking), idle=dict(x=9, y=9),
              sits=dict(x=12, y=12, posture="sitting_seat", seat_prop_id="p2"), free=dict(x=2, y=2))
    S.sweep(w)
    c = w["characters"]
    assert (c["cook"]["x"], c["cook"]["y"]) == (5, 6) and c["cook"]["activity"] is cooking            # still cooking, in front of it
    assert walked == [("idle", 9, 10)] and (c["sits"]["x"], c["free"]["x"]) == (12, 2)


def test_nobody_already_there():
    w = world(("oven_stove", 5, 5), other=dict(x=5, y=6))
    assert S.standing_spot(w, w["props"][0], COOK, {"id": "me", "x": 0, "y": 0}) != (5, 6)
