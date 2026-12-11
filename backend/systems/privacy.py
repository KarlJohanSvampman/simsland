"""
systems/privacy.py -- doors locked from the inside, and who is home.

The user (2026-12-01): "can we also make it so doors can be locked (other than the outer door) from inside (mainly
bathroom but also private bedrooms) and need to be opened from the inside, when a character finds a need for privacy
(actions such as relieve bowels or bladder or masturbation should have either privacy preferred or required) they should
lock the door and enter only when its not occupied. can we also get a quick check on whether anybody is home in the
household?"

Rooms, not single doors: locking a room locks every door into it, from inside. Only a bathroom (restroom, washroom,
toilet) or the locker's own bedroom can be locked -- never the front door, never a shared room.

    world["room_locks"] = {"<building>:<room>": {"by": char id, "since": tick, "why": activity type}}

  * Someone doing something private (PRIVACY) in a lockable room with nobody else in it locks it -- looked at every
    SWEEP_EVERY sim seconds. They unlock it themselves: when what they're doing stops being private, or they leave the
    room. Nobody else can open it (MAX_LOCK_S is only a safety net for a stuck lock).
  * Locked against everyone else: a route never goes through it, nobody walks in, and its fixtures (the toilet, the
    shower, the bed) count as occupied -- people queue outside and bang on the door if it takes too long
    (systems/interactions.py, systems/waiting.py). When it's unlocked, whoever was queued is told at once.
  * PRIVACY: "required" -- not without being alone (masturbation, porn); "preferred" -- locked if it can be, done anyway
    if not (the toilet, a shower, a bath).

who_is_home(world, c) / home_alone(world, c): the quick check -- who else is inside their home right now.
"""

from core import scheduler as _scheduler

OWNER = "privacy"
SWEEP_EVERY = 2
MAX_LOCK_S = 2 * 3600

LOCKABLE_KINDS = ("bathroom", "restroom", "washroom", "toilet", "bedroom")
BATHROOM_KINDS = ("bathroom", "restroom", "washroom", "toilet")

REQUIRED = {"masturbate", "masturbate_private", "masturbate_in_bed", "masturbate_on_toilet", "masturbate_in_shower",
            "masturbate_to_porn", "masturbate_to_porn_tv", "watch_porn",
            "work_video_call", "work_phone_call"}         # a work meeting from home (systems/evening_tasks.py)
PREFERRED = {"use_toilet", "use_toilet_bowels", "take_shower", "take_bath", "shower", "bathe", "get_dressed",
             "change_clothes"}
PRIVACY = {**{t: "required" for t in REQUIRED}, **{t: "preferred" for t in PREFERRED}}


# ── rooms ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def room_kind(room_key):
    """"starter_house_2:restroom_2" -> "restroom"."""
    return str(room_key or "").split(":")[-1].rsplit("_", 1)[0]


def building_of(room_key):
    return str(room_key).rsplit(":", 1)[0] if room_key and ":" in str(room_key) else None


def _own_bedroom(c, room_key):
    mine = c.get("bedroom_id")
    if not mine:
        return False
    return room_key == mine or str(room_key).endswith(":" + str(mine).split(":")[-1])


def lockable_by(c, room_key, world=None):
    """Can c lock this room from inside: a bathroom, or their own bedroom (with none assigned -- live, nobody has one --
    a bedroom of their own home)."""
    kind = room_kind(room_key)
    if kind in BATHROOM_KINDS:
        return True
    if kind != "bedroom":
        return False
    if c.get("bedroom_id"):
        return _own_bedroom(c, room_key)
    return world is not None and building_of(room_key) == home_building(world, c)


def prop_room(world, prop):
    """The room a prop stands in: its room_id, else worked out from where it stands (live, most fixtures -- the
    toilets, the showers -- have none)."""
    rid = prop.get("room_id")
    if rid:
        return rid
    if prop.get("x") is None or prop.get("y") is None:
        return None
    from systems.room_assignment import room_at
    return room_at(world, prop["x"], prop["y"])


def privacy_of(activity_type):
    """"required" | "preferred" | None."""
    return PRIVACY.get(activity_type)


def _activity_kind(c):
    act = c.get("activity") or {}
    t = act.get("type")
    if t == "interact":
        return act.get("interaction") or (act.get("state") or {}).get("interaction")
    return t


