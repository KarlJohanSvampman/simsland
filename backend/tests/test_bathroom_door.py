"""Nobody walks into a bathroom where someone else is on the toilet / in the shower (systems/privacy.closed_to)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import systems.privacy as P

def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(1)

R = "house:bathroom_1"
dad = {"id": "dad", "room_id": R, "activity": {"type": "use_toilet"}, "age": 40}
mum = {"id": "mum", "room_id": "house:kitchen_1", "partner_id": "dad", "age": 38}
kid = {"id": "kid", "room_id": "house:hall_1", "age": 6, "relationships": {"dad": {"kinship": "parent"}}}
w = {"tick": 1, "characters": {"dad": dad, "mum": mum, "kid": kid}}
check("the kid can't walk in on dad on the toilet", P.closed_to(kid, w, R))
check("his partner can", not P.closed_to(mum, w, R))
dad["activity"] = {"type": "brush_teeth"}
check("dad at the sink: the kid may come in", not P.closed_to(kid, w, R))
dad["activity"] = {"type": "interact", "interaction": "shower"}
check("dad in the shower (an interaction): closed", P.closed_to(kid, w, R))
dad["activity"] = {"type": "wait"}
w["room_locks"] = {R: {"by": "dad", "since": 0}}
check("locked: closed", P.closed_to(kid, w, R))
w["room_locks"] = {}
toddler = {"id": "tod", "room_id": R, "age": 3, "activity": {"type": "use_toilet"}, "parent_ids": ["dad"]}
w["characters"]["tod"] = toddler
dad["room_id"] = "house:hall_1"
check("a parent may go in to help a toddler", not P.closed_to(dad, w, R))
check("a non-bathroom room is never closed this way", not P.closed_to(kid, w, "house:kitchen_1"))
P.stop_at_door(kid, w, R)
check("stopped at the door: waits, not walking", kid["activity"]["type"] == "wait" and kid["is_moving"] is False and kid["route"] == [])
print("all passed")
