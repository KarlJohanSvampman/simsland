"""
systems/social_memory.py

Once per real calendar day, the FIRST time character c actually sees
another specific character, pull up what c remembers about them (the
same {other_id in memory["people"]} filter systems/reflection.py::
revisit_related_memories() already uses -- see brain/memory.py::
store_memory()'s people= field) and review whether either of them owes
the other something under an active social contract (systems/
social_contracts.py).

Hooked from brain/perception.py::perceive(), the exact same place
systems/behavior_patterns.py's per-tick observation logging already
lives -- same try/except-wrapped, best-effort call shape.

No real per-day "have I seen them yet" tracker existed anywhere before
this (confirmed via grep -- brain/relationships.py's own "last_seen" is
a raw wall-clock timestamp, not day-keyed) -- a new relationship field,
"_last_sighting_review_day", is added here rather than repurposing that
existing one, since other systems already read it for other purposes.
"""

from systems.states import mind
import re
from systems.build_up import builds

MEMORY_RECALL_LIMIT = 6
# world["tick"] advances by exactly 1 per nominal game-second (see
# sim_loop.py::advance_calendar()'s own comment) -- 86400 ticks really
# is one simulated day. The original version of this constant (24) was
# copied from health.py/plants.py's own TICKS_PER_DAY, which turns out
# to assume 1 tick = 1 "hour" instead -- a separate, pre-existing
# inconsistency in THOSE files (not touched here), but a real bug to
# carry into this one, caught and fixed before it shipped anywhere else.
TICKS_PER_DAY = 86400
VIOLATION_RECENCY_DAYS = 30   # only worth bringing up while it's still fresh
RECALL_NARRATION_WINDOW_TICKS = 60   # how long a fresh sighting stays worth narrating into context (~1 minute -- this one was always tick-native, never ran through the buggy TICKS_PER_DAY conversion above)

# Same shape as systems/chores.py's _wants_to_nag -- personality-leaning
# coin flip, not a hard rule.
_APOLOGY_LEANING_TRAITS = {"diplomatic", "forgiving", "calm", "patient"}
_STUBBORN_TRAITS = {"stubborn", "impatient"}


def _wants_to_apologize(c):
    tr = set(c.get("traits", [])) | set(c.get("personality_traits", []))
    if tr & _APOLOGY_LEANING_TRAITS:
        return True
    if tr & _STUBBORN_TRAITS:
        return builds(c, "apologizes", 0.2)
    return builds(c, "apologizes", 0.45)


def _fade_text(text, days_old):
    """The older a memory, the more of its detail is hidden on purpose
    -- deliberately lossy, not a bug. Thresholds are calendar days, not
    ticks."""
    if not text:
        return text
    if days_old < 7:
        return text
    if days_old < 30:
        head = text.split(".")[0].strip()
        return f"{head}..." if head and head != text.rstrip(".") else text
    if days_old < 90:
        return "something happened, though the details are fuzzy now"
    return "barely remembers anything specific"


def memories_about(c, other_id, world, limit=MEMORY_RECALL_LIMIT):
    """Newest first ("oldest last," per spec), each entry's text faded
    by age. Read-only -- doesn't mutate the character's real stored
    memories, just how much of them gets surfaced right now. Two
    independent fade mechanisms apply, on different schedules: the core
    text degrades via _fade_text() above (7/30/90-day tiers); a
    memory's OWN fading_details fields (e.g. "source" -- see brain/
    memory.py::store_memory()) hide sooner, via apply_detail_fade()."""
    from brain.memory import apply_detail_fade
    tick = world.get("tick", 0)
    mine = [m for m in c.get("memories", []) if other_id in (m.get("people") or [])]
    mine.sort(key=lambda m: m.get("tick", 0), reverse=True)

    chars = world.get("characters", {})
    out = []
    for m in mine[:limit]:
        days_old = max(0, (tick - m.get("tick", tick)) / TICKS_PER_DAY)
        faded = apply_detail_fade(m, tick)
        source_id = faded.get("source")
        source_name = chars.get(source_id, {}).get("name") if source_id else None
        out.append({
            "text":        _fade_text(m.get("text", ""), days_old),
            "days_old":    round(days_old, 1),
            "source_name": source_name,
        })
    return out


