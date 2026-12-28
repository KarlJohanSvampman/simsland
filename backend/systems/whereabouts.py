"""
systems/whereabouts.py

General, not story-specific: whenever a character has an intention or
conversation goal targeting a specific other character and doesn't
currently know where that target is, encountering someone who's a
REGULAR contact of the target (read off the target's OWN relationships
-- high familiarity/interaction_count) usually warrants pausing the
current activity to ask: "have you seen X?" -- and to relay a concrete
reason if one exists (an overdue item loan, an unreciprocated favor),
falling back to a generic "have them get in touch" otherwise.

contact["_pending_relay_messages"] = [{"to", "from", "message", "tick"}]
-- delivered for real the next time that contact actually encounters
the target (deliver_pending_relays()), not resolved instantly.
"""

from systems.build_up import builds

REGULAR_CONTACT_FAMILIARITY  = 40
REGULAR_CONTACT_INTERACTIONS = 5
ASK_WHEREABOUTS_CHANCE       = 0.7   # "most times" per the user's own framing, not always
RELAY_COOLDOWN_TICKS         = 3600  # don't re-ask the same contact about the same target constantly


def find_regular_contacts_of(target_id, world):
    target = world.get("characters", {}).get(target_id)
    if not target:
        return []
    chars = world.get("characters", {})
    return [
        oid for oid, rel in target.get("relationships", {}).items()
        if oid in chars and (
            rel.get("familiarity", 0) >= REGULAR_CONTACT_FAMILIARITY
            or rel.get("interaction_count", 0) >= REGULAR_CONTACT_INTERACTIONS
        )
    ]


NOT_SEEKING = {"avoid_person"}        # about someone, but not wanting to find them


def _pending_target(c, world):
    """First intention/conversation-goal target_id c is actively
    seeking. active_intentions already carries target_id for social
    intentions (flirt/visit_person/...); conversation goals carrying a
    story_id (systems/conversation_goals.py's share_story) resolve to
    whichever character that story's best_audience names first."""
    for intention in c.get("active_intentions", []):
        tid = intention.get("target_id")
        if tid and intention.get("type") not in NOT_SEEKING and tid in world.get("characters", {}):
            return tid
    return None


def _reason_for_seeking(c, target, world):
    """Concrete reason for wanting to reach target, if one exists --
    an item c lent them that's now overdue, or a favor they still owe
    (systems/favors.py's ledger) -- otherwise None, which falls back to
    a generic "get in touch" message. No standalone peer-to-peer cash-
    IOU mechanic exists in this codebase beyond those two, so "money
    owed" is covered only insofar as it was tracked as a favor."""
    try:
        from systems.personal_items import get_inventory
        for item in get_inventory(target):
            loan = item.get("loan")
            if (loan and loan.get("owner_id") == c["id"]
                    and loan.get("borrower_id") == target["id"]
                    and world.get("tick", 0) >= loan.get("due_tick", 0)):
                return f"tell them I need my {item.get('name', 'item')} back"
    except Exception:
        pass

    rel = c.get("relationships", {}).get(target["id"], {})
    if any(not f.get("reciprocated") for f in rel.get("favors", [])):
        return "tell them they still owe me one"

    return None


DONT_INTERRUPT_TO_ASK = {"eat_meal", "eat_snack", "cook_recipe", "sleep", "nap", "work", "use_toilet", "use_toilet_bowels",
                         "take_shower"}


