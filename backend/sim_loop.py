"""
sim_loop.py — main simulation tick

Systems are bucketed by how often they need to run:

  EVERY TICK    — body needs, activities, movement, reactions, item knowledge
  FAST  (÷5)   — perception, attention
  MEDIUM(÷10-20)— memory, market, cooking, relationships
  SLOW  (÷30-60)— traffic, postal, appliance degradation, news
                  jail release check (process_jail, because it needs a tick poll)
  VERY SLOW(÷300)— elections, factions, hierarchy
  WEEKLY        — schedule generation

EVENT-DRIVEN (no longer polled — fire only when something actually happened):
  health events         ← health_threshold_crossed  (emitted by body.py)
  incident pipeline     ← incident_created → call_created → resolved → arrested
  job changes           ← character_fired, interview_scheduled
  evictions             ← bills_overdue  (emitted by _check_households below)
  migration             ← household_wants_to_move (emitted by check_migration_desires)

See core/event_handlers.py for all subscriptions.
"""

from datetime import datetime
import os
import sys
import random
import time

import core.event_handlers  # noqa: F401 — registers all subscriptions on import
from core import tick_profile as _prof

from core.tick_schedule import every, CADENCE, TICK_RATE_SECONDS
from core.event_bus     import flush as flush_events

# Kill switch for the event bus flush — in case a newly-live handler misbehaves.
EVENT_BUS_ENABLED = os.getenv("EVENT_BUS_ENABLED", "1") != "0"

# -- Per-tick (always) -------------------------------------------
from brain.agent_loop   import update_agent
from brain.intentions   import set_current_tick
from systems.reactions  import process_reaction_queue
import systems.step_timeouts  # noqa: F401 -- registers the "stuck" timeout handler before any timer fires
import systems.path_debug     # noqa: F401 -- registers the "pathalarm" handler (the end of a lost episode)
from systems.schema_defaults import ensure_character_defaults
import brain.agent_wake       # noqa: F401 -- events wake the characters they are about
import systems.transit        # noqa: F401 -- registers the bus loop and its 15-minute slots
import systems.movement_log   # noqa: F401 -- registers the 15-second movement sampling job
import systems.feelings       # noqa: F401 -- registers the daily standing snapshot
import systems.conversation_archive  # noqa: F401 -- registers the conversation-tagging job
import systems.ai_blackout   # noqa: F401 -- the AI not answering: confusion, and the episode's timer
import social.tick           # noqa: F401 -- social discourse: handlers, the old-data conversion, upkeep
import systems.rifts          # noqa: F401 -- registers the rift timers and the hourly standing scan
import brain.intention_history  # noqa: F401 -- finished intentions, for the inspector
import systems.conditional_demands  # noqa: F401 -- ultimatums
import systems.fandom    # noqa: F401 -- what's on TV / the stereo, tastes, idols, inspirations
import systems.video_games  # noqa: F401 -- consoles, games, playing together
import systems.trends   # noqa: F401 -- what society is talking about
import systems.outfits   # noqa: F401 -- dressing for the occasion, style, compliments and teasing
import systems.wardrobe  # noqa: F401 -- clothes: dressed awake, pyjamas asleep, laundry (every 10 sim-minutes + activity events)
import systems.screen_activity  # noqa: F401 -- what's on their phone / computer, and what came of it
import systems.personal_space  # noqa: F401 -- nobody stands on top of anybody (every 2 sim-seconds)
import systems.conversation_motivation  # noqa: F401 -- why characters want to talk to whom (every 10 sim-minutes)
import systems.conversation_threads  # noqa: F401 -- registers the thread fading job
import systems.memory_rollup  # noqa: F401 -- registers the long-term memory roll-up
import systems.idle_filler  # noqa: F401 -- registers the idle filler sweep
import systems.venues  # noqa: F401 -- registers the town places' sweep and the daily lot leases
import systems.trades  # noqa: F401 -- registers the trade appointments' sweep
import systems.work_attendance  # noqa: F401 -- calling in sick, the boss's ultimatum, performance reviews
import systems.coping  # noqa: F401 -- distress -> smoking, drinking, using
import systems.addictions  # noqa: F401 -- the one addictions list; gambling counted as it finishes
import systems.house_search  # noqa: F401 -- looking for someone at home: room to room, calling their name
import systems.litter  # noqa: F401 -- mess you can see: wrappers, cans, plates left lying, and who picks them up
import systems.woken  # noqa: F401 -- woken with a request: do it (or say why not), then back to bed
import systems.waking  # noqa: F401 -- waking someone, only when it can't wait
import systems.reach_out  # noqa: F401 -- wanting to talk to someone who isn't here: call or text them
import systems.relationship_strain  # noqa: F401 -- unmet intimacy -> rows with the partner, affairs
import systems.emergency_calls  # noqa: F401 -- 911 calls written out and kept as conversations
import systems.item_fetch  # noqa: F401 -- what an activity needs is fetched first; afterwards put back or left out
import systems.missing_items  # noqa: F401 -- something gone: search, ask around, report it
import systems.investigations  # noqa: F401 -- the police look into a theft; insurance claim if no result
import systems.insurance_market  # noqa: F401 -- insurers' sales calls
import systems.spying  # noqa: F401 -- spying / eavesdropping on someone (protocols, phone codes)
import systems.unguarded  # noqa: F401 -- things left lying around: theft, phone snooping
import systems.stance  # noqa: F401 -- sitting / leaning as posture: conversations, idling, age and tiredness
import systems.tv_news  # noqa: F401 -- a watched TV reads out the latest news
import systems.attention  # noqa: F401 -- activity focus/senses, activity sounds, room noise
import systems.projects  # noqa: F401 -- projects: meetings, votes, deadlines, involvement
import systems.stis  # noqa: F401 -- sexually transmitted infections: carried, passed on, found out
import systems.condoms  # noqa: F401 -- condoms as things: bought, kept, used up, found
import systems.romances  # noqa: F401 -- romantic relationships: the couple's record, story, occasions
import systems.household_budget  # noqa: F401 -- the monthly savings transfer, allowances
import systems.formal_suggestions  # noqa: F401 -- household meetings and votes
import systems.life_plans  # noqa: F401 -- long-term plans: funding, carrying out, ideas
import systems.self_pity  # noqa: F401 -- feeling sorry for themselves: what adds to it, what it does, getting help
import systems.states  # noqa: F401 -- sad, depressed, cheerful...: what adds up to it, and the traits it lends for a while
import systems.household_manager  # noqa: F401 -- the house on record is the one they live in
import systems.hobby_time  # noqa: F401 -- hobbies meet the weekly needs: someone free goes and does theirs
import systems.leisure  # noqa: F401 -- lessons, groups and teams; anyone not yet planned this week (hourly)
import systems.privacy  # noqa: F401 -- bathroom / bedroom doors locked from inside for private things (every 2 sim-seconds)
import systems.talk_scripts  # noqa: F401 -- whole conversations written at once, said line by line (every 2 sim-seconds)
import systems.agreements  # noqa: F401 -- agreed terms become tasks / reminders; kept or broken (every 10 sim-minutes)
import systems.relationship_recovery  # noqa: F401 -- feelings heal with sim time (hourly)
import systems.walkout  # noqa: F401 -- walked off mid-conversation: say why / follow up (every sim-minute)
import systems.social_script  # noqa: F401 -- society's script: milestones, shame, hopelessness (hourly + speech_spoken)
import systems.rejection  # noqa: F401 -- being turned down: remembered, looked back on, followed up (cpl.initiator_notified)
import brain.actionplans.runner     # noqa: F401 -- ActionPlans: step-end events and wait timers (brain/actionplans)
import systems.guests         # noqa: F401 -- registers the "guest" timeout handler (visits, being asked to leave)
from systems.item_knowledge import update_item_knowledge

# -- Fast (÷5) ---------------------------------------------------
from brain.perception   import perceive
from brain.attention    import update_attention
from systems.excuses    import check_visible_lies_for_observer, check_witnessed_hostility_for_observer

# -- Medium (÷10-20) ---------------------------------------------
from brain.memory       import decay_memories
from brain.opinions     import polarize_opinions, compute_political_lean
from brain.relationships import first_impression, update_relationship_state, ensure_relationship
from systems.contact_designation import accumulate_hours, evaluate_weekly_designations
from systems.peer_influence import resolve_cognitive_adoption
from systems.trait_budget import recompute_budget_on_birthday
from systems.reading_process import update_reading_process
from systems.task_process import update_household_processes
from systems.market     import update_market, produce, consume_households
from systems.stock_market  import update_stocks, init_stocks
from systems.investments   import update_investment_behavior
from systems.deliveries import update_deliveries
from systems.service_worker_runtime import update_service_workers
from systems.household_monitoring   import update_household_monitoring
from systems.caretaker_negotiation  import tick_caretaker_negotiation
from systems.childcare_arrangement  import tick_babysitting_requests

