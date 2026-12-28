from systems.occupancy import occupy as _occupy  # one activity at a time (systems/occupancy.py)
from systems.personal_items import unlock_home
from systems.props import (
    find_nearest_anchor
)

from systems.occupancy import (
    reserve_anchor
)

from systems.anchors import (
    get_world_anchor_position
)

from systems.navigation import plan_character_route


# =========================================================
# REQUEST ROUTE TO ANCHOR
# Sets the character's move_target to the anchor's world
# position so the movement system walks them there.
# =========================================================


def _auto_unlock_for_prop(c, world, prop):
    """Unlock home doors when a character needs to enter their own home."""
    prop_building = prop.get("building_id")
    if not prop_building:
        return
    hid = c.get("household_id")
    if not hid:
        return
    h = world.get("households", {}).get(hid, {})
    if h.get("home_id") == prop_building:
        unlock_home(c, world)


def request_route_to_anchor(c, world, prop, anchor):
    # If the target prop is inside the character's home, unlock it first
    _auto_unlock_for_prop(c, world, prop)
    ax, ay = get_world_anchor_position(prop, anchor)

    c["move_target"] = {
        "x":           ax,
        "y":           ay,
        "target_id":   prop.get("id"),
        "target_type": "prop",
        "anchor_name": anchor.get("name"),
    }

    # Only mark as walking if a route was actually found — otherwise the
    # "walking" phase (activities.py) would wait on is_moving forever with
    # no route ever progressing to clear it.
    if plan_character_route(world, c, ax, ay):
        c["animation_state"] = "walk"
        from systems.movement import start_moving
        start_moving(c, world)
    else:
        # Already at the anchor -- no route/tile-crossing needed, so
        # movement.py's indoor/outdoor segment tracking (the ONLY other
        # place c["building_id"] gets updated) never runs for this
        # character. Confirmed live bug (player report: three household
        # members all pinned at 100 stress): a character who never took a
        # real walk since spawn (already standing at their own bed/couch/
        # counter when an activity started) kept whatever building_id
        # they happened to start with -- often stale None -- which
        # systems/weather.py then read as "permanently outdoors,"
        # ratcheting cold_exposure to 100 and stress right along with it.
        # We already authoritatively know which building this prop
        # belongs to (or that it's outdoors, if None) -- stamp it
        # directly rather than depending on a walk that isn't happening.
        c["building_id"] = prop.get("building_id")


# =========================================================
# BEGIN INTERACTION
# Finds the nearest free anchor for an interaction,
# reserves it, and routes the character there.
# =========================================================

def _ask_permission_to_use(c, world, prop):
    """A real, simple ask -- not a full back-and-forth negotiation, just
    a single yes/no gate, matching how other hard-blocked outcomes
    already resolve in this codebase (a denied favor, a failed
    application). Asking a household with nobody home simply fails --
    there's nobody to grant permission, so the answer is no by default,
    not an assumed yes. A closer/more familiar relationship with whoever
    IS home makes a yes more likely."""
    from systems.props import owner_household_id
    household = world.get("households", {}).get(owner_household_id(world, prop))
    if not household:
        return False
    from systems.service_worker_runtime import _resident_present
    resident = _resident_present(household, world)
    if not resident:
        return False
    rel = (c.get("relationships") or {}).get(resident["id"], {})
    familiarity = rel.get("familiarity", 0.0)
    # the resident decides: yes to somebody they know
    known = float(((resident.get("relationships") or {}).get(c.get("id")) or {}).get("familiarity") or 0)
    return max(familiarity, known) >= 20


# Some activities ask for a kind of spot no prop has under that name (live: no prop offers "desk" or "computer", so
# studying, paying bills, looking for a job and homework could never start): what to use instead, in order -- a free
# one at home. TABLE is a chair at a table (a dining chair, a desk chair: not the sofa or an armchair);
# TABLE_IF_LAPTOP the same, for someone with a laptop of their own (work from home needs a computer).
TABLE, TABLE_IF_LAPTOP = "@table", "@table_if_laptop"
INTERACTION_FALLBACKS = {
    "desk":     ("computer_use", "use_computer", TABLE),
    "computer": ("computer_use", "use_computer", TABLE_IF_LAPTOP),
}


def _is_table_chair(prop):
    t = str(prop.get("template") or "").lower()
    return ("chair" in t and "arm" not in t) or "stool" in t or "bench" in t


def find_table_chair(c, world):
    """The nearest free chair at a table in the building they're in (their home's, or no one's)."""
    from systems.props import prop_distance, owner_household_id
    best, best_d = None, None
    for p in world.get("props") or []:
        if p.get("building_id") != c.get("building_id") or p.get("carried_by") or not _is_table_chair(p):
            continue
        owner = owner_household_id(world, p)
        if owner and owner != c.get("household_id"):
            continue
        a = next((a for a in p.get("anchors") or [] if a.get("interaction") == "sit" and not a.get("occupied_by")), None)
        if not a:
            continue
        d = prop_distance(c, p)
        if best_d is None or d < best_d:
            best, best_d = (p, a), d
    return best


def _fallback_spot(c, world, alt_name):
    if alt_name in (TABLE, TABLE_IF_LAPTOP):
        if alt_name == TABLE_IF_LAPTOP:
            from systems.personal_items import has_computer
            if not has_computer(c, world):
                return None, None
        return find_table_chair(c, world), "sit"
    from systems.props import find_nearest_household_anchor
    return find_nearest_household_anchor(c, world, alt_name, c.get("household_id")), alt_name


