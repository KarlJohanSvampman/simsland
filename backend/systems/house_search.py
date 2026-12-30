"""
systems/house_search.py -- looking for someone at home: go room to room calling their name, before asking anyone.

The user, 2026-12-15: "will the sims store last sighting of various people and look up where they saw a person last or
will they always just ask where a person is? ... if that was in their own home and the observer haven't left the house in
between I want them to search the house for the person they're looking for to see if they are still around before
asking anybody else, and while they search the house they can yell the name of the person they're looking for".

THE SIGHTINGS LIST is c["last_seen"] (systems/spotted.py, every look around): for each person they've seen,
{"room_id", "building_id", "x", "y", "tick"} -- where and when they last saw them. Added here:
  "heard": True             they answered a call ("In the kitchen!") rather than being seen
  "searched_tick"           the house was searched for them since and they weren't found
and c["_left_building"] = {building_id: tick} -- when they last walked out of each building (sim_loop's
character.building_changed), so "haven't left the house since" can be answered.

SHOULD THEY SEARCH (should_search): they're at home, the person was last seen in this same home, they haven't left it
since, it hasn't already been searched since that sighting, and the person isn't in view.

THE SEARCH (start / step, every few seconds):
  - rooms of the house in order: where they last saw them first, then nearest first; walk into each
  - every YELL_EVERY_S, call out ("Pamela?", "Pamela! Where are you?") -- loud: it carries through the house
    (systems/conversation_reach.py::check_pair at a yell). If the person hears it, is awake and in the house, they answer
    ("In the bedroom!") -- the searcher now knows where (a "heard" sighting) and walks to them
  - in view: found ("There you are.") -- walk over; whatever they wanted them for carries on
  - every room done, or SEARCH_MAX_S up: not here. searched_tick is set, and they CALL or TEXT the person straight away
    (systems/reach_out.py); asking around (systems/whereabouts.py) comes after that.

Who starts one: a walk to someone they can't see (systems/action_router.py::_route_move -- the plans' "go to them" and
the model's "move | Pamela"), asking a passer-by where someone is (whereabouts.py), and calling them (reach_out.py).
"""

import random

from core import scheduler as _scheduler

OWNER = "house_search"
STEP_S = 5
YELL_EVERY_S = 20
SEARCH_MAX_S = 10 * 60
ROOM_LINGER_S = 4             # a look round each room on arrival
HEARD_VALID_S = 15 * 60       # an answer to a call tells them where for this long
FOUND_VALID_S = 15 * 60       # found (seen, or they called back): no new search for them for this long
WAIT_FOR_CALLER_S = 90        # whoever answered stays put this long for the caller to come

YELLS = ["{n}?", "{n}! Where are you?", "{n}, are you home?", "Hello? {n}?", "{n}!"]
ANSWERS = ["In the {room}!", "I'm in the {room}!", "Here -- in the {room}.", "{room}!", "Yeah? I'm in the {room}."]


def _home_buildings(c, world):
    from systems.spotted import _home_buildings as hb
    return hb(c, world)


def _here(c):
    return c.get("_in_building") or c.get("building_id")


def _visible(c, tid):
    return any(p.get("id") == tid for p in (c.get("perception") or {}).get("visible_people") or [])


LOOKING_FOR_S = 30 * 60


def looking_for(c, world, other_id):
    """Was c just trying to find / reach other_id? -- searching the house for them, calling their name, ringing or
    texting them, asking around for them. Then when other_id turns up and speaks to c, c is glad to see them: "There
    you are!" -- never "What is it? I'm busy" (the user, 2026-12-15)."""
    if not other_id:
        return False
    tick = world.get("tick", 0)
    if (c.get("_house_search") or {}).get("target") == other_id:
        return True
    lf = c.get("_looking_for") or {}
    if lf.get("id") == other_id and tick - lf.get("tick", -10 ** 9) < LOOKING_FOR_S:
        return True
    return tick - (c.get("_reached_out") or {}).get(other_id, -10 ** 9) < LOOKING_FOR_S


def note_looking(c, world, other_id):
    c["_looking_for"] = {"id": other_id, "tick": world.get("tick", 0)}


