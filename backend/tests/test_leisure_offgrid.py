"""
Off-grid roster, leisure activities, evening homework / work from home (the user, 2026-12-01).

A. The roster: every trip has a kind (a leisure activity is told apart from an errand), a distance, and travel time.
B. One-off dated plans in the week schedule: free slots, only on their own date, kept when the week is regenerated.
C. Back from school / work: maybe 1-2 h of homework / work from home tonight, in a free evening slot, once a day.
D. Leisure: memberships, the week's sessions inside the activity's days and hours, a group's sessions shared, a public
   event that the household is told about (and plans to watch), a child who needs a ride asking for one and being
   driven -- or missing it with nobody to drive them.
E. Off-grid: an errand takes its travel on top; a leisure trip's summary is kind "leisure" with the travel at either end.

Run inside the backend container:   python tests/test_leisure_offgrid.py
"""
import os, sys, random
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from systems import offgrid_roster as R
from systems import dated_plans as DP

# A
check("A: the gym is an errand, the band a leisure activity", R.kind_of("gym") == "errand" and R.kind_of("leisure:band") == "leisure"
      and R.kind_of("watch:band") == "watching" and R.kind_of("work") == "work")
check("A: walking a short way, driving further", R.travel_minutes(1.0) == 12 and R.travel_minutes(8) == 17, (R.travel_minutes(1.0), R.travel_minutes(8)))
lt = R.leisure_templates()
check("A: lessons, teams and groups in the roster", {"language_lessons", "soccer_team", "theater_group", "band"} <= set(lt))
check("A: public spectacles say so", lt["band"]["public_event"]["label"] == "Gig" and "public_event" not in lt["piano_lessons"])

# a small household: Kathleen and Robert, and their son Leo (10)
from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
from systems.scheduling import generate_week_schedule
def world_at(hour=10, minute=0, day=30, month=11, weekday="Monday"):
    w = make_world()
    w["tick"] = 100000
    w["calendar"] = {"year": 2026, "month": month, "day": day, "hour": hour, "minute": minute, "second": 0,
                     "minute_of_day": hour * 60 + minute, "weekday": weekday, "timestamp": 1796000000.0}
    ensure_world_defaults(w)
    k, r = w["characters"]["kathleen"], w["characters"]["robert"]
    k.update(age=38, sex="female", traits=["supportive"]); r.update(age=40, sex="male", traits=[])
    leo = dict(k, id="leo", name="Leo Okafor", first_name="Leo", age=10, age_group="child", traits=[], hobbies=["football_soccer"],
               current_school=None)
    w["characters"]["leo"] = leo
    w["households"]["oka"]["members"].append("leo")
    for c in w["characters"].values():
        c.setdefault("age", 40)
        c["schedule"] = generate_week_schedule(c, w)
    return w

# B
w = world_at()
k = w["characters"]["kathleen"]
dates = DP.week_dates(w)
check("B: this week's dates", dates["monday"] == "2026-11-30" and dates["sunday"] == "2026-12-06", dates)
slot = DP.free_slot(k, w, "2026-11-30", 17 * 60, 22 * 60, 90)
check("B: a free evening slot", slot is not None and 17 * 60 <= slot <= 20 * 60 + 30, slot)
p = DP.add(k, w, {"date": "2026-11-30", "start": DP.hhmm(slot), "end": DP.hhmm(slot + 90), "activity": "homework", "label": "Homework"})
today = [b["activity"] for b in DP.todays_blocks(k, w)]
check("B: in today's blocks", "homework" in today, today)
w["calendar"].update(day=7, month=12)                       # next Monday: same weekday, other date
check("B: not on another date", "homework" not in [b["activity"] for b in DP.todays_blocks(k, w)])
w["calendar"].update(day=30, month=11)
k["schedule"] = generate_week_schedule(k, w)
check("B: kept when the week is regenerated", any(b.get("plan_id") == p["id"] for b in k["schedule"]["week"]["monday"]))

# C
from systems import evening_tasks as ET
class Always:                                               # every roll succeeds, the first choice taken
    def random(self): return 0.0
    def choice(self, seq): return list(seq)[-1]
w = world_at(hour=15, minute=30)
leo = w["characters"]["leo"]
plan = ET.maybe_plan(leo, w, "school", rnd=Always())
check("C: back from school with homework tonight", plan and plan["activity"] == "homework" and plan["start"] >= "17:00"
      and 60 <= DP.minutes_of(plan["end"]) - DP.minutes_of(plan["start"]) <= 120 and plan["end"] <= "20:30", plan)
