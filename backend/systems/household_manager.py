"""
systems/household_manager.py

Household administration: family name, owned floorplans (building_ids),
and member characters — driven by the mailbox prop's admin modal
(frontend), routed through backend/api/household.py.

housing.py's home_id/homes system (a single abstract rent/bills unit per
household) used to be genuinely disconnected from the real building a
household actually lives in -- home_id was never set anywhere in this
file, confirmed live (a household built through the real create_
household -> assign_building_to_household -> add_member_to_household
flow always had home_id=None), so get_household_home() always returned
None and economy.py::apply_expenses() silently fell back to its flat
$150/week placeholder for every household in the game regardless of
their actual home. _ensure_household_housing_setup() below reconciles
this -- home_id now tracks the first building a household is assigned
(a household that later acquires a SECOND building keeps its original
home_id, matching the spirit of "independent, not forced 1:1" this
docstring used to describe) -- and, once the household actually has both
a home and a member to be the borrower, originates its starter mortgage
and enrolls mandatory home insurance (systems/loans.py::
originate_mortgage, systems/subscriptions.py) -- per explicit user
direction, every household starts with both. Idempotent, called from
both assign_building_to_household() and add_member_to_household() since
generate_world.py's real call order assigns the building BEFORE the
member exists to borrow against.
"""

from uuid import uuid4
from core import scheduler as _scheduler
from systems.schema_defaults import ensure_household_defaults


def create_household(world, name):
    h = {"id": str(uuid4()), "name": name}
    ensure_household_defaults(h)
    world["households"][h["id"]] = h
    return h


def _ensure_household_housing_setup(world, household):
    home_id = household.get("home_id")
    if not home_id:
        return
    from systems.housing import ensure_home_defaults
    home = world.setdefault("homes", {}).setdefault(home_id, {"id": home_id})
    ensure_home_defaults(home)
    home["household_id"] = household["id"]
    home["vacant"] = False

    from systems.loans import originate_mortgage
    originate_mortgage(world, household, home)

    from systems.subscriptions import has_home_insurance, subscribe_household, default_home_insurance_service_id
    if not has_home_insurance(household):
        default_id = default_home_insurance_service_id(world.get("definitions", {}))
        if default_id:
            subscribe_household(world, household, default_id)


def assign_building_to_household(world, building, household):
    old_hid = building.get("owner_household_id")
    if old_hid and old_hid != household["id"]:
        old = world["households"].get(old_hid)
        if old and building["id"] in old.get("building_ids", []):
            old["building_ids"].remove(building["id"])
    building["owner_household_id"] = household["id"]
    if building["id"] not in household["building_ids"]:
        household["building_ids"].append(building["id"])
    # NOT setdefault -- ensure_household_defaults() already puts a real
    # "home_id": None key on every household at creation, so setdefault
    # would be a no-op (the key already exists, just with a None value).
    if household.get("home_id") is None:
        household["home_id"] = building["id"]
    _ensure_household_housing_setup(world, household)


def move_home(world, household, building):
    """The household moves into `building`: their old home is left vacant, the new one is theirs and their home, every
    member's home is it, with a key and a bed (live 2026-12-14: the Moores' home, 100 Placeholder Street, had no
    furniture and they slept at the Carters', while 102 next door stood furnished and empty -- assign_building only sets
    a home when there is none, so a household could never be moved)."""
    old_id = household.get("home_id")
    if old_id == building["id"]:
        return False
    for b in world.get("buildings") or []:
        if b.get("id") == old_id and b.get("owner_household_id") == household["id"]:
            unassign_building(b, household)
    old_home = (world.get("homes") or {}).get(old_id)
    if old_home is not None and old_home.get("household_id") == household["id"]:
        old_home["household_id"] = None
        old_home["vacant"] = True
    household["home_id"] = None
    assign_building_to_household(world, building, household)       # sets home_id (it's None now) and the housing setup
    for cid in household.get("members") or []:
        c = (world.get("characters") or {}).get(cid)
        if not c:
            continue
        if c.get("home_id") in (None, old_id):
            c["home_id"] = building["id"]
        _grant_household_keys(world, c, household)
    try:
        from systems.household_beds import ensure_household_beds
        ensure_household_beds(world, household)
    except Exception as exc:                              # noqa: BLE001
        print(f"[household] move: beds: {exc!r}")
    return True


