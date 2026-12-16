"""
brain/cognition_scheduler.py

Decides, per character per tick, whether update_agent() should actually
call think() (a full LLM decision round-trip) this tick.

Before this module existed, every character with no active activity, no
mid-walk movement, and no resolvable intention called think() on literally
every tick — once per simulated second, with zero throttling beyond the
global Ollama concurrency semaphore (llm/llm_gate.py). That's the dominant
source of LLM call volume and tick latency in this sim.

should_think() replaces that with:
  - an idle cadence (think roughly every IDLE_BASE_TICKS ticks when nothing
    is happening, backing off toward IDLE_MAX_TICKS on repeated "wait"
    decisions)
  - event-driven wakes (wake_character()) fired by perception, activity
    lifecycle, and speech — see core/event_handlers.py for the subscriptions
    that call wake_character()
  - an edge-triggered urgent-body-need check (a bladder/hunger/etc. crossing
    its interrupt threshold wakes the character once, not every tick while
    it stays crossed)

Usage (brain/agent_loop.py::update_agent, immediately before build_context):
    reason = should_think(c, world)
    if not reason:
        return
    ...
    note_think(c, world, decision)   # called even if decision is None/falsy
"""

import os
import threading
import logging

IDLE_BASE_TICKS = int(os.getenv("COGNITION_IDLE_BASE", "45"))
IDLE_MAX_TICKS = int(os.getenv("COGNITION_IDLE_MAX", "300"))
TURN_BUDGET_DEFAULT = int(os.getenv("COGNITION_TURN_BUDGET", "2"))

# Highest-priority wake wins when multiple wakes land on the same character
# before its next think() — e.g. a schedule_block wake pending and then
# heard_speech arrives first; heard_speech should win and fire immediately.
WAKE_PRIORITY = {
    "directors_cut": 111,       # systems/directors_cut.py -- the director changed what they chose
    "director_attention": 110,  # systems/director_mode.py -- an external
                                 # director interrupt always wins
    "provoked": 105,           # systems/target_reactions.py -- being hit/
                                 # insulted/threatened/etc. outranks merely
                                 # being spoken to
    "witnessed_violence": 92,  # core/event_handlers.py::
                                 # _on_hostile_action_resolved -- dramatic,
                                 # but ranked below being the direct target
    "heard_speech": 100,
    "not_heard": 96,           # systems/conversation_reach.py -- spoke to someone out of earshot
    "social_purpose": 85,      # brain/actionplans: they went to find someone to apologise to / check on -- now say it
    "self_assessment": 99,     # systems/loop_guard.py -- caught themselves in a loop
    "worry_overload": 97,      # systems/worry_relief.py -- couldn't concentrate and gave up on what they were doing
    "floor_unnoticed": 98,     # systems/conversation_floor.py -- spoke, got no reaction
    "floor_unanswered": 98,    # ... or was heard and brushed off
    "conversation_declined": 96,  # systems/rejection.py -- the person you tried to talk to turned you down
    "cant_talk": 96,           # systems/action_router.py -- tried to socialize with nobody, or with someone asleep / away
    "someone_in_crisis": 97,
    "owe_answer": 99,          # systems/conversation_health.py -- spoken to, decided on something that didn't answer   # systems/social_script.py -- someone at home / nearby is in a crisis and needs someone
    "walked_out": 97,          # systems/walkout.py -- walked off mid-conversation: say why, or think it
    "walkout_follow_up": 94,   # systems/walkout.py -- was walked out on and heard nothing since: text or call
    "door_signal": 95,
    "asked_to_leave": 96,      # systems/guests.py -- someone whose home you're in told you to go
    "house_guest": 93,         # systems/guests.py -- someone came into your home / won't leave it        # systems/doorbell.py -- noticed a doorbell/
                                 # knock; ranks just under actually being
                                 # spoken to, above a body need
    "urgent_need": 90,
    "heard_notable": 78,       # systems/attention.py::consider -- heard something tagged worth thinking about
    "noticed_commotion": 75,   # systems/curiosity.py -- a curious character just noticed something worth investigating
    "activity_aborted": 80,
    # Confirmed live bug: a violated social contract (systems/
    # social_contracts.py::report_violation, added this session) had no
    # entry here at all, so it defaulted to priority 0 -- a character
    # with virtually ANY other wake already pending (even schedule_block
    # at 40) silently kept that old reason instead, even though
    # next_think_tick still got pulled forward regardless (wake_character
    # always does that part unconditionally). Ranked with
    # noticed_commotion/activity_aborted -- a broken promise is a real,
    # attention-worthy moment, not urgent_need-tier but well above an
    # ordinary schedule reminder.
    "contract_violated": 72,
    "household_bill_trouble": 71,   # systems/mail.py -- real financial
                                     # stress, ranked alongside contract_violated
    "intimate_object_discovered": 46,  # systems/intimate_item_discovery.py
    "plant_needs_water": 40,        # systems/plants.py
    "appliance_broken":  47,        # systems/appliance_degradation.py
    "child_placement": 85,          # systems/child_welfare.py -- a child's
                                     # caregiver just became unavailable and
                                     # they're being placed elsewhere
    "took_in_relative_child": 65,   # systems/child_welfare.py
    "reunified_with_caregiver": 60, # systems/child_welfare.py
    "partner_broke_up_with_me": 70,          # systems/romance.py -- a major,
                                              # unilateral life event
    "partner_flirted_with_someone_else": 68, # systems/action_router.py::
                                              # _maybe_trigger_jealousy
    "activity_finished": 70,
    "waiting_timed_out": 68,
    "person_arrived": 72,      # systems/waiting.py -- the one they were waiting for is here
    "gave_up_waiting": 69,     # systems/waiting.py -- genuinely abandoned a
                                 # queued wait after too many bang cycles;
                                 # ranks just above the escalation wake
                                 # itself since this one actually needs a
                                 # real replan, not just a patience check
    "describe_result": 65,
    "recall_result": 65,
    "resolution_failed": 60,
    "activity_phase_changed": 55,
    "person_entered_view": 50,
    # Same missing-entry bug as contract_violated above, for this
    # session's other new wake reasons (systems/proposals.py,
    # systems/social_media.py) -- all ranked above schedule_block (an
    # ordinary reminder) but below anything involving a person actually
    # right there (person_entered_view/heard_speech/door_signal/provoked).
    "project_created":    50,   # systems/social_projects.py -- a project you
                                 # joined just became real (see proposal_
                                 # countered's own tier reasoning below)
    "proposal_countered": 48,   # needs the proposer's own action to move forward
    "project_proposal_received": 47,   # systems/social_projects.py
    "rumor_about_self":   46,   # systems/social_media.py -- a rumor (not just
                                 # an ordinary mention) ranks a bit above a
                                 # plain proposal notification: it's actively
                                 # about the character's own reputation
    "proposal_received":  45,
    "post_about_self":    44,
    "rumor_seen":         43,   # systems/social_media.py -- an observer
                                 # noticing someone else's rumor; real, but
                                 # less personally urgent than post_about_self
    "proposal_resolved":  42,   # purely informational -- lowest of this group
    "schedule_block": 40,
    "wait_ready": 35,
    "idle": 0,
}


