# =========================================================
# IMPORTS
# =========================================================

import random

from brain.context_builder import (
    build_context
)

from systems.activities import (
    execute_activity,
    start_activity
)

from brain.intentions import (
    clean_intentions,
    sort_intentions
)
from systems.body import (
    update_body_needs,
    ensure_body,
)

from systems.body_intentions import (
    generate_body_intentions
)
from brain.self_model import (
    consolidate_identity
)


from systems.strategy import (
    resolve_strategy
)

from brain.narratives import (

    consolidate_relationship_narratives,

    consolidate_life_narratives
)

from systems.persistent_desires import (
    update_desires
)

from systems.expectations import (
    update_expectations
)

from systems.convenience import (
    update_convenience
)

from brain.llm_brain import (
    think
)

from core import tick_profile as _prof
from brain.cognition_scheduler import (
    should_think,
    note_think,
)

from brain.memory import (
    decay_memories,
    store_memory
)


from systems.habits import (
    decay_habits
)

from systems.activities import (
    execute_activity
)

from systems.scheduling import (
    update_schedule_runtime
)

from systems.travel import (
    update_travel,
    TRAVEL_FROZEN_STATES,
    TRAVEL_WALKING_STATES,
)

from systems.offgrid import (
    maybe_go_offgrid,
    maybe_schedule_doctor_visit,
    resolve_due_appointments,
    process_return
)

from systems.validation import (
    maybe_seek_validation_from_queue,
    check_validation_refresh,
)

from systems.social_intentions import (
    update_social_intentions
)

from systems.jobs import (
    maybe_fire,
    apply_for_job,
    advance_job_application
)

from systems.health import (
    process_health
)

from systems.mail import (
    attempt_pay_bills,
    sort_household_mail,
    respond_to_mail
)

from systems.story import (
    update_story_arc
)

# systems.movement's update_character_movement is no longer called from
# here -- see the two former call sites' comments below (this function's
# activity branch, and the MOVEMENT section further down): it now runs
# once, up front, for every is_moving character directly in
# sim_loop.py's main tick(), before any per-character dispatch.

from systems.action_router import (
    clear_expired_speech
)

from systems.posture import (
    promote_pending_posture
)

from systems.activity_queue import (
    process_activity_queue,
    suspend_activity_queue,
)

from systems.item_knowledge import (
    update_item_knowledge,
)

# =========================================================
# URGENT NEED THRESHOLDS — beyond these, interrupt a hobby
# Only activities flagged "interruptible" can be suspended.
# =========================================================
# body thresholds that trigger interruption (0-100 scale)
_BODY_INTERRUPT_THRESHOLDS = {
    "bladder":  88,
    "hunger":   82,
    "fatigue":  90,
    "hydration": 25,   # below this triggers (inverted: low hydration = urgent)
}


CANCELS_BEFORE_URGENT = 2      # decisions cancelled for more urgent calls in a row before theirs goes first

def _check_urgent_interruption(c):
    """Return a reason string if a body need is critical, else None."""
    body = c.get("body", {})
    if body.get("bladder", 0) >= _BODY_INTERRUPT_THRESHOLDS["bladder"]:
        return "urgent_bladder"
    if body.get("bowels", 0) >= 88:
        return "urgent_bowels"
    if body.get("hunger", 0) >= _BODY_INTERRUPT_THRESHOLDS["hunger"]:
        return "urgent_hunger"
    if body.get("fatigue", 0) >= _BODY_INTERRUPT_THRESHOLDS["fatigue"]:
        return "urgent_fatigue"
    if body.get("hydration", 100) <= _BODY_INTERRUPT_THRESHOLDS["hydration"]:
        return "urgent_thirst"
    return None


# =========================================================
# INTERNAL STATE UPDATE
# =========================================================

def update_internal_state(

    c,

    world
):
    # Confirmed live bug (real player report + screenshot): travel_hidden
    # is set/cleared at many separate points scattered across travel.py's
    # different trip-leg transitions (driving_out/driving_back/bus legs/
    # walking home/etc.), each responsible for its own matching reset --
    # any one gap (an interrupted trip, an edge case one specific leg's
    # reset branch didn't cover) leaves it stuck True forever after,
    # which main.js::_isCharacterHidden() reads directly -- the character
    # renders permanently invisible despite being genuinely home and
    # active (confirmed live: off_grid=False, travel_state=None,
    # mid-sleep, yet travel_hidden=True). Rather than chase every
    # individual transition site for the one that missed a reset, this is
    # a general safety-net invariant, checked every tick for every
    # character: not off-grid and not mid-trip means NOT travel_hidden,
    # full stop -- self-heals within one tick regardless of which
    # specific code path caused the staleness.
    _prof.mark("internal:if_L208")
    if c.get("travel_hidden") and not c.get("off_grid") and not c.get("travel_state"):
        c["travel_hidden"] = False
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids={c["id"]})

    _prof.mark("internal:ensure_body")
    ensure_body(c)           # migrate old characters; no-op on new ones
    # The needs are lazy values (systems/body_lazy.py): nothing is integrated here per tick.
    # This O(1) check only reacts to a regime flip (sleep started/ended, a stimulant ran out),
    # a meal/shower/toilet that touched the body, or values getting staler than 30 ticks.
    from systems.body_lazy import tick_check as _body_tick_check
    _prof.mark("internal:_body_tick_check")
    _body_tick_check(c, world)
    # Ensure lt_needs distributed (idempotent — no-op if already set)
    from systems.lt_needs import distribute_lt_needs
    _prof.mark("internal:distribute_lt_needs")
    distribute_lt_needs(c, world=world)

    _prof.mark("internal:clear_expired_speech")
    clear_expired_speech(c, world)

    _prof.mark("internal:promote_pending_posture")
    promote_pending_posture(c, world)

    _prof.mark("internal:decay_memories")
    decay_memories(c, world)       # lazy (brain/memory.py::refresh_memory_importance): not compounding per call

    _prof.mark("internal:decay_habits")
    decay_habits(c, world)         # lazy (systems/habits.py::refresh_habits)

    _prof.mark("internal:process_health")
    process_health(
        c,
        world
    )

    # Intoxication wears off lazily, and a harassment act may follow (systems/harassment.py) -- here, when the
    # character is due, rather than in a sweep over everyone every second.
    from systems.harassment import tick_harassment_for
    _prof.mark("internal:tick_harassment")
    tick_harassment_for(c, world)
    # Reading the paper, watching a game: the character's own processes, picked up every few minutes (step 5a: in their
    # own update, with a wake for the next pick -- on the old 5-second grid -- instead of a sweep over everyone).
    from systems.social import generate_social_intentions     # lonely enough: a want to see someone (idempotent)
    generate_social_intentions(c, world)
    from systems.body import sync_stress_decay                # stress eases on its own, lazily (step 5a)
    sync_stress_decay(c, world.get("tick", 0), world)
    from systems.grievances import social_checks_for          # grievances, goodwill, guilt fade; thresholds (5a)
    social_checks_for(c, world)
    from brain.opinions import sync_polarization              # opinions drift outward, lazily (step 5a)
    sync_polarization(c, world.get("tick", 0))
    from systems.reading_process import update_reading_process, READING_PICK_INTERVAL_TICKS
    from systems.sports_broadcast import update_game_broadcast, SCORE_PICK_INTERVAL_TICKS
    _prof.mark("internal:reading_and_broadcast")
    update_reading_process(c, world)
    update_game_broadcast(c, world)
    _arm_media_picks(c, world, READING_PICK_INTERVAL_TICKS, SCORE_PICK_INTERVAL_TICKS)
    from systems.power import sync_batteries              # devices drained / charged up to now (lazily)
    sync_batteries(c, world)
    from systems.crushes import tick_crushes_for          # a blush fades, a thought bubble ends, a daydream may come
    tick_crushes_for(c, world)
    from systems.intimacy import tick_intimacy_for        # arousal fades lazily; a lapsed touch proposal is settled
    tick_intimacy_for(c, world)
    from systems.impulse import tick_impulse_for          # anger cools lazily; a boilover when it is over the top
    _prof.mark("internal:tick_impulse")
    tick_impulse_for(c, world)

    from systems.waiting import tick_waiting
    _prof.mark("internal:tick_waiting")
    tick_waiting(c, world)

    from systems.curiosity import tick_curiosity
    _prof.mark("internal:tick_curiosity")
    tick_curiosity(c, world)

    _prof.mark("internal:consolidate_relationship_narratives")
    consolidate_relationship_narratives(c)

    _prof.mark("internal:consolidate_life_narratives")
    consolidate_life_narratives(c)

    _prof.mark("internal:consolidate_identity")
    consolidate_identity(c)
    # generate_body_intentions() is no longer polled every tick: it runs when the body-driven
    # intentions would change (forward-probed timer), on a regime flip, or after a meal/
    # shower/toilet -- see systems/body_lazy.py.

