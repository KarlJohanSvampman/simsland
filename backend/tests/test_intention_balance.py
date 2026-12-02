"""
systems/conversation_motivation.py, 2026-12-02: tension doesn't crowd everything else out, and the top intention
doesn't decide every conversation.

  - a small grievance (a mess left behind) raises nothing; an insult a little; a betrayal a lot (grievance weights
    run 0-30+, systems/grievances.py)
  - grievances against four people: tension toward the two worst only, so other wishes keep their slots
  - talked through, the tension doesn't come straight back at the next refresh
  - with someone they have both a grievance and news for, they don't always open with the grievance -- but mostly
  - the draw is stable within one conversation
  - the five keep their 1-5 ranks

Run:   python tests/test_intention_balance.py
"""
import os, sys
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
from systems import conversation_motivation as MO

def fresh():
    w = make_world()
    w["tick"] = 500000
    ensure_world_defaults(w)
    for n in range(4):                                   # a few more people to have grievances against
        w["characters"][f"extra{n}"] = {"id": f"extra{n}", "name": f"Extra Person{n}", "age": 40, "x": 1, "y": 1}
    ids = list(w["characters"])
    for c in w["characters"].values():
        c.update(memories=[], social_intentions=[], grievances=[], stress=10, emotion="calm")
        c.pop("_wants_to_vent", None)
        c.pop("wants_to_repair", None)
    return w, ids

def tension(c):
    return [(i["intention"], i["target_id"], i["strength"]) for i in c["social_intentions"] if i["intention"] in MO.TENSION]

w, ids = fresh()
k = w["characters"][ids[0]]
others = ids[1:]
k["grievances"] = [{"caused_by": others[0], "weight": 3.0}]                 # left a mess
MO.refresh(k, w)
check("a mess left behind raises no tension", not tension(k), tension(k))
k["grievances"] = [{"caused_by": others[0], "weight": 8.0}]                 # insulted
MO.refresh(k, w)
low = tension(k)
k["social_intentions"] = []
k["grievances"] = [{"caused_by": others[0], "weight": 15.0}, {"caused_by": others[0], "weight": 15.0}]   # betrayed, twice
MO.refresh(k, w)
high = tension(k)
check("an insult a little, a betrayal a lot", low and high and 0.2 < low[0][2] < 0.35 and high[0][2] >= 0.6, (low, high))

check("there are four others to test with", len(others) >= 4, len(others))
if len(others) >= 4:
    k["social_intentions"] = []
    k["grievances"] = [{"caused_by": o, "weight": wt} for o, wt in zip(others[:4], (20, 12, 9, 6))]
    MO.raise_intention(k, w, "share_excitement", others[0], 0.5, "news")
    MO.raise_intention(k, w, "catch_up", others[1], 0.3, "a while")
    MO.refresh(k, w)
    t = tension(k)
    check("grievances against four people: tension toward the two worst only", sorted(x[1] for x in t) == sorted(others[:2]), t)
    check("... so other wishes keep their slots", {"share_excitement", "catch_up"} <= {i["intention"] for i in k["social_intentions"]},
          k["social_intentions"])
    check("the five keep their 1-5 ranks", sorted(i["priority"] for i in k["social_intentions"]) == list(range(1, len(k["social_intentions"]) + 1)))

w, ids = fresh()
k = w["characters"][ids[0]]
o = w["characters"][ids[1]]
k["grievances"] = [{"caused_by": o["id"], "weight": 25.0}]
MO.refresh(k, w)
s0 = tension(k)[0][2]
MO.acted_on(k, w, "resolve_tension", o["id"])
w["tick"] += 700
MO.refresh(k, w)
s1 = tension(k)[0][2] if tension(k) else 0
check("talked through, it doesn't come straight back", s1 < s0 * 0.5, (s0, s1))
w["tick"] += MO.SPENT_COOLDOWN_S
MO.refresh(k, w)
check("... but if the grievance is still there, it returns later", tension(k) and tension(k)[0][2] > s0 * 0.8, tension(k))

w, ids = fresh()
k = w["characters"][ids[0]]
o = w["characters"][ids[1]]
MO.raise_intention(k, w, "resolve_tension", o["id"], 0.6, "the mess")
MO.raise_intention(k, w, "share_excitement", o["id"], 0.3, "news")
picks = []
for n in range(200):
    w["tick"] += 600
    MO.decay(k, w)
    for i in k["social_intentions"]:
        i["strength"] = {"resolve_tension": 0.6, "share_excitement": 0.3}[i["intention"]]
    picks.append(MO.for_partner(k, o, w)["intention"])
share = picks.count("share_excitement") / len(picks)
check("with grievance and news for the same person: mostly the grievance, sometimes the news", 0.15 < share < 0.5, share)
same = {MO.for_partner(k, o, w)["intention"] for _ in range(5)}
check("the draw is stable within one conversation", len(same) == 1, same)

# an old world: tension at 0.8 toward three people, grievances that don't justify it
w, ids = fresh()
k = w["characters"][ids[0]]
for o in ids[1:4]:
    k["social_intentions"].append({"intention": "resolve_tension", "target_id": o, "strength": 0.8, "reason": "old",
                                   "renewed_tick": w["tick"], "_decayed_tick": w["tick"]})
k["grievances"] = [{"caused_by": ids[1], "weight": 9.0}, {"caused_by": ids[2], "weight": 2.0}]
MO.refresh(k, w)
t = {x[1]: x[2] for x in tension(k)}
check("an old world's 0.8 tension comes down to what the grievances justify", t.get(ids[1], 0) < 0.35
      and ids[2] not in t and ids[3] not in t, t)

# wanting to repair things: 0.45 at most, unless the grievances justify more -- old 0.8 values come down too
w, ids = fresh()
k = w["characters"][ids[0]]
k["wants_to_repair"] = {ids[1]: {"recalled": "the fight"}}
k["social_intentions"] = [{"intention": "resolve_tension", "target_id": ids[1], "strength": 0.8, "reason": "old",
                           "renewed_tick": w["tick"], "_decayed_tick": w["tick"]}]
MO.refresh(k, w)
t = tension(k)
check("wanting to repair: it stays, at the repair strength, not the old 0.8", t and abs(t[0][2] - MO.REPAIR_STRENGTH) < 0.01, t)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
