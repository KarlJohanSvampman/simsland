from systems.occupancy import occupy as _occupy  # one activity at a time (systems/occupancy.py)
import random

from systems.occupancy import (
    release_anchor,
    release_reservation
)

from systems.household_storage import (
    find_household_resource,
    remove_household_resource
)

from systems.mail import (
    sort_household_mail
)

from systems.waste import (
    generate_activity_waste
)
from systems.interactions import (
    request_route_to_anchor
)
from systems.props import (
    find_nearest_anchor,
    get_prop_by_id,
    get_anchor,
)

from systems.interactions import (
    begin_interaction
)

# How close (Manhattan tiles) a character needs to get to an activity's
# anchor before the last stretch is snapped rather than walked out tile
# by tile -- see execute_activity()'s "walking" phase. Tuned to shave a
# real, noticeable amount of dead travel time off every interaction
# without characters visibly teleporting from far away.
WALK_SNAP_RADIUS = 2

# =========================================================
# INTERACTION ANIMATIONS
# Maps interaction name → animations per activity phase.
# Used by execute_activity and action_router to drive the
# frontend animation state machine.
#
# Convention for prop GLB nodes:
#   anchor_<interaction>  — where the character stands/sits
#   target_<anything>     — what they look at (IK target)
# =========================================================

