"""
systems/child_care.py

Ongoing needs oversight + accountability for age_group=="child" characters
(age < 13) -- distinct from systems/baby.py's infant pipeline, which only
tracks characters with a development_stage set (i.e. born in-sim via
pregnancy.py) and stops around age 3-6. Most children in this game never go
through that pipeline at all (family.py generates them directly), so this
module targets age_group=="child" directly regardless of origin.

Two need modes, per the parent's actual involvement:
  parent_serves      -- child can't do this themselves (cooking); a parent
                         must notice and act (see feed_child action).
  self_with_reminder -- child CAN do this themselves (toilet/sleep are
                         already generically available interact/sleep
                         actions) but doesn't proactively initiate; a
                         parent must remind them first (see remind_child
                         action), after which the child's own already-
                         autonomous decision loop takes it from there.

Also seeds a baseline "announce_departure" authority contract between each
child and their resolved parent(s), reusing systems/social_contracts.py's
already-complete authority-contract engine (previously only created
reactively as a discipline consequence -- see conditioning.py) -- this is
the "tell your parent what you're up to" mechanic.
"""

CHILD_NEED_CONFIG = {
    "hunger":  {"mode": "parent_serves",      "threshold": 70},
    "bladder": {"mode": "self_with_reminder", "threshold": 70},
    "bowels":  {"mode": "self_with_reminder", "threshold": 70},
    "fatigue": {"mode": "self_with_reminder", "threshold": 75},
}


def _find_parents_for_child(c, world):
    """Resolve caregiver(s) for a child -- household authority (same
    pattern as offgrid.py::_get_household_authorities) with a family.py
    kinship fallback for family-tree-linked characters."""
    chars = world.get("characters", {})
    result = []

    hid = c.get("household_id")
    if hid:
        for oc in chars.values():
            if oc["id"] == c["id"] or oc.get("household_id") != hid:
                continue
            rel = oc.get("relationships", {}).get(c["id"], {})
            if rel.get("authority_over") or "parent" in rel.get("labels", []) \
                    or "guardian" in rel.get("labels", []):
                result.append(oc)

    if not result:
        fam_id = c.get("family_id")
        family = world.get("families", {}).get(fam_id) if fam_id else None
        if family:
            for other_id in family.get("members", []):
                if other_id == c["id"]:
                    continue
                if family.get("relations", {}).get(f"{other_id}:{c['id']}") == "parent":
                    other = chars.get(other_id)
                    if other:
                        result.append(other)

    return result


def _sync_dependents(child, parents, world):
    """Keeps each resolved parent's real c["dependents"] list in sync --
    the priority-ordered view of "who am I responsible for," least-
    capable (youngest) child first. Cheap to just re-append+dedupe+
    resort every sweep given how small this list is per character."""
    for parent in parents:
        deps = parent.setdefault("dependents", [])
        if child["id"] not in deps:
            deps.append(child["id"])
        chars = world.get("characters", {})
        deps.sort(key=lambda cid: (chars.get(cid) or {}).get("age", 999))


def _forgive_house_rule(child, world):
    """Until 2026-12-28 this ordinary rule was held against the parent as an abuse of authority: those go."""
    refs = {g["id"] for g in child.get("grievances") or [] if g.get("event_type") == "restricted_freedom" and not (g.get("details") or {}).get("what")}
    issues = world.get("social_issues") or {}
    if refs:
        child["grievances"] = [g for g in child["grievances"] if g["id"] not in refs]
        for i in [k for k, x in issues.items() if x.get("evidence") and all(e.get("ref") in refs for e in x["evidence"]) and not x.get("conversation_ids")]:
            del issues[i]
    log = child.get("issue_log") or []                    # their own copy, which the inspector shows
    kept = [i for i in log if i.get("category") != "abuse_of_authority" or i.get("id") in issues]
    if len(kept) != len(log):
        child["issue_log"] = kept


def _ensure_departure_contract(child, parents, world):
    from systems.social_contracts import get_contracts_for_character, create_authority_contract

    existing = get_contracts_for_character(child["id"], world)
    for contract in existing:
        if contract.get("contract_type") == "announce_departure":
            _forgive_house_rule(child, world)
            return

    parent = parents[0]
    create_authority_contract(
        parent["id"], child["id"], "announce_departure",
        {"authorized_recipients": [p["id"] for p in parents]},
        world,
    )


