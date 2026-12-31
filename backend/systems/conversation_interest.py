"""
conversation_interest.py

Per the user's explicit ask: when a NEW conversation starts (not each
follow-up message in an ongoing one), the listener's actual willingness to
engage right now is checked by the LLM -- topic, relationship, traits, mood,
and what they're already doing (a leisure activity, a chore, nothing) all
matter. A busy or uninterested listener can decline, with a real excuse
built from what they're actually doing, rather than always being available.

On acceptance, how INTO it the listener is also decides the conversation's
planned length (randomized within a range, not fixed) -- see
planned_length_ticks() below and systems/conversation_seating.py, which
uses it to prompt someone to sit or lean partway through a conversation
that runs long.
"""

import random


# How long (ticks) a conversation is expected to run, based on how willing
# the listener was -- randomized within the range at creation time, not a
# fixed number, so no two conversations play out on the same clock.
_LENGTH_RANGES_TICKS = {
    "engage_fully":   (600, 1800),   # 10-30 min -- genuinely into it
    "engage_briefly": (120, 420),    # 2-7 min -- polite, keeping it short
}
DEFAULT_ENGAGEMENT = "engage_briefly"

# Whether a conversation that runs past its own planned length prompts
# someone to suggest sitting/leaning at all -- randomized once per
# conversation, not guaranteed every time. See conversation_seating.py.
SEATING_SUGGESTION_CHANCE = 0.5


def _busy_description(c):
    act = c.get("activity") or {}
    act_type = act.get("type")
    if not act_type:
        return "not doing anything in particular"
    return (act.get("interaction") or act_type).replace("_", " ")


def protected_busy_reason(listener, world, besides=None):
    """Return a real interruption boundary, or None.

    Chores and leisure are pauseable when somebody approaches in person.
    A live conversation, phone call, or work meeting is not.
    `besides`: who is asking -- a conversation or call with them doesn't make the listener busy to them.
    """
    tick = world.get("tick", 0)
    if tick < (listener.get("_work_busy_until_tick") or 0):
        return "a work meeting"
    act = listener.get("activity") or {}
    if act.get("type") in {"work_phone_call", "video_call", "web_meeting", "work_meeting"}:
        return (act.get("interaction") or act.get("type")).replace("_", " ")
    try:
        from systems.voice_channels import on_call, talking_in_person
        if on_call(world, listener, besides=besides):
            return "a phone call"
        live = talking_in_person(world, listener, besides=besides)
        if live:
            chars = world.get("characters") or {}
            other_id = next((p for p in live.get("participants") or [] if p != listener.get("id")), None)
            other = chars.get(other_id) or {}
            return f"a conversation with {other.get('name') or 'someone'}"
    except Exception:                                     # noqa: BLE001
        pass
    return None


def _relationship_line(listener, other_id):
    rel = (listener.get("relationships") or {}).get(other_id) or {}
    if not rel:
        return "a stranger to them"
    labels = rel.get("labels") or []
    if (rel.get("friendship") or 0) >= 60:
        closeness = "someone close to them"
    elif (rel.get("familiarity") or 0) >= 20:
        closeness = "an acquaintance"
    else:
        closeness = "someone they barely know"
    return closeness + (f" ({', '.join(labels)})" if labels else "")


def _on_your_mind(listener, initiator, world):
    """The listener's own reasons to talk to them (systems/conversation_motivation.py, conversation_threads.py):
    something they've been wanting from this person, a question left open between them."""
    if not initiator.get("id"):
        return ""
    bits = []
    try:
        from systems.conversation_motivation import intentions_of
        from systems import conversation_registry as REG
        mine = [i for i in intentions_of(listener) if i.get("target_id") == initiator["id"] and i.get("strength", 0) >= 0.3]
        if mine:
            wants = (REG.intentions().get(mine[0]["intention"]) or {}).get("wants")
            if wants:
                bits.append(f" You've been wanting to {wants} with them.")
    except Exception:                                     # noqa: BLE001
        pass
    try:
        from systems.conversation_threads import between
        for t in between(world, listener.get("id"), initiator["id"], ("awaiting_response", "developing"))[:1]:
            bits.append(f" There's {t['subject']} still open between you.")
    except Exception:                                     # noqa: BLE001
        pass
    return "".join(bits)


def check_conversation_interest(listener, world, topic, initiator_id, medium="in_person"):
    accepted, engagement, text = check_and_answer(listener, world, topic, initiator_id, medium=medium)
    return accepted, engagement, (None if accepted else text)


def check_and_answer(listener, world, topic, initiator_id, said=None, medium="in_person", about=None):
    """check_conversation_interest(), told what was actually said, and giving the listener's first answer either way:
    (accepted, engagement, what they say back) -- their reply when they'll talk, the excuse when they won't. Used for
    a conversation written as a whole (systems/talk_scripts.py): live 2026-11-28 the first answer was a stock "Yeah?
    Make it quick" right after a whole request, as if the request had never been made."""
    return _check(listener, world, topic, initiator_id, said, medium, about)