# -- Slow (÷30-60) — still periodic ─────────────────────────────
from systems.traffic    import update_ambient_traffic
from systems.media      import generate_news
from brain.conversations import cleanup_conversations
from systems.emergency  import trigger_incident, resolve, tick_fire_incidents, auto_report_incidents   # resolve polls arrival ticks
from systems.health     import apply_severity_consequences
from systems.law        import process_trials, maybe_arrest_from_incidents, process_prison_reporting
from systems.jobs       import generate_job_listings, tick_job_market, maybe_fire, advance_job_application, init_company_slots
from systems.driver_license import advance_driver_license, maybe_practice_with_companion
from systems.postal_service     import update_postal_service
from systems.newspaper_delivery import update_newspaper_delivery
from systems.business_support   import process_business_inboxes
from systems.service_vehicles   import update_service_vehicles
from systems.rideshare          import update_rideshare_vehicles
from systems.appliance_degradation import update_appliance_degradation
from systems.messaging  import deliver_messages
from systems.migration  import check_migration_desires
from systems.eviction   import check_household_for_eviction
from systems.services   import update_services
from systems.economy    import apply_expenses
from systems.government_debt import assess_monthly_tax, apply_debt_consequences
from systems.government_budget import tick_government_budget
from systems.credit     import tick_monthly_card_cycle
from systems.personal_items import recall_overdue_loans
from systems.social_media  import tick_post_engagement
from systems.convenience_store import update_convenience_store_staffing

# -- Conflict / social drama ──────────────────────────────────────────────
from systems.grievances        import update_grievances
from social.tick import process_social as process_conflicts
from systems.grapple         import process_grapples
from systems.social_contracts  import check_contract_violations
from systems.social_rules      import cleanup_expired_rule_exceptions
from systems.worries           import decay_worries
from systems.intimate_item_discovery import tick_discovery_checks
from systems.stories import decay_stories
from systems.workplace_reputation import decay_workplace_views
from systems.life_comparison import tick_life_comparison
from systems.sports_leagues import tick_sports_leagues
from systems.sports import schedule_game_day_events, kickoff_scheduled_games, apply_game_day_outcomes
from systems.sports_broadcast import update_game_broadcast
from systems.crime import (
    maybe_recruit_into_crime, tick_criminal_career_progression, tick_gang_wars,
    tick_pi_assignments, maybe_offer_corruption, tick_corruption_risk,
)
from systems.darknet import generate_darknet_listings
from systems.psychosis import tick_psychosis
from systems.body import decay_stress
from systems.diary import maybe_write_diary
from systems.sociopathy import (
    is_sociopath, maybe_introduce_false_identity,
    maybe_discover_persona_mismatch, maybe_plant_drama,
)
from systems.behavior_patterns import aggregate_daily_observations
from systems.contagion       import tick_contagion_location, age_food_items
from systems.child_care      import tick_child_needs
from systems.child_welfare   import tick_child_welfare
from systems.child_disclosure import tick_child_disclosure
from systems.bedroom_assignment import tick_bedroom_assignments
from systems.plants           import tick_plants
from systems.body_composition import tick_body_composition

# -- Very slow (÷300) ─────────────────────────────────────────────
from systems.crisis         import check_crises, process_crises
from systems.politics       import process_pending_effects, check_election, schedule_upcoming_legislation, resolve_legislation_votes
from systems.influence      import apply_public_figure_influence, apply_social_influence, resolve_value_influence
from systems.socioeconomics import tick_socioeconomics
from systems.reputation     import tick_reputation
from systems.secrets        import tick_secrets
from systems.hierarchy  import update_hierarchy
from systems.faction_ai import apply_faction_influence, process_rival_tensions
from systems.intimacy   import tick_intimacy
from systems.envy       import tick_envy
from systems.trauma     import tick_trauma
from systems.exercise        import tick_exercise
from systems.impulse         import tick_impulse, sync_anger_from_grievances, add_anger_pressure
from systems.domestic_control import check_victim_revenge
from systems.religious_repression import tick_religious_repression
from systems.pregnancy import tick_pregnancy
from systems.harassment import tick_harassment, tick_harassment_daily
from systems.baby     import tick_baby_hourly, tick_baby_daily, tick_baby_weekly
from systems.nudity_perception import tick_nudity_perception
from systems.crushes import tick_crushes
from systems.incidental_speech import tick_incidental_speech, clear_departure_flags
from systems.conditioning import tick_conditioning_weekly

# -- Weekly ───────────────────────────────────────────────────────
from systems.scheduling import generate_week_schedule, adjust_for_household
from systems.lt_needs   import update_lt_needs, reset_weekly_counts, distribute_lt_needs, generate_lt_need_intentions
from systems.social     import generate_social_intentions as generate_socialize_intention
from systems.social     import interrupt_socializing_with_unavailable_targets
from systems.phone      import update_phone_battery, maybe_set_phone_down, maybe_forget_phone
from systems.power      import charge_device
from systems.calendar_events import check_calendar_reminders
from systems.reminders import check_reminders
from systems.contract_clauses import tick_contract_clauses, tick_pending_payouts
from systems.insurance import tick_insurance_renewals
from systems.events     import maybe_generate_shared_event


# =========================================================
# CHARACTER UPDATES
# Each character's update_agent() runs on the tick thread, in turn. Nothing in it waits for
# a model any more: a decision is REQUESTED (brain/cognition_actor.py) and arrives later as a
# `decision_ready` event. The old design ran every character's whole update on a thread pool
# and abandoned (discarded) whatever hadn't finished within a 3-second budget -- every slow
# model call cost the world lock 3 seconds and lost the decision.
# =========================================================

# Kept only so older introspection (api/admin.py) keeps importing; always empty now.
_pending_agent_ids = set()
_pending_agent_since = {}
_agent_generation = {}
AGENT_WAIT_BUDGET_SECONDS = None
STALE_PENDING_SECONDS = 180.0


def _run_agent(c, world, t):
    """Run one character's agent tick. Called from a worker thread."""
    _prof.mark("agent:item_knowledge")
    update_item_knowledge(c, world)
    _prof.mark("agent:reaction_queue")
    process_reaction_queue(c, t)
    update_agent(c, world)
    # after the update (an activity that undresses them may just have started): exposed people join the "nudity" loop
    from systems.nudity_perception import note_exposure
    note_exposure(c, world)
    # ... and the battery regime they leave the update in (charging, on the phone) is what their devices run under
    from systems.power import sync_batteries
    sync_batteries(c, world)
    return c["id"]


# =========================================================
# CALENDAR
# =========================================================

def advance_calendar(world):
    # Server-side time-scale control (see api/admin.py). This used to just
    # mirror datetime.now() every tick -- there was no simulated-time
    # concept to speed up. Now sim_time is its own accumulator, seeded from
    # real time so 1x behaves identically to before. The speedup itself
    # comes from main.py's loop() firing ticks more often in real time as
    # time_scale increases, not from multiplying the increment here --
    # each tick still only adds one nominal TICK_RATE_SECONDS.
    if "sim_time" not in world:
        world["sim_time"] = time.time()
    else:
        world["sim_time"] += TICK_RATE_SECONDS
    now = datetime.fromtimestamp(world["sim_time"])
    world["calendar"] = {
        "year":         now.year,
        "month":        now.month,
        "day":          now.day,
        "hour":         now.hour,
        "minute":       now.minute,
        "second":       now.second,
        "minute_of_day": now.hour * 60 + now.minute,
        "weekday":      now.strftime("%A"),
        "timestamp":    world["sim_time"],
    }


def _is_monday_midnight(world):
    # cal["hour"] stays 0 for a full 3600 ticks (the entire first hour of
    # Monday, since one tick == one nominal game-second -- see
    # advance_calendar()) -- a bare weekday+hour check used to fire every
    # single one of those ticks, re-running weekly resets (schedule
    # regen, apply_expenses, ...) thousands of times per week instead of
    # once. Stamp the (year, month, day) it last fired on and only allow
    # one hit per calendar day, same guard shape as the monthly check
    # below. Stored as a string, not a tuple, so the Postgres JSON
    # round-trip (tuples -> lists) can't silently break the comparison.
    cal = world.get("calendar", {})
    if not (cal.get("weekday") == "Monday" and cal.get("hour") == 0):
        return False
    stamp = f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"
    if world.get("_last_weekly_stamp") == stamp:
        return False
    world["_last_weekly_stamp"] = stamp
    return True


def _is_month_start_midnight(world):
    # Same one-shot-per-period guard as _is_monday_midnight above, and for
    # the same reason: day==1/hour==0 alone stays true for 3600 ticks.
    cal = world.get("calendar", {})
    if not (cal.get("day") == 1 and cal.get("hour") == 0):
        return False
    stamp = f"{cal.get('year')}-{cal.get('month')}"
    if world.get("_last_monthly_stamp") == stamp:
        return False
    world["_last_monthly_stamp"] = stamp
    return True