def unassign_building(building, household=None):
    building["owner_household_id"] = None
    if household and building["id"] in household.get("building_ids", []):
        household["building_ids"].remove(building["id"])


def add_member_to_household(world, character, household):
    old_hid = character.get("household_id")
    if old_hid and old_hid != household["id"]:
        old = world["households"].get(old_hid)
        if old and character["id"] in old.get("members", []):
            old["members"].remove(character["id"])
    character["household_id"] = household["id"]
    if character["id"] not in household["members"]:
        household["members"].append(character["id"])
    _grant_household_keys(world, character, household)
    _ensure_household_housing_setup(world, household)
    try:
        from systems.household_beds import ensure_household_beds      # a bed for everyone who lives there
        ensure_household_beds(world, household)
        from systems.household_pantry import stock_pantry        # and something in the fridge, once
        stock_pantry(world, household)
    except Exception as exc:
        print(f"[household_beds] could not add beds or food for {household.get('name')}: {exc!r}")


def _grant_household_keys(world, character, household):
    """House/car/mailbox keys, granted for whichever the household
    actually has -- called on every join (not just generation-time) since
    a household's building/car/mailbox can be assigned after a character
    already lives there. has_key_for()/has_key_for_ref() guard against
    duplicate grants on repeat calls (e.g. re-adding an existing member)."""
    from systems.personal_items import (
        make_house_key, has_key_for, make_key, has_key_for_ref,
    )
    from systems.vehicles import household_car
    from systems.props import get_props_by_template

    home_id = household["id"]
    if household.get("building_ids") and not has_key_for(character, home_id):
        character.setdefault("inventory", []).append(
            make_house_key(home_id=home_id, building_id=household["building_ids"][0],
                            owner_id=character["id"]))

    car = household_car(world, home_id)
    if car and not has_key_for_ref(character, "car", car["id"]):
        character.setdefault("inventory", []).append(
            make_key("car", car["id"], owner_id=character["id"]))

    for mailbox in get_props_by_template(world, "mailbox"):
        if mailbox.get("household_id") == home_id and not has_key_for_ref(character, "mailbox", mailbox["id"]):
            character.setdefault("inventory", []).append(
                make_key("mailbox", mailbox["id"], owner_id=character["id"]))


def remove_member_from_household(character, household):
    character["household_id"] = None
    if character["id"] in household.get("members", []):
        household["members"].remove(character["id"])


def repair_homes(world, entry=None):
    """The house on record is the one they live in. home_id drifted from building_ids until 2026-12-28 (a job that moved them on paper only)."""
    buildings = {b.get("id"): b for b in world.get("buildings") or []}
    chars, fixed = world.get("characters") or {}, []
    for hh in (world.get("households") or {}).values():
        theirs = [b for b in hh.get("building_ids") or [] if b in buildings and buildings[b].get("owner_household_id") in (None, hh["id"])]
        if not theirs or hh.get("evicted") or hh.get("home_id") in theirs:
            continue
        was, hh["home_id"] = hh.get("home_id"), theirs[0]
        fixed.append(f"{hh.get('name')}: {was} -> {theirs[0]}")
        for cid in hh.get("members") or []:
            c = chars.get(cid) or {}
            if c.get("home_id"):
                c["home_id"] = theirs[0]
            for i in c.get("inventory") or []:
                if i.get("object_type") == "key" and i.get("home_id") == hh["id"]:
                    i["building_id"] = theirs[0]
    if not fixed:
        return []
    print("[household] homes put right: " + "; ".join(fixed))
    lives = {h.get("home_id"): h["id"] for h in world["households"].values() if h.get("home_id")}
    from systems.housing import ensure_home_defaults
    homes = world.setdefault("homes", {})
    for bid in lives:
        ensure_home_defaults(homes.setdefault(bid, {"id": bid}))
    for bid, home in homes.items():
        home["household_id"], home["vacant"] = lives.get(bid), bid not in lives
    from systems.guests import _owner                    # who is a guest was worked out from the wrong record
    for c in chars.values():
        c.pop("_sent_away", None)
        if c.pop("guest_visit", None):
            _scheduler.cancel_owner(world, _owner(c))
    return fixed


_scheduler.register_recurring("homes", repair_homes, 600, 3)
