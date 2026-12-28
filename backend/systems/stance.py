"""
systems/stance.py -- sitting, leaning and standing as something a character does on its own, not only as part of an
activity.

The user (2026-12-10): "sit and relax ought barely to be an activity ... I wish we could have them sit down whenever
and combine that with other activities ... lean against walls when having conversations, the less energy the more
likely they find comfortable positions ... if another character they are conversing with is already sitting that
should increase likelihood that they sit as well, a character that is not sitting down for the conversation might be
told to sit down."

  POSTURE ON ITS OWN -- sit(c, world, seat) walks to a free seat and sits (the existing use_seat step,
    systems/activity_queue.py) and then there is NO activity: they're just seated, with whatever they do next (talk,
    read, phone, think) done from the chair. Nothing to interrupt. lean(c) leans on the nearest wall, also with no
    activity. get_up(c) stands, frees the seat. Starting to walk anywhere gets them up first (systems/movement.py).
  SEATS -- seat_for(c, world, near, radius): the nearest free seat in their building (not a bathroom, not locked, one
    they may use), near a point or a prop -- for "sit and relax by the TV", a seat in view of it, facing it.
  COMFORT -- every SWEEP_S, for whoever is in a conversation in person, or standing idle, and free to (no activity, or
    one you can do from a chair): the chance to sit rises with tiredness, a long conversation, and the person they're
    talking to already sitting; nowhere to sit nearby and tired enough, they lean. Someone sitting in their own home with
    a guest left standing tells them to have a seat -- and the guest mostly does.
"""

from systems.states import mind
import random

from core import scheduler
from systems.build_up import builds

OWNER = "stance"
SWEEP_S = 10
NEAR_SEAT = 4                         # tiles: a seat this close counts for sitting down where they are
VIEW_RADIUS = 8                       # tiles: a seat this close to what they want to look at is "in view"
IDLE_BEFORE_S = 30                    # standing idle this long before comfort kicks in
INVITE_AFTER_S = 40                   # a guest left standing this long is asked to sit
SEATED_STATES = ("sitting_seat", "sitting_floor")
# activities you can carry on with from a chair (or leaning) -- comfort may seat them; nothing interrupts them for it
SEATABLE_ACTIVITIES = {"socialize", "speak", "wait", "read_newspaper", "browse_news", "browse_phone", "phone_call",
                       "phone_answer", "phone_send_text", "phone_check", "phone_read_text", "daydream", "reflect",
                       "journal", "meditate", "hangout", "listen_to_music", "lie_down"}


def _posture(c):
    p = c.get("posture")
    return (p.get("state") or p.get("name")) if isinstance(p, dict) else p


def seated(c):
    return _posture(c) in SEATED_STATES


def _talking_with(c, world):
    """The people they're in an in-person conversation with right now."""
    out = []
    for conv in (world.get("conversations") or {}).values():
        if isinstance(conv, dict) and conv.get("active") and c.get("id") in (conv.get("participants") or []) \
                and (conv.get("medium") or "in_person") == "in_person":
            out += [p for p in conv["participants"] if p != c.get("id")]
    chars = world.get("characters") or {}
    return [chars[p] for p in out if p in chars]


def _conv_of(c, world):
    for conv in (world.get("conversations") or {}).values():
        if isinstance(conv, dict) and conv.get("active") and c.get("id") in (conv.get("participants") or []):
            return conv
    return None


def free_to_settle(c):
    """Standing, still, and doing nothing that pins their body: no activity, or one you can do from a chair."""
    if c.get("alive") is False or c.get("off_grid") or c.get("is_workplace_npc") or c.get("is_moving"):
        return False
    if c.get("in_vehicle") or c.get("vehicle_id") or not c.get("building_id") and not c.get("in_park"):
        return False
    if _posture(c) not in (None, "", "standing") or c.get("leaning_wall_id"):
        return False
    act = c.get("activity") or {}
    return not act or act.get("type") in SEATABLE_ACTIVITIES