def _is_hour_boundary(world):
    """Same one-shot-per-period stamp guard as _is_monday_midnight above,
    but for real hour boundaries -- cal["minute"] stays 0 for a full 60
    ticks (see advance_calendar()), so a bare minute==0 check would fire
    60 times an hour without this. Note this is real calendar-boundary
    detection, NOT the same thing as home_presence.py's
    HOME_PRESENCE_TICKS_PER_HOUR sampling (a tick-count divisor that
    happens to equal an hour but isn't boundary-aware) -- see that
    module's own docstring for the distinction; systems/
    household_summary.py's hourly rollup needs a real boundary, not a
    sample."""
    cal = world.get("calendar", {})
    if cal.get("minute") != 0:
        return False
    stamp = f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}-{cal.get('hour')}"
    if world.get("_last_hourly_stamp") == stamp:
        return False
    world["_last_hourly_stamp"] = stamp
    return True


def _is_new_calendar_day(world, tag):
    """Same one-shot-per-period guard as _is_monday_midnight/
    _is_month_start_midnight above, but for blocks that are meant to run
    once per real day at WHATEVER moment their every()-gated cadence next
    fires, not a specific hour. CADENCE["daily_finance"]/["value_influence"]
    are both 24 (24 TICKS -- ~24 real seconds -- not 24 hours, despite
    their own "daily"/"once/sim-day" naming) -- confirmed live the same
    bug shape already found and fixed in jobs.py::maybe_fire,
    body_composition.py::tick_body_composition, and
    contagion.py::age_food_items: several of the functions gated on
    these blocks (systems/influence.py::resolve_value_influence,
    systems/mental_health_effects.py::tick_depression_effects, ...)
    apply a real per-call step/accumulator with no gate of their own,
    assuming their caller only invokes them once a day. Rather than
    patching every downstream function individually, gate the whole
    block once here -- they were always meant to run together as one
    daily batch anyway (see the single `if every(...)` wrapping all of
    them in tick())."""
    cal = world.get("calendar", {})
    stamp = f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"
    key = f"_last_{tag}_day"
    if world.get(key) == stamp:
        return False
    world[key] = stamp
    return True


# =========================================================
# DIRTY TRACKING
# =========================================================

# Confirmed live bug, likely the single biggest contributor to this whole
# session's "nothing updates without a manual refresh" reports: this used
# to store each bucket as a real Python set(), which is NOT JSON-
# serializable -- fine as long as _mark_dirty() was only ever called (and
# _dirty popped via collect_dirty()) from WITHIN _run_tick_and_persist()'s
# own single load->tick->save span, entirely in memory. But every OTHER
# world_lock()-protected write (api/middleware_bridge.py's /execute --
# literally how EVERY middleware-driven character's decision is applied
# -- and every api/admin.py endpoint) does its own separate load_world()/
# save_world() round-trip through Postgres, which json.dumps()'s world
# wholesale -- a set anywhere in it would crash that save outright, so
# none of those call sites could ever safely call this at all. The result:
# a middleware character's every action, movement, and state change was
# invisible to every connected client's WebSocket feed -- not stale, not
# delayed, NEVER delivered -- until an unrelated dirty-marking event
# elsewhere happened to also touch them, or the client's camera moved
# enough to force a full resync from the DB. Lists are JSON-safe and work
# identically here: collect_dirty() only ever iterates these, never relies
# on set semantics, and a duplicate id costs one harmless redundant dict
# lookup.
_DIRTY_DEFAULT = {"chars": [], "props": [], "placed_items": [], "world_objects": []}


def _mark_dirty(world, char_ids=(), prop_ids=(), placed_item_ids=(), world_object_ids=()):
    dirty = world.setdefault("_dirty", dict(_DIRTY_DEFAULT))
    dirty["chars"].extend(char_ids)
    dirty["props"].extend(prop_ids)
    dirty["placed_items"].extend(placed_item_ids)
    dirty["world_objects"].extend(world_object_ids)


def collect_dirty(world) -> dict:
    dirty = world.pop("_dirty", dict(_DIRTY_DEFAULT))
    try:                                          # cupboards whose contents changed (systems/containers.py)
        from systems.containers import take_changed
        dirty = dict(dirty, props=list(dirty["props"]) + sorted(take_changed()))
    except Exception:                             # noqa: BLE001
        pass
    chars = {cid: world["characters"][cid] for cid in dirty["chars"] if cid in world["characters"]}
    props_raw = world.get("props", {})
    props_map = props_raw if isinstance(props_raw, dict) else {p["id"]: p for p in props_raw}
    props = {pid: props_map[pid] for pid in dirty["props"] if pid in props_map}
    placed_items_map = world.get("placed_items", {})
    # a dirty id that's gone (picked up, thrown away) goes out as None: the clients drop it (main.js applyDelta,
    # core/replication.py::_upsert) -- before, a removed item stayed drawn until the next full reload
    placed_items = {iid: placed_items_map.get(iid) for iid in dirty["placed_items"]}
    # world_objects has no stable id->entry map (it's a plain list, unlike
    # placed_items) -- objects are matched by their own "id" field, which
    # producers (e.g. service_worker_runtime.py) must stamp themselves.
    world_objects_by_id = {o["id"]: o for o in world.get("world_objects", []) if o.get("id")}
    world_objects = {oid: world_objects_by_id[oid] for oid in dirty["world_objects"] if oid in world_objects_by_id}
    return {"chars": chars, "props": props, "placed_items": placed_items, "world_objects": world_objects}


# =========================================================
# SPATIAL RELATIONSHIP FILTER
# =========================================================

_RELATIONSHIP_RADIUS = 8

# Simulated hours of co-presence credited each time this sweep fires for a
# nearby pair -- this cadence fires every CADENCE["relationships"] ticks,
# and 1 tick == TICK_RATE_SECONDS simulated seconds (advance_calendar()),
# so a pair that's nearby every single firing across a full week logs
# exactly 168 hours. Feeds systems/contact_designation.py's weekly
# promote/demote pass, not rel["state"] (that stays purely stat-driven).
_HOURS_PER_RELATIONSHIP_SWEEP = (CADENCE["relationships"] * TICK_RATE_SECONDS) / 3600.0


def _near_each_other(c, o, world=None):
    first_impression(c, o)
    update_relationship_state(c, o["id"])
    first_impression(o, c)
    update_relationship_state(o, c["id"])
    # hours toward the designation only when actually together: same building, and dealt with each other lately --
    # not through the wall between two houses (systems/relationship_balance.py::together)
    from systems.relationship_balance import together
    if world is not None and not together(c, o, world):
        return
    accumulate_hours(ensure_relationship(c, o["id"]), _HOURS_PER_RELATIONSHIP_SWEEP)
    accumulate_hours(ensure_relationship(o, c["id"]), _HOURS_PER_RELATIONSHIP_SWEEP)


def _update_nearby_relationships(characters, world):
    """Every pair of `characters` near each other (kept for tools and tests; the job asks core/positions.py)."""
    n = len(characters)
    for i in range(n):
        c = characters[i]
        for j in range(i + 1, n):
            o = characters[j]
            if (abs(c.get("x", 0) - o.get("x", 0)) +
                    abs(c.get("y", 0) - o.get("y", 0))) <= _RELATIONSHIP_RADIUS:
                _near_each_other(c, o)


# =========================================================
# MAIN TICK
# =========================================================

def tick(world):
    """One simulation tick (profiled per section -- see core/tick_profile.py)."""
    _prof.begin_tick()
    try:
        return _tick_impl(world)
    finally:
        _prof.end_tick()


def _announce_new_characters(world):
    """`character.added` for each character that was not there last tick (spawned, born, moved in, made in the editor).
    A set difference per tick -- a bridge until every place that creates a character says so itself.
    Returns the ids that are new to this process: everyone on the first look after a load, else the new arrivals."""
    ids = set(world.get("characters", {}))
    known = world.get("_known_char_ids")
    world["_known_char_ids"] = sorted(ids)
    from core.event_bus import emit
    if known is None:
        emit("world.loaded", {"tick": world.get("tick", 0)})     # first look after a load: everyone looks around once
        return sorted(ids)
    new = sorted(ids - set(known))
    for cid in new:
        emit("character.added", {"character_id": cid})
    return new


def ensure_schedule(c, world):
    """A character with no week schedule gets one now (generate_week_schedule + adjust_for_household)."""
    if c.get("is_workplace_npc") or "schedule" in c:
        return
    c["schedule"] = generate_week_schedule(c, world)
    adjust_for_household(c, world)


_ONCE_DONE = set()


