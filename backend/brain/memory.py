import os
import uuid
import time

# world["tick"] advances by exactly 1 per nominal game-second (confirmed
# in sim_loop.py::advance_calendar()'s own comment: "one tick == one
# nominal game-second") -- this is the authoritative tick-to-real-time
# ratio for anything that wants to reason in SIMULATED days from a
# stored world["tick"], as apply_detail_fade() below does. Note this
# does NOT match systems/health.py's own TICKS_PER_DAY=24 convention
# (1 tick = 1 "hour" there) -- that's a separate, pre-existing
# inconsistency in this codebase, not something this file follows.
SECONDS_PER_DAY = 86400


# =========================================================
# IMPORTANCE SCORING
# =========================================================

def score_importance(

    c,

    text,

    base
):

    score = float(base)

    emotion = c.get(
        "emotion"
    )

    if emotion in [

        "angry",

        "happy",

        "fear",

        "sad"
    ]:

        score += 0.15

    lowered = text.lower()

    if any(

        k in lowered

        for k in [

            "fight",

            "love",

            "death",

            "money",

            "kiss",

            "argument",

            "threat",

            "cry"
        ]
    ):

        score += 0.25

    # =====================================
    # ATTENTION BOOST
    # =====================================

    attention = c.get(
        "attention",
        {}
    )

    focus = attention.get(
        "focus"
    )

    if focus:

        score += (
            focus.get(
                "strength",
                0
            ) * 0.35
        )

    return min(
        1.0,
        score
    )


# =========================================================
# STORE MEMORY
# =========================================================

DETAIL_FADE_DAYS = 5  # how many simulated days before fading_details fields hide -- deliberately shorter than the ~7-day full-text-intact window systems/social_memory.py's own content fade uses; peripheral detail (who told you) goes first.


def store_memory(

    c,

    text,

    importance=0.5,

    tags=None,

    kind="memory",

    tick=0,

    people=None,

    emotional_impact=0,

    source=None,

    fading_details=None,

    **extra
):

    if not text or not isinstance(text, str):
        # A caller can hand this a truthy non-string (most commonly the
        # {"error": ...} dict run_llm_call() resolves a failed/preempted
        # LLM call to -- confirmed live: systems/offgrid.py's process_return
        # crashed the whole tick loop this way once `text.lower()` ran
        # inside score_importance() below on a dict). store_memory() is the
        # single most shared sink for "something notable happened" text
        # across this codebase, so guarding here protects every caller,
        # not just the one that happened to trip it first.
        return None

    tags = tags or []

    people = people or []

    # =====================================
    # ATTENTION
    # =====================================

    attention = c.get(
        "attention",
        {}
    )

    focus = attention.get(
        "focus"
    )

    # =====================================
    # FINAL IMPORTANCE
    # =====================================

    final_importance = score_importance(

        c,

        text,

        importance
    )

    # =====================================
    # MEMORY OBJECT
    # =====================================

    mem = {

        "id":
            f"mem_{uuid.uuid4().hex[:8]}",

        "kind":
            kind,

        "text":
            text,

        "importance":
            final_importance,

        "tags":
            tags,

        "tick":
            tick,

        "created_at":
            time.time(),

        # =================================
        # SOCIAL
        # =================================

        "people":
            people,

        # =================================
        # ATTENTION
        # =================================

        "attentional_focus":

            focus.get(
                "key"
            )

            if focus else None,

        # =================================
        # EMOTION
        # =================================

        "emotional_impact":
            emotional_impact,

        # =================================
        # SOURCE
        # =================================

        "source":
            source,

        # =================================
        # DETAIL FADE -- which of THIS memory's own fields (e.g.
        # "source", "who told me") become hidden first as it ages, ahead
        # of the memory's core text/importance decaying via
        # decay_memories()/prune_memories() below. Opt-in, per memory --
        # most callers never set this and nothing changes for them. See
        # apply_detail_fade().
        # =================================

        "fading_details":
            fading_details or [],

        # =================================
        # EXTRA
        # =================================

        **extra
    }

    # The director threw out one like it (systems/mind_review.py): not kept. The caller still gets it, unstored.
    from systems.mind_review import blocks_memory, raised_from
    if not extra.get("_director") and blocks_memory(c, mem):
        mem["filtered"] = True
        return mem
    mem.setdefault("_from", raised_from())

    # what conversation topics it touches (systems/conversation_topics.py: {recall} finds it by these)
    try:
        from systems.conversation_topics import tag_text
        mem["topics"] = tag_text(text)
    except Exception:                                     # noqa: BLE001
        pass

    # =====================================
    # STORE
    # =====================================

    c.setdefault(
        "memories",
        []
    ).append(mem)

    from systems.meters import remember          # its tags move their meters
    remember(c, mem)
    prune_memories(c)

    # The character's running story (systems/story.py) follows their newest memories -- kept up when one is stored,
    # instead of by a pass over every character every tick.
    from systems.story import update_story_arc
    update_story_arc(c)

    # systems/stories.py -- near-universal hook: most notable events in
    # this codebase already call store_memory(), so this is where
    # "is this worth telling someone" gets evaluated, rather than
    # instrumenting every individual calling system separately.
    try:
        from systems.stories import evaluate_story_worthiness
        # A caller can force real routing via **extra's story_category/
        # story_value (e.g. offgrid.py's "stuck in mind" musings, which
        # keyword-matching alone would never classify) -- None/None for
        # every existing caller, identical to previous behavior.
        evaluate_story_worthiness(
            c, mem,
            category=mem.get("story_category"),
            value_override=mem.get("story_value"),
        )
    except Exception:
        pass

    return mem


