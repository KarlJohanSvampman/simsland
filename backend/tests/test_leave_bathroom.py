"""Live 2026-12-26: Rachel went shopping and the bathroom stayed locked behind her for an hour; and someone finished in
there leaves it. Run: python -m pytest -q tests/test_leave_bathroom.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from house_world import make_world                             # noqa: E402
from systems.schema_defaults import ensure_world_defaults      # noqa: E402
from systems import privacy as PV                              # noqa: E402


def _setup():
    w = make_world()
    w["tick"] = 500000
    ensure_world_defaults(w)
    shower = next(p for p in w["props"] if (p.get("type") or p.get("template")) == "shower"
                  and p["building_id"] == "starter_house_1")
    bath = PV.prop_room(w, shower)
    a, b = w["characters"]["joseph"], w["characters"]["robert"]
    for x in (a, b):
        x.update(building_id="starter_house_1", _in_building="starter_house_1", activity=None, posture="standing",
                 is_moving=False)
        x.pop("partner_id", None)
    a.update(room_id=bath, x=shower["x"] - 1, y=shower["y"] + 1)
    b.update(room_id="starter_house_1:living_room_1", x=28, y=8)
    return w, a, b, bath


def test_someone_out_on_a_trip_does_not_hold_the_bathroom():
    w, a, b, bath = _setup()
    a["activity"] = {"type": "use_toilet", "phase": "using"}
    PV.sweep(w)
    assert PV.lock_of(w, bath) and PV.closed_to(b, w, bath)
    a.update(activity=None, off_grid=True)                      # gone shopping; room_id is still the bathroom
    PV.sweep(w)
    assert not PV.lock_of(w, bath) and not PV.closed_to(b, w, bath) and not PV.taken_for(b, w, bath, "use_toilet")
    assert PV.answer_knock(b, w, bath)                          # and nobody answers "Occupied!"


def test_done_in_there_and_out():
    w, a, b, bath = _setup()
    a["activity"] = {"type": "take_shower", "phase": "using"}
    PV.sweep(w)
    a["activity"] = None
    PV.sweep(w)
    assert not a.get("is_moving")                               # not the instant they finish
    w["tick"] += PV.DONE_IN_THERE_S + 1
    PV.sweep(w)
    assert a.get("is_moving") and a["move_target"]["target_id"].startswith("room:")
    assert PV.room_kind(a["move_target"]["target_id"]) not in PV.BATHROOM_KINDS


def test_still_busy_in_there_stays():
    for busy in ("use_toilet", "take_shower", "brush_teeth", "clean"):
        w, a, b, bath = _setup()
        a["activity"] = {"type": busy, "phase": "using"}
        PV.sweep(w)
        w["tick"] += 120
        PV.sweep(w)
        assert not a.get("is_moving") and a["activity"]["type"] == busy, busy


def test_just_came_in_gets_time():
    w, a, b, bath = _setup()
    PV.sweep(w)
    w["tick"] += PV.DONE_IN_THERE_S + 5
    PV.sweep(w)
    assert not a.get("is_moving")
    w["tick"] += PV.JUST_CAME_IN_S
    PV.sweep(w)
    assert a.get("is_moving")


def test_bursting_uses_the_toilet_instead_of_leaving():
    w, a, b, bath = _setup()
    a.setdefault("body", {}).update(bladder=100, bowels=10)
    PV.sweep(w)
    w["tick"] += PV.DONE_IN_THERE_S + 1
    PV.sweep(w)
    act = a.get("activity") or {}
    toilet = next((p for p in w["props"] if p["id"] == act.get("target_id")), None)
    assert act.get("type") == "use_toilet", act
    assert toilet and PV.prop_room(w, toilet) == bath
