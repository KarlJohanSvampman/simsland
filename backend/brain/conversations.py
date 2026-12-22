import uuid
import asyncio
import random

from brain.memory import (
    store_memory
)

from systems.social_models import (
    add_social_observation
)

from llm.cognition_jobs import (
    queue_social_reflection
)

from social.relationship_score import (
    relationship_score
)


# =========================================================
# SPEECH ACTS
# =========================================================

SPEECH_ACTS = [

    "question",

    "smalltalk",

    "joke",

    "compliment",

    "flirt",

    "comfort",

    "insult",

    "challenge",

    "defensive",

    "vulnerable",

    "brag",

    "gossip",

    "confession",

    "apology",

    "lie",

    "dismissive",

    "supportive",

    "awkward_silence",

    # Secondhand witness alert (systems/excuses.py's witnessed_offenses,
    # systems/conversation_analysis.py's apply_speech_act_analysis) — a
    # witness relaying a hostile act they saw to someone who wasn't there.
    "urgent_report",

    # Values/opinions discourse (systems/action_router.py's make_argument,
    # brain/opinions.py) — countering the last argument on a topic, or
    # introducing a new supporting point for one's own stance. Carries
    # extra metadata beyond speech_act alone: {topic, stance,
    # move: "counter"|"new_point", target_argument_id}, set on the
    # conversation message by the make_argument route.
    "argue"
]


# =========================================================
# ENSURE STORAGE
# =========================================================

def ensure_conversations(world):

    world.setdefault(
        "conversations",
        {}
    )


# =========================================================
# CREATE
# =========================================================

def create_conversation(

    world,

    participant_ids,

    topic="general",

    tone="neutral",

    medium="in_person"
):
    """participant_ids: list of 2+ character ids. Was a_id/b_id (fixed
    pair) before group-conversation support -- the one real external
    caller (get_or_create_conversation, called only from
    action_router.py::apply_speech()) was updated alongside this."""

    ensure_conversations(world)

    cid = (
        f"conv_{uuid.uuid4().hex[:8]}"
    )

    conv = {

        "id": cid,

        "participants": list(participant_ids),

        "topic": topic,

        "tone": tone,

        # "in_person" | "call" | "text" | "email" — set by whichever
        # action_router.py route created this conversation (apply_speech
        # for in-person/call, phone_send_text, computer_send_email).
        # Metadata only, doesn't change turn-taking/tone/history at all.
        "medium": medium,

        # Optional LLM-set framing ("argument", "negotiation", "persuasion",
        # "competition", "gossip", ...) — see action_router.py::apply_speech()
        # and context_builder.py's narrative phrasing. Not set here; can
        # change over the conversation's life, so it starts unset.
        "conversation_type": None,

        "history": [],

        "turn_owner": participant_ids[0],

        "active": True,

        "started_at":
            world["tick"],

        "last_update":
            world["tick"],

        # =================================================
        # EMOTIONAL CONVERSATION STATE
        # =================================================

        "tension": 0.0,

        "comfort": 0.0,

        "awkwardness": 0.0,

        "emotional_charge": 0.0,

        "dominance_balance": {},

        "attachment_signals": {},

        "unresolved_topics": []
    }

    world[
        "conversations"
    ][cid] = conv

    # A spoken conversation is live from now on: turn-taking and its ending are looked after by the floor loop
    # (systems/conversation_floor.py, core/active_loops.py) until it ends.
    from systems.conversation_floor import join_floor_loop
    join_floor_loop(world, conv)

    return conv


# =========================================================
# FIND
# =========================================================

def find_conversation(

    world,

    participant_ids,

    medium=None
):
    """Matches by exact participant SET -- a 3-person conversation is a
    different conversation from any 2-person subset of it, same as
    before this generalized from a fixed pair."""

    ensure_conversations(world)

    target = set(participant_ids)

    for conv in world[
        "conversations"
    ].values():

        if not conv.get("active"):
            continue

        participants = set(
            conv["participants"]
        )

        if participants == target and (medium is None or _same_medium(conv, medium)):

            return conv

    return None


