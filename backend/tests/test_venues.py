"""Town places (systems/venues.py): seeded on the map, solid footprints, zones; visiting a business (open, old enough,
paid, inside out of sight, out again with what they came for); sellers roaming and approaching; lots leased."""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from systems import venues as V

DEFS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "simulations", "default", "definitions.json")


@pytest.fixture(scope="module")
def defs():
    with open(DEFS) as f:
        return json.load(f)


def _world(defs, hour=12):
    lookup = {}
    for x in range(100):
        for y in range(100):
            t = "road" if x % 20 == 0 or y % 20 == 0 else ("sidewalk" if x % 20 in (1, 19) or y % 20 in (1, 19) else "grass")
            lookup[f"{x},{y}"] = {"x": x, "y": y, "type": t, "walkable": True, "movement_cost": 1.0}
    w = {"tick": 1000, "calendar": {"hour": hour}, "definitions": defs, "characters": {}, "world_objects": [],
         "world_tile_lookup": lookup, "world_tiles": list(lookup.values())}
    return w


def _char(cid="a", age=30, cash=500, x=27, y=21):
    from systems.personal_items import make_wallet
    return {"id": cid, "name": cid.upper(), "age": age, "x": x, "y": y, "inventory": [make_wallet(cash, owner_id=cid)],
            "health_state": {"doctor_visits_needed": 2}, "stress": 40}


@pytest.fixture
def world(defs, monkeypatch):
    import systems.outdoor_navigation as ON
    monkeypatch.setattr(ON, "build_outdoor_navigation", lambda w: w.__setitem__("outdoor_navigation", {}))
    w = _world(defs)
    V.ensure_venues(w)
    return w


def test_seeded_on_the_map(world):
    vs = world["venues"]
    assert {"hospital_1", "police_1", "post_office_1", "corner_store_1", "liquor_1", "lot_1", "dealer_1",
            "worker_1"} <= set(vs)
    taken = set()
    for v in vs.values():
        if v["kind"] == "mobile":
            continue
        fp = set(V.footprint(v))
        assert not fp & taken, v["id"]                       # no overlaps
        taken |= fp
        assert all(20 < x % 100 and y >= 21 and x % 20 not in (0, 1, 19) and y % 20 not in (0, 1, 19) for x, y in fp), v["id"]
        e = v["entrance"]
        assert world["world_tile_lookup"][f"{e['x']},{e['y']}"]["type"] == "sidewalk" and (e["x"], e["y"]) not in fp
    lk = world["world_tile_lookup"]
    h = vs["hospital_1"]
    assert lk[f"{h['x0']},{h['y0']}"]["walkable"] is False           # a building is solid
    assert lk[f"{vs['lot_1']['x0']},{vs['lot_1']['y0']}"]["walkable"] is True   # an empty lot isn't
    assert lk["50,50"]["type"] == "park"
    objs = {o["id"]: o for o in world["world_objects"]}
    assert objs["venue:hospital_1"]["type"] == "venue" and objs["venue:lot_1"]["type"] == "lot" \
        and objs["venue:dealer_1"]["type"] == "mobile_vendor"
    assert "FOR RENT" in objs["venue:lot_1"]["label"]
    n = len(world["world_objects"])
    V.ensure_venues(world)                                            # idempotent
    assert len(world["world_objects"]) == n
    assert V.zone_at(world, 50, 50)["id"] == "central_park" and V.zone_at(world, 5, 5)["id"] == "residential_row"


def test_visit_store_buys_and_comes_out(world):
    c = _char(x=51, y=21)
    world["characters"]["a"] = c
    assert V.route_visit(c, world, {"type": "visit_place", "target": "corner_store_1", "what": "a sandwich"})
    assert c["travel_state"] == "inside_venue" and c["travel_hidden"] and c["inside_venue"]["id"] == "corner_store_1"
    from systems.personal_items import wallet_cash
    assert wallet_cash(c) == 495
    world["tick"] = c["inside_venue"]["until"]
    V.sweep(world)
    assert not c.get("inside_venue") and not c["travel_hidden"] and c.get("travel_state") is None
    assert any(i.get("template_id") == "sandwich" for i in c["inventory"])
    assert (c["x"], c["y"]) == (51, 21)
    assert world["venues"]["corner_store_1"]["takings"] == 5


def test_hospital_service_effect(world):
    c = _char(x=27, y=21)
    world["characters"]["a"] = c
    V.route_visit(c, world, {"target": "hospital_1", "what": "checkup"})
    world["tick"] = c["inside_venue"]["until"]
    V.sweep(world)
    assert c["health_state"]["doctor_visits_needed"] == 1


