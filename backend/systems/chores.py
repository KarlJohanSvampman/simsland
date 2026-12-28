"""
systems/chores.py

Room/zone cleanliness -- the driving mechanism behind the cleaning chores
(laundry_load, wash_dishes_machine/manual, clean_floors, dust_and_wipe --
all run on systems/task_process.py's shared multi-stage engine).

Cleanliness is tracked per ZONE, not per literal navigation room: a zone
is prop.get("room_id") when the building actually has real room
subdivision, else the building_id itself (today's reality for most
households -- see systems/navigation.py's NAV_CACHE fix and the Floorplan
Designer wiki guide for how to actually add rooms). This is honest about
what exists today while staying forward-compatible: the moment a
household gets real rooms, the exact same code starts tracking per-room
automatically, no further changes needed here.
"""

import random
from systems.build_up import builds

CLEANLINESS_MAX = 100.0
CLEANLINESS_MIN = 0.0
PASSIVE_DECAY_PER_TICK = 0.01   # (old flat decay; now mess_costs.json: per person, per activity, ambient)

# How much a completed chore raises its zone's cleanliness by.
CLEAN_CHORE_RESTORE = {
    "clean_floors":         45.0,
    "dust_and_wipe":        35.0,
    "wash_dishes_machine":  20.0,
    "wash_dishes_manual":   20.0,
    "laundry_load":         10.0,
}

# A finished floor / surface clean leaves the room at least this clean -- whatever it started at. Before (live,
# 2026-12-01) a room at 0 came out at 45 after clean_floors, still under a fussy character's threshold, so the same
# room was "dirty" again the moment the chore ended and got cleaned (and argued about) over and over.
CLEANED_AT_LEAST = 90.0
# ...and nobody sees it as dirty for this long after it was cleaned (a spill or two doesn't undo a fresh clean).
CLEAN_GRACE_TICKS = 6 * 3600

# Zones containing a prop whose template/category matches one of these
# keywords get tackled first when a character has several below-threshold
# zones to pick from -- matches the user's own stated priority (bathroom
# and kitchen before anything else).
_PRIORITY_ZONE_KEYWORDS = {
    "bathroom": 3, "toilet": 3, "shower": 3, "bathtub": 3, "tub": 3,
    "kitchen": 3, "sink": 2, "stove": 2, "fridge": 2,
}

# Keyword match against a prop's template/category -- what dust_and_wipe
# actually wipes down (tables, cabinets, benches, shelves, sinks,
# toilets, bathtubs, showers, windows).
_SURFACE_KEYWORDS = (
    "table", "cabinet", "shelf", "bench", "counter", "vanity",
    "sink", "toilet", "shower", "tub", "window", "desk", "dresser",
)
MAX_SURFACES_PER_WIPE = 6
MAX_DISHES_PER_WASH = 8

# Tools clean_floors' combined sweep/vacuum/scrub needs -- the user's
# own explicit ask: scrubbing needs a mop + a water-filled bucket,
# vacuuming needs a vacuum cleaner AND a power outlet in the zone
# (systems/electrical.py). Sweeping itself isn't gated on anything
# (never asked for).
MOP_TEMPLATE_ID = "mop"
BUCKET_TEMPLATE_ID = "bucket"
VACUUM_CLEANER_TEMPLATE_ID = "vacuum_cleaner"


# =========================================================
# ZONE RESOLUTION
# =========================================================

def zone_key_for_prop(prop):
    return prop.get("room_id") or prop.get("building_id")


def zone_key_for_character(c):
    return c.get("room_id") or c.get("building_id")


def _household_building_id(world, household):
    return household.get("home_id") if household else None


def kitchen_zone_key(world, household):
    """The zone a household's kitchen appliances sit in -- used to credit
    a finished dishwashing chore against the right zone. Falls back to
    the household's home building generally if no fridge/sink is found
    (e.g. a household with no kitchen props placed yet)."""
    building_id = _household_building_id(world, household)
    if not building_id:
        return None
    for prop in world.get("props", []):
        if prop.get("building_id") != building_id:
            continue
        tmpl = (prop.get("template") or "").lower()
        if "fridge" in tmpl or "kitchen_sink" in tmpl or "stove" in tmpl or "dishwasher" in tmpl:
            return zone_key_for_prop(prop)
    return building_id


# =========================================================
# CLEANLINESS VALUE
# =========================================================