def seat_for(c, world, near=None, radius=NEAR_SEAT):
    """(prop, anchor) -- the nearest free seat in their building to `near` (a prop, a character or {"x","y"}; default
    themselves), within radius tiles of it; or None."""
    from systems.idle_filler import nearest_seat, SEAT_USES
    from systems.privacy import prop_room, room_kind, BATHROOM_KINDS, locked_against
    from systems.props import may_use_fixture
    near = near or c
    nx, ny = near.get("x") or 0, near.get("y") or 0
    best, best_d = None, None
    for prop in world.get("props") or []:
        if prop.get("building_id") != c.get("building_id") or (near.get("id") and prop.get("id") == near.get("id")
                                                               and not any(str(a.get("name", "")).startswith("anchor_sit")
                                                                           for a in prop.get("anchors") or [])):
            continue
        d = abs((prop.get("x") or 0) - nx) + abs((prop.get("y") or 0) - ny)
        if d > radius or (best_d is not None and d >= best_d):
            continue
        try:
            room = prop_room(world, prop)
            if room_kind(room) in BATHROOM_KINDS or (world.get("room_locks") and locked_against(c, world, room)):
                continue
            if not may_use_fixture(c, world, prop):
                continue
        except Exception:                                 # noqa: BLE001
            pass
        for a in prop.get("anchors") or []:
            if a.get("interaction") in SEAT_USES and (not a.get("occupied_by") or a["occupied_by"] == c.get("id")):
                best, best_d = (prop, a), d
                break
    return best


def sit(c, world, seat, view_target_id=None):
    """Walk to the seat and sit down -- then no activity: they're just seated. Returns True if under way."""
    prop, anchor = seat
    from systems.occupancy import reserve_anchor
    from systems.props import prop_distance
    c["view_target_id"] = view_target_id
    if prop_distance(c, prop) <= 1.5:
        reserve_anchor(c, prop, anchor)
        c["seat_prop_id"] = prop["id"]
        c["building_id"] = prop.get("building_id") or c.get("building_id")
        from systems.posture import set_posture
        set_posture(c, world, "sitting_seat")
        return True
    if c.get("activity"):
        return False                                      # walking over would end what they're doing
    from systems.activity_queue import _dispatch_use_seat
    import uuid
    try:                       # the use_seat step: walk there, sit, and the activity clears -- leaving them seated
        return bool(_dispatch_use_seat(c, world, {"id": f"stance_{uuid.uuid4().hex[:6]}", "type": "use_seat",
                                                  "params": {"seat_prop_id": prop["id"],
                                                             "target_prop_id": view_target_id}}))
    except Exception:                                     # noqa: BLE001
        return False


LEAN_RADIUS = 3                       # tiles: walk this far for a better wall (a corner, a doorframe)


def lean(c, world):
    """Lean on a wall -- the best one within LEAN_RADIUS (systems/walls.py: corners and doorframes first), walking
    over to it if it's not right here; else wherever they are."""
    from systems.walls import find_leanable_wall
    from systems.action_router import _route_lean_against_wall
    best = find_leanable_wall(c, world, radius=LEAN_RADIUS)
    if best and not best.get("virtual") and abs(best["x"] - (c.get("x") or 0)) + abs(best["y"] - (c.get("y") or 0)) > 1:
        try:
            from systems.navigation import plan_character_route
            if plan_character_route(world, c, best["x"], best["y"]):
                c["move_target"] = {"x": best["x"], "y": best["y"], "target_id": best["wall_id"], "target_type": "wall"}
                c["_lean_on_arrival"] = best["wall_id"]
                c["animation_state"] = "walk"
                from systems.movement import start_moving
                start_moving(c, world)
                return True
        except Exception:                                 # noqa: BLE001
            pass
    _route_lean_against_wall(c, world, {"target": best["wall_id"]} if best else {})
    return _posture(c) == "leaning_wall"


def _arrived_to_lean(c, world):
    wall = c.get("_lean_on_arrival")
    if not wall or c.get("is_moving"):
        return False
    c.pop("_lean_on_arrival", None)
    if c.get("activity") and (c["activity"].get("type") not in SEATABLE_ACTIVITIES):
        return False
    from systems.action_router import _route_lean_against_wall
    _route_lean_against_wall(c, world, {"target": wall})
    return True