# =========================================================
# DETAIL FADE
# Which of a memory's own fields (see store_memory's fading_details=)
# have become unrecallable due to age. Read-only -- returns a shallow
# copy with the listed fields nulled out; never mutates the stored
# original, since a DIFFERENT recaller (or the same character later,
# once more time has passed) may still legitimately see a different
# fade state.
# =========================================================

def apply_detail_fade(mem, current_tick, fade_days=DETAIL_FADE_DAYS):
    fading = mem.get("fading_details") or []
    if not fading:
        return mem
    age_days = max(0, (current_tick - mem.get("tick", current_tick)) / SECONDS_PER_DAY)
    if age_days < fade_days:
        return mem
    faded = dict(mem)
    for field in fading:
        faded[field] = None
    return faded


# =========================================================
# BASIC RECALL
# =========================================================

def recall(

    c,

    query_or_tags,

    limit=6,

    world=None,
):

    query = (

        " ".join(query_or_tags)

        if isinstance(
            query_or_tags,
            list
        )

        else str(query_or_tags)
    )

    tags = set(
        query.split()
    )

    # Text-similarity bonus — was a fake-embedding "semantic search" (a
    # SHA-256 hash tiled into floats, confirmed non-functional, see
    # brain/action_resolver.py's docstring) that scored 5 pseudo-random
    # memories +6 regardless of actual relevance. Reuses the same fuzzy
    # scorer the target resolver and describe/recall aspect matching use.
    from brain.action_resolver import _score as _text_score

    scored = []

    now = time.time()

    for m in c.get(
        "memories",
        []
    ):

        age = now - m.get(
            "created_at",
            now
        )

        recency = max(
            0,
            1 - (age / 86400)
        )

        score = (

            m.get(
                "importance",
                0.5
            ) * 10

            +

            len(
                tags & set(
                    m.get(
                        "tags",
                        []
                    )
                )
            ) * 3

            +

            recency * 2

            +

            _text_score(
                query,
                [m.get("text", "")]
            ) * 6
        )

        scored.append(
            (
                score,
                m
            )
        )

    scored.sort(

        key=lambda x: x[0],

        reverse=True
    )

    results = [m for _, m in scored[:limit]]

    # Detail fade (see apply_detail_fade above) only applies when a
    # caller actually passes world -- most of recall()'s few call sites
    # historically didn't need it, and skipping it there is a safe,
    # backward-compatible no-op (fields only ever get hidden, never
    # invented).
    if world is not None:
        current_tick = world.get("tick", 0)
        results = [apply_detail_fade(m, current_tick) for m in results]

    return results