def get_room_cleanliness(world, zone_key):
    if not zone_key:
        return CLEANLINESS_MAX
    level = world.setdefault("room_cleanliness", {}).get(zone_key, CLEANLINESS_MAX)
    try:                                                  # things left lying in it (systems/litter.py)
        from systems.litter import cleanliness_penalty
        level -= cleanliness_penalty(world, zone_key)
    except Exception:                                     # noqa: BLE001
        pass
    return max(CLEANLINESS_MIN, level)


def adjust_room_cleanliness(world, zone_key, delta):
    if not zone_key:
        return
    store = world.setdefault("room_cleanliness", {})
    current = store.get(zone_key, CLEANLINESS_MAX)
    store[zone_key] = max(CLEANLINESS_MIN, min(CLEANLINESS_MAX, current + delta))


def mark_zone_cleaned(world, zone_key, restore):
    """A floor / surface chore finished in zone_key: up by restore, to at least CLEANED_AT_LEAST, and remembered as
    just cleaned (see recently_cleaned)."""
    if not zone_key:
        return
    store = world.setdefault("room_cleanliness", {})
    current = store.get(zone_key, CLEANLINESS_MAX)
    store[zone_key] = min(CLEANLINESS_MAX, max(CLEANED_AT_LEAST, current + restore))
    world.setdefault("room_cleaned_tick", {})[zone_key] = world.get("tick", 0)
    try:                                                  # whatever was left lying in it is picked up too
        from systems.litter import clear_zone
        clear_zone(world, zone_key)
    except Exception:                                     # noqa: BLE001
        pass


def recently_cleaned(world, zone_key):
    at = (world.get("room_cleaned_tick") or {}).get(zone_key)
    return at is not None and world.get("tick", 0) - at < CLEAN_GRACE_TICKS


def home_zones(world, building_id):
    """Every cleanliness zone in a building (its rooms, or the building itself when it has none)."""
    zones = set()
    for prop in world.get("props", []):
        if prop.get("building_id") != building_id:
            continue
        zk = zone_key_for_prop(prop)
        if zk:
            zones.add(zk)
    for zk in (world.get("room_cleanliness") or {}):
        if zk == building_id or str(zk).startswith(f"{building_id}:"):
            zones.add(zk)
    if not zones and building_id:
        zones.add(building_id)
    return zones


def zone_to_clean(world, c, wanted=None):
    """Which zone a floor / surface chore this character starts actually cleans: the zone they set out to clean
    (the clean_zone intention's), if it's in the building they're in; else the dirtiest zone there; else where they
    stand. Before (live, 2026-12-01) it was always where they stood -- someone bothered by the living room at 0 went
    and dusted wherever they happened to be (the kitchen, already 99), the living room never got any cleaner, and they
    were bothered by it again 30 seconds later, every 30 seconds, for days."""
    here = zone_key_for_character(c)
    building_id = c.get("building_id")
    if not building_id:
        return here
    zones = home_zones(world, building_id)
    if wanted and wanted in zones:
        return wanted
    dirtiest = min(zones, key=lambda zk: (get_room_cleanliness(world, zk), zk != here), default=None)
    if dirtiest is not None and get_room_cleanliness(world, dirtiest) < CLEANLINESS_MAX:
        return dirtiest
    return here


# ── how rooms get dirty (simulations/<sim>/mess_costs.json; the user, 2026-12-03) ─────────────────────────────────────
# A room loses cleanliness for the people in it (every interval, per person, asleep counting less) and for what they
# do there (every finished activity costs its own amount -- cooking a lot, a shower some, watching TV a little,
# cleaning nothing). Before, rooms only dirtied by a flat 0.01 every 30 s and an occasional spill.

_MESS = {"mtime": None, "data": None}


def mess_costs(sim_id="default"):
    import json, os
    from core.definitions import BASE
    path = BASE / sim_id / "mess_costs.json"
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {}
    if _MESS["mtime"] != mt:
        try:
            with open(path, encoding="utf-8") as f:
                _MESS["data"] = json.load(f)
            _MESS["mtime"] = mt
        except (OSError, ValueError) as exc:
            print(f"[chores] mess_costs.json: {exc!r}")
            return _MESS["data"] or {}
    return _MESS["data"] or {}


def _category_of(activity_type):
    try:
        from core.definitions import load_definitions
        return ((load_definitions("default").get("activity_templates") or {}).get(activity_type) or {}).get("category")
    except Exception:                                     # noqa: BLE001
        return None


