"""
systems/idle_filler.py -- someone with nothing to do doesn't stand frozen while the AI is busy (the user, 2026-12-04).

Live: Anthony brushed his teeth and then stood in the middle of the bathroom for minutes -- his next decision kept being
cancelled to make room for more urgent model calls (llm/llm_gate.py) -- while his son walked in to shower.

Every SWEEP_S, anyone indoors with no activity, standing, not talking, idle for IDLE_S (BATHROOM_IDLE_S when they're
idling in a bathroom -- that clears it for whoever needs it), goes and sits at the nearest free seat that isn't in a
bathroom ("sit_and_relax", interruptible -- their next real decision takes over), or, with no seat free, leans against
a wall where they are. Nothing here calls the AI.
"""

import random

from core import scheduler
from systems.build_up import taste

SWEEP_S = 5
IDLE_S = 45
SEATED_IDLE_S = 90         # sitting with nothing to do this long: they find something to pass the time
FILLER_MAX_S = 10 * 60     # a time-killer lasts at most this long; then they look at what they need again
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


# ── killing time (the user, 2026-12-15: "they shouldn't just be standing there ... rather go sit down and watch TV";
#    "take out their phone and browse news feed or social media") ─────────────────────────────────────────────────────

def _tv(c, world):
    return any(p.get("building_id") == c.get("building_id") and "tv" in str(p.get("template") or "").lower()
               and "stand" not in str(p.get("template") or "").lower() for p in world.get("props") or [])


def _phone(c, world):
    """Their phone, picked up if it's lying in the house (systems/phone.py)."""
    from systems.personal_items import get_phone, phone_is_usable
    if not get_phone(c):
        try:
            from systems.phone import pick_up_phone
            pick_up_phone(c, world)
        except Exception:                                 # noqa: BLE001
            return False
    return bool(get_phone(c)) and phone_is_usable(c)


def _cap(c, world):
    act = c.get("activity")
    if act:
        act["filler"] = True
        act["duration"] = min(int(act.get("duration") or FILLER_MAX_S), FILLER_MAX_S)


def pass_time(c, world, rng=random):
    """Something to pass the time with: what's waiting on their phone first, then the TV, scrolling on their phone, or
    a seat. Returns what they did, or None."""
    from systems import action_router as AR
    phone = _phone(c, world)
    if phone and (c.get("phone_alerts") or []):
        AR._route_phone_check(c, world, {"type": "phone_check"})
        if c.get("activity"):
            _cap(c, world)
            return "phone_check"
    options = []
    if _tv(c, world) and float(c.get("age") or 30) >= 4:
        options.append(("tv", 1.0))
    if phone:
        options.append(("scroll", 1.0))
    from systems.personal_items import home_computer
    pc = home_computer(c, world, free_for=c.get("id"))
    if pc and pc.get("building_id") == c.get("building_id"):
        options.append(("computer", 1.0))     # same chance as TV / scrolling
    from systems.states import lean
    screen = lean(c, "screen", world)                     # can't be bothered: the telly or the phone (systems/states.py)
    options = [(o, w * screen) for o, w in options]
    options.append(("sit", 0.4))
    # the one they haven't done for the longest time; sitting down comes into it when they are tired
    last = c.setdefault("_filler_last", {})
    if len(options) > 1 and ((c.get("body") or {}).get("fatigue") or 0) < 60:
        options = [o for o in options if o[0] != "sit" or screen < 1]
    pick = min((o for o, _ in options), key=lambda o: (last.get(o, -1), o != taste(c, "filler", [x for x, _ in options])))
    last[pick] = world.get("tick", 0)
    if pick == "tv":
        # Go to a TV and try to watch it (action_router._route_watch_tv): a household TV is enough to select the
        # activity; finding a seat / what's on happens there. start_activity("watch_tv") used to look for a prop
        # anchor named "watch_tv", which no live prop has, so this path nearly always failed and sent the sim to
        # their phone instead (user, 2026-12-21).
        AR._route_watch_tv(c, world, {})
        if (c.get("activity") or {}).get("type") == "watch_tv":
            _cap(c, world)
            return "tv"
        pick = "scroll" if phone else "sit"
    if pick == "computer":
        from systems.activities import start_activity
        what = "play_computer_game" if (float(c.get("age") or 30) < 16 or "video_games" in (c.get("hobbies") or []) or taste(c, "computer", [True, False])) else "watch_online_videos"
        if start_activity(c, world, what):
            _cap(c, world)
            return what
        pick = "scroll" if phone else "sit"
    if pick == "scroll":
        kinds = ["computer_social_media", "computer_news", "computer_videos"]
        kind = min(kinds, key=lambda k: (last.get(k, -1), k != taste(c, "scroll", kinds)))
        last[kind] = world.get("tick", 0)
        AR._route_computer(c, world, {"type": kind}, kind)
        if c.get("activity"):
            _cap(c, world)
            return kind
    return None


def fill(c, world):
    """Pass the time (pass_time); else sit somewhere, else lean on a wall. Returns what they did, or None."""
    try:
        did = pass_time(c, world)
        if did:
            return did
    except Exception as exc:                              # noqa: BLE001
        print(f"[idle_filler] pass time: {exc!r}")
    if c.get("posture") in ("sitting_seat", "sitting_floor"):
        return None                                       # already sitting: fine as they are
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
    if posture not in (None, "", "standing", "sitting_seat", "sitting_floor"):
        return False                                      # lying (resting, asleep), leaning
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
        seated = c.get("posture") in ("sitting_seat", "sitting_floor")
        if now - since < (SEATED_IDLE_S if seated else BATHROOM_IDLE_S if _in_bathroom(c) else IDLE_S):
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
