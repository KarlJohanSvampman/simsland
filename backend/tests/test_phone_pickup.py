"""A phone set down is picked up again: getting up nearby, going out, or reaching for it to call (live 2026-12-14:
every phone in town lay on a table and nobody had called or texted anyone).

Run:   python tests/test_phone_pickup.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.phone as PH                                  # noqa: E402
from systems.personal_items import get_phone, place_item     # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


import sim_loop                                              # noqa: E402
sim_loop._mark_dirty = lambda world, **k: None


def setup():
    w = {"tick": 1000, "props": [{"id": "t1", "template": "dining_table_a", "x": 5, "y": 5, "building_id": "h"}],
         "placed_items": {}, "characters": {}}
    c = {"id": "rac", "name": "Rachel", "x": 5, "y": 6, "building_id": "h", "posture": "sitting_seat",
         "activity": {"type": "eat_meal", "phase": "using"},
         "inventory": [{"id": "ph1", "template_id": "smartphone_budget", "object_type": "phone", "location": "pocket",
                        "states": {"battery": 80, "powered_on": True}}]}
    w["characters"]["rac"] = c
    random.seed(0)
    PH.BUSY_DROP_CHANCE = 1.0
    PH.maybe_set_phone_down(c, w)
    return w, c


w, c = setup()
check("set down on the table while eating", get_phone(c) is None and "ph1" in w["placed_items"])
check("the model is told the phone can be used (it's in the house)", PH.where_set_down(c, w)[0] is not None)
c["activity"] = None
c["posture"] = "standing"
PH.PICKUP_CHANCE = 1.0
check("getting up nearby: picked up", PH.maybe_pick_up_phone(c, w) and get_phone(c) and "ph1" not in w["placed_items"]
      and c["phone_state"]["last_known_location"] is None)

w, c = setup()
c["x"], c["y"] = 40, 40
check("getting up far away: left where it is", not PH.maybe_pick_up_phone(c, w) and get_phone(c) is None)
from systems.action_router import _require_phone             # noqa: E402
check("wanting to call: they go and get it", _require_phone(c, w) is not None and get_phone(c))

w, c = setup()
PH.TAKE_ALONG_CHANCE = 1.0
check("going out: it comes too", PH.take_phone_along(c, w) and get_phone(c))

w, c = setup()
c["building_id"] = "work"
check("in another building: not picked up from afar", not PH.pick_up_phone(c, w) and get_phone(c) is None)

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