def mess_cost(activity_type):
    """How much cleanliness one finished `activity_type` costs the room it was done in."""
    import re
    m = mess_costs()
    t = str(activity_type or "")
    by = m.get("by_activity") or {}
    if t in by:
        return float(by[t])
    for pat, cost in m.get("by_keyword") or []:
        if re.search(pat, t, re.I):
            return float(cost)
    cat = _category_of(t)
    if cat and cat in (m.get("by_category") or {}):
        return float(m["by_category"][cat])
    return float(m.get("default", 0.5))


def activity_mess(c, world, activity_type):
    """A finished activity dirties the room it was done in by its cost (activities.py::complete_activity)."""
    cost = mess_cost(activity_type)
    zone = zone_key_for_character(c)
    if cost > 0 and zone:
        adjust_room_cleanliness(world, zone, -cost)
    return cost


def tick_room_cleanliness_decay(world):
    """Every interval (core/flow.py PROCESS `cleanliness`): each room loses per_person for everyone in it (asleep:
    asleep_factor of a person), and every room on record loses ambient. Rooms nobody has ever been in stay implicitly
    at CLEANLINESS_MAX (get_room_cleanliness's default)."""
    m = mess_costs()
    per, asleep_f, ambient = float(m.get("per_person", 1.0)), float(m.get("asleep_factor", 0.25)), float(m.get("ambient", 0.3))
    people = {}
    for c in (world.get("characters") or {}).values():
        if not isinstance(c, dict) or c.get("alive") is False or c.get("off_grid") or c.get("is_workplace_npc"):
            continue
        zone = zone_key_for_character(c)
        if not zone:
            continue
        asleep = (c.get("activity") or {}).get("type") == "sleep"
        people[zone] = people.get(zone, 0.0) + (asleep_f if asleep else 1.0)
    store = world.setdefault("room_cleanliness", {})
    for zone in set(store) | set(people):
        adjust_room_cleanliness(world, zone, -(ambient + per * people.get(zone, 0.0)))


# =========================================================
# ZONE PRIORITY (bathroom/kitchen first)
# =========================================================

def zone_priority_weight(world, zone_key):
    best = 0
    for prop in world.get("props", []):
        if zone_key_for_prop(prop) != zone_key:
            continue
        haystack = f"{prop.get('category', '')} {prop.get('template', '')}".lower()
        for keyword, weight in _PRIORITY_ZONE_KEYWORDS.items():
            if keyword in haystack:
                best = max(best, weight)
    return best


def worst_zone_below_threshold(world, c):
    """Every zone in this character's own building that's below their
    cleanliness_threshold, worst-scoring first (priority-weighted, then
    dirtiest). Returns None if nothing qualifies."""
    threshold = c.get("cleanliness_threshold", 40)
    building_id = c.get("building_id")
    if not building_id:
        return None

    candidates = []
    for zk in home_zones(world, building_id):
        if recently_cleaned(world, zk):
            continue                    # just cleaned: not dirty yet, whatever a spill did since
        level = get_room_cleanliness(world, zk)
        if level < threshold:
            candidates.append((zk, level, zone_priority_weight(world, zk)))
    if not candidates:
        return None
    candidates.sort(key=lambda t: (-t[2], t[1]))
    return candidates[0][0]


# =========================================================
# ZONE -> CHORE MAPPING
# =========================================================

def has_dishwasher(world, household):
    building_id = _household_building_id(world, household)
    if not building_id:
        return False
    return any(
        p.get("building_id") == building_id and p.get("template") == "dishwasher"
        for p in world.get("props", [])
    )


def chore_activity_for_zone(world, c, zone_key):
    """Which activity_type should this character start to clean this
    zone? Dishes are judged household-wide (dirty_dishes isn't zone-
    scoped); dust_and_wipe needs no tools at all and is always available.
    clean_floors additionally requires its tools (see clean_floors_ready
    below) -- a household without them just never gets offered it,
    falling back to dust_and_wipe instead."""
    household = world.get("households", {}).get(c.get("household_id"))
    if household and dirty_dish_count(household) > 0:
        return "load_dishwasher" if has_dishwasher(world, household) else "wash_dishes"
    if clean_floors_ready(c, world, zone_key):
        return random.choice(("clean_floors", "dust_and_wipe"))
    return "dust_and_wipe"


def find_mop(c, world):
    return _find_item_of_template(c, world, MOP_TEMPLATE_ID)


