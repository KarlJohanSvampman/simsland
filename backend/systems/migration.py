import random

from systems.housing import (
    get_vacant_homes,
    get_household_home
)


# =========================================================
# HOUSING SCORE
# =========================================================

def score_home(

    household,

    home,

    world
):

    income = household.get(
        "income",
        0
    )

    rent = home.get(
        "rent",
        1000
    )

    quality = home.get(
        "quality",
        0.5
    )

    crime = home.get(
        "crime_risk",
        0.5
    )

    affordability = max(
        0,
        1 - (rent / max(1,income+1))
    )

    return (

        affordability * 0.5 +

        quality * 0.4 +

        (1-crime) * 0.3
    )


# =========================================================
# SHOULD MOVE
# =========================================================

def should_consider_moving(

    household,

    world
):

    stress = household.get(
        "housing_stress",
        0
    )

    current = get_household_home(
        household,
        world
    )

    if not current:
        return True

    # remaining, not amount -- see eviction.py::check_household_for_eviction
    # for why (amount never decreases once a bill's paid down).
    debt = sum(

        b.get("remaining",0)

        for b in household.get(
            "bills_due",
            []
        )
    )

    if debt > 2000:
        return True

    if stress > 0.6:
        return True

    if random.random() < 0.001:
        return True

    return False


# =========================================================
# FIND BETTER HOME
# =========================================================

def find_better_home(

    household,

    world
):

    homes = get_vacant_homes(
        world
    )

    if not homes:
        return None

    scored = []

    for h in homes:

        scored.append(
            (
                score_home(
                    household,
                    h,
                    world
                ),
                h
            )
        )

    scored.sort(
        key=lambda x: x[0],
        reverse=True
    )

    if not scored:
        return None

    best_score, best = scored[0]

    if best_score < 0.3:
        return None

    return best


# =========================================================
# PROCESS MIGRATION
# =========================================================

def check_migration_desires(world):
    """
    Scan all households and emit 'household_wants_to_move' when the
    threshold is crossed. Replaces the old polling process_migration.
    """
    from core.event_bus import emit
    for hid, household in world.get("households", {}).items():
        if household.get("_migration_emitted"):
            continue
        if should_consider_moving(household, world):
            household["_migration_emitted"] = True
            emit("household_wants_to_move", {"household_id": hid})


def process_migration(world):
    """Legacy full-scan — kept for compatibility but no longer called from sim_loop."""
    for household in world.get("households", {}).values():
        if not should_consider_moving(household, world):
            continue
        _do_migrate(household, world)


def _livable(world, building):
    """Has somewhere to sleep and a toilet."""
    uses = {a.get("interaction") for p in world.get("props") or [] if p.get("building_id") == building["id"] for a in p.get("anchors") or []}
    return bool(uses & {"sleep", "lie_down"}) and "use_toilet" in uses


BETTER_BY = 0.05


def _do_migrate(household, world):
    """They move: into a furnished building nobody owns, if it beats the home they have. Live (2026-12-28): this only
    changed which house was on record, for any "vacant" one, however alike -- and nobody went anywhere. All three
    families were on record one house off from where they lived: nobody counted as at home, people were uninvited
    guests in their own kitchen, and a hungry nine-year-old was sent "home" to the neighbours."""
    household["_migration_emitted"] = False               # reset so threshold can re-fire
    from systems.household_manager import move_home
    owned = {b for h in world.get("households", {}).values() for b in [h.get("home_id"), *(h.get("building_ids") or [])] if b}
    free = {b["id"]: b for b in world.get("buildings") or []
            if b.get("id") not in owned and not b.get("owner_household_id") and _livable(world, b)}
    now = get_household_home(household, world)
    here = score_home(household, now, world) if now else 0.0
    best = max(((score_home(household, h, world), h["id"]) for h in get_vacant_homes(world) if h.get("id") in free), default=None)
    if not best or best[0] < max(0.3, here + BETTER_BY):
        return False
    move_home(world, household, free[best[1]])
    household["home_since_tick"] = world.get("tick", 0)
    household["housing_stress"] = float(household.get("housing_stress") or 0) * 0.5
    return True