def _once_per_process(world):
    """Made once, in the process that runs the tick (the core) -- not at load, where every worker loads its own copy
    and would make them there (live 2026-12-16: a worker stocked its copy, patched the household's "stocked" flag back,
    and the core's homes stayed empty). Each is a no-op when already done."""
    key = id(world)
    if key in _ONCE_DONE:
        return
    _ONCE_DONE.add(key)
    for label, fn in (("kinship", "systems.family:infer_missing_kinship"),
                      ("phone numbers", "systems.phone_numbers:seed_all"),
                      ("bedrooms", "systems.bedroom_assignment:tick_bedroom_assignments"),   # before stocking: toys
                      ("home stock", "systems.home_stock:stock_all"),
                      ("prop rooms", "systems.home_stock:stamp_prop_rooms"),
                      ("stale missing items", "systems.item_fetch:resolve_all_missing"),
                      ("relationship recalibration", "systems.relationship_balance:recalibrate"),
                      ("relationship limits", "systems.relationship_balance:stamp_limits"),
                      ("trim old history", "systems.char_size:slim_all"),
                      ("ended jobs", "systems.jobs:clear_ended_jobs"),
                      ("clothing sizes", "systems.clothing_size:stamp_all"),
                      ("wardrobes and safes", "systems.prop_locks:furnish_all"),
                      ("fandom", "systems.fandom:ensure_all"),
                      ("stereos", "systems.fandom:ensure_stereos"),
                      ("consoles", "systems.video_games:ensure_consoles")):
        try:
            mod, name = fn.split(":")
            import importlib
            getattr(importlib.import_module(mod), name)(world)
        except Exception as exc:                              # noqa: BLE001
            print(f"[sim_loop] {label}: {exc!r}")


