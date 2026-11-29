"""
Nobody stands on top of anybody (systems/personal_space.py; the user, 2026-11-30).

A. Two people standing on the same spot: the one who got there last steps to a free tile next to it -- walked, through
   the planner; the other stays put.
B. Left alone: someone walking past, someone sitting or lying down, someone busy at a prop's spot, two people hugging,
   a baby being held -- and someone who has only just stepped aside.
C. The side step goes to a tile nobody's on, and isn't a long way round.

Run inside the backend container:   python tests/test_personal_space.py
"""
import os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

import systems.navigation as N
import systems.movement as M
WALLS = set()
def _plan(world, c, tx, ty):
    if (tx, ty) in WALLS:
        return False
    c["route"] = [{"type": "indoor", "tiles": [(int(c["x"]), int(c["y"])), (tx, ty)]}]
    c["route_segment_index"] = 0
    c["path_index"] = 0
    return True
N.plan_character_route = _plan
M.start_moving = lambda c, world: c.update(is_moving=True)
import systems.personal_space as P


def person(cid, x, y, **kw):
    c = {"id": cid, "name": cid, "x": x, "y": y, "building_id": "h", "activity": None}
    c.update(kw)
    return c


def world_of(*people, tick=100):
    return {"tick": tick, "characters": {c["id"]: c for c in people}, "props": []}


# A
a, b = person("a", 5, 5, _arrived_at=90), person("b", 5, 5, _arrived_at=99)     # b got there last
w = world_of(a, b)
P.sweep(w)
check("A: the one who got there last steps aside", b.get("is_moving") and not a.get("is_moving"), (a.get("route"), b.get("route")))
dest = b["route"][0]["tiles"][-1]
check("A: ...to a tile next to it", max(abs(dest[0] - 5), abs(dest[1] - 5)) == 1, dest)

# B
def stays(name, a, b):
    w = world_of(a, b)
    P.sweep(w); P.sweep(w)
    check(name, not a.get("is_moving") and not b.get("is_moving"), (a.get("route"), b.get("route")))

a, b = person("a", 5, 5), person("b", 5, 5.2, is_moving=True, route=[{"tiles": [(5, 5), (9, 9)]}])
w = world_of(a, b)
P.sweep(w); P.sweep(w)
check("B: someone walking past isn't on anyone", not a.get("is_moving") and b["route"][0]["tiles"][-1] == (9, 9))
stays("B: sitting / lying down: left alone", person("a", 5, 5, posture="sitting_seat"), person("b", 5, 5, posture="lying"))
stays("B: busy at a prop's spot: left alone", person("a", 5, 5, activity={"type": "cook", "target_id": "prop_stove", "phase": "using"}),
      person("b", 5, 5, activity={"type": "wash_dishes", "target_id": "prop_sink", "phase": "using"}))
stays("B: hugging: left alone", person("a", 5, 5, activity={"type": "hug", "target_id": "b"}), person("b", 5, 5.1))
stays("B: a baby being held: left alone", person("a", 5, 5, holding="b"), person("b", 5, 5, held_by="a"))
a, b = person("a", 5, 5, _stepped_aside_at=95), person("b", 5, 5, _stepped_aside_at=99)
stays("B: just stepped aside: not again yet", a, b)

# C
a, b = person("a", 5, 5), person("b", 5, 5)
c3 = person("c", 6, 5)                      # the nearest tile is taken
WALLS.update({(5, 6), (4, 5), (5, 4)})      # and three are walls
w = world_of(a, b, c3)
a["_arrived_at"], b["_arrived_at"] = 100, 102
P.sweep(w)
dest = (b.get("route") or [{}])[0].get("tiles", [None])[-1]
check("C: to a tile nobody's on and that can be reached", b.get("is_moving") and dest not in {(6, 5), (5, 6), (4, 5), (5, 4)}
      and max(abs(dest[0] - 5), abs(dest[1] - 5)) == 1, dest)

print()
print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
