"""A nap is a short sleep (the user, 2026-12-14): start_activity("nap") starts a "sleep" marked nap, shorter than a
night, lying down and asleep for body.py; it sets no alarm, and waking from it takes only part of the hours awake off.

Run:   python tests/test_nap_is_sleep.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app")
sys.path.insert(0, ".")

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


import systems.activities as acts
from systems.body import on_sleep_complete
from systems.doing import describe_doing

bed = {"id": "bed1", "building_id": "h"}
acts.begin_interaction = lambda c, world, interaction: {"prop": bed, "anchor": {"name": "anchor_sleep"}}
acts.request_route_to_anchor = lambda *a, **k: None

c = {"id": "p", "name": "Pam", "x": 0, "y": 0, "body": {"fatigue": 80, "energy": 20, "sleep_debt": 30, "hours_awake": 10.0}}
w = {"tick": 1000, "characters": {"p": c}, "definitions": {}}

ok = acts.start_activity(c, w, "nap")
act = c.get("activity") or {}
check("a nap starts", ok)
check("as a sleep", act.get("type") == "sleep", act.get("type"))
check("marked as a nap", act.get("nap") is True)
check("shorter than a night: under 2 hours", 0 < act.get("duration", 0) <= 2 * 3600, act.get("duration"))
check("described as napping", describe_doing(c, w).startswith("napping"), describe_doing(c, w))

c2 = {"id": "q", "body": {"fatigue": 80, "energy": 20, "sleep_debt": 30, "hours_awake": 10.0}}
w["characters"]["q"] = c2
acts.start_activity(c2, w, "sleep")
check("a night's sleep is not marked a nap", not (c2.get("activity") or {}).get("nap"))
check("and is longer than the nap", c2["activity"]["duration"] > act["duration"])

check("lying down once in bed", acts._ACTIVITY_POSTURE.get(act["type"]) == "lying")
from systems.body import update_body_needs
import systems.body as body
b0 = dict(c["body"])
update_body_needs(c, dt=60, world=w)
check("recovers like sleep (fatigue falls)", c["body"]["fatigue"] < b0["fatigue"], (b0["fatigue"], c["body"]["fatigue"]))

c["body"]["hours_awake"] = 10.0
on_sleep_complete(c, 48, world=w, nap=True)
check("a nap takes some hours awake off, not all", 0 < c["body"]["hours_awake"] < 10.0, c["body"]["hours_awake"])
c["body"]["hours_awake"] = 10.0
on_sleep_complete(c, 480, world=w)
check("a night resets them", c["body"]["hours_awake"] == 0.0)

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