def _maybe_apologize(c, other, violation, world=None):
    if not _wants_to_apologize(c):
        return
    what = violation.get("commitment", "something you agreed to")
    _say(c, other, world, "make_amends", 0.5, f"you missed {what} with {other.get('name', 'them')}", what)


def _maybe_inquire(c, other, violation, world=None):
    what = violation.get("commitment", "something they agreed to")
    _say(c, other, world, "resolve_tension", 0.4,
         f"{other.get('name', 'they')} missed {what} -- you might ask what happened", what)


def _say(c, other, world, intention, strength, reason, subject):
    """Something to bring up with them: a conversation intention (systems/conversation_motivation.py), spent when they
    talk. As an action intention ("inquire_about_contract", "apologize") it sat at the top of the list for hours and
    was never once done -- 27 dropped in a day."""
    if world is None:
        return
    from systems.conversation_motivation import raise_intention
    raise_intention(c, world, intention, other["id"], strength, reason, subject=str(subject)[:80])


def _review_social_contracts(c, other, world):
    from systems.social_contracts import get_contracts_for_character
    other_id = other.get("id")
    tick = world.get("tick", 0)

    for contract in get_contracts_for_character(c["id"], world):
        if other_id not in contract.get("parties", []):
            continue
        for violation in contract.get("violations", []):
            if c["id"] in (violation.get("surfaced") or []):
                continue
            if (tick - violation.get("tick", tick)) / TICKS_PER_DAY > VIOLATION_RECENCY_DAYS:
                continue
            violator = violation.get("violator")
            if violator == c["id"]:
                _maybe_apologize(c, other, violation, world)
            elif violator == other_id:
                _maybe_inquire(c, other, violation, world)
            else:
                continue
            # Marked surfaced regardless of whether the personality roll
            # above actually fired an intention -- c noticed it either
            # way, and re-bringing it up every single day forever would
            # be noise, not drama.
            violation.setdefault("surfaced", []).append(c["id"])


# Per the user's explicit ask: note where a character is, what they were
# doing, and what mood they seemed in, whenever c actually SEES them --
# but no more often than once every 30 real minutes per person (1 tick =
# 1 real second, see sim_loop.py's own convention), so a character
# standing in the same room all day doesn't spam a fresh memory every
# single tick. This is a distinct, faster-cadence sibling to
# maybe_review_on_sighting() below -- that one only RECALLS existing
# memories once per calendar day; this one CREATES a new observational
# one, on its own 30-minute gate.
SIGHTING_OBSERVATION_GAP_TICKS = 1 * 3600   # per observed person, per observer (see below)


def _describe_activity(target):
    if target.get("off_grid"):
        reason = (target.get("off_grid_reason") or "out").replace("_", " ")
        return f"out at {reason}"
    act = target.get("activity") or {}
    act_type = act.get("type")
    if act_type:
        return act_type.replace("_", " ")
    return "around, not doing anything in particular"


# Per the user's explicit ask: the 30-minute gate above is only meant to
# stop routine observation spam (idling, sleeping, relaxing, waiting) --
# a character caught doing something violent, illegal, or threatening
# gets remembered EVERY time they're seen doing it, cooldown bypassed
# entirely, since that's exactly the kind of thing worth a fresh memory
# regardless of how recently they were last seen.
_VIOLENT_ACTIVITY_TYPES = {"fight", "wrestle", "flee", "hostile_action"}
_HOSTILE_FIGHT_STAGES = {"heated_argument", "shouting_match", "physical_altercation", "assault"}