def note_left(c, world, building_id):
    """sim_loop's character.building_changed: they walked out of building_id."""
    if building_id:
        c.setdefault("_left_building", {})[building_id] = world.get("tick", 0)


def found_lately(c, world, tid):
    """They looked for tid and found them a short while ago. Live (2026-12-26): Daniel found Pamela, set off to the
    kitchen, and called for her again the moment she was out of sight -- every thirty seconds, for an hour (seeing her
    replaced the "heard" sighting that would have stopped it)."""
    return world.get("tick", 0) - (c.get("_found_at") or {}).get(tid, -10 ** 9) < FOUND_VALID_S


def should_search(c, world, tid):
    if found_lately(c, world, tid):
        return False
    if not tid or tid == c.get("id") or c.get("_house_search") or c.get("off_grid") or _visible(c, tid):
        return False
    t = (world.get("characters") or {}).get(tid) or {}
    if (t.get("_house_search") or {}).get("target") == c.get("id"):
        return False                                       # they're looking for c already: c answers, not a 2nd search
    here = _here(c)
    if not here or here not in _home_buildings(c, world):
        return False
    seen = (c.get("last_seen") or {}).get(tid)
    if not seen or seen.get("building_id") != here:
        return False
    if (c.get("_left_building") or {}).get(here, -1) > seen.get("tick", 0):
        return False                                       # went out since: no telling
    if seen.get("heard") and world.get("tick", 0) - seen.get("tick", 0) < HEARD_VALID_S:
        # they just answered ("I'm in the restroom!"): they know where -- no new search. Live (2026-12-15): Pamela
        # yelled "Daniel!" every second and he answered every time: each walk to him started the search over
        return False
    return not (seen.get("searched_tick") or -1) >= seen.get("tick", 0)


def _rooms_in_order(c, world, building_id, first_room):
    from systems.room_targets import _building_and_rooms, _world_point
    building, rooms = _building_and_rooms(world, building_id)
    if not rooms:
        return []
    cx, cy = c.get("x", 0), c.get("y", 0)

    def dist(r):
        wx, wy = _world_point(building, r)
        return (wx - cx) ** 2 + (wy - cy) ** 2
    order = sorted(rooms, key=dist)
    first = (first_room or "").split(":", 1)[-1]
    order.sort(key=lambda r: r.get("id") != first)          # stable: last-seen room first
    return [f"{building_id}:{r['id']}" for r in order]


def start(c, world, tid, why=""):
    """Start looking for tid in this house. Returns True if a search began."""
    if not should_search(c, world, tid):
        return False
    seen = c["last_seen"][tid]
    rooms = _rooms_in_order(c, world, _here(c), seen.get("room_id"))
    if not rooms:
        return False
    tick = world.get("tick", 0)
    note_looking(c, world, tid)
    c["_house_search"] = {"target": tid, "rooms": rooms, "visited": [], "started": tick, "last_yell": -10 ** 9,
                          "why": why, "arrived_tick": None}
    if c.get("activity"):
        from systems.occupancy import interrupt_activity
        o = (world.get("characters") or {}).get(tid) or {}
        interrupt_activity(c, world, reason=f"to look for {o.get('first_name') or o.get('name', 'someone')}")
    _yell(c, world)
    _next_room(c, world)
    return True


def _say(c, world, text, volume="high", target=None):
    """Called out: a speech bubble, loud (not fire_incidental -- the same "Pamela?" twice would be dropped as a repeat)."""
    tick = world.get("tick", 0)
    c["current_speech"] = {"utterance": text, "speech_act": "call_out", "topic": "incidental", "target": target,
                           "volume": volume, "expires_at_tick": tick + 12, "incidental": True}
    c.setdefault("speech_log", []).append({"tick": tick, "utterance": text, "target": target, "type": "call_out"})
    c["speech_log"] = c["speech_log"][-20:]


def _room_label(world, room_runtime_id):
    from systems.room_targets import _building_and_rooms
    if not room_runtime_id or ":" not in room_runtime_id:
        return "here"
    bid, rid = room_runtime_id.split(":", 1)
    _, rooms = _building_and_rooms(world, bid)
    r = next((r for r in rooms if r.get("id") == rid), None)
    return str((r or {}).get("type") or rid).replace("_", " ")