# =========================================================
# ECONOMY
# =========================================================

def _arm_media_picks(c, world, reading_every, score_every):
    """The next news pick / score update falls due on the 5-second grid the old sweep ran on."""
    from brain import agent_wake
    tick = world.get("tick", 0)
    due = []
    proc = c.get("active_process") or {}
    if proc.get("type") == "reading_news":
        due.append(proc.get("last_pick_tick", tick) + reading_every)
    act = c.get("activity") or {}
    if act.get("type") == "watch_tv" and act.get("watching_game"):
        due.append(act.get("_last_score_pick_tick", act.get("phase_started_tick", tick)) + score_every)
    if due:
        nxt = max(min(due), tick + 1)
        nxt += (-nxt) % 5
        agent_wake.wake_at(c, world, agent_wake.at_tick(world, nxt), "media_pick")


def update_economy(

    c,

    world
):

    # maybe_fire()/process_interview() are NOT called here -- sim_loop.py's
    # dedicated job_market cadence block already calls both, once per 60
    # ticks, for every character. This function used to also call them on
    # every single tick (no cadence gate at all), inflating maybe_fire's
    # per-check chance into an effective per-tick chance -- roughly a 60x
    # amplification that produced jobs lasting under a minute and dozens of
    # hire/fire cycles in a character's own memory log. apply_for_job() is
    # correctly per-tick here (it's self-guarding: `if c.get("employed") or
    # c.get("interview"): return`), matching its own docstring's "automatic
    # per-economy-tick path" framing.

    _prof.mark("economy:apply_for_job")
    apply_for_job(
        c,
        world
    )

    _prof.mark("economy:attempt_pay_bills")
    attempt_pay_bills(
        c,
        world
    )

    # Per the user's explicit ask: a character with real slack in their
    # bank balance should try to pay off debt sooner, not just let it
    # carry along at minimum forever. Self-gated to once per calendar day.
    from systems.loans import maybe_prepay_debt
    _prof.mark("economy:maybe_prepay_debt")
    maybe_prepay_debt(c, world)

    # Per the user's explicit ask: an elderly character past retirement
    # age stops working (and stops being expected to) instead of working
    # indefinitely. Self-gated on c["retired"], cheap no-op afterward.
    from systems.retirement import maybe_retire, maybe_retire_disabled
    _prof.mark("economy:maybe_retire")
    maybe_retire(c, world)
    _prof.mark("economy:maybe_retire_disabled")
    maybe_retire_disabled(c, world)

    # Per the user's explicit ask: hourly memory consolidation into a
    # separate long-term store, plus periodic random forgetting of the
    # raw short-term log. Both self-gate on their own tick interval.
    from systems.memory_consolidation import maybe_consolidate_memories, maybe_forget_short_term
    _prof.mark("economy:maybe_consolidate_memories")
    maybe_consolidate_memories(c, world)
    _prof.mark("economy:maybe_forget_short_term")
    maybe_forget_short_term(c, world)
    # ... and run again when the interval is up (brain/agent_wake.py), not on every look
    from systems.memory_consolidation import CONSOLIDATION_INTERVAL_TICKS, FORGET_INTERVAL_TICKS
    from brain import agent_wake
    for key, every in (("_last_memory_consolidation_tick", CONSOLIDATION_INTERVAL_TICKS),
                       ("_last_memory_forget_tick", FORGET_INTERVAL_TICKS)):
        if c.get(key) is not None:
            agent_wake.wake_at(c, world, agent_wake.at_tick(world, c[key] + every), "memory_upkeep")


# =========================================================
# OFFGRID
# =========================================================

def update_offgrid(

    c,

    world
):

    _prof.mark("offgrid:process_return")
    process_return(
        c,
        world
    )

    _prof.mark("offgrid:update_travel")
    update_travel(
        c,
        world
    )

    _prof.mark("offgrid:maybe_go_offgrid")
    maybe_go_offgrid(
        c,
        world
    )

    _prof.mark("offgrid:maybe_schedule_doctor_visit")
    maybe_schedule_doctor_visit(
        c,
        world
    )

    _prof.mark("offgrid:resolve_due_appointments")
    resolve_due_appointments(
        c,
        world
    )

    _prof.mark("offgrid:maybe_seek_validation_from_queue")
    maybe_seek_validation_from_queue(
        c,
        world
    )

    _prof.mark("offgrid:check_validation_refresh")
    check_validation_refresh(
        c,
        world
    )


# =========================================================
# STORE INTENTION
# =========================================================

def store_intention(

    c,

    intention,

    world=None
):

    if not intention:
        return

    # intention comes straight from parsed LLM JSON (see llm_brain.py's
    # decision schema) — clamp priority into the same 0-100 scale every
    # hardcoded intention (body_intentions.py etc.) uses. Without this, a
    # hallucinated numeric token (seen in practice: values in the
    # 10^31 range) makes final_priority() = category_score*1000 + priority
    # dwarf every other intention's score, permanently locking the
    # character onto whatever this intention is and starving all others
    # (sleep, eat, going outside, ...) forever.
    try:
        priority = float(intention.get("priority", 0))
    except (TypeError, ValueError):
        priority = 0

    intention["priority"] = max(0, min(100, priority))

    # Dedup by type (brain/intentions.py::add_intention(), the same
    # mechanism every other intention producer in this codebase already
    # uses) instead of a blind append -- confirmed live bug: a plain
    # append here let every LLM turn's "then" intention pile up as its
    # own permanent slot (nothing about a repeated real type, e.g.
    # "sleep" every tick, ever collapsed into one entry), and the old
    # last-10-by-insertion-order cap could silently evict a genuinely
    # important, still-unresolved intention (drink, an expectation, ...)
    # just because enough LLM turns had happened since it was added.
    from brain.intentions import add_intention, final_priority
    add_intention(c, intention)

    # Defensive cap, independent of the dedup fix above -- keeps the
    # MOST IMPORTANT intentions if the list still grows large from many
    # genuinely distinct sources, rather than the most RECENT ones.
    intentions = c.get("active_intentions", [])
    if len(intentions) > 20:
        intentions.sort(key=lambda i: final_priority(i, c), reverse=True)
        c["active_intentions"] = intentions[:20]
        if world is not None:          # say why they went (brain/intention_history.py), rather than a bare "dropped"
            from brain.intention_history import mark
            for i in intentions[20:]:
                mark(c, world, i.get("type"), "dropped", "crowded out by more pressing wants",
                     target=i.get("target_id") or i.get("child_id"))


