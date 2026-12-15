"""Phones last a day and charge at home (live 2026-12-15: every phone at 0 %, no call ever answered).
Run: python tests/test_phone_battery.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.power as P


def person(batt, building="h1", activity=None):
    return {"id": "p", "home_id": "h1", "building_id": building, "activity": activity,
            "inventory": [{"id": "ph", "object_type": "phone", "template_id": "smartphone_budget", "location": "pocket",
                           "states": {"battery": batt, "powered_on": True},
                           "battery_drain_idle": 0.05, "battery_drain_in_use": 0.3}]}


def batt(c):
    return c["inventory"][0]["states"]["battery"]


# idle for 8 hours away from home: still well usable (was flat in 33 minutes)
c = person(100, building="work")
P._apply_regime(c, P.battery_regime(c), 8 * 3600)
assert 70 < batt(c) < 80, batt(c)

# asleep at home: it charges, full within a night, and the plug comes out when full
c = person(5, activity={"type": "sleep"})
r = P.battery_regime(c)
assert r[0] == "charge", r
P._apply_regime(c, r, 3 * 3600)
assert batt(c) == 100 and not c["_battery"].get("plugged"), batt(c)

# awake at home and low: on the charger, and it stays there until full
c = person(20)
assert P.battery_regime(c)[0] == "charge"
P._apply_regime(c, P.battery_regime(c), 30 * 60)
assert P.battery_regime(c)[0] == "charge" and batt(c) > 30
# ... unless they pick it up to use it
c["activity"] = {"type": "phone_call", "interaction": "phone_call"}
assert P.battery_regime(c) == ["use", "phone"]

# awake at home with plenty left: in their pocket; away from home: never charges
assert P.battery_regime(person(60))[0] == "use"
assert P.battery_regime(person(3, building="shop", activity={"type": "sleep"}))[0] == "use"
print("all passed")