def _tick_impl(world):
    _once_per_process(world)
    from systems import relationship_balance as _RB
    _RB.set_day(world)
    if _is_new_calendar_day(world, "relationship_fade"):
        try:
            _RB.stamp_limits(world)
            _RB.fade_daily(world)
            from systems.char_size import slim_all
            slim_all(world)
        except Exception as exc:                              # noqa: BLE001
            print(f"[sim_loop] relationship fade: {exc!r}")
    world["tick"] += 1
    t = world["tick"]
    _arrived = _announce_new_characters(world)
    set_current_tick(t)
    from systems.mind_review import enforce               # what the director ruled out, for one of them or for everyone
    enforce(world)
    _prof.mark("tick_head")
    from core import event_log as _event_log
    _event_log.set_tick(t)

    advance_calendar(world)
    # The clock announces hour/day/week/month boundaries (handled at flush, below) and the
    # scheduler runs whatever timers are due; neither polls anything.
    _prof.mark("clock_and_scheduler")
    from core import clock as _clock, scheduler as _scheduler
    _clock.advance(world)
    _scheduler.install(world)
    _scheduler.fire_due(world)
    _prof.mark("tick_head")
    # Workplace NPCs (systems/workplace_npc.py) are real characters (they
    # live in world["characters"], hold relationships, accrue workplace_
    # reputation/dependency) but deliberately have no body/needs/x/y at
    # all -- by design, per their own docstring, "never physically
    # rendered or walked". Every one of the ~30 population-wide sweeps
    # below (schedules, life comparison, socioeconomics, ...) assumes a
    # full character shape and crashes on one of these bare dicts, so
    # they're excluded at this single source point rather than needing a
    # guard added to every sweep individually. Systems that DO need to
    # reach them (workplace_reputation decay, career_ladder, contract
    # clauses) find them via world["companies"]/workplace_contact_ids,
    # never through this generic list.
    # (Step 5a: no list of every character is built here any more -- whatever needs one is per entity now.)

    # Confirmed live bug: schedule generation only ever runs for whoever is
    # already in world["characters"] at the one Monday-midnight tick per week
    # (see _is_monday_midnight's one-shot guard below) -- anyone added or
    # restored between two Mondays (a character brought back into the sim,
    # a new NPC, ...) got no schedule at all and stayed that way for up to a
    # full week: no work/sleep blocks, no schedule-derived expectation
    # windows, no "it's bedtime" wake regardless of how late it got.
    # Only whoever is new to this process (first look after a load, or just arrived) is looked at here; a schedule
    # cleared later (the admin "reset" route) is regenerated right where it is cleared.
    _chars = world.get("characters", {})
    for _cid in _arrived:
        if _cid in _chars:
            ensure_character_defaults(_chars[_cid], world=world)      # a newcomer gets its defaults at once
            ensure_schedule(_chars[_cid], world)

    # Weekly / hourly / daily / monthly work, popularity decay, post engagement and the
    # orphaned-prop sweep are no longer checked for here: the clock emits time.week/hour/day/
    # month and the scheduler fires the recurring jobs -- see systems/calendar_handlers.py.

    _prof.mark("section:fast_perception_attention")
    # -- Fast: perception + attention (÷5) ──────────────────


    _prof.mark("section:per_tick_movement")
    # -- Per-tick: movement (main thread, always, before any dispatch) ──
    # Confirmed live bug (player report: a character mid-walk to the
    # kitchen frozen in place for well over a minute, moving only in
    # occasional bursts): position interpolation (systems/movement.py,
    # pure CPU-bound math -- no LLM/network call involved at all) used to
    # only run from INSIDE brain/agent_loop.py's update_agent(), which
    # itself only runs when a character's turn comes up on the per-
    # character worker-thread pool below -- sharing the GIL with however
    # many OTHER characters are mid-LLM-call that same tick, and entirely
    # skipped for a tick where that character's own dispatch gets
    # abandoned past AGENT_WAIT_BUDGET_SECONDS (worse: once abandoned, a
    # character is excluded from being resubmitted AT ALL until their
    # original stuck thread finishes, up to STALE_PENDING_SECONDS later --
    # see agent_chars below). A character who was otherwise doing nothing
    # computationally expensive still had their walk stall for reasons
    # entirely unrelated to their own state. Applying it here instead --
    # unconditionally, for every is_moving character, before any per-
    # character dispatch even begins -- means movement can never be
    # delayed by another character's unrelated LLM latency or by the
    # dispatch/abandon bookkeeping below. agent_loop.py's update_agent()
    # no longer calls this itself (see its own matching comments) --
    # is_moving/position are already this tick's final values by the time
    # it runs.
    # Only the people who are walking are advanced: they are members of the movement loop (core/active_loops.py)
    # from the moment something sets them off (systems/movement.py::start_moving) until they stop.
    from systems.movement import ensure_movement_members
    from core import active_loops
    ensure_movement_members(world)
    active_loops.run_one(world, "movement")
    dirty_char_ids = set()

    _prof.mark("section:per_tick_conversation_floor")
    # -- Per-tick: conversation floor (who has the ball, notice/ignore timers) --
    try:
        # only the live spoken conversations (core/active_loops.py); nothing at all when nobody is talking
        from systems.conversation_floor import ensure_floor_members
        ensure_floor_members(world)
        active_loops.run_one(world, "floor")
    except Exception as exc:
        print(f"[sim_loop] conversation floor error: {exc}")

    _prof.mark("section:per_tick_agent_brain")
    # -- Per-tick: character updates (sequential; decisions are requested, not awaited) --
    # Service worker NPCs are driven by update_services, not LLM -- skip them.
    from brain import agent_wake as _aw
    agent_chars = [] if _aw.MODE == "on" else [      # gating on: the due index decides (below); nobody is scanned
        c for c in world.get("characters", {}).values()
        if not c.get("is_workplace_npc")
        and not c.get("is_service_worker")
        and c.get("alive") is not False
        and c.get("posture") != "incapacitated"
    ]
    # Only characters who are due run (brain/agent_wake.py): woken by an event, a timer of their own, their decision
    # cycle, or the heartbeat. AGENT_GATING=off runs everyone; =shadow runs everyone and records what skipping would
    # have missed.
    from brain import agent_wake
    gating = agent_wake.MODE
    if gating == "on":
        # Step 5a: only the characters that are due (brain/agent_wake.py's index) -- nobody else is looked at.
        for cid, c, why in agent_wake.iter_due(world):
            if (c.get("is_service_worker") or c.get("is_workplace_npc") or c.get("alive") is False
                    or c.get("posture") == "incapacitated"):
                agent_wake.defer(c, world)
                continue
            try:
                agent_wake.begin_run(c, world)
                _run_agent(c, world, t)
                agent_wake.note_run(c, world)
                dirty_char_ids.add(cid)
            except Exception as exc:
                import traceback as _tb
                print(f"[sim_loop] agent error for {cid}: {exc!r}\n{_tb.format_exc()[-600:]}")
        agent_chars = []
    for c in agent_chars:
        try:
            if gating == "off":
                _run_agent(c, world, t)
            else:
                would_run, why = agent_wake.due(c, world)
                if would_run:
                    agent_wake.begin_run(c, world)
                if gating == "shadow":
                    before = agent_wake.shadow_before(c)
                    agent_wake.IN_SKIPPABLE = not would_run
                    try:
                        _run_agent(c, world, t)
                    finally:
                        agent_wake.IN_SKIPPABLE = False
                    agent_wake.shadow_after(c, world, before, would_run, why)
                    if not would_run:          # as if skipped: the gate's own clock does not move
                        dirty_char_ids.add(c["id"])
                        continue
                elif would_run:
                    _run_agent(c, world, t)
                else:
                    continue
            agent_wake.note_run(c, world)
            dirty_char_ids.add(c["id"])
        except Exception as exc:
            import traceback as _tb
            print(f"[sim_loop] agent error for {c.get('id')}: {exc!r}\n{_tb.format_exc()[-600:]}")

    _mark_dirty(world, char_ids=dirty_char_ids)

    _prof.mark("section:medium_memory_beliefs_relationships")
    # -- Medium: memory / beliefs / relationships (÷15) ─────



    # Trust-gated influence resolution -- who each character is around the
    # most (perception.py's exposure_ticks) shapes whether they adopt that
    # person's beliefs/traits (trusted) or grow suspicious (distrusted).
    # See systems/influence.py.

    # Daily trust/respect/exposure/value-similarity weighted influence on
    # personal values (systems/schema_defaults.py's VALUE_CATEGORIES) --
    # deliberately a separate, once-a-day cadence from the exposure
    # resolver above, per the "impact over time... sum it all up maybe on
    # a daily basis" ask. See systems/influence.py::resolve_value_influence.

    _prof.mark("section:medium_household_systems")
    # -- Medium: household systems (÷10) ────────────────────


    # Psychosis (see systems/psychosis.py) -- a temporary state any
    # character can enter from stress/sleep-deprivation/intoxication;
    # schizophrenia raises the baseline rate rather than getting a
    # separate mechanic.

    # Sports: move attendees into their game-day mode once kickoff arrives,
    # and narrate periodic score updates for anyone currently watching
    # on-grid. Same fine-grained cadence as reading (a game window is much
    # longer than a news pick, but attendees shouldn't wait up to a full
    # day to actually leave for kickoff).

    # Household-scoped multi-stage processes (laundry, etc.) — ticks
    # forward for every household regardless of who's nearby, same
    # cadence tier as cooking. See systems/task_process.py.






    _prof.mark("section:medium_market")
    # -- Medium: market (÷20) ───────────────────────────────

    _prof.mark("section:slow_still_periodic_systems")
    # -- Slow: still-periodic systems (÷30-60) ──────────────

    # Job market — init slots once, refresh daily, process interviews each cycle
    if not world.get("company_slots"):
        init_company_slots(world)
    if not world.get("job_listings"):
        generate_job_listings(world)


    # The bus runs only while a departure is due or a trip is under way (systems/transit.py: the clock marks each
    # 15-minute slot; core/active_loops.py runs it).
    from systems.transit import ensure_bus_member
    ensure_bus_member(world)
    active_loops.run_one(world, "bus")








    # World-level random incidents (character-level ones emitted in agent_loop)


    # Jail release still needs tick poll



    # Conversations threaded via action_router.py's apply_speech() aren't
    # tied to a scripted activity with its own end condition anymore, so
    # this is what retires them after a period of silence.


    # Weather + outdoor temperature exposure (systems/weather.py) --
    # world["weather"] was read by brain/perception.py's room-summary
    # narration but never actually set anywhere before this.

    # Social Projects (systems/social_projects.py) -- proposal expiry
    # (timeout defaults to declined, never auto-accepted) + SCHEDULED ->
    # ACTIVE transition once a project's planned_start_tick arrives.

    # Interrupt anyone currently "socializing" with a target who's since
    # fallen asleep or gone off-grid (systems/social.py) -- confirmed live
    # bug: a character could be left mid-conversation with someone asleep
    # for the rest of that activity's real duration.


    # Eviction / migration: emit events when thresholds crossed


    _prof.mark("section:conflict_social_drama")
    # -- Conflict / social drama ────────────────────────────────────────






    _prof.mark("section:daily_stats_drift")
    # -- Daily stats drift ──────────────────────────────────

    _prof.mark("section:police_rss_feed")
    # -- Police RSS feed (real-world-flavored news + crime/traffic stat
    # nudges, see systems/police_feed.py) -- try/except-wrapped the same
    # way the block above is; a network hiccup here must never take the
    # sim down. ─────────────────────────────────────────

    _prof.mark("section:clear_one_tick_departure_flags")
    # -- Clear one-tick departure flags (must be first) ────
    clear_departure_flags(world)

    _prof.mark("section:prune_expired_transient_ambient_sounds")
    # -- Prune expired transient ambient sounds (see brain/perception.py's
    # emit_ambient_sound/VOLUME_TIERS) ──────────────────────
    from brain.perception import ensure_ambient_member
    ensure_ambient_member(world)
    active_loops.run_one(world, "ambient_sounds")

    # walking in on someone undressed, overhearing a scene: only while someone is exposed (systems/nudity_perception.py)
    from systems.nudity_perception import ensure_nudity_members
    ensure_nudity_members(world)
    active_loops.run_one(world, "nudity")

    _prof.mark("section:intimacy_arousal_decay")
    # -- Intimacy arousal decay (every tick) ───────────────

    _prof.mark("section:very_slow")
    # -- Very slow (÷300) ───────────────────────────────────




    _prof.mark("section:body_lt_needs_systems")
    # -- Body / lt_needs systems ────────────────────────────


    _prof.mark("section:disease_contagion_proximity_sweep_grouped_by")
    # -- Disease/contagion proximity sweep, grouped by building ────

    _prof.mark("section:child_needs_oversight_baseline_accountabilit")
    # -- Child needs oversight + baseline accountability contract ──

    _prof.mark("section:age_based_bedroom_ownership")
    # -- Age-based bedroom ownership ────────────────────────────────

    _prof.mark("section:plant_growth_moisture_weeds_character_reacti")
    # -- Plant growth/moisture/weeds + character reaction to neglect ──

    _prof.mark("section:food_freshness_decay")
    # -- Food freshness decay ─────────────────────────────────────────

    _prof.mark("section:mobile_data_consumption_entertainment_subscr")
    # -- Mobile data consumption + entertainment-subscription peer
    # desire (systems/telecom.py, systems/subscriptions.py) + the daily
    # home-presence rollover (systems/home_presence.py -- ONE owner of
    # the daily reset now that a second consumer, withdrawal_concern.py
    # below, also needs the rolling history) + depression's real
    # symptoms (systems/mental_health_effects.py) + noticing a
    # household member's sustained withdrawal (systems/
    # withdrawal_concern.py) ─────────────────────────────────────────
    _prof.mark("section:hourly_home_presence_sample")
    # -- Hourly home-presence sample (systems/home_presence.py) -- feeds
    # the mobile-data home-wifi discount above, and is general-purpose
    # for anything else that ever wants "how much of today has this
    # character spent home." ───────────────────────────────────────────

    _prof.mark("section:body_weight_fitness_trait_sync")
    # -- Body weight/fitness-trait sync ────────────────────────────────

    _prof.mark("section:autonomous_intercourse_scene_progression")
    # -- Autonomous intercourse-scene progression (systems/
    # intercourse_session.py) -- foreplay -> main -> afterglow -> reroll,
    # each session paced by its own next_action_tick, not this cadence's
    # interval itself. ─────────────────────────────────────────────────

    _prof.mark("section:detective_story_chapter_progression")
    # -- Detective-story chapter progression (systems/detective_work.py) --


    _prof.mark("section:claustrophobia_panic_sweep")
    # -- Claustrophobia/panic sweep (systems/claustrophobia.py) -- catches
    # ANY character stuck making no real position progress while trying to
    # get somewhere, not just a room-specific case; escalates panic, climbs
    # out a real window if one's found once panic's high enough. ─────────

    _prof.mark("section:battery_drain_charging")
    # -- Battery drain + charging (phone, laptop, ...) (÷5) ───────────

    _prof.mark("section:phone_carry_drop_forget_behavior")
    # -- Phone carry/drop/forget behavior ────────────────────────────

    _prof.mark("section:individual_wait_activities")
    # -- Individual wait activities (microwave, phone hold, ...) ────
    # c["character_wait"] is deliberately its own field, not folded into
    # c["activity"] — agent_loop.py returns early every tick whenever
    # c["activity"] is truthy (skips straight to execute_activity(), never
    # reaches the LLM decision call), so a character with something
    # sitting in c["activity"] can never be "free to do other things
    # meanwhile." The wait state has to live somewhere the LLM loop
    # doesn't treat as blocking.


    # Process events queued this tick (emitted from worker threads during
    # agent updates and from the systems above) — must run last, main-thread
    # only, after every emit() site for this tick has had a chance to fire.
    if EVENT_BUS_ENABLED:
        flush_events(world)
    try:
        from core import sensory_event_dispatcher
        sensory_event_dispatcher.fire_due_timers(world)
        sensory_event_dispatcher.flush(world)
    except Exception:
        pass