def find_active_conversation_for(world, char_id):
    """Any active conversation `char_id` is currently a participant in,
    regardless of who else is in it -- unlike find_conversation() above
    (which needs the exact participant set up front), this is for a
    caller that only knows ONE side and wants "are they in a
    conversation right now at all." Shared by context_builder.py's
    leave_conversation offering-gate and action_router.py's
    _route_leave_conversation so the two can never disagree about what
    counts as "currently in one."""

    ensure_conversations(world)

    for conv in world["conversations"].values():
        if conv.get("active") and char_id in conv.get("participants", []):
            return conv

    return None


# =========================================================
# GET OR CREATE
# =========================================================

def get_or_create_conversation(

    world,

    participant_ids,

    topic="general",

    medium="in_person"
):

    # Only a conversation of the same kind carries on: a call or a text to someone you were just talking to face to
    # face is a new call / text thread, not more of that talk (live 2026-12-13: every call and text joined the
    # in-person conversation it followed -- "you walked off, where did you go?" -- and was filed as in person, so the
    # Comms tab never showed any).
    conv = find_conversation(

        world,

        participant_ids,

        medium
    )

    if conv:
        return conv

    # The same people again within the same minute: that is the talk that just ended (an unanswered question
    # ended as "ignored", a line that came a moment too late), carried on -- not a new conversation. Lines a few
    # seconds apart were showing up as three separate conversations.
    conv = _recently_ended(world, participant_ids, medium)
    if conv:
        reopen_conversation(world, conv)
        return conv

    return create_conversation(

        world,

        participant_ids,

        topic,

        medium=medium
    )


REOPEN_TICKS = 60


def _same_medium(conv, medium):
    return (conv.get("medium") or "in_person") == (medium or "in_person")


def _recently_ended(world, participant_ids, medium=None):
    target = set(participant_ids)
    t = world.get("tick", 0)
    best = None
    for conv in (world.get("conversations") or {}).values():
        if conv.get("active") or set(conv.get("participants") or []) != target:
            continue
        if medium is not None and not _same_medium(conv, medium):
            continue
        if conv.get("end_reason") in ("left", "resolved") or t - (conv.get("last_update") or 0) > REOPEN_TICKS:
            continue
        if best is None or (conv.get("last_update") or 0) > (best.get("last_update") or 0):
            best = conv
    return best


def reopen_conversation(world, conv):
    """Undo an ending that came too soon: active again, out of the archive until it really ends."""
    conv["active"] = True
    conv["_archived"] = False
    conv["end_reason"] = None
    f = conv.get("floor")
    if f:
        f["state"] = "open"
    from systems.conversation_archive import unarchive
    unarchive(world, conv["id"])
    from systems.conversation_floor import join_floor_loop
    join_floor_loop(world, conv)


def set_subject(conv, subject, by=None):
    """What the conversation is about right now, in words: kept on the conversation (and shown to everyone in it)
    so a talk about cleaning the room stays about cleaning the room."""
    subject = str(subject or "").strip()
    if not subject or subject.lower() in ("general", "incidental", "smalltalk", "small talk", "none", "null"):
        return
    if conv.get("subject") != subject:
        if conv.get("subject"):
            conv.setdefault("subject_history", []).append(conv["subject"])
        conv["subject"] = subject[:80]
        conv["subject_by"] = by


# =========================================================
# ADD MESSAGE
# =========================================================

def _normalize_utterance(text):
    return (text or "").strip().lower()