def _urgent_need(c):
    """Mirrors brain/agent_loop.py::_check_urgent_interruption's thresholds.
    Local copy to avoid a circular import (agent_loop imports this module)."""
    body = c.get("body", {})
    if body.get("bladder", 0) >= 88:
        return "urgent_bladder"
    if body.get("bowels", 0) >= 88:
        return "urgent_bowels"
    if body.get("hunger", 0) >= 82:
        return "urgent_hunger"
    if body.get("fatigue", 0) >= 90:
        return "urgent_fatigue"
    if body.get("hydration", 100) <= 25:
        return "urgent_thirst"
    return None


def _jitter(c, spread):
    """Deterministic per-character offset so the population doesn't
    resync onto the same think tick after every idle interval."""
    if spread <= 0:
        return 0
    return hash(c.get("id", "")) % spread


def should_think(c, world):
    """Return a wake-reason string if update_agent() should call think()
    this tick, else None."""
    cog = c.get("cognition")
    if cog is None:
        # Defensive fallback for a character schema_defaults hasn't touched
        # yet (shouldn't happen in practice — ensure_world_defaults runs
        # schema_defaults on every character before agent_loop sees them).
        return "idle"

    tick = world.get("tick", 0)

    # Edge-triggered urgent-need check — only wakes on a *change*, not
    # every tick the need stays above threshold (that would reproduce the
    # every-tick problem this module exists to fix).
    need = _urgent_need(c)
    if need != cog.get("last_urgent_need"):
        cog["last_urgent_need"] = need
        if need:
            wake_character(c, world, "urgent_need", {"need": need})

    if tick < cog.get("next_think_tick", 0):
        return None
    if tick < cog.get("_ai_backoff_until", 0):          # the AI keeps failing for them: ask again later (ai_blackout)
        return None

    return cog.get("wake_reason") or "idle"


