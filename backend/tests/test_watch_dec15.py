"""Live 2026-12-15 afternoon. Run: python tests/test_watch_dec15.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def w(hour, people):
    return {"tick": 1000, "calendar": {"hour": hour, "minute": 0, "minute_of_day": hour * 60, "weekday": "Tuesday"},
            "characters": {p["id"]: p for p in people}, "props": []}


# a daytime sleep is a nap: fatigue/energy only, at most 3 h; at night the debt counts
import systems.action_router as AR
pat = {"id": "p", "body": {"fatigue": 30, "energy": 60, "sleep_debt": 60}, "schedule": {}}
day = AR._sleep_duration_ticks_scheduled(pat, w(14, [pat]))
assert day <= AR.DAY_SLEEP_MAX_TICKS, day
tired = {"id": "r", "body": {"fatigue": 92, "energy": 9, "sleep_debt": 63}, "schedule": {}}
assert AR._sleep_duration_ticks_scheduled(tired, w(15, [tired])) == AR.DAY_SLEEP_MAX_TICKS
night = AR._sleep_duration_ticks_scheduled(pat, w(22, [pat]))
assert night > day, (night, day)

# a line naming someone in view is for them, not the most visible (sleeping) person
from cpl.participants import addressee
mom = {"id": "mom", "name": "Rebecca Carter", "first_name": "Rebecca", "activity": {"type": "sleep"}, "posture": "lying"}
bro = {"id": "bro", "name": "Christopher Carter", "first_name": "Christopher"}
alex = {"id": "alex", "perception": {"visible_people": [{"id": "mom", "visibility": 0.9}, {"id": "bro", "visibility": 0.4}]}}
world = w(15, [mom, bro, alex])
assert addressee(alex, None, "Stop calling my name, Christopher. I'm right here", world) == "bro"
assert addressee(alex, None, "I'm right here!", world) == "bro"          # a sleeper is never the default
assert addressee(alex, "mom", "Christopher, stop it", world) == "bro"   # asleep target, someone else named
assert addressee(alex, "mom", "Mom, wake up", world) == "mom"

# answering a call from inside a bathroom: they come out to the caller
import systems.house_search as HS
moved = []
AR._route_move = lambda o, world, a: moved.append((o["id"], a["target"]))
o = {"id": "alex", "room_id": "h:restroom_2", "x": 1, "y": 1}
c = {"id": "bro", "x": 3, "y": 3}
HS._answered(o, c, w(15, [o, c]))
assert moved == [("alex", "bro")] and not o.get("activity"), moved
print("all passed")

# the one they waited for has come: the wait ends and the one who came speaks first
import systems.waiting as WT
import systems.talk_scripts as TS
started = []
TS.enabled = lambda world: True
TS.active_between = lambda world, a, b: None
TS.initiate = lambda world, a, b, medium="call": started.append((a["id"], b["id"], medium)) or {"ok": 1}
alex = {"id": "alex", "building_id": "h", "x": 86, "y": 9,
        "activity": {"type": "wait", "state": {"waiting_for": {"kind": "person", "ref": "bro", "expires_at_tick": 9999}}}}
bro = {"id": "bro", "building_id": "h", "x": 87, "y": 9, "_looking_for": {"id": "alex", "tick": 1}}
WT.tick_waiting(alex, {"tick": 1000, "characters": {"alex": alex, "bro": bro}})
assert alex["activity"] is None and started == [("bro", "alex", "in_person")] and "_looking_for" not in bro, started
far = {"id": "bro", "building_id": "h", "x": 80, "y": 2}
alex["activity"] = {"type": "wait", "state": {"waiting_for": {"kind": "person", "ref": "bro", "expires_at_tick": 9999}}}
WT.tick_waiting(alex, {"tick": 1000, "characters": {"alex": alex, "bro": far}})
assert alex["activity"], "still waiting while they're on their way"
print("arrival ok")

# checking on someone else's child is dropped
from brain.intentions import check_intention_deadlines
dan = {"id": "dan", "dependents": [], "active_intentions": [
    {"type": "check_on_child_via_caretaker_kid", "child_id": "kid", "priority": 101, "deadline_tick": 10 ** 9},
    {"type": "check_on_child_via_caretaker_own", "child_id": "own", "priority": 65, "deadline_tick": 10 ** 9}]}
dan["dependents"] = ["own"]
check_intention_deadlines(dan, {"tick": 100, "characters": {}})
assert [i["child_id"] for i in dan["active_intentions"]] == ["own"], dan["active_intentions"]

# a call or text waiting for its script keeps the playback job running
from systems.duties import scripted_active
assert scripted_active({"pending_scripts": {"evt": {}}}) and not scripted_active({})
print("intentions + scripts ok")

# "text Anthony" with no words is sent (the conversation is written out), not a glance at the phone
import systems.action_router as AR2
sent, checked = [], []
AR2._route_phone_send_text = lambda c, w, a: sent.append(a.get("target_id") or a.get("target"))
AR2._route_phone_check = lambda c, w, a: checked.append(1)
reb = {"id": "reb", "x": 0, "y": 0}
try:
    AR2.route_action(reb, {"tick": 1, "characters": {"reb": reb}}, {"type": "text", "target_id": "anth"}, None)
except Exception:
    pass
assert sent == ["anth"] and not checked, (sent, checked)
print("text routing ok")