def get_up(c, world, keep_prop=None):
    """Stand up (from a seat or a wall), freeing the seat unless it's the one they're heading to."""
    p = _posture(c)
    if p not in SEATED_STATES + ("leaning_wall",):
        return False
    from systems.posture import set_posture
    set_posture(c, world, "standing")
    c["leaning_wall_id"] = None
    c.pop("_relaxing", None)
    seat = c.get("seat_prop_id")
    if seat and seat != keep_prop:
        for prop in world.get("props") or []:             # free the old seat (c["occupying"] may already name a new one)
            if prop.get("id") == seat:
                for a in prop.get("anchors") or []:
                    if a.get("occupied_by") == c.get("id"):
                        a["occupied_by"] = None
        if (c.get("occupying") or {}).get("prop_id") == seat:
            c["occupying"] = None
        c.pop("seat_prop_id", None)
        c.pop("view_target_id", None)
    return True


RELAX_STRESS_PER_SWEEP = 0.05         # sitting and relaxing: ~18 stress an hour off


def _relax(c, world):
    r = c.get("_relaxing")
    if not r:
        return
    if not seated(c):
        if (c.get("activity") or {}).get("type") != "use_seat":     # still walking to the seat: keep it
            c.pop("_relaxing", None)
        return
    from systems.meters import felt
    felt(c, world, "resting", RELAX_STRESS_PER_SWEEP / 10)


def _fatigue(c):
    b = c.get("body") or {}
    return float(b.get("fatigue", b.get("tiredness", 0)) or 0) / 100.0


def frail(c):
    """Children and the elderly: less energy for standing about -- the user, 2026-12-10."""
    age = c.get("age") if isinstance(c.get("age"), (int, float)) else 30
    return age < 12 or age >= 65


def sit_chance(c, world, partners):
    """Per sweep: tired, a long talk, the other person sitting, a child or elderly -- each makes sitting likelier."""
    p = 0.03 + 0.25 * _fatigue(c) + (0.2 if frail(c) else 0.0)
    if any(seated(o) for o in partners):
        p += 0.35
    conv = _conv_of(c, world)
    if conv and world.get("tick", 0) - (conv.get("started_at") or world.get("tick", 0)) > 120:
        p += 0.1
    return min(0.8, p)


def _host_of(c, guest, world):
    """c is at home (their household lives in this building) and the guest isn't."""
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    home = h.get("building_id") or h.get("home_building_id")
    return home and c.get("building_id") == home and guest.get("household_id") != c.get("household_id")


def invite(world, host, guest, rng=random):
    """The host, seated, tells a guest left standing to have a seat."""
    conv = _conv_of(host, world) or {}
    done = conv.setdefault("_seat_offered", [])
    if guest["id"] in done:
        return False
    done.append(guest["id"])
    try:
        from systems.incidental_speech import fire_incidental
        fire_incidental(host, "suggest", rng.choice(["Have a seat.", "Sit down, sit down.", "Take a seat, please.",
                                                     "Make yourself comfortable."]), world, target_id=guest["id"])
    except Exception:                                     # noqa: BLE001
        pass
    if not {*(guest.get("traits") or []), *(guest.get("personality_traits") or [])} & {"shy", "restless", "impatient"}:
        seat = seat_for(guest, world, near=host)
        if seat:
            return sit(guest, world, seat, view_target_id=None)
    return False