# =========================================================
# PROCESS AI DECISION
# =========================================================

def process_decision(

    c,

    world,

    decision,

    available_actions=None
):

    from systems.action_validator import (
        validate_action
    )

    from systems.action_router import (
        route_action
    )

    # =====================================
    # THOUGHT
    # =====================================

    # The AI couldn't answer for them (systems/ai_blackout.py): no stand-in decision -- they can't think straight.
    from systems import ai_blackout
    _why = str(((decision or {}).get("action") or {}).get("reason") or "")
    if ((decision or {}).get("action") or {}).get("fallback") and "cancelled to make room" in _why:
        # the gate cancelled their call for a more urgent one (llm/llm_gate.py): not the AI failing them -- no blackout;
        # they just think again shortly -- and after a couple of those, at the front of the queue (see llm_priority)
        c["_decision_cancels"] = c.get("_decision_cancels", 0) + 1
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "idle", delay=5)
    elif ((decision or {}).get("action") or {}).get("fallback") and not decision["action"].get("blackout"):
        decision = ai_blackout.decision(c, world, why=decision["action"].get("reason"))
    elif not ((decision or {}).get("action") or {}).get("fallback"):
        ai_blackout.on_success(c, world)
        c.pop("_decision_cancels", None)

    c["last_thought"] = (
        decision.get(
            "thought"
        )
    )

    # brain/llm_brain.py::_to_legacy_decision() maps the envelope's
    # "narration" straight into decision["thought"] unchanged -- the plan
    # for the Round 7 envelope called for narration to also land in its
    # own c["last_narration"] (for a future narration-feed UI, distinct
    # from last_thought's other historical readers) but that half of the
    # wiring was never actually added. Same source value today; kept as
    # its own field since the two are conceptually separate.
    c["last_narration"] = c["last_thought"]

    # =====================================
    # REFLECTION
    # =====================================

    c["last_reflection"] = (
        decision.get(
            "reflection"
        )
    )

    # =====================================
    # INTENTION
    # =====================================

    intention = decision.get(
        "intention"
    )

    if decision.get("then_steps"):
        # The THEN line, one intention per step ("play with Kathleen, then apologize to Dad" is
        # two) -- brain/plans.py.
        from brain.plans import intentions_from_plan
        for planned in intentions_from_plan(c, world, decision["then_steps"]):
            store_intention(c, planned, world)

    elif intention:

        store_intention(
            c,
            intention,
            world
        )

    # =====================================
    # MEMORY
    # =====================================

    # A thought is had once: a repeat isn't stored again -- the character notices
    # they can't think of anything else and their focus gets more pressing
    # (systems/thought_repeat.py).
    from systems.thought_repeat import handle_thought

    if decision.get("thought") and handle_thought(c, world, decision["thought"]):

        store_memory(

            c,

            text=decision[
                "thought"
            ],

            tags=[
                "thought"
            ],

            importance=0.3,

            tick=world.get("tick", 0),

            source="internal"
        )

    # =====================================
    # ACTION + SPEECH  (via action router)
    # =====================================

    action = decision.get("action")
    speech = decision.get("speech")

    if action:

        # Resolve action["target_description"] -> action["target"] against
        # the real candidate ids, if the envelope set one and didn't
        # already supply a target — see brain/action_resolver.py. On
        # failure this clears `action` (falling through to the `elif
        # speech:` below, same as the LLM having given no action at all —
        # a target that couldn't be resolved must not also silently
        # swallow a real utterance).
        if available_actions is not None:
            from brain.action_resolver import resolve_and_apply
            was = action.get("type")
            if not resolve_and_apply(c, world, action, available_actions):
                action = None
            elif was == "interact" and action.get("type") == "socialize":
                # "use" a person became talking to them: the stand-in thought said "I use <name>."
                if str(c.get("last_thought") or "").startswith("I use "):
                    who = ((world.get("characters") or {}).get(action.get("target")) or {}).get("name") or "them"
                    c["last_thought"] = f"I go over to talk to {who}."

        # brain/llm_brain.py::_to_legacy_decision() gives speech the same
        # target_description as the action when they're plausibly the
        # same person (speak/socialize/phone_*), rather than resolving it
        # a second time — reuse the action's already-resolved target here.
        if action and speech and not speech.get("target") and speech.get("target_description") and action.get("target"):
            speech["target"] = action["target"]

    # Confirmed live bug: dialogue narrated mid some OTHER activity (the
    # chosen action isn't speak-like at all, e.g. "eat" while chatting)
    # never got a target through the bridge above -- speech["target"]
    # stayed None forever, and action_router.py::apply_speech()'s entire
    # conversation-threading block (a real conversation object, waking
    # the listener specifically, scheduling their reply) is gated on a
    # resolved target. Independently resolve speech's own
    # target_description here (llm_brain.py may have pulled a name
    # straight out of the narration when nothing else supplied one) --
    # apply_speech() itself still falls back further, to whoever's
    # simply nearest, when even this finds nobody real to match.
    if speech and not speech.get("target") and speech.get("target_description") and available_actions is not None:
        from brain.action_resolver import resolve_target
        result = resolve_target(c, world, "speak", speech["target_description"], available_actions)
        if result["id"] is not None:
            speech["target"] = result["id"]

    if speech:
        _direct_speech(c, world, speech)

    if action:

        valid = validate_action(
            c,
            world,
            action
        )

        from systems.activity_guard import defer_reason
        deferred = defer_reason(c, world, action) if valid else None
        if deferred:
            # The answer arrived after they had already started something they have to finish (systems/activity_guard.py): it
            # does not cut that short. Anything they said still goes through.
            from systems.activity_trace import note
            note(c.get("activity"), world, "kept going", reason=deferred)
            if speech:
                from systems.action_router import apply_speech
                apply_speech(c, world, speech)
        elif valid:

            # A decision to do something else replaces what they are doing ON PURPOSE: the running activity is ended
            # properly first (systems/occupancy.py::switching), never just written over.
            reason = (f"they chose to {str(action.get('type')).replace('_', ' ')}"
                      + (f" ({action['reason']})" if action.get("reason") else ""))
            from systems.occupancy import switching
            with switching(c, reason):
                route_action(
                    c,
                    world,
                    action,
                    speech,
                    definitions=world.get("definitions", {}),
                    available_actions=available_actions
                )
            try:                                     # on the phone / computer: what they're doing on it (inspector)
                from systems.screen_activity import after_route as _screen_after
                _screen_after(c, world, action)
            except Exception as exc:                 # noqa: BLE001
                print(f"[agent_loop] screen activity: {exc!r}")

            # route_action() above scaffolds c["activity"] for activity-style
            # action types (eat, sleep, work, ...) via _scaffold()/start_activity().
            # Process that scaffolded activity's first tick immediately rather
            # than waiting a full tick — but read it back off c, not the raw
            # LLM `action` dict, which never has the "phase"/"duration"/etc.
            # fields execute_activity() requires and isn't itself an activity.
            # Some action types (hug, confront, propose_chore, ...) don't set
            # c["activity"] at all, hence the truthiness guard.
            if action.get("type") not in (
                "speak", "socialize", "move",
                "interact", "wait", "call", "text",
            ) and c.get("activity"):
                execute_activity(
                    c,
                    world,
                    c["activity"]
                )

        else:

            c["last_invalid_action"] = action

            if speech:
                from systems.action_router import apply_speech
                apply_speech(c, world, speech)

    elif speech:
        # LLM wants to speak but gave no action (or its target failed to
        # resolve, see above)
        from systems.action_router import apply_speech
        apply_speech(c, world, speech)