def find_bucket(c, world):
    return _find_item_of_template(c, world, BUCKET_TEMPLATE_ID)


def find_vacuum_cleaner(c, world):
    return _find_item_of_template(c, world, VACUUM_CLEANER_TEMPLATE_ID)


def clean_floors_ready(c, world, zone_key):
    """Everything clean_floors' combined sweep/vacuum/scrub needs is on
    hand -- mop + a water-filled bucket (brought along, per the user's
    own framing -- no literal live position/distance tracking during the
    chore, same simplification every other multi-stage chore in this
    engine already makes) for scrubbing, a vacuum cleaner + a power
    outlet actually present in the zone for vacuuming."""
    mop, _ = find_mop(c, world)
    if not mop:
        return False
    bucket, _ = find_bucket(c, world)
    if not bucket:                  # an empty one is filled at the tap when they start (nothing else ever filled it)
        return False
    vacuum, _ = find_vacuum_cleaner(c, world)
    if not vacuum:
        return False
    from systems.electrical import zone_has_power_outlet
    if not zone_has_power_outlet(world, zone_key):
        return False
    return True


# =========================================================
# DIRTY DISHES (household-scoped, a count, not per-instance items --
# see chore_templates["wash_dishes_manual"]'s _per_item_note)
# =========================================================

def dirty_dish_count(household):
    return household.get("dirty_dishes", 0) if household else 0


def add_dirty_dishes(household, amount=1, source=None, eater=None, tick=0):
    """One more dirty dish on the household's count. With `source` (the dish that was eaten) there is also a real dirty-plate item
    left behind, in household["dirty_items"], recording what was on it and who left it."""
    if household is None:
        return
    household["dirty_dishes"] = household.get("dirty_dishes", 0) + amount
    if source is not None:
        household.setdefault("dirty_items", []).append({
            "id": f"dirty_{len(household.get('dirty_items', []))}_{tick}", "template_id": "dirty_plate",
            "name": f"Dirty plate ({source.get('dish_name') or source.get('name') or 'plate'})", "from": source.get("dish_name") or source.get("name"),
            "left_by": eater.get("id") if eater else None, "building_id": eater.get("building_id") if eater else None, "tick": tick})


def dirty_items(household):
    return (household or {}).get("dirty_items", [])


def clear_dirty_dishes(household):
    if household is None:
        return
    household["dirty_dishes"] = 0
    household["dirty_items"] = []


def dish_count_for_wash(household):
    return max(1, min(MAX_DISHES_PER_WASH, dirty_dish_count(household) or 1))


# =========================================================
# SURFACES (dust_and_wipe's per-item target count)
# =========================================================

def surface_count_in_zone(world, zone_key):
    count = 0
    for prop in world.get("props", []):
        if zone_key_for_prop(prop) != zone_key:
            continue
        haystack = f"{prop.get('template', '')}".lower()
        if any(keyword in haystack for keyword in _SURFACE_KEYWORDS):
            count += 1
    return min(MAX_SURFACES_PER_WIPE, count) if count else 1


# =========================================================
# THE DRIVING MECHANISM -- called on a slow cadence (see sim_loop.py)
# per character, not every tick: add_intention() already de-duplicates
# same-type entries, so re-running this while a zone stays dirty is
# harmless, but nagging specifically gets its own once-a-day cooldown
# below so a persistent mess doesn't pile up a fresh grievance every
# cadence hit.
# =========================================================

# Traits that push toward speaking up (nag) vs. just handling it quietly
# (self-clean). Everyone else is a coin flip.
_NAG_LEANING_TRAITS = {"impatient", "stubborn"}
_SELF_CLEAN_LEANING_TRAITS = {"passive", "diplomatic", "calm", "patient", "forgiving"}
NAG_COOLDOWN_TICKS = 86400  # ~1 sim day, matches this codebase's usual day-key cadence


def _wants_to_nag(c):
    tr = set(c.get("traits", [])) | set(c.get("personality_traits", []))
    if tr & _NAG_LEANING_TRAITS:
        return builds(c, "nags", 0.7)
    if tr & _SELF_CLEAN_LEANING_TRAITS:
        return builds(c, "nags", 0.2)
    return builds(c, "nags", 0.45)