def _ensure_bedtime_check_contract(child, parents, world):
    """Per the user's explicit ask (player report: young children awake in
    the middle of the night while the parent sleeps) -- gives every parent
    of a child under 12 a real, recurring evening commitment to check on
    them, the same way _ensure_departure_contract above gives every child
    a real curfew-adjacent contract. Uses create_contract() directly
    (not create_authority_contract()'s fixed TEMPLATES dict) because
    check_type="recurring_activity" is what systems/scheduling.py::
    _contract_blocks() actually reads to put a real "check_on_kids" block
    on the parent's own weekly calendar -- the same mechanism
    systems/proposals.py::offer_recurring() uses for a recurring game
    night, just authority-created instead of proposed/accepted."""
    if (child.get("age") or 0) >= 12:
        return

    from systems.social_contracts import get_contracts_for_character, create_contract

    for parent in parents:
        existing = get_contracts_for_character(parent["id"], world)
        if any(ct.get("_bedtime_check_for") == child["id"] for ct in existing):
            continue

        contract = create_contract(
            [parent["id"], child["id"]],
            [{
                "party":      parent["id"],
                "commitment": f"check on {child.get('name', 'the kids')} before bed",
                "check_type": "recurring_activity",
                "params": {
                    "days":       ["monday", "tuesday", "wednesday", "thursday",
                                   "friday", "saturday", "sunday"],
                    "start_hour": 20,
                    "end_hour":   21,
                    "activity":   "check_on_kids",
                },
            }],
            world,
        )
        contract["_bedtime_check_for"] = child["id"]


def _check_child_room_mess(c, parents, world):
    """Parents typically hold their kid's room to a stricter standard
    than the kid holds it themselves -- see systems/chores.py. Judged by
    the PARENT's own cleanliness_threshold, not the child's, and only
    once the child actually has a real assigned bedroom (see
    systems/bedroom_assignment.py -- most households don't yet, since
    it needs the building's floorplan to have real room data; this
    silently no-ops until then, same as everything else keyed off
    room_id today)."""
    bedroom_id = c.get("bedroom_id")
    building_id = c.get("building_id")
    if not bedroom_id or not building_id:
        return
    if c.get("_awaiting_reminder") or c.get("_awaiting_caregiver"):
        return
    if _recently_reminded(c, world, "clean_room"):
        return

    from systems.chores import get_room_cleanliness
    zone_key = f"{building_id}:{bedroom_id}"
    level = get_room_cleanliness(world, zone_key)

    from brain.intentions import add_intention
    for parent in parents:
        threshold = parent.get("cleanliness_threshold", 40)
        if level >= threshold:
            continue
        c["_awaiting_reminder"] = {"need": "clean_room", "tick": world.get("tick", 0), "zone_key": zone_key}
        add_intention(parent, {
            "type":     f"remind_child_{c['id']}",
            "category": "health",
            "priority": 55,
            "reason":   f"{c.get('name', 'your child')}'s room could use cleaning",
            "child_id": c["id"],
            "need":     "clean_room",
        })
        break


TENDED_PREFIXES = ("feed_child_", "remind_child_")

# After a reminder the child needs time to act on it (walk to the toilet, get to bed). Live (2026-11-21): the need was
# still over its threshold the next time tick_child_needs looked, so a new "remind child" went up straight away --
# Rebecca reminded Alexander about his bladder ten times in a minute, each one filed as a dropped intention.
REMIND_AGAIN_AFTER_TICKS = 600
_DOING_IT = {"bladder": ("use_toilet", "go_to_toilet"), "bowels": ("use_toilet", "use_toilet_bowels", "go_to_toilet"),
             "fatigue": ("sleep", "nap", "take_nap", "go_to_sleep"), "clean_room": ("clean_zone", "dust_and_wipe", "clean")}


YOUNG_ALONE_AGE = 9          # younger than this, out at someone else's home with none of their own grown-ups
ALONE_NOTICE_S = 30 * 60     # ... for this long, a parent who's up notices
ALONE_AGAIN_S = 2 * 3600


def _home_of(world, c):
    return ((world.get("households") or {}).get(c.get("household_id")) or {}).get("home_id")


