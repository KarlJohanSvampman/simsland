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

BATHROOMS, ALWAYS (the user, 2026-12-15: "I want the door to always be locked when someone is inside the room, that
person will have to let people in or not when they knock, but until then they wait outside the room ... can we put some
doors in?"):
  * a bathroom is locked whenever anyone is in it -- whatever they're doing (the sink too), not only the toilet or a
    shower; it stays locked while anyone is left inside and is unlocked when the last one leaves
  * nobody walks in, partners included: they're stopped at the door and KNOCK (stop_at_door). Whoever is inside
    answers (answer_knock): their partner and a parent coming to help their own small child are let in ("Come in"),
    unless it's something that needs being alone; anyone else gets "Occupied!" / "Just a minute!" and waits outside.
    Let in: world["room_passes"][room][who] for PASS_S.
  * the DOOR: each home bathroom has one, in the doorway (ensure_doors): a placed item the map draws as a door, red
    while it's locked.
"""

from core import scheduler as _scheduler

OWNER = "privacy"
SWEEP_EVERY = 2
MAX_LOCK_S = 2 * 3600
PASS_S = 10 * 60
DONE_IN_THERE_S = 10          # nothing left to do in the bathroom for this long: out they go
JUST_CAME_IN_S = 90           # ... but someone who hasn't done anything in there yet gets time to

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


DND_WHY = {"asleep": "asleep", "bathroom": "in the bathroom", "private": "busy with something private",
           "work_call": "on a work call"}


def do_not_disturb(o, world=None):
    """Why someone isn't to be disturbed, or None (the user, 2026-12-16: "a DO NOT DISTURB thing on each described
    person ... and we could use that also for restroom -- unless they've got an urgent need to go").
    "asleep" | "bathroom" | "work_call" | "private"."""
    act = o.get("activity") or {}
    t = _activity_kind(o)
    if act.get("type") in ("sleep", "nap", "take_nap") or t in ("sleep", "nap", "take_nap"):
        return "asleep"
    if t in ("work_video_call", "work_phone_call"):
        return "work_call"
    if t in PREFERRED or (room_kind(o.get("room_id") or "") in BATHROOM_KINDS and t not in (None, "wait", "move")):
        return "bathroom"
    if t in REQUIRED:
        return "private"
    return None


def dnd_label(o, world=None):
    why = do_not_disturb(o, world)
    return f"DO NOT DISTURB ({DND_WHY[why]})" if why else None


def _present(o):
    """Really there. Someone who has left on a trip keeps the room they were last in: live (2026-12-26) Rachel, out
    shopping, still held the bathroom, answered "Occupied!" to every knock, and Pamela couldn't go for an hour."""
    return bool(o.get("alive", True)) and not o.get("off_grid")


def others_in_room(world, c, room_key):
    return [o for o in (world.get("characters") or {}).values()
            if o.get("id") != c.get("id") and _present(o) and o.get("room_id") == room_key]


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
    if has_pass(c, world, room_key):
        return False                                      # knocked and was let in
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
    if has_pass(c, world, room_key):
        return False                                      # knocked and was let in
    if world.get("room_locks") and locked_against(c, world, room_key):
        return True
    if room_kind(room_key) not in BATHROOM_KINDS:
        return False
    return bool(others_in_room(world, c, room_key))       # someone's in there: knock first


def has_pass(c, world, room_key):
    until = ((world.get("room_passes") or {}).get(room_key) or {}).get(c.get("id"))
    return bool(until) and world.get("tick", 0) < until


URGENT_TO_GO = 70


def _needs_to_go(c):
    """Bladder or bowels urgent (systems/body.py: 100 = urgent): a reason to knock on an occupied bathroom."""
    body = c.get("body") or {}
    try:
        return max(float(body.get("bladder") or 0), float(body.get("bowels") or 0)) >= URGENT_TO_GO
    except (TypeError, ValueError):
        return False


def answer_knock(c, world, room_key):
    """c knocked: whoever is in there answers. Their partner, or a parent come to help their own small child, is let
    in -- unless what they're doing needs being alone; anyone else waits. Returns True if let in."""
    inside = [o for o in others_in_room(world, c, room_key) if o.get("alive", True)]
    if not inside:
        return True
    o = (lambda h: next((x for x in inside if x.get("id") == h), inside[0]))((lock_of(world, room_key) or {}).get("by"))
    if room_kind(room_key) in BATHROOM_KINDS and not _needs_to_go(c) and not _partners(c, o) \
            and not _young_child_of(c, o) and not _young_child_of(o, c):
        # Do not disturb (the user, 2026-12-16) -- unless they've an urgent need to go themselves: no knock, they wait
        first = o.get("first_name") or (o.get("name") or "someone").split(" ")[0]
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"{first} is in the bathroom. Leave them be -- wait till they come out, unless you urgently need to go.")
        return False
    try:
        from systems.pestering import note as _pester     # knocking again and again: it boils over
        _pester(world, c, o, "knocking on the door")
    except Exception:                                     # noqa: BLE001
        pass
    alone = privacy_of(_activity_kind(o)) == "required"
    let_in = not alone and all(_partners(c, x) or _young_child_of(c, x) for x in inside)
    try:
        from systems.incidental_speech import fire_incidental
        import random as _r
        line = (_r.choice(["Come in.", "It's open -- come in.", "Yeah, come in."]) if let_in else
                _r.choice(["Occupied!", "Just a minute!", "Someone's in here!", "Give me a minute!", "Busy -- hang on!"]))
        fire_incidental(o, "statement", line, world, target_id=c.get("id"))
    except Exception:                                     # noqa: BLE001
        pass
    if let_in:
        world.setdefault("room_passes", {}).setdefault(room_key, {})[c["id"]] = world.get("tick", 0) + PASS_S
        _log(c, world, f"knocked on the {room_kind(room_key).replace('_', ' ')} door and was let in")
    return let_in


