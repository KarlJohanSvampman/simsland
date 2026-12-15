"""Nobody just stands (or sits) there: with nothing to do for a while they check their phone, watch TV or scroll; a
body need cuts that short; getting up frees the seat; a need whose plans found no way is tried again in two minutes
(the user, 2026-12-15).

Run:   python tests/test_pass_time.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.idle_filler as IF                            # noqa: E402
import systems.stance as ST                                 # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


import systems.action_router as AR                          # noqa: E402
import systems.activities as A                              # noqa: E402
did = []
AR._route_phone_check = lambda c, world, a: (did.append("phone_check"), c.update(activity={"type": "phone_check", "duration": 300}))
AR._route_computer = lambda c, world, a, kind: (did.append(kind), c.update(activity={"type": kind, "duration": 3600}))
A.start_activity = lambda c, world, kind: (did.append(kind), c.update(activity={"type": kind, "duration": 45 * 60}))[-1] is None


def person(**k):
    c = {"id": "reb", "name": "Rebecca", "age": 34, "building_id": "h3", "posture": "sitting_seat", "x": 1, "y": 1,
         "inventory": [{"id": "p", "object_type": "phone", "states": {"battery": 80, "powered_on": True}}]}
    c.update(k)
    return c


w = {"tick": 1000, "props": [{"id": "tv1", "template": "tv_large", "building_id": "h3"}], "characters": {}, "conversations": {}}
c = person(phone_alerts=[{"kind": "text"}])
w["characters"]["reb"] = c
check("sitting idle: not yet", ST.pass_time(c, w) is None)
w["tick"] += ST.PASS_TIME_AFTER_S + 1
check("a while later, with a text waiting: they check their phone", ST.pass_time(c, w) == "phone_check"
      and c["activity"].get("filler"))
c2 = person(id="ant")
w["characters"]["ant"] = c2
w["tick"] += 1
ST.pass_time(c2, w)
w["tick"] += ST.PASS_TIME_AFTER_S + 1
got = ST.pass_time(c2, w)
check("nothing waiting: TV or scrolling", got in ("tv", "computer_social_media", "computer_news", "computer_videos"), got)
check("... at most ten minutes, then they look again", c2["activity"]["duration"] <= IF.FILLER_MAX_S)
c3 = person(id="kid", inventory=[], age=6)
w["characters"]["kid"] = c3
ST.pass_time(c3, w)
w["tick"] += ST.PASS_TIME_AFTER_S + 1
check("a child without a phone: the TV", ST.pass_time(c3, w) == "tv")
c4 = person(id="busy", activity={"type": "cook"})
check("someone busy is left alone", ST.pass_time(c4, w) is None)

# getting up frees the seat
from systems.posture import set_posture                     # noqa: E402
chair = {"id": "ch", "occupied_by": "pat", "anchors": [{"name": "anchor_sit", "interaction": "sit", "occupied_by": "pat"}]}
w2 = {"tick": 5, "props": [chair]}
pat = {"id": "pat", "posture": "sitting_seat", "seat_prop_id": "ch", "occupying": {"prop_id": "ch", "anchor_name": "anchor_sit"}}
set_posture(pat, w2, "standing")
check("getting up frees the seat", chair["occupied_by"] is None and chair["anchors"][0]["occupied_by"] is None
      and "seat_prop_id" not in pat and not pat.get("occupying"))

# no half-hour block
import brain.actionplans.runner as RN                       # noqa: E402
RN.store.get = lambda *a, **k: None
RN._data = lambda world: {}
cc = {"id": "x"}
RN._finish(cc, {"tick": 1000}, "reduce_hunger", {"status": "running", "trace": [], "tried": []}, "blocked", "no food")
check("a need with no way found: tried again in two minutes", cc["_plan_cooldown"]["reduce_hunger"] == 1000 + 120)

print("\nALL PASSED" if not FAILED else f"\n{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
