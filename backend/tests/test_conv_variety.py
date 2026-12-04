"""
2026-12-04, live: 50 of 220 conversations ended "cpl_no_answer" (many mid-script, the two-liners among them); the same
canned answers again and again ("Mm? Go on, I'm a bit busy." nine times between two people); the same subjects between
the same pair; 32 of 40 tense conversations about chores.

A. CPL doesn't end a scripted conversation (it never sees its lines, so it thought the opener went unanswered).
B. The first answer comes from a broad set, never one of the last six that person said; a busy one says what they're
   busy with.
C. The brief has the grudges, the open issue and the agreements only when the conversation is about them; otherwise a
   heavy grudge only colours the mood. What the pair talked about lately (their archived conversations) is listed as
   not to go over again.

Run:   python tests/test_conv_variety.py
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

def fresh():
    w = make_world()
    w["tick"] = 500000
    w["calendar"] = {"year": 2026, "month": 12, "day": 4, "hour": 18, "minute": 0, "second": 0, "minute_of_day": 1080,
                     "weekday": "Friday", "timestamp": 1796000000.0}
    ensure_world_defaults(w)
    k, r = w["characters"]["kathleen"], w["characters"]["robert"]
    for c, age in ((k, 38), (r, 40)):
        c.update(age=age, memories=[], grievances=[], agreements=[], social_intentions=[])
    k["relationships"] = {"robert": {"friendship": 60, "trust": 60, "kinship": "spouse"}}
    r["relationships"] = {"kathleen": {"friendship": 60, "trust": 60, "kinship": "spouse"}}
    return w, k, r

# A
from cpl import shadow
w, k, r = fresh()
w["cpl_mode"] = "on"
legacy = {"id": "conv_s", "active": True, "scripted": True, "participants": ["kathleen", "robert"], "history": []}
w["conversations"] = {"conv_s": legacy}
shadow.deciding = lambda world: True
ended = []
import systems.conversation_floor as CF
_end = CF._end
CF._end = lambda world, conv, reason: ended.append(reason)
shadow.on_cpl_end(w, {"legacy_id": "conv_s", "reason": "no_answer"}, {"type": "timer"})
check("A: CPL's 'no answer' doesn't end a scripted conversation", not ended and legacy["active"], ended)
legacy["scripted"] = False
shadow.on_cpl_end(w, {"legacy_id": "conv_s", "reason": "no_answer"}, {"type": "timer"})
check("A: ... a turn-by-turn one it still does", ended == ["cpl_no_answer"], ended)
CF._end = _end

# B
from systems import talk_scripts as T
w, k, r = fresh()
r["activity"] = {"type": "cook_recipe"}
lines = [T.ack_line(w, k, r, "in_person", engagement="engage_briefly") for _ in range(12)]
check("B: no answer repeats within six", all(lines[i].lower() not in [x.lower() for x in lines[max(0, i - 6):i]]
                                             for i in range(len(lines))), lines)
check("B: a busy answer can say what they're busy with", any("cooking" in x for x in lines), lines)
check("B: plenty of different ones", len(set(lines)) >= 7, set(lines))

# C
from llm import talk_script as TS
w, k, r = fresh()
k["grievances"] = [{"caused_by": "robert", "event_type": "contract_violated", "weight": 25, "details": {"commitment": "do the laundry"}}]
k["agreements"] = [{"kind": "task", "mine": False, "responsible": "robert", "with": ["robert"], "obligation": "do the laundry every week", "status": "missed"}]
w["conversation_archive"] = {"c1": {"participants": ["kathleen", "robert"], "ended_tick": 499000, "tags": {"subject": "Laundry arrangement"}},
                             "c2": {"participants": ["kathleen", "robert"], "ended_tick": 499500, "tags": {"subject": "Weekend plans"}},
                             "c3": {"participants": ["kathleen", "susan"], "ended_tick": 499600, "tags": {"subject": "Gardening"}}}
calm = {"a_plan": {"intention": "share_excitement"}, "b_plan": {"intention": "catch_up"}, "topic": {"id": "leisure.hobbies"}}
h = " | ".join(TS._history(k, r, w, calm))
check("C: a happy chat isn't shown the laundry grudge or the agreements", "laundry" not in h.lower().split("already talked")[0]
      and "agreed" not in h, h)
check("C: ... the heavy grudge only colours the mood", "a bit sore" in h, h)
check("C: ... and their last subjects are not to go over again (theirs, newest first, not someone else's)",
      "Already talked about lately" in h and h.index("Weekend plans") < h.index("Laundry arrangement") and "Gardening" not in h, h)
tense = {"a_plan": {"intention": "resolve_tension"}, "b_plan": {"intention": "catch_up"}, "topic": {"id": "people.between_us"}}
h2 = " | ".join(TS._history(k, r, w, tense))
check("C: sorting out what's wrong: the grudge and the agreements are there", "holds a grudge" in h2 and "agreed" in h2, h2)
req = TS.build_request(w, k, r, "in_person", opener="Hi.", ack="Hey.")
check("C: build_request works with it", "between" in req and req.get("a_plan") is not None)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
