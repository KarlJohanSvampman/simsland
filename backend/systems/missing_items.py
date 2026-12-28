"""
systems/missing_items.py -- something of theirs is gone (the user, 2026-12-15: "missing items should result in a character
first of all searching the house and then asking around if anybody saw it, finally they should report it to the police,
either on phone or at the station").

Where they put things down is remembered (c["_left_items"], from personal_items.drop_item / place_item / putting down a
stack). When they're back near the spot and it isn't there -- and it isn't on them -- a case opens:

  c["missing_items"][item_id] = {"item_id", "name", "value", "since", "stage", "where", "rooms", "visited", "asked",
                                 "suspect_id", "incident_id", "report_id", "how", "closed_reason"}

  search   they go through the rooms of the house (ROOM_LINGER_S in each) looking for it; there -> picked up, closed
  ask      everyone awake in the building is asked "have you seen my ...?": whoever took it mostly lies (an honest one may
           own up and hand it back), whoever saw it taken says so (unless they cover for someone close) -- a suspect
  report   worth reporting (REPORT_MIN_VALUE, or a phone / wallet / keys): by phone if theirs works -- a call to the
           police, who come and take statements (systems/emergency.py, police_report.py) -- or in person at the station
           (off-grid trip; the report is written there); else they let it go
  reported the case stays open (the Emergencies tab) until it turns up or the police close it

Everything goes on the record: memories, the theft incident (type "theft", the suspect as offender), the police report.
"""

import random

from core import scheduler
from systems.build_up import leans

OWNER = "missing_items"
SWEEP_S = 15
NOTICE_TILES = 3
ROOM_LINGER_S = 20
SEARCH_MAX_S = 15 * 60
REPORT_MIN_VALUE = 30
ALWAYS_REPORT = ("phone", "wallet", "key", "keys", "laptop", "jewelry")
STATION_MINUTES = 60
CONFESS = {"honest": 0.25, "trustworthy": 0.2, "empathetic": 0.1, "compassionate": 0.1}
COVER = 0.35                # a witness close to the thief keeps quiet


def _traits(c):
    return {str(t).lower() for t in list(c.get("traits") or []) + list(c.get("personality_traits") or [])}


def _name(item):
    return item.get("name") or str(item.get("template_id") or "something").replace("_", " ")


def _first(c):
    return str(c.get("first_name") or c.get("name") or "someone").split(" ")[0]


def _awake(o):
    return not o.get("off_grid") and o.get("alive") is not False and (o.get("activity") or {}).get("type") not in ("sleep", "nap")


# ── where things were put down ───────────────────────────────────────────────────────────────────────────────────────

def note_left(c, item, world):
    """personal_items.drop_item / place_item, a stack put down: remember where."""
    if not c or not item or not item.get("id"):
        return
    try:
        from systems.spying import _room
        room = _room(world, c)
    except Exception:                                     # noqa: BLE001
        room = c.get("room_id")
    left = c.setdefault("_left_items", {})
    left[item["id"]] = {"x": item.get("x", c.get("x")), "y": item.get("y", c.get("y")),
                        "building_id": c.get("building_id"), "room": room, "tick": world.get("tick", 0),
                        "name": _name(item)}
    if len(left) > 40:
        for k in sorted(left, key=lambda k: left[k].get("tick", 0))[:10]:
            left.pop(k, None)


def _has(c, item_id):
    return any(it.get("id") == item_id for it in c.get("inventory") or [])


def _find_item(world, item_id):
    """(item, where): placed | carried:<char_id> | None."""
    it = (world.get("placed_items") or {}).get(item_id)
    if it:
        return it, "placed"
    for o in (world.get("characters") or {}).values():
        for x in o.get("inventory") or []:
            if x.get("id") == item_id:
                return x, f"carried:{o['id']}"
    return None, None


def _value(item, world):
    try:
        from systems.unguarded import value
        return value(item, world)
    except Exception:                                     # noqa: BLE001
        return 0.0


