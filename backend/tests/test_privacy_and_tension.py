"""
Sexual tension that stacks up, doors locked from inside, who's home (the user, 2026-12-01).

A. Tension builds every day for every adult (faster with a high libido); a day that ends with it unmet stacks more on
   and tips it from wanting closeness toward wanting release; sex or masturbation releases it. Children: never.
B. Doing something private alone in a bathroom (or their own bedroom) locks it from inside; it opens again only when
   they're done or leave. Locked against everyone else: no route into or through it, its toilet counts as taken.
C. Who's home: home alone, or who else is.
D. Home alone, a man (or anyone into it) goes to the computer -- or the TV -- for porn first.

Run inside the backend container:   python tests/test_privacy_and_tension.py
"""
import os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

import systems.libido as L

# A
def cal(day):
    return {"year": 2026, "month": 12, "day": day, "hour": 12}
w = {"tick": 0, "calendar": cal(1), "characters": {}}
a = {"id": "a", "age": 35, "sex": "female", "attraction_profile": {"libido": 0.5}}
kid = {"id": "k", "age": 9, "age_group": "child", "attraction_profile": {"libido": 0.5}}
L.libido_for(a, w); L.libido_for(kid, w)
a["libido_state"]["tension"] = 0.0; a["libido_state"]["spike_until_tick"] = None
w["tick"] = L.TICKS_PER_DAY // 2
L.libido_for(a, w)
t_half = a["libido_state"]["tension"]
check("A: tension builds through the day", 0.2 < t_half < 0.35, t_half)
check("A: a child has none of it", "libido_state" not in kid or not kid["libido_state"].get("tension"), kid.get("libido_state"))
w["tick"] = L.TICKS_PER_DAY; L.libido_for(a, w)
check("A: about a day in, they want it dealt with", L.wants_release(a), a["libido_state"])
share0 = L.release_share(a)
w["tick"] = 2 * L.TICKS_PER_DAY; w["calendar"] = cal(2); L.libido_for(a, w)
w["tick"] = 3 * L.TICKS_PER_DAY; w["calendar"] = cal(3); L.libido_for(a, w)
check("A: each day that ends unmet counts", a["libido_state"]["unmet_days"] >= 1, a["libido_state"])
check("A: ... and it's more about release than closeness now", L.release_share(a) > share0, (share0, L.release_share(a)))
ctx = " ".join(L.get_libido_context(a, w).get("libido", []))
check("A: their prompt says so", "release" in ctx, ctx)
L.note_released(a, w, how="solo")
check("A: masturbation takes it (nearly) all away", a["libido_state"]["tension"] <= L.SOLO_LEFTOVER and a["libido_state"]["unmet_days"] == 0)
from brain.actionplans import runner, resolvers as R
check("A: the drive reads the tension", runner.drive_level({"age": 30, "libido_state": {"tension": 0.7}}, {}, {"source": "libido.tension"}) == 70
      and runner.drive_level({"age": 8, "libido_state": {"tension": 0.7}}, {}, {"source": "libido.tension"}) == 0)
check("A: released below 0.4", R.tension_released({"libido_state": {"tension": 0.3}}, {}) and
      not R.tension_released({"libido_state": {"tension": 0.6}}, {}))

# B
from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
import systems.privacy as P
from systems.room_assignment import room_at, refresh_character_room
w = make_world()
ensure_world_defaults(w)
for c in w["characters"].values():
    c["age"] = 40
k, rob = w["characters"]["kathleen"], w["characters"]["robert"]
toilet = next(p for p in w["props"] if p.get("building_id") == "starter_house_2"
              and any(an.get("interaction") == "use_toilet" for an in p.get("anchors") or []))
bath = P.prop_room(w, toilet)
check("B: the toilet is in a room we can find", bath and P.room_kind(bath) in P.BATHROOM_KINDS, bath)
k.update(x=toilet["x"], y=toilet["y"]); refresh_character_room(k, w)
k["activity"] = {"type": "use_toilet", "phase": "using", "phase_started_tick": 0, "duration": 300, "state": {}}
P.sweep(w)
check("B: on the toilet alone -> the door is locked", (P.lock_of(w, bath) or {}).get("by") == "kathleen", w.get("room_locks"))
check("B: locked against Robert, not against her", P.locked_against(rob, w, bath) and not P.locked_against(k, w, bath))
from systems.navigation import plan_character_route
ok = plan_character_route(w, rob, toilet["x"], toilet["y"])
check("B: no way in for anyone else", not ok, rob.get("route"))
from systems.interactions import begin_interaction
rob["activity"] = None
res = begin_interaction(rob, w, "use_toilet")
check("B: wanting the toilet: wait outside for it", res is None and (rob.get("activity") or {}).get("type") == "wait", rob.get("activity"))
k["activity"] = None
P.sweep(w)
check("B: done but still in there -> still locked (2026-12-15: locked while anyone is inside)", P.lock_of(w, bath))
k["room_id"] = None                                         # out of the bathroom
P.sweep(w)
check("B: done -> unlocked again", not P.lock_of(w, bath))
check("B: ... and whoever waited gets to try again", rob.get("activity") is None, rob.get("activity"))
check("B: never the living room", not P.lockable_by(k, "starter_house_2:living_room_4", w))
check("B: a bedroom of their own home, not someone else's", P.lockable_by(k, "starter_house_2:bedroom_5", w)
      and not P.lockable_by(k, "starter_house_1:bedroom_5", w))