def test_closed_too_young_and_broke(world, defs):
    c = _char(x=45, y=21)
    world["calendar"]["hour"] = 22                                    # post office 8-18
    V.route_visit(c, world, {"target": "post_office_1", "what": "send a package"})
    assert not c.get("inside_venue") and "closed" in c["cognition"]["staged_knowledge"][-1]
    world["calendar"]["hour"] = 12
    kid = _char("k", age=16, x=57, y=21)
    V.route_visit(kid, world, {"target": "liquor_1", "what": "beer"})
    assert not kid.get("inside_venue") and "too young" in kid["cognition"]["staged_knowledge"][-1]
    broke = _char("b", cash=1, x=27, y=21)
    V.route_visit(broke, world, {"target": "hospital_1", "what": "emergency care"})
    assert not broke.get("inside_venue") and "afford" in broke["cognition"]["staged_knowledge"][-1]
    teen = _char("t", age=16, x=51, y=21)
    V.route_visit(teen, world, {"target": "corner_store_1", "what": "cigarettes"})
    assert not teen.get("inside_venue")


def test_walks_there_then_arrives(world, monkeypatch):
    import systems.navigation as N
    import systems.movement as M
    monkeypatch.setattr(N, "plan_character_route", lambda w, c, x, y: True)
    monkeypatch.setattr(M, "start_moving", lambda c, w: c.__setitem__("is_moving", True))
    c = _char(x=5, y=15)
    world["characters"]["a"] = c
    V.route_visit(c, world, {"target": "corner_store_1", "what": "milk"})
    assert c["_venue_trip"]["venue"] == "corner_store_1" and c["is_moving"]
    c["is_moving"] = False
    c["x"], c["y"] = 51, 21
    V.sweep(world)
    assert c["inside_venue"]["id"] == "corner_store_1"


def test_places_for_context(world):
    adult, kid = _char(x=50, y=21), _char("k", age=12, x=50, y=21)
    names = {p["id"] for p in V.places_for(adult, world)}
    assert "corner_store_1" in names and "lot_1" not in names
    assert "liquor_1" not in {p["id"] for p in V.places_for(kid, world)}
    world["venues"]["dealer_1"].update(present=True, x=50, y=22)
    assert "dealer_1" in {p["id"] for p in V.places_for(adult, world)}
    assert "dealer_1" not in {p["id"] for p in V.places_for(kid, world)}
    store = [p for p in V.places_for(adult, world) if p["id"] == "corner_store_1"][0]
    assert "open" in store["summary"] and "$" in store["summary"]


def test_seller_hours_roam_and_approach(world):
    d = world["venues"]["dealer_1"]
    world["calendar"]["hour"] = 12
    V.sweep(world)
    assert d["present"] is False
    world["calendar"]["hour"] = 22
    start = (d["x"], d["y"])
    for _ in range(5):
        world["tick"] += 2
        V.sweep(world)
    assert d["present"] and (d["x"], d["y"]) != start
    z = V.zone_at(world, d["x"], d["y"])
    assert z["id"] == "central_park"
    c = _char(x=d["x"], y=d["y"] + 1)
    kid = _char("k", age=14, x=d["x"] + 1, y=d["y"])
    world["characters"] = {"a": c, "k": kid}
    V._approach(world, d, V.spec(world, d))
    assert c.get("_vendor_offer", {}).get("venue") == "dealer_1" and "need anything" in c["cognition"]["staged_knowledge"][-1]
    assert not kid.get("_vendor_offer")
    obj = V.sync_object(world, d)
    assert obj["says"] and obj["present"]
    # buy on the spot
    V.route_visit(c, world, {"target": "dealer_1", "what": "a joint"})
    assert any(i.get("template_id") == "cannabis_joint" for i in c["inventory"]) and not c.get("inside_venue")


def test_private_service_hides_both(world):
    w = world["venues"]["worker_1"]
    world["calendar"]["hour"] = 23
    w.update(present=True, x=50, y=50)
    c = _char(x=50, y=51)
    world["characters"]["a"] = c
    V.route_visit(c, world, {"target": "worker_1", "what": "some company"})
    assert c["inside_venue"]["id"] == "worker_1" and c["travel_hidden"]
    assert V.sync_object(world, w)["present"] is False
    world["tick"] = c["inside_venue"]["until"]
    V.sweep(world)
    assert not c.get("inside_venue") and V.sync_object(world, w)["present"] is True


def test_lease_churn(world):
    rng = random.Random(1)
    for v in world["venues"].values():
        if v["kind"] == "lot":
            v["tenant"] = None
    tpl = V.templates(world)["empty_lot"]
    tpl["move_in_chance_per_day"] = 1.0
    moved = V.lease_churn(world, rng=rng)
    assert len(moved) == 3 and all(m[1] == "in" for m in moved)
    lot = world["venues"]["lot_1"]
    assert lot["tenant"]["name"] and not lot["available_for_rent"]
    assert world["world_tile_lookup"][f"{lot['x0']},{lot['y0']}"]["walkable"] is False
    assert V.is_open(world, lot) in (True, False)
    c = _char(x=lot["entrance"]["x"], y=lot["entrance"]["y"])
    world["calendar"]["hour"] = 12
    if V.is_open(world, lot):
        V.route_visit(c, world, {"target": "lot_1", "what": V.offerings(world, lot)[0][2]})
        assert c.get("inside_venue")
    tpl["move_in_chance_per_day"], tpl["move_out_chance_per_day"] = 0.0, 1.0
    out = V.lease_churn(world, rng=rng)
    assert len(out) == 3 and world["venues"]["lot_1"]["tenant"] is None
    tpl["move_out_chance_per_day"] = 0.03