def _yell(c, world, rng=random):
    s = c["_house_search"]
    o = (world.get("characters") or {}).get(s["target"]) or {}
    name = o.get("first_name") or (o.get("name") or "").split(" ")[0] or "Hello"
    line = rng.choice(YELLS).format(n=name)
    note_looking(c, world, s["target"])
    if o:
        from systems.pestering import note as _pester     # called for again and again: it boils over
        _pester(world, c, o, "calling their name")
    _say(c, world, line)
    s["last_yell"] = world.get("tick", 0)
    try:                                                 # others in the house hear it too
        from brain.perception import emit_ambient_sound
        emit_ambient_sound(world, c.get("x", 0), c.get("y", 0), f'{c.get("first_name") or c.get("name", "someone")} '
                           f'calling "{line}"', volume="high", consider=False)
    except Exception:                                    # noqa: BLE001
        pass
    # Do they hear it -- and answer?
    if not o or o.get("off_grid") or (o.get("activity") or {}).get("type") in ("sleep", "nap"):
        return False
    if (o.get("_in_building") or o.get("building_id")) != _here(c):
        return False
    try:
        heard = _carries(world, c, o)
    except Exception:                                    # noqa: BLE001
        heard = False
    if not heard:
        return False
    from systems.room_assignment import room_at
    room = room_at(world, o.get("x", 0), o.get("y", 0))
    _say(o, world, rng.choice(ANSWERS).format(room=_room_label(world, room)), volume="high", target=c["id"])
    c.setdefault("last_seen", {})[o["id"]] = {"room_id": room, "building_id": _here(c), "x": o.get("x"),
                                              "y": o.get("y"), "tick": world.get("tick", 0), "heard": True}
    _answered(o, c, world)
    _found(c, world, o, heard=True)
    return True


def _answered(o, c, world):
    """o just called back to c ("I'm in the kitchen!"): o heard where c is too, stops any search of their own for c, and
    -- if free -- waits there for c to come, rather than both setting off and missing each other (live 2026-12-15:
    Pamela and Daniel each looking for the other, calling back and forth for ages)."""
    from systems.room_assignment import room_at
    o.setdefault("last_seen", {})[c["id"]] = {"room_id": room_at(world, c.get("x", 0), c.get("y", 0)),
                                              "building_id": _here(c), "x": c.get("x"), "y": c.get("y"),
                                              "tick": world.get("tick", 0), "heard": True}
    if (o.get("_house_search") or {}).get("target") == c["id"]:
        o.pop("_house_search", None)
    a = o.get("activity")
    free = not a or a.get("filler") or a.get("type") in ("wait", "idle")
    try:
        from systems.privacy import room_kind, BATHROOM_KINDS
        in_bathroom = room_kind(o.get("room_id")) in BATHROOM_KINDS
    except Exception:                                     # noqa: BLE001
        in_bathroom = False
    if free and in_bathroom:
        # nobody can come in to them there (a bathroom is shut while anyone is inside): they come out to the caller.
        # Live (2026-12-15): Alexander waited in the bathroom for Christopher, Christopher waited at its door.
        try:
            from systems.action_router import _route_move
            o.pop("activity", None)
            _route_move(o, world, {"type": "move", "target": c["id"], "_found": True})
        except Exception as exc:                         # noqa: BLE001
            print(f"[house_search] come out: {exc!r}")
        return
    if free:
        try:
            from systems.action_router import _route_wait
            o.pop("activity", None)
            _route_wait(o, world, {"type": "wait", "waiting_for": {"kind": "person", "ref": c["id"]}})
            act = o.get("activity")
            if act:
                act["duration"] = WAIT_FOR_CALLER_S
                act["reason"] = f"waiting for {c.get('first_name') or c.get('name', 'them')} to come"
        except Exception as exc:                         # noqa: BLE001
            print(f"[house_search] wait: {exc!r}")