def _send_home(c, world, need):
    """A hungry child at a neighbour's: go home -- that's where they get fed. The user, 2026-12-10: a 6-year-old
    hadn't eaten all day, planning dinner with the neighbour; his parents, at home, could never feed him there."""
    home = _home_of(world, c)
    if not home or c.get("building_id") == home:
        return
    from brain.intentions import add_intention
    add_intention(c, {"type": "go_home_to_eat", "category": "health", "priority": 82,
                      "reason": f"you're hungry -- go home, Mum or Dad will make you something ({need})",
                      "target_building": home})


def _check_whereabouts(c, parents, world):
    """A young child at someone else's home with none of their own grown-ups: after a while a parent who's up notices,
    and goes to get them or calls them home."""
    try:
        age = float(c.get("age") or 99)
    except (TypeError, ValueError):
        return
    home = _home_of(world, c)
    bid = c.get("building_id")
    tick = world.get("tick", 0)
    if bid == home:                                       # home again: nobody needs to fetch them, nor them to go
        c["active_intentions"] = [i for i in c.get("active_intentions") or [] if i.get("type") != "go_home_to_eat"]
    at_school = (c.get("activity") or {}).get("type") in ("school", "attend_school")
    household = {p["id"] for p in (world.get("characters") or {}).values() if p.get("household_id") == c.get("household_id")
                 and p["id"] != c["id"] and float(p.get("age") or 0) >= 18}
    with_own = any((world.get("characters") or {}).get(h, {}).get("building_id") == bid for h in household)
    if age >= YOUNG_ALONE_AGE or not home or not bid or bid == home or c.get("off_grid") or at_school or with_own:
        if c.pop("_away_since", None) is not None:
            _drop_for_parents(world, c, f"fetch_child_{c['id']}", how="the child was back with them")
        return
    since = c.setdefault("_away_since", tick)
    if tick - since < ALONE_NOTICE_S or tick - c.get("_away_noticed", -10**9) < ALONE_AGAIN_S:
        return
    awake = [p for p in parents if (p.get("activity") or {}).get("type") != "sleep" and not p.get("off_grid")]
    if not awake:
        return
    c["_away_noticed"] = tick
    from brain.intentions import add_intention
    where = next((b.get("address") or b.get("name") for b in world.get("buildings") or [] if b.get("id") == bid), None) or "someone else's house"
    for p in awake:
        add_intention(p, {"type": f"fetch_child_{c['id']}", "category": "family", "priority": 70,
                          "reason": f"{c.get('name', 'your child').split(' ')[0]} ({int(age)}) has been over at {where} on their own "
                                    f"for a while -- go and get them, or call them home",
                          "child_id": c["id"], "target_building": bid})


def _recently_reminded(c, world, need):
    """Reminded about this need a moment ago, or already seeing to it (on the way to the toilet, in bed)."""
    t = world.get("tick", 0)
    if t - (c.get("_reminded") or {}).get(need, -10**9) < REMIND_AGAIN_AFTER_TICKS:
        return True
    doing = _DOING_IT.get(need, ())
    if ((c.get("activity") or {}).get("type") in doing
            or any(i.get("type") in doing for i in c.get("active_intentions") or [])):
        return True
    return False


def _drop_for_parents(world, child, intention_type, how="the child was seen to"):
    """The child's need has been met (by this parent or another): the duty goes from every parent, logged as done -- it
    was only ever removed, so the intention history counted a fed child as a dropped feed_child (1 "done" of 25)."""
    from brain.intention_history import mark
    chars = world.get("characters", {})
    household = (world.get("households") or {}).get(child.get("household_id")) or {}
    for mid in household.get("members", []):
        p = chars.get(mid)
        if p and p.get("active_intentions"):
            if any(i.get("type") == intention_type for i in p["active_intentions"]):
                mark(p, world, intention_type, "done", how, target=child.get("id"))
            p["active_intentions"] = [i for i in p["active_intentions"] if i.get("type") != intention_type]