def comfort(c, world, rng=random):
    """One character's turn: sit, lean, or stay standing. Returns "sit" | "lean" | None."""
    if not free_to_settle(c):
        c.pop("_stand_since", None)
        return None
    now = world.get("tick", 0)
    since = c.setdefault("_stand_since", now)
    partners = _talking_with(c, world)
    if not partners and now - since < (IDLE_BEFORE_S // 2 if frail(c) else IDLE_BEFORE_S):
        return None
    for o in partners:                                    # a host already sitting asks a guest left standing
        if seated(o) and _host_of(o, c, world) and now - since >= INVITE_AFTER_S:
            if invite(world, o, c, rng):
                c.pop("_stand_since", None)
                return "sit"
    if not builds(c, "sits", sit_chance(c, world, partners)):
        return None
    near = next((o for o in partners if seated(o)), None) or c
    seat = seat_for(c, world, near=near)
    if seat and sit(c, world, seat):
        c.pop("_stand_since", None)
        return "sit"
    if (_fatigue(c) >= 0.35 or frail(c) or partners) and not c.get("in_park") and lean(c, world):
        c.pop("_stand_since", None)
        return "lean"
    return None


# ── lying down and talking ───────────────────────────────────────────────────────────────────────────────────────────
# The user (2026-12-10): someone lying down can hold a conversation -- two people sharing a bed talk without getting up
# -- and gets up only if it turns frustrating or emotional, or someone asks them to.

import re as _re

GET_UP_ASKED = _re.compile(r"\b(get up|sit up|get out of (bed|that bed|the bed)|up you get|on your feet)\b", _re.I)
ASLEEP = {"sleep", "nap", "take_nap"}


def lying_awake(c):
    return _posture(c) == "lying" and (c.get("activity") or {}).get("type") not in ASLEEP


def _patience(c):
    t = {str(x).lower() for x in c.get("traits") or []}
    p = 0.5 + 0.25 * len(t & {"patient", "calm", "compassionate", "easygoing"}) \
        - 0.25 * len(t & {"impatient", "short_tempered", "irritable", "hot_tempered"})
    return max(0.0, min(1.0, p))


def _asked_to_get_up(c, world, conv):
    """The last few lines: did the other person tell them to get up? (Each line counted once.)"""
    seen = c.setdefault("_getup_seen", [])
    for h in (conv.get("history") or [])[-4:]:
        key = f"{conv.get('id')}:{h.get('tick')}:{h.get('speaker')}"
        if h.get("speaker") != c.get("id") and key not in seen and GET_UP_ASKED.search(str(h.get("utterance") or "")):
            seen.append(key)
            del seen[:-20]
            return h.get("speaker")
    return None


def get_up_from_lying(c, world):
    """Lying awake in a conversation: get up if it has turned emotional, or if they're told to (and comply).
    Returns why, or None."""
    if not lying_awake(c):
        return None
    conv = _conv_of(c, world)
    if not conv:
        return None
    why = None
    if mind(c) == "furious":
        why = "it got too heated to lie there"
    else:
        asker = _asked_to_get_up(c, world, conv)
        if asker:
            if _patience(c) >= 0.4:
                why = "they were told to get up"
            else:
                c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                    "You were told to get up -- and you don't feel like being ordered about.")
                from systems.meters import felt
                felt(c, world, "ordered_about")
    if not why:
        return None
    from systems.posture import set_posture
    if (c.get("activity") or {}).get("type") == "lie_down":
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world, reason=why, outcome="interrupted")
    set_posture(c, world, "standing")
    return why


PASS_TIME_AFTER_S = 90                # nothing to do this long (standing or sitting): they find something to pass the time


def pass_time(c, world):
    """The user (2026-12-15): "they shouldn't just be standing there" -- with nothing to do for a while they check their
    phone, watch TV, or scroll (systems/idle_filler.py::pass_time; at most 10 minutes, and a body need cuts it short).
    Returns what they did, or None."""
    if (c.get("activity") or c.get("off_grid") or c.get("is_moving") or not c.get("building_id")
            or c.get("is_workplace_npc") or c.get("alive") is False or _posture(c) == "lying"
            or _talking_with(c, world) or c.get("conversation")):
        c.pop("_idle_since", None)
        return None
    now = world.get("tick", 0)
    since = c.setdefault("_idle_since", now)
    if now - since < PASS_TIME_AFTER_S:
        return None
    c.pop("_idle_since", None)
    from systems.idle_filler import pass_time as _pass
    return _pass(c, world)


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        try:
            _relax(c, world)
            if get_up_from_lying(c, world) or _arrived_to_lean(c, world) or comfort(c, world) or pass_time(c, world):
                try:
                    from sim_loop import _mark_dirty
                    _mark_dirty(world, char_ids=[c["id"]])
                except Exception:                         # noqa: BLE001
                    pass
        except Exception as exc:                          # noqa: BLE001
            print(f"[stance] {c.get('id')}: {exc!r}")


scheduler.register_recurring(OWNER, sweep, SWEEP_S, 4)