def stop_at_door(c, world, room_key):
    """Stopped outside a closed room: knock -- let in, or wait a little before thinking again."""
    if room_kind(room_key) in BATHROOM_KINDS and answer_knock(c, world, room_key):
        return False                                      # let in: carry on in
    c["route"] = []
    c["route_segment_index"] = 0
    c["path_index"] = 0
    c["is_moving"] = False
    c["animation_state"] = "idle"
    tick = world.get("tick", 0)
    c["activity"] = {"type": "wait", "phase": "using", "phase_started_tick": tick, "duration": 45,
                     "reason": f"the {room_kind(room_key).replace('_', ' ')} is occupied", "state": {"door_of": room_key}}
    _log(c, world, f"knocked on the {room_kind(room_key).replace('_', ' ')} door -- someone's in there")
    return True


# ── locks ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def locks(world):
    return world.setdefault("room_locks", {})


def lock_of(world, room_key):
    return (world.get("room_locks") or {}).get(room_key)


def locked_against(c, world, room_key):
    """The room is locked, by someone else, and c isn't already inside it."""
    lk = lock_of(world, room_key)
    return bool(lk) and lk.get("by") != c.get("id") and c.get("room_id") != room_key and not has_pass(c, world, room_key)


def lock(c, world, why=None):
    """c locks the room they're in, from inside. True if it's locked by them now."""
    room_key = c.get("room_id")
    if not room_key or not lockable_by(c, room_key, world):
        return False
    held = lock_of(world, room_key)
    if held:
        return held.get("by") == c["id"]
    if others_in_room(world, c, room_key) and room_kind(room_key) not in BATHROOM_KINDS:
        return False                                      # nobody gets locked in with someone (a bathroom: let in)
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
    occupied = {}
    for o in chars.values():
        rk = o.get("room_id")
        if rk and _present(o) and room_kind(rk) in BATHROOM_KINDS:
            occupied.setdefault(rk, []).append(o)
    for room_key, lk in list((world.get("room_locks") or {}).items()):
        c = chars.get(lk.get("by"))
        if room_kind(room_key) in BATHROOM_KINDS:
            left = occupied.get(room_key) or []
            if not left:
                unlock(world, room_key)                   # the last one out
            elif c not in left:
                lk["by"] = left[0]["id"]                  # still someone inside: still locked
            continue
        if (not c or not _present(c) or c.get("room_id") != room_key or not privacy_of(_activity_kind(c))
                or tick - (lk.get("since") or tick) > MAX_LOCK_S):
            unlock(world, room_key)
    for room_key, people in occupied.items():             # a bathroom with anyone in it is locked
        if not lock_of(world, room_key):
            locks(world)[room_key] = {"by": people[0]["id"], "since": tick, "why": _activity_kind(people[0]) or "in there"}
            _log(people[0], world, f"locked the {room_kind(room_key).replace('_', ' ')} door")
    for room_key in list((world.get("room_passes") or {}).keys()):
        passes = world["room_passes"][room_key]
        for cid in [k for k, until in passes.items() if until <= tick]:
            passes.pop(cid, None)
        if not passes or not lock_of(world, room_key):
            world["room_passes"].pop(room_key, None)
    _leave_when_done(world, occupied)
    _sync_doors(world)
    for c in chars.values():
        kind = _activity_kind(c)
        if not kind or not privacy_of(kind) or not _present(c):
            continue
        room_key = c.get("room_id")
        if room_key and lockable_by(c, room_key, world) and not lock_of(world, room_key):
            lock(c, world, why=kind)


