"""The house on record is the one they live in; a family only "moves" when it really does; and what followed from it being
wrong (live 2026-12-28). Run: python -m pytest -q tests/test_homes_on_record.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from house_world import make_world                             # noqa: E402
from core import scheduler                                     # noqa: E402
from systems import action_router as AR, guests, household_manager as HM, life_plans as LP, privacy, projects as P   # noqa: E402
from systems.room_assignment import refresh_character_room     # noqa: E402


@pytest.fixture
def w():
    w = make_world()
    w["tick"] = 50000
    w["calendar"] = {"minute_of_day": 10, "hour": 0, "minute": 10, "weekday": "Monday"}
    for b in w["buildings"]:
        w.setdefault("homes", {})[b["id"]] = {"id": b["id"], "rent": 0, "quality": .5, "crime_risk": .3, "vacant": b["id"] == "house_1",
                                              "household_id": b["owner_household_id"]}
    for c in w["characters"].values():
        c.update(age=40, traits=[], relationships={}, legal={"status": "free"}, activity=None, route=[], is_moving=False,
                 off_grid=False, cognition={}, inventory=[])
    return w


def _shift(w):
    """Everyone on record one house off, as live."""
    for h, b in (("lind", "house_1"), ("oka", "starter_house_1"), ("mor", "starter_house_2")):
        w["households"][h]["home_id"] = b
        w["homes"][b]["household_id"] = h


def _step(w, n=1):
    for _ in range(n):
        w["tick"] += 1
        for c in w["characters"].values():
            refresh_character_room(c, w)
            guests.track(c, w)
        scheduler.fire_due(w)


def test_the_record_is_put_right_and_they_are_home_again(w):
    r = w["characters"]["robert"]                                # an Okafor, in the Okafors' house
    r.update(x=60, y=8, building_id="starter_house_2", inventory=[{"object_type": "key", "home_id": "oka", "building_id": "starter_house_3"}])
    _shift(w)
    w["households"] = {k: w["households"][k] for k in ("mor", "lind", "oka")}
    refresh_character_room(r, w)
    guests.track(r, w)
    assert r["guest_visit"]["household_id"] == "mor" and not privacy.at_home(w, r)      # a guest in his own kitchen
    assert len(HM.repair_homes(w)) == 3
    assert [w["households"][h]["home_id"] for h in ("lind", "oka", "mor")] == ["starter_house_1", "starter_house_2", "starter_house_3"]
    assert w["homes"]["house_1"]["vacant"] and w["homes"]["starter_house_2"]["household_id"] == "oka"
    assert r["inventory"][0]["building_id"] == "starter_house_2"
    _step(w)
    assert "guest_visit" not in r and privacy.at_home(w, r)
    assert HM.repair_homes(w) == []


def test_a_family_moves_only_when_it_has_planned_to_and_then_really_does(w, monkeypatch):
    import importlib.util
    from core import event_bus
    assert importlib.util.find_spec("systems.migration") is None and not event_bus._subscribers.get("household_wants_to_move")
    h, j = w["households"]["lind"], w["characters"]["joseph"]
    h["members"] = ["joseph"]
    plan = {"id": "m", "kind": "move", "title": "Move house", "stage": "underway", "owner_id": "joseph", "spent": 0, "tick": w["tick"], "details": {}}
    h["life_plans"] = {"m": plan}
    monkeypatch.setattr(LP._hb(), "deposit_to_bucket", lambda *a: None)
    LP._move(j, w, h, plan)                                      # nothing furnished is free
    assert h["home_id"] == "starter_house_1" and plan["stage"] == "ready" and plan["waiting_for_home"]
    w["props"].append({"id": "b", "building_id": "house_1", "anchors": [{"interaction": "sleep"}, {"interaction": "use_toilet"}]})
    LP._move(j, w, h, plan)
    assert plan["stage"] == "done" and h["home_id"] == "house_1" and h["building_ids"] == ["house_1"] and w["homes"]["starter_house_1"]["vacant"]
    assert HM.repair_homes(w) == []


def test_a_plan_starts_at_least_four_months_after_the_idea(w):
    from datetime import date
    from systems import dated_plans as DP
    w["calendar"].update(year=2026, month=12, day=28)
    h = w["households"]["lind"]
    for kind in ("move", "vehicle", "vacation"):
        plan = {"id": kind, "kind": kind, "title": kind, "owner_id": "joseph", "tick": w["tick"],
                "details": {"people": ["joseph"]}}
        assert (date.fromisoformat(LP.book_start(w, h, plan)) - DP.today(w)).days >= 120, kind
    old = {"id": "old", "kind": "vehicle", "title": "A car", "owner_id": "joseph", "tick": w["tick"] - 200 * 86400,
           "details": {}}                                        # saved for longer than that: it can start within days
    assert (date.fromisoformat(LP.book_start(w, h, old)) - DP.today(w)).days < 30


def test_a_plan_is_never_paid_for_with_a_loan(w):
    from systems import household_budget as HB
    h = w["households"]["lind"]
    plan = {"id": "p", "kind": "vehicle", "title": "A car", "estimate": {"total": 5000}}
    assert not [a for a in HB.plan_alternatives(w, h, plan) if a["id"] == "loan" or "loan" in a["effects"]]


def test_a_child_at_the_neighbours_at_night_goes_home(w):
    k = w["characters"]["kathleen"]
    k.update(age=9, age_group="child", x=35, y=5, building_id="starter_house_1")
    w["characters"]["joseph"].update(x=34, y=4, building_id="starter_house_1", off_grid=True)
    _step(w)
    scheduler.cancel(w, guests._owner(k), "curfew")               # its timer lost
    _step(w, 700)
    assert k.get("travel_state") == "walking_home" or k["building_id"] == "starter_house_2"


def test_nothing_is_said_to_someone_in_another_house(w):
    j, r = w["characters"]["joseph"], w["characters"]["robert"]
    j.update(x=34, y=4, building_id="starter_house_1")
    r.update(x=60, y=8, building_id="starter_house_2")
    AR.apply_speech(j, w, {"target": "robert", "speech_act": "declare", "utterance": "Hey, where are you?"})
    AR.apply_speech(j, w, {"target": "robert", "speech_act": "declare", "utterance": "I couldn't find you anywhere."})
    assert not j.get("current_speech") and len(j["cognition"]["staged_knowledge"]) == 1
    assert not AR._elsewhere(j, dict(r, building_id="starter_house_1"))
    assert not AR._elsewhere(dict(j, building_id=None), dict(r, x=36, y=6))         # at the door


def test_a_child_is_not_in_a_project_with_other_grown_ups(w):
    ch = w["characters"]
    kid = dict(ch["kathleen"], id="kid", age=9, household_id="lind")
    ch["kid"] = kid
    w["households"]["lind"]["members"].append("kid")
    p = {"id": "p1", "title": "Garden", "description": "", "state": "ongoing", "leader": "joseph", "kind": "private", "history": [],
         "members": {m: P._member_record(w) for m in ("joseph", "robert")}}
    assert not P.may_be_in(w, p, kid)                             # a neighbour is in it, though her father leads it
    p["members"].pop("robert")
    assert P.may_be_in(w, p, kid)
    p["members"].update(robert=P._member_record(w), kid=P._member_record(w))
    w["projects"] = {"p1": p, "p2": {"id": "p2", "state": "concluded", "members": {}}}
    P._repair3(w)
    assert set(p["members"]) == {"joseph", "robert"}
    kid["expectations"] = {"project:p2:0": {}, "project:p1:0": {}, "go_to_school": {}}
    kid["active_intentions"] = [{"type": "expectation:project:p2:0"}, {"type": "expectation:go_to_school"}, {"type": "eat"}]
    P._drop_leftovers(w)
    assert set(kid["expectations"]) == {"go_to_school"} and [i["type"] for i in kid["active_intentions"]] == ["expectation:go_to_school", "eat"]


def test_the_list_says_whether_the_door_is_locked(w):
    from systems.house_locks import is_locked, set_locked
    privacy.ensure_front_doors(w)
    set_locked(w, "starter_house_1", True)
    assert is_locked(w, "starter_house_1") and not is_locked(w, "starter_house_2")
    front = [i for i in w["placed_items"].values() if i.get("front_door_of")]
    assert {i["object_type"] for i in front if i["front_door_of"] == "starter_house_1"} == {"door_locked"}


def test_go_over_first_instead_of_talking_through_a_wall(w):
    from systems.conversation_reach import check_pair
    j, r = w["characters"]["joseph"], w["characters"]["robert"]
    j.update(x=36, y=9, building_id="starter_house_1")
    r.update(x=40, y=9, building_id="starter_house_1")
    for c in (j, r):
        refresh_character_room(c, w)
    assert not check_pair(w, j, r)["talking_range"]
    for line in ("Can I talk to you for a minute?", "About dinner, then."):
        AR.apply_speech(j, w, {"target": "robert", "speech_act": "ask", "utterance": line})
        w["tick"] += 20
    assert not j.get("current_speech") and j["move_target"]["target_id"] == "robert"
    assert sum("going over" in t for t in j["cognition"]["staged_knowledge"]) == 1
    assert not AR._go_over_first(j, w, "robert", "YELL: Dinner's ready!", {"target": "robert"})
    r.update(x=36, y=8)
    refresh_character_room(r, w)
    assert not AR._go_over_first(j, w, "robert", "Hi", {"target": "robert"})