def others_in_room(world, c, room_key):
    return [o for o in (world.get("characters") or {}).values()
            if o.get("id") != c.get("id") and o.get("alive", True) and o.get("room_id") == room_key]


PRIVATE_FIXTURE_USES = set(PRIVACY) | {"toilet", "bath", "use_shower"}


def _partners(a, b):
    rel = ((a.get("relationships") or {}).get(b.get("id")) or {}).get("kinship")
    return a.get("partner_id") == b.get("id") or b.get("partner_id") == a.get("id") or rel in ("spouse", "partner")


def taken_for(c, world, room_key, interaction):
    """A bathroom someone else is in is taken for a private use (the toilet, a shower, a bath) -- as if it were locked:
    wait at the door, or use another one. Live 2026-12-04: Alexander walked into the bathroom his father was standing
    in and showered (the room only locks when the one inside is alone). Not between partners."""
    if not room_key or room_kind(room_key) not in BATHROOM_KINDS or interaction not in PRIVATE_FIXTURE_USES:
        return False
    if c.get("room_id") == room_key and (c.get("activity") or {}).get("type") in PRIVATE_FIXTURE_USES:
        return False                                      # already at it
    return any(not _partners(c, o) for o in others_in_room(world, c, room_key))


def _young_child_of(c, o):
    """o is c's own child, young enough to be helped in the bathroom."""
    try:
        age = float(o.get("age") or 99)
    except (TypeError, ValueError):
        age = 99
    if age >= 6:
        return False
    rel = ((c.get("relationships") or {}).get(o.get("id")) or {}).get("kinship")
    return rel in ("child", "son", "daughter") or c.get("id") in (o.get("parent_ids") or [])


def closed_to(c, world, room_key):
    """c shouldn't walk into this room now: it's locked against them, or it's a bathroom where someone (not their
    partner, not their own small child) is on the toilet, in the shower or the bath. The user, 2026-12-10: "kids still
    walk straight into the bathroom" -- a route planned before the door was locked, a plain move to the bathroom, or
    a trip to the sink went straight in."""
    if not room_key or c.get("room_id") == room_key:
        return False
    if world.get("room_locks") and locked_against(c, world, room_key):
        return True
    if room_kind(room_key) not in BATHROOM_KINDS:
        return False
    for o in others_in_room(world, c, room_key):
        kind = _activity_kind(o)
        if kind and (kind in PRIVACY or kind in PRIVATE_FIXTURE_USES) and not _partners(c, o) and not _young_child_of(c, o):
            return True
    return False


def stop_at_door(c, world, room_key):
    """Stopped outside a closed room: knock, and wait a little before thinking again."""
    c["route"] = []
    c["route_segment_index"] = 0
    c["path_index"] = 0
    c["is_moving"] = False
    c["animation_state"] = "idle"
    tick = world.get("tick", 0)
    c["activity"] = {"type": "wait", "phase": "using", "phase_started_tick": tick, "duration": 45,
                     "reason": f"the {room_kind(room_key).replace('_', ' ')} is occupied", "state": {"door_of": room_key}}
    _log(c, world, f"knocked on the {room_kind(room_key).replace('_', ' ')} door -- someone's in there")


# ── locks ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def locks(world):
    return world.setdefault("room_locks", {})


def lock_of(world, room_key):
    return (world.get("room_locks") or {}).get(room_key)


def locked_against(c, world, room_key):
    """The room is locked, by someone else, and c isn't already inside it."""
    lk = lock_of(world, room_key)
    return bool(lk) and lk.get("by") != c.get("id") and c.get("room_id") != room_key


def lock(c, world, why=None):
    """c locks the room they're in, from inside. True if it's locked by them now."""
    room_key = c.get("room_id")
    if not room_key or not lockable_by(c, room_key, world):
        return False
    held = lock_of(world, room_key)
    if held:
        return held.get("by") == c["id"]
    if others_in_room(world, c, room_key):
        return False                                      # nobody gets locked in with someone
    locks(world)[room_key] = {"by": c["id"], "since": world.get("tick", 0), "why": why}
    _log(c, world, f"locked the {room_kind(room_key).replace('_', ' ')} door")
    return True