def test_park_walk(world, monkeypatch):
    import systems.navigation as N
    import systems.movement as M
    monkeypatch.setattr(N, "plan_character_route", lambda w, c, x, y: True)
    monkeypatch.setattr(M, "start_moving", lambda c, w: c.__setitem__("is_moving", True))
    c = _char(x=5, y=15)
    world["characters"]["a"] = c
    assert "central_park" in {p["id"] for p in V.places_for(c, world)}
    V.route_visit(c, world, {"target": "central_park", "what": "a walk"})
    assert c["_venue_trip"]["venue"] == "central_park"
    sx, sy = c["_venue_trip"]["spot"]
    c["is_moving"] = False
    c["x"], c["y"] = sx, sy
    V.sweep(world)
    assert c.get("_park_walk") and c["is_moving"] and c["move_target"]["target_type"] == "park_walk"
    c["is_moving"] = False
    world["tick"] = c["_park_walk"]["until"]
    c.setdefault("lt_needs", {})["nature"] = {"points": 50, "frustration": 0.6, "last_satisfied_tick": 0}
    V.sweep(world)
    assert not c.get("_park_walk") and c["lt_needs"]["nature"]["frustration"] < 0.6


def test_consume(defs):
    from systems import substances as S
    from systems.personal_items import make_item
    w = {"tick": 1, "definitions": defs, "characters": {}}
    adult, teen = {"id": "a", "age": 30, "inventory": []}, {"id": "t", "age": 16, "inventory": []}
    beer = make_item("bottle_of_beer", world=w, owner_id="a")
    coke = make_item("bag_of_cocaine", world=w, owner_id="a")
    adult["inventory"] += [beer, coke]
    teen["inventory"].append(make_item("cannabis_joint", world=w, owner_id="t"))
    assert S.kind_of(w, beer) == "alcohol" and S.kind_of(w, coke) == "drug"
    import systems.action_router as AR
    monkey = {"occ": AR._occupy}
    AR._occupy = lambda c, world, a: a
    try:
        assert S.route_consume(adult, w, {"target": beer["id"]}) and adult["activity"]["type"] == "drink_alcohol"
        assert S.route_consume(adult, w, {"target": coke["id"]}) and adult["activity"]["type"] == "use_substance"
        assert not S.route_consume(teen, w, {"target": teen["inventory"][0]["id"]})
    finally:
        AR._occupy = monkey["occ"]
    import systems.body as B
    taken = []
    orig = B.on_consume_complete
    B.on_consume_complete = lambda c, world, t: taken.append(t.get("drug_id"))
    try:
        S.finish_use(adult, w, adult["activity"])
        assert taken == ["cocaine"] and coke in adult["inventory"] and coke["uses_left"] == 4
    finally:
        B.on_consume_complete = orig


def test_visit_place_to_a_room_is_a_walk(world, monkeypatch):
    import systems.action_router as AR
    moved = []
    monkeypatch.setattr(AR, "_route_move", lambda c, w, a, mode="walk": moved.append(a["target"]))
    c = _char(x=5, y=5)
    assert V.route_visit(c, world, {"type": "visit_place", "target": "room:house_1:dining_room_1", "what": "check"})
    assert moved == ["room:house_1:dining_room_1"] and not c.get("_venue_trip")
    from brain.action_resolver import _ROOM_MOVE_TYPES
    assert "visit_place" in _ROOM_MOVE_TYPES



def test_all_places_listed_by_relevance(world):
    """Every place is listed; what matters to them now comes first, with why; distance only breaks ties."""
    c = _char(x=95, y=2)
    world["characters"]["a"] = c
    base = [p["id"] for p in V.places_for(c, world)]
    assert "central_park" in base and "hospital_1" in base and "corner_store_1" in base
    c["body"] = {"hunger": 90, "hydration": 80}
    first = V.places_for(c, world)[0]
    assert first["id"] == "corner_store_1" and "hungry" in first["summary"], first
    c["body"] = {"hunger": 10, "hydration": 80}
    c["lt_needs"] = {"nature": {"points": 20, "frustration": 0.9}}
    first = V.places_for(c, world)[0]
    assert first["id"] == "central_park" and "outdoors" in first["summary"], first
    c["lt_needs"] = {}
    c["active_intentions"] = [{"type": "go_to_doctor", "reason": "my back has been in pain", "priority": 70}]
    assert V.places_for(c, world)[0]["id"] == "hospital_1"
    c["active_intentions"] = [{"type": "errand", "reason": "send a package to grandma", "priority": 60}]
    assert V.places_for(c, world)[0]["id"] == "post_office_1"
    c["active_intentions"] = []
    c["addictions"] = {"cigarettes": {"severity": 0.6}}
    first = V.places_for(c, world)[0]
    assert first["id"] == "liquor_1" and "crave cigarettes" in first["summary"], first