# =========================================================
# SMART RECALL
# =========================================================

def recall_relevant(

    c,

    query,

    k=5,

    world=None,
):

    return recall(
        c,
        query,
        k,
        world=world,
    )


# =========================================================
# PRUNE MEMORIES
# =========================================================

def prune_memories(

    c,

    max_memories=150
):

    memories = c.get(
        "memories",
        []
    )

    if len(memories) <= max_memories:
        return

    now = time.time()

    def score(m):

        age = now - m.get(
            "created_at",
            now
        )

        recency = max(
            0,
            1 - (age / 86400)
        )

        return (

            m.get(
                "importance",
                0
            ) * 2

            +

            recency
        )

    memories.sort(

        key=score,

        reverse=True
    )

    c["memories"] = memories[
        :max_memories
    ]


# =========================================================
# DECAY
# =========================================================

# How fast a memory's importance fades, in SIM time (core/clock.now_ts). Tunable: MEMORY_HALF_LIFE_HOURS in the
# environment. 38.5 h is the rate the old per-tick formula (importance *= 0.999995 ** age) was written for; applied
# every tick it compounded, so even an importance-1.0 memory was gone ~20 real minutes after it was made.
MEMORY_HALF_LIFE_SECONDS = float(os.getenv("MEMORY_HALF_LIFE_HOURS", "38.5")) * 3600.0
MEMORY_FORGET_BELOW = 0.03


def _fade(age_seconds):
    return 0.5 ** (max(0.0, age_seconds) / MEMORY_HALF_LIFE_SECONDS)


def refresh_memory_importance(c, world):
    """Lazy memory fade: importance = importance_base x 0.5 ** (age / half-life), age in sim seconds since created_ts.
    The result is the same however often this runs (once a tick, once an hour) -- nothing compounds. A memory without
    a sim-time stamp (just stored -- store_memory has no world -- or from an older save) is stamped now, with its
    current importance as the base. An importance someone rewrote since the last refresh (reflection's
    rewrite_memory_salience, confiding) becomes the new base, as of now. Memories under MEMORY_FORGET_BELOW are
    forgotten; the rest are kept most important first, at most 150 (as before)."""
    from core.clock import now_ts
    now = now_ts(world)
    kept = []
    for m in c.get("memories", []):
        imp = m.get("importance", 0.5)
        if "created_ts" not in m or "importance_base" not in m:
            m["created_ts"] = m.get("created_ts", now)
            m["importance_base"] = imp
        elif imp != m.get("_importance_seen"):
            f = _fade(now - m["created_ts"])
            m["importance_base"] = imp / f if f > 0 else imp
        m["importance"] = m["_importance_seen"] = m["importance_base"] * _fade(now - m["created_ts"])
        if m["importance"] > MEMORY_FORGET_BELOW:
            kept.append(m)
    kept.sort(key=lambda m: m.get("importance", 0), reverse=True)
    c["memories"] = kept[:150]


def decay_memories(c, world=None):
    """Kept for older callers: the lazy fade (refresh_memory_importance) when a world is given, else nothing."""
    if world is not None:
        refresh_memory_importance(c, world)


# =========================================================
# STRUCTURED (FILTERED) RECALL
# =========================================================
# Per the user's explicit ask: recall should support real filters
# (character name, activity type, household, location, a time span),
# ALL optional and AND-combined -- search short-term memory (c
# ["memories"]) first, and only fall back to long-term memory (c
# ["long_term_memory"], the hourly-consolidated store -- see systems/
# memory_consolidation.py) if nothing in short-term matched. No real NLP
# exists anywhere in this codebase (matching e.g. systems/social_memory.py
# ::_mentioned_character_ids's own approach) -- these are plain, case-
# insensitive substring checks against each memory's own text/tags/
# people, not a structured schema those writers filled in with
# foreknowledge of being queried this way.

