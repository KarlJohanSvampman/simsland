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
check("his partner knocks first too (2026-12-15) -- and is let in", P.closed_to(mum, w, R) and P.answer_knock(mum, w, R))
dad["activity"] = {"type": "brush_teeth"}
check("dad at the sink: still knock first (2026-12-15)", P.closed_to(kid, w, R))
dad["activity"] = {"type": "interact", "interaction": "shower"}
check("dad in the shower (an interaction): closed", P.closed_to(kid, w, R))
dad["activity"] = {"type": "wait"}
w["room_locks"] = {R: {"by": "dad", "since": 0}}
check("locked: closed", P.closed_to(kid, w, R))
w["room_locks"] = {}
toddler = {"id": "tod", "room_id": R, "age": 3, "activity": {"type": "use_toilet"}, "parent_ids": ["dad"]}
w["characters"]["tod"] = toddler
dad["room_id"] = "house:hall_1"
check("a parent knocks and is let in to help a toddler", P.answer_knock(dad, w, R))
check("a non-bathroom room is never closed this way", not P.closed_to(kid, w, "house:kitchen_1"))
P.stop_at_door(kid, w, R)
check("stopped at the door: waits, not walking", kid["activity"]["type"] == "wait" and kid["is_moving"] is False and kid["route"] == [])
print("all passed")


# ── 2026-12-15: always locked while anyone is inside; knock, let in or not; a door on the map ──
import random as _r
_r.seed(1)
P.fire = None
said = []
import systems.incidental_speech as _IS
_IS.fire_incidental = lambda c, kind, text, world, target_id=None: said.append((c["id"], text))
w2 = {"tick": 100, "characters": {}}
brush = {"id": "dad", "room_id": R, "activity": {"type": "brush_teeth"}, "age": 40, "alive": True}
wife = {"id": "mum", "room_id": "house:kitchen_1", "partner_id": "dad", "age": 38}
son = {"id": "kid", "room_id": "house:hall_1", "age": 9, "relationships": {"dad": {"kinship": "parent"}},
       "body": {"bladder": 90}}                         # needs to go: may knock (do not disturb otherwise)
w2["characters"].update(dad=brush, mum=wife, kid=son)
check("anyone in the bathroom, even at the sink: closed (knock first)", P.closed_to(son, w2, R))
P.sweep(w2)
check("...and locked", P.lock_of(w2, R) and P.lock_of(w2, R)["by"] == "dad")
check("the kid knocks: not let in, told it's occupied", P.stop_at_door(son, w2, R) is True and said and said[-1][0] == "dad")
check("his wife knocks: let in", P.stop_at_door(wife, w2, R) is False and not P.closed_to(wife, w2, R))
brush["activity"] = {"type": "masturbate_on_toilet"}
w2["room_passes"] = {}
check("something that needs being alone: not even the partner", P.answer_knock(wife, w2, R) is False)
brush["room_id"] = "house:hall_1"
P.sweep(w2)
check("the last one out: unlocked", not P.lock_of(w2, R))
print("all passed (2)")


# ── 2026-12-16: do not disturb -- no urgent need, no knock: they wait, nothing said, no pestering ──
said.clear()
brush["room_id"] = R
brush["activity"] = {"type": "use_toilet"}
calm = {"id": "kid2", "room_id": "house:hall_1", "age": 30, "body": {"bladder": 20}}
w2["characters"]["kid2"] = calm
check("no urgent need: doesn't knock, not let in", P.answer_knock(calm, w2, R) is False and not said)
check("...told to leave them be", "Leave them be" in calm["cognition"]["staged_knowledge"][-1])
check("...and it isn't pestering", not (brush.get("_pestered") or {}).get("kid2"))
print("dnd ok")