# ── Scheduled jobs: the cadence-gated blocks that used to run inside tick() ──────────
# Each fires on its own recurring timer (core/scheduler.py) instead of being polled for
# by every tick; behaviour is otherwise the block's own code, unchanged.

from core import scheduler  # noqa: E402



# ── jobs moved out of the tick body (core/flow.py says what sets each off) ─────────────────────────────────────────

def _alive_characters(world):
    return [c for c in world.get("characters", {}).values() if not c.get("is_workplace_npc")]


def _job_value_influence(world, entry):
    """Daily: today's value influence settles (systems/influence.py::resolve_value_influence)."""
    resolve_value_influence(world)


def _job_daily_finance(world, entry):
    """Daily: data plans, subscriptions, the home-presence day, depression's symptoms, noticing withdrawal or absence,
    secrets, confiding, crushes forming, the detective post. Then `finance.day_settled` (evictions read the day's books)."""
    characters = _alive_characters(world)
    from systems.telecom import tick_daily_data_usage
    from systems.subscriptions import maybe_grow_subscription_desire
    from systems.home_presence import roll_over_home_presence_day
    from systems.mental_health_effects import tick_depression_effects
    from systems.withdrawal_concern import maybe_notice_withdrawal
    from systems.absence_suspicion import maybe_notice_absence
    from systems.secret_keeping import maybe_generate_secret, tick_all_secrets
    from systems.confiding import resolve_confide_opportunities
    from systems.temporary_separation import maybe_return_from_separation
    from systems.crushes import maybe_form_crush
    from systems.detective_work import (
        maybe_send_unsettling_letter, check_personal_mail, maybe_report_missing_item,
        maybe_report_mysterious_appearance, maybe_notice_gambling_problem,
        tick_aggression_patterns,
    )
    tick_all_secrets(world)
    maybe_send_unsettling_letter(world)
    maybe_report_missing_item(world)
    maybe_report_mysterious_appearance(world)
    maybe_notice_gambling_problem(world)
    tick_aggression_patterns(world)
    for c in characters:
        if not c.get("alive", True):
            continue
        home_fraction = roll_over_home_presence_day(c)
        tick_daily_data_usage(c, world, home_fraction)
        tick_depression_effects(c, world)
        maybe_return_from_separation(c, world)
        check_personal_mail(c, world)
        if not c.get("off_grid"):
            maybe_grow_subscription_desire(c, world)
            maybe_notice_withdrawal(c, world)
            maybe_notice_absence(c, world)
            maybe_generate_secret(c, world)
            resolve_confide_opportunities(c, world)
            maybe_form_crush(c, world)
    from core.event_bus import emit
    emit("finance.day_settled", {"tick": world.get("tick", 0)})


def _job_arrests(world, entry):
    """Every 30 s: world-level random incidents, 911 reports, responders arriving, arrests -- and the posture recovery /
    return home of anyone the agent loop is not updating (incapacitated: see the long note below)."""
    characters = _alive_characters(world)
    agent_chars = [c for c in characters if not c.get("is_service_worker") and c.get("alive") is not False
                   and c.get("posture") != "incapacitated"]
    trigger_incident(world, None)  # world-level random only
    # Live bug report: auto_report_incidents() only ran reactively, off
    # the "incident_created" event -- a lone unreported incident (e.g.
    # a medical emergency with nobody else around to generate a fresh
    # incident elsewhere) could sit unreported indefinitely since
    # nothing ever re-rolled its 911-report chance. Confirmed live: a
    # medical_emergency incident stayed reported=False for tens of
    # thousands of ticks. Also polling it here on the same cadence
    # resolve() already uses gives every unreported incident a repeat
    # chance regardless of what else is happening in the world.
    auto_report_incidents(world)
    resolve(world)                 # poll responder arrival ticks
    maybe_arrest_from_incidents(world)
    # Incapacitated characters are deliberately excluded from
    # agent_chars above (same reason their LLM doesn't get called) --
    # but apply_severity_consequences() (posture recovery, and the
    # medical-emergency retry inside it) and offgrid.py::process_return()
    # (which is what actually cures a hospital patient -- clears
    # unconscious/bleeding/severe_trauma -- and brings anyone off_grid
    # back once their return_tick passes) only ever ran from INSIDE
    # that per-character agent tick. That's a deadlock for anyone sent
    # off_grid while incapacitated: they can never re-enter agent_chars
    # to get treated or come home, because getting treated/coming home
    # is the only thing that would ever clear "incapacitated" in the
    # first place. Confirmed live: two characters stayed off_grid,
    # unconscious, and stuck rendering at their pre-hospital position
    # on the map indefinitely. Sweeping every character here rescues
    # exactly those characters.
    #
    # Confirmed live bug (duplicate timeline events, e.g. the SAME
    # "had a routine cafe trip" appearing twice at the same tick): this
    # used to sweep EVERY alive character "unconditionally," not just
    # the incapacitated ones this block exists for. agent_chars (built
    # above, still in scope) already gets its own worker-thread
    # dispatch this same tick, and update_agent() calls these same two
    # functions itself, on the SAME shared `world`/`c` dict, from a
    # DIFFERENT thread -- a genuine TOCTOU race, not a stale-snapshot
    # one: both threads can read off_grid==True before either writes
    # it back False, so both run process_return()'s whole body
    # (including the world["events"].append) to completion. Restricting
    # this sweep to characters agent_chars actually excluded removes
    # the second caller entirely instead of trying to lock around it --
    # every character still gets covered exactly once, just by
    # whichever path was always the real one for them.
    #
    # "Excluded from agent_chars" is not enough on its own: a character
    # whose previous dispatch is still running (_pending_agent_ids) is
    # ALSO excluded from agent_chars, yet that thread is exactly who is
    # mid-process_return. process_return() can sit for a long time --
    # a returning worker blocks inside offgrid.py::_resolve_work_shift
    # on a work-shift narration LLM call (up to llm_gate's 90s) with
    # off_grid still True -- so sweeping pending characters re-ran the
    # whole return on THIS (the main tick) thread: a second narration
    # call, a duplicate world["events"] entry, and the entire tick
    # blocked for the length of the call. Confirmed via a faulthandler
    # dump: main thread in tick() -> process_return() ->
    # generate_hourly_work_beats() -> run_llm_call(), simultaneously
    # with an agent worker in the same chain for the same character.
    # Only characters with NO agent thread at all (incapacitated, never
    # dispatched) still need this sweep -- the deadlock it exists for.
    from systems.offgrid import process_return
    _has_agent_thread = {c["id"] for c in agent_chars}
    for c in characters:
        if c.get("alive") is not False and c["id"] not in _has_agent_thread:
            apply_severity_consequences(c, world)
            process_return(c, world)






def _job_life_comparison(world, entry):
    """Event: someone was seen, mentioned or visited -- they may compare lives (systems/life_comparison.py)."""
    from systems.life_comparison import on_reminded_event
    on_reminded_event(world, entry.get("event"), entry.get("data") or {})


def _job_incidental_speech(world, entry):
    """Event: someone left or arrived at a building -- a goodbye or a 'where are you going?' (systems/incidental_speech.py)."""
    from systems.incidental_speech import mark_departure
    data = entry.get("data") or {}
    c = world.get("characters", {}).get(data.get("character_id"))
    if c and data.get("from_building"):
        mark_departure(c, data.get("from_building"), world)
        tick_incidental_speech(world)

PERCEPTION_RADIUS_OUTDOORS = 24      # tiles: who outdoors may see a change (vision tops out well inside this)


def _affected(world, ids):
    """The characters an event about `ids` can matter to: them, and whoever is near them -- the same building, or outdoors
    within PERCEPTION_RADIUS_OUTDOORS. No ids (the clock struck): everyone."""
    chars = world.get("characters", {})
    every = [c for c in chars.values() if not c.get("is_workplace_npc")]
    if not ids:
        return every
    subjects = [chars[i] for i in ids if i in chars]
    out = {c["id"]: c for c in subjects}
    for o in every:
        if o["id"] in out:
            continue
        for s_ in subjects:
            b = s_.get("_in_building", s_.get("building_id"))
            ob = o.get("_in_building", o.get("building_id"))
            if b and ob == b:
                out[o["id"]] = o
                break
            if not b and not ob and abs((o.get("x") or 0) - (s_.get("x") or 0)) + abs((o.get("y") or 0) - (s_.get("y") or 0)) <= PERCEPTION_RADIUS_OUTDOORS:
                out[o["id"]] = o
                break
    return list(out.values())