# =========================================================
# POST UPDATE
# =========================================================

def post_update(

    c,

    world
):

    update_story_arc(c)


# =========================================================
# MAIN AGENT TICK
# =========================================================

def update_agent(

    c,

    world
):

    from systems.reflection import (
        process_reflections
    )

    # The character heals its own missing fields when it is updated (systems/schema_defaults.py) -- no longer a pass
    # over everyone on every step.
    from systems.schema_defaults import ensure_character_defaults
    ensure_character_defaults(c, world=world)
    from systems.meters import refresh as _meters          # joy, boredom, loneliness...: up to date (systems/meters.py)
    _meters(c, world)
    # which model profile this character's calls go to (llm/provider.py) -- their own choice, the profiles file, the default
    from llm.provider import resolve_character as _llm_profile
    _llm_profile(c)
    # a doorbell message for someone is moot once the visitor has gone, come in, or it's been half an hour
    from systems.doorbell import settle_relay_intentions
    settle_relay_intentions(c, world)
    # a decision request that has timed out, or was lost with an earlier run of the process, is cleared here -- not only
    # once they get as far as the cognition gate: someone mid-activity could stay "thinking" (unable to answer anyone,
    # and blocking any new decision) on a request that would never come back
    from brain.cognition_actor import is_waiting as _is_waiting
    _is_waiting(c, world)
    # the character's own periodic work (core/flow.py PERCHAR jobs: what a sweep over everyone used to do for them)
    from core.flow import run_perchar
    run_perchar(c, world)

    # =====================================
    # OFFGRID
    # =====================================

    _prof.mark("agent:update_offgrid")
    update_offgrid(

        c,

        world
    )

    _prof.mark("agent:if_L645")
    if c.get("off_grid") and c.get("activity"):
        # Whoever is away can't also be mid-activity at home; nothing else ever
        # progresses or clears it while they're off-grid.
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world, reason="they went off-grid")

    # Needs don't move while off-grid or on a trip: catch the body up under the regime that
    # just ended before this character stops being updated (systems/body_lazy.py).
    from systems.body_lazy import tick_check as _body_tick_check_early
    _prof.mark("agent:_body_tick_check_early")
    _body_tick_check_early(c, world)

    # Arm / re-arm this character's step timeout (systems/step_timeouts.py) -- before the early return below, so a
    # frozen trip leg (waiting for the bus, driving) has one too.
    from systems.step_timeouts import note_step
    _prof.mark("agent:note_step")
    note_step(c, world)

    # Which room they are in now (systems/room_assignment.py) -- it used to be set only at spawn.
    from systems.room_assignment import refresh_character_room
    refresh_character_room(c, world)
    # ... and whether that makes them a guest in someone else's home (systems/guests.py).
    from systems.guests import track as track_guest
    track_guest(c, world)
    # A walk to a thing that has just ended: do what they went there for, or say they got there (systems/move_purpose.py).
    from systems.move_purpose import check_arrival
    check_arrival(c, world)

    _prof.mark("agent:if_L656")
    if c.get(
        "off_grid"
    ) or c.get(
        "travel_state"
    ) in TRAVEL_FROZEN_STATES:
        return

    from systems.idle_quirks import advance_idle_quirk
    _prof.mark("agent:advance_idle_quirk")
    advance_idle_quirk(c, world)

    # =====================================
    # INTERNAL STATE
    # =====================================

    _prof.mark("agent:update_internal_state")
    update_internal_state(

        c,

        world
    )

    # =====================================
    # PERSISTENT DESIRES
    # =====================================

    _prof.mark("agent:update_desires")
    update_desires(
    c,
    world
    )

    from brain.intentions import check_intention_deadlines
    _prof.mark("agent:check_intention_deadlines")
    check_intention_deadlines(c, world)

    # =====================================
    # EXPECTATIONS
    # =====================================

    _prof.mark("agent:update_expectations")
    update_expectations(
        c,
        world
    )

    # =====================================
    # CONVENIENCE / STABILITY
    # =====================================

    _prof.mark("agent:update_convenience")
    update_convenience(
        c,
        world
    )

    # =====================================
    # WHEREABOUTS -- ask a regular contact of whoever c is trying to
    # reach, and deliver any relay message c is carrying (see
    # systems/whereabouts.py). Relies on c["perception"] already being
    # populated this tick (perception runs earlier in this same loop).
    # =====================================

    from systems.whereabouts import check_ask_whereabouts, deliver_pending_relays
    _prof.mark("agent:deliver_pending_relays")
    deliver_pending_relays(c, world)
    _prof.mark("agent:check_ask_whereabouts")
    check_ask_whereabouts(c, world)

    # A child who watched grown-ups argue wants to know why -- see
    # systems/child_cognition.py. No-op for everyone else.
    from systems.child_cognition import update_child_cognition
    _prof.mark("agent:update_child_cognition")
    update_child_cognition(c, world)


    # =====================================
    # REFLECTIONS
    # =====================================

    _prof.mark("agent:process_reflections")
    process_reflections(

        c,

        world
    )

    # =====================================
    # SOCIAL INTENTIONS
    # =====================================

    _prof.mark("agent:update_social_intentions")
    update_social_intentions(

        c,

        world
    )

    # =====================================
    # ECONOMY
    # =====================================

    _prof.mark("agent:update_economy")
    update_economy(

        c,

        world
    )

    # =====================================
    # SCHEDULES
    # =====================================

    _prof.mark("agent:update_schedule_runtime")
    update_schedule_runtime(

        c,

        world
    )

    # =====================================
    # CLEAN / SORT INTENTIONS
    # =====================================

    _prof.mark("agent:clean_intentions")
    clean_intentions(c)

    # Boost priorities for activities the character habitually does at this hour
    from systems.habits import apply_habit_bias_to_intentions
    _prof.mark("agent:apply_habit_bias_to_intentions")
    apply_habit_bias_to_intentions(c, world)

    _prof.mark("agent:sort_intentions")
    sort_intentions(c)
    # what became of the intentions that went away (brain/intention_history.py: the inspector lists them)
    from brain.intention_history import track as _track_intentions
    _track_intentions(c, world)
    # any change to their personality traits, whoever made it (systems/personality_profile.py: the trait log)
    from systems.personality_profile import track as _track_traits
    _track_traits(c, world)

    # =====================================
    # SITUATION SELECTION (brain/situations/) -- deterministic, no LLM.
    # Per the user's explicit ask: decide *what deserves attention* as its
    # own cheap, explainable step, separate from the LLM later deciding
    # *what to do about it*. Runs every tick (candidates are just
    # c["active_intentions"], already maintained above) so
    # c["selected_situation"] is always current by the time a real
    # think() call actually happens; context_builder.py reads it to
    # foreground the winning situation(s) in what the LLM is shown,
    # instead of just a flat top-6 priority list with no explicit "this
    # one" framing.
    # =====================================

    # select_situation() is NOT run here any more: its only reader is the prompt built for a
    # decision, so it is computed lazily in brain/context_builder.py::build_context (the
    # moment it is needed). Running it every tick also recorded a "selection" into
    # c["_situation_history"] every tick -- a 40-entry window, so the novelty/cooldown
    # scoring only ever saw the last 40 TICKS and penalised whatever had just been chosen
    # for being chosen. Recorded once per decision it now covers the last 40 decisions,
    # which is what the cooldowns (5-60 minutes) were written for.

    # =====================================
    # ITEM KNOWLEDGE DECAY
    # =====================================

    _prof.mark("agent:update_item_knowledge")
    update_item_knowledge(c, world)

    # =====================================
    # ACTIVE ACTIVITY
    # =====================================

    _prof.mark("agent:if_L829")
    if c.get("activity"):

        # An activity's own "walking" phase (activities.py::execute_activity)
        # only ever checks is_moving to decide whether the character has
        # arrived -- it never itself advances position. update_character_
        # movement() is what flips is_moving to False on arrival.
        #
        # Confirmed live bug (player report: a character mid-walk to the
        # kitchen frozen in place for well over a minute, moving only in
        # occasional bursts): this used to call update_character_movement()
        # right here -- meaning actual position interpolation, pure CPU-
        # bound math with no LLM/network call involved, only ever
        # happened when THIS character's own update_agent() call (run on
        # sim_loop.py's per-character worker-thread pool, sharing the GIL
        # with however many OTHER characters are mid-LLM-call that same
        # tick) actually got its turn within the pool's bounded per-tick
        # wait budget. A character who was otherwise idle computationally
        # but just happened to share a busy tick with someone else's slow
        # think() call got their walk stalled for no reason connected to
        # their own state at all. Movement is now applied once, up front,
        # for every is_moving character, directly in sim_loop.py's main
        # tick() -- before any per-character dispatch -- so it can never
        # be delayed by another character's unrelated LLM latency. By the
        # time this function runs, is_moving already reflects this same
        # tick's movement, so there is nothing left to do here.

        # Check whether an urgent body need should interrupt a queued hobby.
        # Only activities in queues flagged "interruptible" can be suspended;
        # survival activities (sleep, toilet, eat) always run to completion.
        urgent = _check_urgent_interruption(c)
        act_type = (c["activity"] or {}).get("type", "")

        # Confirmed live bug (real player report): sleep had NO way to be
        # interrupted by anything, including a genuine bathroom emergency
        # -- bladder/bowels intentions are flagged "interrupts": True by
        # body_intentions.py, but that flag was never actually read
        # anywhere in the codebase. Per the user's explicit ask, this is
        # the one real physical-urgency exception to "survival activities
        # always run to completion" above: sleep specifically (not eat/
        # use_toilet themselves -- no need to interrupt a bathroom trip
        # for a bathroom need) yields to a genuinely urgent bladder/bowels
        # need, remembers to resume afterward (see activities.py's
        # use_toilet completion hook), and falls through to this same
        # tick's normal flow so the freshly-highest-priority use_toilet
        # intention gets picked up immediately instead of waiting a tick.
        # Confirmed live bug (real player report): work never actually
        # took priority over anything -- maybe_go_offgrid() (offgrid.py)
        # can only ever fire once c["activity"] is already empty (this
        # whole block returns early otherwise), so a character mid-way
        # through some discretionary activity (a hobby, chores, leisure)
        # when their real scheduled shift started just... didn't go,
        # every time, with no real diagnosis of why beyond a vague
        # end-of-day catch-all. Per the user's explicit ask: work is a
        # real commitment and should interrupt a merely discretionary
        # activity -- but NOT the same protected survival activities
        # sleep already isn't interrupted for (using the toilet, eating,
        # or sleeping itself -- consistent with "only pee/being woken/
        # noise interrupts sleep" from the bathroom-urgency branch below).
        _PROTECTED_FOR_WORK = ("sleep", "use_toilet", "use_toilet_bowels", "eat")
        BEDTIME_WRAP_UP_S = 15 * 60
        _KEPT_AT_BEDTIME = _PROTECTED_FOR_WORK + ("take_shower", "take_bath", "brush_teeth", "wash_hands", "vomit", "nap", "take_nap")
        from systems.bedtime import wants_bed
        from systems.offgrid import school_starting_now
        from systems.exhaustion import should_wake_for_duty
        school_starting = school_starting_now(c, world)
        from systems.offgrid import _work_block_starting_now
        work_starting = c.get("employed") and _work_block_starting_now(c, world)

        # A character's own set_phone_alarm_clock (action_router.py) --
        # the one real way to defend a scheduled commitment against
        # oversleeping, since sleep's own duration (activities.py::
        # compute_duration_ticks) is driven purely by fatigue, never by
        # the clock or the character's schedule. Recurring by design (no
        # disarm) -- a real alarm clock keeps going off at the same time
        # every day until reset to a different time.
        #
        # Per the user's explicit ask: waking to an alarm isn't a sure
        # thing -- a real chance/risk roll (reduced for "deep_sleeper"),
        # rechecked every ~10 minutes with rising odds rather than a
        # single pass/fail, mirrors how a real alarm keeps going off/
        # snoozing rather than ringing exactly once. Bounded to a real
        # cap (ALARM_SNOOZE_MAX_ATTEMPTS) so a persistent failure doesn't
        # recheck forever -- past that, sleep just runs to its own
        # natural end, same as if no alarm had been set at all.
        ALARM_WAKE_BASE_CHANCE = 0.85
        ALARM_WAKE_ATTEMPT_BONUS = 0.15
        ALARM_SNOOZE_RECHECK_MINUTES = 10
        ALARM_SNOOZE_MAX_ATTEMPTS = 8

        alarm = c.get("phone_alarm")
        now_minute = world.get("calendar", {}).get("minute_of_day", -1)
        snooze = c.get("_alarm_snooze")
        # The minutes that matter while asleep are known: the alarm's and a snooze's recheck (brain/agent_wake.py).
        from systems.work_attendance import work_alarm_minute, next_work_alarm_minute
        work_alarm = work_alarm_minute(c, world) if act_type == "sleep" else None   # everyone with a job has one
        if act_type == "sleep":
            from brain import agent_wake
            if alarm and alarm.get("minute_of_day") is not None and not snooze:
                agent_wake.wake_at_minute(c, world, alarm["minute_of_day"], "alarm")
            if not snooze:
                nxt = next_work_alarm_minute(c, world)
                if nxt is not None:
                    agent_wake.wake_at_minute(c, world, nxt, "work_alarm")
            if snooze and snooze.get("next_check_minute") is not None:
                agent_wake.wake_at_minute(c, world, snooze["next_check_minute"], "alarm_snooze")
        _bed_cooldown_end = c.get("_bedtime_interrupt_tick", -10 ** 9) + 600
        if world.get("tick", 0) < _bed_cooldown_end:
            from brain import agent_wake
            agent_wake.wake_at(c, world, agent_wake.at_tick(world, _bed_cooldown_end), "bedtime_cooldown")
        alarm_ringing = act_type == "sleep" and not snooze and (
            (alarm and alarm.get("minute_of_day") == now_minute) or work_alarm == now_minute)
        alarm_rechecking = act_type == "sleep" and snooze and snooze.get("next_check_minute") == now_minute

        if alarm_ringing or alarm_rechecking:
            attempts = snooze.get("attempts", 0) if snooze else 0
            wake_chance = min(1.0, ALARM_WAKE_BASE_CHANCE + attempts * ALARM_WAKE_ATTEMPT_BONUS)
            if "deep_sleeper" in (c.get("physical_traits") or []):
                wake_chance = max(0.05, wake_chance - 0.40)

            if random.random() < wake_chance:
                c.pop("_alarm_snooze", None)
                from systems.occupancy import interrupt_activity
                from systems.reactions import trigger_reaction
                interrupt_activity(c, world, reason="their alarm went off")
                try:
                    trigger_reaction(c, world, "surprise", tick=world.get("tick", 0))
                except Exception:
                    pass
            else:
                attempts += 1
                if attempts >= ALARM_SNOOZE_MAX_ATTEMPTS:
                    c.pop("_alarm_snooze", None)  # gives up -- sleeps on naturally
                else:
                    c["_alarm_snooze"] = {
                        "attempts": attempts,
                        "next_check_minute": (now_minute + ALARM_SNOOZE_RECHECK_MINUTES) % 1440,
                    }
        elif act_type == "sleep" and urgent in ("urgent_bladder", "urgent_bowels"):
            # Confirmed live bug (real player report + live data: bowels
            # stuck frozen at exactly 100 forever, phase_started_tick
            # matching "now" on every single check): merely interrupting
            # and falling through to the normal intention-resolution loop
            # was NOT enough -- sleep's own "exhausted" intention (up to
            # priority 98) actually OUTRANKS the bathroom intention
            # (bladder/bowels_urgent, priority 95), both being "survival"
            # category, so the very next selection just picked sleep
            # right back up before the character ever took a single step
            # toward the toilet -- an infinite interrupt/re-sleep loop
            # that never once actually resolved the real need. Directly
            # starting the bathroom trip here, rather than trusting
            # priority ordering to sort it out, is what actually gets
            # them there.
            c["_resume_sleep_after_bathroom"] = True
            from systems.pause_log import note as _pnote
            _pnote(c, world, "sleep", "paused", "needed the toilet")
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="they needed the toilet urgently")
            start_activity(c, world, "use_toilet")
        elif act_type in ("sleep", "nap") and _starving_in_bed(c, world):
            # Starving or parched while asleep (live 2026-11-23: Daniel and Rachel slept 8 hours of the afternoon off a
            # sleep debt at hunger 100): they get up for food or a drink. For a while their own sleep intentions stand
            # aside (the loop below), or the higher-priority "sleep" would put them straight back to bed -- the same trap
            # as the bathroom case above.
            c["_up_for_food_until"] = world.get("tick", 0) + UP_FOR_FOOD_TICKS
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="they woke up starving" if (c.get("body") or {}).get("hunger", 0) >= 97
                               else "they woke up parched")
        elif act_type in ("sleep", "nap") and should_wake_for_duty(c, world):
            # A hungry child is waiting for them and nobody has taken it over: they are got up (groggy and short-tempered -- it
            # shows as strain, systems/exhaustion.py).
            c["_duty_wake_tick"] = world.get("tick", 0)
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="a hungry child was waiting and nobody had taken over")
        elif school_starting and act_type not in ("use_toilet", "use_toilet_bowels", "eat"):
            # The school bell: a child still asleep (or busy with anything but the bathroom or breakfast) is got up and sent
            # on their way -- the next step of this same tick lets maybe_go_offgrid() dispatch the school day.
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="the school bell: time to go")
        elif (act_type not in _KEPT_AT_BEDTIME and world.get("tick", 0) - c.get("_bedtime_interrupt_tick", -10 ** 9) >= 600
              and wants_bed(c, world)):
            # Bedtime before a work or school day (systems/bedtime.py): whatever discretionary thing is running is
            # WRAPPED UP, not cut off -- it gets at most BEDTIME_WRAP_UP_S more, then the "bedtime" sleep intention gets
            # its turn in between (the user, 2026-12-15: "a bedtime check will interrupt ongoing activity? such things
            # should happen in between"). Before: interrupted on the spot -- a child's "go to bed" (interact | bed) and
            # a one-minute look in the drawer alike. Still: an 8-hour "work" session at home at 1 a.m. ends soon.
            c["_bedtime_interrupt_tick"] = world.get("tick", 0)
            act = c["activity"] or {}
            if (act.get("interaction") or "") not in ("sleep", "nap", "take_nap", "lie_down"):
                if act.get("phase") == "using":
                    elapsed = world.get("tick", 0) - (act.get("phase_started_tick") or world.get("tick", 0))
                    left = (act.get("duration") or 10 ** 9) - elapsed
                    if left > BEDTIME_WRAP_UP_S:
                        act["duration"] = elapsed + BEDTIME_WRAP_UP_S
                        from systems.activity_trace import note
                        note(act, world, "wrapping up", reason="bedtime: an early start tomorrow")
                # still on the way there (a glass of water, the toilet): let them get there and do it -- bed comes after
                # (live 2026-12-15: Margaret's walk to the sink was called off and she stood thirsty in the kitchen)
        elif work_starting and act_type not in _PROTECTED_FOR_WORK:
            c.pop("_last_work_miss_reason", None)
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason="their shift was starting")
            # Fall through: no activity now, this same tick's normal flow
            # below will let maybe_go_offgrid() actually dispatch the shift.
        elif work_starting and act_type in _PROTECTED_FOR_WORK:
            # A real, precise reason -- snapshotted at the EXACT tick their
            # shift was due to start, not whatever they happen to be doing
            # at the once-a-day expectation-miss check (see systems/
            # expectations.py::_diagnose_miss_reason(), which now reads
            # this first for a go_to_work miss specifically).
            c["_last_work_miss_reason"] = f"you were {act_type.replace('_', ' ')}"
            execute_activity(c, world, c["activity"])
            return
        elif urgent and (c.get("activity") or {}).get("filler"):
            # passing the time (systems/idle_filler.py) gives way at once to a body need
            from systems.occupancy import interrupt_activity
            interrupt_activity(c, world, reason=f"{urgent.replace('_', ' ')}: that comes first")
        elif urgent and c.get("activity_queue"):
            from systems.hobby_requirements import HOBBY_REQUIREMENTS
            hobby_params = c.get("_active_hobby_params", {})
            hobby_name   = hobby_params.get("hobby", "")
            interruptible = HOBBY_REQUIREMENTS.get(hobby_name, {}).get("interruptible", False)
            if interruptible:
                suspend_activity_queue(c, world, reason=urgent)
                # Fall through: no activity now, agent loop will address the urgent need
            else:
                execute_activity(c, world, c["activity"])
                return
        else:
            execute_activity(c, world, c["activity"])
            # Spoken to in the middle of something light (chatting, sitting, watching TV): they
            # keep at it, but get to decide how to answer -- LISTENING_ACTIVITIES below.
            if c.get("activity") and _spoken_to_while_busy(c, world, act_type):
                _think_now(c, world)
            return

    # =====================================
    # MOVEMENT
    # =====================================
    # If still walking a previously-planned route, let it continue and
    # skip evaluating new intentions / calling the LLM this tick.
    #
    # update_character_movement() itself now runs once, up front, for
    # every is_moving character directly in sim_loop.py's main tick() --
    # see the matching comment on this function's activity branch above
    # for why -- so by this point in the tick, is_moving/pushing_prop_id
    # already reflect the outcome of this tick's movement. A pusher (see
    # update_character_movement's own pushing_prop_id short-circuit)
    # always counts as "still moving" here even though it doesn't drive
    # is_moving itself -- it's attached to the dragger, not walking its
    # own route.
    _prof.mark("agent:if_L1006")
    if (c.get("is_moving") or c.get("pushing_prop_id")
            or c.get("travel_state") in TRAVEL_WALKING_STATES):
        # Spoken to on the way somewhere: they can answer while they walk.
        from brain.cognition_scheduler import spoken_to_due
        if spoken_to_due(c, world):
            _think_now(c, world)
        return

    # A breakdown (systems/worry_breakdown.py): their own intentions are suspended and nobody asks their model what
    # to do; only a survival need can still take over. The episode's own beats run from the minute job.
    from systems.worry_breakdown import in_breakdown, survival_only
    if in_breakdown(c):
        survival_only(c, world)
        return

    # Someone is talking to them: they decide how to answer before their own errands (a drink, a snack) take them off
    # somewhere.
    from brain.cognition_scheduler import spoken_to_due
    if spoken_to_due(c, world):
        _think_now(c, world)
        return

    # Their own judgment before the next autopilot errand. Live (2026-11-23): the loop below starts the next intention
    # (feed the kids, a drink, a chore) and returns before the cognition gate, so anyone with something on their list
    # never thought: 44 model requests in 3,485 ticks for 11 characters, Anthony not once in 18,000 ticks while it
    # cooked for a child who was at school, and only 3 of 20 conversations answered.
    # Someone is waiting for their answer: their own errands wait a moment (systems/conversation_health.py -- live
    # 2026-11-25, listeners walked off to their chores and the conversation ended "left", or went one-sided).
    from systems.conversation_health import owes_answer
    from brain.cognition_scheduler import _urgent_need as _urgent
    if not _urgent(c) and owes_answer(world, c):
        _think_now(c, world)
        return
    if _think_overdue(c, world):
        _think_now(c, world)
        from brain.cognition_actor import is_waiting as _is_waiting
        if _is_waiting(c, world):
            return
    elif _holding_for_decision(c, world):
        return

    # =====================================
    # EXECUTE SOCIAL / BODY INTENTIONS
    # =====================================

    # A survival/health need that resolved to something but couldn't actually be
    # started (no food and no way to get any, ...) is BLOCKED, not done: nothing
    # lower down -- chores, leisure -- may autopilot in its place, because that
    # returns before the character ever gets to think and they'd keep doing
    # busywork while starving. Falling through lets their own judgment handle it.
    blocked_urgent = False
    from systems.todo import tier as _todo_tier, has_pressing as _has_pressing
    pressing_open = _has_pressing(c)

    for intention in c.get(
        "active_intentions",
        []
    ):

        if blocked_urgent and intention.get("category") in ("chores", "leisure", "identity"):
            continue
        if intention.get("type") in _SLEEP_INTENTIONS and world.get("tick", 0) < (c.get("_up_for_food_until") or 0):
            continue                       # up for food or a drink (_starving_in_bed): back to bed once that's done
        if pressing_open and _todo_tier(intention) == "when_free":
            continue                       # for when there is time: not while something pressing is still open

        # A child who is away (at school, out, in another building) can't be fed or reminded: the duty waits until they're
        # back. Live (2026-11-23): the Feed the Kids plan had Anthony cooking, eating and washing up for Christopher, who
        # was at school.
        if intention.get("child_id") and str(intention.get("type", "")).startswith(("feed_child_", "remind_child_")):
            _kid = world.get("characters", {}).get(intention["child_id"])
            if _kid and (_kid.get("off_grid") or _kid.get("building_id") != c.get("building_id")):
                continue

        # Feeding or reminding a child: done directly (systems/child_care.py::tend_child), not left to the model's choice
        from brain.actionplans.runner import live_intention_for as _live_for
        if (intention.get("child_id") and str(intention.get("type", "")).startswith(("feed_child_", "remind_child_"))
                and not _live_for(world, intention.get("type"))):          # Feed the Kids live: its plans get food ready
            from systems.child_care import tend_child
            if tend_child(c, world, intention):
                return
            continue

        # A LIVE intention (brain/actionplans: Reduce Hunger, ...) has taken over this intention type: its ActionPlans decide,
        # step by step, with gates and fallbacks -- not resolve_strategy's if-chain.
        from brain.actionplans.runner import autopilot as _plans_autopilot
        _plan = _plans_autopilot(c, world, intention)
        if _plan == "started":
            c["current_intention"] = intention
            return
        if _plan == "busy":
            if intention.get("category") in ("survival", "health"):
                from brain.cognition_scheduler import _urgent_need
                if _urgent_need(c):
                    # a plan for an urgent need that isn't getting anywhere: no chores in its place (Anthony, hunger
                    # 100, dusting over and over while his hunger plan sat "busy" -- live 2026-11-23)
                    blocked_urgent = True
            continue

        activity_type = resolve_strategy(
            c,
            world,
            intention
        )

        if not activity_type:
            if intention.get("type") == "eat_food":
                blocked_urgent = True       # nothing to eat and no way to get any: their own judgment, not busywork
            continue

        started = start_activity(
            c,
            world,
            activity_type
        )

        if not started and intention.get("category") in ("survival", "health"):
            blocked_urgent = True

        if started:

            c["current_intention"] = (
                intention
            )

            return

    # =====================================
    # COGNITION GATE
    # =====================================
    # Only call the LLM if there's actually something to decide — an idle
    # cadence interval elapsed, an urgent body need just crossed threshold,
    # or an event (perception/activity/speech) woke this character. See
    # brain/cognition_scheduler.py for why this replaced calling think()
    # on every single tick.

    _think_now(c, world)



