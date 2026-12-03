"""
systems/leisure.py::replan_week_now (POST /admin/plan_week): everyone old enough gets at least one leisure activity,
a fresh week schedule, and this week's sessions planned -- without bills or counts.

Run:   python tests/test_plan_week_now.py
"""
import os, random, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
from systems import leisure as L

w = make_world()
w["tick"] = 500000
w["calendar"] = {"year": 2026, "month": 12, "day": 1, "hour": 8, "minute": 0, "second": 0, "minute_of_day": 480,
                 "weekday": "Tuesday", "timestamp": 1796000000.0}
ensure_world_defaults(w)
chars = w["characters"]
ages = {}
for n, (cid, c) in enumerate(chars.items()):
    c.setdefault("memories", [])
    c["age"] = (3, 9, 15, 41, 70)[n % 5]                  # a toddler, a child, a teen, a grown-up, a senior
    c["_leisure_assigned"] = True                         # already through assign() once, and drew nothing
    c["leisure_activities"] = []
    ages[cid] = c.get("age")
toddler = next(iter(chars.values()))
toddler_age = toddler.get("age")
money0 = {cid: c.get("money") for cid, c in chars.items()}

out = L.replan_week_now(w, at_least=1, rnd=random.Random(4))
olds = [cid for cid, c in chars.items() if (c.get("age") or 0) >= 5 and not c.get("is_workplace_npc")]
check("the toddler gets nothing", not chars[next(iter(chars))].get("leisure_activities"))
check("everyone old enough has at least one activity", olds and all(chars[cid].get("leisure_activities") for cid in olds),
      {cid: out[cid]["activities"] for cid in olds})
check("... reported as added", all(out[cid]["added"] for cid in olds))
check("everyone has a fresh schedule", all(chars[cid].get("schedule") for cid in olds))
planned = {cid: out[cid]["sessions"] for cid in olds}
check("this week's sessions are planned for most of them", sum(1 for v in planned.values() if v) >= max(1, len(olds) // 2), planned)
check("the plans are in the schedule's days", all(
    any(b.get("source") == "leisure" for day in (chars[cid]["schedule"].get("week") or {}).values() for b in day or [])
    for cid, v in planned.items() if v))
check("no money moved (no bills)", {cid: c.get("money") for cid, c in chars.items()} == money0)
again = L.replan_week_now(w, at_least=1, rnd=random.Random(5))
check("run again: nobody gets a second activity they didn't need", all(len(chars[cid]["leisure_activities"]) ==
                                                                     len(out[cid]["activities"]) for cid in olds))
check("... and the week isn't doubled", all(len(again[cid]["sessions"]) <= len(out[cid]["sessions"]) + 1 for cid in olds),
      {cid: (len(out[cid]["sessions"]), len(again[cid]["sessions"])) for cid in olds})
two = L.replan_week_now(w, at_least=2, rnd=random.Random(6))
check("at_least=2 tops them up to two (when two suit them)", all(len(chars[cid]["leisure_activities"]) >= 2 for cid in olds
                                                              if len([t for t, v in L.R.leisure_templates().items() if L.eligible(chars[cid], v)]) >= 2))

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