# ── noticing ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _notice(c, world):
    left = c.get("_left_items") or {}
    for iid, spot in list(left.items()):
        if _has(c, iid):
            left.pop(iid, None)
            continue
        if spot.get("building_id") != c.get("building_id") or \
                abs((c.get("x") or 0) - (spot.get("x") or 0)) + abs((c.get("y") or 0) - (spot.get("y") or 0)) > NOTICE_TILES:
            continue
        it, where = _find_item(world, iid)
        if where == "placed" and abs((it.get("x") or 0) - (spot.get("x") or 0)) + abs((it.get("y") or 0) - (spot.get("y") or 0)) <= 1:
            continue                                      # still where they left it
        left.pop(iid, None)
        if it is None and where is None:
            continue                                      # used up, thrown away: nothing to look for
        open_case(c, world, iid, it, spot)
        return True
    return False


def open_case(c, world, item_id, item, spot):
    cases = c.setdefault("missing_items", {})
    if item_id in cases and cases[item_id].get("stage") not in ("found", "closed"):
        return cases[item_id]
    name = _name(item or {}) if item else spot.get("name") or "something"
    tick = world.get("tick", 0)
    case = cases[item_id] = {"item_id": item_id, "name": name, "value": _value(item or {}, world), "since": tick,
                             "object_type": (item or {}).get("object_type"), "stage": "search", "where": spot,
                             "rooms": [], "visited": [], "asked": [], "suspect_id": None, "incident_id": None,
                             "report_id": None, "how": None, "started_tick": tick, "log": []}
    _log(world, case, f"noticed the {name} was gone from where they'd left it")
    from systems.house_search import _say
    _say(c, world, random.choice([f"Where's my {name}?", f"Hey -- where did my {name} go?",
                                  f"I left my {name} right here..."]), volume="normal")
    try:
        from brain.memory import store_memory
        store_memory(c, f"My {name} is gone from where I left it.", importance=0.5, tags=["missing_item"],
                     tick=tick, source="perception")
    except Exception:                                     # noqa: BLE001
        pass
    _start_search(c, world, case)
    return case


def _log(world, case, text):
    case.setdefault("log", []).append({"tick": world.get("tick", 0), "text": text})
    del case["log"][:-40]


# ── searching ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _start_search(c, world, case):
    from systems.house_search import _rooms_in_order
    case["rooms"] = _rooms_in_order(c, world, c.get("building_id"), (case.get("where") or {}).get("room")) \
        if c.get("building_id") else []
    case["visited"], case["going_to"], case["arrived_tick"] = [], None, None
    case["search_started"] = world.get("tick", 0)
    if not _next_room(c, world, case) and case.get("stage") == "search":
        _to_ask(c, world, case, "nowhere else to look")


def _next_room(c, world, case):
    from systems.room_assignment import room_at
    here = room_at(world, c.get("x", 0), c.get("y", 0))
    for r in case["rooms"]:
        if r in case["visited"]:
            continue
        if r == here:
            case["visited"].append(r)
            if _look_here(c, world, case, r):
                return True
            continue
        from systems.action_router import _route_move
        _route_move(c, world, {"type": "move", "target": f"room:{r}"})
        case["going_to"], case["arrived_tick"] = r, None
        return True
    return False


def _look_here(c, world, case, room):
    """Is it lying in this room? Then it's found, picked up."""
    from systems.room_assignment import room_at
    it = (world.get("placed_items") or {}).get(case["item_id"])
    if not it or it.get("building_id", c.get("building_id")) != c.get("building_id"):
        return False
    if room_at(world, it.get("x", 0), it.get("y", 0)) != room:
        return False
    from systems.personal_items import add_item
    (world.get("placed_items") or {}).pop(it["id"], None)
    it["location"] = "pocket"
    for k in ("x", "y", "placed_by", "placed_at_tick", "on_prop"):
        it.pop(k, None)
    add_item(c, it)
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids={c["id"]}, placed_item_ids={it["id"]})
    except Exception:                                     # noqa: BLE001
        pass
    from systems.house_search import _say, _room_label
    _say(c, world, "There it is.", volume="normal")
    close(c, world, case, f"found it in the {_room_label(world, room)}")
    return True


def _search_step(c, world, case):
    tick = world.get("tick", 0)
    if c.get("off_grid") or tick - case.get("search_started", tick) > SEARCH_MAX_S:
        return _to_ask(c, world, case, "searched long enough")
    if c.get("is_moving"):
        return
    g = case.get("going_to")
    if g and g not in case["visited"]:
        if case.get("arrived_tick") is None:
            case["arrived_tick"] = tick
            return
        if tick - case["arrived_tick"] < ROOM_LINGER_S:
            return
        case["visited"].append(g)
        if _look_here(c, world, case, g):
            return
    if not _next_room(c, world, case):
        _to_ask(c, world, case, "looked everywhere")


