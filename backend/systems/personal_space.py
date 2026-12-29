"""
systems/personal_space.py -- two people don't stand on the same spot (the user, 2026-11-30: "can you look at preventing
characters from standing in the same spot, on top of one another?").

Routes are planned tile to tile (systems/navigation.py), so everyone who walks to "the kitchen", to the same prop's
spot, or to the person they want to talk to ends on the same tile as whoever got there first. Every couple of seconds
sweep() looks for people standing closer than MIN_GAP and, unless they're meant to be that close, has one of them take
a step to a free tile next to it -- walked, not teleported, through the same planner (so never into a wall or a prop).

Left alone:
  * anyone walking (they may only be passing), lying down, sitting, carried, pushing something, or busy at a prop's spot
    -- moving them would break what they're doing;
  * two people touching on purpose (a hug, a kiss, cuddling, holding hands, feeding or holding a baby, a fight...);
  * someone who has just stepped aside (STEP_COOLDOWN_S), so nobody shuffles back and forth.

Who steps aside: the one free to (above); if both are, the one who got there last.
"""

import math

from core import scheduler as _scheduler

OWNER = "personal_space"
SWEEP_EVERY = 2
MIN_GAP = 0.6                    # tiles between two people's centres
STEP_COOLDOWN_S = 20
MAX_STEP_TILES = 4               # a side step whose route is longer than this (around a wall) isn't a side step

CONTACT = {"hug", "kiss", "kiss_peck", "kiss_deep", "cuddle", "hold_hands", "handshake", "high_five", "respond_touch",
           "breastfeed", "bottle_feed", "hold_baby", "feed_child", "put_baby_in_carriage", "hold", "punch", "kick",
           "shove", "stab", "wrestle", "grab_offensive", "steal_from", "have_sex", "sex", "make_out", "slow_dance",
           "massage", "tickle", "carry", "comfort_hug", "restrain"}
SETTLED_POSTURES = {"sitting", "sitting_seat", "lying", "lying_down", "sleeping", "kneeling", "incapacitated"}
_NEAR = [(1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1),
         (2, 0), (0, 2), (-2, 0), (0, -2)]


def _dist(a, b):
    return math.hypot((a.get("x") or 0) - (b.get("x") or 0), (a.get("y") or 0) - (b.get("y") or 0))


def _here(c):
    return c.get("x") is not None and c.get("y") is not None and c.get("alive") is not False \
        and not c.get("is_workplace_npc") and not c.get("off_grid")


def _touching(a, b):
    """Close on purpose: one of them is doing something to the other that needs touching."""
    for x, y in ((a, b), (b, a)):
        act = x.get("activity") or {}
        if act.get("target_id") == y.get("id") and (act.get("type") in CONTACT or act.get("interaction") in CONTACT):
            return True
        if x.get("held_by") == y.get("id") or x.get("carried_by") == y.get("id") or y.get("holding") == x.get("id"):
            return True
    return False


def free_to_step(c, world):
    """Standing about, not doing anything a step would spoil."""
    if c.get("is_moving") or c.get("route") or c.get("pushing_prop_id") or c.get("held_by") or c.get("carried_by"):
        return False
    if (c.get("posture") or "") in SETTLED_POSTURES:
        return False
    act = c.get("activity") or {}
    t = act.get("type")
    if t in ("sleep", "nap"):
        return False
    target = act.get("target_id")
    if target and target not in (world.get("characters") or {}) and act.get("phase") != "walking":
        return False                                     # at a prop's spot (cooking, at the sink, in the shower...)
    return True


def _tile_taken(world, x, y, but=()):
    for o in (world.get("characters") or {}).values():
        if o.get("id") in but or not _here(o):
            continue
        if math.hypot((o.get("x") or 0) - x, (o.get("y") or 0) - y) < MIN_GAP:
            return True
    return False


def step_aside(c, other, world):
    """Walk c to the nearest free tile next to where it stands. True if it's on its way."""
    from systems.navigation import plan_character_route
    from systems.movement import start_moving
    x, y = int(round(c.get("x") or 0)), int(round(c.get("y") or 0))
    from systems.prop_spots import solid_tiles
    things = solid_tiles(world)                          # not into a table either
    saved = {k: c.get(k) for k in ("route", "route_segment_index", "path_index")}
    # nearest first; among equals, away from the other person
    ox, oy = other.get("x") or x, other.get("y") or y
    for dx, dy in sorted(_NEAR, key=lambda d: (max(abs(d[0]), abs(d[1])), abs(d[0]) + abs(d[1]),
                                               -math.hypot(x + d[0] - ox, y + d[1] - oy))):
        tx, ty = x + dx, y + dy
        if (tx, ty) in things or _tile_taken(world, tx, ty, but=(c.get("id"),)):
            continue
        if not plan_character_route(world, c, tx, ty):
            continue
        tiles = sum(len(seg.get("tiles") or []) for seg in c.get("route") or [])
        if tiles == 0 or tiles > MAX_STEP_TILES + 1:
            for k, v in saved.items():
                c[k] = v
            continue
        c["animation_state"] = "walk"
        start_moving(c, world)
        c["_stepped_aside_at"] = world.get("tick", 0)
        from core.records import record
        st = record(world, "_personal_space", steps=0, stuck=0)
        st["steps"] += 1
        return True
    for k, v in saved.items():
        c[k] = v
    from core.records import record
    record(world, "_personal_space", steps=0, stuck=0)["stuck"] += 1
    return False


def _arrived(c):
    return c.get("_arrived_at") if c.get("_arrived_at") is not None else -1


def sweep(world, entry=None):
    """Everyone standing on someone: one of the two steps aside."""
    tick = world.get("tick", 0)
    people = [c for c in (world.get("characters") or {}).values() if _here(c)]
    # remember when each stopped walking, to know who got there last
    for c in people:
        if c.get("is_moving"):
            c.pop("_arrived_at", None)
        elif c.get("_arrived_at") is None:
            c["_arrived_at"] = tick
    # neighbours by tile, so it isn't everyone against everyone
    cells = {}
    for c in people:
        cells.setdefault((int(c["x"] // 1), int(c["y"] // 1), c.get("building_id")), []).append(c)
    done, pairs = set(), set()
    for (cx, cy, bid), group in cells.items():
        near = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                near.extend(cells.get((cx + dx, cy + dy, bid), []))
        for a in group:
            for b in near:
                key = tuple(sorted((a["id"], b["id"])))
                if a is b or key in pairs or a["id"] in done or b["id"] in done:
                    continue
                pairs.add(key)
                if a.get("is_moving") or b.get("is_moving") or _dist(a, b) >= MIN_GAP or _touching(a, b):
                    continue
                movers = [x for x in (a, b) if free_to_step(x, world)
                          and tick - (x.get("_stepped_aside_at") or -10 ** 9) >= STEP_COOLDOWN_S]
                if not movers:
                    continue
                mover = max(movers, key=_arrived) if len(movers) > 1 else movers[0]
                other = b if mover is a else a
                if step_aside(mover, other, world):
                    done.update((a["id"], b["id"]))


_scheduler.register_recurring(OWNER, sweep, SWEEP_EVERY, offset=1)