def _is_violent_or_illegal(other, world):
    act_type = (other.get("activity") or {}).get("type")
    if act_type in _VIOLENT_ACTIVITY_TYPES:
        return True
    if other.get("off_grid") and (other.get("job") or {}).get("illegal"):
        return True
    other_id = other.get("id")
    for conflict in world.get("conflicts", {}).values():
        # Confirmed live bug: systems/conflict_pipeline.py::start_conflict()
        # itself already uses conflict["outcome"] is None as "still active"
        # (its own no-double-conflict guard), but this check never looked at
        # it -- a conflict that reached a hostile fight_stage stays in
        # world["conflicts"] forever (nothing ever deletes it), so once ANY
        # two characters ever had a heated_argument/physical_altercation/
        # assault, this returned True for that pair PERMANENTLY, even
        # sim-days after it resolved. That permanently disabled
        # maybe_log_sighting_observation's cooldown between them, spamming
        # a fresh "alarming" sighting memory every single perception tick
        # forever -- confirmed live: a character stuck re-perceiving the
        # other every ~1 minute for hours, bloating their own prompt large
        # enough to blow the per-tick LLM response budget and never
        # complete a decision again.
        if (other_id in conflict.get("parties", [])
                and conflict.get("outcome") is None
                and conflict.get("fight_stage") in _HOSTILE_FIGHT_STAGES):
            return True
    from social.confrontations import active_for
    for conf in active_for(world, other_id):                      # social/confrontations.py: threats or worse
        if conf.get("stage_idx", 0) >= 4:
            return True
    return False


def _talking_with(c, other_id, world):
    for conv in (world.get("conversations") or {}).values():
        if isinstance(conv, dict) and conv.get("active") and c.get("id") in (conv.get("participants") or []) \
                and other_id in (conv.get("participants") or []):
            return True
    return False


def _recent_sighting(c, other_id, tick):
    for m in (c.get("memories") or [])[-80:]:
        if m.get("kind") == "sighting" and other_id in (m.get("people") or []) \
                and (m.get("tick") or 0) >= tick - SIGHTING_OBSERVATION_GAP_TICKS:
            return True
    return False


def maybe_log_sighting_observation(c, other, world):
    other_id = other.get("id")
    if not other_id or other_id == c.get("id"):
        return

    from brain.relationships import ensure_relationship
    rel = ensure_relationship(c, other_id)
    tick = world.get("tick", 0)

    # Each character remembers when they last reported seeing each other
    # person, and only records a fresh sighting once 3+ hours have passed.
    # Alarming sightings used to bypass the gate entirely, which produced a
    # new memory every perception tick for as long as an old hostile
    # conflict stayed open -- they now have their own timer, same length,
    # so a routine sighting can't suppress an alarming one (or vice versa).
    urgent = _is_violent_or_illegal(other, world)
    key = "_last_urgent_sighting_tick" if urgent else "_last_sighting_observation_tick"
    last = rel.get(key)
    if last is not None and tick - last < SIGHTING_OBSERVATION_GAP_TICKS:
        return
    # Talking with them right now: the conversation is the memory of it (the user, 2026-12-10: three "You saw
    # Patrick Moore" in the same minute as the conversation with him). And the gate above lives on the relationship,
    # which another process's copy may not have: the memories themselves say whether one was written lately.
    if not urgent and (_talking_with(c, other_id, world) or _recent_sighting(c, other_id, tick)):
        rel[key] = tick
        return
    rel[key] = tick

    activity_desc = _describe_activity(other)
    mood = mind(other) or "neutral"
    name = other.get("name", "someone")

    # Per the user's explicit ask: real memory is imperfect -- which of
    # activity/mood/location actually stick (and how many) is randomized,
    # weighted toward keeping everything for an alarming sighting and
    # toward keeping only a random one or two details for a routine one.
    from systems.memory_detail import select_details, location_label, relationship_closeness, compute_drop_probability
    location = location_label(other, world)
    closeness = relationship_closeness(c, other_id)
    kept = select_details({"activity": activity_desc, "mood": mood, "location": location},
                           high_salience=urgent, closeness=closeness)

    parts = [f"You saw {name}"]
    if kept.get("location"):
        parts.append(f", {kept['location']}")
    if kept.get("activity"):
        parts.append(f", {kept['activity']}")
    text = "".join(parts) + "."
    if kept.get("mood"):
        text += f" They seemed {kept['mood']}."

    from brain.memory import store_memory
    store_memory(
        c,
        text,
        importance=0.6 if urgent else 0.25,
        tags=["sighting", "whereabouts"] + (["alarming"] if urgent else []),
        kind="sighting",
        tick=tick,
        people=[other_id],
        # An alarming sighting is important enough to skip the hourly
        # blur-into-a-summary pass and move to long-term memory exactly
        # as recorded -- see memory_consolidation.py's aggregate handling.
        aggregate=not urgent,
        drop_probability=compute_drop_probability(urgent, closeness),
    )

    # Compare with what was noted about them last time: the same everyday thing in
    # the same place twice running is worth worrying about (systems/pattern_concern.py).
    try:
        from systems.pattern_concern import check_sighting
        check_sighting(c, other, world, (other.get("activity") or {}).get("type"))
    except Exception:
        pass


