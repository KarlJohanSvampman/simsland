"""systems/household_manager.py::move_home: a household moves into another building (live 2026-12-14: the Moores'
home had no furniture; 102 next door stood furnished and empty).

Run:   python tests/test_move_home.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.household_manager as HM                      # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


HM._ensure_household_housing_setup = lambda world, h: None   # mortgage/insurance: not under test
keys = []
HM._grant_household_keys = lambda world, c, h: keys.append((c["id"], h["home_id"]))
import systems.household_beds as HB                         # noqa: E402
HB.ensure_household_beds = lambda world, h: None

old = {"id": "house_1", "owner_household_id": "moore"}
new = {"id": "starter_house_1", "owner_household_id": None}
w = {"buildings": [old, new], "homes": {"house_1": {"id": "house_1", "household_id": "moore", "vacant": False}},
     "households": {"moore": {"id": "moore", "home_id": "house_1", "building_ids": ["house_1"], "members": ["pat", "mar"]}},
     "characters": {"pat": {"id": "pat", "home_id": "house_1"}, "mar": {"id": "mar"}}}
h = w["households"]["moore"]
check("moved", HM.move_home(w, h, new))
check("their home is the new one", h["home_id"] == "starter_house_1" and new["owner_household_id"] == "moore"
      and h["building_ids"] == ["starter_house_1"])
check("the old one is left vacant", old["owner_household_id"] is None and w["homes"]["house_1"]["vacant"]
      and w["homes"]["house_1"]["household_id"] is None)
check("everyone lives there, with a key", w["characters"]["pat"]["home_id"] == "starter_house_1"
      and w["characters"]["mar"]["home_id"] == "starter_house_1" and {k[0] for k in keys} == {"pat", "mar"})
check("moving into where they already live does nothing", not HM.move_home(w, h, new))

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