def add_message(

    world,

    conv,

    speaker_id,

    utterance,

    speech_act,

    topic,

    tick,
    tone="normal",
    perceived_tone=None
):
    from systems.speech_tone import normalize, effective_speech_act
    tone = normalize(tone)
    speech_act = effective_speech_act(utterance, speech_act, tone)

    # Confirmed live bug (player report: a conversation reads as a
    # monologue -- the same character says the same line 4+ times with
    # no reply in between): sim_loop.py's own AGENT_WAIT_BUDGET_SECONDS
    # abandon/retry mechanism can't literally duplicate-execute one
    # decision (an abandoned attempt only ever mutates a discarded,
    # never-persisted world snapshot), but its real side effect is that
    # the abandoned attempt's own state-advancing note_think() never
    # lands either -- so should_think() re-offers the SAME situation next
    # cycle, the character re-decides fresh, and with an unresolved
    # expectation/frustration that hasn't changed between prompts, the
    # LLM plausibly re-picks essentially the same line. Nothing here or
    # in apply_speech() ever gated on conv["turn_owner"], so character A
    # was always free to speak again before B's own turn ever landed.
    # Same idempotent-retry fix already applied to this exact bug class
    # in systems/proposals.py::propose() ("reusing an existing open
    # proposal... makes a retried decision idempotent") -- a genuine
    # repeat of the last line, same speaker, no reply in between, is
    # treated as the SAME retried decision rather than a new one: no
    # duplicate history entry, no duplicate memory, and (real fix for
    # cleanup_conversations()'s own missing mutual-participation check)
    # last_update is deliberately NOT refreshed, so a one-sided run like
    # this now actually ages toward the real silence timeout instead of
    # looking perpetually "active" forever.
    last = conv.get("history", [])[-1] if conv.get("history") else None
    if (last and last.get("speaker") == speaker_id
            and last.get("speech_act") == speech_act
            and _normalize_utterance(last.get("utterance")) == _normalize_utterance(utterance)):
        return

    try:                                                  # a call / text / email: on both message stores (systems/inbox.py)
        from systems.inbox import on_line
        on_line(world, conv, speaker_id, tick, utterance)
    except Exception as exc:                              # noqa: BLE001
        print(f"[conversations] phone log: {exc!r}")
    try:                                                  # anyone spying / listening in nearby hears it (systems/spying.py)
        from systems.spying import on_line as _overheard
        _overheard(world, conv, speaker_id, utterance)
    except Exception as exc:                              # noqa: BLE001
        print(f"[conversations] overheard: {exc!r}")

    update_conversation_tone(

        conv,

        speech_act
    )

    apply_conversation_dynamics(

        conv,

        speech_act
    )

    # Blush check — fire on all participants except the speaker
    participants = conv.get("participants", [])
    characters   = world.get("characters", {}) if world else {}
    for pid in participants:
        if pid == speaker_id:
            continue
        recipient = characters.get(pid)
        if recipient:
            maybe_blush_from_conversation(recipient, speech_act, topic, world)

    entry = {

        "speaker":
            speaker_id,

        "utterance":
            utterance,

        "speech_act":
            speech_act,
        "tone":
            tone,
        "perceived_tone":
            perceived_tone or tone,

        "topic":
            topic,

        "tick":
            tick
    }

    conv["history"].append(
        entry
    )

    conv["history"] = (
        conv["history"][-30:]
    )

    # face to face at all? (different rooms / no line of sight / out of earshot -> logged: systems/conversation_reach.py)
    try:
        from systems.conversation_reach import on_line
        on_line(world, conv, speaker_id)
    except Exception as e:
        print(f"[talk-reach] check failed: {e}", flush=True)

    conv["last_update"] = tick
    conv["turn_count"] = conv.get("turn_count", 0) + 1

    # =====================================================
    # SWAP TURN
    # =====================================================
    # Real round-robin (the old "first non-speaker in list order" logic
    # always handed the turn to the same person in a 3+-participant
    # conversation, never actually cycling past them) -- advance to
    # whoever comes after the SPEAKER in participants order, wrapping
    # around. For the 2-participant case this is identical to before
    # (the only other participant, every time).

    participants = conv["participants"]

    if speaker_id in participants and len(participants) > 1:

        idx = participants.index(speaker_id)
        conv["turn_owner"] = participants[(idx + 1) % len(participants)]

    else:

        for p in participants:

            if p != speaker_id:

                conv["turn_owner"] = p
                break

    # =====================================================
    # MEMORY STORAGE
    # =====================================================

    speaker = world[
        "characters"
    ].get(
        speaker_id
    )

    # One memory per person per conversation (not one per line): "Talked about general." repeated for every
    # line flooded the hour's log, and the hourly summary had nothing to say about it. The first line they say
    # writes it; systems/conversation_archive.py rewrites it with the real subject once the AI has tagged the talk.
    _written = conv.setdefault("_mem_written", [])
    if speaker and speaker_id in _written:
        speaker = None
    elif speaker:
        _written.append(speaker_id)

    if speaker:

        emotional_impact = (
            estimate_emotional_impact(
                speech_act
            )
        )

        store_memory(

            speaker,

            _conversation_memory_text(world, conv, speaker_id, topic, utterance),

            tags=[

                "conversation",

                topic,

                speech_act
            ],

            # Per the user's explicit ask: lets the frontend reliably match
            # this memory back to the full conversation it came from
            # (c.conversation_log entries already carry this same id, see
            # _archive_conversation() below) instead of guessing from tags/
            # timestamps.
            conv_id=conv.get("id"),

            people=[

                p for p in conv[
                    "participants"
                ]

                if p != speaker_id
            ],

            emotional_impact=
                emotional_impact,

            source="conversation",

            tick=tick
        )

    # =====================================================
    # OBSERVATION GENERATION
    # =====================================================

    generate_conversation_observations(

        world,

        conv,

        speaker_id,

        utterance,

        speech_act
    )

    # A child asking a grown-up something, or a grown-up answering one --
    # see systems/child_cognition.py.
    from systems.child_cognition import on_conversation_message
    on_conversation_message(world, conv, speaker_id, utterance, speech_act, tick)

    # Who has the ball now, and how long they get -- systems/conversation_floor.py.
    from systems.conversation_floor import on_message as _floor_on_message
    _floor_on_message(world, conv, speaker_id, utterance, speech_act, tick)

    # Was what was asked answered? A conversation ends once it is (systems/conversation_outcome.py).
    from systems.conversation_outcome import on_message as _outcome_on_message
    _outcome_on_message(world, conv, speaker_id, utterance, speech_act, tick)

    # "Please leave" / "come in" from someone who lives there, to a guest (systems/guests.py).
    from systems.guests import on_line as _guests_on_line
    _guests_on_line(world, conv, speaker_id, utterance)

    # Said: anyone who follows conversations hears of it (core/flow.py), and a conversation nobody adds to for
    # IDLE_TIMEOUT_SECONDS ends on its own timer -- re-armed by every line, instead of a sweep looking for quiet ones.
    from core.event_bus import emit
    emit("conversation.message", {"conv_id": conv.get("id"), "speaker_id": speaker_id,
                                  "character_ids": list(conv.get("participants") or [])})
    from cpl import shadow as _cpl_shadow                    # CPL_MODE=shadow: CPL follows along (cpl/shadow.py)
    if _cpl_shadow.active(world):
        _cpl_shadow.on_line(world, conv, speaker_id, utterance, speech_act)
    if conv.get("active"):
        from core import scheduler
        scheduler.schedule_in(world, "convidle", conv["id"], IDLE_TIMEOUT_SECONDS)

    # A line said is something happening: it pushes back the step timeout of everyone in it (systems/step_timeouts.py).
    from systems.step_timeouts import progress as _step_progress
    for pid in conv.get("participants") or []:
        other = (world.get("characters") or {}).get(pid)
        if other:
            _step_progress(other, world)

    # NOTE: reflection scheduling is handled by action_router.py's
    # apply_speech() after each turn so it is not duplicated here.


