"""
systems/bedroom_assignment.py

Persistent bedroom *ownership* by age, distinct from systems/room_assignment.py
(which tracks which room a character is currently standing in, a live
positional lookup called every time someone moves). This module answers a
different question: which room is this character's own, long-term.

Policy:
  primary (adult/elderly) -- a spouse/partner pair shares one room as a
                              unit; an unpartnered adult gets their own.
  teen    (age >= 14)      -- private room while rooms remain.
  child   (age < 14)       -- private room while rooms remain, same as
                              teens -- NOT pre-paired. Two siblings only
                              end up sharing because of the general
                              out-of-rooms fallback below, same as any
                              other group would.
If bedrooms run out, the lowest-priority remaining group doubles up into
whatever room is left rather than leaving anyone unassigned -- this is
also what makes multiple children share when the house doesn't have
enough bedrooms for one each.
"""

CHILD_PRIVATE_AGE = 14


def _get_building_for_home(home, world):
    if not home:
        return None
    home_id = home.get("id")
    for building in world.get("buildings", []):
        if building.get("id") == home_id:
            return building
    return None


def _is_partner(a, b):
    rel = a.get("relationships", {}).get(b["id"], {})
    return any(l in rel.get("labels", []) for l in ("spouse", "partner"))


def _group_household_members(members):
    """Split into (primary_units, teens, children) where primary_units is a
    list of 1-2-element lists (partner pairs kept together); teens and
    children are each returned as a flat list, one member per person --
    assign_bedrooms_for_household turns each into its own singleton group,
    same as a solo adult, so every child gets a private room by default.
    Sharing only happens through that function's own out-of-rooms
    fallback, not by pre-pairing here."""
    adults = [m for m in members if m.get("age_group") in ("adult", "elderly")]
    teens  = [m for m in members if m.get("age", 0) >= CHILD_PRIVATE_AGE
              and m.get("age_group") not in ("adult", "elderly")]
    children = [m for m in members if m.get("age", 0) < CHILD_PRIVATE_AGE
                and m.get("age_group") not in ("adult", "elderly")]

    primary_units = []
    used = set()
    for a in adults:
        if a["id"] in used:
            continue
        partner = next((b for b in adults if b["id"] != a["id"]
                         and b["id"] not in used and _is_partner(a, b)), None)
        if partner:
            primary_units.append([a, partner])
            used.add(a["id"])
            used.add(partner["id"])
        else:
            primary_units.append([a])
            used.add(a["id"])

    return primary_units, teens, children


def assign_bedrooms_for_household(household, world):
    from systems.housing import get_household_home

    home = get_household_home(household, world)
    building = _get_building_for_home(home, world)
    if not building and household.get("home_id"):
        # home_id is the building's id (starter houses have no world["homes"] entry)
        building = next((b for b in world.get("buildings") or [] if b.get("id") == household["home_id"]), None)
    if not building:
        return

    rooms = building.get("rooms") or []
    if not rooms:
        # The rooms live in the floorplan, not on the building (live 2026-12-16: no one had a bedroom_id -- this
        # returned here for every home, every sweep)
        try:
            from systems.room_targets import _building_and_rooms
            _b, rooms = _building_and_rooms(world, building.get("id"))
            rooms = rooms or []
        except Exception:                                 # noqa: BLE001
            rooms = []
    # a bedroom is a room typed so, or one with a bed in it (a starter house sleeps the kids in the dining room)
    bed_rooms = {}
    try:
        from systems.privacy import prop_room
        tpls = (world.get("definitions") or {}).get("prop_templates") or {}
        for p in world.get("props") or []:
            if p.get("building_id") == building.get("id") and (
                    "bed" in ((tpls.get(p.get("template")) or {}).get("tags") or [])
                    or str(p.get("template") or "").startswith("bed")):
                r = prop_room(world, p)
                if r:
                    k = str(r).split(":", 1)[-1]
                    bed_rooms[k] = bed_rooms.get(k, 0) + 1
    except Exception:                                     # noqa: BLE001
        pass
    bedrooms = [r for r in rooms if r.get("type") == "bedroom" or r.get("id") in bed_rooms]
    if not bedrooms:
        return
    # the real bedroom and the rooms with more beds go first -- to the couple (live 2026-12-16: the parents got the
    # dining room's one single bed, the kids the bedroom's two)
    bedrooms.sort(key=lambda r: (r.get("type") != "bedroom", -bed_rooms.get(r.get("id"), 0), str(r.get("id"))))

    chars = world.get("characters", {})
    members = [chars[mid] for mid in household.get("members", []) if mid in chars]
    if not members:
        return

    primary_units, teens, children = _group_household_members(members)

    # Priority order: primary units, then teens (solo), then children
    # (solo -- see _group_household_members' docstring for why these
    # aren't pre-paired).
    groups = list(primary_units) + [[t] for t in teens] + [[ch] for ch in children]

    room_idx = 0
    for room in bedrooms:
        room["assigned_to"] = []

    for group in groups:
        if room_idx < len(bedrooms):
            room = bedrooms[room_idx]
            room_idx += 1
        else:
            # Out of rooms: double up -- with their own parent first, then a brother or sister, then the emptiest room
            # (live 2026-12-16: "the last room" put Pamela, 15, in with her grandfather while her mother slept alone)
            room = _room_to_share(group, bedrooms, world)
        room["assigned_to"].extend(m["id"] for m in group)
        for m in group:
            m["bedroom_id"] = room["id"]


def _room_to_share(group, bedrooms, world):
    chars = world.get("characters") or {}
    me = group[0]
    rels = me.get("relationships") or {}

    def rank(room):
        kin = [str((rels.get(o) or {}).get("kinship") or "") for o in room.get("assigned_to") or []]
        if "child" in kin:                                # one of them is my parent (I'm their child)
            return 0
        if "sibling" in kin:
            return 1
        return 2 + len(room.get("assigned_to") or [])
    return min(bedrooms, key=rank)


def tick_bedroom_assignments(world):
    """Cadence-driven sweep (see CADENCE["bedroom_assignment"]). The
    grouping/allocation in assign_bedrooms_for_household is deterministic
    given the same household composition and ages, so simply recomputing
    every sweep is idempotent (no thrash on an unchanged household) and
    automatically picks up new members or an age crossing the private-room
    threshold -- no separate dirty-tracking needed, household sizes here
    are small enough that this is cheap."""
    for household in world.get("households", {}).values():
        assign_bedrooms_for_household(household, world)