def _done_in_there(o, world):
    """Nothing keeping them in the bathroom: no activity (or only standing about, killing time), not walking, not in
    the middle of a conversation."""
    act = o.get("activity") or {}
    if act and not (act.get("filler") or act.get("type") in ("wait", "idle", "browse_phone", "lean_against_wall")):
        return False
    if o.get("is_moving") or o.get("is_workplace_npc") or o.get("in_vehicle"):
        return False
    if o.get("posture") not in (None, "", "standing", "leaning_wall") and not isinstance(o.get("posture"), dict):
        return False                                      # lying, collapsed, sitting: not simply standing about
    from systems.idle_filler import _talking
    return not _talking(o, world)


def _leave_when_done(world, occupied):
    """Finished in the bathroom: out they walk, to the nearest other room, so the next one can go (the user,
    2026-12-26: "make them leave the bathroom when done"). They used to stand there till the AI's next decision."""
    tick = world.get("tick", 0)
    inside = {o["id"] for people in occupied.values() for o in people}
    since = world.setdefault("_bathroom_done", {})
    used = world.setdefault("_bathroom_used", {})         # who has done something in there this time
    for d in (since, used):
        for cid in [k for k in d if k not in inside]:
            d.pop(cid, None)
    for room_key, people in occupied.items():
        for o in people:
            if not _done_in_there(o, world):
                since.pop(o["id"], None)
                if (o.get("activity") or {}).get("phase") in ("using", "finishing"):
                    used[o["id"]] = tick
                continue
            idle = tick - since.setdefault(o["id"], tick)
            if idle < DONE_IN_THERE_S:
                continue
            if idle < JUST_CAME_IN_S and _go_now(o, world, room_key):
                since.pop(o["id"], None)
                continue
            if o["id"] not in used and idle < JUST_CAME_IN_S:
                continue
            since[o["id"]] = tick                         # no way out this time: tried again in a while
            try:
                _walk_out(o, world, room_key)
            except Exception as exc:                      # noqa: BLE001
                print(f"[privacy] leaving {room_key}: {exc!r}")


