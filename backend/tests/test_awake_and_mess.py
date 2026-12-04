"""
2026-12-03 (live: everyone "awake for 140-230 hours"; arguments about cleaning up after dinner without end):

A. Hours awake reset however a sleep ends -- not only when it runs to its natural end; a nap takes some off.
B. "dinner cleanup" and "check on Christopher's mess after dinner" are cleaning chores, not cooking.
C. Rooms get dirty from the people in them (asleep less) and from what they do (each activity its own cost, cleaning
   nothing), read from simulations/default/mess_costs.json.

Run:   python tests/test_awake_and_mess.py
"""
import os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

# A
from systems import body as B
c = {"id": "a", "traits": [], "activity": None}
B.ensure_body(c)
w = {"tick": 0, "sim_time": 1_000_000.0}
c["body"]["_wake_sim_time"] = w["sim_time"] - 140 * 3600          # "awake for 140 hours"
B.update_body_needs(c, dt=1, world=w)
check("A: starts at 140 hours awake", abs(c["body"]["hours_awake"] - 140) < 0.1, c["body"]["hours_awake"])
c["activity"] = {"type": "sleep"}
for h in range(8):                                                  # asleep 8 hours, synced along the way
    w["sim_time"] += 3600
    B.update_body_needs(c, dt=1, world=w)
c["activity"] = None                                                # woken by the alarm: no on_sleep_complete
w["sim_time"] += 60
B.update_body_needs(c, dt=1, world=w)
check("A: woken early by anything -- the awake clock starts again", c["body"]["hours_awake"] < 0.1, c["body"]["hours_awake"])
w["sim_time"] += 10 * 3600
B.update_body_needs(c, dt=1, world=w)
before = c["body"]["hours_awake"]
c["activity"] = {"type": "sleep"}
B.update_body_needs(c, dt=1, world=w)
w["sim_time"] += 3600                                               # a one-hour nap
B.update_body_needs(c, dt=1, world=w)
c["activity"] = None
B.update_body_needs(c, dt=1, world=w)
check("A: a nap takes twice its length off", abs(c["body"]["hours_awake"] - (before + 1 - 2)) < 0.1, (before, c["body"]["hours_awake"]))
c["activity"] = {"type": "sleep"}
B.update_body_needs(c, dt=1, world=w)
w["sim_time"] += 120
B.update_body_needs(c, dt=1, world=w)
c["activity"] = None
was = c["body"]["hours_awake"]
B.update_body_needs(c, dt=1, world=w)
check("A: two minutes with eyes closed isn't sleep", c["body"]["hours_awake"] >= was, (was, c["body"]["hours_awake"]))

# B
from systems.agreements import classify
CLEAN = {"dust_and_wipe", "clean", "vacuum", "wash_dishes"}
for ob in ("dinner cleanup", "check on Christopher's mess after dinner", "tidy the kitchen after dinner",
           "clean-up after meals"):
    check(f"B: \"{ob}\" is kept by cleaning", set(classify(ob)[2]) & CLEAN and "cook" not in classify(ob)[2], classify(ob))
check("B: \"cook dinner every day\" is still cooking", "cook" in classify("cook dinner every day")[2])
check("B: dishes are still dishes", classify("help with the dishes after dinner")[2] == ["wash_dishes", "load_dishwasher"])

# C
from systems import chores as CH
check("C: costs come from mess_costs.json", CH.mess_costs().get("per_person") is not None)
check("C: cooking costs a lot, a shower some, TV a little, cleaning nothing",
      CH.mess_cost("cook_recipe") >= 5 and 1 <= CH.mess_cost("take_shower") <= 3 and CH.mess_cost("watch_tv") <= 1
      and CH.mess_cost("dust_and_wipe") == 0 and CH.mess_cost("wash_dishes_manual") == 0 and CH.mess_cost("clean_floors") == 0)
check("C: unknown activities: by keyword, else the default", CH.mess_cost("play_with_toys") == 2
      and CH.mess_cost("stare_at_wall") == CH.mess_costs()["default"])
w = {"tick": 1000, "characters": {
    "a": {"id": "a", "building_id": "home", "room_id": "home:living", "activity": None},
    "b": {"id": "b", "building_id": "home", "room_id": "home:living", "activity": None},
    "k": {"id": "k", "building_id": "home", "room_id": "home:kids", "activity": {"type": "sleep"}},
    "o": {"id": "o", "building_id": "office", "room_id": None, "activity": None, "off_grid": True}},
     "room_cleanliness": {"home:living": 90.0, "home:kids": 90.0, "home:bath": 90.0}}
CH.tick_room_cleanliness_decay(w)
m = CH.mess_costs()
rc = w["room_cleanliness"]
check("C: a room with two people in it loses 2 x per_person + ambient", abs(rc["home:living"] - (90 - m["ambient"] - 2 * m["per_person"])) < 1e-6, rc)
check("C: a sleeping child counts as a quarter", abs(rc["home:kids"] - (90 - m["ambient"] - m["asleep_factor"] * m["per_person"])) < 1e-6, rc)
check("C: an empty room only the ambient", abs(rc["home:bath"] - (90 - m["ambient"])) < 1e-6, rc)
check("C: nobody off the map dirties anything", "office" not in rc, rc)
lv = rc["home:living"]
CH.activity_mess(w["characters"]["a"], w, "cook_recipe")
check("C: cooking in the living room takes its cost off it", abs(rc["home:living"] - (lv - CH.mess_cost("cook_recipe"))) < 1e-6)
lv = rc["home:living"]
CH.activity_mess(w["characters"]["a"], w, "dust_and_wipe")
check("C: cleaning costs nothing", rc["home:living"] == lv)
from core import flow
job = next(j for j in flow.FLOW if j.get("name") == "cleanliness") if hasattr(flow, "FLOW") else None
check("C: the room job runs every 30 minutes", job is None or job["every"] == 30 * 60, job)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
