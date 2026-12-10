"""
systems/idle_filler.py -- someone with nothing to do doesn't stand frozen while the AI is busy (the user, 2026-12-04).

Live: Anthony brushed his teeth and then stood in the middle of the bathroom for minutes -- his next decision kept being
cancelled to make room for more urgent model calls (llm/llm_gate.py) -- while his son walked in to shower.

Every SWEEP_S, anyone indoors with no activity, standing, not talking, idle for IDLE_S (BATHROOM_IDLE_S when they're
idling in a bathroom -- that clears it for whoever needs it), goes and sits at the nearest free seat that isn't in a
bathroom ("sit_and_relax", interruptible -- their next real decision takes over), or, with no seat free, leans against
a wall where they are. Nothing here calls the AI.
"""

from core import scheduler

SWEEP_S = 5
IDLE_S = 45
BATHROOM_IDLE_S = 10
SEAT_USES = ("sit", "sit_down_seat", "use_seat")


def _talking(c, world):
    cid = c.get("id")
    for conv in (world.get("conversations") or {}).values():
        if isinstance(conv, dict) and conv.get("active") and cid in (conv.get("participants") or []):
            return True
    return False


def _in_bathroom(c):
    from systems.privacy import room_kind, BATHROOM_KINDS
    return room_kind(c.get("room_id")) in BATHROOM_KINDS


def nearest_seat(c, world):
    """(prop, anchor) -- the nearest free seat in their building, not in a bathroom, not in a locked room, one they may
    use."""
    from systems.privacy import prop_room, room_kind, BATHROOM_KINDS, locked_against
    from systems.props import may_use_fixture
    best, best_d = None, None
    for prop in world.get("props") or []:
        if prop.get("building_id") != c.get("building_id"):
            continue
        room = prop_room(world, prop)
        if room_kind(room) in BATHROOM_KINDS or (world.get("room_locks") and locked_against(c, world, room)):
            continue
        for a in prop.get("anchors") or []:
            if a.get("interaction") not in SEAT_USES or (a.get("occupied_by") and a["occupied_by"] != c.get("id")):
                continue
            try:
                if not may_use_fixture(c, world, prop):
                    break
            except Exception:                             # noqa: BLE001
                pass
            d = abs((prop.get("x") or 0) - (c.get("x") or 0)) + abs((prop.get("y") or 0) - (c.get("y") or 0))
            if best_d is None or d < best_d:
                best, best_d = (prop, a), d
    return best


def fill(c, world):
    """Sit somewhere, else lean on a wall. Returns what they did, or None."""
    seat = nearest_seat(c, world)
    if seat:
        from systems.activities import start_activity
        prop, anchor = seat
        c["_spot_override"] = (prop["id"], anchor.get("name"), anchor.get("interaction"))
        if start_activity(c, world, "sit_and_relax"):
            act = c.get("activity") or {}
            act["filler"] = True
            return "sit"
        c.pop("_spot_override", None)
    if _in_bathroom(c):
        return None                                       # don't lean on the bathroom wall; nowhere to go
    try:
        from systems.action_router import _route_lean_against_wall
        _route_lean_against_wall(c, world, {})
        if c.get("posture") == "leaning_wall":
            return "lean"
    except Exception as exc:                              # noqa: BLE001
        print(f"[idle_filler] lean: {exc!r}")
    return None


def _idle_candidate(c, world):
    if not isinstance(c, dict) or c.get("alive") is False or c.get("off_grid") or c.get("is_workplace_npc"):
        return False
    if c.get("activity") or not c.get("building_id") or c.get("in_vehicle") or c.get("vehicle_id"):
        return False
    posture = c.get("posture")
    if isinstance(posture, dict):
        posture = posture.get("state") or posture.get("name")
    if posture not in (None, "", "standing"):
        return False                                      # already sitting, lying, leaning
    if c.get("leaning_wall_id") or _talking(c, world):
        return False
    return True


def sweep(world, timer=None):
    now = int(world.get("tick", 0) or 0)
    for c in (world.get("characters") or {}).values():
        if not _idle_candidate(c, world):
            if isinstance(c, dict):
                c.pop("_idle_since", None)
            continue
        since = c.setdefault("_idle_since", now)
        if now - since < (BATHROOM_IDLE_S if _in_bathroom(c) else IDLE_S):
            continue
        c.pop("_idle_since", None)
        try:
            did = fill(c, world)
            if did:
                try:
                    from sim_loop import _mark_dirty
                    _mark_dirty(world, char_ids=[c["id"]])
                except Exception:                         # noqa: BLE001
                    pass
        except Exception as exc:                          # noqa: BLE001
            print(f"[idle_filler] {c.get('id')}: {exc!r}")


# Superseded by systems/stance.py (sitting and leaning as posture, not a "sit_and_relax" activity): the helpers here
# (nearest_seat, SEAT_USES) are still used, the sweep no longer runs.