def _go_now(o, world, room_key):
    """In the bathroom and bursting: they use the toilet, rather than stand there or be walked out. Live 2026-12-26:
    Pamela (bladder 100) walked in when Daniel left the shower and was sent out again 12 seconds later."""
    if not _needs_to_go(o) or others_in_room(world, o, room_key):
        return False
    body = o.get("body") or {}
    kind = "use_toilet_bowels" if (body.get("bowels") or 0) > (body.get("bladder") or 0) else "use_toilet"
    from systems.activities import start_activity
    try:
        return bool(start_activity(o, world, kind))
    except Exception as exc:                              # noqa: BLE001
        print(f"[privacy] toilet: {exc!r}")
        return False


def _walk_out(o, world, room_key):
    from systems.house_search import _rooms_in_order
    from systems.room_targets import room_destination
    from systems.navigation import plan_character_route
    from systems.movement import start_moving
    for rk in _rooms_in_order(o, world, building_of(room_key), None):
        if room_kind(rk) in BATHROOM_KINDS or locked_against(o, world, rk):
            continue
        dest = room_destination(world, f"room:{rk}")
        if not dest:
            continue
        if o.get("posture") == "leaning_wall":
            from systems.posture import set_posture
            set_posture(o, world, "standing")
            o["leaning_wall_id"] = None
        o["activity"] = None
        o["move_target"] = {"x": dest[0], "y": dest[1], "target_id": f"room:{rk}", "target_type": "room"}
        if plan_character_route(world, o, dest[0], dest[1]):
            o["animation_state"] = "walk"
            start_moving(o, world)
            _log(o, world, f"done in the {room_kind(room_key).replace('_', ' ')}: left it")
            return True
        o["move_target"] = None
    return False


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


# ── doors ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

DOOR_PREFIX = "door_"


def _doorways(world, building_id):
    """[(room key, world x, world y, rotation)] -- where each bathroom of this building meets the rest of it: the middle
    of the edge between a bathroom tile and a tile of another room (a hall, a corridor first)."""
    from systems.room_targets import _building_and_rooms
    from systems.transforms import local_to_world
    building, rooms = _building_and_rooms(world, building_id)
    if not building:
        return []
    owner = {}
    for r in rooms:
        for t in r.get("tiles") or []:
            owner[(int(t["x"]), int(t["y"]))] = r
    out = []
    for r in rooms:
        if room_kind(f"x:{r.get('id')}") not in BATHROOM_KINDS:
            continue
        best = None
        for t in r.get("tiles") or []:
            x, y = int(t["x"]), int(t["y"])
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                o = owner.get((x + dx, y + dy))
                if not o or o is r:
                    continue
                rank = 0 if any(k in str(o.get("type") or o.get("id")) for k in ("corridor", "hall")) else 1
                if best is None or rank < best[0]:
                    best = (rank, x, y, dx, dy)
        if best:
            _, x, y, dx, dy = best
            wx, wy = local_to_world(building, x, y)
            wx2, wy2 = local_to_world(building, x + dx, y + dy)
            rot = 1.5708 if wx2 != wx else 0.0            # the panel runs along the wall between the two tiles
            out.append((f"{building_id}:{r['id']}", (wx + wx2) / 2, (wy + wy2) / 2, rot))
    return out


def ensure_doors(world):
    """Every home bathroom has its door (once per building)."""
    done = world.setdefault("_doors_built", [])
    homes = set()
    for hh in (world.get("households") or {}).values():
        homes.update(hh.get("building_ids") or [])
        if hh.get("home_id"):
            homes.add(hh["home_id"])
    items = world.setdefault("placed_items", {})
    for bid in sorted(homes - set(done)):
        try:
            for room_key, x, y, rot in _doorways(world, bid):
                did = DOOR_PREFIX + room_key.replace(":", "_")
                items[did] = {"id": did, "template_id": "interior_door", "name": f"{room_kind(room_key)} door",
                              "object_type": "door", "location": "placed", "x": x, "y": y, "rotation": rot,
                              "building_id": bid, "room_id": room_key, "fixture": True, "door_of": room_key}
                _dirty(world, did)
        except Exception as exc:                          # noqa: BLE001
            print(f"[privacy] doors for {bid}: {exc!r}")
        done.append(bid)