# Woken by hunger or thirst: how long their sleep intentions stand aside, and how often it may happen.
UP_FOR_FOOD_TICKS = 1200
_SLEEP_INTENTIONS = {"sleep", "take_nap", "nap", "bedtime"}


def _starving_in_bed(c, world):
    """Asleep at hunger 97+ or hydration 10-, and not woken for this in the last UP_FOR_FOOD_TICKS * 2."""
    body = c.get("body") or {}
    if body.get("hunger", 0) < 97 and body.get("hydration", 100) > 10:
        return False
    return world.get("tick", 0) - (c.get("_up_for_food_until") or -10 ** 9) >= UP_FOR_FOOD_TICKS


# A wake that isn't just the clock or the end of an activity: something happened that they should get to think about.
_ROUTINE_WAKES = {None, "idle", "heartbeat", "activity_finished", "schedule_block"}
# Ten sim-minutes on autopilot is enough: they get to think even with nothing new going on.
THINK_STARVED_TICKS = 600
# While their decision is with the model the autopilot holds off this long, so it doesn't start an errand the decision
# then cancels. Short: a slow model (or a hung call, up to REQUEST_TIMEOUT_SECONDS) mustn't leave them standing about.
DECISION_HOLD_TICKS = 45


def _think_overdue(c, world):
    """Due to think (next_think_tick reached), and either woken by something that happened or on autopilot for
    THINK_STARVED_TICKS. An urgent body need is left to the autopilot -- that's what it is quickest at -- unless
    they have gone THINK_STARVED_TICKS without thinking anyway."""
    cog = c.get("cognition") or {}
    tick = world.get("tick", 0)
    if tick < cog.get("next_think_tick", 0):
        return False
    from brain.cognition_actor import pending
    if pending(c):
        return False
    starved = tick - cog.get("last_think_tick", -10 ** 9) >= THINK_STARVED_TICKS
    from brain.cognition_scheduler import _urgent_need
    if _urgent_need(c):
        # the autopilot is quickest at a body need -- unless it hasn't sorted it out in ten minutes either
        return starved
    if cog.get("wake_reason") not in _ROUTINE_WAKES:
        return True
    return starved