# =========================================================
# UPDATE TONE
# =========================================================

def update_conversation_tone(conv, speech_act):
    """Blend tone toward warm/tense/emotional based on recent act.
    Reads the tracked tension/comfort floats so the drift is gradual
    rather than an instant overwrite."""

    positive   = {"comfort", "joke", "flirt", "apology", "supportive", "compliment"}
    negative   = {"accuse", "insult", "threat", "dismissive", "challenge"}
    vulnerable = {"confession", "vulnerable"}

    tension = conv.get("tension", 0)
    comfort = conv.get("comfort", 0)

    if speech_act in positive:
        if comfort > 0.5:
            conv["tone"] = "warm"
        elif tension < 0.3:
            conv["tone"] = "warm"
        # else leave current tone — one kind act doesn't fix a tense room
    elif speech_act in negative:
        if tension > 0.4:
            conv["tone"] = "tense"
        elif conv.get("tone") == "warm":
            conv["tone"] = "neutral"
        else:
            conv["tone"] = "tense"
    elif speech_act in vulnerable:
        conv["tone"] = "emotional"


# =========================================================
# BLUSHING HOOK — called when a message is received
# =========================================================

# Map speech acts / topics to TOPIC_BLUSH keys in crushes.py
_SPEECH_ACT_TO_BLUSH_TOPIC = {
    "flirt":          "flirting",
    "sexual_advance": "sexual_advance",
    "confess_love":   "romance",
    "compliment":     "romance",
    "sexual_remark":  "sex",
    "discuss_sex":    "sex",
    "tease":          "general_awkward",
    "awkward_silence": "general_awkward",
}

