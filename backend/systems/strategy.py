import random


# =========================================================
# RESOLVE STRATEGY
# =========================================================

def resolve_strategy(

    c,

    world,

    intention
):

    t = intention.get(
        "type"
    )

    # =====================================================
    # HUNGER
    # =====================================================
    # body_intentions.py::generate_body_intentions() actually creates
    # {"type": "eat_food", ...} -- "satisfy_hunger" was never the real
    # intention type anywhere, so this branch (and hunger's whole
    # automatic strategy dispatch) was silently unreachable.

    if t == "eat_food":

        return resolve_hunger_strategy(

            c,

            world
        )

    # =====================================================
    # THIRST
    # =====================================================
    # Mirrors HUNGER above -- body_intentions.py creates {"type": "drink",
    # ...} intentions once hydration drops, but nothing ever dispatched
    # them (there was no branch here at all), so thirst never triggered
    # automatic drinking behavior regardless of how dehydrated a character
    # got.

    if t == "drink":

        return resolve_thirst_strategy(

            c,

            world
        )

    # =====================================================
    # VOMIT (health.py::_apply_manifestation, a "vomiting" hazard
    # episode) -- always dispatches to the real toilet activity; the
    # intention itself is only ever raised while an active vomiting
    # episode is actually happening, so there's no threshold to
    # re-check here the way thirst/hunger have.
    # =====================================================

    if t == "vomit":

        return "vomit"

    # =====================================================
    # SLEEP / TOILET
    # =====================================================
    # body_intentions.py creates {"type": "sleep", ...}/{"type":
    # "use_toilet"/"use_toilet_bowels", ...}/{"type": "take_nap", ...}
    # intentions at real survival-tier priorities (98/95/55) once energy/
    # bladder/bowels cross their own thresholds, but nothing here ever
    # dispatched them (no branch existed at all -- both fell through to the
    # final `return None`) -- a real gap that let a character stuck unable
    # to resolve anything else (e.g. genuinely blocked from moving) also
    # never mechanically nap/relieve themselves, since this loop tries each
    # intention in priority order and `continue`s past anything that
    # resolves to None. activities.py's "sleep"/"use_toilet" are real,
    # fully-supported activity types (walking/using/finishing phases) --
    # this just needed the dispatch. "take_nap" has no dedicated activity
    # type of its own; a nap is just a shorter sleep, so it reuses "sleep".

    # A worry that has eaten their focus: the relief activity systems/worry_relief.py picked (or the next
    # one to try if the last couldn't start).
    if t == "relieve_worry":

        from systems.worry_relief import strategy_for

        return strategy_for(c, world, intention)

    # body_intentions.py raises "take_shower" / "brush_teeth" (the "restore_hygiene" branch below is for an older
    # intention name nobody raises any more): with no branch here the autopilot never started them, and a shower only
    # ever happened if the model chose one (2026-11-06: never, in a whole simulated day).
    if t in ("take_shower", "brush_teeth"):
        return t

    if t in ("sleep", "take_nap"):
        return "sleep"

    if t in ("use_toilet", "use_toilet_bowels"):
        return t

    # =====================================================
    # SOCIAL
    # =====================================================

    if t == "contact_person":

        return resolve_social_strategy(

            c,

            world,

            intention
        )

    # =====================================================
    # HYGIENE
    # =====================================================

    if t == "restore_hygiene":

        return resolve_hygiene_strategy(
            c
        )

    # =====================================================
    # FATIGUE
    # =====================================================

    if t == "restore_energy":

        return resolve_energy_strategy(
            c
        )

    # =====================================================
    # MESS (systems/chores.py) -- a zone the character's own
    # cleanliness_threshold judged too dirty. Picks dishes if any are
    # actually piled up (household-wide, not zone-scoped), else a
    # random floor/surface chore for the flagged zone.
    # =====================================================

    # planned for tonight after school or work (systems/evening_tasks.py)
    if t == "homework":
        return "do_homework"
    if t == "work_from_home":
        from systems.evening_tasks import choose_wfh_activity
        return choose_wfh_activity(c, world)      # now and then a call first, somewhere private

    if t == "clean_zone":

        from systems.chores import chore_activity_for_zone, get_room_cleanliness
        # Stale once the zone is clean again. Nothing ever removed this intention, so
        # after the first real cleaning it kept re-dispatching the chore every ~3
        # minutes, forever (confirmed live: a child dusted a spotless house for ten
        # hours while starving).
        zone_key = intention.get("zone_key")
        if zone_key and get_room_cleanliness(world, zone_key) >= c.get("cleanliness_threshold", 40):
            from brain.intentions import remove_intention
            remove_intention(c, "clean_zone")
            return None
        act = chore_activity_for_zone(world, c, zone_key)
        if act in ("clean_floors", "dust_and_wipe") and zone_key:
            c["_chore_zone"] = zone_key     # the chore cleans THIS room, not just wherever they stand (chores.zone_to_clean)
        return act

    if t in ("water_plants", "weed_plants", "harvest_plants", "redecorate_room"):
        return t

    # The laundry's piling up (systems/wardrobe.py): load the washing machine -- the rest runs by itself
    # (systems/task_process.py's laundry process). Gone if somebody else already started a load.
    if t == "do_laundry":
        from systems.wardrobe import _laundry_running
        household = world.get("households", {}).get(c.get("household_id"))
        if not household or _laundry_running(world, household):
            from brain.intentions import remove_intention
            remove_intention(c, "do_laundry")
            return None
        return "do_laundry_fill"

    # Dinner time and it is this person's turn (systems/dinner.py): cook if there is anything to make it from.
    if t == "cook_dinner":
        from systems import cookware
        from brain.intentions import remove_intention
        household = world.get("households", {}).get(c.get("household_id"))
        if household and not cookware.vessel_for(household, "pot") and not cookware.vessel_for(household, "pan") and not cookware.vessel_for(household, "oven"):
            remove_intention(c, "cook_dinner")          # every pot is busy or dirty
            return None
        if household and cookware.feasible_recipes(household, 1):
            return "cook_recipe"
        remove_intention(c, "cook_dinner")
        return None

    return None