def _find_someone_to_blame(world, c):
    """No real per-action mess attribution exists (cleanliness is a
    decaying zone value, not tied to who specifically dirtied it) -- so
    "who's responsible" is a household-mate roll, same honesty-light
    spirit as a real nag not always being perfectly justified. Returns
    None if there's nobody else to blame (e.g. living alone)."""
    household_id = c.get("household_id")
    if not household_id:
        return None
    from systems.family_roles import in_charge_of
    mates = [
        other for other in world.get("characters", {}).values()
        if other.get("household_id") == household_id
        and other.get("id") != c.get("id")
        and other.get("alive", True)
        and not in_charge_of(world, other, c)           # a teen doesn't blame their parents for the mess
    ]
    return random.choice(mates) if mates else None


SPILL_CHANCE = 0.06
SPILL_CLEANLINESS_HIT = 15.0


def maybe_spill(c, world):
    """Called from activities.py::complete_activity() on finishing eating
    or drinking -- a small, real chance of an accidental mess, an acute
    version of the same ambient dirtying tick_room_cleanliness_decay
    already causes passively, just immediate and attributable to a
    specific moment. No separate reactive pipeline needed here:
    maybe_react_to_mess() below (same cleanliness cadence) already
    notices any zone that crosses below a character's own threshold and
    nags/blames/self-cleans generically, regardless of why it got dirty."""
    if random.random() >= SPILL_CHANCE:
        return
    zone_key = zone_key_for_character(c)
    if not zone_key:
        return
    adjust_room_cleanliness(world, zone_key, -SPILL_CLEANLINESS_HIT)
    from systems.debug_log import log_debug_event
    log_debug_event(c, world, "reaction", "Oops -- spilled a little.")


def maybe_react_to_mess(c, world):
    """Called from sim_loop.py on a slow per-character cadence. Finds the
    worst zone this character can see that's below their own
    cleanliness_threshold and either nags about it (feeds the dormant
    "left_mess" grievance -- see grievances.py -- into the real
    grievance -> confrontation_desired -> conflict_pipeline.py negotiation
    -> social_contracts.py pipeline) or just goes and does the matching
    chore themselves.

    A child doesn't: the house is the grown-ups' business (systems/family_roles.py) -- they neither blame anyone for
    the mess nor set out to clean it on their own. A teen doesn't blame the grown-ups in charge of them."""
    from systems.family_roles import is_child
    if is_child(c):
        return
    zone_key = worst_zone_below_threshold(world, c)
    if not zone_key:
        return

    if _wants_to_nag(c):
        last = c.get("_last_mess_nag", {})
        tick = world.get("tick", 0)
        if tick - last.get(zone_key, -NAG_COOLDOWN_TICKS) < NAG_COOLDOWN_TICKS:
            return
        # Only someone who actually left something lying here is blamed (systems/litter.py) -- not a random
        # housemate for a room that just got dusty (the user, 2026-12-15: so many arguments about "leaving a mess").
        from systems.litter import who_to_blame
        target = who_to_blame(world, c, zone_key)
        if target:
            from systems.grievances import add_grievance
            add_grievance(c, target["id"], "left_mess", world, details={"zone_key": zone_key})
            c.setdefault("_last_mess_nag", {})[zone_key] = tick
            return
        # Nobody to blame (lives alone, etc.) -- fall through to self-clean.

    # Dirtier = more pressing: 45 just under their threshold, up to 80 for a filthy room -- at a flat 45 it lost its
    # place on the list to everything else (62 dropped, 5 done in a day) and the mess became the top conversation.
    threshold = c.get("cleanliness_threshold", 40) or 40
    level = get_room_cleanliness(world, zone_key)
    priority = int(45 + 35 * max(0.0, min(1.0, (threshold - level) / threshold)))
    from brain.intentions import add_intention
    add_intention(c, {
        "type":     "clean_zone",
        "category": "chores",
        "priority": priority,
        "reason":   "mess",
        "zone_key": zone_key,
    })


# =========================================================
# INSPIRATION -- watching a housemate actually clean up rubs off on you.
# Two effects, both reusing existing engines rather than a new one:
# a slow personality-drift toward "organized" (systems/peer_influence.py's
# real trait-adoption accumulator -- ~15 reinforcements before it can
# actually promote, so this is a many-tick-later payoff, not instant),
# plus a short-lived immediate nudge (a temporary intention) since the
# trait accumulator alone is too slow to read as "inspired to get to it
# soon" the way the user described.
# =========================================================

INSPIRATION_NUDGE_PRIORITY = 30