# C
for c in w["characters"].values():
    refresh_character_room(c, w)
check("C: Robert's home too", [o["id"] for o in P.who_is_home(w, k)] == ["robert"] and not P.home_alone(w, k))
rob.update(x=5, y=40, building_id=None)
check("C: with him out, she's home alone", P.home_alone(w, k) and "alone" in " ".join(P.home_context(k, w)))

# D
w["props"].append({"id": "pc", "template": "desk_computer_a", "building_id": "starter_house_2", "x": 60, "y": 5,
                   "anchors": [{"name": "seat", "interaction": "computer_use"}]})
rob.update(sex="male")
k.update(sex="male")
check("D: a man home alone with a computer: porn first", R.porn_alone_at_home(k, w))
rob.update(x=60, y=8, building_id="starter_house_2")
check("D: not with someone else home", not R.porn_alone_at_home(k, w))
k["age"] = 16
rob.update(x=5, y=40, building_id=None)
check("D: never under 18", not R.porn_alone_at_home(k, w))

# D, the plan: Joseph lives alone; a computer at home -> Relieve Sexual Tension goes to it
from house_world import make_world as _mk
w = _mk()
w["tick"] = 20000
w["calendar"] = {"year": 2026, "month": 11, "day": 2, "hour": 14, "minute": 0, "second": 0,
                 "minute_of_day": 14 * 60, "weekday": "Monday"}
ensure_world_defaults(w)
j = w["characters"]["joseph"]
j.update(age=35, sex="male", relationships={})
j["libido_state"] = {"baseline": 0.5, "current": 0.8, "tension": 0.8, "unmet_days": 2, "spike_until_tick": None,
                     "denied_count": 0, "_last_roll_day": "2026-11-02", "_tension_tick": 20000}
for c in w["characters"].values():
    refresh_character_room(c, w)
w["props"].append({"id": "pc", "template": "desk_computer_a", "building_id": "starter_house_1", "x": 36, "y": 10,
                   "rotation": 0, "anchors": [{"name": "seat", "interaction": "computer_use", "x": 0, "y": 1}]})
res = runner.autopilot(j, w, {"type": "seek_sexual_release", "category": "private", "priority": 60, "reason": "x"})
trace = [(t.get("node"), t.get("out")) for t in ((j.get("plan_attempts") or {}).get("relieve_sexual_tension") or {}).get("trace") or []]
check("D: the plan takes him to the computer", (j.get("activity") or {}).get("type") == "masturbate_to_porn",
      f"{res} {j.get('activity')} {trace}")
from systems import activities as A
j["activity"] = {"type": "masturbate_to_porn", "phase": "using", "phase_started_tick": w["tick"], "duration": 1, "state": {}}
A.complete_activity(j, w, j["activity"])
check("D: ... and finishing releases it", j["libido_state"]["tension"] <= L.SOLO_LEFTOVER, j["libido_state"])

# E. every home has a TV, and it can be watched
w = _mk(); w["tick"] = 20000; ensure_world_defaults(w)
tvs = [p for p in w["props"] if p.get("template") == "television"]
homes = {h["home_id"] for h in w["households"].values()}
check("E: a TV in every home's living room", {p["building_id"] for p in tvs if "living_room" in p["room_id"]} == homes,
      [p["room_id"] for p in tvs])
check("E: wall-mounted, with a wall side", all(p.get("wall_side") in ("north", "south", "east", "west") for p in tvs))
from systems.home_tv import ensure_home_tvs
check("E: added once, not again on the next load", ensure_home_tvs(w) == [])
import systems.action_router as AR
k = w["characters"]["kathleen"]; k["activity"] = None
AR._route_watch_tv(k, w, {})
check("E: watching TV finds a seat that can see it", (k.get("activity") or {}).get("type") == "watch_tv", k.get("activity"))

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
