"""Beds and chairs marked taken by someone who isn't using them are freed; an interrupted sleep is tried again soon,
not blocked for half an hour (live 2026-12-14: the Carters up past midnight at the dining table).

Run:   python tests/test_stale_occupancy.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems.occupancy import clear_stale_occupancy         # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


beds = [{"id": f"b{n}", "template": "bed_single", "building_id": "h3", "anchors": [{"name": "anchor_sleep"}]}
        for n in range(4)]
beds[0]["occupied_by"] = "rac"                   # at her own house
beds[1]["occupied_by"] = "npc_colleague_1"       # not in the sim
beds[2]["occupied_by"] = "chris"                 # at the table, not in bed
beds[3]["occupied_by"] = "ant"                   # asleep in it
desk = {"id": "d1", "template": "desk", "building_id": "office", "occupied_by": "npc_colleague_2"}
w = {"props": beds + [desk], "households": {"h": {"home_id": "h3"}},
     "characters": {"rac": {"id": "rac", "building_id": "h2"},
                    "chris": {"id": "chris", "building_id": "h3", "activity": {"type": "eat_meal", "target_id": "t1"}},
                    "ant": {"id": "ant", "building_id": "h3", "activity": {"type": "sleep", "target_id": "b3"}}}}
n = clear_stale_occupancy(w)
check("someone at another house: freed", beds[0]["occupied_by"] is None)
check("a work NPC in a family's bed: freed", beds[1]["occupied_by"] is None)
check("someone at the table, not in bed: freed", beds[2]["occupied_by"] is None)
check("someone asleep in it: kept", beds[3]["occupied_by"] == "ant")
check("a work NPC at a work desk: kept", desk["occupied_by"] == "npc_colleague_2")

import brain.actionplans.runner as RN                       # noqa: E402
c = {"id": "reb"}
att = {"status": "running", "trace": [{"what": "fallback", "why": "sleep was interrupted: went home"}], "tried": []}
RN.store.get = lambda *a, **k: None
RN._data = lambda world: {}
RN._finish(c, {"tick": 1000}, "restore_energy", att, "blocked", "no plan left")
check("an interrupted sleep: tried again in minutes", c["_plan_cooldown"]["restore_energy"] == 1000 + RN.INTERRUPTED_COOLDOWN_SECONDS)
c2 = {"id": "x"}
RN._finish(c2, {"tick": 1000}, "restore_energy", {"status": "running", "trace": [], "tried": []}, "blocked", "no bed")
check("really impossible: the usual block", c2["_plan_cooldown"]["restore_energy"] == 1000 + RN.BLOCKED_COOLDOWN_SECONDS)

c3 = {"id": "y"}
RN._finish(c3, {"tick": 1000}, "reduce_pressure_bladder", {"status": "running", "trace": [], "tried": [], "drive_level": 90},
           "blocked", "the toilet was taken")
check("an urgent need that found no way: again in a few minutes", c3["_plan_cooldown"]["reduce_pressure_bladder"]
      == 1000 + RN.URGENT_COOLDOWN_SECONDS)

from systems.occupancy import release_anchor               # noqa: E402
sofa = {"id": "s1", "occupied_by": "pat"}
chair = {"id": "ch", "occupied_by": "pat"}
w3 = {"props": [sofa, chair]}
pat = {"id": "pat", "seat_prop_id": "ch"}
release_anchor(pat, w3)
check("an activity ending frees every prop marked in their name", sofa["occupied_by"] is None)
check("... but the chair they're still sitting on stays theirs", chair["occupied_by"] == "pat")

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
