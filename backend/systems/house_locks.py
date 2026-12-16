"""
systems/house_locks.py -- a locked front door keeps out whoever has no key (the user, 2026-12-16: "please do fix the
doors and locks and unlock/lock actions").

Each home's entrances have doors (systems/privacy.py::ensure_front_doors) and a door record on the building
(building["doors"]); the house is locked when any of them is. Before this, movement.py let anyone walk into any
building and lock_door/unlock_door found no door to lock.

  ENTERING  (movement.py, stepping from outdoors into a building): not locked -> in. Locked: a key for the house
            (personal_items.has_key_for, by household id or building id) -> they unlock it and go in. No key -> they
            stop at the door, outside, and are told: ring, knock, or call someone inside. Their way in is kept
            (c["_locked_out"]) and taken up again once the door is unlocked (tick_locked_out).
  LETTING IN  someone at the door rings or knocks (systems/doorbell.py): whoever hears is told the door is locked and
            that unlock_door lets them in.
  LOCKING   lock_door / unlock_door: you have to be home or on the doorstep, and have a key (or be inside -- a door
            is unlocked from inside without one). Leaving locks the house only when nobody of the household is still
            in (movement.py::_auto_lock_on_exit locked it behind anyone, family still inside).
"""

DOORSTEP = 4.0                 # tiles from a front door that count as "at the door"
LOCKED_OUT_RETRY_S = 15 * 60   # they wait this long for someone to open, then give up


def _bld(world, bid):
    return next((b for b in world.get("buildings") or [] if b.get("id") == bid), None)


def household_of(world, bid):
    for hh in (world.get("households") or {}).values():
        if hh.get("home_id") == bid or bid in (hh.get("building_ids") or []):
            return hh
    return None


def is_locked(world, bid):
    b = _bld(world, bid)
    return bool(b and any(d.get("locked") for d in b.get("doors") or []))


def set_locked(world, bid, locked):
    b = _bld(world, bid)
    if not b or not b.get("doors"):
        return False
    for d in b["doors"]:
        d["locked"] = locked
    try:
        from systems.privacy import _sync_doors
        _sync_doors(world)
    except Exception:                                     # noqa: BLE001
        pass
    return True


def has_key(c, world, bid):
    from systems.personal_items import has_key_for
    hh = household_of(world, bid)
    return bool((hh and has_key_for(c, hh.get("id"))) or has_key_for(c, bid))


def front_doors(world, bid):
    return [i for i in (world.get("placed_items") or {}).values() if i.get("front_door_of") == bid]


def at_door(c, world, bid):
    """Inside the house, or within a few tiles of one of its front doors."""
    if c.get("building_id") == bid:
        return True
    cx, cy = float(c.get("x") or 0), float(c.get("y") or 0)
    return any(abs(float(d.get("x") or 0) - cx) + abs(float(d.get("y") or 0) - cy) <= DOORSTEP
               for d in front_doors(world, bid))


def _first(c):
    return c.get("first_name") or (c.get("name") or "someone").split(" ")[0]


def _tell(c, world, line):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": line})
    except Exception:                                     # noqa: BLE001
        pass


def can_enter(c, world, bid):
    """movement.py, about to step in from outdoors. True: in they go (a keyholder unlocks the door). False: they're
    stopped outside."""
    if not bid or not is_locked(world, bid):
        return True
    if has_key(c, world, bid):
        set_locked(world, bid, False)
        _log(c, world, "unlocked the front door with their key")
        return True
    hh = household_of(world, bid)
    whose = f"the {hh.get('name')}" if hh and hh.get("name") and not str(hh.get("name")).startswith("The ") \
        else (hh.get("name") if hh else "the house")
    lives_here = hh and c.get("household_id") == hh.get("id")
    c["_locked_out"] = {"building_id": bid, "since": world.get("tick", 0), "route": c.get("route"),
                        "target": [c.get("target_x"), c.get("target_y")]}
    _tell(c, world, (f"The front door of {whose} is locked"
                     + (" and you don't have your key on you" if lives_here else "")
                     + ". Ring the doorbell or knock (someone inside can unlock it), or call someone who's in."))
    return False


def tick_locked_out(c, world):
    """Waiting at a locked door: once someone unlocks it, go in; after a while, give up."""
    lo = c.get("_locked_out")
    if not lo:
        return
    bid = lo.get("building_id")
    if not is_locked(world, bid):
        c.pop("_locked_out", None)
        tx, ty = lo.get("target") or [None, None]
        if tx is not None and ty is not None:
            try:
                from systems.navigation import plan_character_route
                from systems.movement import start_moving
                if plan_character_route(world, c, tx, ty):
                    start_moving(c, world)
            except Exception as exc:                      # noqa: BLE001
                print(f"[house_locks] {c.get('name')}: back in: {exc!r}")
        return
    if world.get("tick", 0) - int(lo.get("since") or 0) > LOCKED_OUT_RETRY_S:
        c.pop("_locked_out", None)


def door_signal_note(world, household):
    """For whoever hears the bell: the door is locked -- unlock_door lets them in."""
    bid = (household or {}).get("home_id")
    if bid and is_locked(world, bid):
        return " The front door is locked -- unlock_door to let them in."
    return ""


def lock_action(c, world, lock):
    """lock_door / unlock_door. Returns (ok, line)."""
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    bid = hh.get("home_id")
    here_bid = c.get("building_id")
    # a door of whatever house they're in or at: their own first
    if here_bid and here_bid != bid and _bld(world, here_bid) and (_bld(world, here_bid) or {}).get("doors"):
        bid = here_bid
    if not bid or not (_bld(world, bid) or {}).get("doors"):
        return False, "There's no door here to lock."
    if not at_door(c, world, bid):
        return False, "You have to be at home, or at the front door, to " + ("lock" if lock else "unlock") + " it."
    inside = c.get("building_id") == bid
    if not inside and not has_key(c, world, bid):
        return False, "You don't have a key to this door."
    if is_locked(world, bid) == lock:
        return False, f"The front door is already {'locked' if lock else 'unlocked'}."
    set_locked(world, bid, lock)
    _log(c, world, ("locked" if lock else "unlocked") + " the front door")
    if not lock:
        for o in (world.get("characters") or {}).values():
            if (o.get("_locked_out") or {}).get("building_id") == bid:
                o.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                    f"{_first(c)} unlocked the door -- you can come in.")
                tick_locked_out(o, world)
    return True, f"You {'locked' if lock else 'unlocked'} the front door."


def anyone_home(world, household, leaving=None):
    chars = world.get("characters") or {}
    bid = household.get("home_id")
    return any(m != (leaving or {}).get("id") and (chars.get(m) or {}).get("building_id") == bid
               and not (chars.get(m) or {}).get("off_grid") for m in household.get("members") or [])


def _log(c, world, text):
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "door", text)
    except Exception:                                     # noqa: BLE001
        pass