def begin_interaction(c, world, interaction_name):

    # Confirmed live bug (real player report: "Brian ended up in
    # Margaret's bed"): this had no household concept at all -- prefer a
    # character's own home's fixtures (and public/unowned props) first;
    # only fall through to a stranger's private property when nothing
    # usable exists at home, and even then, gate it on actually being
    # let in (see _ask_permission_to_use above) rather than presuming
    # it's fine to just walk in and use it.
    from systems.props import find_nearest_household_anchor
    result, used_other_household = None, False
    override = c.pop("_spot_override", None)     # a spot already picked for this (a private one for a work call)
    if override and (len(override) < 3 or override[2] in (None, interaction_name)):
        from systems.props import get_prop_by_id
        p = get_prop_by_id(world, override[0])
        a = next((a for a in (p or {}).get("anchors") or [] if a.get("name") == override[1]), None)
        if p and a and not a.get("occupied_by"):
            result = (p, a)
    if not result:
        result = find_nearest_household_anchor(c, world, interaction_name, c.get("household_id"))

    if not result:
        result = find_nearest_anchor(c, world, interaction_name)
        used_other_household = True

    if not result and interaction_name in INTERACTION_FALLBACKS:
        # nothing under that name anywhere: a free one of the fallbacks, at home
        result, used_other_household = None, False
        for alt_name in INTERACTION_FALLBACKS[interaction_name]:
            found, as_name = _fallback_spot(c, world, alt_name)
            if found:
                result, interaction_name = found, as_name
                break

    if not result:
        return None

    prop, anchor = result

    if used_other_household:
        from systems.props import owner_household_id, may_use_fixture
        prop_household = owner_household_id(world, prop)
        if prop_household and not may_use_fixture(c, world, prop):
            # Someone else's home: nobody walks over to the neighbours' for the toilet or to cook (live 2026-11-24, the
            # user: "these things they obviously do in their own homes unless invited to"). Only someone already inside
            # may ask the people who live there.
            if c.get("building_id") != prop.get("building_id"):
                return None
            if not _ask_permission_to_use(c, world, prop):
                # Denied, or nobody home to ask -- don't presume it's
                # fine to just use it anyway. Nothing usable this tick;
                # the character's own next decision picks something else.
                return None

    # find_nearest_anchor() picks the globally nearest matching anchor
    # without checking occupancy (unlike find_free_anchor(), used by
    # every other reserve_anchor() call site) -- guard here instead.
    # reserve_anchor() itself has no return value to check.
    from systems.privacy import locked_against, prop_room, taken_for, answer_knock, room_kind, BATHROOM_KINDS
    room = prop_room(world, prop)
    shut = (world.get("room_locks") and locked_against(c, world, room)) or taken_for(c, world, room, interaction_name)
    if shut and not (anchor.get("occupied_by") and anchor["occupied_by"] != c["id"]) \
            and room_kind(room) in BATHROOM_KINDS and c.get("building_id") == prop.get("building_id"):
        shut = not answer_knock(c, world, room)           # a knock on the bathroom door: let in, or wait outside
    if (anchor.get("occupied_by") and anchor["occupied_by"] != c["id"]) or shut:
        # A room locked from inside (systems/privacy.py: someone on the toilet, in the shower) is as taken as its
        # fixture: wait outside for it like anyone else. Per the user's ask: before giving up, check whether a SECOND
        # instance of this same appliance (a different bathroom's
        # toilet/sink, ...) is free elsewhere and go there instead.
        from systems.props import find_nearest_free_anchor
        alt = find_nearest_free_anchor(c, world, interaction_name, exclude_anchor=anchor)
        from systems.props import may_use_fixture
        if alt and not may_use_fixture(c, world, alt[0]):
            alt = None        # the free one is in someone else's home: wait for their own instead (live 2026-11-24)
        if alt:
            prop, anchor = alt
        else:
            avoid_key = f"{prop['id']}:{anchor['name']}"
            avoided = c.get("_avoided_anchors", {}).get(avoid_key, 0)
            if world.get("tick", 0) < avoided:
                # Confirmed live bug: this same occupied anchor was already
                # abandoned recently (waiting.py's tick_waiting() gave up
                # after too many door-bangs) -- without this check, the
                # character's still-unmet need (bladder, ...) just
                # re-triggered the exact same queue on the very next tick,
                # making the earlier give-up a no-op in practice. Stay
                # genuinely unresolved for the cooldown window instead.
                return None

            # Nothing free anywhere -- this used to just silently fail
            # every tick with no visible consequence (begin_interaction
            # returning None, over and over, forever). Queue at the one
            # that's occupied (systems/occupancy.py::enqueue_anchor --
            # confirmed real but never actually called before this) and
            # arm the same patience-timer/growing-stress mechanism
            # already used for waiting on a person/business/delivery
            # (systems/waiting.py) -- genuine, escalating impatience
            # instead of a no-op, with a real wake to reconsider once
            # patience runs out.
            from systems.occupancy import enqueue_anchor
            from systems.waiting import start_waiting_for
            from systems.posture import set_posture
            enqueue_anchor(c, prop, anchor)
            # Confirmed live bug: a character queued here while still
            # carrying a stale "sitting_seat" posture from an EARLIER,
            # already-completed use of this same toilet (see
            # activities.py's use_toilet completion fix) rendered as if
            # they were simultaneously using the appliance they were
            # actually just standing in line for.
            set_posture(c, world, "standing")
            c["activity"] = _occupy(c, world, {
                "type": "wait",
                "phase": "using",
                "phase_started_tick": world.get("tick", 0),
                "duration": 120,
                "state": {},
            })
            start_waiting_for(c, world, "prop", f"{prop['id']}:{anchor['name']}")
            return None

    reserve_anchor(c, prop, anchor)

    request_route_to_anchor(c, world, prop, anchor)

    return {
        "prop":   prop,
        "anchor": anchor,
    }