# =========================================================
# HUNGER
# =========================================================

def resolve_hunger_strategy(

    c,

    world
):

    household = world[
        "households"
    ].get(
        c.get("household_id")
    )

    if not household:
        return "eat_snack"

    from systems.household_storage import (
        find_household_resource
    )

    # =====================================================
    # SOMEONE HAS COOKED (food that is still being served)
    # =====================================================

    from systems import cookware
    if cookware.ready_vessel(household, world.get("tick", 0)) or any(l.get("portions", 0) > 0 for l in household.get("leftovers", [])):
        return "eat_meal"

    # a ready meal: eat it if it is warm (takeout that just came), else it goes in the microwave first
    from systems import ready_meals
    if ready_meals.count(household, "warm"):
        return "eat_meal"
    if ready_meals.count(household, "cold"):
        return "heat_meal"

    # =====================================================
    # READY MEALS
    # =====================================================

    meal = find_household_resource(

        household,

        resource_type="MEAL"
    )

    if meal:

        return "eat_meal"

    # =====================================================
    # STORED MEALS
    # =====================================================

    leftovers = find_household_resource(

        household,

        resource_type="STORED_MEAL"
    )

    if leftovers:

        return "heat_meal"

    # =====================================================
    # PROCESSED MEALS
    # =====================================================

    processed = find_household_resource(

        household,

        resource_type=
            "PROCESSED_MEAL"
    )

    if processed:

        return "heat_meal"

    # =====================================================
    # QUICK FOOD
    # =====================================================

    fruit = find_household_resource(

        household,

        resource_type=
            "FOOD_FRUIT"
    )

    if fruit or find_household_resource(household, resource_type="FOOD_BREAD"):

        return "eat_snack"

    snacks = find_household_resource(

        household,

        resource_type=
            "FOOD_SNACK"
    )

    if snacks:

        return "eat_snack"

    # =====================================================
    # INGREDIENTS
    # =====================================================

    protein = find_household_resource(

        household,

        resource_type=
            "FOOD_PROTEIN"
    )

    carbs = find_household_resource(

        household,

        resource_type=
            "FOOD_CARB"
    )

    vegetables = find_household_resource(

        household,

        resource_type=
            "FOOD_VEGETABLE"
    )

    if (protein and carbs and vegetables) or cookware.feasible_recipes(household, 1):

        return "cook_recipe"

    # =====================================================
    # NO FOOD
    # =====================================================

    # A child can't order delivery or shop on their own, and has nothing to cook:
    # returning an activity that can never start just left a hungry kid dusting
    # the house for ten hours (every blocked intention is skipped and the first
    # thing that CAN start wins). None hands the problem to their own judgment --
    # ask a parent, look for food.
    if c.get("age_group") == "child":
        return None

    money = c.get(
        "money",
        0
    )

    if money > 20:

        return random.choice([

            "buy_food",

            "order_takeout"
        ])

    return "eat_snack"