def _carries(world, c, o):
    """A yell reaches them: perception's own muffled-distance test (brain/perception.py), walls included."""
    from brain.perception import volume_range, sound_modifier
    d = abs(c.get("x", 0) - o.get("x", 0)) + abs(c.get("y", 0) - o.get("y", 0))
    return d / max(1e-6, sound_modifier(o, c, "high")) <= volume_range(o, "high")


def _found(c, world, o, heard=False):
    c.pop("_house_search", None)
    c.setdefault("_found_at", {})[o["id"]] = world.get("tick", 0)
    for i in [i for i in c.get("active_intentions") or [] if i.get("type") == "call_person"
              and i.get("target_id") == o["id"]]:
        c["active_intentions"].remove(i)                   # meant to call them: here they are
        try:
            from brain.intention_history import mark
            mark(c, world, "call_person", "done", f"found {o.get('name', 'them')}")
        except Exception:                                  # noqa: BLE001
            pass
    if not heard:
        _say(c, world, random.choice(["There you are.", f"Oh -- there you are, {o.get('first_name') or ''}.".replace(" ,", ",")]),
             volume="normal", target=o["id"])
    from systems.action_router import _route_move
    _route_move(c, world, {"type": "move", "target": o["id"], "_found": True})


def _give_up(c, world):
    s = c.pop("_house_search", None) or {}
    tid = s.get("target")
    seen = (c.get("last_seen") or {}).get(tid)
    if seen is not None:
        seen["searched_tick"] = world.get("tick", 0)
    o = (world.get("characters") or {}).get(tid) or {}
    name = o.get("first_name") or o.get("name") or "them"
    # Not here: call or text them first, before asking anyone (the user, 2026-12-15)
    called = None
    try:
        from systems.reach_out import reach_out, medium_for
        if o and o.get("alive") is not False:
            medium = medium_for(c, o, world, 0.7)
            if reach_out(c, o, world, medium, "they weren't in the house"):
                called = medium
    except Exception as exc:                             # noqa: BLE001
        print(f"[house_search] reach out: {exc!r}")
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"You looked all through the house for {name} -- they're not here. "
        + (f"You {'called' if called == 'call' else 'texted'} them." if called else
           "You could call or text them, or ask someone."))
    try:
        from brain.memory import store_memory
        store_memory(c, f"I searched the house for {name}; they weren't home.", importance=0.2, tags=["looking_for"],
                     tick=world.get("tick", 0), source="internal", people=[tid] if tid else None)
    except Exception:                                    # noqa: BLE001
        pass
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "search_over")


def _next_room(c, world):
    s = c["_house_search"]
    from systems.room_assignment import room_at
    here = room_at(world, c.get("x", 0), c.get("y", 0))
    for r in s["rooms"]:
        if r in s["visited"]:
            continue
        if r == here:
            s["visited"].append(r)
            continue
        from systems.action_router import _route_move
        _route_move(c, world, {"type": "move", "target": f"room:{r}"})
        s["going_to"] = r
        s["arrived_tick"] = None
        return True
    return False


def step(c, world):
    s = c.get("_house_search")
    if not s:
        return
    tick = world.get("tick", 0)
    o = (world.get("characters") or {}).get(s["target"])
    if not o or c.get("off_grid") or _here(c) not in _home_buildings(c, world):
        c.pop("_house_search", None)
        return
    if _visible(c, o["id"]):
        _found(c, world, o)
        return
    if tick - s["last_yell"] >= YELL_EVERY_S and _yell(c, world):
        return
    if tick - s["started"] >= SEARCH_MAX_S:
        _give_up(c, world)
        return
    if c.get("is_moving"):
        return
    # arrived in a room (or the walk couldn't go): a look round, then on
    if s.get("going_to") and s["going_to"] not in s["visited"]:
        if s.get("arrived_tick") is None:
            s["arrived_tick"] = tick
            return
        if tick - s["arrived_tick"] < ROOM_LINGER_S:
            return
        s["visited"].append(s["going_to"])
    if not _next_room(c, world):
        _give_up(c, world)


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("_house_search"):
            try:
                step(c, world)
            except Exception as exc:                     # noqa: BLE001
                print(f"[house_search] {c.get('id')}: {exc!r}")
                c.pop("_house_search", None)


_scheduler.register_recurring(OWNER, sweep, STEP_S, 2)