def _holding_for_decision(c, world):
    """Their decision was asked for moments ago and hasn't come back: don't start an errand in the meantime."""
    from brain.cognition_actor import pending, is_waiting
    p = pending(c)
    if not p or not is_waiting(c, world):
        return False
    from brain.cognition_scheduler import _urgent_need
    if _urgent_need(c):
        return False
    return world.get("tick", 0) - p.get("tick", 0) < DECISION_HOLD_TICKS

# Activities a character can be talked to in the middle of: they keep doing it, but hearing someone
# speak to them lets them decide what to say (systems/conversation_floor.py gives a listener 3 ticks to
# start responding). Everything else -- sleep, the toilet, a shower, eating, work, chores -- still runs
# to the end first, as before. Live (2026-11-01): two children "socializing" with each other could
# never answer each other -- every line was "ignored" and every conversation died after one line.
LISTENING_ACTIVITIES = {
    "socialize", "speak", "wait", "sit_and_relax", "watch_tv", "watch_movie", "listen_to_music", "read_newspaper",
    "browse_news", "hangout", "meditate", "daydream", "reflect", "make_drawing",
    "lie_down",            # lying awake (in bed, on the sofa): talks without getting up (systems/stance.py)
}
SPOKEN_TO_WAKES = {"heard_speech", "floor_unnoticed", "floor_unanswered", "door_signal"}
# asleep, in the shower or bath, on the toilet: no answering from there
CANT_HEAR_ACTIVITIES = {"sleep", "nap", "take_nap", "take_shower", "take_bath", "use_toilet", "use_toilet_bowels", "vomit"}