check("C: only once a day", ET.maybe_plan(leo, w, "school", rnd=Always()) is None)
k = w["characters"]["kathleen"]
wfh = ET.maybe_plan(k, w, "work", rnd=Always())
check("C: back from work with some to do at home", wfh and wfh["activity"] == "work_from_home", wfh)
from systems.strategy import resolve_strategy
check("C: the intentions are activities", resolve_strategy(leo, w, {"type": "homework"}) == "do_homework"
      and resolve_strategy(k, w, {"type": "work_from_home"}) in ("work_from_home", "work_video_call", "work_phone_call"))
from systems.activities import start_activity
r = w["characters"]["robert"]
from systems.personal_items import make_item as _mk, add_item as _add
_add(r, _mk("school_books", world=w))
check("C: homework can actually start (a desk falls back to the computer or a chair)", start_activity(r, w, "do_homework"),
      r.get("activity"))

# D -- a band with a gig for sure this week, and Leo's soccer team with a match
import copy
w = world_at()
templates = copy.deepcopy(R.leisure_templates())
templates["soccer_team"]["public_event"]["chance_per_week"] = 1.0
templates["soccer_team"]["distance_km"] = [5, 5]
orig = R.leisure_templates
R.leisure_templates = lambda: templates
from systems import leisure as LS
rnd = random.Random(4)
leo = w["characters"]["leo"]
k, r = w["characters"]["kathleen"], w["characters"]["robert"]
m = LS.join(leo, w, "soccer_team", rnd=rnd)
leo["_leisure_assigned"] = True; k["_leisure_assigned"] = True; r["_leisure_assigned"] = True
check("D: on a team (a group, with a name and a venue)", m and m["format"] == "team" and m["group_name"].endswith("U13")
      and m["distance_km"] == 5.0, m)
made = LS.plan_week(w, rnd=rnd)
sessions = [p for p in leo.get("dated_plans") or [] if p["activity"] == "leisure_activity"]
check("D: practice and a match this week", sessions and any(p["leisure"]["kind"] == "event" for p in sessions), sessions)
ok_days = all(DP.weekday_of(p["date"]) in templates["soccer_team"]["days"] + templates["soccer_team"]["public_event"]["days"] for p in sessions)
check("D: on the activity's days", ok_days, [(p["date"], DP.weekday_of(p["date"])) for p in sessions])
prac = next(p for p in sessions if p["leisure"]["kind"] == "session")
t = R.travel_minutes(5)
check("D: travel either side of the session", DP.minutes_of(prac["end"]) - DP.minutes_of(prac["start"])
      == prac["leisure"]["session_minutes"] + 2 * t, prac)
ev = next(iter(w["leisure_events"].values()))
check("D: the household is told, and someone plans to watch", set(ev["audience"]) & {"kathleen", "robert"}
      and set(ev["audience"]) | set(ev["declined"]) >= {"kathleen", "robert"}, ev)
watcher = w["characters"][ev["audience"][0]]
check("D: ... it's in their plans", any(p["activity"] == "attend_event" and p["leisure"]["event_id"] == ev["id"]
                                        for p in watcher.get("dated_plans") or []))
check("D: Leo (10) needs a ride 5 km away, and asks for one", prac["leisure"]["needs_ride"]
      and any(p["activity"] == "ask_for_ride" for p in leo["dated_plans"]))
# two kids on the same team share its sessions
w2 = world_at()
R.leisure_templates = lambda: templates
a, b = w2["characters"]["leo"], dict(w2["characters"]["leo"], id="mia", name="Mia Okafor", dated_plans=[])
w2["characters"]["mia"] = b
ma, mb = LS.join(a, w2, "soccer_team", rnd=rnd), LS.join(b, w2, "soccer_team", rnd=rnd)
check("D: same team for kids the same age", ma["group_id"] == mb["group_id"])