def maybe_inspire_witnesses(household, process, world):
    participants = process.get("participants") or []
    if not participants:
        return
    source = world.get("characters", {}).get(participants[0])
    if not source:
        return

    for other in world.get("characters", {}).values():
        if other.get("id") in participants:
            continue
        if other.get("household_id") != household.get("id"):
            continue
        if other.get("building_id") != source.get("building_id"):
            continue   # not actually home to notice
        if other.get("alive") is False:
            continue
        from systems.family_roles import is_child
        if is_child(other):
            continue                    # a child watching someone clean isn't moved to clean the house

        from systems.peer_influence import record_positive_exposure
        record_positive_exposure(other, source, "organized", world)

        # Short-term "seeing that just now makes me want to do mine too"
        # nudge -- low priority (below the real driving reaction at 45),
        # so it's easy to override but still real: a below-threshold zone
        # this witness has been putting off gets a small push.
        zone_key = worst_zone_below_threshold(world, other)
        if zone_key:
            from brain.intentions import add_intention
            add_intention(other, {
                "type":     "clean_zone",
                "category": "chores",
                "priority": INSPIRATION_NUDGE_PRIORITY,
                "reason":   f"watching {source.get('name', 'them')} clean up made you want to tidy too",
                "zone_key": zone_key,
            })


# =========================================================
# PLANT CARE -- watering, weeding, harvesting. Raw plant-state mechanics
# (water_plant/pull_weed, growth/moisture/weed ticking) live in systems/
# plants.py; this module owns the same "driving mechanism" role for
# plants that it already does for room cleanliness -- deciding WHEN a
# character bothers, and WHICH real plant props get acted on when they
# do. "A household's plants" means every living plant prop
# (plant_state present) whose household_id matches -- potted plants get
# this via the ordinary building-ownership backfill (schema_defaults.py/
# room_assignment.py) since they sit inside an owned building; outdoor
# soil-grown plants have no building_id (no floorplan out there), so
# plants.py::plant_seed() stamps it directly at planting time. No real
# "garden room"/greenhouse floorplan concept exists in this codebase
# (confirmed via grep) -- indoor vs. outdoor is just the pot/soil,
# carryable/not-carryable distinction plants.py already has; both are
# tended identically here.
# =========================================================

WATERING_CAN_TEMPLATE_ID = "watering_can"
WATERING_CAN_CAPACITY = 10          # one full fill waters up to 10 plants
PLANT_WATER_MOISTURE_CUTOFF = 90    # top up anything not near-full once actually watering
MAX_PLANTS_PER_WEEDING = 8
MAX_PLANTS_PER_HARVEST = 8


def household_plant_props(world, household_id):
    if not household_id:
        return []
    return [
        p for p in world.get("props", [])
        if p.get("plant_state") and p.get("household_id") == household_id
    ]


def _find_item_of_template(c, world, template_id):
    """Character's own inventory/held_stack first, then any household
    storage prop (e.g. the "garden" prop's outdoor_gear storage) in the
    home building. Returns (item, source_container_or_None) -- source is
    None when the item is directly on the character (nothing to write
    back into). Shared search shape for every "does anyone in this
    household own a <tool>" chore-gating check below."""
    for item in list(c.get("inventory", [])) + list(c.get("held_stack", [])):
        if item.get("template_id") == template_id:
            return item, None

    household = world.get("households", {}).get(c.get("household_id"))
    building_id = household.get("home_id") if household else None
    if not building_id:
        return None, None

    from systems.containers import ensure_prop_storage
    for prop in world.get("props", []):
        if prop.get("building_id") != building_id:
            continue
        storage = ensure_prop_storage(prop, world)
        if not storage:
            continue
        for item in storage.get("items", []):
            if item.get("template_id") == template_id:
                return item, storage
    # kept loose in the house -- too big for any cupboard (a vacuum cleaner, home_stock.keep_loose) -- or lying about.
    # (Live 2026-12-17: only cupboards were searched, so the vacuum was never found and floors were never cleaned.)
    homes = {building_id} | set((household or {}).get("building_ids") or [])
    for item in (world.get("placed_items") or {}).values():
        if isinstance(item, dict) and item.get("template_id") == template_id and item.get("building_id") in homes:
            return item, None
    return None, None


def find_watering_can(c, world):
    return _find_item_of_template(c, world, WATERING_CAN_TEMPLATE_ID)


