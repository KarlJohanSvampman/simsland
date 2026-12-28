# =========================================================
# HOME DEFAULTS
# Sets expense fields used by economy.apply_expenses and
# the schedule generator. Call when creating or loading a home.
# =========================================================

def ensure_home_defaults(home):
    home.setdefault("quality",     0.5)
    home.setdefault("crime_risk",  0.3)
    home.setdefault("vacant",      True)
    home.setdefault("household_id", None)
    # Real dollar value -- what a mortgage against this home is sized to
    # (see systems/loans.py::originate_mortgage()). Not tied to any real
    # square-footage/location model in this codebase; a flat, tunable
    # figure like every other placeholder economic constant here.
    home.setdefault("value",       220000)
    # Weekly recurring costs (currency units per week)
    home.setdefault("rent",        800)   # rent or mortgage payment
    home.setdefault("electricity", 60)    # power bill
    home.setdefault("water",       30)    # water/sewage
    home.setdefault("gasoline",    40)    # estimated weekly fuel (per household)
    home.setdefault("internet",    20)    # broadband
    return home


# =========================================================
# WEEKLY EXPENSE TOTAL FOR A HOME
# =========================================================

def weekly_home_expenses(home, world=None, household=None):
    """Sum all weekly recurring costs for a home, with what policies make of them (systems/policies.py)."""
    if world is not None:
        from systems.policies import cost_factor
        return round(sum(home.get(k, 0) * cost_factor(world, k, household) for k in ("rent", "electricity", "water", "gasoline", "internet")), 2)
    return (
        home.get("rent",        0) +
        home.get("electricity", 0) +
        home.get("water",       0) +
        home.get("gasoline",    0) +
        home.get("internet",    0)
    )


# =========================================================
# GET HOME
# =========================================================

def get_home(

    world,

    home_id
):

    return world.get(
        "homes",
        {}
    ).get(
        home_id
    )


# =========================================================
# GET HOUSEHOLD HOME
# =========================================================

def get_household_home(household, world):
    hid = household.get("home_id")
    if not hid:
        return None
    return get_home(world, hid)


# =========================================================
# VACANCY
# =========================================================

def is_home_vacant(home):
    return home.get("vacant", False)


def get_vacant_homes(world):
    return [
        h for h in world.get("homes", {}).values()
        if h.get("vacant", True)
    ]


# =========================================================
# ASSIGN / VACATE
# =========================================================

def assign_household_to_home(household, home, world=None):
    home["household_id"]     = household["id"]
    home["vacant"]           = False
    household["home_id"]     = home["id"]
    # Restarts the convenience-tracking "settling in" clock (see
    # systems/convenience.py) -- whether this move was chosen or forced,
    # stability toward "established housing" begins counting from here.
    household["home_since_tick"] = world.get("tick", 0) if world else None


def vacate_home(home, household=None):
    home["household_id"] = None
    home["vacant"]       = True
    if household:
        household["home_id"] = None


# =========================================================
# WHERE A FAMILY COULD MOVE (systems/life_plans.py::_move)
# =========================================================

def score_home(home):
    return float(home.get("quality", 0.5)) * 0.4 + (1 - float(home.get("crime_risk", 0.5))) * 0.3 \
        - float(home.get("rent", 0) or 0) / 10000


def home_to_move_to(world, household):
    """The best building nobody has that can be lived in (somewhere to sleep, a toilet), or None."""
    uses = {}
    for p in world.get("props") or []:
        uses.setdefault(p.get("building_id"), set()).update(a.get("interaction") for a in p.get("anchors") or [])
    taken = {b for h in (world.get("households") or {}).values() for b in [h.get("home_id"), *(h.get("building_ids") or [])] if b}
    free = [b for b in world.get("buildings") or [] if b.get("id") not in taken and not b.get("owner_household_id")
            and uses.get(b.get("id"), set()) & {"sleep", "lie_down"} and "use_toilet" in uses[b["id"]]]
    homes = world.get("homes") or {}
    return max(free, key=lambda b: score_home(homes.get(b["id"]) or {}), default=None)