_TOPIC_TO_BLUSH_TOPIC = {
    "romance":    "romance",
    "sex":        "sex",
    "intimacy":   "sex",
    "dating":     "romance",
    "crush":      "crush",
    "pregnancy":  "pregnancy",
    "nudity":     "nudity",
    "flirting":   "flirting",
}


def maybe_blush_from_conversation(c, speech_act, conv_topic, world):
    """
    Check whether character c should blush based on what was just said.
    Call this on the *recipient* of each message.
    """
    blush_topic = (
        _SPEECH_ACT_TO_BLUSH_TOPIC.get(speech_act) or
        _TOPIC_TO_BLUSH_TOPIC.get(conv_topic)
    )
    if not blush_topic:
        return
    try:
        from systems.crushes import apply_topic_blush
        apply_topic_blush(c, blush_topic, world)
    except Exception:
        pass


# =========================================================
# APPLY DYNAMICS
# =========================================================

def apply_conversation_dynamics(

    conv,

    speech_act
):

    if speech_act in [

        "insult",

        "accuse",

        "challenge",

        "dismissive"
    ]:

        conv["tension"] += 0.15

        conv["comfort"] -= 0.05

        conv["emotional_charge"] += 0.10

    elif speech_act in [

        "comfort",

        "supportive",

        "apology"
    ]:

        conv["comfort"] += 0.15

        conv["tension"] -= 0.05

    elif speech_act in [

        "flirt",

        "vulnerable",

        "confession"
    ]:

        conv["emotional_charge"] += 0.20

    elif speech_act == "awkward_silence":

        conv["awkwardness"] += 0.20

    # clamp

    conv["tension"] = clamp01(
        conv["tension"]
    )

    conv["comfort"] = clamp01(
        conv["comfort"]
    )

    conv["awkwardness"] = clamp01(
        conv["awkwardness"]
    )

    conv["emotional_charge"] = clamp01(
        conv["emotional_charge"]
    )


# =========================================================
# OBSERVATIONS
# =========================================================

def generate_conversation_observations(

    world,

    conv,

    speaker_id,

    utterance,

    speech_act
):

    speaker = world[
        "characters"
    ].get(
        speaker_id
    )

    if not speaker:
        return

    for pid in conv[
        "participants"
    ]:

        if pid == speaker_id:
            continue

        observer = world[
            "characters"
        ].get(pid)

        if not observer:
            continue

        observation = interpret_message_as_observation(

            speaker,

            utterance,

            speech_act
        )

        if not observation:
            continue

        add_social_observation(

            observer,

            speaker_id,

            observation,

            emotional_weight=
                estimate_emotional_impact(
                    speech_act
                )
        )


# =========================================================
# INTERPRET MESSAGE
# =========================================================

def interpret_message_as_observation(

    speaker,

    utterance,

    speech_act
):

    name = speaker["name"]

    mappings = {

        "compliment":
            f"{name} seemed supportive.",

        "flirt":
            f"{name} seemed flirtatious.",

        "insult":
            f"{name} came across as hostile.",

        "challenge":
            f"{name} seemed confrontational.",

        "vulnerable":
            f"{name} opened up emotionally.",

        "defensive":
            f"{name} seemed insecure.",

        "brag":
            f"{name} was trying to impress people.",

        "dismissive":
            f"{name} seemed dismissive.",

        "joke":
            f"{name} was playful.",

        "awkward_silence":
            f"The interaction became awkward."
    }

    return mappings.get(
        speech_act
    )


# =========================================================
# SHOULD REFLECT
# =========================================================

def should_trigger_reflection(

    speech_act,

    conv
):

    if speech_act in [

        "insult",

        "flirt",

        "confession",

        "vulnerable",

        "dismissive",

        "challenge",

        "supportive",

        "comfort"
    ]:

        return True

    if conv[
        "emotional_charge"
    ] > 0.6:

        return True

    return False


# =========================================================
# SCHEDULE REFLECTION
# =========================================================