def _job_perception(world, entry):
    """Event (core/flow.py): someone moved, changed room, started/stopped something, came back, spoke, or the hour
    struck -- the people who could see it look again, then `perception.updated` says who did."""
    characters = _affected(world, entry.get("ids") or [])
    for c in characters:
        perceive(c, world)
        # "Authority hears a conflicting account via observation" —
        # see systems/excuses.py::check_visible_lies_for_observer.
        check_visible_lies_for_observer(c, world)
        # Same shape, for witnessing a punch/kick/shove/... — see
        # systems/excuses.py::check_witnessed_hostility_for_observer.
        check_witnessed_hostility_for_observer(c, world)
    if characters:
        from core.event_bus import emit
        emit("perception.updated", {"character_ids": [c["id"] for c in characters]})


def _job_attention(world, entry):
    """Event: attention follows what was just seen (`perception.updated` names who looked)."""
    chars = world.get("characters", {})
    for cid in entry.get("ids") or []:
        c = chars.get(cid)
        if c and not c.get("is_workplace_npc"):
            update_attention(c, world)


def _job_relationships(world, entry):
    """Scheduled job `relationships` (was an every() block in tick()); see core/scheduler.py."""
    # Only the pairs that are near each other are reached (core/positions.py); the rest are not looked at.
    from core import positions
    chars = world.get("characters", {})
    for a, b in positions.pairs_within(world, _RELATIONSHIP_RADIUS, keep=lambda r: not r[6]["workplace_npc"]):
        _near_each_other(chars[a], chars[b], world)




def _job_reading_2(world, entry):
    """DUTY sports_watching: games kick off (armed by each fixture's timer). Watching a broadcast is the watcher's own
    update (brain/agent_loop.py)."""
    kickoff_scheduled_games(world)

def _job_cooking_2(world, entry):
    """Scheduled job `cooking#2`: the household's background processes (laundry, dishes, ...); see core/scheduler.py. (The old per-character
    cooking process is gone -- pots, pans and the oven are systems/cookware.py.)"""
    update_household_processes(world)


def _job_deliveries(world, entry):
    """Scheduled job `deliveries` (was an every() block in tick()); see core/scheduler.py."""
    deliver_messages(world)
    update_deliveries(world)


def _job_service_workers(world, entry):
    """Scheduled job `service_workers` (was an every() block in tick()); see core/scheduler.py."""
    update_service_workers(world)


def _job_service_workers_2(world, entry):
    """Scheduled job `service_workers#2` (was an every() block in tick()); see core/scheduler.py."""
    update_convenience_store_staffing(world)


def _job_household_monitoring(world, entry):
    """Scheduled job `household_monitoring` (was an every() block in tick()); see core/scheduler.py."""
    update_household_monitoring(world)
    tick_caretaker_negotiation(world)
    tick_babysitting_requests(world)




def _job_market(world, entry):
    """Scheduled job `market` (was an every() block in tick()); see core/scheduler.py."""
    update_market(world)
    update_stocks(world)
    produce(world)
    consume_households(world)


def _job_job_market(world, entry):
    """Scheduled job `job_market` (was an every() block in tick()); see core/scheduler.py."""
    characters = [c for c in world.get("characters", {}).values() if not c.get("is_workplace_npc")]
    tick_job_market(world)          # daily turnover + new listings
    for c in characters:
        maybe_fire(c, world)              # emits character_fired → apply_for_job
        advance_job_application(c, world) # polls job_application's stage_deadline_tick; emits character_hired
        advance_driver_license(c, world)       # same real multi-stage-pipeline shape as job_application
        maybe_practice_with_companion(c, world)


def _job_traffic(world, entry):
    """Scheduled job `traffic` (was an every() block in tick()); see core/scheduler.py."""
    update_ambient_traffic(world)


def _job_postal(world, entry):
    """Scheduled job `postal` (was an every() block in tick()); see core/scheduler.py."""
    update_postal_service(world)


def _job_postal_2(world, entry):
    """Scheduled job `postal#2` (was an every() block in tick()); see core/scheduler.py."""
    update_newspaper_delivery(world)


def _job_business_support(world, entry):
    """Scheduled job `business_support` (was an every() block in tick()); see core/scheduler.py."""
    process_business_inboxes(world)


def _job_appliance_degradation(world, entry):
    """Scheduled job `appliance_degradation` (was an every() block in tick()); see core/scheduler.py."""
    update_appliance_degradation(world)


def _job_service_workers_3(world, entry):
    """Scheduled job `service_workers#3` (was an every() block in tick()); see core/scheduler.py."""
    update_service_vehicles(world)


def _job_service_workers_4(world, entry):
    """Scheduled job `service_workers#4` (was an every() block in tick()); see core/scheduler.py."""
    update_rideshare_vehicles(world)


def _job_service_workers_5(world, entry):
    """Scheduled job `service_workers#5` (was an every() block in tick()); see core/scheduler.py."""
    update_services(world)


def _job_fires(world, entry):
    """Scheduled job `fires` (was an every() block in tick()); see core/scheduler.py."""
    tick_fire_incidents(world)


def _job_trials(world, entry):
    """Scheduled job `trials`: court dates, prison reporting, long-stay check-ins (a release from jail is the PERCHAR
    job `jail`)."""
    process_trials(world)          # emits character_jailed / character_acquitted
    process_prison_reporting(world)  # mail-scheduled self-surrender + failure-to-appear
    from systems.offgrid import tick_long_stay_checkins
    tick_long_stay_checkins(world)  # periodic narration for long off-grid stays


def _job_news(world, entry):
    """Scheduled job `news` (was an every() block in tick()); see core/scheduler.py."""
    generate_news(world)
    maybe_generate_shared_event(world)


def _job_reading_3(world, entry):
    """Scheduled job `reading#3` (was an every() block in tick()); see core/scheduler.py."""
    from systems.scripted_conversations import tick_scripted_conversations
    tick_scripted_conversations(world)  # plays back a remote call/sms shared_event's script


def _job_conversation_cleanup(world, entry):
    """Scheduled job `conversation_cleanup` (was an every() block in tick()); see core/scheduler.py."""
    cleanup_conversations(world)


def _job_conversation_seating(world, entry):
    """Scheduled job `conversation_seating` (was an every() block in tick()); see core/scheduler.py."""
    from systems.conversation_seating import tick_conversation_seating
    tick_conversation_seating(world)


def _job_weather(world, entry):
    """Scheduled job `weather` (was an every() block in tick()); see core/scheduler.py."""
    from systems.weather import generate_weather_tick
    generate_weather_tick(world)
    # its effect on each character outdoors: the PERCHAR job `weather_exposure`


def _job_social_projects(world, entry):
    """Scheduled job `social_projects` (was an every() block in tick()); see core/scheduler.py."""
    from systems.social_projects import tick_social_projects
    tick_social_projects(world)
    # Confirmed real, pre-existing gap carried over from the retired
    # systems/social_events.py: check_hobby_sessions() (spawns/despawns
    # temporary NPC guests for an at-home hobby session) had zero
    # callers anywhere in this codebase, so it never actually ran.
    # Real, cheap fix while already touching this cadence block.
    from systems.hobbies import check_hobby_sessions
    check_hobby_sessions(world)


def _job_social_availability(world, entry):
    """Scheduled job `social_availability` (was an every() block in tick()); see core/scheduler.py."""
    interrupt_socializing_with_unavailable_targets(world)


def _job_job_market_2(world, entry):
    """Scheduled job `job_market#2` (was an every() block in tick()); see core/scheduler.py."""
    characters = [c for c in world.get("characters", {}).values() if not c.get("is_workplace_npc")]
    for c in characters:
        update_investment_behavior(c, world)


def _job_evictions(world, entry):
    """Scheduled job `evictions` (was an every() block in tick()); see core/scheduler.py."""
    for hh in world.get("households", {}).values():
        check_household_for_eviction(hh, world)  # emits bills_overdue


def _job_migration(world, entry):
    """Scheduled job `migration` (was an every() block in tick()); see core/scheduler.py."""
    check_migration_desires(world)               # emits household_wants_to_move


def _job_conflicts(world, entry):
    """Scheduled job `conflicts`: confrontations that never got said or never got read, quiet issues
    (social/tick.py -- the old dice-driven systems/conflict_pipeline.py is retired)."""
    process_conflicts(world)


def _job_grapples(world, entry):
    """Scheduled job `grapples` (was an every() block in tick()); see core/scheduler.py."""
    process_grapples(world)


def _job_contract_checks(world, entry):
    """Scheduled job `contract_checks` (was an every() block in tick()); see core/scheduler.py."""
    check_contract_violations(world)  # emits contract_violated
    cleanup_expired_rule_exceptions(world)  # GC only, see social_rules.py
    decay_worries(world)  # passive suspicion decay, see worries.py




def _job_neighbours(world, entry):
    """Scheduled job `neighbours`: characters that haven't yet been given the ties of their street get them
    (systems/neighbours.py)."""
    from systems.neighbours import tick_seed_neighbours
    tick_seed_neighbours(world)