def _entrances(world, building_id):
    """[(entrance key, world x, world y, rotation)] -- where the house meets the outside (systems/building_grid.py)."""
    from systems.room_targets import _building_and_rooms
    from systems.templates import get_floorplan_template
    from systems.transforms import local_to_world
    from systems.building_grid import analyse
    building, _rooms = _building_and_rooms(world, building_id)
    if not building:
        return []
    fp = get_floorplan_template(world, building)
    if not fp:
        return []
    out = []
    for i, e in enumerate(analyse(fp).get("entrances") or []):
        (x, y), (ox, oy) = e["inside"], e["outside"]
        wx, wy = local_to_world(building, x, y)
        wx2, wy2 = local_to_world(building, ox, oy)
        rot = 1.5708 if wx2 != wx else 0.0
        out.append((f"{building_id}:front_{i}", (wx + wx2) / 2, (wy + wy2) / 2, rot))
    return out


def ensure_front_doors(world):
    """Every home's way in has a door (the user, 2026-12-16: "a door on the main entrance of each house like we did with
    the toilet"), and the building a door record, so locking the house (personal_items.lock_home -- which found no door
    on any generated building and so never worked) has something to lock. Drawn red while locked. Self-healing: what's
    missing (a door item, a building's door record) is made again, so it holds whatever is or isn't saved."""
    homes = set()
    for hh in (world.get("households") or {}).values():
        homes.update(hh.get("building_ids") or [])
        if hh.get("home_id"):
            homes.add(hh["home_id"])
    items = world.setdefault("placed_items", {})
    have = {}
    for it in items.values():
        if it.get("front_door_of"):
            have.setdefault(it["front_door_of"], []).append(it)
    tried = world.setdefault("_front_doors_tried", [])
    for b in world.get("buildings") or []:
        bid = b.get("id")
        if bid not in homes:
            continue
        if not have.get(bid) and bid not in tried:
            tried.append(bid)                             # a house with no entrance found isn't retried every pass
            try:
                for key, x, y, rot in _entrances(world, bid):
                    did = DOOR_PREFIX + key.replace(":", "_")
                    items[did] = {"id": did, "template_id": "front_door", "name": "front door", "object_type": "door",
                                  "location": "placed", "x": x, "y": y, "rotation": rot, "building_id": bid,
                                  "fixture": True, "front_door_of": bid}
                    have.setdefault(bid, []).append(items[did])
                    _dirty(world, did)
            except Exception as exc:                      # noqa: BLE001
                print(f"[privacy] front doors for {bid}: {exc!r}")
        for it in have.get(bid) or []:
            if not any(d.get("id") == it["id"] for d in b.get("doors") or []):
                b.setdefault("doors", []).append({"id": it["id"], "home_id": bid, "front": True,
                                                  "locked": it.get("object_type") == "door_locked"})


def _sync_doors(world):
    """A door is drawn locked (red) while its room is locked -- a front door while the house is."""
    if not world.get("_doors_built"):
        ensure_doors(world)
    ensure_front_doors(world)
    held = world.get("room_locks") or {}
    house_locked = {b.get("id"): any(d.get("locked") for d in b.get("doors") or [])
                    for b in world.get("buildings") or [] if b.get("doors")}
    for item in (world.get("placed_items") or {}).values():
        if item.get("front_door_of"):
            want = "door_locked" if house_locked.get(item["front_door_of"]) else "door"
            if item.get("object_type") != want:
                item["object_type"] = want
                _dirty(world, item["id"])
            continue
        room_key = item.get("door_of")
        if not room_key:
            continue
        want = "door_locked" if room_key in held else "door"
        if item.get("object_type") != want:
            item["object_type"] = want
            _dirty(world, item["id"])


def _dirty(world, iid):
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, placed_item_ids={iid})
    except Exception:                                     # noqa: BLE001
        pass
