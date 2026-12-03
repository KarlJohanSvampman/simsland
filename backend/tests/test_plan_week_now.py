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

# a parent: an evening practice over their 20-21 "check_on_kids" -- free when another grown-up at home can do it
from systems import dated_plans as DP
w2 = make_world()
w2["calendar"] = dict(w["calendar"])
ensure_world_defaults(w2)
ids2 = list(w2["characters"])
mom, dad = w2["characters"][ids2[0]], w2["characters"][ids2[1]]
for x, age in ((mom, 38), (dad, 40)):
    x["age"] = age
    x["household_id"] = "hh1"
w2["households"] = {"hh1": {"members": [mom["id"], dad["id"]]}}
date = DP.today_key(w2)
day = DP.weekday_of(date)
mom["schedule"] = {"week": {day: [{"start": "18:00", "end": "19:00", "activity": "eat"},
                                  {"start": "20:00", "end": "21:00", "activity": "check_on_kids"}]}}
check("with another grown-up at home, check_on_kids doesn't block an evening practice",
      DP.is_free(mom, w2, date, 19 * 60, 21 * 60))
p = DP.add(mom, w2, {"date": date, "start": "19:00", "end": "21:00", "activity": "leisure_activity", "label": "Practice"})
blocks = [b["activity"] for b in mom["schedule"]["week"][day]]
check("... and that night it's off her schedule (the other parent does it)", "check_on_kids" not in blocks
      and "leisure_activity" in blocks, blocks)
# both parents can't count on each other the same evening: the first one out takes the cover
dad["schedule"] = {"week": {day: [{"start": "20:00", "end": "21:00", "activity": "check_on_kids"}]}}
check("... and once she's out over the kids' slot, he isn't free then that evening", not DP.is_free(dad, w2, date, 19 * 60, 21 * 60))
check("... though he still is outside that slot", DP.is_free(dad, w2, date, 17 * 60, 19 * 60 + 30))
other_date = next((d for d in DP.week_dates(w2).values() if d != date), None)
if other_date:
    dad["schedule"]["week"][DP.weekday_of(other_date)] = [{"start": "20:00", "end": "21:00", "activity": "check_on_kids"}]
    check("... another evening he can go out again (she's home that night)", DP.is_free(dad, w2, other_date, 19 * 60, 21 * 60))
w2["households"] = {"hh1": {"members": [mom["id"]]}}
mom["schedule"] = {"week": {day: [{"start": "20:00", "end": "21:00", "activity": "check_on_kids"}]}}
check("a single parent: still busy then", not DP.is_free(mom, w2, date, 19 * 60, 21 * 60))

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