def _job_kids_play(world, entry):
    """Scheduled job `kids_play`: urges to play end, agreed play starts (systems/kids_play.py)."""
    from systems.kids_play import settle_play_urges, start_agreed_play
    settle_play_urges(world)
    start_agreed_play(world)                # the urges themselves: the PERCHAR job `play_urges`


def _job_introductions(world, entry):
    """Event: someone came into view -- the one who saw them may introduce two strangers they can see
    (systems/introductions.py)."""
    from systems.introductions import tick_introductions
    tick_introductions(world, only=set(entry.get("ids") or []) or None)




def _job_rumors(world, entry):
    """Scheduled job `rumors`: someone who heard a remark about a third person and is now near them may tell them
    (systems/rumors.py)."""
    from systems.rumors import tick_rumors
    tick_rumors(world)








def _job_cleanliness(world, entry):
    """Scheduled job `cleanliness` (was an every() block in tick()); see core/scheduler.py."""
    from systems.chores import tick_room_cleanliness_decay
    tick_room_cleanliness_decay(world)      # each character's own part: the PERCHAR job `personal_mess`


def _job_socioeconomics(world, entry):
    """Scheduled job `socioeconomics` (was an every() block in tick()); see core/scheduler.py."""
    try:
        from core.definitions import load_definitions
        _defs = load_definitions(world.get("sim_id", "default"))
        tick_socioeconomics(world, _defs)
    except Exception:
        pass
    tick_reputation(world)
    tick_secrets(world)
    tick_envy(world)
    tick_trauma(world)


def _job_police_feed(world, entry):
    """Scheduled job `police_feed` (was an every() block in tick()); see core/scheduler.py."""
    characters = [c for c in world.get("characters", {}).values() if not c.get("is_workplace_npc")]
    try:
        from core.definitions import load_definitions as _load_defs_pf
        from systems.police_feed import tick_police_feed
        tick_police_feed(world, _load_defs_pf(world.get("sim_id", "default")))
    except Exception:
        pass
    tick_religious_repression(world)
    tick_harassment_daily(world)
    tick_discovery_checks(world)
    tick_sports_leagues(world)
    schedule_game_day_events(world)
    apply_game_day_outcomes(world)
    tick_criminal_career_progression(world)
    tick_gang_wars(world)
    generate_darknet_listings(world)
    tick_pi_assignments(world)
    tick_corruption_risk(world)
    for c in characters:
        maybe_offer_corruption(c, world)
    for c in characters:
        decay_stories(c)
        decay_workplace_views(c)
        aggregate_daily_observations(c, world)
        maybe_recruit_into_crime(c, world)
        maybe_write_diary(c, world)
        if is_sociopath(c):
            contacts = [world["characters"][oid] for oid in c.get("relationships", {})
                        if oid in world["characters"]]
            if contacts:
                maybe_introduce_false_identity(c, random.choice(contacts), world)
            maybe_discover_persona_mismatch(c, world)
            maybe_plant_drama(c, world)
    tick_baby_daily(world)
    for _c in characters:
        sync_anger_from_grievances(_c, world)
        check_victim_revenge(_c, world)
        # Annual trait/belief-learning budget refresh -- see
        # systems/trait_budget.py. Checked at this existing daily-ish
        # cadence rather than a dedicated one; guarded internally
        # against re-firing on the same birthday.
        bd = _c.get("birthday")
        cal = world.get("calendar", {})
        if bd and bd.get("month") == cal.get("month") and bd.get("day") == cal.get("day"):
            recompute_budget_on_birthday(_c, world)


def _job_crisis(world, entry):
    """Scheduled job `crisis` (was an every() block in tick()); see core/scheduler.py."""
    check_crises(world)
    process_crises(world)


def _job_election(world, entry):
    """Scheduled job `election` (was an every() block in tick()); see core/scheduler.py."""
    check_election(world)
    process_pending_effects(world)
    resolve_legislation_votes(world)


def _job_faction(world, entry):
    """Scheduled job `faction` (was an every() block in tick()); see core/scheduler.py."""
    apply_faction_influence(world)
    apply_public_figure_influence(world)
    apply_social_influence(world)
    process_rival_tensions(world)


def _job_hierarchy(world, entry):
    """Scheduled job `hierarchy` (was an every() block in tick()); see core/scheduler.py."""
    update_hierarchy(world)




def _job_contagion(world, entry):
    """Scheduled job `contagion` (was an every() block in tick()); see core/scheduler.py."""
    # Only buildings with someone contagious in them are looked at (core/positions.py): nobody else can catch anything.
    from core import positions
    chars = world.get("characters", {})
    groups = positions.by_building(world, keep=lambda r: not r[6]["workplace_npc"])
    hot = {r[3] for r in positions.snapshot(world) if r[6]["contagious"] and not r[6]["workplace_npc"]}
    for bid, ids in groups.items():
        if len(ids) > 1 and bid in hot:
            group = [chars[i] for i in ids]
            for c in group:
                c["location_tile"] = f"{int(c.get('x', 0))},{int(c.get('y', 0))}"
            tick_contagion_location(group, world)


def _job_child_care(world, entry):
    """Scheduled job `child_care`: children's needs, welfare and disclosure (each parent's checks on its dependents are
    the PERCHAR job `dependent_checks`)."""
    tick_child_needs(world)
    tick_child_welfare(world)
    tick_child_disclosure(world)


def _job_bedroom_assignment(world, entry):
    """Scheduled job `bedroom_assignment` (was an every() block in tick()); see core/scheduler.py."""
    tick_bedroom_assignments(world)


def _job_cookware(world, entry):
    """Scheduled job `cookware`: pots, pans and the oven finish cooking, and served food ends its window (systems/cookware.py)."""
    from systems.cookware import update
    from systems import dinner
    update(world)
    dinner.plan(world)


def _job_food_aging(world, entry):
    """Scheduled job `food_aging` (was an every() block in tick()); see core/scheduler.py."""
    age_food_items(world)


def _job_home_presence(world, entry):
    """Scheduled job `home_presence` (was an every() block in tick()); see core/scheduler.py."""
    characters = [c for c in world.get("characters", {}).values() if not c.get("is_workplace_npc")]
    from systems.home_presence import tick_home_presence_sample
    for c in characters:
        if c.get("alive", True) and not c.get("off_grid"):
            tick_home_presence_sample(c, world)


def _job_body_composition(world, entry):
    """Scheduled job `body_composition` (was an every() block in tick()); see core/scheduler.py."""
    tick_body_composition(world)


def _job_intercourse_sessions(world, entry):
    """Scheduled job `intercourse_sessions` (was an every() block in tick()); see core/scheduler.py."""
    if world.get("intercourse_sessions"):
        from systems.intercourse_session import tick_intercourse_sessions
        tick_intercourse_sessions(world)








def _job_phone_behavior(world, entry):
    """Event: someone settled into something (the phone may be set down) or left a building (it may be left behind)."""
    data = entry.get("data") or {}
    c = world.get("characters", {}).get(data.get("character_id"))
    if not c or c.get("is_workplace_npc"):
        return
    if entry.get("event") == "character.building_changed":
        if data.get("from_building"):
            maybe_forget_phone(c, world, data["from_building"])
            from systems.house_search import note_left   # "haven't left the house since" (looking for someone)
            note_left(c, world, data["from_building"])
    elif entry.get("event") == "activity_finished":
        from systems.phone import maybe_pick_up_phone
        maybe_pick_up_phone(c, world)                     # getting up: the phone comes with them
    else:
        maybe_set_phone_down(c, world)


def _on_wait_ready(world, entry):
    """A character's wait (the microwave) is over: they are woken to take it out. Timer set when the wait began."""
    c = world.get("characters", {}).get(entry["owner"].split(":", 1)[1])
    wait = (c or {}).get("character_wait")
    if wait and not wait.get("ready"):
        wait["ready"] = True
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "wait_ready")


scheduler.register("wait", _on_wait_ready)


def _job_character_wait(world, entry):
    """Scheduled job `character_wait` (was an every() block in tick()); see core/scheduler.py."""
    characters = [c for c in world.get("characters", {}).values() if not c.get("is_workplace_npc")]
    for c in characters:
        wait = c.get("character_wait")
        if wait and not wait.get("ready") and world["tick"] >= wait.get("ready_at_tick", 0):
            wait["ready"] = True
            from brain.cognition_scheduler import wake_character
            wake_character(c, world, "wait_ready")


def _job_calendar_events(world, entry):
    """Scheduled job `calendar_events` (was an every() block in tick()); see core/scheduler.py."""
    check_calendar_reminders(world)
    check_reminders(world)
    tick_contract_clauses(world)
    tick_pending_payouts(world)
    tick_insurance_renewals(world)


# Every background job, and what sets it off -- an event, the clock, or time passing: core/flow.py (the flow map is drawn
# from the same table: tools/flow_map/).
from core import flow as _flow
_flow.install(sys.modules[__name__])
import cpl.conversations  # noqa: E402,F401 -- its cpl:<id> timers have a handler before any can fire