# Being spoken to (or needing to answer in a conversation). Tracked apart from wake_reason (cog["spoken_to"]) because a
# higher-priority wake ("provoked", "director_attention") used to replace heard_speech there, and the checks that let a
# busy or walking character answer only looked at wake_reason -- the line was then never answered and the speaker
# recorded being ignored.
SPOKEN_TO_WAKES = {"heard_speech", "floor_unnoticed", "floor_unanswered", "door_signal", "owe_answer"}


def spoken_to_due(c, world):
    """True when someone spoke to this character, the decision that answers it hasn't been asked for yet, and they are
    due to think."""
    cog = c.get("cognition") or {}
    tick = world.get("tick", 0)
    return bool(cog.get("spoken_to")) and tick >= cog.get("next_think_tick", 0) \
        and tick >= cog.get("_ai_backoff_until", 0)


def wake_character(c, world, reason, payload=None, delay=0):
    """Mark a character as due for a think() call, at or before its current
    schedule. A lower-priority wake never clobbers a pending higher one —
    but it can still pull next_think_tick earlier."""
    cog = c.setdefault("cognition", {})
    tick = world.get("tick", 0)
    target_tick = tick + max(0, delay)

    current = cog.get("wake_reason")
    if current is None or WAKE_PRIORITY.get(reason, 0) >= WAKE_PRIORITY.get(current, 0):
        cog["wake_reason"] = reason
        cog["wake_payload"] = payload or {}
    cog["wake_seq"] = cog.get("wake_seq", 0) + 1      # note_think() keeps a wake that came after the decision was asked for
    if reason in SPOKEN_TO_WAKES:
        cog["spoken_to"] = {"seq": cog["wake_seq"], "reason": reason, "payload": payload or {}, "tick": tick}

    cog["next_think_tick"] = min(cog.get("next_think_tick", tick), target_tick)
    # ... and their update runs then (brain/agent_wake.py)
    from brain import agent_wake
    from core.clock import now_ts
    agent_wake.wake_at(c, world, now_ts(world) + max(0, delay), reason)


# Plain-format wake-reason templates rendered against cog["wake_payload"] —
# no LLM call. Feeds brain/context_builder.py::build_narrative()'s
# wake_line param so a brief-mode prompt still tells the character *why*
# it's thinking again ("Maria just walked in") without re-telling the
# whole scene.
_WAKE_LINE_TEMPLATES = {
    "person_entered_view": "{subject_name} has just come into view.",
    "heard_speech": '{speaker_name} just said to you: "{utterance}"',
    "not_heard": "{listener_name} didn't hear you -- they're {where}. Go over to them to talk, or yell (start what you say with YELL:).",
    "self_assessment": "You just caught yourself repeating the same thing over and over, so you stopped. {thought}",
    "worry_overload": "You tried to {activity} but couldn't concentrate -- your worries keep pulling your mind away. Do something about it first.",
    "floor_unnoticed": "{holder_name} hasn't reacted to what you said -- they're {doing}. Say it again louder, call their attention, or let it go.",
    "floor_unanswered": "{holder_name} heard you but didn't answer (they're {doing}).",
    "conversation_declined": '{listener_name} turned you down: "{excuse}" {hint}',
    "cant_talk": "{line}",
    "someone_in_crisis": "{line}",
    "owe_answer": "{line}",
    "walked_out": "{line}",
    "walkout_follow_up": "{line}",
    "provoked": "{actor_name} just {verb_phrase} you. {reaction_hint}",
    "activity_phase_changed": "You're finishing up what you were doing.",
    "wait_ready": "What you were waiting on is ready now.",
    "waiting_timed_out": "You've been waiting a while now and your patience is running out.",
    "activity_aborted": "You couldn't get anywhere with what you were doing and gave up on it for now.",
    "gave_up_waiting": "You gave up waiting -- it's taken too long, so you're moving on for now.",
    "person_arrived": "The person you were waiting for is here now, right next to you.",
    "noticed_commotion": "{summary}",
    "heard_notable": "{line}",
    "door_signal": "You hear someone at the door -- {visitor_name} is here.",
    "house_guest": "{message}",
    "asked_to_leave": "{message}",
    "post_about_self": "You come across a social media post from {author_name} that mentions you.",
    "contract_violated": "{violator_name} just missed {commitment}.",
    "proposal_received": "{from_name} has proposed something -- {topic}.",
    "proposal_countered": "{from_name} came back with a different offer on {topic}.",
    "proposal_resolved": "Your proposal about {topic} has an answer: {outcome_summary}.",
    "social_purpose": "{line}",
    "directors_cut": "On second thought, you'll {instead} instead -- that's more like you: {why}",
    "director_attention": "Something makes you stop and look up -- you have the odd feeling someone unseen is watching you, waiting for you to notice.",
}