def check_ask_whereabouts(c, world):
    """Perception-tick hook (see agent_loop.py). Returns True if it
    fired (and paused c's current activity to do so)."""
    target_id = _pending_target(c, world)
    if not target_id:
        return False
    # not in the middle of a meal, cooking, sleep, work, the toilet or the shower -- they ask later (24-hour run,
    # 2026-11-12: a father stood up from family dinner the moment it started to ask where someone was)
    if (c.get("activity") or {}).get("type") in DONT_INTERRUPT_TO_ASK:
        return False

    visible_ids = {p["id"] for p in (c.get("perception") or {}).get("visible_people", [])}
    if target_id in visible_ids:
        return False  # target is right here -- no need to ask around

    # Last seen here at home, and they haven't been out since: search the house first, before asking anyone
    # (systems/house_search.py).
    from systems.house_search import should_search, start as _search, found_lately, HEARD_VALID_S
    if found_lately(c, world, target_id):
        return False                                       # found them a moment ago: nothing to ask
    if should_search(c, world, target_id):
        return _search(c, world, target_id, "looking for them")
    seen = (c.get("last_seen") or {}).get(target_id) or {}
    if seen.get("heard") and world.get("tick", 0) - seen.get("tick", 0) < HEARD_VALID_S:
        return False                                       # just heard them call back: they know where -- no asking

    # Before asking around: call or text them (the user, 2026-12-15), unless they already have lately
    from systems.reach_out import PAIR_COOLDOWN_S, reach_out, medium_for
    if world.get("tick", 0) - (c.get("_reached_out") or {}).get(target_id, -10 ** 9) >= PAIR_COOLDOWN_S:
        t = (world.get("characters") or {}).get(target_id)
        if t and t.get("alive") is not False and reach_out(c, t, world, medium_for(c, t, world, 0.7),
                                                           "trying to find them"):
            return True

    regulars = set(find_regular_contacts_of(target_id, world))
    candidate_id = next((pid for pid in visible_ids if pid in regulars), None)
    if not candidate_id:
        return False

    cooldowns = c.setdefault("_whereabouts_ask_cooldown", {})
    last = cooldowns.get(f"{candidate_id}:{target_id}", 0)
    tick = world.get("tick", 0)
    if tick - last < RELAY_COOLDOWN_TICKS:
        return False
    if not builds(c, f"asks_after:{target_id}", ASK_WHEREABOUTS_CHANCE):
        return False

    contact = world.get("characters", {}).get(candidate_id)
    target = world.get("characters", {}).get(target_id)
    if not contact or not target:
        return False

    cooldowns[f"{candidate_id}:{target_id}"] = tick

    # Asking is just a question: anything you can carry on with while talking (sitting and relaxing, watching TV,
    # reading...) carries on -- the user, 2026-12-10: a sit-and-relax was cut off after a minute "to ask where someone
    # was". Only an activity you'd actually have to stop is paused.
    from brain.agent_loop import LISTENING_ACTIVITIES
    from systems.stance import SEATABLE_ACTIVITIES
    act_type = (c.get("activity") or {}).get("type")
    if act_type and act_type not in LISTENING_ACTIVITIES and act_type not in SEATABLE_ACTIVITIES:
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world)

    target_name = target.get("name", target_id)
    try:
        from systems.incidental_speech import fire_incidental
        fire_incidental(c, "ask", f"Have you seen {target_name}?", world, target_id=candidate_id)
    except Exception:
        pass

    reason = _reason_for_seeking(c, target, world)
    message = reason if reason else f"{c.get('name', c['id'])} is looking for you -- have them call or text."

    contact.setdefault("_pending_relay_messages", []).append({
        "to":      target_id,
        "from":    c["id"],
        "message": message,
        "tick":    tick,
    })
    return True


def deliver_pending_relays(c, world):
    """Call when c actually perceives someone -- delivers any relay
    message c is carrying FOR that person, for real, not instantly at
    ask-time."""
    relays = c.get("_pending_relay_messages")
    if not relays:
        return
    visible_ids = {p["id"] for p in (c.get("perception") or {}).get("visible_people", [])}
    still_pending = []
    for relay in relays:
        target_id = relay["to"]
        if target_id in visible_ids and target_id in world.get("characters", {}):
            try:
                from systems.incidental_speech import fire_incidental
                fire_incidental(c, "inform", relay["message"], world, target_id=target_id)
            except Exception:
                pass
        else:
            still_pending.append(relay)
    c["_pending_relay_messages"] = still_pending