def _spoken_to_while_busy(c, world, act_type):
    """In a listening activity, and due to think because someone spoke to them."""
    # Live (2026-11-21): only LISTENING_ACTIVITIES could answer, so a listener dusting (Alexander), eating or washing up
    # never thought while Christopher talked to him -- 93 of 99 conversations in a morning were one line nobody answered.
    # Now anyone can answer while carrying on, except where they can't hear or answer (CANT_HEAR_ACTIVITIES:
    # cpl/lifecycle.py makes those conversations end "unavailable").
    from brain.cognition_scheduler import spoken_to_due
    if act_type in CANT_HEAR_ACTIVITIES:
        return False
    return spoken_to_due(c, world)


def _think_now(c, world):
    """The cognition gate and the model request: everything update_agent() does once nothing else has
    claimed the tick. Also called mid-activity for a character who was spoken to (LISTENING_ACTIVITIES)."""
    # A decision already with the model (brain/cognition_actor.py): the character carries on
    # living -- everything above this point still ran -- but doesn't ask again.
    from brain.cognition_actor import is_waiting, request_decision
    _prof.mark("agent:if_L1069")
    if is_waiting(c, world):
        return

    _prof.mark("agent:should_think")
    wake_reason = should_think(c, world)

    _prof.mark("agent:if_L1074")
    if not wake_reason:
        return

    # A genuinely idle moment -- rolled here, before EITHER the middleware or
    # the built-in think() below ever sees it, so roaming/checking the door/
    # pausing at a window is real base behavior, not something either brain
    # has to remember to offer. See systems/idle_quirks.py.
    _prof.mark("agent:if_L1081")
    if wake_reason == "idle":
        from systems.idle_quirks import maybe_delay_or_quirk
        from systems.unresolved import has_unresolved
        # wandering the house or checking the door because the dice said so: only for someone with nothing open (systems/unresolved.py)
        if not has_unresolved(c, world) and maybe_delay_or_quirk(c, world):
            return

    # Characters owned by the standalone AI middleware (../middleware) are
    # decided for through api/middleware_bridge.py. brain/external_brain.py's
    # is_external() is only true while the middleware's heartbeat is fresh, so
    # a dead middleware falls straight back to the built-in think() below.
    from brain.external_brain import is_external
    _prof.mark("agent:if_L1091")
    if is_external(c):
        return

    # =====================================
    # BUILD CONTEXT
    # =====================================

    from brain.cognition_scheduler import wake_line as _wake_line
    _prof.mark("agent:build_context")
    context = build_context(
        c,
        world,
        trigger_reason=wake_reason,
        wake_line=_wake_line(c),
        staged=c.get("cognition", {}).get("staged_knowledge") or (),
    )
    from cpl.turns import context_block as _cpl_block      # CPL_MODE=on: the conversation's open items (cpl/turns.py)
    _cpl = _cpl_block(world, c)
    if _cpl:
        context["cpl"] = _cpl

    # =====================================
    # THINK
    # =====================================

    # LLM call priority (llm/llm_gate.py's queue) -- reuses the same
    # CATEGORY_PRIORITY weights active_intentions are already sorted by,
    # rather than inventing a second urgency taxonomy. A character whose
    # top intention is survival/health-category, or who's mid-conversation
    # (a stalled reply reads as broken to whoever they're talking to), gets
    # PRIORITY_URGENT; everything else is PRIORITY_NORMAL.
    from brain.intentions import final_priority
    from llm.llm_gate import PRIORITY_URGENT, PRIORITY_NORMAL
    _prof.mark("agent:get#2")
    top_intentions = c.get("active_intentions", [])
    top_category = max(top_intentions, key=lambda i: final_priority(i, c)).get("category") if top_intentions else None
    llm_priority = (
        PRIORITY_URGENT
        if top_category in ("survival", "health") or c.get("conversation")
        # cancelled again and again for more urgent calls: their turn now (live 2026-12-15: Christopher's decision was
        # cancelled every minute for ten minutes while he stood in the corridor)
        or c.get("_decision_cancels", 0) >= CANCELS_BEFORE_URGENT
        else PRIORITY_NORMAL
    )

    # Ask the model in the background and carry on: the answer comes back as a
    # `decision_ready` event, is noted and processed (re-validated against the world as it is
    # THEN) by brain/cognition_actor.py::on_decision_ready. Nothing here blocks the tick.
    if context.get("cpl"):
        # In a CPL conversation: a turn CPL can answer from the character's own state needs no model call (mode A);
        # otherwise the model is asked, with the full context (B, C) -- cpl/generation.py
        from cpl import generation as _gen, metrics as _cplm
        _mode = _gen.choose_mode(world, c, context["cpl"])
        _structured = _gen.structured_decision(world, c, context["cpl"]) if _mode == "A" else None
        from cpl.turns import COMPACT as _compact, compact_prompt as _compact_prompt
        _use_compact = _compact and not _structured and _mode == "B"
        if _use_compact:
            context["compact_turn"] = _compact_prompt(world, c, context["cpl"])
        _cplm.note_turn(world, "A" if _structured else ("C" if _mode == "C" else "B"), compact=_use_compact)
        if _structured:
            from brain.cognition_scheduler import note_think
            note_think(c, world, _structured, wake_reason=wake_reason)
            process_decision(c, world, _structured, available_actions=context.get("available_actions"))
            return
    _prof.mark("agent:request_decision")
    request_decision(c, world, context, wake_reason, llm_priority)


def _direct_speech(c, world, speech):
    """Give a line to the person it is for (systems/addressing.py::addressee). Someone the line names who is in view
    gets it; someone it names who isn't here gets it called out to them (a remark aimed at them -- systems/expressions.py
    decides who hears it), instead of apply_speech() handing it to whoever happens to be nearest. A line that names
    nobody is left as it was."""
    from systems.addressing import addressee, addressed_elsewhere
    utterance = speech.get("utterance") or ""
    current = speech.get("target")
    if current and not addressed_elsewhere(world, c["id"], current, utterance):
        return
    meant_for = addressee(world, c, utterance, None if current else speech.get("target_description"))
    if not meant_for or meant_for == current:
        return
    in_view = {p.get("id") for p in (c.get("perception") or {}).get("visible_people", [])}
    speech["target"] = meant_for
    if meant_for not in in_view:
        speech["mode"] = "remark"                  # called out to them, not a conversation with a bystander
        first = str(((world.get("characters") or {}).get(meant_for) or {}).get("name") or "They").split(" ")[0]
        line = f"{first} isn't here with you: you called out to {first}, and whoever is here is somebody else."
        known = c.setdefault("cognition", {}).setdefault("staged_knowledge", [])
        if line not in known:
            known.append(line)