def recall_with_filters(
    c, world,
    character_name=None, activity_type=None, household_id=None,
    location=None, since_tick=None, until_tick=None, limit=6,
):
    chars = world.get("characters", {}) if world else {}

    def _matches(m):
        text = (m.get("text") or "").lower()
        tags = [str(t).lower() for t in (m.get("tags") or [])]
        people = m.get("people") or []

        if character_name:
            name = character_name.lower()
            people_names = [(chars.get(pid, {}).get("name") or "").lower() for pid in people]
            if name not in text and name not in people_names:
                return False

        if activity_type and activity_type.lower() not in text and activity_type.lower() not in tags:
            return False

        if location and location.lower() not in text:
            return False

        if household_id and not any(
            chars.get(pid, {}).get("household_id") == household_id for pid in people
        ):
            return False

        tick = m.get("tick", 0)
        if since_tick is not None and tick < since_tick:
            return False
        if until_tick is not None and tick > until_tick:
            return False

        return True

    short_term = [m for m in c.get("memories", []) if _matches(m)]
    if short_term:
        short_term.sort(key=lambda m: m.get("tick", 0), reverse=True)
        return short_term[:limit]

    long_term = [m for m in c.get("long_term_memory", []) if _matches(m)]
    long_term.sort(key=lambda m: m.get("tick", 0), reverse=True)
    return long_term[:limit]


# =========================================================
# BIASED RECALL
# =========================================================

def biased_recall(

    c,

    query="",

    limit=10,

    world=None,
):

    memories = c.get(
        "memories",
        []
    )

    emotion = c.get(
        "emotion",
        "neutral"
    )

    beliefs = c.get(
        "beliefs",
        {}
    )

    scored = []

    now = time.time()

    for m in memories:

        score = 0.0

        # =================================
        # BASE IMPORTANCE
        # =================================

        score += m.get(
            "importance",
            0
        ) * 8

        # =================================
        # RECENCY
        # =================================

        age = now - m.get(
            "created_at",
            now
        )

        recency = max(
            0,
            1 - (age / 86400)
        )

        score += recency * 3

        # =================================
        # QUERY MATCH
        # =================================

        if query:

            lowered = query.lower()

            if lowered in m.get(
                "text",
                ""
            ).lower():

                score += 5

        # =================================
        # EMOTIONAL BIAS
        # =================================

        emotional_impact = abs(

            m.get(
                "emotional_impact",
                0
            )
        )

        if emotion in [

            "angry",

            "afraid",

            "sad"
        ]:

            score += (
                emotional_impact * 2
            )

        # =================================
        # BELIEF REINFORCEMENT
        # =================================

        for topic in m.get(
            "tags",
            []
        ):

            belief = beliefs.get(
                topic
            )

            if not belief:
                continue

            score += (

                belief.get(
                    "certainty",
                    0
                ) * 2
            )

        scored.append(
            (
                score,
                m
            )
        )

    scored.sort(

        key=lambda x: x[0],

        reverse=True
    )

    results = [m for _, m in scored[:limit]]

    if world is not None:
        current_tick = world.get("tick", 0)
        results = [apply_detail_fade(m, current_tick) for m in results]

    return results

# =========================================================
# REWRITE MEMORY SALIENCE
# Nudge an existing memory's importance up or down.
# Used by reflection.py when emotion reappraisal makes a
# memory feel more or less significant in hindsight.
# =========================================================

def rewrite_memory_salience(c, memory, delta):
    """
    Adjust `memory["importance"]` by `delta` (positive or negative),
    clamped to [0.0, 1.0].  `memory` must be a dict already in
    c["memories"] — we update it in place.
    """
    if not isinstance(memory, dict):
        return
    current = memory.get("importance", 0.5)
    memory["importance"] = max(0.0, min(1.0, current + delta))


# ---- memory debugging: every access is noted (systems/memory_trace.py, VR "Memory debug") ----
from systems.memory_trace import traced_store as _ts, traced_recall as _tr, traced_prune as _tp
store_memory = _ts(store_memory)
recall = _tr(recall)
recall_relevant = _tr(recall_relevant)
recall_with_filters = _tr(recall_with_filters)
biased_recall = _tr(biased_recall)
prune_memories = _tp(prune_memories)