def unlock(world, room_key, why="unlocked"):
    lk = (world.get("room_locks") or {}).pop(room_key, None)
    if not lk:
        return False
    c = (world.get("characters") or {}).get(lk.get("by"))
    if c:
        _log(c, world, f"unlocked the {room_kind(room_key).replace('_', ' ')} door")
    _wake_queue(world, room_key)
    return True


def _wake_queue(world, room_key):
    """Whoever queued for a fixture in that room gets to try again now (systems/occupancy.py does the same when an
    appliance is let go)."""
    chars = world.get("characters") or {}
    bid = building_of(room_key)
    for p in world.get("props") or []:
        if p.get("building_id") != bid or prop_room(world, p) != room_key:
            continue
        for a in p.get("anchors") or []:
            if a.get("occupied_by"):
                continue                                  # still in use: they're woken when it's let go
            for cid in list(a.get("queue") or []):
                a["queue"].remove(cid)
                w = chars.get(cid)
                if w and (w.get("activity") or {}).get("type") == "wait":
                    w["activity"] = None                  # replan: it's free


def _log(c, world, text):
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "privacy", text)
    except Exception:                                     # noqa: BLE001
        pass


def sweep(world, entry=None):
    """Lock for whoever is doing something private alone in a lockable room; unlock what nobody needs locked."""
    tick = world.get("tick", 0)
    chars = world.get("characters") or {}
    for room_key, lk in list((world.get("room_locks") or {}).items()):
        c = chars.get(lk.get("by"))
        if (not c or c.get("alive") is False or c.get("room_id") != room_key or not privacy_of(_activity_kind(c))
                or tick - (lk.get("since") or tick) > MAX_LOCK_S):
            unlock(world, room_key)
    for c in chars.values():
        kind = _activity_kind(c)
        if not kind or not privacy_of(kind) or c.get("alive") is False:
            continue
        room_key = c.get("room_id")
        if room_key and lockable_by(c, room_key, world) and not lock_of(world, room_key):
            lock(c, world, why=kind)


def on_room_changed(data, world):
    """Out of the room: the door is unlocked behind them."""
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    old = (data or {}).get("from_room")
    lk = lock_of(world, old) if old else None
    if c and lk and lk.get("by") == c.get("id"):
        unlock(world, old)


# ── navigation: around locked rooms, never into one ────────────────────────────────────────────────────────────────

def locked_local_tiles(c, world, building, floorplan):
    """The local tiles of every room in this building locked against c -- for the indoor planner."""
    held = world.get("room_locks") or {}
    if not held:
        return set()
    out = set()
    bid = building.get("id")
    for room in floorplan.get("rooms") or []:
        key = f"{bid}:{room.get('id')}"
        if key in held and locked_against(c, world, key):
            out.update((int(t["x"]), int(t["y"])) for t in room.get("tiles") or [])
    return out


# ── who is home ────────────────────────────────────────────────────────────────────────────────────────────────────

def home_building(world, c):
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    return hh.get("home_id")


def at_home(world, c):
    home = home_building(world, c)
    return bool(home) and c.get("building_id") == home


def who_is_home(world, c):
    """Everyone else inside c's home right now (household or not), as character dicts."""
    home = home_building(world, c)
    if not home:
        return []
    return [o for o in (world.get("characters") or {}).values()
            if o.get("id") != c.get("id") and o.get("alive", True) and o.get("building_id") == home
            and not o.get("off_grid") and not o.get("is_offscreen")]


def home_alone(world, c):
    """At home, and nobody else is."""
    return at_home(world, c) and not who_is_home(world, c)


def home_context(c, world):
    """A line for their prompt: home alone, or who else is home."""
    if not at_home(world, c):
        return None
    others = who_is_home(world, c)
    if not others:
        return ["You're home alone right now -- nobody else is in the house."]
    names = [(o.get("name") or o["id"]).split(" ")[0] for o in others[:6]]
    return [f"Also home right now: {', '.join(names)}{' and others' if len(others) > 6 else ''}."]


_scheduler.register_recurring(OWNER, sweep, SWEEP_EVERY, offset=0)
try:
    from core.event_bus import subscribe as _subscribe
    _subscribe("character.room_changed", on_room_changed)
except Exception as _exc:                                 # noqa: BLE001
    print(f"[privacy] subscribe: {_exc!r}")