def plants_needing_water(world, household_id, cap=WATERING_CAN_CAPACITY):
    plants = household_plant_props(world, household_id)
    thirsty = [
        p for p in plants
        if p.get("plant_state", {}).get("moisture", 100) < PLANT_WATER_MOISTURE_CUTOFF
    ]
    thirsty.sort(key=lambda p: p["plant_state"]["moisture"])
    return thirsty[:max(0, cap)]


def plants_needing_weeding(world, household_id, cap=MAX_PLANTS_PER_WEEDING):
    from systems.plants import HIGH_WEED_THRESHOLD
    plants = household_plant_props(world, household_id)
    weedy = [
        p for p in plants
        if p.get("plant_state", {}).get("weed_level", 0) >= HIGH_WEED_THRESHOLD
    ]
    weedy.sort(key=lambda p: -p["plant_state"]["weed_level"])
    return weedy[:cap]


def plants_ready_to_harvest(world, household_id, cap=MAX_PLANTS_PER_HARVEST):
    plants = household_plant_props(world, household_id)
    ready = [p for p in plants if p.get("items")]
    return ready[:cap]


def maybe_tend_plants(c, world):
    """Called from sim_loop.py on the same cadence as tick_plants. Mirrors
    maybe_react_to_mess's nag-vs-self-handle shape exactly, reusing the
    SAME cleanliness_threshold trait field as the "how much do I tolerate
    before I react" tolerance -- a deliberate reuse (both represent the
    same underlying personality axis) rather than a second trait-derived
    number. Checked worst-first: thirsty plants outrank weedy ones, which
    outrank ripe-but-unpicked ones. Ripe produce sitting unpicked isn't
    anyone's fault to nag about, so harvesting always just gets a direct
    intention, no blame/grievance path."""
    household_id = c.get("household_id")
    if not household_id:
        return
    if not household_plant_props(world, household_id):
        return

    threshold = c.get("cleanliness_threshold", 40)
    tick = world.get("tick", 0)

    thirsty = plants_needing_water(world, household_id)
    if thirsty and thirsty[0]["plant_state"]["moisture"] < threshold:
        if _wants_to_nag(c):
            last = c.get("_last_plant_nag", {})
            if tick - last.get("water_plants", -NAG_COOLDOWN_TICKS) < NAG_COOLDOWN_TICKS:
                return
            target = _find_someone_to_blame(world, c)
            if target:
                from systems.grievances import add_grievance
                add_grievance(c, target["id"], "neglected_plants", world,
                               details={"chore": "water_plants"})
                c.setdefault("_last_plant_nag", {})["water_plants"] = tick
                return
        can, _source = find_watering_can(c, world)
        if can:
            from brain.intentions import add_intention
            add_intention(c, {
                "type":     "water_plants",
                "category": "chores",
                "priority": 45,
                "reason":   "the plants need watering",
            })
        return

    weedy = plants_needing_weeding(world, household_id)
    if weedy:
        if _wants_to_nag(c):
            last = c.get("_last_plant_nag", {})
            if tick - last.get("weed_plants", -NAG_COOLDOWN_TICKS) < NAG_COOLDOWN_TICKS:
                return
            target = _find_someone_to_blame(world, c)
            if target:
                from systems.grievances import add_grievance
                add_grievance(c, target["id"], "neglected_plants", world,
                               details={"chore": "weed_plants"})
                c.setdefault("_last_plant_nag", {})["weed_plants"] = tick
                return
        from brain.intentions import add_intention
        add_intention(c, {
            "type":     "weed_plants",
            "category": "chores",
            "priority": 40,
            "reason":   "weeds are taking over the plants",
        })
        return

    ready = plants_ready_to_harvest(world, household_id)
    if ready:
        from brain.intentions import add_intention
        add_intention(c, {
            "type":     "harvest_plants",
            "category": "chores",
            "priority": 35,
            "reason":   "there's ripe produce ready to pick",
        })


def personal_mess_active(c, world):
    """Alive, on the map, a real character (core/flow.py PERCHAR `personal_mess`)."""
    return c.get("alive", True) and not c.get("off_grid") and not c.get("is_workplace_npc")


def personal_mess_for(c, world):
    """Their own reaction to mess, wish to redecorate, and clothes getting dirty."""
    from systems.refurnishing import maybe_want_to_redecorate
    from systems.clothing import tick_clothing_dirty
    maybe_react_to_mess(c, world)
    maybe_want_to_redecorate(c, world)
    tick_clothing_dirty(c, world)
