"""Live 2026-12-26: the toothbrush was fetched, brushing never followed, and every new decision to brush queued another
copy (Rachel had 80). Run: python -m pytest -q tests/test_fetch_once.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from house_world import make_world                             # noqa: E402
from systems.schema_defaults import ensure_world_defaults      # noqa: E402
from systems import item_fetch as IF                           # noqa: E402
from systems.activities import start_activity                  # noqa: E402
from systems.occupancy import interrupt_activity               # noqa: E402


def _setup():
    w = make_world()
    w["tick"] = 500000
    ensure_world_defaults(w)
    c = w["characters"]["joseph"]
    sink = next(p for p in w["props"] if p["building_id"] == "starter_house_1"
                and any(a.get("interaction") == "brush_teeth" for a in p.get("anchors") or []))
    c.update(building_id="starter_house_1", _in_building="starter_house_1", activity=None, posture="standing",
             is_moving=False, x=sink["x"], y=sink["y"] + 1, activity_queue=[], held_stack=[])
    c["inventory"] = [i for i in c.get("inventory") or [] if i.get("template_id") != "toothbrush"]
    w.setdefault("placed_items", {})["tb"] = {
        "id": "tb", "template_id": "toothbrush", "name": "Toothbrush", "size": 1, "owner_id": c["id"],
        "household_id": c.get("household_id"), "building_id": "starter_house_1", "room_id": c.get("room_id"),
        "x": c["x"], "y": c["y"], "kept_here": True, "location": "placed"}
    from systems.home_stock import home_buildings
    assert "starter_house_1" in home_buildings(w["households"][c["household_id"]])
    return w, c


def _kinds(c):
    return [(t["type"], t["status"]) for t in c["activity_queue"]]


def test_fetched_then_brushed():
    w, c = _setup()
    assert start_activity(c, w, "brush_teeth")
    assert c["activity"]["type"] == "retrieve_item"
    IF.execute(c, w, c["activity"])
    assert any(i["id"] == "tb" for i in c["inventory"])
    assert (c.get("activity") or {}).get("type") == "brush_teeth", (c.get("activity"), _kinds(c))
    IF.tidy_queue(c, w)
    assert c["activity_queue"] == []


def test_deciding_again_and_again_keeps_one():
    w, c = _setup()
    for _ in range(6):
        assert start_activity(c, w, "brush_teeth")
        w["tick"] += 60
        interrupt_activity(c, w, reason="something came up")
    assert start_activity(c, w, "brush_teeth")
    assert start_activity(c, w, "brush_teeth")                  # already fetching it
    assert _kinds(c) == [("retrieve_item", "active"), ("begin_activity", "pending")], _kinds(c)


def test_cut_short_is_dropped():
    w, c = _setup()
    start_activity(c, w, "brush_teeth")
    interrupt_activity(c, w, reason="the phone rang")
    IF.sweep(w)
    assert c["activity_queue"] == [] and not c.get("activity")


def test_the_old_pile_is_cleared_and_nothing_starts():
    w, c = _setup()
    for i in range(40):
        c["activity_queue"] += [
            {"id": f"r{i}", "type": "retrieve_item", "params": {"for": "brush_teeth", "item_id": "tb", "placed": True},
             "depends_on": [], "status": ["done", "failed", "active", "pending"][i % 4]},
            {"id": f"b{i}", "type": "begin_activity", "params": {"activity": "brush_teeth"}, "depends_on": [f"r{i}"],
             "status": "pending"}]
    c["activity_queue"].append({"id": "h", "type": "hobby_session", "params": {}, "depends_on": [], "status": "pending"})
    IF.sweep(w)
    assert [t["id"] for t in c["activity_queue"]] == ["h"] and not c.get("activity")


def test_put_back_afterwards():
    w, c = _setup()
    start_activity(c, w, "brush_teeth")
    IF.execute(c, w, c["activity"])
    c["activity"] = None

    class R:
        def random(self):
            return 0.999
    IF.on_activity_finished({"character_id": c["id"], "activity_type": "brush_teeth"}, w, rng=R())
    assert c["activity"]["type"] == "return_item"
    IF.execute(c, w, c["activity"])
    assert "tb" in w["placed_items"] and not any(i["id"] == "tb" for i in c["inventory"])
    IF.tidy_queue(c, w)
    assert c["activity_queue"] == []
