"""
2026-12-04 (live: Alexander walked into the bathroom his father was standing in and showered; Anthony stood idle in the
bathroom for minutes after brushing his teeth, his next decision cancelled again and again by busier model calls).

A. A bathroom someone else is in is taken for the toilet, a shower or a bath (like a locked one); not for the sink;
   not between partners.
B. Idle indoors for IDLE_S (BATHROOM_IDLE_S in a bathroom): sit at the nearest free seat outside the bathroom
   (interruptible), else lean on a wall; not while talking, sitting, or busy.

Run:   python tests/test_bathroom_and_idle.py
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
from systems import privacy as PV, idle_filler as IF
# the family computer is busy (otherwise idle time may go to a game there -- tested in test_computer_darknet.py)
import systems.personal_items as _PI
_PI.home_computer = lambda c, world, free_for=None: None

w = make_world()
w["tick"] = 500000
ensure_world_defaults(w)
shower = next(p for p in w["props"] if (p.get("type") or p.get("template")) == "shower" and p["building_id"] == "starter_house_1")
bath = PV.prop_room(w, shower)
check("the shower's room is a bathroom", PV.room_kind(bath) in PV.BATHROOM_KINDS, bath)
dad, kid = w["characters"]["joseph"], w["characters"]["robert"]
hh = dad.get("household_id")
for x in (dad, kid):
    x.update(building_id="starter_house_1", activity=None, posture="standing", household_id=hh)
dad.update(room_id=bath, x=shower["x"] - 1, y=shower["y"] + 1)
kid.update(room_id="starter_house_1:living_room_1", x=28, y=8)

# A
check("A: Dad standing in the bathroom -- it's taken for the son's shower", PV.taken_for(kid, w, bath, "shower"))
check("A: ... and for the toilet", PV.taken_for(kid, w, bath, "use_toilet"))
check("A: ... not for the sink", not PV.taken_for(kid, w, bath, "brush_teeth"))
dad["partner_id"], kid["partner_id"] = kid["id"], dad["id"]
check("A: partners don't mind", not PV.taken_for(kid, w, bath, "shower"))
dad.pop("partner_id"), kid.pop("partner_id")
from systems.props import find_nearest_free_anchor
alt = find_nearest_free_anchor(kid, w, "shower")
check("A: no free shower while Dad's in there (the only one)", not alt or PV.prop_room(w, alt[0]) != bath, alt and alt[0]["id"])

# B
IF.sweep(w)
check("B: not straight away", dad.get("activity") is None)
w["tick"] += IF.BATHROOM_IDLE_S - 1
IF.sweep(w)
check("B: ... not before BATHROOM_IDLE_S", dad.get("activity") is None)
w["tick"] += 2
IF.sweep(w)
act = dad.get("activity") or {}
check("B: idle in the bathroom: he goes and sits down somewhere", act.get("type") == "sit_and_relax" and act.get("filler"), act)
target = next((p for p in w["props"] if p["id"] == act.get("target_id") or p["id"] == act.get("prop_id")), None)
check("B: ... not in the bathroom", target is None or PV.room_kind(PV.prop_room(w, target)) not in PV.BATHROOM_KINDS,
      target and target.get("type"))
dad["room_id"] = "starter_house_1:living_room_1"                   # he's walked out
check("A: and once he's left, the bathroom is free for the shower", not PV.taken_for(kid, w, bath, "shower"))

kid.update(activity=None, posture="standing")
kid.pop("_idle_since", None)
IF.sweep(w)
w["tick"] += IF.BATHROOM_IDLE_S + 2
IF.sweep(w)
check("B: in the living room, not after only 10 s", kid.get("activity") is None)
w["tick"] += IF.IDLE_S
IF.sweep(w)
check("B: ... but after IDLE_S, he sits too", (kid.get("activity") or {}).get("type") == "sit_and_relax")

kid.update(activity=None, posture="sitting_seat")
kid.pop("_idle_since", None)
IF.sweep(w); w["tick"] += IF.IDLE_S + 1; IF.sweep(w)
check("B: someone already sitting is left alone", kid.get("activity") is None)
kid.update(posture="standing")
w["conversations"] = {"c1": {"id": "c1", "active": True, "participants": [kid["id"], dad["id"]]}}
kid.pop("_idle_since", None)
IF.sweep(w); w["tick"] += IF.IDLE_S + 1; IF.sweep(w)
check("B: someone mid-conversation is left alone", kid.get("activity") is None)
w["conversations"] = {}
for p in w["props"]:
    for a in p.get("anchors") or []:
        if a.get("interaction") in IF.SEAT_USES:
            a["occupied_by"] = "someone_else"
kid.pop("_idle_since", None)
IF.sweep(w); w["tick"] += IF.IDLE_S + 1; IF.sweep(w)
check("B: no seat free: he leans on a wall (or stays put if there's none) -- no error",
      kid.get("activity") is None and kid.get("posture") in ("leaning_wall", "standing"), kid.get("posture"))

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