def maybe_review_on_sighting(c, other, world):
    """other is the real character dict (world["characters"][id]) --
    same param shape as behavior_patterns.py::log_observation, called
    right alongside it."""
    other_id = other.get("id")
    if not other_id or other_id == c.get("id"):
        return

    from brain.relationships import ensure_relationship
    rel = ensure_relationship(c, other_id)
    cal = world.get("calendar", {})
    today = (cal.get("year"), cal.get("month"), cal.get("day"))
    if rel.get("_last_sighting_review_day") == today:
        return
    rel["_last_sighting_review_day"] = today

    recalled = memories_about(c, other_id, world)
    if recalled:
        c["_last_sighting_recall"] = {
            "other_id":   other_id,
            "other_name": other.get("name", "them"),
            "memories":   recalled,
            "tick":       world.get("tick", 0),
        }

    _review_social_contracts(c, other, world)


# =========================================================
# HEARSAY -- someone's name comes up in conversation, alongside real
# content (an observation, fact, complaint, description -- whatever the
# case). Unlike systems/conversation_analysis.py's own cued-recall
# mechanic (~15% chance, one random word, just RECALLS an existing
# memory), this is deterministic and STORES a new one: a substantive
# utterance naming someone the listener already knows always commits a
# real memory about that person. Called from analyze_message()
# alongside the existing cued-recall check.
# =========================================================

MENTION_MIN_WORDS = 4  # skips bare greetings/one-word replies -- everything else counts

_WORD_RE = re.compile(r"[A-Za-z']+")


def _mentioned_character_ids(listener, speaker, utterance, world):
    """Very simple name-matching -- no real NLP/entity-recognition
    exists anywhere in this codebase (confirmed via grep), so this
    mirrors the same soft, deterministic-keyword spirit systems/
    chores.py's zone/surface matching already uses. Scoped to the
    LISTENER's own known contacts (c["relationships"]) rather than every
    character in the world -- you can't form a specific memory about a
    particular "John" you've never met, even if a stranger's name
    happens to be John, and scanning the whole world every utterance
    would be needlessly expensive besides."""
    words = set(w.lower() for w in _WORD_RE.findall(utterance or ""))
    if not words:
        return []

    chars = world.get("characters", {})
    speaker_id = speaker.get("id")
    listener_id = listener.get("id")
    found = []
    for other_id in listener.get("relationships", {}):
        if other_id in (listener_id, speaker_id):
            continue
        other = chars.get(other_id)
        if not other:
            continue
        full_name = other.get("first_name") or other.get("name") or ""
        first = full_name.split()[0].lower() if full_name else ""
        if first and first in words:
            found.append(other_id)
    return found


def maybe_record_mentions(listener, speaker, utterance, world):
    if not utterance or len(utterance.split()) < MENTION_MIN_WORDS:
        return
    mentioned_ids = _mentioned_character_ids(listener, speaker, utterance, world)
    if not mentioned_ids:
        return

    from brain.memory import store_memory
    tick = world.get("tick", 0)
    for other_id in mentioned_ids:
        store_memory(
            listener, utterance, importance=0.45,
            tags=["mentioned", "conversation", "heard_about"],
            tick=tick, people=[other_id], source=speaker.get("id"),
            # The core content (what was said) fades on the same slow
            # word-detail schedule memories_about()'s own _fade_text
            # applies at recall time -- WHO told them fades first and
            # separately, via brain/memory.py's fading_details mechanism.
            fading_details=["source"],
        )