# departure: driven by a parent at home, or missed with nobody to drive
w["calendar"].update(day=int(prac["date"][-2:]), weekday=DP.weekday_of(prac["date"]).capitalize(),
                     hour=DP.minutes_of(prac["start"]) // 60, minute=DP.minutes_of(prac["start"]) % 60)
w["calendar"]["minute_of_day"] = w["calendar"]["hour"] * 60 + w["calendar"]["minute"]
if prac["date"][5:7] == "12":
    w["calendar"]["month"] = 12
for c in (leo, k, r):
    c["building_id"] = "starter_house_2"; c["activity"] = None
    c.pop("off_grid", None)
blk = LS.due_block(leo, w)
check("D: time to go", blk is not None and blk.get("plan_id") == prac["id"], blk)
for c in (k, r):
    c["off_grid"] = True                                    # both parents out
leo2 = copy.deepcopy(leo)
check("D: nobody to drive him -- he misses it", LS.depart(leo2, w, blk) is False and not leo2.get("off_grid"))
for c in (k, r):
    c.pop("off_grid", None)
LS._licensed = lambda a: True                               # (nobody in the test houses carries a licence)
check("D: a parent drives him", LS.depart(leo, w, blk) and leo.get("off_grid")
      and (k.get("off_grid_reason") == "giving_ride" or r.get("off_grid_reason") == "giving_ride"),
      (leo.get("off_grid_reason"), k.get("off_grid_reason"), r.get("off_grid_reason")))

# E. back again: a leisure summary
from systems import offgrid as OG
span = (DP.minutes_of(prac["end"]) - DP.minutes_of(prac["start"])) * 60
w["tick"] += span
leo["return_tick"] = w["tick"]
OG.process_return(leo, w)
s = (leo.get("offgrid_summaries") or [None])[-1]
check("E: a leisure summary", s and s["kind"] == "leisure" and s["distance_km"] == 5.0, s and {k2: s[k2] for k2 in ("kind", "label", "distance_km")})
check("E: getting there and heading back at either end", s and list(s["key_events"])[0] == "Getting there"
      and list(s["key_events"])[-1] == "Heading back", s and list(s["key_events"]))
check("E: attended", m["sessions_attended"] == 1)
R.leisure_templates = orig

w = world_at(hour=11)
susan = w["characters"]["susan"]
susan["place_distances"] = {"gym": 4.0}
OG.send_offgrid(susan, w, "gym", 60)
check("E: the gym takes its travel on top", susan.get("off_grid") and (susan["return_tick"] - w["tick"]) // 60
      in (60 + 2 * R.travel_minutes(4.0), 60 + 2 * R.travel_minutes(4.0) + 1) or susan.get("travel_state"),
      (susan.get("return_tick"), w["tick"], susan.get("travel_state")))

# F. what homework and work from home take: school books, a desk computer or a chair at a table, a laptop for the
#    table; now and then a work call, somewhere private
from systems.schema_defaults import ensure_character_defaults
from systems import evening_tasks as ET
from systems.activities import start_activity
w = world_at(hour=18)
leo, k, r = w["characters"]["leo"], w["characters"]["kathleen"], w["characters"]["robert"]
leo["current_school"] = "elm_primary"
ensure_character_defaults(leo, w)
check("F: a schoolchild has school books", ET.has_school_books(leo), [i.get("template_id") for i in leo.get("inventory") or []])
books = [i for i in leo["inventory"] if i.get("template_id") == "school_books"]
leo["inventory"] = [i for i in leo["inventory"] if i not in books]
check("F: no homework without them", not start_activity(leo, w, "do_homework"))
leo["inventory"] += books
check("F: with them, homework starts", start_activity(leo, w, "do_homework"), leo.get("activity"))
from systems.props import get_prop_by_id
def spot_of(c):
    occ = c.get("occupying") or {}
    pid = occ.get("prop_id") if isinstance(occ, dict) else None
    act = c.get("activity") or {}
    pid = pid or act.get("prop_id") or act.get("target_prop_id") or (act.get("state") or {}).get("prop_id")
    if not pid:
        for p in w["props"]:
            if any(a.get("occupied_by") == c["id"] for a in p.get("anchors") or []):
                return p
    return get_prop_by_id(w, pid) if pid else None
p1 = spot_of(leo)
check("F: ... at the desk computer", p1 and "computer" in p1["template"], p1 and p1["template"])
check("F: work from home with the computer taken and no laptop: can't", not start_activity(k, w, "work_from_home"))
from systems.personal_items import make_item, add_item
add_item(k, make_item("laptop_basic", world=w))
ok = start_activity(k, w, "work_from_home")
p2 = spot_of(k)
check("F: ... with her laptop: a chair at a table", ok and p2 and "chair" in p2["template"] and "arm" not in p2["template"],
      p2 and p2["template"])
class Yes:
    def random(self): return 0.0
    def choice(self, seq): return list(seq)[0]
    def randint(self, a, b): return a
k2 = w["characters"]["robert"]
k2["activity"] = None
add_item(k2, make_item("laptop_basic", world=w))
act = ET.choose_wfh_activity(k2, w, rnd=Yes())
check("F: now and then a meeting first", act in ("work_video_call", "work_phone_call"), act)
check("F: ... only once that evening", ET.choose_wfh_activity(k2, w, rnd=Yes()) == "work_from_home")
from systems.privacy import prop_room, others_in_room
mp = get_prop_by_id(w, k2["_meeting"]["prop_id"])
room = prop_room(w, mp)
check("F: somewhere nobody else is", not [o for o in others_in_room(w, k2, room) if o["id"] != k2["id"]], room)
check("F: the call starts there", start_activity(k2, w, act) and spot_of(k2) is mp, (k2.get("activity"), spot_of(k2) and spot_of(k2)["id"], mp["id"]))

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