def tend_child(c, world, intention):
    """A parent's feed-the-child / remind-the-child intention acted on directly, with no model in the loop: these are about the
    most pressing things a household has, and left to the model's choice among dozens of intentions they waited minutes or
    hours (or for ever, when the model server was slow). Called from the agent loop for a parent with nothing in progress.
    Returns True if the parent did it. The child must be on the grid in the same building; a stale intention (the need has gone)
    is dropped from every parent."""
    t = str(intention.get("type", ""))
    child_id = intention.get("child_id")
    child = world.get("characters", {}).get(child_id)
    if not child or child.get("alive") is False:
        c["active_intentions"] = [i for i in c.get("active_intentions", []) if i is not intention]
        return False
    feeding = t.startswith("feed_child_")
    if (feeding and not child.get("_awaiting_caregiver")) or (not feeding and not child.get("_awaiting_reminder")):
        _drop_for_parents(world, child, t)                     # somebody already saw to it
        return False
    if c.get("off_grid") or child.get("off_grid") or not c.get("building_id") or c.get("building_id") != child.get("building_id"):
        return False
    from systems.action_router import _route_feed_child, _route_remind_child
    action = {"type": "feed_child" if feeding else "remind_child", "target_id": child_id}
    (_route_feed_child if feeding else _route_remind_child)(c, world, action)
    _drop_for_parents(world, child, t)
    try:
        from brain.memory import store_memory
        what = "fed" if feeding else "reminded"
        store_memory(c, f"I {what} {child.get('name', 'the child')}.", importance=0.3, tags=["child_care"],
                     people=[child_id], tick=world.get("tick", 0), source="internal")
    except Exception:
        pass
    return True


def tick_child_needs(world):
    """Called on a moderate cadence (see CADENCE["child_care"]). For every
    age_group=="child" character, checks body needs against
    CHILD_NEED_CONFIG and notifies a resolved parent when one is crossed,
    and lazily seeds the baseline accountability contract."""
    from brain.intentions import add_intention

    from core.world_view import where
    for c in where(world.get("characters", {}), lambda e: e.get("age_group") == "child"):   # only the children
        if c.get("alive") is False:
            continue

        parents = _find_parents_for_child(c, world)
        if not parents:
            continue

        _sync_dependents(c, parents, world)

        _ensure_departure_contract(c, parents, world)
        _ensure_bedtime_check_contract(c, parents, world)

        _check_child_room_mess(c, parents, world)
        _check_whereabouts(c, parents, world)

        body = c.get("body", {})
        for need, cfg in CHILD_NEED_CONFIG.items():
            value = body.get(need, 0)
            if value < cfg["threshold"]:
                continue

            # asleep, a child isn't asking for anything (they will be when they wake); and a sleeping parent can't see to
            # it -- the duty goes to a parent who is up (in a 24-hour run "feed the child" went red at 4 am)
            if (c.get("activity") or {}).get("type") == "sleep":
                continue
            awake = [p for p in parents if (p.get("activity") or {}).get("type") != "sleep"]
            if not awake:
                continue
            parents_now = awake
            if cfg["mode"] == "parent_serves" and not any(p.get("building_id") and p.get("building_id") == c.get("building_id")
                                                          for p in awake):
                _send_home(c, world, need)              # away from them: home to be fed (a parent can't feed them there)
            if cfg["mode"] == "parent_serves":
                if c.get("_awaiting_caregiver", {}).get("need") == need:
                    continue
                c["_awaiting_caregiver"] = {"need": need, "tick": world.get("tick", 0)}
                from cpl.lifecycle import interrupt as _cpl_interrupt   # the child calls out: a parent mid-talk hears it
                for parent in parents_now:
                    _cpl_interrupt(world, parent["id"], by=c["id"], kind="child", priority="high")
                    add_intention(parent, {
                        "type":     f"feed_child_{c['id']}",
                        "category": "health",
                        "priority": 85,
                        "reason":   f"{c.get('name', 'your child')} is hungry and can't cook for themselves",
                        "child_id": c["id"],
                    })
            else:
                if c.get("_awaiting_reminder", {}).get("need") == need:
                    continue
                if _recently_reminded(c, world, need):
                    continue
                c["_awaiting_reminder"] = {"need": need, "tick": world.get("tick", 0)}
                for parent in parents_now:
                    add_intention(parent, {
                        "type":     f"remind_child_{c['id']}",
                        "category": "health",
                        "priority": 60,
                        "reason":   f"{c.get('name', 'your child')} needs a reminder about {need}",
                        "child_id": c["id"],
                        "need":     need,
                    })