def schedule_conversation_reflection(

    world,

    conv,

    speaker_id,

    utterance,

    speech_act,

    tick
):

    speaker = world[
        "characters"
    ].get(
        speaker_id
    )

    if not speaker:
        return

    for pid in conv[
        "participants"
    ]:

        if pid == speaker_id:
            continue

        observer = world[
            "characters"
        ].get(pid)

        if not observer:
            continue

        observer.setdefault(

            "pending_reflections",

            []
        )

        observer[
            "pending_reflections"
        ].append({

            "type":
                "conversation",

            "target_id":
                speaker_id,

            "reason":
                speech_act,

            "scheduled_tick":

                tick

                +

                random.randint(
                    30,
                    300
                ),

            "emotional_weight":
                estimate_emotional_impact(
                    speech_act
                ),

            "times_revisited":
                0,

            "observations": [

                {
                    "text":

                        interpret_message_as_observation(

                            speaker,

                            utterance,

                            speech_act
                        ),

                    "emotional_weight":

                        estimate_emotional_impact(
                            speech_act
                        )
                }
            ]
        })


# =========================================================
# COMPRESS MEMORY
# =========================================================

def _conversation_memory_text(world, conv, speaker_id, topic, utterance):
    names = [((world.get("characters") or {}).get(p) or {}).get("name") or "someone"
             for p in conv.get("participants", []) if p != speaker_id]
    who = " and ".join(names) or "someone"
    about = f" about {topic}" if topic and topic != "general" else ""
    medium = " on the phone" if conv.get("medium") == "phone" else ""
    said = (utterance or "").strip()
    if len(said) > 90:
        said = said[:87].rstrip() + "..."
    return f'Talked with {who}{medium}{about}. I said: "{said}"' if said else f"Talked with {who}{medium}{about}."


def compress_conversation_memory(

    speech_act,

    topic,

    utterance
):

    summaries = {

        "insult":
            f"Had a tense conversation about {topic}.",

        "flirt":
            f"Had a flirtatious interaction about {topic}.",

        "comfort":
            f"Had an emotionally supportive conversation.",

        "confession":
            f"Someone opened up emotionally.",

        "dismissive":
            f"Had an awkward dismissive interaction.",

        "supportive":
            f"Felt emotionally supported."
    }

    return summaries.get(

        speech_act,

        f"Talked about {topic}."
    )


# =========================================================
# IMPACT
# =========================================================

def estimate_emotional_impact(

    speech_act
):

    strong = {

        "insult",

        "flirt",

        "confession",

        "threat",

        "comfort"
    }

    medium = {

        "challenge",

        "dismissive",

        "supportive",

        "vulnerable"
    }

    if speech_act in strong:
        return 0.8

    if speech_act in medium:
        return 0.5

    return 0.2


# =========================================================
# CONVERSATION SCORE
# =========================================================

def conversation_score(

    c,

    other
):

    return relationship_score(

        c,

        other["id"]
    )


# =========================================================
# END INACTIVE
# =========================================================

# Per the user's explicit ask: each character keeps a durable log of their
# own conversations/dialogue, including calls and texts -- conv["history"]
# (add_message(), above) already carries the real exchange for any medium
# (apply_speech() threads in-person/call/text into the same conversation
# object), it just never survived past world["conversations"] itself
# (unindexed by character, and conv objects are never actually deleted, just
# marked inactive -- not something a character-scoped UI can use directly).
# Archived once, right here, at the one moment a conversation naturally
# closes (not per-message -- one real log entry per conversation).
CONVERSATION_LOG_CAP = 50


from systems.text_clean import clean_utterance

LOG_LINES_CAP = 400


def _people_key(entry):
    return frozenset(p.get("id") for p in entry.get("with", []))


