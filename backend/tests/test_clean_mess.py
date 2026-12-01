"""
Cleaning that sticks (live 2026-12-01: cleaning was what everybody did and argued about the most).

A. The chore cleans the room that was dirty, not wherever the cleaner stands (rooms sat at 0 for days while the kitchen
   they kept dusting was at 99).
B. A finished clean leaves the room at least CLEANED_AT_LEAST, and it isn't "dirty" again for CLEAN_GRACE_TICKS.
C. Thresholds the right way round: the lazy tolerate more mess, the organized less.
D. Agreements: "tomorrow" / "the next day" is a one-off, not a daily chore; the same chore agreed again in other words
   is one task, the newest; a cleaning task whose room is already clean is done for today (no violation).

Run inside the backend container:   python tests/test_clean_mess.py
"""
import os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

import systems.chores as CH
from systems.character_gen import cleanliness_threshold_for_traits
import systems.agreements as G

def world():
    return {"tick": 100000, "calendar": {"year": 2026, "month": 12, "day": 1, "hour": 9, "weekday": "Tuesday"},
            "definitions": {"expectation_templates": {}},
            "households": {"h": {"id": "h", "home_id": "house"}},
            "props": [{"id": "sofa", "template": "sofa", "building_id": "house", "room_id": "house:living_room_4"},
                      {"id": "fridge", "template": "fridge", "building_id": "house", "room_id": "house:kitchen_1"}],
            "room_cleanliness": {"house:living_room_4": 0.0, "house:kitchen_1": 99.0},
            "characters": {}}

# A
w = world()
c = {"id": "a", "building_id": "house", "room_id": "house:kitchen_1", "household_id": "h", "cleanliness_threshold": 40}
check("A: the zone set out to clean is the one cleaned", CH.zone_to_clean(w, c, "house:living_room_4") == "house:living_room_4")
check("A: no target -> the dirtiest room in the house, not where they stand", CH.zone_to_clean(w, c) == "house:living_room_4")
check("A: a target in another building is ignored", CH.zone_to_clean(w, c, "elsewhere:room") == "house:living_room_4")
w2 = world(); w2["room_cleanliness"] = {}
check("A: everything spotless -> where they stand", CH.zone_to_clean(w2, c) == "house:kitchen_1")
check("A: the dirty living room is what bothers them", CH.worst_zone_below_threshold(w, c) == "house:living_room_4")

# B
from systems.task_process import _cleaning_on_complete
_cleaning_on_complete({"id": "h"}, {"zone_key": "house:living_room_4", "template_id": "dust_and_wipe"}, w)
lvl = w["room_cleanliness"]["house:living_room_4"]
check("B: a room at 0 comes out at least CLEANED_AT_LEAST", lvl >= CH.CLEANED_AT_LEAST, lvl)
check("B: nothing below threshold now", CH.worst_zone_below_threshold(w, c) is None)
w["room_cleanliness"]["house:living_room_4"] = 10.0          # a disaster right after
check("B: just cleaned -> not dirty again yet", CH.worst_zone_below_threshold(w, c) is None)
w["tick"] += CH.CLEAN_GRACE_TICKS + 1
check("B: after the grace period it counts again", CH.worst_zone_below_threshold(w, c) == "house:living_room_4")

# C
lazy, normal, tidy = (cleanliness_threshold_for_traits(t) for t in (["lazy"], [], ["organized"]))
check("C: lazy < normal < organized", lazy < normal < tidy, (lazy, normal, tidy))

# D
for ob in ("clean the living room tomorrow", "clean the kitchen the next day", "clean the living room one day"):
    k, cad, acts = G.classify(ob)
    check(f"D: '{ob}' is a one-off kept by cleaning", (k, cad) == ("once", "once") and "dust_and_wipe" in acts, (k, cad, acts))
check("D: every day stays daily", G.classify("clean the living room every day")[:2] == ("task", "daily"))

w = world()
w["characters"] = {"d": {"id": "d", "name": "Daniel", "household_id": "h"}, "p": {"id": "p", "name": "Pam", "household_id": "h"},
                   "k": {"id": "k", "name": "Kid", "household_id": "h"}}
w["social_contracts"] = {
    "k1": {"id": "k1", "title": "Chores", "parties": ["d", "p"], "state": "active", "created_tick": 10,
           "terms": [{"id": "t1", "responsible_party": "d", "obligation": "clean the living room"}]},
    "k2": {"id": "k2", "title": "Chores again", "parties": ["d", "k"], "state": "active", "created_tick": 20,
           "terms": [{"id": "t1", "responsible_party": "d", "obligation": "handle the living room"}]},
    "k3": {"id": "k3", "title": "Kitchen", "parties": ["d", "p"], "state": "active", "created_tick": 30,
           "terms": [{"id": "t1", "responsible_party": "d", "obligation": "clean the kitchen"}]},
}
G.sync(w)
d = w["characters"]["d"]
mine = [a for a in d["agreements"] if a["mine"]]
check("D: the living room agreed twice is one task, the newest", sorted(a["contract_id"] for a in mine) == ["k2", "k3"], mine)
check("D: one expectation per chore", len([e for e in d.get("expectations", {})]) == 2, list(d.get("expectations", {})))

# living room dirty (0), kitchen clean (99) -> the kitchen task is excused, the living room one isn't
G.excuse_clean_rooms(w)
kit = next(a for a in mine if a["contract_id"] == "k3")
liv = next(a for a in mine if a["contract_id"] == "k2")
check("D: a clean kitchen -> its task done for today", kit.get("how") == "it was already clean"
      and d["expectations"][kit["expectation_id"]]["status"] == "satisfied", kit)
check("D: the dirty living room still has to be done", liv.get("how") is None, liv)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