# =========================================================
# THIRST
# =========================================================

def resolve_thirst_strategy(c, world):
    # Tap water is always available at a sink -- unlike food, there's no
    # household stock to check first. See activities.py's "drink_water"
    # entry (interaction "drink", now a real anchor on kitchen_sink/
    # bathroom_sink) and its completion handler for the
    # glass-required-for-proper-hydration behavior.
    #
    # Real threshold check, added after a live bug: body_intentions.py
    # only CREATES a "drink" intention once hydration drops below 55, but
    # nothing ever re-validated it against CURRENT hydration once resolved
    # here -- an intention that's gone stale (hydration recovered, but the
    # entry hadn't yet decayed out of active_intentions) kept unconditionally
    # resolving to "drink_water" forever. Mirrors the same 55 threshold used
    # to create the intention in the first place.
    if c.get("body", {}).get("hydration", 100) >= 55:
        return None
    return "drink_water"


# =========================================================
# SOCIAL
# =========================================================

def resolve_social_strategy(

    c,

    world,

    intention
):

    target_id = intention.get(
        "target_id"
    )

    target = world[
        "characters"
    ].get(
        target_id
    )

    if not target:
        return None

    from systems.body import body_energy
    energy = body_energy(c)

    insecurity = c.get(
        "insecurity",
        0
    )

    # =====================================================
    # TIRED
    # =====================================================

    if energy < 0.25:

        return "text_person"

    # =====================================================
    # INSECURE
    # =====================================================

    if insecurity > 70:

        return random.choice([

            "text_person",

            "browse_phone"
        ])

    # =====================================================
    # SAME BUILDING
    # =====================================================
    # "conversation" used to be an option here, but the activity it starts
    # (activities.py's generic start_activity()) never sets
    # activity["conversation_id"], so update_conversation_activity() always
    # dead-ended while still blocking the character from think() for the
    # activity's full duration — a frozen character, not a conversation.
    # None falls through cleanly to the character's normal per-tick
    # decision (agent_loop.py: "if not activity_type: continue"), which now
    # threads real speech into conversations via apply_speech() instead.
    # "hangout" is unrelated to that broken path (execute_activity() only
    # special-cases the literal string "conversation") and stays as a
    # genuine, working leisure activity.

    if (

        c.get("building_id")
        ==
        target.get("building_id")
    ):

        return random.choice([

            "hangout",

            None
        ])

    # =====================================================
    # DISTANT
    # =====================================================

    return random.choice([

        "call_person",

        "visit_person"
    ])


# =========================================================
# HYGIENE
# =========================================================

def resolve_hygiene_strategy(c):
    from systems.body import body_hygiene_norm
    hygiene = body_hygiene_norm(c)

    if hygiene < 0.3:
        return "take_shower"

    return random.choice(["wash_hands", "brush_teeth"])


# =========================================================
# ENERGY
# =========================================================

def resolve_energy_strategy(c):
    from systems.body import body_energy
    energy = body_energy(c)

    if energy < 0.15:
        return "sleep"

    return "nap"