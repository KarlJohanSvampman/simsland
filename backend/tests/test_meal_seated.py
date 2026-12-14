"""A meal at the dining table is eaten sitting on a chair at it (live 2026-12-14: Rebecca and Christopher ate standing).

Run:   python tests/test_meal_seated.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.activities as A                              # noqa: E402
from systems.occupancy import release_anchor                # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


table = {"id": "t1", "template": "dining_table", "x": 5, "y": 5, "building_id": "h",
         "anchors": [{"name": "anchor_eat_1", "interaction": "eat", "x": 5, "y": 6}]}
chair = {"id": "ch1", "template": "dining_chair", "x": 6, "y": 6, "building_id": "h",
         "anchors": [{"name": "anchor_sit_1", "interaction": "sit", "x": 6, "y": 6}]}
w = {"tick": 1000, "props": [table, chair], "characters": {}, "definitions": {}}
c = {"id": "reb", "name": "Rebecca", "x": 5, "y": 6, "building_id": "h", "posture": "standing"}
w["characters"]["reb"] = c
import systems.seating_planner as SP                        # noqa: E402
SP._prop_tags = lambda world, p: {"chair"} if "chair" in p.get("template", "") else set()

ok = A._sit_at_table(c, w, table)
check("a free chair at the table: taken", ok and c.get("_meal_seat", {}).get("prop_id") == "ch1"
      and chair["anchors"][0].get("occupied_by") == "reb")
check("... and she's at the chair", (c["x"], c["y"]) == (6, 6), (c["x"], c["y"]))
d = {"id": "dan", "x": 5, "y": 6, "building_id": "h"}
check("the next one finds no free chair (only one)", not A._sit_at_table(d, w, table))
release_anchor(c, w)
check("the meal over: the chair is free again", not chair["anchors"][0].get("occupied_by") and "_meal_seat" not in c)

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