def _merge_entry(into, entry):
    """Fold one finished conversation (`entry`) into the running thread `into` between the same people."""
    into.setdefault("conv_ids", [into.get("conv_id")])
    for cid in entry.get("conv_ids") or [entry.get("conv_id")]:
        if cid and cid not in into["conv_ids"]:
            into["conv_ids"].append(cid)
    into["conv_id"] = entry.get("conv_id") or into.get("conv_id")
    starts = [t for t in (into.get("started_tick"), entry.get("started_tick")) if t is not None]
    ends = [t for t in (into.get("ended_tick"), entry.get("ended_tick")) if t is not None]
    into["started_tick"] = min(starts) if starts else None
    into["ended_tick"] = max(ends) if ends else None
    mediums = into.setdefault("mediums", [into.get("medium", "in_person")])
    if entry.get("medium") and entry["medium"] not in mediums:
        mediums.append(entry["medium"])
    into["medium"] = entry.get("medium") or into.get("medium")
    if entry.get("topic") and entry["topic"] != "general":
        into["topic"] = entry["topic"]
    lines = into.setdefault("lines", [])
    for h in entry.get("lines", []):
        line = dict(h)
        line["utterance"] = clean_utterance(line.get("utterance"))
        if lines and lines[-1].get("speaker") == line.get("speaker")                 and _normalize_utterance(lines[-1].get("utterance")) == _normalize_utterance(line["utterance"]):
            lines[-1]["repeats"] = lines[-1].get("repeats", 1) + 1       # the same line said again: one line, said N times
            continue
        lines.append(line)
    into["lines"] = lines[-LOG_LINES_CAP:]


def add_to_conversation_log(c, entry):
    """All conversations between the same individuals live in ONE log object per character (a running thread): a finished
    conversation is appended to the thread with those people instead of becoming an entry of its own. Entries written before
    this (one per conversation) are folded together the first time it runs."""
    log = c.setdefault("conversation_log", [])
    if entry is not None:                  # None: just fold together what is already there
        log.append(entry)
    threads = {}
    merged = []
    for e in log:
        key = _people_key(e)
        if key in threads:
            _merge_entry(threads[key], e)
        else:
            e.setdefault("conv_ids", [e.get("conv_id")])
            for l in e.get("lines", []):
                l.setdefault("conv_id", e.get("conv_id"))
            threads[key] = e
            merged.append(e)
    for e in merged:                       # a thread that is a single conversation still gets its text cleaned
        for l in e.get("lines", []):
            l["utterance"] = clean_utterance(l.get("utterance"))
    merged.sort(key=lambda e: e.get("ended_tick") or 0)
    from systems.conversation_archive import trim_log
    c["conversation_log"] = trim_log(merged, CONVERSATION_LOG_CAP)


def _archive_conversation(world, conv):
    """A finished conversation is kept as its own record (systems/conversation_archive.py) -- one talk, start to end;
    talks between the same people are no longer folded into one running thread."""
    if conv.get("_archived"):
        return
    conv["_archived"] = True
    from systems.conversation_archive import archive
    archive(world, conv)


IDLE_TIMEOUT_SECONDS = 300     # a conversation nobody has added to for this long is over (was 120: live 2026-11-23,
                               # Anthony took 146 s to answer Christopher, the talk had been archived, his answer
                               # opened a new one)


def _scripted_hold(conv, world):
    from systems.talk_scripts import holds
    return holds(conv, world)


def _on_idle(world, entry):
    """A conversation's idle timer ran out (add_message re-arms it on every line)."""
    conv = (world.get("conversations") or {}).get(entry.get("key"))
    if not conv or not conv.get("active"):
        return
    if world.get("tick", 0) - (conv.get("last_update") or 0) < IDLE_TIMEOUT_SECONDS:
        return                              # a line came in through a path that did not re-arm the timer
    from systems.talk_scripts import holds
    if holds(conv, world):
        return                              # still being played out (a text can take hours to answer)
    from systems.conversation_floor import _end
    _end(world, conv, "idle")


from core import scheduler as _scheduler
_scheduler.register("convidle", _on_idle)


def cleanup_conversations(

    world,

    timeout=IDLE_TIMEOUT_SECONDS
):

    now = world["tick"]

    for conv in world.get(
        "conversations",
        {}
    ).values():

        if not conv.get("active"):
            # Catches both a conversation that just went inactive on an
            # earlier pass, AND any that were already inactive from before
            # this archiving existed at all -- _archive_conversation() is
            # itself idempotent (the _archived flag), so this is safe to
            # just try unconditionally every sweep.
            _archive_conversation(world, conv)
            continue

        if (

            now

            -

            conv["last_update"]

            >

            timeout
        ) and not _scripted_hold(conv, world):

            conv["active"] = False
            _archive_conversation(world, conv)


# =========================================================
# CLAMP
# =========================================================

def clamp01(v):

    return max(
        0.0,
        min(1.0, v)
    )