def _check(listener, world, topic, initiator_id, said=None, medium="in_person", about=None):
    """Returns (accepted: bool, engagement: str, excuse: str|None).
    `engagement` is the choice: "engage_fully"/"engage_briefly" when accepted (feeds planned_length_ticks()),
    "decline_busy"/"decline_uninterested" when not; `excuse` is the listener's own reason, said instead, when declining.

    Asked for (2026-11-22): less rejecting, and a real reason when they do say no. The model is told that most people
    stop and answer someone they know, even if only to say what they're in the middle of; it gives the reason in the
    listener's own words; and it is told when they have already turned this person down lately. No session history
    (it used to carry the last answers along -- a run of "decline_uninterested" fed the next one), no reply cache, and
    no answer from the model is a brief yes, never a dice roll.

    about: {"line", "position", "engagement"} -- where the topic is on the listener's own list
    (systems/topic_lists.py). That decides whether they want to; the model finds the words, and can still say they're
    too busy."""
    busy = _busy_description(listener)
    protected = protected_busy_reason(listener, world, besides=initiator_id)
    if medium == "in_person" and protected:
        _, words = _ask(listener, world, (
            f"You are {listener.get('name', 'someone')}, in the middle of {protected}. "
            f"{((world.get('characters') or {}).get(initiator_id) or {}).get('name') or 'Someone'} comes up to you"
            + (f" and says: \"{str(said).strip()[:300]}\"" if said else "") + ". You can't talk to them now.\n\n"
            "Reply with exactly two lines:\nCHOICE: decline_busy\nREASON: what you say to them, one short sentence in your own words"))
        return False, "decline_busy", words
    initiator = (world.get("characters") or {}).get(initiator_id) or {}
    who = (initiator.get("name") or "Someone")
    try:                                                  # they were looking for this very person: glad, not busy
        from systems.house_search import looking_for
        if looking_for(listener, world, initiator_id):
            if not about or about["position"]:
                return True, "engage_fully", None
    except Exception:                                     # noqa: BLE001
        pass
    from systems.rejection import declined_recently
    n = declined_recently(listener, initiator_id, world)
    history = (f" You have already turned {who.split(' ')[0]} down {n} time{'s' if n != 1 else ''} today."
               if n else "")
    history += _on_your_mind(listener, initiator, world)
    what = (f"{who} says to you: \"{str(said).strip()[:300]}\"" if said else
            f"{who} wants to talk to you about \"{topic}\".")
    prompt = (
        f"You are {listener.get('name', 'someone')}. Traits: {', '.join(listener.get('traits') or []) or 'none listed'}.\n"
        f"{what} You are currently {busy}. "
        f"They are {_relationship_line(listener, initiator_id)}.{history}\n\n"
        + (about["line"] + "\n\n" if about else
           "Most people stop and answer someone they know, at least briefly -- even busy, they say what they're in the "
           "middle of. Only turn them down for a real reason, and say what it is.\n\n") +
        "Reply with exactly two lines:\n"
        "CHOICE: engage_fully | engage_briefly | decline_busy | decline_uninterested\n"
        + ("REASON: what you say back to them right now, in your own words -- one short sentence that answers what they "
           "said (if you'll talk), or the real reason you won't"
           if said else
           "REASON: what you say to them, in your own words (one short sentence; for a decline, the real reason)")
    )
    choice, reason = _ask(listener, world, prompt)
    if about and not about["position"]:
        return False, "decline_uninterested", reason
    if about and choice != "decline_busy":
        return True, about["engagement"], (reason if said and choice != "decline_uninterested" else None)
    if choice is None:
        return True, DEFAULT_ENGAGEMENT, None
    if choice == "decline_busy" and medium == "in_person":
        # Ordinary activities are interruptible. The model may still refuse
        # deliberately via decline_uninterested.
        return True, "engage_briefly", reason
    if choice == "decline_busy":
        return False, choice, reason
    if choice == "decline_uninterested":
        return False, choice, reason
    return True, choice, (reason if said else None)


_CHOICES = ("engage_fully", "engage_briefly", "decline_busy", "decline_uninterested")


def _ask(listener, world, prompt):
    """(choice, reason) from the model, or (None, None) when it gave nothing usable."""
    try:
        from llm.llm_gate import run_llm_call, gate_failed
        from llm.llm_client import call_llm_safe
        raw = run_llm_call(call_llm_safe(
            [{"role": "system", "content": "You decide, in character, whether to stop and talk. Two lines only."},
             {"role": "user", "content": prompt}],
            char_id=listener.get("id"), max_tokens=60, use_cache=False))
        if gate_failed(raw) or not isinstance(raw, str):
            return None, None
    except Exception:                                     # noqa: BLE001
        return None, None
    choice, reason = None, None
    for line in raw.splitlines():
        key, _, val = line.partition(":")
        key, val = key.strip().upper(), val.strip().strip('"')
        if key == "CHOICE":
            v = val.lower().replace(" ", "_")
            choice = next((c for c in _CHOICES if c in v), None)
        elif key == "REASON" and val:
            reason = val[:200]
    if choice is None:                                    # a bare id, as the old prompt asked for
        low = raw.lower()
        choice = next((c for c in _CHOICES if c in low), None)
    if choice and reason is None:                         # their words without the label (live 2026-12-31): the line in quotes
        said = [l.strip() for l in raw.splitlines() if l.strip().startswith('"')]
        reason = said[0].strip('" ,')[:200] if said and len(said[0]) > 4 else None
    return choice, reason


def planned_length_ticks(engagement):
    lo, hi = _LENGTH_RANGES_TICKS.get(engagement, _LENGTH_RANGES_TICKS[DEFAULT_ENGAGEMENT])
    return random.randint(lo, hi)