def _to_ask(c, world, case, why):
    case["stage"] = "ask"
    _log(world, case, f"searched the house ({why}) -- not there")
    try:
        from brain.memory import store_memory
        store_memory(c, f"I searched the house for my {case['name']} -- it's nowhere.", importance=0.4,
                     tags=["missing_item"], tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


# ── asking around ────────────────────────────────────────────────────────────────────────────────────────────────────

def _saw_it_taken(w, case, owner):
    """A witness's memory of the theft (systems/unguarded.py writes "I saw X take Y's Z.")."""
    for m in reversed(w.get("memories") or []):
        if "theft" in (m.get("tags") or []) and "witness" in (m.get("tags") or []) and case["name"] in (m.get("text") or ""):
            people = [p for p in m.get("people") or [] if p != owner["id"]]
            if people:
                return people[0]
    return None


def answer(world, owner, case, o):
    """What o says when asked; may name a suspect or hand it back. Returns (line, effect)."""
    from systems.house_search import _say
    nm = case["name"]
    if _has(o, case["item_id"]):
        t = _traits(o)
        if leans(sum(CONFESS.get(x, 0) for x in t) + 0.1):
            it = next(x for x in o.get("inventory") or [] if x.get("id") == case["item_id"])
            o["inventory"].remove(it)
            it.pop("stolen_from", None)
            from systems.personal_items import add_item
            add_item(owner, it)
            _say(o, world, "...I took it. I'm sorry. Here.", volume="normal", target=owner["id"])
            close(owner, world, case, f"{o.get('name')} owned up and gave it back")
            from brain.relationships import ensure_relationship
            r = ensure_relationship(owner, o["id"])
            r["trust"] = max(-100, (r.get("trust") or 0) - 10)
            return "confessed", o["id"]
        _say(o, world, random.choice(["No, haven't seen it.", "Nope. No idea.", f"Your {nm}? No."]), volume="normal",
             target=owner["id"])
        try:
            from systems.excuses import _record_lie
            _record_lie(o, world, owner["id"], f"said they hadn't seen {owner.get('name')}'s {nm} (they took it)")
        except Exception:                                 # noqa: BLE001
            pass
        return "lied", None
    thief = _saw_it_taken(o, case, owner)
    if thief:
        close_to = float(((o.get("relationships") or {}).get(thief) or {}).get("closeness", 0) or 0) > 60
        if close_to:
            _say(o, world, "No... sorry.", volume="normal", target=owner["id"])
            return "covered", None
        tname = _first((world.get("characters") or {}).get(thief) or {})
        _say(o, world, f"I saw {tname} take it.", volume="normal", target=owner["id"])
        return "named", thief
    _say(o, world, random.choice(["No, sorry.", "Haven't seen it, sorry.", "No -- did you check the kitchen?"]),
         volume="normal", target=owner["id"])
    return "no", None


def _ask_step(c, world, case):
    from systems.house_search import _say
    chars = world.get("characters") or {}
    people = [o for o in chars.values() if o.get("id") != c["id"] and _awake(o) and not o.get("is_workplace_npc")
              and o.get("building_id") == c.get("building_id") and o["id"] not in case["asked"]]
    if not people:
        return _to_report(c, world, case)
    o = min(people, key=lambda o: abs((o.get("x") or 0) - (c.get("x") or 0)) + abs((o.get("y") or 0) - (c.get("y") or 0)))
    case["asked"].append(o["id"])
    _say(c, world, f"{_first(o)}, have you seen my {case['name']}?", volume="normal", target=o["id"])
    said, who = answer(world, c, case, o)
    _log(world, case, f"asked {o.get('name')}: {said}" + (f" -- {chars.get(who, {}).get('name')}" if who and said == "named" else ""))
    if said == "named" and who:
        case["suspect_id"] = who
        try:
            from brain.memory import store_memory
            store_memory(c, f"{o.get('name')} saw {chars.get(who, {}).get('name')} take my {case['name']}.", importance=0.6,
                         tags=["missing_item", "theft"], people=[who, o["id"]], tick=world.get("tick", 0), source="told")
            from brain.relationships import ensure_relationship
            r = ensure_relationship(c, who)
            r["trust"] = max(-100, (r.get("trust") or 0) - 20)
            r["resentment"] = min(100, (r.get("resentment") or 0) + 20)
        except Exception:                                 # noqa: BLE001
            pass


# ── reporting ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _worth_reporting(case):
    ot = str(case.get("object_type") or case.get("name") or "").lower()
    return case.get("value", 0) >= REPORT_MIN_VALUE or any(k in ot or k in case["name"].lower() for k in ALWAYS_REPORT)


def _theft_incident(world, c, case):
    import uuid
    from core.event_bus import emit
    inc = {"id": f"inc_{uuid.uuid4().hex[:6]}", "type": "theft", "victim_id": c["id"],
           "offender_id": case.get("suspect_id"), "participants": [c["id"]] + ([case["suspect_id"]] if case.get("suspect_id") else []),
           "location": {"x": c.get("x"), "y": c.get("y")}, "reported": True, "tick": world.get("tick", 0),
           "caller_id": c["id"], "topic": f"the missing {case['name']}", "item_id": case["item_id"],
           "item_name": case["name"], "item_value": case.get("value")}
    world.setdefault("incidents", []).append(inc)
    emit("incident_created", {"incident_id": inc["id"], "type": "theft"})
    case["incident_id"] = inc["id"]
    return inc


def _to_report(c, world, case):
    tick = world.get("tick", 0)
    if not _worth_reporting(case):
        return close(c, world, case, "not worth reporting -- let it go")
    from systems.personal_items import get_phone, phone_is_usable
    sus = (world.get("characters") or {}).get(case.get("suspect_id")) or {}
    what = f"My {case['name']} has been stolen" + (f" -- I think {sus.get('name')} took it" if sus else "") + "."
    inc = _theft_incident(world, c, case)
    case["stage"] = "reported"
    from systems.investigations import open_investigation
    open_investigation(world, inc)
    if get_phone(c) and phone_is_usable(c):
        from systems.emergency import create_911_call
        call = create_911_call(world, c, "police", what, incident_id=inc["id"])
        case["how"], case["call_id"] = "phone", call["id"]
        _log(world, case, "called the police: " + what)
    else:
        case["how"] = "station"
        from systems.police_report import _write
        rep = _write(world, inc, None)
        case["report_id"] = rep["id"] if rep else None
        _log(world, case, "went to the police station to report it: " + what)
        try:
            from systems.offgrid import send_offgrid
            send_offgrid(c, world, "police_station", STATION_MINUTES)
        except Exception as exc:                          # noqa: BLE001
            print(f"[missing_items] station: {exc!r}")
    try:
        from brain.memory import store_memory
        store_memory(c, f"I reported my {case['name']} stolen to the police" + (" by phone." if case["how"] == "phone" else
                     " at the station."), importance=0.55, tags=["missing_item", "police"], tick=tick, source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def close(c, world, case, reason):
    case["stage"] = "found" if any(w in reason for w in ("found", "gave it back", "back")) else "closed"
    case["closed_reason"] = reason
    case["closed_tick"] = world.get("tick", 0)
    _log(world, case, reason)
    try:
        from brain.memory import store_memory
        store_memory(c, f"My {case['name']}: {reason}.", importance=0.35, tags=["missing_item"],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def open_cases(c):
    return [k for k in (c.get("missing_items") or {}).values() if k.get("stage") not in ("found", "closed")]


# ── the sweep ────────────────────────────────────────────────────────────────────────────────────────────────────────

def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("is_workplace_npc") or not _awake(c):
            continue
        if not c.get("_left_items") and not open_cases(c):
            continue
        for case in open_cases(c):
            if _has(c, case["item_id"]):
                close(c, world, case, "found it -- it's back")
                continue
            if case["stage"] == "search":
                _search_step(c, world, case)
            elif case["stage"] == "ask":
                _ask_step(c, world, case)
            break                                         # one case at a time
        else:
            if c.get("building_id"):
                _notice(c, world)


scheduler.register_recurring(OWNER, sweep, SWEEP_S, 11)