def wake_line(c):
    """Return a formatted wake-reason sentence for this character's
    current pending wake, or None if there isn't one or no template
    applies (e.g. idle — the full narrative speaks for itself there)."""
    cog = c.get("cognition") or {}
    reason = cog.get("wake_reason")
    template = _WAKE_LINE_TEMPLATES.get(reason)
    if not template and not cog.get("spoken_to"):
        return None
    payload = cog.get("wake_payload") or {}
    try:
        line = template.format(**payload) if template else None
    except (KeyError, IndexError):
        line = None
    # A stronger wake won, but someone also spoke to them: the prompt still says so.
    st = cog.get("spoken_to")
    if st and reason not in SPOKEN_TO_WAKES and _WAKE_LINE_TEMPLATES.get(st.get("reason")):
        try:
            extra = _WAKE_LINE_TEMPLATES[st["reason"]].format(**(st.get("payload") or {}))
            line = f"{line} {extra}" if line else extra
        except (KeyError, IndexError):
            pass
    return line


def note_think(c, world, decision, wake_reason=None, asked_at_seq=None):
    """Call after every think() attempt (even a failed/None one) to clear
    the wake state and schedule the next idle check-in. wake_reason is the
    string should_think() returned for this cycle (agent_loop.py already
    has it in scope) — recorded for the Round 10 observability histogram
    below; falls back to the character's own pending wake_reason (which
    won't distinguish a natural idle-cadence trigger from an unset one,
    hence preferring the explicit param) if the caller doesn't pass it."""
    cog = c.setdefault("cognition", {})
    tick = world.get("tick", 0)

    record_think(world, wake_reason or cog.get("wake_reason") or "idle")

    # A wake that came in while this decision was with the model (asked_at_seq: cog["wake_seq"] when it was asked for --
    # brain/cognition_actor.py) is something the decision never saw: "Susan just said to you: ..." arriving during a slow
    # idle think. It stays, and they think again straight away -- clearing it here meant the line was never answered.
    woken_since = asked_at_seq is not None and cog.get("wake_seq", 0) > asked_at_seq
    if not woken_since:
        cog["wake_reason"] = None
        cog["wake_payload"] = None
    st = cog.get("spoken_to")
    if st and (asked_at_seq is None or st.get("seq", 0) <= asked_at_seq):
        cog["spoken_to"] = None                     # this decision was asked for after the line: it has seen it
    cog["staged_knowledge"] = []
    cog["last_think_tick"] = tick

    is_wait = bool(decision) and (
        (decision.get("action") or {}).get("type") in (None, "wait", "character_wait")
    )

    if is_wait:
        cog["idle_streak"] = cog.get("idle_streak", 0) + 1
    else:
        cog["idle_streak"] = 0

    # Back off toward IDLE_MAX_TICKS on repeated waits; snap back to
    # IDLE_BASE_TICKS the moment the character does something real.
    streak = cog.get("idle_streak", 0)
    interval = min(IDLE_BASE_TICKS + streak * IDLE_BASE_TICKS, IDLE_MAX_TICKS) if streak else IDLE_BASE_TICKS
    jitter = _jitter(c, IDLE_BASE_TICKS // 2)

    cog["next_think_tick"] = tick if woken_since else tick + interval + jitter

    # Refill the describe/recall turn budget on every real think() — see
    # stage_and_wake() below, which spends it. Full Round-10 tuning
    # (env-configurable value, observability counters) builds on this same
    # field; the reset itself has to exist now for Round 8/9's describe/
    # recall actions to be usable at all.
    cog["turn_budget"] = TURN_BUDGET_DEFAULT


def stage_and_wake(c, world, text, reason):
    """Used by describe (Round 8) and recall (Round 9): append staged
    prose to the character's cognition state, spend one unit of turn
    budget, and pull them back to think() again this same tick — no event-
    bus round-trip needed, this always targets the calling character's own
    (same-thread-owned) state, same reasoning as activities.py's self-wake
    calls. Returns False (and does not wake) once the turn budget is
    exhausted, so a character can't spiral into an unbounded describe/
    recall chain within one decision."""
    cog = c.setdefault("cognition", {})
    if cog.get("turn_budget", 0) <= 0:
        cog.setdefault("staged_knowledge", []).append(
            "You've already taken time to look and think — better to act now."
        )
        return False

    cog.setdefault("staged_knowledge", []).append(text)
    cog["turn_budget"] = cog.get("turn_budget", 0) - 1
    cog["next_think_tick"] = world.get("tick", 0)

    current = cog.get("wake_reason")
    if current is None or WAKE_PRIORITY.get(reason, 0) >= WAKE_PRIORITY.get(current, 0):
        cog["wake_reason"] = reason
        cog["wake_payload"] = {}

    return True


# =========================================================
# OBSERVABILITY (Round 10)
#
# In-process rolling counters for GET /admin/cognition, mirroring
# core/event_bus.py's _emit_counts/_handled_counts pattern (a module-level
# dict behind a lock, snapshotted by a stats() reader) — the same need
# applies here: note_think()/record_resolver_outcome()/etc. are called
# from update_agent(), which runs on sim_loop.py's 8-worker per-character
# ThreadPoolExecutor, so plain dict increments would race across threads.
# =========================================================

_stats_lock = threading.Lock()
_STATS_WINDOW_TICKS = 100

_think_ticks: dict[int, int] = {}       # tick -> think() calls that tick, pruned to the window
_wake_reason_counts: dict[str, int] = {}  # cumulative — which reason triggered each think()
_prompt_byte_total = 0
_prompt_byte_count = 0
_resolver_counts = {"accept": 0, "ambiguous": 0, "fail": 0}
_describe_recall_counts = {"describe": 0, "recall": 0}
_last_summary_tick = -1

_logger = logging.getLogger("cognition")


def record_think(world, wake_reason):
    """Called once per note_think() — records which tick it landed on and
    which wake reason triggered it."""
    global _last_summary_tick
    tick = world.get("tick", 0)
    with _stats_lock:
        _think_ticks[tick] = _think_ticks.get(tick, 0) + 1
        _wake_reason_counts[wake_reason] = _wake_reason_counts.get(wake_reason, 0) + 1
        cutoff = tick - _STATS_WINDOW_TICKS
        if cutoff > 0:
            for t in [t for t in _think_ticks if t < cutoff]:
                del _think_ticks[t]
        due_summary = tick - _last_summary_tick >= 60
        if due_summary:
            _last_summary_tick = tick
            snapshot = _snapshot_locked()
    if due_summary:
        _logger.info("cognition stats @ tick %s: %s", tick, snapshot)


def record_prompt_bytes(n):
    """Called from brain/llm_brain.py::think() with the combined system
    + user prompt byte length, for the mean-prompt-bytes gauge."""
    global _prompt_byte_total, _prompt_byte_count
    with _stats_lock:
        _prompt_byte_total += n
        _prompt_byte_count += 1


def record_resolver_outcome(outcome):
    """Called from brain/action_resolver.py::resolve_target() with one of
    'accept'/'ambiguous'/'fail' — skipped entirely for the 'none'/no-op
    short-circuit (target="none" specs, or no target_description at all),
    since that isn't the resolver actually doing anything."""
    with _stats_lock:
        if outcome in _resolver_counts:
            _resolver_counts[outcome] += 1


def record_describe_or_recall(kind):
    """Called from systems/action_router.py's _route_describe/_route_recall."""
    with _stats_lock:
        if kind in _describe_recall_counts:
            _describe_recall_counts[kind] += 1


def _snapshot_locked():
    """Build the stats dict — caller must already hold _stats_lock."""
    per_tick = list(_think_ticks.values())
    mean_prompt_bytes = (
        round(_prompt_byte_total / _prompt_byte_count, 1) if _prompt_byte_count else 0
    )
    resolver_total = sum(_resolver_counts.values())
    return {
        "window_ticks": _STATS_WINDOW_TICKS,
        "thinks_per_tick_mean": round(sum(per_tick) / len(per_tick), 2) if per_tick else 0.0,
        "thinks_per_tick_max": max(per_tick) if per_tick else 0,
        "wake_reason_histogram": dict(_wake_reason_counts),
        "mean_prompt_bytes": mean_prompt_bytes,
        "resolver_counts": dict(_resolver_counts),
        "resolver_rates": {
            k: round(v / resolver_total, 3) if resolver_total else 0.0
            for k, v in _resolver_counts.items()
        },
        "describe_recall_counts": dict(_describe_recall_counts),
    }


def get_stats():
    """Snapshot for GET /admin/cognition — see api/admin.py."""
    with _stats_lock:
        return _snapshot_locked()


def clear_stats():
    """Reset all Round 10 counters (useful in tests)."""
    global _prompt_byte_total, _prompt_byte_count, _last_summary_tick
    with _stats_lock:
        _think_ticks.clear()
        _wake_reason_counts.clear()
        _prompt_byte_total = 0
        _prompt_byte_count = 0
        for k in _resolver_counts:
            _resolver_counts[k] = 0
        for k in _describe_recall_counts:
            _describe_recall_counts[k] = 0
        _last_summary_tick = -1