INTERACTION_ANIMATIONS = {
    # --- furniture ---
    "sit":          {"walking": "walk", "using": "sit_idle",   "finishing": "stand_up"},
    "lie":          {"walking": "walk", "using": "lie_idle",   "finishing": "stand_up"},
    "lie_down":     {"walking": "walk", "using": "lie_idle",   "finishing": "stand_up"},

    # --- sleep ---
    # "using" reuses "lie_idle" (not a separate "sleep_idle") — sleep is
    # modeled as the "lying" stance's idle animation, same as just lying
    # down awake; there's no distinct sleep stance.
    "sleep":        {"walking": "walk", "using": "lie_idle",   "finishing": "wake_up"},

    # --- screens / entertainment ---
    "watch_tv":     {"walking": "walk", "using": "sit_idle",   "finishing": "stand_up"},
    "watch_movie":  {"walking": "walk", "using": "sit_idle",   "finishing": "stand_up"},
    "play_video_game": {"walking": "walk", "using": "sit_idle", "finishing": "stand_up"},
    "use_computer": {"walking": "walk", "using": "sit_idle",   "finishing": "stand_up"},
    "play_computer_game": {"walking": "walk", "using": ["work", "work_type"], "finishing": "stand_up"},
    "watch_online_videos": {"walking": "walk", "using": ["work", "work_read"], "finishing": "stand_up"},

    # --- food ---
    "eat":          {"walking": "walk", "using": "eat",        "finishing": "idle"},
    "cook":         {"walking": "walk", "using": "cook",       "finishing": "idle"},
    "stove":        {"walking": "walk", "using": "cook",       "finishing": "idle"},
    "microwave":    {"walking": "walk", "using": "cook",       "finishing": "idle"},
    "use_microwave": {"walking": "walk", "using": "cook",      "finishing": "idle"},
    "fridge":       {"walking": "walk", "using": "interact",   "finishing": "idle"},

    # --- hygiene ---
    "take_shower":  {"walking": "walk", "using": "shower",     "finishing": "idle"},
    "use_toilet":   {"walking": "walk", "using": "sit_idle",   "finishing": "stand_up"},
    "vomit":        {"walking": "walk", "using": "cry_out",    "finishing": "stand_up"},
    "brush_teeth":  {"walking": "walk", "using": "interact",   "finishing": "idle"},
    "wash_hands":   {"walking": "walk", "using": "interact",   "finishing": "idle"},
    "mirror":       {"walking": "walk", "using": "interact",   "finishing": "idle"},

    # --- social ---
    # Using lists here: the backend picks one at random when the phase starts.
    # The frontend also has its own ANIM_VARIANTS pool that cycles through
    # variants for the full duration of the activity.
    "socialize":    {"walking": "walk", "using": ["talk", "talk_gesture_a", "talk_gesture_b", "talk_nod"], "finishing": "idle"},
    "talk":         {"walking": "walk", "using": ["talk", "talk_gesture_a", "talk_gesture_b", "talk_nod"], "finishing": "idle"},
    "phone":        {"walking": "walk", "using": ["phone", "phone_gesture"], "finishing": "idle"},

    # --- phone (real interaction strings action_router.py's phone_*
    # routes scaffold with -- _scaffold() sets interaction=activity_type,
    # which doesn't match the generic "phone"/"use_computer" keys above,
    # so these fell through to the generic "interact" default before
    # this. Two distinct loops per the animation-loops round: ear-hold
    # for calls (reuses the existing "phone" stem/variants), screen-tap
    # for texting/checking/reading (new "phone_screen" stem -- see
    # frontend/src/main.js's ANIM_LAYERS/ANIM_VARIANTS). ---
    "phone_call":       {"walking": "walk", "using": ["phone", "phone_gesture"], "finishing": "idle"},
    "phone_answer":     {"walking": "walk", "using": ["phone", "phone_gesture"], "finishing": "idle"},
    "phone_send_text":  {"walking": "walk", "using": "phone_screen", "finishing": "idle"},
    "phone_check":      {"walking": "walk", "using": "phone_screen", "finishing": "idle"},
    "phone_read_text":  {"walking": "walk", "using": "phone_screen", "finishing": "idle"},

    # --- work ---
    "work":         {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},

    # --- computer (real interaction strings action_router.py's
    # _route_computer* family scaffolds with -- same gap as phone above.
    # Reuses "work"'s existing stem/variants (already includes
    # "work_type") -- sitting-and-typing, no new frontend clips needed. ---
    "computer_social_media":     {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_videos":           {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_game":             {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_wiki_research":    {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "file_taxes":                {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_news":             {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_window_shopping":  {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_dating":           {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_job_search":       {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_apply_for_job":    {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_send_email":       {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_respond_email":    {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},
    "computer_check_email":      {"walking": "walk", "using": ["work", "work_type", "work_read"], "finishing": "idle"},

    # --- reading / hobbies ---
    "read":         {"walking": "walk", "using": "read",       "finishing": "idle"},

    # --- inspection / investigation ---
    "examine":      {"walking": "walk", "using": ["examine", "examine_crouch"], "finishing": "idle"},
    "inspect":      {"walking": "walk", "using": ["examine", "examine_crouch"], "finishing": "idle"},
    "search":       {"walking": "walk", "using": "search",     "finishing": "idle"},

    # --- object manipulation ---
    "carry":        {"walking": "walk", "using": "carry_idle", "finishing": "put_down"},
    "trash":        {"walking": "walk", "using": "throw",      "finishing": "idle"},
    "destroy":      {"walking": "walk", "using": "smash",      "finishing": "idle"},

    # --- cleaning (generic; use get_clean_animation for prop-aware variant) ---
    "clean":        {"walking": "walk", "using": "clean_generic", "finishing": "idle"},
    "clean_floor":  {"walking": "walk", "using": "mop",           "finishing": "idle"},
    "sweep":        {"walking": "walk", "using": "sweep",         "finishing": "idle"},
    "scrub":        {"walking": "walk", "using": "scrub",         "finishing": "idle"},
    "wipe":         {"walking": "walk", "using": "wipe",          "finishing": "idle"},
    "wash_dishes":  {"walking": "walk", "using": "wash_dishes",   "finishing": "idle"},
    "load_dishwasher": {"walking": "walk", "using": "fill_container", "finishing": "idle"},
    "clean_floors": {"walking": "walk", "using": "sweep",         "finishing": "idle"},
    "dust_and_wipe": {"walking": "walk", "using": "wipe",         "finishing": "idle"},
    "window_clean": {"walking": "walk", "using": "window_wipe",   "finishing": "idle"},

    # --- laundry (fill hand-off into systems/task_process.py; the rest of
    # the wash/dry/fold/put-away chain progresses in the background, not
    # through activities.py — see chore_templates["laundry_load"]) ---
    "do_laundry":   {"walking": "walk", "using": "fill_container", "finishing": "idle"},

    # --- plant care (fill hand-off into systems/task_process.py for
    # water_plants; weed_plants/harvest_plants are no_target, keyed by
    # activity_type directly like clean_floors/dust_and_wipe above) ---
    "use_tap":        {"walking": "walk", "using": "fill_container", "finishing": "idle"},
    "weed_plants":    {"walking": "walk", "using": "pull_weed",      "finishing": "idle"},
    "harvest_plants": {"walking": "walk", "using": "collect_item",   "finishing": "idle"},
    "redecorate_room": {"walking": "walk", "using": "carry_idle",    "finishing": "idle"},

    # --- generic fallback ---
    "interact":     {"walking": "walk", "using": "interact",   "finishing": "idle"},
}


# =========================================================
# CLEAN ANIMATION RESOLVER
# Picks the right cleaning animation based on prop tags,
# overriding the generic "clean" entry above.
# =========================================================

_CLEAN_TAG_ANIMATIONS = [
    ({"floor", "carpet", "rug"},                "mop"),
    ({"toilet", "sink", "bathtub", "shower"},   "scrub"),
    ({"table", "counter", "desk", "surface"},   "wipe"),
    ({"window", "glass", "mirror"},             "window_wipe"),
    ({"dish", "plate", "bowl", "cup"},          "wash_dishes"),
]

# =========================================================
# PROP ANIMATION STATES
# Controls what anim_state is set on the prop when a character
# enters the "using" phase and when the interaction finishes.
# The frontend plays the GLB clip matching the state name.
#
# Convention for prop GLB clip names:
#   open, close, activated, flushing, on, off, idle
# =========================================================

_PROP_ANIM_STATES = {
    # interaction         (on_use,       on_finish)
    "open":              ("open",         None),        # stays open
    "open_door":         ("open",         "closed"),    # auto-closes
    "close_door":        ("closed",       None),
    "open_cabinet":      ("open",         "closed"),
    "close_cabinet":     ("closed",       None),
    "open_fridge":       ("open",         "closed"),
    "open_drawer":       ("open",         "closed"),
    "close_drawer":      ("closed",       None),
    "press_button":      ("activated",    "idle"),
    "press":             ("activated",    "idle"),
    "flush":             ("flushing",     "idle"),
    "turn_on":           ("on",           None),
    "turn_off":          ("off",          None),
}


def _set_prop_anim(prop, state):
    """Set prop["anim_state"] if prop exists and state is not None."""
    if prop is not None and state is not None:
        prop["anim_state"] = state


def get_clean_animation(prop, phase="using"):
    """Return the cleaning animation for a given prop based on its tags."""
    if phase != "using":
        return "idle" if phase == "finishing" else "walk"
    tags = set(prop.get("tags", []))
    for tag_set, anim in _CLEAN_TAG_ANIMATIONS:
        if tags & tag_set:
            return anim
    return "clean_generic"


def get_phase_animation(interaction, phase):
    """Return the animation name for a given interaction + phase.

    Values in INTERACTION_ANIMATIONS may be a string (single clip) or a list
    of strings (variants). When a list is given, one is chosen at random so
    that the same interaction doesn't always play the same clip.
    Falls back to sensible defaults when no mapping exists.
    """
    entry = INTERACTION_ANIMATIONS.get(interaction)
    if entry:
        val = entry.get(phase, "idle")
        if isinstance(val, list):
            return random.choice(val)
        return val
    defaults = {"walking": "walk", "using": "interact", "finishing": "idle"}
    return defaults.get(phase, "idle")


def set_activity_phase(act, phase, world):
    """Transition an activity to a new phase and reset its phase clock.

    Every phase-elapsed check in this file (e.g. the "USING" tick-elapsed
    branch) reads act["phase_started_tick"] relative to world["tick"], so
    the two must always change together.
    """
    old = act.get("phase")
    act["phase"] = phase
    act["phase_started_tick"] = world.get("tick", 0)
    from systems.activity_trace import phase_changed
    phase_changed(act, old, phase, world)


# =========================================================
# ACTIVITIES
# =========================================================
ACTIVITIES = {
    # =====================================================
    # SOCIAL ACTIVITIES
    # =====================================================
    "text_person": {

        "interaction": "phone",

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "social"
    },
    "call_person": {

    "interaction": "phone",

    "base_duration_minutes": 12,

    "interruptible": True,

    "category": "social"
    },
    "visit_person": {

        "interaction": "socialize",

        "base_duration_minutes": 90,

        "interruptible": True,

        "category": "social"
    },
    "seek_comfort": {

        "interaction": "socialize",

        "base_duration_minutes": 25,

        "interruptible": False,

        "category": "social"
    },
    "apologize": {

        "interaction": "socialize",

        "base_duration_minutes": 15,

        "interruptible": False,

        "category": "social"
    },
    # "gossip" and "hangout" were stray, unsectioned leftovers here --
    # confirmed duplicate ACTIVITIES keys, each silently overwritten by a
    # second, properly-sectioned declaration under "# SOCIAL" below
    # (identical bug class to the take_out_trash duplicate-key bug fixed
    # earlier this session). Removed rather than fixed in place: unlike
    # that bug, both declarations of each key were individually valid
    # (same real "socialize" interaction), so there was never a
    # reachability issue -- just dead, shadowed config text plus an
    # unintended base_duration_minutes (20/here vs the live 30 for
    # gossip; hangout's two copies were byte-identical).
    # =====================================================
    # FOOD
    # =====================================================
    "heat_meal": {

        "interaction": "use_microwave",   # the anchor the microwave prop offers

        "base_duration_minutes": 4,

        "interruptible": False,

        "category": "food",

        "waste": {

            "TRASH_PLASTIC": 1
        }
    },

    "retrieve_food": {

        "interaction": "fridge",

        "base_duration_minutes": 2,

        "interruptible": False,

        "category": "food"
    },

    # Individual wait activity, first example — start the microwave, then
    # the character is free (c["activity"] clears normally via
    # finish_activity(), same as any other activity) while
    # c["character_wait"] ticks in the background. See complete_activity()
    # below and sim_loop.py's character_wait cadence block.
    "start_microwave": {

        "interaction": "use_microwave",   # the anchor the microwave prop offers

        "base_duration_minutes": 1,

        "interruptible": True,

        "category": "food"
    },

    "take_out_of_microwave": {

        "interaction": "use_microwave",   # the anchor the microwave prop offers

        "base_duration_minutes": 1,

        "interruptible": True,

        "category": "food"
    },

    "store_leftovers": {

        "interaction": "fridge",

        "base_duration_minutes": 3,

        "interruptible": False,

        "category": "food"
    },

    "cook_recipe": {

        # Confirmed live bug: no prop_template anchor anywhere has
        # interaction "stove" -- only "cook" (the same one cook_meal
        # already uses, and the real stove prop's own anchor defines).
        # cook_recipe could therefore never find an anchor and start at
        # all, despite being the actually-live cooking path
        # (resolve_hunger_strategy() dispatches this, never cook_meal).
        "interaction": "cook",

        "base_duration_minutes": 20,

        "interruptible": False,

        "category": "food",

        "skill_check": {"requiresSkill": True, "skill": "cooking", "minProficiencyLevel": None, "baseDifficulty": 35, "competitive": False},

        "waste": {

            "TRASH_FOOD_PACKAGING": 2,

            "TRASH_ORGANIC": 1
        }
    },

    # =====================================================
    # BASIC NEEDS
    # =====================================================

    "sleep": {

        "interaction": "sleep",

        "base_duration_minutes": 480,

        "interruptible": True,

        "category": "survival"
    },

    "nap": {

        "interaction": "sleep",

        "base_duration_minutes": 45,

        "interruptible": True,

        "category": "survival"
    },

    "use_toilet": {

        "interaction": "use_toilet",

        "base_duration_minutes": 3,

        "interruptible": False,

        "category": "survival"
    },

    "vomit": {

        # Shares "use_toilet"'s real anchor/occupancy -- the same
        # physical toilet, so someone sitting on it and someone about to
        # be sick correctly contend for the one fixture rather than
        # being tracked as unrelated.
        "interaction": "use_toilet",

        "base_duration_minutes": 2,

        "interruptible": False,

        "category": "survival"
    },

    "take_shower": {

        # the shower prop's anchor offers "shower" (no prop offers "take_shower"): with the old name a shower never started
        "interaction": "shower",

        "base_duration_minutes": 12,

        "interruptible": False,

        "category": "survival"
    },

    "brush_teeth": {

        "interaction": "brush_teeth",

        "base_duration_minutes": 4,

        "interruptible": True,

        "category": "hygiene"
    },

    "wash_hands": {

        "interaction": "wash_hands",

        "base_duration_minutes": 2,

        "interruptible": True,

        "category": "hygiene"
    },

    "shave": {

        "interaction": "mirror",

        "base_duration_minutes": 8,

        "interruptible": True,

        "category": "appearance"
    },

    "apply_makeup": {

        "interaction": "mirror",

        "base_duration_minutes": 15,

        "interruptible": True,

        "category": "appearance"
    },

    "eat_snack": {

        "interaction": "eat",

        "base_duration_minutes": 8,

        "interruptible": True,

        "category": "survival"
    },

    "eat_meal": {

        "interaction": "eat",

        "base_duration_minutes": 25,

        "interruptible": True,

        "category": "survival"
    },

    "drink_water": {

        "interaction": "drink",

        "base_duration_minutes": 2,

        "interruptible": True,

        "category": "survival"
    },

    # =====================================================
    # HOME LIFE
    # =====================================================

    "watch_tv": {

        "interaction": "watch_tv",

        "base_duration_minutes": 45,

        "interruptible": True,

        "category": "leisure"
    },
    "watch_movie": {

        "interaction": "watch_tv",

        "base_duration_minutes": 105,   # overridden per-session with the chosen movie's runtime (90-120 min fallback)

        "interruptible": True,

        "category": "leisure"
    },
    "sort_mail": {
        "interaction": "desk",
        "base_duration_minutes": 8,
        "interruptible": True,
        "category": "domestic"
    },
    "pay_bills": {
        "interaction": "computer",
        "base_duration_minutes": 12,
        "interruptible": False,
        "category": "domestic"
    },

    "respond_to_mail": {
        "interaction": "desk",
        "base_duration_minutes": 25,
        "interruptible": False,
        "category": "domestic"
    },
    "fill_form": {
        "interaction": "desk",
        "base_duration_minutes": 40,
        "interruptible": False,
        "category": "domestic"
    },
    "sit_and_relax": {

        "interaction": "sit",

        "base_duration_minutes": 30,

        "interruptible": True,

        "category": "leisure"
    },

    "listen_to_music": {

        "interaction": "music",

        "base_duration_minutes": 40,

        "interruptible": True,

        "category": "leisure"
    },
    # "reflect" was a stray leftover here too (wrong section -- "internal"
    # category sitting among "leisure"/"domestic" entries with no header),
    # a duplicate ACTIVITIES key silently overwritten by the properly-
    # sectioned declaration under "# SELF / INTERNAL" below. Same removal
    # rationale as gossip/hangout above.

    "read_book": {

        "interaction": "read",

        "base_duration_minutes": 60,

        "interruptible": True,

        "category": "leisure"
    },

    "browse_phone": {

        "interaction": "phone",

        "base_duration_minutes": 20,

        "interruptible": True,

        "category": "leisure"
    },

    "read_newspaper": {

        "interaction": "read",

        "base_duration_minutes": 30,

        "interruptible": True,

        "category": "leisure"
    },

    "browse_news": {

        "interaction": "phone",

        "base_duration_minutes": 30,

        "interruptible": True,

        "category": "leisure"
    },

    "clean_house": {

        "interaction": "clean",

        "base_duration_minutes": 45,

        "interruptible": True,

        "category": "maintenance"
    },
    # "garbage_bin" was never a real anchor interaction name (trash_can's
    # own anchors are "dispose_trash"/"take_out_trash" -- same bug class
    # as wash_dishes' "sink" below), so this action never actually found
    # a target before. take_out_trash is the "empty a full bin" chore --
    # see systems/waste.py::move_waste_to_bin and complete_activity()'s
    # matching branch.
    "take_out_trash": {

        "interaction": "take_out_trash",

        "base_duration_minutes": 5,

        "interruptible": False,

        "category": "chore"
    } ,
    "do_laundry": {

        "interaction": "laundry",

        "base_duration_minutes": 90,

        "interruptible": True,

        "category": "maintenance"
    },

    # Loads the washing machine, then hands off to systems/task_process.py
    # (start_process(), "laundry_load" chore) — the wash cycle, emptying,
    # hanging, folding, and putting away all progress in the background
    # from there (systems/sim_loop.py's update_household_processes()), not
    # through further activities.py entries. See complete_activity()'s
    # do_laundry_fill branch below, mirroring cook_recipe's hand-off to
    # systems/cookware.py.
    "do_laundry_fill": {

        "interaction": "do_laundry",

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "maintenance"
    },

    # Hand off into systems/task_process.py's "dishes_manual" process,
    # mirroring do_laundry's fill-then-background-progress shape (see
    # complete_activity()'s wash_dishes branch) -- "sink" was never a
    # real anchor interaction name (kitchen_sink's own anchor is named
    # "wash_dishes"), so this action never actually found a target before.
    "wash_dishes": {

        "interaction": "wash_dishes",

        "base_duration_minutes": 5,

        "interruptible": True,

        "category": "chore"
    },
    # Hand off into "dishes_machine" -- see dishwasher's own anchor
    # (interaction "load_dishwasher").
    "load_dishwasher": {

        "interaction": "load_dishwasher",

        "base_duration_minutes": 5,

        "interruptible": True,

        "category": "chore"
    },
    # Zone-scoped, not prop-scoped -- "clean wherever you currently are"
    # has no single prop to walk to. no_target tells start_activity() to
    # skip begin_interaction()'s anchor search entirely (see there).
    # a hobby of theirs, at home (systems/hobby_time.py: act["hobby"], act["label"], and how long)
    "do_hobby": {

        "no_target": True,

        "base_duration_minutes": 60,

        "interruptible": True,

        "category": "leisure"
    },

    "clean_floors": {

        "no_target": True,

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "chore"
    },
    "dust_and_wipe": {

        "no_target": True,

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "chore"
    },
    # Real anchor hand-off, interaction "use_tap" -- matches kitchen_sink/
    # bathroom_sink/outdoor_tap's own anchors (see definitions.json).
    # Fills the character's watering can, then hands off into
    # task_process.py's "watering" process to actually water the plants
    # that need it (see complete_activity() below).
    "water_plants": {

        "interaction": "use_tap",

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "chore"
    },
    # No single prop to walk to -- weeding/harvesting are household-wide,
    # same "no_target" shape as clean_floors/dust_and_wipe above.
    "weed_plants": {

        "no_target": True,

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "chore"
    },
    "harvest_plants": {

        "no_target": True,

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "chore"
    },
    # Self-directed, household-wide -- see systems/refurnishing.py. No
    # single prop to walk to (it either relocates something already in
    # the zone or adds a new one), same no_target shape as the chores
    # above.
    "redecorate_room": {

        "no_target": True,

        "base_duration_minutes": 20,

        "interruptible": True,

        "category": "chore"
    },
    # Quick single-item toss -- distinct from the "take_out_trash" chore
    # above (emptying the whole bin); this one just deposits whatever's
    # in hand into the nearest trash_can via its real "dispose_trash"
    # anchor (was "garbage_bin", same never-a-real-anchor bug).
    "throw_away_trash": {

        "interaction": "dispose_trash",

        "base_duration_minutes": 3,

        "interruptible": True,

        "category": "chore"
    },

    # =====================================================
    # WORK / PRODUCTIVITY
    # =====================================================

    "work_shift": {

        "interaction": "work",

        "base_duration_minutes": 480,

        "interruptible": False,

        "category": "work"
    },

    "apply_job": {

        "interaction": "computer",

        "base_duration_minutes": 15,

        "interruptible": True,

        "category": "work"
    },

    "look_for_job": {

        "interaction": "computer",

        "base_duration_minutes": 25,

        "interruptible": True,

        "category": "work"
    },

    # planned for the evening after school / work (systems/evening_tasks.py); as long as the plan's block
    "do_homework": {"interaction": "desk", "base_duration_minutes": 60, "interruptible": True, "category": "growth"},
    "work_from_home": {"interaction": "computer", "base_duration_minutes": 90, "interruptible": True, "category": "work"},
    # a meeting while working from home, somewhere private (systems/evening_tasks.py picks the spot)
    "work_video_call": {"interaction": "computer_use", "base_duration_minutes": 40, "interruptible": False, "category": "work"},
    "work_phone_call": {"interaction": "sleep", "base_duration_minutes": 30, "interruptible": False, "category": "work"},

    "study": {

        "interaction": "desk",

        "base_duration_minutes": 90,

        "interruptible": True,

        "category": "growth"
    },

    "write": {

        "interaction": "desk",

        "base_duration_minutes": 60,

        "interruptible": True,

        "category": "creative"
    },

    "paint": {

        "interaction": "creative",

        "base_duration_minutes": 90,

        "interruptible": True,

        "category": "creative"
    },

    "practice_skill": {

        "interaction": "practice",

        "base_duration_minutes": 60,

        "interruptible": True,

        "category": "growth"
    },

    # A small, real drawing -- deliberately separate from "paint" above
    # (a longer, prop-anchored hobby activity with no item output today).
    # no_target: no anchor/prop needed, matching clean_floors/dust_and_
    # wipe's exact shape -- see personal_items.py::make_drawing_item().
    "make_drawing": {

        "no_target": True,

        "base_duration_minutes": 15,

        "interruptible": True,

        "category": "creative"
    },

    # =====================================================
    # TRANSPORTATION
    # =====================================================

    "order_taxi": {

        # Multi-phase, see execute_activity()'s "order_taxi" phase block
        # below -- order (call/app) -> walk to pickup spot -> wait.
        "interaction": "order_taxi",

        "base_duration_minutes": 30,

        "interruptible": True,

        "category": "errand"
    },

    # =====================================================
    # SOCIAL
    # =====================================================

    "hangout": {

        "interaction": "socialize",

        "base_duration_minutes": 120,

        "interruptible": True,

        "category": "social"
    },

    "flirt": {

        "interaction": "socialize",

        "base_duration_minutes": 15,

        "interruptible": True,

        "category": "social"
    },

    "argue": {

        "interaction": "socialize",

        "base_duration_minutes": 20,

        "interruptible": False,

        "category": "social"
    },

    "comfort_someone": {

        "interaction": "socialize",

        "base_duration_minutes": 25,

        "interruptible": False,

        "category": "social"
    },

    "gossip": {

        "interaction": "socialize",

        "base_duration_minutes": 30,

        "interruptible": True,

        "category": "social"
    },

    "phone_call": {

        "interaction": "phone",

        "base_duration_minutes": 15,

        "interruptible": True,

        "category": "social"
    },

    "texting": {

        "interaction": "phone",

        "base_duration_minutes": 5,

        "interruptible": True,

        "category": "social"
    },

    "invite_over": {

        "interaction": "phone",

        "base_duration_minutes": 5,

        "interruptible": True,

        "category": "social"
    },

    # =====================================================
    # OUTDOOR / ERRANDS
    # =====================================================

    "go_shopping": {

        "interaction": "shop",

        "base_duration_minutes": 90,

        "interruptible": False,

        "category": "errands"
    },

    # Real on-grid walk-up-and-buy at the convenience store's register
    # (systems/convenience_store.py) -- distinct from "go_shopping"/
    # "buy_food" above, which are unimplemented placeholders tied to the
    # abstracted off-grid errand system, not a physical prop.
    "convenience_store_checkout": {

        "interaction": "checkout",

        "base_duration_minutes": 6,

        "interruptible": False,

        "category": "errands"
    },

    "use_atm": {

        "interaction": "use_atm",

        "base_duration_minutes": 3,

        "interruptible": False,

        "category": "errands"
    },

    # Reuses prop_templates["wardrobe"]'s existing "anchor_change_clothes"
    # anchor (interaction "change_clothes") -- authored content that had
    # no activity referencing it until systems/dressing.py.
    "get_dressed": {

        "interaction": "change_clothes",

        "base_duration_minutes": 5,

        "interruptible": False,

        "category": "self_care"
    },

    "buy_food": {

        "interaction": "shop_food",

        "base_duration_minutes": 45,

        "interruptible": False,

        "category": "errands"
    },

    "walk_neighborhood": {

        "interaction": "walk",

        "base_duration_minutes": 40,

        "interruptible": True,

        "category": "leisure"
    },

    "exercise": {

        "interaction": "exercise",

        "base_duration_minutes": 60,

        "interruptible": True,

        "category": "health"
    },

    "jog": {

        "interaction": "exercise",

        "base_duration_minutes": 45,

        "interruptible": True,

        "category": "health"
    },

    "sit_in_park": {

        "interaction": "sit",

        "base_duration_minutes": 50,

        "interruptible": True,

        "category": "leisure"
    },

    # =====================================================
    # SELF / INTERNAL
    # =====================================================

    "reflect": {

        "interaction": "sit",

        "base_duration_minutes": 30,

        "interruptible": True,

        "category": "internal"
    },

    "cry": {

        "interaction": "sit",

        "base_duration_minutes": 12,

        "interruptible": False,

        "category": "emotional"
    },

    "daydream": {

        "interaction": "sit",

        "base_duration_minutes": 20,

        "interruptible": True,

        "category": "internal"
    },

    # No seat or desk needed: sit with it wherever you are (systems/worry_relief.py's strongest relief).
    "meditate": {

        "no_target": True,

        "base_duration_minutes": 20,

        "interruptible": True,

        "category": "internal"
    },

    # at the home computer (anchor computer_use): what worry relief and idle time can start by themselves
    "play_computer_game": {"interaction": "computer_use", "base_duration_minutes": 60, "interruptible": True,
                           "category": "leisure"},
    "play_video_game": {"interaction": "play_games", "base_duration_minutes": 45, "interruptible": True,
                        "category": "leisure"},          # on a console, in front of its TV (systems/video_games.py)
    "watch_online_videos": {"interaction": "computer_use", "base_duration_minutes": 40, "interruptible": True,
                            "category": "leisure"},

    "journal": {

        "interaction": "desk",

        "base_duration_minutes": 25,

        "interruptible": True,

        "category": "internal"
    },

    "doomscroll": {

        "interaction": "phone",

        "base_duration_minutes": 40,

        "interruptible": True,

        "category": "internal"
    },

    # =====================================================
    # FUTURE / SPECIALIZED
    # =====================================================

    "cook_together": {

        "interaction": "cook",

        "base_duration_minutes": 45,

        "interruptible": False,

        "category": "social"
    },

    "watch_movie_together": {

        "interaction": "watch_tv",

        "base_duration_minutes": 120,

        "interruptible": True,

        "category": "social"
    },

    "family_dinner": {

        "interaction": "eat",

        "base_duration_minutes": 60,

        "interruptible": False,

        "category": "social"
    },

    "party": {

        "interaction": "socialize",

        "base_duration_minutes": 240,

        "interruptible": False,

        "category": "social"
    },

    "fight": {

        "interaction": "socialize",

        "base_duration_minutes": 10,

        "interruptible": False,

        "category": "conflict"
    },
    # =========================================================
    # PACKAGE DELIVERIES
    # =========================================================
    "unpack_delivery": {

        "interaction": "front_door",

        "base_duration_minutes": 10,

        "interruptible": False,

        "category": "errand",

        "waste": {

            "TRASH_CARDBOARD": 3,

            "TRASH_PLASTIC": 2
        }
    },

    # ── Reduce Pressure: Bladder / Bowels, Relieve Sexual Tension (brain/actionplans, simulations/default/behaviour.json) ──
    # use_toilet_bowels: the bowels intention's own toilet visit (complete_activity already handled it; nothing defined it)
    "use_toilet_bowels": {"interaction": "use_toilet", "base_duration_minutes": 7, "interruptible": False, "category": "survival"},
    # outdoors, nobody in view, too far from a toilet: behind a bush, where they stand
    "relieve_outdoors": {"no_target": True, "base_duration_minutes": 2, "interruptible": False, "category": "survival"},
    "relieve_outdoors_bowels": {"no_target": True, "base_duration_minutes": 5, "interruptible": False, "category": "survival"},
    # alone in a private room already: where they are
    "masturbate_private": {"no_target": True, "base_duration_minutes": 10, "interruptible": True, "category": "private"},
    "masturbate_in_bed": {"interaction": "sleep", "base_duration_minutes": 10, "interruptible": True, "category": "private"},
    "masturbate_on_toilet": {"interaction": "use_toilet", "base_duration_minutes": 8, "interruptible": True, "category": "private"},
    "masturbate_in_shower": {"interaction": "shower", "base_duration_minutes": 12, "interruptible": True, "category": "private"},
    # home alone (systems/privacy.py): in front of the computer, or the TV, watching porn (adults only -- the plan's gate)
    "masturbate_to_porn": {"interaction": "computer_use", "base_duration_minutes": 20, "interruptible": True, "category": "private"},
    # (no prop has a watch_tv spot: start_activity finds a seat that can see the TV itself, like watching TV does)
    "masturbate_to_porn_tv": {"no_target": True, "via_tv": True, "base_duration_minutes": 20, "interruptible": True, "category": "private"},
    # Spend Time Alone: alone in a room, a while to themselves (sitting quietly, thinking, scrolling) -- where they are
    "time_to_myself": {"no_target": True, "base_duration_minutes": 30, "interruptible": True, "category": "leisure"},
    # Unwind with Someone at a friend's: time together where they are (sitting means a seat, and seats are chosen from the
    # visitor's OWN household first -- they walked home to sit down)
    "hang_out": {"no_target": True, "base_duration_minutes": 30, "interruptible": True, "category": "leisure"},
    # Get Clean's fallback when the shower can't be had: a proper wash at the sink (face, armpits, a flannel)
    "wash_up": {"interaction": "wash_hands", "base_duration_minutes": 6, "interruptible": True, "category": "survival"},
}
# =========================================================
# DURATION
# =========================================================

def compute_duration_ticks(

    c,

    base_minutes
):

    ticks = base_minutes * 60

    emotion = c.get(
        "emotion"
    )

    if emotion == "stressed":
        ticks *= 1.3

    elif emotion == "focused":
        ticks *= 0.8

    if "lazy" in c.get(
        "traits",
        []
    ):
        ticks *= 1.2

    ticks *= random.uniform(
        0.85,
        1.15
    )

    return int(ticks)


# Activity types dispatched through this generic function that imply a
# real posture change -- action_router.py's LLM-decision routes for the
# same activities (_route_sleep, etc.) already call set_posture()
# directly, but this generic path (used by brain/agent_loop.py's
# mechanical pre-LLM intention loop) never did, leaving c["posture"]
# stale (e.g. "standing" while c["activity"]["type"] says "sleep") even
# though the animation itself resolved correctly via ACTIVITIES' own
# "using" clip. Only listing types with an unambiguous posture here --
# sit/watch_tv/use_computer/etc. already go through _execute_use_seat's
# own set_posture("sitting_seat") call, a separate path, not this one.
_ACTIVITY_POSTURE = {
    "sleep": "lying",
    "use_toilet": "sitting_seat",
    "use_toilet_bowels": "sitting_seat",
    "masturbate_on_toilet": "sitting_seat",
    "masturbate_to_porn": "sitting_seat",
    "work_video_call": "sitting_seat",
    "work_phone_call": "sitting_seat",
    "masturbate_to_porn_tv": "sitting_seat",
    "masturbate_in_bed": "lying",
    "watch_tv": "sitting_seat",
    "watch_movie": "sitting_seat",
    "play_video_game": "sitting_seat",
}


def _sit_at_table(c, world, table):
    """A meal at a table: the nearest free chair at it (within a few tiles), taken -- they sit on it, it's theirs until
    the meal ends (occupancy.release_meal_seat). Live 2026-12-14: everyone ate "at dining table a" standing up, because
    the table's eat anchor isn't a seat and only the model's own "eat" action ever looked for one. True if seated."""
    if not table:
        return False
    try:
        from systems.action_router import _seat_near_point
        from systems.anchors import get_world_anchor_position
    except Exception:                                     # noqa: BLE001
        return False
    seat = _seat_near_point(world, table.get("x", c.get("x", 0)), table.get("y", c.get("y", 0)))
    if not seat or (seat.get("building_id") and seat.get("building_id") != c.get("building_id")):
        return False
    anchor = next((a for a in seat.get("anchors") or [] if a.get("interaction") == "sit" and not a.get("occupied_by")), None)
    if anchor:
        anchor["occupied_by"] = c["id"]
        c["x"], c["y"] = get_world_anchor_position(seat, anchor)
        c["_meal_seat"] = {"prop_id": seat["id"], "anchor_name": anchor.get("name")}
    else:
        c["x"], c["y"] = seat.get("x", c.get("x")), seat.get("y", c.get("y"))
        c["_meal_seat"] = {"prop_id": seat["id"], "anchor_name": None}
    c["seat_prop_id"] = seat["id"]
    return True


# =========================================================
# START ACTIVITY
# =========================================================

def start_activity(

    c,

    world,

    activity_type
):

    config = ACTIVITIES.get(
        activity_type
    )

    if not config:
        return False

    # What it needs, fetched first from where it's kept (systems/item_fetch.py): "fetching" -- they're on their way to
    # get it, the activity follows; "missing" -- it can't be done
    from systems.item_fetch import prepare as _prepare_items
    _ready = _prepare_items(c, world, activity_type)
    if _ready == "missing":
        return False
    if _ready == "fetching":
        return True

    # Homework needs their school books (systems/evening_tasks.py)
    if activity_type == "do_homework":
        from systems.evening_tasks import has_school_books
        if not has_school_books(c):
            from systems.dated_plans import today_key
            if c.get("_no_books_day") != today_key(world):
                c["_no_books_day"] = today_key(world)
                from brain.memory import store_memory
                store_memory(c, "You wanted to do your homework but your school books aren't here.", importance=0.35,
                             tags=["homework"], tick=world.get("tick", 0), source="internal")
            return False

    # A work call from home: at the private spot picked for it (systems/evening_tasks.py::choose_wfh_activity)
    if activity_type in ("work_video_call", "work_phone_call"):
        meeting = c.get("_meeting")
        if not meeting:
            return False
        c["_spot_override"] = (meeting["prop_id"], meeting["anchor"], meeting.get("interaction"))
        config = {**config, "interaction": meeting.get("interaction") or config["interaction"],
                  "base_duration_minutes": meeting.get("minutes") or config["base_duration_minutes"]}

    # Homework / work from home lasts as long as what's left of the block they planned for it
    if activity_type in ("do_homework", "work_from_home"):
        block = c.get("active_schedule_block") or {}
        if block.get("activity") in ("homework", "work_from_home"):
            from systems.dated_plans import minutes_of, now_minutes
            left = (minutes_of(block.get("end")) or 0) - now_minutes(world)
            if left >= 15:
                config = {**config, "base_duration_minutes": left}

    # Defensive backstop for systems/action_registry.py's ACTION_TYPE_MIN_AGE
    # -- brain/context_builder.py's build_available_actions() is the primary
    # gate (never offers an under-age activity_type in the first place), but
    # this is the one point every activity actually starts through
    # regardless of decision source (in-process brain or middleware
    # /execute), same rationale as action_router.py's own _route_interact
    # backstop for INTERACTION_MIN_AGE just below it in that file.
    age = c.get("age")
    if age is not None:
        from systems.action_registry import ACTION_TYPE_MIN_AGE
        if age < ACTION_TYPE_MIN_AGE.get(activity_type, 0):
            return False

    # Porn on the TV: find a seat that can see the TV the way watching TV does (action_router._route_watch_tv -- no prop
    # has a watch_tv spot), then it's this activity.
    if activity_type == "masturbate_to_porn_tv":
        from systems.action_router import _route_watch_tv
        before = c.get("activity")
        _route_watch_tv(c, world, {})
        act = c.get("activity")
        if not act or act is before or act.get("type") != "watch_tv":
            return False
        act["type"] = activity_type
        act["duration"] = compute_duration_ticks(c, config["base_duration_minutes"])
        act.setdefault("state", {})["porn"] = True
        from core.event_bus import emit
        emit("activity_started", {"character_id": c["id"], "activity_type": activity_type,
                                  "x": c.get("x"), "y": c.get("y"), "building_id": c.get("building_id")})
        return True

    # Too worried to concentrate: a demanding activity can't even be started (systems/worry_relief.py)
    from systems.worry_relief import blocks_start, maybe_raise_mitigation
    if blocks_start(c, world, activity_type):
        maybe_raise_mitigation(c, world, force=True)
        return False

    # TV activities have a dedicated route: television props do not expose a
    # normal watch_tv interaction anchor, and seat/line-of-sight discovery is
    # intentionally deferred until after the activity has been selected.
    if activity_type in ("watch_tv", "watch_movie"):
        from systems.action_router import _route_watch_tv
        before = c.get("activity")
        _route_watch_tv(c, world, {}, movie=activity_type == "watch_movie")
        act = c.get("activity")
        return bool(act and act is not before and act.get("type") == activity_type)

    # A nap is a short sleep, not an activity of its own (the user, 2026-12-14: "nap is just a short sleep" -- and as
    # its own type it was missed everywhere sleep is handled: Pamela napped standing up, and a nap recovered nothing,
    # body.py only counts "sleep" as asleep). Same bed, same lying down, same recovery and animations; only shorter.
    nap = activity_type == "nap"
    if nap:
        activity_type = "sleep"
        config = ACTIVITIES["sleep"]

    if nap:
        from systems.body import compute_needed_sleep_ticks
        duration = max(10 * 60, min(compute_duration_ticks(c, ACTIVITIES["nap"]["base_duration_minutes"]),
                                    compute_needed_sleep_ticks(c, floor=False)))
    elif activity_type == "sleep":
        # Real, fatigue/energy/sleep_debt-aware duration instead of the
        # generic flat-base-plus-jitter formula -- see systems/body.py::
        # compute_needed_sleep_ticks() for why (this is the direct fix
        # for a confirmed live bug: a bathroom-interrupted sleep resumed
        # via this same start_activity("sleep") call got a brand-new
        # flat ~8h sleep stacked on top of an already-mostly-recovered
        # night).
        from systems.body import compute_needed_sleep_ticks
        duration = compute_needed_sleep_ticks(c)
    else:
        duration = compute_duration_ticks(

            c,

            config[
                "base_duration_minutes"
            ]
        )

    # no_target activities (systems/chores.py's clean_floors/dust_and_wipe
    # -- "clean wherever you currently are") have no prop to walk to at
    # all, so there's no anchor to find -- start straight at "using",
    # same as action_router.py's _scaffold()-based actions (jog, etc.).
    if config.get("no_target"):
        c["activity"] = _occupy(c, world, {
            "type": activity_type,
            "phase": "using",
            "phase_started_tick": world["tick"],
            "duration": duration,
            "state": {},
        })
        from core.event_bus import emit
        emit("activity_started", {
            "character_id": c["id"], "activity_type": activity_type,
            "x": c.get("x"), "y": c.get("y"), "building_id": c.get("building_id"),
        })
        return True

    interaction = begin_interaction(

        c,

        world,

        config["interaction"]
    )
    if not interaction:
        # Confirmed live bug: begin_interaction() returning None covers
        # TWO different outcomes -- "genuinely nothing to do" AND
        # "queued at the only occupied instance, real wait activity
        # already scaffolded" (systems/interactions.py's queueing path,
        # see this session's toilet-impatience work). Treating both as
        # a bare failure let resolve_strategy()'s intention loop fall
        # through to a LOWER-priority intention that happened to
        # succeed, silently overwriting/abandoning the freshly-queued
        # "wait" activity the same tick it was set up -- a character
        # queued for the bathroom would just wander off to get a drink
        # instead, still needing the toilet, no longer actually waiting
        # for it. A queued wait is a real, meaningful activity (the
        # character IS doing something -- waiting) so it counts as
        # "started" here, same as any other successful activity.
        return bool(c.get("activity") and c["activity"].get("type") == "wait")

    prop = interaction["prop"]
    anchor = interaction["anchor"]

    c["activity"] = _occupy(c, world, {

        "type":
            activity_type,

        "phase":
            "walking",

        "phase_started_tick":
            world["tick"],

        "target_id":
            prop["id"],

        "anchor_name":
            anchor["name"],

        "duration":
            duration,

        "state": {}
    })
    if nap:
        c["activity"]["nap"] = True

    # convenience_store_checkout has no external caller-supplied item --
    # pick from the register's own catalog (definitions.json's "register"
    # prop_template) right here at start, same as every other activity
    # resolves its own specifics without external input.
    if activity_type == "convenience_store_checkout" and prop.get("catalog"):
        import random as _random
        from systems.clothing import is_body_compatible
        item_templates = world.get("definitions", {}).get("item_templates", {})
        stock = [
            entry for entry in prop["catalog"]
            if is_body_compatible(item_templates.get(entry["item_template"], {}), c.get("model"))
        ]
        if stock:
            c["activity"]["state"]["catalog_entry"] = _random.choice(stock)

    request_route_to_anchor(

        c,

        world,

        prop,

        anchor
    )

    from core.event_bus import emit
    emit("activity_started", {
        "character_id": c["id"], "activity_type": activity_type,
        "target_id": prop["id"], "anchor_name": anchor["name"],
        "x": c.get("x"), "y": c.get("y"), "building_id": c.get("building_id"),
    })

    return True

# =========================================================
# USE SEAT / FINISH SEATED
# =========================================================
# Sitting is open-ended: reaching the "using" phase marks the queue task
# done and clears the activity so a dependent task (e.g. a hobby session)
# can dispatch next while the character stays seated. Standing back up is
# driven externally — by complete_activity()'s hobby-session branch, or an
# explicit stand_up route — via _finish_seated(), not by this function
# staying active.

def _execute_retrieve_or_return(c, world, act):
    """Fetch a thing from where it's kept (or lying), or put it back (systems/item_fetch.py). Called but never written
    until 2026-12-15 -- dispatching a fetch crashed."""
    from systems.item_fetch import execute
    return execute(c, world, act)


def _execute_search_room(c, world, act):
    """Search a room's storage for a kind of thing (the old hobby-planner task). Finds it in their home: fetched like any
    other; else the search fails and they know it's not there."""
    from systems.item_fetch import _find_at_home, execute
    if not act.get("item_id"):
        it, src = _find_at_home(c, world, (act.get("item_type"),))
        if it is None:
            from systems.activity_queue import mark_queue_task_done
            from systems.occupancy import interrupt_activity
            mark_queue_task_done(c, "search_room", success=False)
            interrupt_activity(c, world, reason="searched -- it isn't here", outcome="interrupted")
            return False
        act.update(item_id=it["id"], container_id=src.get("container_id"), placed=bool(src.get("placed")))
    return execute(c, world, act)


def _execute_use_seat(c, world, act):
    from systems.posture import set_posture

    phase = act.get("phase", "walking")

    if phase == "walking":
        if c.get("is_moving"):
            return True

        # Arrived — anchor onto the seat and sit down. seat_prop_id is set
        # on the character (not just the activity dict) because that's
        # what complete_activity()'s hobby-session branch and
        # _finish_seated() both read to know a character is seated.
        c["seat_prop_id"] = act.get("seat_prop_id")
        set_posture(c, world, "sitting_seat")
        set_activity_phase(act, "using", world)
        return True

    if phase == "using":
        from systems.activity_queue import mark_queue_task_done
        from systems.occupancy import interrupt_activity
        mark_queue_task_done(c, "use_seat", success=True)
        interrupt_activity(c, world, reason="sat down; the seat is theirs until they stand up", outcome="completed")
        c["current_intention"] = None
        return False

    return True


def _finish_seated(c, world):
    from systems.posture import set_posture

    c.pop("seat_prop_id", None)
    release_anchor(c, world)
    set_posture(c, world, "standing")


# =========================================================
# EXECUTE ACTIVITY
# =========================================================

SOCIALIZE_EARSHOT_TILES = 6.0          # further apart than this (systems/conversation_outcome.py EARSHOT_TILES) ...
SOCIALIZE_AWAY_GRACE_TICKS = 30        # ... for this long, and the chat is over


def _socialize_partner_gone(c, world, act):
    """The person c is socializing with has gone: missing, dead, off the map, in another building, or out of earshot --
    for SOCIALIZE_AWAY_GRACE_TICKS in a row (a step to the fridge doesn't end it)."""
    p = (world.get("characters") or {}).get(act.get("target_id"))
    from systems.social import why_cant_talk
    if why_cant_talk(p) in ("nobody", "gone", "asleep", "unconscious"):
        return True                                   # fallen asleep mid-chat: over at once, no grace
    away = (not p or p.get("alive") is False or p.get("off_grid")
            or (p.get("building_id") and c.get("building_id") and p.get("building_id") != c.get("building_id")))
    if not away:
        try:
            dx, dy = float(p.get("x", 0)) - float(c.get("x", 0)), float(p.get("y", 0)) - float(c.get("y", 0))
            away = (dx * dx + dy * dy) ** 0.5 > SOCIALIZE_EARSHOT_TILES
        except (TypeError, ValueError):
            away = False
    t = world.get("tick", 0)
    if not away:
        act.pop("_partner_away_since", None)
        return False
    since = act.setdefault("_partner_away_since", t)
    return t - since >= SOCIALIZE_AWAY_GRACE_TICKS


TALKLESS_S = 60


def _nobody_talking(c, world, act):
    """Socializing, but the conversation is over or never came about."""
    from systems.talk_scripts import talking
    t = world.get("tick", 0)
    if talking(world, c.get("id"), act.get("target_id")):
        act.pop("_talkless_since", None)
        return False
    return t - act.setdefault("_talkless_since", t) >= TALKLESS_S


def execute_activity(

    c,

    world,

    act
):

    activity_type = act.get(
        "type"
    )

    # Resolve the interaction name for animation lookups
    # (LLM-dispatched activities store it as act["interaction"];
    #  ACTIVITIES-config activities use their config's "interaction" field)
    interaction = (
        act.get("interaction")
        or ACTIVITIES.get(activity_type, {}).get("interaction")
        or activity_type
    )

    # Socializing with someone who has gone (left the house, out of earshot, off the map) is over: live (2026-11-21)
    # Patrick kept "socializing" with Margaret for its full 15 minutes while she stood at the bus stop.
    if activity_type == "socialize" and act.get("phase") == "using" and act.get("target_id"):
        if _nobody_talking(c, world, act):
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="nobody was talking")
            from brain.cognition_scheduler import wake_character
            wake_character(c, world, "activity_finished", {"activity": "socialize"})
            return
        if _socialize_partner_gone(c, world, act):
            from systems.occupancy import interrupt_activity
            other = ((world.get("characters") or {}).get(act["target_id"]) or {}).get("name") or "they"
            interrupt_activity(c, world, reason=f"{other} left")
            from brain.cognition_scheduler import wake_character
            wake_character(c, world, "activity_finished", {"activity": "socialize"})
            return

    # =====================================================
    # WALKING  — wait until movement system clears is_moving
    # =====================================================

    # Walked to the home computer for something to do on it (action_router._require_phone_or_computer): sat down --
    # now the game / video / search itself.
    if act.get("then_action") and act.get("phase") == "walking" and not c.get("is_moving"):
        then = act.pop("then_action")
        from systems.action_router import route_action
        c["activity"] = None
        try:
            route_action(c, world, then, None, world.get("definitions") or {})
            from systems.screen_activity import after_route
            after_route(c, world, then)
        except Exception as exc:                              # noqa: BLE001
            print(f"[computer] {c.get('name')}: {then.get('type')} at the computer failed: {exc!r}")
        if not c.get("activity"):
            prop = get_prop_by_id(world, act.get("computer_prop_id"))
            if prop and prop.get("occupied_by") == c.get("id"):
                prop["occupied_by"] = None
        return True

    # =====================================================
    # CARRY — special multi-leg phases
    # picking_up → delivering → put_down
    # =====================================================

    if interaction == "carry":

        phase = act.get("phase", "picking_up")

        if phase == "walking":
            # Walking to the prop to pick up
            if c.get("is_moving"):
                return True
            # Arrived at prop — attach it to character
            prop = get_prop_by_id(world, act.get("target_id"))
            if prop:
                prop["carried_by"] = c["id"]
                prop["visible"] = False   # hide world instance; frontend shows carried model
                c["carrying"] = act.get("target_id")
            set_activity_phase(act, "picking_up", world)
            c["animation_state"] = "pick_up"
            return True

        if phase == "picking_up":
            # Brief pickup animation, then route to destination
            elapsed = world["tick"] - act["phase_started_tick"]
            if elapsed < 3:
                return True
            dest = act.get("destination") or {}
            dest_x = dest.get("x", c.get("x", 0))
            dest_y = dest.get("y", c.get("y", 0))
            c["move_target"] = {"x": dest_x, "y": dest_y, "target_type": "tile"}
            # A move_target alone moves nobody -- only a planned route does. This
            # used to just set is_moving=True, so the character stood there
            # "moving" with no route until the activity watchdog gave up ~600
            # ticks later, leaving the prop hidden in their hands. No route
            # (no destination given, already there, unreachable) means put it
            # down right here.
            from systems.navigation import plan_character_route
            routed = bool(dest) and plan_character_route(world, c, dest_x, dest_y)
            c["is_moving"] = bool(routed)
            if routed:
                from systems.movement import start_moving
                start_moving(c, world)
            if routed:
                set_activity_phase(act, "delivering", world)
                c["animation_state"] = "carry_walk"
            else:
                c["move_target"] = None
                set_activity_phase(act, "put_down", world)
                c["animation_state"] = "put_down"
            return True

        if phase == "delivering":
            # Walking to destination while carrying
            if c.get("is_moving"):
                c["animation_state"] = "carry_walk"
                return True
            set_activity_phase(act, "put_down", world)
            c["animation_state"] = "put_down"
            return True

        if phase == "put_down":
            # Release prop at current position
            prop = get_prop_by_id(world, act.get("target_id"))
            if prop:
                prop["x"] = c.get("x", 0)
                prop["y"] = c.get("y", 0)
                prop.pop("carried_by", None)
                prop["visible"] = True
                # If carrying a seat to a target prop, rotate it to face the target
                if act.get("is_seat_carry"):
                    target_prop = get_prop_by_id(world, act.get("destination", {}).get("target_prop_id"))
                    if target_prop:
                        import math
                        dx = target_prop["x"] - prop["x"]
                        dy = target_prop["y"] - prop["y"]
                        prop["rotation"] = round(math.degrees(math.atan2(dx, dy)) / 90) * 90
            c.pop("carrying", None)
            from systems.activity_queue import mark_queue_task_done
            mark_queue_task_done(c, "carry_seat", success=True)
            finish_activity(c, world)
            return False

        return True

    # =====================================================
    # ORDER TAXI — order (call/app) -> walk to pickup spot -> wait for
    # the vehicle (systems/rideshare.py). Placed before walking so it
    # can manage its own movement, same as CARRY above.
    # =====================================================

    if interaction == "order_taxi":

        phase = act.get("phase", "ordering")

        if phase == "ordering":
            method = act.get("params", {}).get("method", "phone_app")
            if method == "phone_call":
                from systems.action_router import _route_order_taxi_by_phone_call as _order
            else:
                from systems.action_router import _route_order_taxi_by_phone_app as _order
            _order(c, world, {"destination": act.get("params", {}).get("destination")})

            if not c.get("pickup_request", {}).get("vehicle_id"):
                # Couldn't order (no phone/app/road network) -- bail out
                # of the activity rather than waiting forever.
                finish_activity(c, world)
                return False

            pickup = c["pickup_request"]["location"]
            from systems.road_network import nearest_road_tile
            spot = nearest_road_tile(world, pickup["x"], pickup["y"]) or (pickup["x"], pickup["y"])
            c["move_target"] = {"x": spot[0], "y": spot[1], "target_type": "tile"}
            from systems.movement import start_moving
            start_moving(c, world)
            set_activity_phase(act, "walking_to_pickup", world)
            c["animation_state"] = "walk"
            return True

        if phase == "walking_to_pickup":
            if c.get("is_moving"):
                return True
            set_activity_phase(act, "waiting_for_taxi", world)
            c["animation_state"] = "idle"
            return True

        if phase == "waiting_for_taxi":
            status = c.get("pickup_request", {}).get("status")
            if status in ("in_transit", "arrived"):
                finish_activity(c, world)
                return False
            return True

        return True

    # =====================================================
    # SEARCH ROOM — walk to each container prop, check contents
    # Placed before walking so it can manage its own movement.
    # =====================================================

    if activity_type == "search_room":
        return _execute_search_room(c, world, act)

    # =====================================================
    # RETRIEVE ITEM — walk to container, pick up item, carry to dest
    # =====================================================

    if activity_type in ("retrieve_item", "return_item"):
        return _execute_retrieve_or_return(c, world, act)

    if act.get("target_id") and (c.get("prop_bans") or {}).get(act.get("target_id")):   # an ultimatum's ban
        from systems.conditional_demands import prop_banned
        ban = prop_banned(c, world, act.get("target_id"))
        if ban:
            c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                f"You're not allowed to use the {ban.get('name') or 'it'} -- the ultimatum.")
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="not allowed to use it", outcome="interrupted")
            return False

    if activity_type == "change_outfit":                    # to their room, change (systems/outfits.py)
        from systems.outfits import execute as _change_outfit
        return _change_outfit(c, world, act)

    # =====================================================
    # USE SEAT — walk to chair, sit, mark as seated
    # =====================================================

    if activity_type == "use_seat":
        return _execute_use_seat(c, world, act)

    # =====================================================
    # WAIT (queued for an occupied appliance) — timing/give-up is owned
    # entirely by systems/waiting.py::tick_waiting(), never by this
    # function's generic elapsed>=duration completion below. Confirmed
    # live bug: this activity carried a plain numeric "duration" like
    # every other activity type, so the generic "using" phase block a
    # little further down auto-completed and cleared it every ~2 minutes
    # regardless of whether the appliance had actually freed up -- wiping
    # the patience/bang-count escalation state and forcing a full fresh
    # queue-rejoin. The give-up counter could never accumulate past its
    # first cycle before being reset out from under it, so a character
    # could end up waiting far longer than any patience setting intended
    # (confirmed live: nearly an hour). tick_waiting() and
    # release_anchor()'s queue-pop both already clear c["activity"]
    # directly when it's actually time to move on -- nothing here needs
    # to duplicate that.
    # =====================================================

    if activity_type == "wait":
        return True

    # =====================================================
    # WALKING  — wait until movement system clears is_moving
    # =====================================================

    if act.get("phase", "using") == "walking":

        if c.get("is_moving"):
            # Confirmed live UX complaint: walking the full, exact
            # pathfound route to an anchor -- especially with prop-
            # spacing collision avoidance widening the route around
            # furniture -- can take a noticeably long real-time while for
            # what's conceptually just "go stand next to this thing."
            # Once within a short final stretch, cut it short and snap
            # the rest of the way rather than making the character walk
            # out every last tile.
            target_id = act.get("target_id")
            anchor_name = act.get("anchor_name")
            if target_id and anchor_name:
                close_prop = get_prop_by_id(world, target_id)
                close_anchor = get_anchor(close_prop, anchor_name) if close_prop else None
                if close_anchor:
                    dist = abs(c.get("x", 0) - close_anchor["x"]) + abs(c.get("y", 0) - close_anchor["y"])
                    if dist <= WALK_SNAP_RADIUS:
                        c["is_moving"] = False
                        c["route"] = []
                        c["move_target"] = None
            if c.get("is_moving"):
                return True

        # Character arrived — snap logical grid position to anchor
        prop = get_prop_by_id(world, act.get("target_id"))
        if prop and act.get("anchor_name"):
            anchor = get_anchor(prop, act["anchor_name"])
            if anchor:
                c["x"] = anchor["x"]
                c["y"] = anchor["y"]

        # Resolve animation: clean gets prop-aware variant
        if interaction in ("clean", "clean_floor", "sweep", "scrub",
                           "wipe", "wash_dishes", "window_clean"):
            using_anim = get_clean_animation(prop, "using") if prop else "clean_generic"
        else:
            using_anim = get_phase_animation(interaction, "using")

        # Trigger prop animation (door opens, button activates, etc.)
        _set_prop_anim(prop, _PROP_ANIM_STATES.get(interaction, (None, None))[0])

        # Posture bookkeeping for activity types with an unambiguous
        # posture (sleep/use_toilet -- see _ACTIVITY_POSTURE above this
        # function). Called here, once the character has actually arrived,
        # rather than at start_activity() time, so they aren't shown lying/
        # sitting while still walking to the bed/toilet. c["animation_state"]
        # gets overwritten by using_anim right below regardless of the
        # transition key set_posture() writes -- that's fine, c["posture"]
        # itself (what the Inspector displays) is what actually needed
        # fixing; the missed transition clip is a minor, accepted cosmetic
        # trade-off of reusing this one shared insertion point.
        target_posture = _ACTIVITY_POSTURE.get(act.get("type"))
        if not target_posture and str(act.get("anchor_name") or "").startswith("anchor_sit"):
            target_posture = "sitting_seat"        # sit in park, sit and relax, ...: whatever uses a seat anchor sits
        if not target_posture and interaction == "eat" and _sit_at_table(c, world, prop):
            target_posture = "sitting_seat"        # a meal at the table is eaten sitting on a chair at it
        if target_posture:
            from systems.posture import set_posture
            set_posture(c, world, target_posture)

        set_activity_phase(act, "using", world)
        c["animation_state"] = using_anim

        # Per the user's explicit ask: a distinct event for the moment the
        # walk-to-target actually finishes and the real interaction
        # begins -- separate from "activity_started" (fired back when the
        # walk itself began, see start_activity()) and from "activity_
        # completed" (the interaction's own finish). Reuses debug_log.py's
        # existing green/memory pipeline, just a third lifecycle point.
        from systems.debug_log import log_activity
        log_activity(c, world, act.get("type", "?"), "reached target, interaction begun", target_id=act.get("target_id"),
                    interaction=act.get("interaction"), anchor_name=act.get("anchor_name"))

        # A real sleep session just began (phase_started_tick/duration are
        # both fresh as of the line above) -- this is the one moment
        # systems/alarm_habits.py can accurately project tonight's rolled
        # sleep duration forward against tomorrow's schedule and decide
        # whether this character would benefit from (and remembers to
        # set) a phone alarm. Local import to avoid a module-load cycle.
        if act.get("type") == "sleep" and not act.get("nap"):
            from systems.alarm_habits import maybe_set_alarm_for_tomorrow
            maybe_set_alarm_for_tomorrow(c, world)

        return True

    # =====================================================
    # USING  — tick elapsed time
    # =====================================================

    if act.get("phase", "using") == "using":

        elapsed = world["tick"] - act["phase_started_tick"]

        if elapsed >= act["duration"]:

            # Trash/Destroy: remove prop from world on completion
            if interaction in ("trash", "destroy"):
                prop = get_prop_by_id(world, act.get("target_id"))
                if prop:
                    props = world.get("props", {})
                    pid = prop.get("id")
                    if isinstance(props, dict):
                        props.pop(pid, None)
                    else:
                        world["props"] = [p for p in props if p.get("id") != pid]
                    # "destroy" is a real offense (vandalism), not the
                    # legitimate garbage disposal "trash" is -- see
                    # systems/emergency.py::report_property_damage_incident,
                    # picked up by action_router.py::_route_call_parent /
                    # context_builder.py's call_parent-offering logic with
                    # zero changes to either.
                    if interaction == "destroy":
                        try:
                            from systems.emergency import report_property_damage_incident
                            report_property_damage_incident(world, c, prop)
                        except Exception:
                            pass
                        try:
                            from systems.detective_work import notice_property_damage
                            notice_property_damage(c, prop, world)
                        except Exception:
                            pass
                        # Curiosity hook (systems/curiosity.py): a real
                        # audible event a nearby character could notice
                        # and go investigate -- see brain/perception.py's
                        # VOLUME_TIERS.
                        try:
                            from brain.perception import emit_ambient_sound
                            emit_ambient_sound(world, prop["x"], prop["y"], "breaking_glass", "loud")
                        except Exception:
                            pass

            # Reset prop animation (door closes, button returns to idle, etc.)
            prop = get_prop_by_id(world, act.get("target_id"))
            _set_prop_anim(prop, _PROP_ANIM_STATES.get(interaction, (None, None))[1])

            complete_activity(c, world, act)
            set_activity_phase(act, "finishing", world)
            c["animation_state"] = get_phase_animation(interaction, "finishing")

            # Wake the character for a fresh (brief-mode) think() once the
            # finishing animation plays out — see brain/cognition_scheduler.py.
            # Deliberately only fired on this specific transition, not every
            # set_activity_phase() call (walking/picking_up/delivering/etc.
            # are still mid-activity and the existing c["activity"] gate
            # already short-circuits update_agent() for those).
            from core.event_bus import emit
            from brain.cognition_scheduler import wake_character
            emit("activity_phase_changed", {
                "character_id": c["id"],
                "activity_type": act.get("type"),
                "from_phase": "using",
                "to_phase": "finishing",
            })
            wake_character(c, world, "activity_phase_changed")

        return True

    # =====================================================
    # FINISHING  — one tick to play finishing animation
    # =====================================================

    if act.get("phase", "using") == "finishing":

        finish_activity(c, world)
        return False

    return True
#=======================================================
# REAL ITEM RESOLUTION FOR EAT/DRINK COMPLETION
# =========================================================
# complete_activity()'s eat_snack/drink_water/eat branches used to look
# up act["target_id"] (always a PROP id -- fridge/table/sink, see
# start_activity() above) in world.get("items", {}), a dict nothing in
# the backend ever writes to -- so real fridge/cabinet/bowl stock was
# never actually consumed, only a small flat fallback applied regardless.
# These helpers resolve against where items really live: prop storage
# (systems/containers.py's ensure_prop_storage, e.g. fridge_a/
# kitchen_cabinet), placed containers (a fruit bowl), and the character's
# own inventory/held_stack.

def _household_storage_containers(c, world):
    """Yields every real storage container belonging to c's household --
    fridge/cabinet/counter props and food-capable placed items (e.g. a
    fruit bowl) -- the actual physical stock behind the abstract
    household_storage.py resource-pool hints resolve_hunger_strategy()
    checks to decide whether to pursue eating at all."""
    from systems.containers import ensure_prop_storage, ensure_item_container

    household = world.get("households", {}).get(c.get("household_id"))
    building_ids = set(household.get("building_ids", [])) if household else set()

    for prop in world.get("props", []):
        if prop.get("building_id") not in building_ids:
            continue
        container = ensure_prop_storage(prop, world)
        if container:
            yield container

    for item in world.get("placed_items", {}).values():
        container = item if "items" in item else ensure_item_container(item, world)
        if container:
            yield container


def _find_and_consume_food(c, world, category="food"):
    """Pulls one matching item out of the character's household's real
    storage, returns the removed item (make_item()'s flat template
    fields -- category/nutrition/etc. -- are already merged onto it, so
    on_consume_complete can read them directly), or None if nothing
    matching exists anywhere in the household."""
    from systems.containers import remove_from_container

    for container in _household_storage_containers(c, world):
        for entry in list(container.get("items", [])):
            # edible (definitions.json item_templates) is the newer,
            # explicit signal -- checked alongside category for the same
            # "is this real, established food" reasoning contagion.py's
            # own category/is_food dual-check already uses elsewhere.
            if entry.get("category") == category or (category == "food" and entry.get("edible")):
                removed = remove_from_container(container, entry["id"], quantity=1)
                if removed.get("success"):
                    return removed["item"]
    return None


def _take_item_anywhere(c, world, item_id):
    """Removes and returns the item instance matching item_id from
    wherever it actually is -- the character's own inventory/held_stack,
    a household storage container, or a bare placed item. Used by the
    "eat"/"drink_alcohol"/"have_drink" LLM-direct actions
    (action_router.py::_route_eat and friends) to resolve+consume the
    one specific item the LLM referenced -- unlike
    _find_and_consume_food() above, which picks ANY matching-category
    item rather than a pre-chosen id."""
    for pool in (c.get("inventory", []), c.get("held_stack", [])):
        for i, item in enumerate(pool):
            if item.get("id") == item_id:
                return pool.pop(i)

    from systems.containers import remove_from_container
    for container in _household_storage_containers(c, world):
        removed = remove_from_container(container, item_id)
        if removed.get("success"):
            return removed["item"]

    placed = world.get("placed_items", {})
    if item_id in placed:
        return placed.pop(item_id)

    return None


_GLASS_TEMPLATE_IDS = ("glass_water", "glass_wine", "glass_rocks")


def _find_clean_glass(c):
    """A character's own clean drinking glass (pocket/held/worn) -- see
    the DRINK completion branch below. Not removed/consumed -- glasses
    are reusable, just marked dirty until washed (systems/activities.py's
    existing wash_dishes activity)."""
    for pool in (c.get("inventory", []), c.get("held_stack", [])):
        for item in pool:
            if item.get("template_id") in _GLASS_TEMPLATE_IDS and not item.get("states", {}).get("dirty"):
                return item
    for item in (c.get("worn") or {}).values():
        if item and item.get("template_id") in _GLASS_TEMPLATE_IDS and not item.get("states", {}).get("dirty"):
            return item
    return None


#=======================================================
# COMPLETE ACTIVITY
# =========================================================

_INTERACT_AS = {"drink": "drink", "eat": "eat"}


def complete_activity(

    c,

    world,

    act
):

    activity_type = act["type"]
    if activity_type in ("work_video_call", "work_phone_call"):
        from systems.evening_tasks import meeting_done
        meeting_done(c, world)                    # the evening's work goes on after it (the intention stays)
    if activity_type in ("do_homework", "work_from_home"):
        from brain.intentions import remove_intention
        remove_intention(c, "homework" if activity_type == "do_homework" else "work_from_home")
        from brain.memory import store_memory
        store_memory(c, "You got your homework done." if activity_type == "do_homework"
                     else "You put in some extra work from home.", importance=0.25, tags=["routine", activity_type],
                     tick=world.get("tick", 0), source="internal")
    # The model often picks a plain "interact" with the sink (interaction "drink") or the table ("eat"): that has to do
    # what drinking / eating does. Live (2026-11-22): Rachel "drank" at the sink five times in ten minutes -- an
    # interact-drink restored nothing, so she stayed thirsty and went straight back.
    if activity_type == "interact" and act.get("interaction") in _INTERACT_AS:
        activity_type = _INTERACT_AS[act["interaction"]]
    # Done: what its completion starts next (the next queued task, back to bed after the toilet) is not a second
    # activity on top of this one (systems/occupancy.py::occupy).
    act["_completed"] = True
    if activity_type == "interact" and act.get("interaction") in ("open_storage", "grab_item"):
        try:                                              # a drawer / cabinet: see in it, take something out
            from systems.storage_use import on_interact_done
            on_interact_done(c, world, act)
        except Exception as exc:                          # noqa: BLE001
            print(f"[activities] storage: {exc!r}")
    from systems.lt_needs import satisfy_from_activity
    satisfy_from_activity(c, world, act, activity_type)

    # =====================================
    # RELEASE RESERVED ANCHOR
    # =====================================
    # begin_interaction() (interactions.py) reserves an anchor for every
    # interaction-based activity (use_toilet, take_shower, wash_hands, ...),
    # but until now the only release call site was the hobby_session/
    # seat_prop_id branch below -- every other activity's anchor stayed
    # "occupied_by" its user forever, permanently blocking anyone else from
    # ever using that toilet/sink/shower again. release_anchor() is a safe
    # no-op when c["occupying"] isn't set, so this is correct for every
    # activity type, not just the ones that already called it.
    release_anchor(c, world)

    # =====================================
    # ADVANCE ACTIVITY QUEUE
    # =====================================

    from systems.activity_queue import mark_queue_task_done
    mark_queue_task_done(c, activity_type, success=True)

    # Expectation completion -- must read _active_hobby_params BEFORE the
    # "HOBBY SESSION" block below pops it. No-ops instantly if this
    # activity wasn't dispatched for an expectation (the common case).
    from systems.expectation_planner import on_expectation_activity_complete
    on_expectation_activity_complete(c, world, c.get("_active_hobby_params"))

    # =====================================
    # HOBBY SESSION — consume item uses
    # and queue put-away for organized chars
    # =====================================

    if activity_type == "hobby_session" or c.get("_active_hobby_params"):
        hobby_params = c.pop("_active_hobby_params", None) or act
        from systems.hobby_planner import consume_hobby_uses
        consume_hobby_uses(c, world, hobby_params)
        # Stand up if the character was seated for this hobby
        if c.get("seat_prop_id"):
            _finish_seated(c, world)

    if c.get("_meal_seat"):                                # up from the chair they ate on (_sit_at_table)
        from systems.occupancy import release_meal_seat
        from systems.posture import set_posture
        release_meal_seat(c, world)
        set_posture(c, world, "standing")

    # =====================================
    # GENERATE WASTE
    # =====================================
    household = world[
        "households"
    ].get(
        c.get("household_id")
    )

    if household:

        generate_activity_waste(

            household,

            act
        )

    # =====================================
    # SPILL — a small, real chance of an accidental mess on finishing
    # eating/drinking. Deliberately NOT a separate reactive pipeline:
    # systems/chores.py::maybe_react_to_mess (same cleanliness cadence,
    # already wired into sim_loop.py) already notices any zone that
    # crosses below a character's own threshold and nags/blames/
    # self-cleans generically, regardless of why it got dirty -- a spill
    # just needs to be a real, acute cleanliness hit, not its own
    # duplicate notice-and-react system.
    # =====================================
    if activity_type in ("eat_meal", "eat_snack", "drink", "drink_water",
                          "drink_alcohol", "have_drink"):
        from systems.chores import maybe_spill
        maybe_spill(c, world)
    try:                                              # every activity dirties the room by its cost (mess_costs.json)
        from systems.chores import activity_mess
        activity_mess(c, world, activity_type)
    except Exception as exc:                          # noqa: BLE001
        print(f"[activities] mess: {exc!r}")

    # =====================================
    # SLEEP
    # =====================================

    from systems.body import (
        on_sleep_complete, on_shower_complete, on_bath_complete,
        on_brush_teeth_complete, on_wash_hands_complete,
        on_eat_complete, on_drink_complete, on_toilet_complete,
    )

    if activity_type == "sleep":
        duration = (c.get("activity") or {}).get("duration", 28800) / 60
        on_sleep_complete(c, duration, world=world, nap=bool((c.get("activity") or {}).get("nap")))
        # Posture bookkeeping — set_posture() also writes a transient
        # "lying_to_standing" animation_state, but the very next line in
        # the caller (the "using" phase's completion branch) immediately
        # overwrites it with the "finishing" phase's wake_up clip, so the
        # transition key itself is never actually rendered here. That's
        # fine: promote_pending_posture() no-ops safely once it sees
        # animation_state no longer matches what it armed (see its guard),
        # and wake_up -> idle already carries the character to a sane
        # resting animation via finish_activity() a tick later.
        from systems.posture import set_posture
        set_posture(c, world, "standing")

    # =====================================
    # TOILET
    # =====================================

    elif activity_type in ("use_toilet", "use_toilet_bowels"):
        # Confirmed live bug: unlike "sleep" just above, this branch never
        # reset posture on completion -- a character kept c["posture"] ==
        # "sitting_seat" indefinitely after standing up and walking away,
        # so anyone who queued for the SAME toilet later (and got stuck
        # standing at its anchor tile while waiting) visually read as
        # "also sitting on the toilet right now" even though only one
        # person was actually using it.
        from systems.posture import set_posture
        set_posture(c, world, "standing")
        on_toilet_complete(c)
        if activity_type == "use_toilet_bowels" and random.random() < 0.35:
            try:
                from systems.reactions import trigger_reaction
                trigger_reaction(c, world, "gas_release", tick=world.get("tick", 0))
            except Exception:
                pass

        # Per the user's explicit ask: a bathroom break that interrupted
        # sleep (brain/agent_loop.py's sleep-specific urgent-bladder/
        # bowels handling) should resume sleep afterward, not just leave
        # the character up. Reuses start_activity()'s own real anchor-
        # finding/routing/duration pipeline -- the exact same one sleep
        # normally starts through -- rather than reinventing any of it;
        # the freshly-computed duration reflects their current (still
        # mostly satisfied) fatigue, not a fresh full night from scratch.
        if c.pop("_resume_sleep_after_bathroom", None):
            from systems.pause_log import note as _pnote
            _pnote(c, world, "sleep", "resumed", "back from the toilet")
            start_activity(c, world, "sleep")

    # =====================================
    # OUTDOORS (Reduce Pressure: no toilet near, nobody in view -- a bush)
    # =====================================

    elif activity_type in ("relieve_outdoors", "relieve_outdoors_bowels"):
        from systems.posture import set_posture
        set_posture(c, world, "standing")
        b = c.setdefault("body", {})
        if activity_type == "relieve_outdoors":
            b["bladder"] = random.uniform(2, 8)
        else:
            b["bowels"] = max(0, b.get("bowels", 0) - random.uniform(50, 65))
            b["hygiene"] = max(0, b.get("hygiene", 100) - 15)      # no toilet paper, no sink
        from systems.body import touch
        touch(c)
        try:
            from brain.memory import store_memory
            store_memory(c, "I had to go behind a bush -- there was no toilet anywhere near.", importance=0.25,
                         tags=["body", "outdoors"], tick=world.get("tick", 0), source="internal")
        except Exception:
            pass

    # =====================================
    # PRIVATE (Relieve Sexual Tension: nobody available, somewhere private)
    # =====================================

    elif activity_type in ("masturbate_private", "masturbate_in_bed", "masturbate_on_toilet", "masturbate_in_shower",
                           "masturbate_to_porn", "masturbate_to_porn_tv"):
        from systems.posture import set_posture
        set_posture(c, world, "standing")
        from systems.libido import note_released
        note_released(c, world, how="solo")
        if activity_type == "masturbate_in_shower":
            from systems.body import on_shower_complete
            on_shower_complete(c)

    elif activity_type == "make_drawing":
        import random as _random
        from systems.personal_items import make_drawing_item, add_item
        subject = _random.choice([
            "a horse", "the family", "a dinosaur", "a rainbow", "a rocket ship",
            "a house with a big sun", "a cat", "a superhero", "the ocean", "a robot",
        ])
        doc = make_drawing_item(subject, world=world)
        add_item(c, doc)

    elif activity_type == "vomit":
        from systems.body import on_vomit_complete
        on_vomit_complete(c, world)

    # =====================================
    # SHOWER / BATH
    # =====================================

    elif activity_type == "take_shower":
        on_shower_complete(c)

    elif activity_type == "take_bath":
        on_bath_complete(c)

    # =====================================
    # TEETH / HANDS
    # =====================================

    elif activity_type == "brush_teeth":
        on_brush_teeth_complete(c)

    elif activity_type == "wash_hands":
        on_wash_hands_complete(c)

    # =====================================
    # DRINK
    # =====================================

    elif activity_type == "time_to_myself":
        pass                                              # what it does to them: activity_templates.time_to_myself

    elif activity_type == "wash_up":
        b = c.setdefault("body", {})
        b["hygiene"] = min(100, b.get("hygiene", 50) + 25)
        b["odor"] = max(0, b.get("odor", 0) - 20)
        from systems.body import touch
        touch(c)

    elif activity_type in ("drink", "drink_water"):
        # Tap water at a sink -- see strategy.py::resolve_thirst_strategy
        # and the new "drink" anchor on kitchen_sink/bathroom_sink.
        # Properly filling and drinking from a glass hydrates well; no
        # clean glass on hand still works (cupped hands), just less
        # effectively -- never a hard block, so a character can't get
        # soft-locked out of hydrating entirely.
        glass = _find_clean_glass(c)
        if glass:
            glass.setdefault("states", {})["dirty"] = True
            on_drink_complete(c, hydration_value=35, volume=20)
        else:
            on_drink_complete(c, hydration_value=15)

    elif activity_type == "plan_research":           # systems/life_plans.py: a session on a household plan's costs
        from systems.life_plans import research_done
        research_done(c, world, act)

    elif activity_type == "advisor_call":            # systems/life_plans.py: the financial advisor
        from systems.life_plans import advisor_done
        advisor_done(c, world, act)

    elif activity_type == "use_substance":           # systems/substances.py: a cigarette, a joint, pills, a line
        from systems.substances import finish_use
        finish_use(c, world, act)

    elif activity_type in ("drink_alcohol", "have_drink"):
        from systems.body import on_consume_complete
        target_id = act.get("target_id")
        item = _take_item_anywhere(c, world, target_id) if target_id else None
        if item:
            on_consume_complete(c, world, item)
        else:
            on_drink_complete(c, hydration_value=35)

    # =====================================
    # MEAL
    # =====================================
    elif activity_type == "heat_meal":
        from systems import ready_meals
        from systems.activity_trace import note
        household = world["households"].get(c.get("household_id"))
        warmed = ready_meals.warm_one(household, world.get("tick", 0)) if household else None
        if warmed:
            note(act, world, "heated", food=warmed["name"])
            from brain.intentions import add_intention
            add_intention(c, {"type": "eat_food", "category": "survival", "priority": 55, "reason": "it is hot"})

    elif activity_type == "eat_meal":

        household = world[
            "households"
        ].get(
            c.get("household_id")
        )

        if household:

            from systems.eating import served_plate, meal_reaction
            plate = served_plate(c, world)
            if plate:
                from systems.body import on_consume_complete
                on_consume_complete(c, world, plate)
                c["last_meal"] = {"name": plate.get("name"), "reaction": meal_reaction(plate, c), "taste": plate.get("taste"),
                                  "health": plate.get("health"), "tick": world.get("tick", 0)}
                from systems.activity_trace import note
                note(act, world, "ate", food=plate.get("dish_name"), reaction=c["last_meal"]["reaction"])
                return_meal = True
            else:
                return_meal = False

            meal = None if return_meal else find_household_resource(
                household,
                resource_type="MEAL"
            )

            if meal:
                from systems.body import on_consume_complete
                on_consume_complete(c, world, meal)
                meal["servings"] -= 1
                if meal["servings"] <= 0:
                    remove_household_resource(household, meal, 1)
                elif meal["servings"] > 0:
                    from systems.resource_runtime import convert_meal_to_leftovers
                    convert_meal_to_leftovers(meal)

    # =====================================
    # COOK
    # =====================================
    elif activity_type == "cook_recipe":

        from systems import cookware
        from systems.activity_trace import note
        from systems.incidental_speech import fire_incidental

        household = world["households"].get(c.get("household_id"))

        if household:
            from brain.intentions import remove_intention
            remove_intention(c, "cook_dinner")
            vessel = cookware.start_dinner(c, world, household)
            if vessel:
                # cooking is a real, trained skill (systems/abilities.py "cooking"): every dinner is an attempt
                from systems.skill_checks import resolve_skill_check
                from systems.abilities import record_attempt
                result = resolve_skill_check("cook_recipe", c, world)
                if result and not result.get("blocked"):
                    record_attempt(c, "cooking", world, result["success"], margin=result["actor_margin"])
                minutes = round((vessel["done_tick"] - vessel["started_tick"]) / 60)
                note(act, world, "put it on", recipe=vessel["dish"]["name"], people=vessel["people"], cookware=vessel["kind"], minutes=minutes)
                fire_incidental(c, "inform", f"{vessel['dish']['name']} for {vessel['people']} -- it needs about {minutes} minutes.", world)
            else:
                note(act, world, "nothing to cook", reason="not enough of the right ingredients")

    # =====================================
    # LAUNDRY — hand off to the household-scoped process engine
    # =====================================
    elif activity_type == "do_laundry_fill":

        from systems.task_process import start_process, resolve_stages

        household = world["households"].get(c.get("household_id"))

        if household:
            chore = (world.get("definitions") or {}).get("chore_templates", {}).get("laundry_load")
            if chore:
                stages = resolve_stages(world, chore["stages"])
                # If this fill was the result of an accepted chore
                # proposal (systems/proposals.py), the resolved
                # participant list is waiting in this single-slot
                # hand-off cache — consume it here. Falls back to solo
                # (just this character) for the ordinary un-proposed path,
                # unchanged from before.
                pending = household.pop("_pending_chore", None)
                if pending and pending.get("chore_id") == "laundry_load":
                    participants = pending.get("participants") or [c["id"]]
                else:
                    participants = [c["id"]]
                start_process(household, world, "laundry", "laundry_load", stages,
                               prop_id=act.get("target_id"), participants=participants)

    # =====================================
    # DISHES — manual (sink) and machine (dishwasher) variants, same
    # hand-off shape as laundry above. Manual's per-item wash/rinse/dry/
    # put-away group is repeated once per real dirty dish (see
    # systems/chores.py::dish_count_for_wash()) rather than being a fixed
    # stage count.
    # =====================================
    elif activity_type in ("wash_dishes", "load_dishwasher"):

        from systems.task_process import start_process, resolve_stages
        from systems.chores import dish_count_for_wash, kitchen_zone_key

        household = world["households"].get(c.get("household_id"))

        if household:
            manual = activity_type == "wash_dishes"
            template_id = "wash_dishes_manual" if manual else "wash_dishes_machine"
            chore = (world.get("definitions") or {}).get("chore_templates", {}).get(template_id)
            if chore:
                stage_defs = list(chore.get("stages", []))
                if manual:
                    n = dish_count_for_wash(household)
                    stage_defs = stage_defs + list(chore.get("per_item_stages", [])) * n
                stages = resolve_stages(world, stage_defs)
                pending = household.pop("_pending_chore", None)
                if pending and pending.get("chore_id") == template_id:
                    participants = pending.get("participants") or [c["id"]]
                else:
                    participants = [c["id"]]
                start_process(household, world, "dishes_manual" if manual else "dishes_machine",
                               template_id, stages, prop_id=act.get("target_id"),
                               participants=participants,
                               zone_key=kitchen_zone_key(world, household))

    # =====================================
    # ZONE CLEANING — floors / surfaces. Not prop-anchored (see
    # action_router.py's _route_clean_floors/_route_dust_and_wipe --
    # these are scaffolded actions, not ACTIVITIES-dict entries, since
    # "clean wherever you currently are" has no single prop to walk to).
    # =====================================
    elif activity_type in ("clean_floors", "dust_and_wipe"):

        from systems.task_process import start_process, resolve_stages
        from systems.chores import zone_to_clean, surface_count_in_zone

        household = world["households"].get(c.get("household_id"))
        zone_key = zone_to_clean(world, c, c.pop("_chore_zone", None))

        if household and zone_key:
            chore = (world.get("definitions") or {}).get("chore_templates", {}).get(activity_type)
            if chore:
                stage_defs = list(chore.get("stages", []))
                if activity_type == "dust_and_wipe":
                    n = surface_count_in_zone(world, zone_key)
                    stage_defs = stage_defs + list(chore.get("per_item_stages", [])) * max(1, n)
                stages = resolve_stages(world, stage_defs)
                pending = household.pop("_pending_chore", None)
                if pending and pending.get("chore_id") == activity_type:
                    participants = pending.get("participants") or [c["id"]]
                else:
                    participants = [c["id"]]
                process_type = "floors" if activity_type == "clean_floors" else "dusting"
                start_process(household, world, process_type, activity_type, stages,
                               participants=participants, zone_key=zone_key)

                if activity_type == "clean_floors":
                    # Scrubbing used up a bucketful -- see systems/
                    # chores.py::clean_floors_ready(), which already
                    # confirmed a filled bucket was on hand before this
                    # activity was ever allowed to start.
                    from systems.chores import find_bucket
                    from systems.containers import use_water, water_uses_remaining, fill_with_water
                    bucket, _source = find_bucket(c, world)
                    if bucket:
                        if water_uses_remaining(bucket) <= 0:
                            fill_with_water(bucket)       # filled at the tap first
                        use_water(bucket)

    # =====================================
    # PLANT CARE — watering (needs a filled watering can, filled at a
    # Tap-tagged prop — systems/containers.py's water capacity helpers),
    # weeding, and harvesting. weed_plants/harvest_plants are no_target
    # exactly like clean_floors/dust_and_wipe above — household-wide, not
    # a single prop to walk to. water_plants is the one with a real
    # anchor hand-off (interaction "use_tap"), mirroring wash_dishes's
    # fill-then-background-progress shape.
    # =====================================
    elif activity_type == "water_plants":

        from systems.task_process import start_process, resolve_stages
        from systems.chores import find_watering_can, plants_needing_water, WATERING_CAN_CAPACITY
        from systems.containers import fill_with_water

        household = world["households"].get(c.get("household_id"))
        if household:
            can, _source = find_watering_can(c, world)
            if can:
                fill_with_water(can, WATERING_CAN_CAPACITY)
                targets = plants_needing_water(world, household["id"], cap=can.get("uses", WATERING_CAN_CAPACITY))
                if targets:
                    can["uses"] = max(0, can.get("uses", 0) - len(targets))
                    chore = (world.get("definitions") or {}).get("chore_templates", {}).get("water_plants")
                    if chore:
                        stage_defs = list(chore.get("stages", [])) + list(chore.get("per_item_stages", [])) * len(targets)
                        stages = resolve_stages(world, stage_defs)
                        pending = household.pop("_pending_chore", None)
                        if pending and pending.get("chore_id") == "water_plants":
                            participants = pending.get("participants") or [c["id"]]
                        else:
                            participants = [c["id"]]
                        start_process(household, world, "watering", "water_plants", stages,
                                       participants=participants,
                                       target_prop_ids=[p["id"] for p in targets])

    elif activity_type == "weed_plants":

        from systems.task_process import start_process, resolve_stages
        from systems.chores import plants_needing_weeding

        household = world["households"].get(c.get("household_id"))
        if household:
            targets = plants_needing_weeding(world, household["id"])
            if targets:
                chore = (world.get("definitions") or {}).get("chore_templates", {}).get("weed_plants")
                if chore:
                    stage_defs = list(chore.get("per_item_stages", [])) * len(targets)
                    stages = resolve_stages(world, stage_defs)
                    pending = household.pop("_pending_chore", None)
                    if pending and pending.get("chore_id") == "weed_plants":
                        participants = pending.get("participants") or [c["id"]]
                    else:
                        participants = [c["id"]]
                    start_process(household, world, "weeding", "weed_plants", stages,
                                   participants=participants,
                                   target_prop_ids=[p["id"] for p in targets])

    elif activity_type == "harvest_plants":

        from systems.task_process import start_process, resolve_stages
        from systems.chores import plants_ready_to_harvest

        household = world["households"].get(c.get("household_id"))
        if household:
            targets = plants_ready_to_harvest(world, household["id"])
            if targets:
                chore = (world.get("definitions") or {}).get("chore_templates", {}).get("harvest_plants")
                if chore:
                    stage_defs = list(chore.get("per_item_stages", [])) * len(targets)
                    stages = resolve_stages(world, stage_defs)
                    pending = household.pop("_pending_chore", None)
                    if pending and pending.get("chore_id") == "harvest_plants":
                        participants = pending.get("participants") or [c["id"]]
                    else:
                        participants = [c["id"]]
                    start_process(household, world, "harvesting", "harvest_plants", stages,
                                   participants=participants,
                                   target_prop_ids=[p["id"] for p in targets])

    # =====================================
    # REDECORATE — self-directed, no background process (unlike the
    # chores above, there's nothing left to progress once the character
    # is done -- see systems/refurnishing.py::perform_redecoration()).
    # =====================================
    elif activity_type == "redecorate_room":

        from systems.refurnishing import perform_redecoration
        perform_redecoration(c, world)

    # =====================================
    # INDIVIDUAL WAIT — microwave
    # =====================================
    elif activity_type == "start_microwave":

        wait_minutes = act.get("state", {}).get("wait_minutes", 3)
        c["character_wait"] = {
            "type":               "microwave",
            "prop_id":            act.get("target_id"),
            "ready_at_tick":      world.get("tick", 0) + wait_minutes * 60,
            "resume_interaction": "take_out_of_microwave",
            "ready":              False,
        }
        # Ready when the time is up: a timer due then (sim_loop.py::_on_wait_ready), not a poll every few seconds.
        from core import scheduler
        scheduler.schedule_in(world, f"wait:{c['id']}", "ready", wait_minutes * 60)
        # c["activity"] clears normally via finish_activity() right after
        # this branch returns — the character is genuinely free from here,
        # unlike household chores/recipes where a background process
        # object keeps ticking; here it's just this one timer.

    elif activity_type == "take_out_of_microwave":

        wait = c.get("character_wait")
        if wait and wait.get("type") == "microwave":
            from systems.household_storage import create_household_resource
            household = world["households"].get(c.get("household_id"))
            if household:
                create_household_resource(household, "MEAL", quantity=1, servings=1,
                                           nutrition=0.5, quality=0.5, container="held")
        c["character_wait"] = None

    # =====================================
    # SNACK
    # =====================================

    elif activity_type == "eat_snack":
        from systems.body import on_consume_complete
        from systems.eating import stock_item
        item = _find_and_consume_food(c, world, category="food") or stock_item(c, world)
        if item:
            on_consume_complete(c, world, item)
        else:
            on_eat_complete(c, nutrition=0.05)

    # =====================================
    # EXERCISE — jog/sit_ups/chin_ups/lift_weights (action_router.py) all
    # land here. hobby_id maps into the pre-existing but previously-
    # unreachable systems/exercise.py pipeline via satisfy_lt_need();
    # jog/lift_weights reuse the existing running/weightlifting registry
    # entries, sit_ups/chin_ups are new balanced-type entries.
    # =====================================

    elif activity_type in ("jog", "sit_ups", "chin_ups", "lift_weights"):
        hobby_id = {
            "jog":          "running",
            "sit_ups":      "sit_ups",
            "chin_ups":     "chin_ups",
            "lift_weights": "weightlifting",
        }[activity_type]
        has_companion = any(
            other.get("building_id") == c.get("building_id") and other["id"] != c["id"]
            for other in world.get("characters", {}).values()
        )
        from systems.lt_needs import satisfy_lt_need
        satisfy_lt_need(c, "exercise", world, hobby_id=hobby_id, has_companion=has_companion, via=activity_type)

    # =====================================
    # MUSIC — listen_to_music/play_instrument/dance (action_router.py).
    # See systems/lt_needs.py's "creative" need -- unlike "exercise" this
    # need has no dedicated subsystem to route into, so satisfy_lt_need()
    # alone (frustration/stress) is the whole payoff.
    # =====================================

    elif activity_type in ("listen_to_music", "play_instrument", "dance"):
        from systems.lt_needs import satisfy_lt_need
        satisfy_lt_need(c, "creative", world, via=activity_type)

    # =====================================
    # CHILDISH INTENTIONS — mimic_adult/play_alone/homework/jump_on_bed
    # (action_router.py, all gated to age_group=="child" in
    # context_builder.py). mimic_adult/play_alone/jump_on_bed satisfy the
    # "play" need; homework satisfies "learning" -- it's schoolwork, not
    # leisure, so it doesn't belong under "play".
    # =====================================

    elif activity_type in ("mimic_adult", "play_alone", "jump_on_bed"):
        from systems.lt_needs import satisfy_lt_need
        satisfy_lt_need(c, "play", world, via=activity_type)
        if activity_type == "mimic_adult":
            target_id = act.get("target_id")
            adult = world.get("characters", {}).get(target_id)
            mimicked = (act.get("state") or {}).get("mimicked_activity")
            if adult:
                from brain.relationships import ensure_relationship
                rel = ensure_relationship(c, adult["id"])
                rel["familiarity"] = min(100, rel.get("familiarity", 0) + 1)
                from systems.incidental_speech import fire_incidental
                flavor = f"like {adult.get('name', 'them')}" if not mimicked else \
                    f"pretending to {mimicked.replace('_', ' ')}, just like {adult.get('name', 'them')}"
                fire_incidental(c, "inform", f"Copies {flavor}.", world)

    elif activity_type == "homework":
        from systems.lt_needs import satisfy_lt_need
        satisfy_lt_need(c, "learning", world)

    # =====================================
    # PHONE — the phone actions (action_router.py) set the phone's
    # location to "held" for the duration; put it back in the pocket
    # once the activity finishes. retrieve_phone re-acquires a phone
    # that was set down/forgotten (systems/phone.py) and clears the
    # location memory -- pick_up_item already sets location="pocket".
    # =====================================

    elif activity_type in ("phone_call", "phone_answer", "phone_send_text",
                            "phone_check", "phone_read_text"):
        from systems.personal_items import get_phone
        phone = get_phone(c)
        if phone:
            phone["location"] = "pocket"

    elif activity_type == "retrieve_phone":
        from systems.phone import ensure_phone_state
        from systems.personal_items import pick_up_item
        state = ensure_phone_state(c)
        loc = state.get("last_known_location")
        if loc and loc.get("prop_id"):
            pick_up_item(c, loc["prop_id"], world)
        state["last_known_location"] = None
        state["forgotten"] = False

    elif activity_type == "check_mail":

        household = world[
            "households"
        ].get(
            c.get("household_id")
        )

        if household:

            household.setdefault(
                "mailbox",
                {}
            )

            household[
                "mailbox"
            ][
                "has_mail"
               ] = False

            sort_household_mail(household, world)

    # =====================================
    # ADULT CONTENT — porn habit + sexism drift
    # =====================================
    if activity_type in ("watch_porn", "masturbate", "masturbate_to_porn", "masturbate_to_porn_tv"):
        try:
            from systems.harassment import on_porn_session
            on_porn_session(c, world)
        except Exception:
            pass

        # Discoverable history if a shared household computer was used
        # for this -- see action_router.py::_route_check_computer_history.
        # No granular per-session device tracking exists yet (watch_porn's
        # compatible_devices are computer/tv/phone, not distinguished at
        # completion time), so this logs whenever the character has
        # computer access at all -- real, if slightly opportunistic.
        if activity_type in ("watch_porn", "masturbate_to_porn"):
            try:
                from systems.personal_items import get_computer
                computer = get_computer(c, world)
                if computer:
                    history = computer.setdefault("states", {}).setdefault("history", [])
                    history.append({
                        "tick":   world.get("tick", 0),
                        "viewer": c["id"],
                        "label":  "adult content",
                    })
                    del history[:-20]
            except Exception:
                pass

    # =====================================
    # SPORTS BROADCAST — a watch_tv session carrying a watching_game tag
    # (see systems/sports.py::kickoff_scheduled_games) resolves its
    # outcome/mood/reaction the same way an off-grid game attendee does.
    # =====================================
    if activity_type == "watch_tv" and act.get("watching_game"):
        try:
            from systems.sports import resolve_watch_party
            resolve_watch_party(c, world, act["watching_game"])
        except Exception:
            pass

    # =====================================
    # EAT (LLM-driven "eat" action, action_router.py::_route_eat) — the one
    # real item-targeted consumption path an LLM can pick directly
    # (target: any item; covers food, drinks, and drug items alike). The
    # "eat_meal"/"eat_snack"/"drink" branches above are the separate body-
    # need-strategy dispatch (start_activity/ACTIVITIES), whose target_id
    # is always a PROP (fridge/counter/sink), never a consumable item --
    # on_consume_complete already routes alcohol_units/drug_id/
    # addiction_type generically, so this one branch covers every item
    # category.
    # =====================================
    elif activity_type == "eat":
        # the meal chosen when it started (systems/eating.py); an old-style activity names the item as its target
        target_id = (act.get("state") or {}).get("food_id") or act.get("target_id")
        item = _take_item_anywhere(c, world, target_id) if target_id else None
        from systems.activity_trace import note
        if item:
            from systems.body import on_consume_complete
            on_consume_complete(c, world, item)
            from systems.eating import meal_reaction
            reaction = meal_reaction(item, c)
            if reaction:
                c["last_meal"] = {"name": item.get("name"), "reaction": reaction, "taste": item.get("taste"), "health": item.get("health"), "tick": world.get("tick", 0)}
            note(act, world, "ate", food=(item.get("name") or item.get("template_id") or "food").replace("_", " "), reaction=reaction)
        else:
            note(act, world, "nothing to eat", reason="the food was gone by the time they sat down")

    elif activity_type == "convenience_store_checkout":
        from systems.convenience_store import resolve_checkout
        resolve_checkout(c, world, act)

    elif activity_type == "use_atm":
        from systems.convenience_store import resolve_atm_use
        resolve_atm_use(c, world, act)

    elif activity_type == "get_dressed":
        from systems.dressing import resolve_get_dressed
        resolve_get_dressed(c, world, act)

    # =====================================
    # TRASH — generic "interact" activities have no completion-side
    # dispatch anywhere in this codebase (every anchor interaction not
    # listed above -- browse, grab_towel, use_tap, ... -- only ever gets
    # the universal waste/habit/queue bookkeping above and otherwise does
    # nothing on finish). dispose_trash (trash_can's real, existing
    # anchor) was the same: a character could already walk up and "use"
    # it, but nothing ever actually moved TRASH_* resources out of
    # general household storage into the bin. take_out_trash is a new
    # second anchor (added to trash_can's definition alongside
    # dispose_trash) for emptying a full bin -- see systems/waste.py and
    # systems/household_monitoring.py::monitor_trash for the fullness
    # check that nudges a responsible member toward it.
    # =====================================
    elif (activity_type in ("throw_away_trash", "take_out_trash")
          or (activity_type == "interact" and act.get("interaction") in ("dispose_trash", "take_out_trash"))):
        household = world["households"].get(c.get("household_id"))
        if household:
            from systems.waste import move_waste_to_bin
            move_waste_to_bin(household)
            emptying = activity_type == "take_out_trash" or act.get("interaction") == "take_out_trash"
            if emptying:
                garbage = household.setdefault("garbage_bin", {})
                garbage["contents"] = []
                garbage["fullness"] = 0.0

    # =====================================
    # RECORD HABIT
    # Every completed activity reinforces a time-of-day habit so future
    # intention sorting will slightly prefer it at the same hour.
    # =====================================
    from systems.habits import record_habit
    record_habit(c, activity_type, world)

    from core.event_bus import emit
    emit("activity_completed", {
        "character_id": c["id"], "activity_type": activity_type, "interaction": act.get("interaction"),
        "target_id": act.get("target_id"), "anchor_name": act.get("anchor_name"),
        "x": c.get("x"), "y": c.get("y"), "building_id": c.get("building_id"),
    })


# =========================================================
# FINISH ACTIVITY
# =========================================================

def finish_activity(c, world):
    """Clear a completed activity so the character is free to decide again.

    complete_activity() already ran the completion side-effects (habit
    recording, body-need resolution, queue advancement) one phase earlier
    (from the "using" -> "finishing" transition); this just releases the
    activity slot once the finishing animation's single tick has played.
    """
    activity_type = (c.get("activity") or {}).get("type")
    activity_target_id = (c.get("activity") or {}).get("target_id")

    # Reading a physical newspaper naturally ending (as opposed to being
    # interrupted by a debate -- see systems/reading_process.py's own
    # put-away call on that path) still needs the paper put down.
    process = c.get("active_process")
    if process and process.get("type") == "reading_news":
        from systems.reading_process import put_away_reading_item
        put_away_reading_item(c, world)
        c["active_process"] = None

    from systems.activity_trace import close
    close(c, world, "completed")
    c["activity"] = None
    c["current_intention"] = None
    c["animation_state"] = "idle"
    if c.get("posture") == "sitting_seat" and not c.get("seat_prop_id"):
        from systems.posture import set_posture
        set_posture(c, world, "standing")      # got up from the park bench / chair when it was over

    # Wake the character now that it's actually free to decide again — see
    # brain/cognition_scheduler.py. activity_phase_changed (fired one tick
    # earlier, at the using->finishing transition) already woke it for a
    # brief-mode think(), but that think() would have hit the still-truthy
    # c["activity"] gate in agent_loop.py and bounced straight to
    # execute_activity(); this is the actual free-to-act moment.
    from core.event_bus import emit
    from brain.cognition_scheduler import wake_character
    emit("activity_finished", {"character_id": c["id"], "activity_type": activity_type,
                               "target_id": activity_target_id})
    wake_character(c, world, "activity_finished")
