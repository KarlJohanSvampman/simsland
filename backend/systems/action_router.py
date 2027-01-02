from systems.occupancy import occupy as _occupy  # one activity at a time (systems/occupancy.py)
# =========================================================
# ACTION ROUTER
# Translates LLM action + speech output into world state
# changes. Called from agent_loop.process_decision.
# =========================================================

import re
import time
import random

from systems.activities import get_phase_animation, get_clean_animation
from systems.navigation import plan_character_route
from core.tick_schedule import TICK_RATE_SECONDS
from systems.build_up import builds


# =========================================================
# SPEECH BUBBLE DURATION (sim ticks)
# =========================================================

SPEECH_BUBBLE_TICKS = 16   # how many ticks the bubble stays visible


# =========================================================
# ANIMATION STATE MAP
# Maps action type → animation_state string used by frontend
# =========================================================

_ACTION_ANIMATION = {
    "interact":   "interact",
    "eat":        "eat",
    "sleep":      "sleep",
    "work":       "work",
    "socialize":  "talk",
    "speak":      "talk",
    "move":       "walk",
    "wait":       "idle",
    "call":       "phone",
    "text":       "phone",
}


# =========================================================
# APPLY SPEECH
# Stores utterance on the character so the frontend can
# display it as a speech bubble.
# =========================================================

def _answering(c, world, target_id):
    """True when c holds the floor (systems/conversation_floor.py) of an active conversation with target_id."""
    from cpl.participants import answering
    return answering(c, world, target_id)


UNHEARD_RAISE_TICKS = 60        # not heard by someone this recently: the next line to them is called out (volume "high")


DOORSTEP_TALK = 6               # tiles: someone at the door and someone just inside can talk


def _elsewhere(c, other):
    if not other:
        return False
    if other.get("off_grid"):
        return True
    if (c.get("building_id") or None) == (other.get("building_id") or None):
        return False
    return abs(float(c.get("x") or 0) - float(other.get("x") or 0)) + abs(float(c.get("y") or 0) - float(other.get("y") or 0)) > DOORSTEP_TALK


GO_OVER_AGAIN_S = 120


def _go_over_first(c, world, target_id, utterance, speech):
    """Walk to the person instead of talking at them through a wall. True: the line isn't said (now). Calling out on
    purpose (a yell, a plan's own line) is still said from where they stand."""
    other = (world.get("characters") or {}).get(target_id)
    if not other or speech.get("scripted") or speech.get("medium", "in_person") != "in_person" \
            or str(speech.get("volume") or "").lower() in ("high", "loud", "intense") or re.match(r"^\s*\**\s*(YELL|SHOUT)\s*:", utterance or "", re.I) \
            or not c.get("building_id") or other.get("building_id") != c["building_id"] or other.get("x") is None:
        return False
    from cpl import participants as _parts
    heard, reach = _parts.earshot(world, c, other, "medium")
    if heard or reach.get("talking_range"):               # near enough: if they don't hear, it's the noise
        return False
    tick, last = world.get("tick", 0), c.get("_going_over") or {}
    first = str(other.get("name") or "them").split(" ")[0]
    if last.get("to") == target_id and tick - last.get("tick", 0) < GO_OVER_AGAIN_S:
        return True                                       # on their way, or couldn't get there: no talking at the wall
    if _movement_blocked(c):
        return False                                      # tied up here: they may call out
    c["_going_over"] = {"to": target_id, "tick": tick}
    _route_move(c, world, {"type": "move", "target": target_id})
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"{first} is in another part of the house and wouldn't hear you, so you're going over to them first. Say it when you're there.")
    return True


def apply_speech(c, world, speech):
    """
    speech = {
        "target":      str | None,
        "speech_act":  str,   e.g. "greet", "ask", "declare"
        "topic":       str,
        "utterance":   str    -- the actual text to display
    }
    """
    if not speech:
        return

    from systems.text_clean import clean_utterance, without_labels
    utterance = clean_utterance(without_labels(clean_utterance(speech.get("utterance", "")), c.get("name")))
    if not utterance:
        return
    speech["utterance"] = utterance

    # One-way expressions (exclaim/mutter/vent/yell, or the model's REMARK line) --
    # no conversation, no default listener, no floor. systems/expressions.py.
    from systems.expressions import is_expression, express
    if is_expression(speech):
        express(c, world, speech)
        return

    tick = world.get("tick", 0)
    speech_act = speech.get("speech_act", "speak")
    topic = speech.get("topic", "")
    target_id = speech.get("target")

    # Confirmed live bug (real player report): a spoken line with no
    # resolved target used to become a floating, ambient utterance that
    # never threaded into a real conversation at all -- below, `listener`
    # stayed None, so the entire conversation block (a real conversation
    # object, waking the listener specifically, scheduling their reply)
    # never ran; the only fallback was a weak "wake up to 4 nearby people"
    # ambient nudge. Per the user's own framing, you don't need to know
    # someone's name for your words to reach them if they're standing
    # right there -- default to whoever's most clearly co-present
    # (perception.py's own "visibility" score, the same field this
    # codebase already uses elsewhere to pick the single most-attention-
    # grabbing nearby person) so ordinary conversation still threads
    # properly even when the LLM didn't -- or, mid some other narrated
    # activity, couldn't cleanly -- name anyone.
    from cpl import participants as _parts            # who it is for, and whether it can reach them (cpl/participants.py)
    target_id = _parts.addressee(c, target_id, utterance, world)
    if target_id:
        other = (world.get("characters") or {}).get(target_id)
        from systems.child_adult_contact import reject as _reject_child_contact
        blocked = _reject_child_contact(c, other, world, speech.get("medium", "in_person"))
        if blocked:
            from brain.cognition_scheduler import wake_character
            wake_character(c, world, "cant_talk", {"line": blocked})
            return

    # What they're going for with this person (systems/conversation_acts.py): the line carries the act -- and the
    # speech act the tone / relationship analysis reacts to (praise -> compliment, rage -> insult, ...)
    try:
        from systems.relationship_recovery import check_intent      # "hurt" only when the line reads hurtful
        if check_intent(c, speech, world, target_id):
            speech_act = speech.get("speech_act", speech_act)
    except Exception as exc:                          # noqa: BLE001
        print(f"[action_router] intent check: {exc!r}")
    try:
        from systems.conversation_acts import stamp_speech
        if stamp_speech(c, speech, world, target_id):
            speech_act = speech["speech_act"]
            topic = speech.get("topic") or topic
    except Exception as exc:                          # noqa: BLE001
        print(f"[action_router] conversation act: {exc!r}")
    try:                                              # a kid calls their mother Mom, not "Rebecca" (systems/family_address.py)
        from systems.family_address import fix_vocative
        fixed = fix_vocative(world, c, target_id, utterance)
        if fixed != utterance:
            utterance = speech["utterance"] = fixed
    except Exception as exc:                          # noqa: BLE001
        print(f"[action_router] family address: {exc!r}")

    # A conversation written as a whole (systems/talk_scripts.py): while one runs, the script speaks for both of them --
    # nothing they say to each other on their own is said; just after one ends, not a new one yet.
    from systems import opening_line as _opening
    from systems import talk_scripts as _talk
    _scripted = _talk.enabled(world) and bool(target_id) and speech.get("medium", "in_person") in _talk.SCRIPTED_MEDIUMS
    _no_script = _script_started = False
    # -- a text thread trickling in over hours doesn't keep them from talking face to face or calling (live 2026-12-28).
    _same_kind = _talk.LIVE_MEDIUMS if speech.get("medium", "in_person") in _talk.LIVE_MEDIUMS else (speech.get("medium"),)
    if _scripted and _talk.active_between(world, c["id"], target_id, _same_kind):
        return
    if _scripted and _talk.just_finished(world, c["id"], target_id):
        from brain.conversations import find_conversation as _find_conv
        if not _find_conv(world, [c["id"], target_id]):
            return

    # Whoever starts it doesn't start by putting it off (systems/opening_line.py)
    if target_id and _opening.starting(world, c["id"], target_id, speech.get("medium", "in_person")):
        said = _opening.tidy(utterance)
        if said is None:
            return                                        # they leave it for later, then: nothing is said
        utterance = speech["utterance"] = said
        # ... nor by asking where they are, when they're standing right there
        if speech.get("medium", "in_person") == "in_person" and not speech.get("scripted") and _opening.in_front(c, target_id):
            said = _opening.they_are_here(utterance)
            if said is None:
                who = str(((world.get("characters") or {}).get(target_id) or {}).get("name") or "They").split(" ")[0]
                from brain.cognition_scheduler import wake_character
                wake_character(c, world, "cant_talk", {"line": (
                    f"{who} is right here in front of you: there's no need to ask where {who} is or call {who} over, and no time was "
                    f"agreed for being here. If you want something from {who}, say what it is; otherwise get on with something else.")})
                return
            utterance = speech["utterance"] = said

    # Said once: the same line to the same person again is dropped (systems/speech_repeat.py) -- unless it is an answer.
    # Someone holding the floor of a live conversation with this person is being waited on: "Okay!" or "Yeah!" said twice
    # in half an hour is ordinary talk, and dropping it made the other person's wait run out -- the conversation ended
    # as "ignored" and they remembered being ignored by someone who had answered.
    if _parts.repeat_dropped(c, world, utterance, target_id):
        return

    # Talking to someone who is asleep (live 2026-11-23: Pamela, five times in a row, "Daniel, wake up hon, I'm making
    # dinner...", "Daniel, buddy, I need to get some water" -- each a conversation that died unheard). A wake-up call
    # wakes them, and the line goes on as usual; anything else is said aloud to nobody, and the speaker is told.
    # A text or an email isn't spoken: it lands on their phone whether they're asleep or not (live 2026-12-15: Daniel's
    # text to a sleeping Pamela was "said aloud to nobody" and never arrived).
    if target_id and speech.get("medium", "in_person") not in ("text", "email") \
            and _speak_to_sleeper(c, world, target_id, utterance, speech):
        return
    # To someone in another house (live 2026-12-28: Christopher, 9, at the neighbours' at midnight: "Hey, where's Mom?",
    # "Mom, I couldn't find you anywhere" -- to his mother, asleep at home): nothing is said, and they know why.
    if target_id and speech.get("medium", "in_person") == "in_person" and _elsewhere(c, (world.get("characters") or {}).get(target_id)):
        who = ((world.get("characters") or {}).get(target_id) or {}).get("name") or "They"
        line = f"{who.split(' ')[0]} isn't here, so there was nobody to say that to. Go to them, or call or text."
        known = c.setdefault("cognition", {}).setdefault("staged_knowledge", [])
        if line not in known:
            known.append(line)
        return
    # Someone awake in another room, or too far for an ordinary voice: go over first (the user, 2026-12-28: "talking
    # through a wall" -- Patrick and Christopher, a room apart, said a dozen lines the other never heard).
    if target_id and _go_over_first(c, world, target_id, utterance, speech):
        return
    # Talking into silence, or speaking as the other person (systems/conversation_health.py) -- live 2026-11-25:
    # Anthony asked Alexander "What's really going on here?" a dozen times with no answer, and one of his lines was
    # really Alexander's ("It's not just about your entry, Anthony").
    if target_id and (_talking_into_silence(c, world, target_id) or _speaking_as_other(c, world, target_id, utterance)):
        return

    # Volume (see brain/perception.py's VOLUME_TIERS) -- explicit caller
    # value wins (e.g. a future hostile-action shout), otherwise inferred
    # from the same signals already tracked elsewhere: an "argument"
    # conversation_type on this message, or an active conflict between
    # these two parties already in its heated_argument/shouting_match
    # fight_stage (systems/conflict_pipeline.py). Plain conversation stays
    # "medium" (default speaking volume).
    # Ball discipline (systems/conversation_floor.py): while the other person
    # holds the floor and is still within their time to respond, a line from
    # the speaker is dropped rather than talking over them -- the stale-context
    # pile-ups where both sides keep opening the conversation.
    if _parts.floor_blocks(world, c["id"], target_id, speech.get("medium", "in_person")):
        return

    volume = speech.get("volume")
    _yell = re.match(r"^\s*\**\s*(YELL|SHOUT)\s*:\s*", utterance or "", re.I)
    if _yell:                                        # "SAY: YELL: Dinner's ready!" -- calling out on purpose
        utterance = utterance[_yell.end():].strip() or utterance
        speech["utterance"] = utterance
        volume = "high"
    if not volume and target_id:
        from systems.conversation_floor import repeat_volume
        volume = repeat_volume(world, c["id"], target_id)
    if not volume and target_id:
        # they weren't heard a moment ago (systems/conversation_reach.py::note_unheard): this time they call out
        un = c.get("_unheard") or {}
        if un.get("target") == target_id and tick - (un.get("tick") or 0) <= UNHEARD_RAISE_TICKS:
            volume = "high"
    if not volume:
        if speech.get("conversation_type") == "argument":
            volume = "high"
        else:
            volume = "medium"
            if target_id:
                from social.confrontations import active_between
                _conf = active_between(world, c["id"], target_id)
                if _conf and _conf.get("stage_idx", 0) >= 1:          # heated discussion or worse: raised voices
                    volume = "high"

    c["current_speech"] = {
        "utterance":      utterance,
        "speech_act":     speech_act,
        "topic":          topic,
        "target":         target_id,
        "volume":         volume,
        # NOT the `medium` local var -- that's not assigned until further
        # down this same function (confirmed: referencing it here would
        # have been a real NameError, caught before ever running live).
        "medium":         speech.get("medium", "in_person"),
        "expires_at_tick": tick + SPEECH_BUBBLE_TICKS,
    }

    # Store in conversation log too
    c.setdefault("speech_log", [])
    c["speech_log"].append({
        "tick":      tick,
        "utterance": utterance,
        "target":    target_id,
    })
    c["speech_log"] = c["speech_log"][-20:]   # keep last 20

    from core.event_bus import emit
    emit("speech_spoken", {
        "character_id": c["id"], "utterance": utterance,
        "target_id": target_id, "speech_act": speech_act,
        "x": c.get("x"), "y": c.get("y"), "building_id": c.get("building_id"),
    })

    # =====================================================
    # THREAD INTO A REAL CONVERSATION
    # apply_speech() used to be a dead end — no conversations entry ever
    # got created here, so build_active_conversations()'s "it's your turn
    # to respond" context and conversations.py's whole tone/dynamics/
    # memory/observation machinery (add_message()) never fired for
    # LLM-driven speech, only for the (separately broken) templated
    # activity path. See the LLM-conversations plan for the full trace.
    # =====================================================
    listener = world.get("characters", {}).get(target_id) if target_id else None
    medium = speech.get("medium", "in_person")

    # Text is asynchronous and must not interrupt a live face-to-face talk or
    # call. It still arrives in the inbox and can be answered afterwards.
    if listener and medium in ("text", "email"):
        from systems.voice_channels import on_call, talking_in_person
        if on_call(world, listener) or talking_in_person(world, listener):
            from systems.inbox import record
            record(world, c, medium, "out", target_id, utterance, note="sent while they were occupied")
            record(world, listener, medium, "in", c["id"], utterance,
                   note="deferred until current conversation ends")
            listener.setdefault("_deferred_messages", []).append({
                "from": c["id"], "medium": medium, "text": utterance,
                "sent_tick": tick, "available_after": tick,
            })
            return

    # Said aloud to someone who can't hear it (too far away / through walls -- the same test perception uses): it is
    # still said (the bubble shows, people nearby hear it), but it doesn't reach them -- no line in a conversation, no
    # "X just said to you". The speaker notices they weren't heard (go over, or call out louder: repeat_volume above
    # raises the voice on a repeat). Conversations used to carry on between rooms like this, line after line.
    if listener and speech.get("medium", "in_person") == "in_person":
        from systems.conversation_reach import note_unheard
        _heard, _reach = _parts.earshot(world, c, listener, volume)
        if not _heard:
            # a plan's own line (brain/actionplans: "Dinner's ready!") has already done its work -- the plan doesn't
            # stop to wonder whether it was heard; anything else, the speaker notices
            note_unheard(world, c, listener, utterance, _reach, tell_speaker=not speech.get("scripted"))
            return

    # Reachability -- only meaningful for a live call: a text/email always
    # "sends" and just sits unread, matching how those mediums really work,
    # but a call needs someone to actually answer. Previously apply_speech()
    # connected unconditionally regardless of the recipient's phone state
    # (phone_is_usable() already existed and gated the *caller's* own use at
    # _require_phone(), but was never consulted for the listener side) --
    # this is the answering-machine gate: no answer leaves a voicemail in
    # the recipient's inbox instead of threading a live conversation.
    medium = speech.get("medium", "in_person")
    if listener and medium == "call":
        from cpl.lifecycle import interrupt as _cpl_interrupt   # a call to someone mid-conversation interrupts it
        _cpl_interrupt(world, listener["id"], by=c["id"], kind="phone", channel="in_person")
        if not _parts.channel_open(world, listener, medium):
            from cpl import shadow as _cpl_shadow
            if _cpl_shadow.active(world):
                _cpl_shadow.on_unreachable(world, c, listener, medium, topic, utterance)
            from systems import voicemail          # who called and what about, in their inbox and in what they know
            voicemail.leave(world, c, listener, said=utterance, topic=topic)
            return

    if listener:

        from brain.conversations import get_or_create_conversation, add_message, find_conversation

        topic_for_interest = topic or "general"
        # Per the ChatGPT-proposed communication.call.incoming situation
        # (evaluated against this codebase and adopted where it fit): a
        # call is the one medium where the recipient answering at all is
        # itself a real choice, same as approaching someone in person --
        # unlike in_person this never gated a call before, so a call
        # always connected instantly the moment the phone was merely
        # usable and the listener wasn't at work, with zero say in the
        # matter (not busy with something they'd rather not drop, not
        # simply not wanting to deal with this caller right now). text
        # stays ungated -- it's async by nature, the listener can always
        # just not reply, so gating at send time buys nothing a real
        # reply-or-don't already covers.
        from brain.conversations import _recently_ended
        # Scripted (systems/talk_scripts.py): any new conversation -- in person, a call, a text, an email -- is asked first
        # and then written as a whole.
        _script_this = _scripted and medium in _talk.SCRIPTED_MEDIUMS and not find_conversation(world, [c["id"], target_id], medium)
        _defer_opener = _script_this and medium == "call"       # said once they pick up, after their "Hello?"
        _no_script = False
        is_new_conversation = _script_this or (
            medium in ("in_person", "call") and not find_conversation(world, [c["id"], target_id], medium)
            and not _recently_ended(world, [c["id"], target_id], medium))

        # Still waiting on an answer from someone else: don't open a second conversation in the same minute (a line
        # to somebody new while your question hangs is you not waiting for the reply).
        if is_new_conversation:
            from brain.conversations import REOPEN_TICKS
            for _other in (world.get("conversations") or {}).values():
                if not _other.get("active") or c["id"] not in (_other.get("participants") or []):
                    continue
                _hist = _other.get("history") or []
                if _hist and _hist[-1].get("speaker") == c["id"] and tick - (_hist[-1].get("tick") or 0) < REOPEN_TICKS:
                    return

        # Per the user's explicit ask: a NEW conversation isn't automatic --
        # the listener's real willingness to engage right now (their
        # relationship to the initiator, their traits/mood, and what they're
        # already doing -- a leisure activity, a chore, nothing) is checked
        # by the LLM first. Only gates a BRAND NEW conversation, never every
        # follow-up message in an ongoing one. Declining doesn't create/
        # thread a conversation object at all -- the listener just gives a
        # real, specific excuse instead.
        if is_new_conversation:
            from systems.conversation_interest import check_conversation_interest, planned_length_ticks, SEATING_SUGGESTION_CHANCE
            _first_answer = None
            # what it's about, and how far down the listener's own list that is (systems/topic_lists.py)
            _list = _about = None
            try:
                from systems import topic_lists as _TL
                _list = _TL.settle(c, listener, world, speech, utterance)
                if _list:
                    topic = topic_for_interest = _list.get("subject") or _TL.name(world, _list["category"], _list.get("topic")).lower()
                    if not _list.get("need"):
                        _st = _TL.stance(listener, c, world, _list)
                        _about = dict(_st, line=_TL.said_to_listener(world, _list, _st, (c.get("name") or "them").split(" ")[0]))
            except Exception as exc:                      # noqa: BLE001
                print(f"[action_router] topic list: {exc!r}")
                _about = None
            if _script_this and (medium != "call" or _about):         # told what was said: their first answer answers it
                from systems.conversation_interest import check_and_answer
                accepted, engagement, _said_back = check_and_answer(
                    listener, world, topic_for_interest, c["id"], said=utterance, medium=medium, about=_about)
                excuse = None if accepted else _said_back
                _first_answer = _said_back if accepted and medium != "call" else None
            else:
                accepted, engagement, excuse = check_conversation_interest(
                    listener, world, topic_for_interest, c["id"], medium=medium)
            if _about and accepted:
                _TL.common_interest(c, listener, world, _list["category"])
            elif _about and engagement == "decline_uninterested":
                _TL.turned_down(c, listener, world, _list["category"])
                _alt = _about.get("instead")
                if _alt and _script_this and _TL.position(c, listener, world, _alt):       # ... but they both like this
                    _list = _TL._with_belief(listener, c, world, {"category": _alt, "topic": None, "subject": None,
                                                                  "instead_of": _list["category"], "raised_by": listener["id"]})
                    _TL.common_interest(c, listener, world, _alt)
                    accepted, engagement, _first_answer = True, "engage_fully", excuse
                    excuse, topic = None, _TL.name(world, _alt).lower()
                elif medium in ("in_person",):            # a polite no to the topic, not to the person
                    from brain.memory import store_memory
                    store_memory(c, f"{(listener.get('name') or 'They').split(' ')[0]} isn't interested in talking about "
                                    f"{_TL.name(world, _list['category']).lower()}.", importance=0.3, tags=["conversation"],
                                 people=[listener["id"]], tick=tick, source="conversation")
                    from systems.incidental_speech import fire_incidental
                    fire_incidental(listener, "decline", excuse, world, target_id=c["id"])
                    return
            if not accepted and _script_this and medium in ("text", "email"):
                _no_script = True        # a text left unanswered: it arrives, nothing is written, nobody is told why
                from systems.talk_scripts import alert as _alert
                _alert(world, listener, medium, c["id"], utterance)
            elif not accepted:
                # remembered, compared with last time, followed up ("what are you busy with?") -- systems/rejection.py
                from systems.rejection import on_rejected
                on_rejected(world, c, listener, excuse, "busy" if engagement == "decline_busy" else "uninterested")
                from cpl import shadow as _cpl_shadow
                if _cpl_shadow.active(world):
                    _cpl_shadow.on_declined(world, c, listener, medium, topic, excuse)
                if medium == "call":
                    # A declined call leaves a real voicemail (the same
                    # answering-machine path just above for an unusable/
                    # busy phone) rather than the caller's words vanishing
                    # with no trace -- the excuse is the *reason* they
                    # didn't pick up, not something the caller ever hears.
                    from systems import voicemail
                    voicemail.leave(world, c, listener, said=utterance, topic=topic, excuse=excuse)
                else:
                    from systems.incidental_speech import fire_incidental
                    fire_incidental(listener, "decline", excuse, world, target_id=c["id"])
                return

        conv = get_or_create_conversation(
            world, [c["id"], target_id], topic=topic or "general",
            medium=speech.get("medium", "in_person"),
        )

        if is_new_conversation:
            conv.pop("talk", None)
            if _list:
                conv["talk"] = _list
            conv["planned_length_ticks"] = planned_length_ticks(engagement)
            conv["will_suggest_seating"] = builds(c, "suggests_sitting", SEATING_SUGGESTION_CHANCE)
            conv["seating_suggested"] = False

        # Personal per-participant conversation goals (systems/
        # conversation_goals.py) -- assigned lazily/idempotently for
        # whichever side hasn't formed one yet, so both directions are
        # populated from the first exchange rather than only the speaker.
        from systems.conversation_goals import assign_conversation_goal
        assign_conversation_goal(c, world, conv, target_id)
        assign_conversation_goal(listener, world, conv, c["id"])

        # Optional LLM-set framing (argument, negotiation, persuasion, ...).
        # Simple overwrite, not a state machine — a conversation drifting
        # from small talk into an argument is realistic, and either
        # participant can steer it.
        conversation_type = speech.get("conversation_type")
        if conversation_type:
            conv["conversation_type"] = conversation_type

        if not _defer_opener:
            if speech.get("cpl"):
                c["_cpl_turn"] = speech["cpl"]                  # read by cpl/shadow.py::on_line as the line is added
            add_message(
                world, conv, c["id"], utterance, speech_act,
                topic or conv.get("topic", "general"), tick
            )
            c.pop("_cpl_turn", None)
            _last = (conv.get("history") or [{}])[-1]
            if speech.get("conv_act") and _last.get("speaker") == c["id"]:
                _last["conv_act"] = speech["conv_act"]          # what the other answers to (systems/conversation_acts.py)
                _last["conv_topic"] = speech.get("topic")
            if _last.get("speaker") == c["id"]:
                try:                                             # an echo? agreed to an offer? (systems/conversation_loops.py)
                    from systems.conversation_loops import on_line as _loops_line
                    _loops_line(world, conv, c["id"], utterance, speech.get("conv_act"),
                                speech.get("topic") if speech.get("conv_act") else None)
                except Exception as exc:                      # noqa: BLE001
                    print(f"[action_router] conversation loops: {exc!r}")
            try:                                                 # they've talked now; the act's topic is remembered
                from systems.catch_up import on_line as _catch_up_line
                _catch_up_line(world, c, listener, topic=speech.get("topic") if speech.get("conv_act") else None,
                               act=speech.get("conv_act"))
            except Exception as exc:                          # noqa: BLE001
                print(f"[action_router] catch-up: {exc!r}")

            # What the line does once it reaches them -- subject and social reading, pattern concern, the impact ledger,
            # memory acknowledgement, dialogue memory, reactions, the relationship, analysis and reflections: subscribers
            # to a delivered line, run here in that order (cpl/adapters/line_effects.py).
            import cpl.adapters.line_effects  # noqa: F401 -- registers them
            from cpl.adapters.events import deliver
            deliver(world, {"speaker": c, "listener": listener, "conv": conv, "utterance": utterance,
                            "speech_act": speech_act, "topic": topic, "tick": tick, "medium": medium, "volume": volume,
                            "speech": speech, "conversation_type": conversation_type, "target_id": target_id})

        if _script_this and not _no_script:
            _talk.start(world, conv, c, listener, medium, opener=utterance, engagement=engagement,
                        opener_said=not _defer_opener, first_answer=_first_answer,
                        opener_act=speech_act, opener_topic=speech.get("subject") or topic, talk=_list if is_new_conversation else None)
            _script_started = True

    # =====================================================
    # WAKE LISTENERS — see brain/cognition_scheduler.py. A directed line
    # wakes only its target; an untargeted/ambient line wakes up to 4
    # nearby people by visibility (capped so a shout in a crowded room
    # doesn't stampede everyone present into a simultaneous LLM call on a
    # 2-slot Ollama budget).
    #
    # Deliberately emit-only here, not a direct wake_character() call —
    # this runs inside the speaker's own agent worker thread, but the
    # listener(s) may be a different character concurrently being
    # processed by their own worker thread this same tick. Mutating
    # another character's cognition dict from off-thread would race;
    # routing through core/event_bus.py's emit() (thread-safe) + the
    # heard_speech subscription in core/event_handlers.py (applied at
    # flush(), main-thread-only, after all workers finish) avoids that.
    # =====================================================
    from core.event_bus import emit

    if listener and not _script_started and not _no_script:     # a scripted conversation answers from its script
        emit("heard_speech", {
            "listener_id": listener["id"], "speaker_id": c["id"],
            "speaker_name": c.get("name") or c["id"], "utterance": utterance,
        })
    else:
        nearby = (c.get("perception") or {}).get("visible_people", [])[:4]
        for entry in nearby:
            listener_id = entry.get("id")
            if not listener_id:
                continue
            emit("heard_speech", {
                "listener_id": listener_id, "speaker_id": c["id"],
                "speaker_name": c.get("name") or c["id"], "utterance": utterance,
            })


# =========================================================
# APPLY SPEECH TO GROUP
# A new, separate entry point for real 3+-participant conversations
# (e.g. a news-triggered debate -- see systems/reading_process.py) --
# apply_speech() above is left completely untouched, since every one of
# its downstream calls (get_or_create_conversation before this change,
# analyze_message, push_conversation_reaction, apply_interaction) is
# written for exactly one listener. Rather than teach all of those
# single-listener functions about groups, this loops each of them once
# per OTHER participant -- each listener gets their own analysis/
# reaction/relationship update off the one shared conversation object,
# which is actually more correct than a single blended one would be.
# =========================================================

_WAKE_CALL_RE = re.compile(r"(?i)\b(wake up|get up|rise and shine|time to get up|up you get)\b")


MAX_UNANSWERED_RUN = 2     # lines in a row with no answer; the next one isn't said


def _talking_into_silence(c, world, target_id):
    from brain.conversations import find_conversation
    from systems.conversation_health import unanswered_run
    conv = find_conversation(world, [c["id"], target_id])
    if not conv or not conv.get("active"):
        return False
    n = unanswered_run(conv, c["id"])
    if n < MAX_UNANSWERED_RUN:
        return False
    from brain.cognition_scheduler import wake_character
    who = (world.get("characters", {}).get(target_id) or {}).get("name") or "They"
    wake_character(c, world, "cant_talk", {"line": (
        f"{who} hasn't answered your last {n} lines. Don't keep talking at them: wait for an answer, or let it go "
        f"and get on with something else.")})
    return True


def _speaking_as_other(c, world, target_id, utterance):
    """A line that calls the speaker by their own name is the other person's line, written by mistake."""
    mine = ((c.get("name") or "").split() or [""])[0]
    theirs = (((world.get("characters", {}).get(target_id) or {}).get("name") or "").split() or [""])[0]
    if len(mine) < 2 or mine.lower() == theirs.lower():
        return False
    if not re.search(rf"(?:^|[.!?]\s+|,\s*){re.escape(mine)}\s*[,.!?]", utterance or "", re.I):
        return False
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "cant_talk", {"line": (
        f"You started to answer as if you were {theirs}, calling yourself \"{mine}\". You are {c.get('name')}: "
        f"say what YOU say to {theirs}.")})
    return True


def _speak_to_sleeper(c, world, target_id, utterance, speech):
    """True when the line was handled because its listener is asleep (and so is not to be delivered)."""
    target = world.get("characters", {}).get(target_id)
    if not target:
        return False
    from systems.social import why_cant_talk
    if why_cant_talk(target) != "asleep":
        return False
    who = target.get("name") or "they"
    from systems.waking import _age as _w_age
    if _WAKE_CALL_RE.search(utterance) or _w_age(c) < 10:
        # "wake up" said to them -- or a small child at a sleeping parent's bed -- is waking them, if it can't wait
        # (systems/waking.py); not urgent: they're told to let them sleep, and the line isn't delivered
        from systems.waking import wake
        why = " ".join(str(x) for x in (utterance, speech.get("reason") or "") if x)
        if wake(world, c, target, why):
            return False                   # awake now: the line is delivered as usual
        return True
    from systems.expressions import express
    express(c, world, {**speech, "speech_act": "mutter"})
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "cant_talk", {"line": (
        f"{who} is asleep and didn't hear a word of that. If it really can't wait, wake them up (\"wake up\"); "
        f"otherwise let them sleep and get on with it yourself.")})
    return True


def apply_speech_to_group(c, world, speech, participant_ids):
    """speech: same shape as apply_speech()'s, but "target" is ignored --
    participant_ids (list, including the speaker c) defines who's in the
    conversation. Returns the conversation dict, or None if the speech
    was empty."""
    if not speech:
        return None

    from systems.text_clean import clean_utterance
    utterance = clean_utterance(speech.get("utterance", ""))
    if not utterance:
        return None

    # Said once (systems/speech_repeat.py) -- a group line is logged with no single target.
    from systems.speech_repeat import is_repeat
    if is_repeat(c, world, utterance, None):
        return None

    tick = world.get("tick", 0)
    speech_act = speech.get("speech_act", "speak")
    topic = speech.get("topic", "")

    c["current_speech"] = {
        "utterance":       utterance,
        "speech_act":      speech_act,
        "topic":           topic,
        "target":          None,
        "volume":          speech.get("volume") or "high",
        "expires_at_tick": tick + SPEECH_BUBBLE_TICKS,
    }

    c.setdefault("speech_log", [])
    c["speech_log"].append({"tick": tick, "utterance": utterance, "target": None})
    c["speech_log"] = c["speech_log"][-20:]

    from brain.conversations import get_or_create_conversation, add_message
    from systems.reactions import push_conversation_reaction
    from brain.relationships import apply_interaction
    from systems.conversation_analysis import analyze_message, should_schedule_reflection
    from systems.conversation_goals import assign_conversation_goal, check_goal_trending
    from core.event_bus import emit

    conv = get_or_create_conversation(
        world, participant_ids, topic=topic or "general", medium="in_person",
    )
    conversation_type = speech.get("conversation_type")
    if conversation_type:
        conv["conversation_type"] = conversation_type

    add_message(world, conv, c["id"], utterance, speech_act, topic or conv.get("topic", "general"), tick)

    characters = world.get("characters", {})
    topic_str = topic or conv.get("topic", "general")
    for listener_id in participant_ids:
        if listener_id == c["id"]:
            continue
        listener = characters.get(listener_id)
        if not listener:
            continue

        assign_conversation_goal(c, world, conv, listener_id)
        assign_conversation_goal(listener, world, conv, c["id"])

        push_conversation_reaction(listener, speech_act, tick)
        apply_interaction(c, listener, speech_act)
        if speech_act == "flirt":
            _maybe_trigger_jealousy(c, listener, world)
        result = analyze_message(world, conv, c, listener, utterance, speech_act)
        check_goal_trending(conv, listener, topic_str)

        if should_schedule_reflection(result):
            listener.setdefault("pending_reflections", []).append({
                "type":           "conversation",
                "target_id":      c["id"],
                "reason":         speech_act,
                "scheduled_tick": tick + random.randint(50, 300),
                "observations":   result.get("observations", []),
            })

        topic_str = topic or conv.get("topic", "general")
        if topic_str not in ("general", "incidental") and topic_str not in listener.get("opinions", {}):
            listener.setdefault("pending_reflections", []).append({
                "type":           "form_opinion",
                "topic":          topic_str,
                "reason":         f"{c.get('name', 'Someone')} brought this up in conversation.",
                "scheduled_tick": tick + random.randint(20, 120),
            })

        emit("heard_speech", {
            "listener_id": listener_id, "speaker_id": c["id"],
            "speaker_name": c.get("name") or c["id"], "utterance": utterance,
        })

    return conv


# =========================================================
# CLEAR EXPIRED SPEECH
# Call each tick to expire speech bubbles.
# =========================================================

def clear_expired_speech(c, world):
    tick = world.get("tick", 0)
    speech = c.get("current_speech")
    if speech and tick >= speech.get("expires_at_tick", 0):
        c["current_speech"] = None
    elif speech:                        # the bubble goes when it expires, whether or not anything else happens then
        from brain import agent_wake
        from core.clock import now_ts
        from core.tick_schedule import TICK_RATE_SECONDS
        agent_wake.wake_at(c, world, now_ts(world) + (speech.get("expires_at_tick", 0) - tick) * TICK_RATE_SECONDS,
                           "speech_expires")


# =========================================================
# ROUTE MOVE
# =========================================================

def _movement_blocked(c):
    """
    True if this character is physically unable to move right now.
    Centralizes every reason movement should no-op — see
    systems/grapple.py (wrestle/hold restraint), systems/health.py's
    severity-driven postures (apply_severity_consequences), and
    death/unconsciousness — so _route_move/_route_turn_and_run and
    context_builder.py::build_available_actions() never disagree about
    what's live.
    """
    if c.get("alive") is False:
        return True
    if c.get("posture") == "incapacitated":
        return True
    if c.get("grappled_by") or c.get("grappling"):
        return True
    if c.get("held_by") or c.get("holding"):
        return True
    if c.get("activity"):
        return True
    return False


def _tell_busy(c, world, action):
    """A move refused because they're in the middle of something was dropped silently, so the model asked again and
    again (live 2026-12-08: Daniel, "move to the armchair" three times in a minute while sitting in it)."""
    act = c.get("activity") or {}
    what = str(act.get("interaction") or act.get("type") or "something").replace("_", " ")
    target = action.get("target")
    if target and target in (act.get("target_id"), c.get("seat_prop_id")):
        line = f"You're already there -- you're in the middle of {what} at it."
    else:
        seated = str(act.get("anchor_name") or "").startswith("anchor_sit") or act.get("interaction") in ("sit", "sit_down_seat")
        line = (f"You're sitting down ({what}) -- stand up first, then go." if seated
                else f"You can't walk off right now: you're in the middle of {what}. Finish or stop that first.")
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": line})
    except Exception:                                   # noqa: BLE001
        pass


NEXT_TO = 2.0                  # tiles: beside someone
MOVE_LOOP_S = 20 * 60          # going to the same place this often ...
MOVE_LOOP_TIMES = 3            # ... this many times, with nothing done in between, is a loop
MOVE_KINDS = ("move", "jog_to", "sneak_to")


def _move_loop(c, world, target_id):
    """Walking to the same person or room again and again with nothing done in between (live 2026-12-16: Patrick
    "towards Alexander Carter" five times, Rachel kitchen -> living room -> kitchen six times in four minutes). The third
    time within MOVE_LOOP_S: they're told, and don't go. Any other action resets it (route_action)."""
    tick = world.get("tick", 0)
    log = [e for e in c.get("_move_log") or [] if tick - e[1] <= MOVE_LOOP_S]
    same = [e for e in log if e[0] == target_id]
    rooms = [e for e in log if str(e[0]).startswith("room:")]
    pacing = str(target_id).startswith("room:") and len(rooms) >= 2 * MOVE_LOOP_TIMES - 1 \
        and len({e[0] for e in rooms}) <= 2
    if len(same) >= MOVE_LOOP_TIMES - 1 or pacing:
        c["_move_log"] = []
        chars = world.get("characters") or {}
        where = (chars.get(target_id) or {}).get("name") or str(target_id).split(":")[-1].replace("_", " ")
        line = (f"You keep going to {where} without doing anything there. Decide what you actually want -- say it, "
                f"do it, or drop it and do something else.")
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": line})
        return True
    log.append((target_id, tick))
    c["_move_log"] = log[-12:]
    return False


def _route_move(c, world, action, mode="walk"):
    """
    action: {"type": "move"|"jog_to"|"sneak_to", "target": id}
    mode selects the animation_state (and, via
    movement.py::_current_move_speed(), the matching speed field) --
    "walk" for plain move, "jog"/"sneak" for the two faster/quieter modes.
    Sprint isn't offered here: it's reserved for turn_and_run's panic
    flight, not a voluntary pace choice.
    """
    if _movement_blocked(c):
        if c.get("activity") and c.get("alive") is not False:
            _tell_busy(c, world, action)
        return

    # Moving always clears a leaning posture
    if c.get("posture") == "leaning_wall":
        from systems.posture import set_posture
        set_posture(c, world, "standing")
        c["leaning_wall_id"] = None

    target_id = action.get("target")
    if not target_id:
        return
    if _move_loop(c, world, target_id):
        return

    # A room of the building ("towards the kitchen") -- brain/action_resolver.py
    # resolves those to "room:<building_id>:<room_id>" (systems/room_targets.py).
    from systems.room_targets import (is_room_target, room_destination,
                                      is_building_target, building_destination)
    # A household's home ("Susan Moreau's house"): their front door, or inside if it's
    # this character's own home (systems/room_targets.py).
    if is_building_target(target_id):
        dest = building_destination(world, c, target_id)
        if not dest:
            return
        x, y, inside = dest
        c["move_target"] = {
            "x": x,
            "y": y,
            "target_id": target_id,
            "target_type": "building",
            "inside": inside,
        }
        if plan_character_route(world, c, x, y):
            c["animation_state"] = mode
            from systems.movement import start_moving
            start_moving(c, world)
        return

    if is_room_target(target_id):
        dest = room_destination(world, target_id)
        if not dest:
            return
        x, y, room = dest
        # Already in that room: there is nowhere to go. Say so instead of "heading to the kitchen" while standing in it
        # (live, 2026-11-02: Robert Okafor, over and over).
        from systems.room_assignment import room_at
        if room_at(world, c.get("x", 0), c.get("y", 0)) == target_id[len("room:"):]:
            c["move_target"] = None
            c["is_moving"] = False
            label = str(room.get("type") or room.get("id") or "room").replace("_", " ")
            cog = c.setdefault("cognition", {})
            cog.setdefault("staged_knowledge", []).append(
                f"You're already in the {label} -- there's nowhere to walk to. To reach someone in another room, go "
                f"into their room, or call out to them.")
            return
        c["move_target"] = {
            "x": x,
            "y": y,
            "target_id": target_id,
            "target_type": "room",
            "room_type": room.get("type"),
        }
        if plan_character_route(world, c, x, y):
            c["animation_state"] = mode
            from systems.movement import start_moving
            start_moving(c, world)
        return

    # Find target position from characters or props
    chars = world.get("characters", {})
    if target_id in chars:
        # Someone they can't see, last seen here at home: look for them -- room to room, calling their name
        # (systems/house_search.py) -- rather than walking straight to wherever they really are.
        if not action.get("_found"):
            from systems.house_search import should_search, start as _search
            if should_search(c, world, target_id) and _search(c, world, target_id, "to go to them"):
                return
        t = chars[target_id]
        if abs(t.get("x", 0) - c.get("x", 0)) + abs(t.get("y", 0) - c.get("y", 0)) <= NEXT_TO and \
                t.get("building_id") == c.get("building_id"):
            # already beside them: walking "towards" them again does nothing -- do what you came for
            c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                f"You're right next to {(t.get('name') or 'them').split(' ')[0]} already. Say or do what you came "
                f"for (speak, help, give, show...), or leave them be.")
            return
        c["move_target"] = {
            "x": t.get("x", 0),
            "y": t.get("y", 0),
            "target_id": target_id,
            "target_type": "character",
        }
        if plan_character_route(world, c, t.get("x", 0), t.get("y", 0)):
            c["animation_state"] = mode
            from systems.movement import start_moving
            start_moving(c, world)
        return

    # world["props"] is a list, not a dict keyed by id -- see
    # systems/props.py::get_prop_by_id() (the convention used everywhere
    # else in this file). The previous `target_id in world["props"]`
    # dict-style lookup here always failed silently, meaning "move"
    # targeting a prop has never actually worked; jog_to/sneak_to share
    # this same fix.
    from systems.props import get_prop_by_id
    p = get_prop_by_id(world, target_id)
    if p:
        # To where it's used from, not into it; and on getting there (or if already there), do what they came for
        # (systems/move_purpose.py).
        from systems.move_purpose import move_to_prop
        move_to_prop(c, world, p, action, mode)
        return


# =========================================================
# SCAFFOLD ACTIVITY
# Wraps a bare activity dict in the phase/duration/tick
# fields that execute_activity() requires.
# =========================================================

# Per the user's explicit ask: no single generic catch-all for every
# interaction Simsland's content actually has (a flat 600 masked how long
# should genuinely vary by WHAT is being done) -- one deliberate entry per
# real anchor interaction that exists in the game's props (see any prop
# template's anchors), a handful of top-level action types, and only a
# small, clearly-labeled last resort for anything genuinely new/unlisted.
_INTERACTION_DURATIONS = {
    # top-level action types (not a specific prop interaction)
    "socialize":  900,    # 15 sim-minutes -- a real chat, not an instant blip
    "sleep":      28800,  # overridden per-character -- see _sleep_duration_ticks
    "eat":        720,
    "cook":       1200,
    "work":       28800,  # overridden per-character -- see _work_duration_ticks
    "interact":   5,      # generic dispatch label itself, no interaction named (was 60)
    "wait":       120,
    "retrieve_phone": 300,
    "check_device": 300,
    "coffee":          180,
    "sit_down_seat":   300,   # a real pause, not a placeholder leisure session --
                              # see _route_sit_down's own note on pairing this with
                              # an actual seated activity (watch TV, eat, computer, ...)
    "check_on_kids":   180,   # a real but brief bedside stop, not an instant blip

    # real anchor interactions (systems/*.py prop templates)
    "open_fridge":     10,
    "drink":           60,
    "get_water":       60,
    "use_tap":         5,
    "wash_hands":      60,
    "brush_teeth":     90,
    "grab_towel":      5,
    "hang_towel":      5,
    "toggle_light":    5,
    "toggle_room_lights": 5,
    "add_laundry":     60,
    "adjust_brightness": 5,
    "browse":          180,
    "browse_shelf":    60,
    "charge":          10,
    "check_mail":      30,
    "check_time":      5,
    "computer_use":    1800,
    "dispose_trash":   15,
    "take_out_trash":  300,
    "do_laundry":      300,
    "flush_toilet":    5,
    "grab_drink":      15,
    "grab_item":       10,
    "lie":             30,
    "open_storage":    15,
    "prepare_food":    900,
    "shower":          720,
    "sit":             300,
    "store_drink":     10,
    "use_atm":         30,
    "use_microwave":   60,
    "use_toilet":      150,
    "wash_dishes":     300,
    "watch_tv":        2700,   # 45 min, matches the automatic hobby system's own "watch_tv" value
    # actions that never had a time of their own and ran on the old 60 s fallback (the fallback is 5 s now, for prop
    # interactions nobody timed -- these get real times instead)
    "lie_down": 900, "drive_car_to": 60, "read": 1200, "write_diary": 900,
    "phone": 60, "phone_check": 60, "phone_read_text": 60, "phone_send_text": 90, "phone_call": 300, "phone_answer": 300,
    "computer_news": 600, "computer_wiki_research": 900, "computer_job_search": 900, "computer_apply_for_job": 1200,
    "computer_order_item": 300, "computer_order_service": 300, "computer_list_service_options": 300,
    "computer_list_stocks": 300, "computer_check_stock_value": 120, "computer_buy_stock": 120, "computer_sell_stock": 120,
    "browse_darknet_market": 600, "browse_second_hand_marketplace": 600, "buy_prop_item_second_hand": 120,
    "sell_prop_item_second_hand": 120, "estimate_avg_sell_value": 60, "order_darknet_listing": 120, "order_taxi": 60,
    "check_computer_history": 120,
    # live (2026-12-15): these had no time and ended after 5 seconds
    "computer_game": 3600, "computer_videos": 2400, "computer_social_media": 1200, "computer_window_shopping": 1200,
    "computer_dating": 900, "computer_check_email": 300, "computer_send_email": 600, "computer_respond_email": 600,
    "computer_browse_web": 2400, "computer_search_web": 900, "computer_download_media": 1200,
    "computer_ai_generation": 1800, "computer_stream": 2700, "computer_debate": 1800, "file_taxes": 3000,
}
_FALLBACK_INTERACTION_DURATION = 5    # anything without its own time above (the user, 2026-12-15: was 60)

def _scaffold(c, world, activity_type, target_id=None,
              interaction=None, duration=None):
    """Return a fully scaffolded activity dict -- or, if the character is
    ALREADY mid-way through this exact activity (same type/target/
    interaction, still within its own duration), the existing one, untouched.

    Confirmed live bug: every _scaffold() call built a brand new dict with
    phase_started_tick reset to "now", with no check for whether one was
    already running. A decision source (LLM or middleware) that picks the
    same real action again -- while mid-activity, on some short idle-cadence
    recheck -- silently restarted it from 0% every time: the progress bar
    read as frozen (or oscillating near 0%), and it could never actually
    finish. This is the one shared choke point every route (_route_interact,
    _route_eat, socialize, jog/sit_ups/..., ...) already goes through, so
    protecting it here covers all of them at once rather than trusting each
    route (and both brains) to independently avoid re-triggering."""
    current = c.get("activity")
    if (current and current.get("phase") == "using"
            and current.get("type") == activity_type
            and current.get("target_id") == target_id
            and current.get("interaction") == interaction
            and world.get("tick", 0) - current.get("phase_started_tick", 0) < current.get("duration", 0)):
        return current

    if duration is None:
        duration = _INTERACTION_DURATIONS.get(
            interaction or activity_type,
            _FALLBACK_INTERACTION_DURATION
        )

    act = {
        "type":               activity_type,
        "phase":              "using",      # router actions start at 'using' (already at target)
        "phase_started_tick": world.get("tick", 0),
        "duration":           duration,
        "state":              {},
    }

    if target_id:
        act["target_id"] = target_id

    if interaction:
        act["interaction"] = interaction

    return act


# =========================================================
# ROUTE INTERACT
# =========================================================

INTERACT_WALK_RADIUS = 1   # already "here" if within this many tiles


def _walk_target_for(prop, interaction, world=None, c=None):
    """A real, walkable point to route to for this prop -- its own anchor for
    the given interaction if it has one (never the prop's own (x, y): that
    tile is usually the prop's own solid footprint, and routing straight onto
    it can never resolve -- confirmed live: a character stuck endlessly
    "trying to get to the fridge"). Falls back to the prop's position only
    when it genuinely has no anchor data at all (better than refusing to
    move; matches this route's old, pre-existing assumption). With the world: the floor next to it (systems/prop_spots.py)."""
    from systems.prop_spots import standing_spot
    for anchor in prop.get("anchors", []):
        if anchor.get("interaction") == interaction:
            return standing_spot(world, prop, anchor, c)
    if prop.get("anchors"):
        first = prop["anchors"][0]                        # just going over to it: beside it, whatever it is used for
        return standing_spot(world, prop, first if interaction else {"dx": first.get("dx", 0), "dy": first.get("dy", 0)}, c)
    return standing_spot(world, prop, None, c) if prop.get("x") is not None else (0, 0)


# Confirmed already built: systems/seating_planner.py's find_free_seats()/
# SEATING_PREFERRED already do real seat-finding (and, for the automatic
# hobby-queue path, carrying a chair over) for desk-style activities -- this
# reuses that same "is there a free seat already near the target" lookup for
# the decision-driven _route_interact path, which never called it before.
# Only the "already close enough, just sit" half is reused here; carrying a
# chair over needs the activity_queue task machinery the automatic path
# runs on, which this simpler direct-scaffold route doesn't.
_INTERACTIONS_PREFERRING_A_SEAT = {"computer_use", "eat"}


def _seat_near(world, prop, interaction):
    """A free, already-nearby seat for this interaction, or None -- see
    systems/seating_planner.py (the same lookup the automatic hobby system
    uses for use_computer/work/pay_bills/...)."""
    if interaction not in _INTERACTIONS_PREFERRING_A_SEAT:
        return None
    return _seat_near_point(world, prop["x"], prop["y"])


def _seat_near_point(world, x, y):
    """Same lookup as _seat_near(), against a bare point rather than a prop
    -- reused for sitting down near an already-seated conversation partner
    (find_free_seats/_dist_between_props only ever read .x/.y, so a plain
    point works exactly like a prop or a character here)."""
    from systems.seating_planner import find_free_seats, NEARBY_THRESHOLD, _dist_between_props
    near = {"x": x, "y": y}
    seats = find_free_seats(world, near_prop=near)
    if seats and _dist_between_props(seats[0], near) <= NEARBY_THRESHOLD:
        return seats[0]
    return None


def _own_seat_anchor(prop, interaction):
    """The prop's own free seat anchor for this interaction (anchor_sit*), if it has one."""
    for a in prop.get("anchors") or []:
        if (a.get("interaction") == interaction and str(a.get("name") or "").startswith("anchor_sit")
                and not a.get("occupied_by")):
            return a
    return None


def _sit_on_prop(c, world, prop, anchor, interaction):
    """Walk (standing) to the seat anchor and sit down on arrival -- systems/activities.py sits anyone arriving at an
    anchor_sit* anchor; already there, sit straight away."""
    from systems.occupancy import reserve_anchor
    from systems.posture import set_posture
    from systems.props import prop_distance
    reserve_anchor(c, prop, anchor)
    c["seat_prop_id"] = prop["id"]
    act = {"type": "interact", "target_id": prop["id"], "interaction": interaction, "anchor_name": anchor["name"],
           "duration": _INTERACTION_DURATIONS.get(interaction, _FALLBACK_INTERACTION_DURATION), "state": {},
           "phase_started_tick": world.get("tick", 0)}
    if prop_distance(c, prop) > INTERACT_WALK_RADIUS:
        if c.get("posture") != "standing":
            set_posture(c, world, "standing")
        from systems.navigation import plan_character_route
        wx, wy = _walk_target_for(prop, interaction, world, c)
        if plan_character_route(world, c, wx, wy):
            c["animation_state"] = "walk"
            from systems.movement import start_moving
            start_moving(c, world)
        c["activity"] = _occupy(c, world, {**act, "phase": "walking"})
    else:
        set_posture(c, world, "sitting_seat")
        c["building_id"] = prop.get("building_id")
        c["activity"] = _occupy(c, world, _scaffold(c, world, "interact", target_id=prop["id"], interaction=interaction))
        c["activity"]["anchor_name"] = anchor["name"]
        c["animation_state"] = get_phase_animation(interaction, "using")
    prop["occupied_by"] = c["id"]


def _sit_in(c, world, seat):
    """Reserve and enter a seat directly (character already close enough, or
    close enough after the caller's own walk) -- shared by _route_interact's
    seat-near-a-desk case and speak/socialize's sit-near-a-seated-partner
    case."""
    from systems.occupancy import find_free_anchor, reserve_anchor
    from systems.posture import set_posture
    anchor = find_free_anchor(seat, "sit")
    if anchor:
        reserve_anchor(c, seat, anchor)
    c["seat_prop_id"] = seat["id"]
    set_posture(c, world, "sitting_seat")


_PRIVATE_FIXTURE_RE = re.compile(r"toilet|shower|bath|bed\b|bed_|stove|oven|microwave|fridge|sink|kettle|coffee")


def _private_fixture(prop):
    return bool(_PRIVATE_FIXTURE_RE.search(str(prop.get("template") or "")))


def _may_use(c, world, prop):
    from systems.props import may_use_fixture
    return may_use_fixture(c, world, prop)


def _route_interact(c, world, action, definitions):
    target_id = action.get("target")
    if not target_id:
        return
    # brushing teeth at the sink, painting at the easel...: the things it needs are fetched first (systems/item_fetch.py
    # -- before, only start_activity() checked, and an "interact" went ahead with no toothbrush at all)
    _inter = action.get("interaction")
    if _inter:
        from systems.item_fetch import NEEDS as _NEEDS, prepare as _prepare
        if _inter in _NEEDS and _prepare(c, world, _inter, resume_action=dict(action)) != "ok":
            return

    props = world.get("props", {})
    # props may be a dict keyed by id or a list
    if isinstance(props, list):
        prop = next((p for p in props if p.get("id") == target_id), None)
    else:
        prop = props.get(target_id)

    if not prop:
        return

    # Someone else's toilet, stove, fridge, shower, bed: only in a home they've been welcomed into (live 2026-11-24).
    if _private_fixture(prop) and not _may_use(c, world, prop):
        from brain.cognition_scheduler import wake_character
        what = str(prop.get("template") or "that").replace("_", " ")
        wake_character(c, world, "cant_talk", {"line": (
            f"The {what} isn't yours -- this isn't your home and nobody here has invited you to make yourself at home. "
            f"Ask whoever lives here first, or wait until you're back home.")})
        return

    # prefer interaction specified by the LLM, then fall back to definition
    interaction = action.get("interaction")

    if not interaction:
        template_id = prop.get("template")
        tpl = (
            definitions
            .get("prop_templates", {})
            .get(template_id, {})
        )
        for anchor in tpl.get("anchors", []):
            interaction = anchor.get("interaction")
            if interaction:
                break

    # The model's own word for it ("spoon", "get a mug") made an interaction this prop really offers -- on a drawer or
    # cabinet: take that thing out of it (systems/storage_use.py). Before, any word was accepted and ran as an animation
    # of nothing.
    from systems.storage_use import fit_interaction
    interaction, wanted = fit_interaction(world, prop, interaction, action)

    # "Do laundry" is the washing machine's job (systems/wardrobe.py -> do_laundry_fill -> the laundry process). Live
    # (2026-12-15): Daniel picked the laundry basket's own "do_laundry" again and again -- it finished in a tick, nothing
    # was washed, the chore stayed, and back he went.
    if interaction in ("do_laundry", "do_laundry_fill") and "washing_machine" not in str(prop.get("template") or ""):
        _laundry_instead(c, world)
        return

    # Defensive backstop for systems/action_registry.py's
    # INTERACTION_MIN_AGE -- context_builder.py's build_available_actions()
    # is the primary gate (never OFFERS an under-age interaction in the
    # first place), but this is the one point every _route_interact call
    # actually passes through regardless of decision source (in-process
    # brain or middleware /execute), so it's also where a stale/hallucinated
    # choice that named an interaction never actually offered gets caught
    # before it does anything, not just discouraged at the prompt level.
    age = c.get("age")
    if age is not None and interaction:
        from systems.action_registry import INTERACTION_MIN_AGE
        if age < INTERACTION_MIN_AGE.get(interaction, 0):
            return

    # Confirmed live bug (player report: characters "drinking water"/etc while
    # visibly still sitting in a chair across the room): this used to call
    # _scaffold() straight into phase "using" -- SAME as jog/sit_ups, which
    # genuinely need no target -- silently assuming the character was already
    # standing right at the prop. A decision-driven interact (this is the
    # path both the middleware and the built-in brain's explicit "interact"
    # action go through -- NOT the same path as an automatic intention like
    # start_activity(), which already walks properly via begin_interaction())
    # has no such guarantee: the target just came from a "nearby props" list,
    # not a proximity check. Real walk when they're not already there, and
    # drop out of a seated/lying posture the moment they set off, rather than
    # letting it silently persist through an unrelated activity.
    # Sitting IN this chair/sofa/armchair (its own seat anchor): the chair is the seat. Live (2026-12-08): Daniel's
    # "sit" on an armchair ran as a plain interact with no seat, so he stood beside it for the whole activity,
    # "Posture: standing / Doing: sit".
    sit_anchor = _own_seat_anchor(prop, interaction)
    if sit_anchor:
        _sit_on_prop(c, world, prop, sit_anchor, interaction)
        return

    seat = _seat_near(world, prop, interaction)
    if seat:
        from systems.occupancy import find_free_anchor, reserve_anchor
        seat_anchor = next((a for a in seat.get("anchors") or [] if a.get("interaction") in ("sit", "sit_down_seat", "use_seat")
                            and not a.get("occupied_by")), None) or find_free_anchor(seat, "sit")
        if seat_anchor:
            reserve_anchor(c, seat, seat_anchor)
        c["seat_prop_id"] = seat["id"]

    from systems.props import prop_distance
    walk_needed_to = seat if seat else prop
    if prop_distance(c, walk_needed_to) > INTERACT_WALK_RADIUS:
        target_posture = "sitting_seat" if seat else "standing"
        if c.get("posture") != target_posture:
            from systems.posture import set_posture
            set_posture(c, world, target_posture)
        from systems.navigation import plan_character_route
        wx, wy = _walk_target_for(seat, "sit") if seat else _walk_target_for(prop, interaction, world, c)
        if plan_character_route(world, c, wx, wy):
            c["animation_state"] = "walk"
            from systems.movement import start_moving
            start_moving(c, world)
        c["activity"] = _occupy(c, world, {
            "type": "interact", "phase": "walking",
            "phase_started_tick": world.get("tick", 0),
            "duration": _INTERACTION_DURATIONS.get(interaction, _FALLBACK_INTERACTION_DURATION),
            "target_id": target_id, "interaction": interaction, "state": {},
            **({"wanted": wanted} if wanted else {}),
        })
        prop["occupied_by"] = c["id"]
        return

    # Already close enough to skip the walk -- but a leftover seated/lying
    # posture from whatever they were doing a moment ago (a different
    # nearby chair, ...) needs clearing here too; the walk branch above
    # only resets it on its own path. Already-seated (found a nearby seat
    # above) keeps sitting rather than standing back up for no reason.
    target_posture = "sitting_seat" if seat else "standing"
    if c.get("posture") != target_posture:
        from systems.posture import set_posture
        set_posture(c, world, target_posture)

    # Already close enough to skip the walk branch above (which stamps
    # building_id itself once a real route finishes) -- same fix as
    # interactions.py::request_route_to_anchor's "already there" branch,
    # for this LLM-driven interact path.
    c["building_id"] = prop.get("building_id")

    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "interact",
        target_id=target_id,
        interaction=interaction,
    ))
    if wanted and c.get("activity"):
        c["activity"]["wanted"] = wanted

    # Set per-interaction using-phase animation immediately
    if interaction:
        c["animation_state"] = get_phase_animation(interaction, "using")

    # mark prop occupied
    prop["occupied_by"] = c["id"]

    # Instant-effect interactions -- see systems/lighting.py for why
    # these need real handling here at all (toggle_light/toggle_room_
    # lights were declared on every lamp/switch template but never
    # actually wired to anything).
    if interaction == "toggle_light":
        from systems.lighting import toggle_light
        toggle_light(prop, definitions, world)
    elif interaction == "toggle_room_lights":
        from systems.lighting import toggle_room_lights
        toggle_room_lights(prop, world, definitions)


# =========================================================
# ROUTE EAT
# =========================================================

def _route_eat(c, world, action):
    """Eating is a real meal at a real place (systems/eating.py): a food item they carry or the household keeps, taken to a dining
    table or seat in the building they are in -- not whatever the action happened to name, eaten wherever they stand (a bathroom).
    The food is written on the activity so the inspector can say what it is and the end of the activity consumes exactly that. With
    nothing to eat in hand or in storage, the ordinary hunger routine (a ready meal, leftovers, a snack) takes over instead."""
    from systems.eating import resolve_meal, food_name
    meal = resolve_meal(c, world, action.get("target"))
    if not meal:
        from systems.strategy import resolve_hunger_strategy
        kind = resolve_hunger_strategy(c, world)
        if kind:
            from systems.activities import start_activity
            start_activity(c, world, kind)
        return
    item, prop = meal["item"], meal["place"]
    food = {"food_id": item["id"], "food_name": food_name(item)}
    from systems.activity_trace import note

    if prop:
        from systems.props import prop_distance
        seat = _seat_near(world, prop, "eat")
        if prop_distance(c, seat or prop) > INTERACT_WALK_RADIUS:
            target_posture = "sitting_seat" if seat else "standing"
            if c.get("posture") != target_posture:
                from systems.posture import set_posture
                set_posture(c, world, target_posture)
            from systems.navigation import plan_character_route
            wx, wy = _walk_target_for(seat, "sit") if seat else _walk_target_for(prop, "eat", world, c)
            if plan_character_route(world, c, wx, wy):
                c["animation_state"] = "walk"
                from systems.movement import start_moving
                start_moving(c, world)
            c["activity"] = _occupy(c, world, {
                "type": "eat", "phase": "walking",
                "phase_started_tick": world.get("tick", 0),
                "duration": _INTERACTION_DURATIONS.get("eat", _FALLBACK_INTERACTION_DURATION),
                "target_id": prop["id"], "interaction": "eat", "state": dict(food),
            })
            if seat:
                from systems.occupancy import find_free_anchor, reserve_anchor
                anchor = find_free_anchor(seat, "sit")
                if anchor:
                    reserve_anchor(c, seat, anchor)
                c["seat_prop_id"] = seat["id"]
            note(c["activity"], world, "chose food", food=food["food_name"], at=prop.get("template"))
            return
        target_posture = "sitting_seat" if seat else "standing"
        if c.get("posture") != target_posture:
            from systems.posture import set_posture
            set_posture(c, world, target_posture)
        if seat:
            _sit_in(c, world, seat)
        c["activity"] = _occupy(c, world, _scaffold(c, world, "eat", target_id=prop["id"], interaction="eat"))
    else:
        if c.get("posture") not in (None, "standing"):
            from systems.posture import set_posture
            set_posture(c, world, "standing")
        c["activity"] = _occupy(c, world, _scaffold(c, world, "eat", target_id=None, interaction="eat"))
    c["activity"].setdefault("state", {}).update(food)
    note(c["activity"], world, "chose food", food=food["food_name"], at=prop.get("template") if prop else None)


# =========================================================
# ROUTE SLEEP
# =========================================================

def _route_sleep(c, world, action):
    from systems.posture import set_posture
    target_id = action.get("target")
    # Per the user's explicit ask: a normal night follows tonight's actual
    # scheduled sleep block (systems/scheduling.py), not a flat 8h -- the
    # fatigue/energy/sleep_debt-aware calculation (compute_needed_sleep_
    # ticks) only overrides it upward, when the character is genuinely too
    # tired/behind for the scheduled block to be enough. See
    # _sleep_duration_ticks_scheduled() above.
    duration = _sleep_duration_ticks_scheduled(c, world)
    # A guest sleeps at home: live (2026-12-15) Margaret and Patrick Moore went to bed in the Carters' spare beds while visiting,
    # and were got up ten minutes later by "everyone at the Carters' had gone to bed, so I went home". Unless they are
    # collapsing on their feet, they say goodnight and walk home; the sleep plan picks the night up again there.
    visit = c.get("guest_visit")
    if visit and not c.get("temporary_residence") and ((c.get("body") or {}).get("fatigue") or 0) < 98:
        from systems.guests import depart
        depart(c, world, line="I'm tired -- I'll head home to bed. Goodnight!",
               memory="I was getting tired, so I said goodnight and went home to sleep.")
        if c.get("travel_state") or not c.get("guest_visit") or c.get("_in_building") != visit.get("building_id"):
            return
    # Going to sleep means going to bed: walk to one first, and lie down there (live, 2026-11-04: Robert Okafor
    # asleep on the restroom floor -- "sleep" used to start right where they stood, lying down on the spot).
    # start_activity("sleep") finds the nearest free bed and walks there (activities.begin_interaction); lying
    # down happens on arrival (the walking phase sets the posture).
    from systems.activities import start_activity
    from systems.props import get_prop_by_id
    bed = get_prop_by_id(world, target_id) if target_id else None
    already_in_bed = bed is not None and abs(c.get("x", 0) - bed.get("x", 0)) + abs(c.get("y", 0) - bed.get("y", 0)) <= 1.5
    if not already_in_bed and start_activity(c, world, "sleep"):
        c["activity"]["duration"] = duration
        return
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "sleep",
        target_id=target_id,
        interaction="sleep",
        duration=duration,
    ))
    set_posture(c, world, "lying")


# =========================================================
# ROUTE INDIVIDUAL WAIT ACTIVITIES — microwave
# =========================================================
# Mirrors _route_eat/_route_sleep, not the generic _route_interact: that
# generic path always sets c["activity"]["type"] literally to "interact"
# (see _scaffold's call site above), so a named activity like this one
# needs its own dedicated route + VALID_ACTIONS entry to ever actually
# become that activity's own type string — "interact" alone would never
# match complete_activity()'s "start_microwave"/"take_out_of_microwave"
# branches.

def _route_start_microwave(c, world, action):
    target_id = action.get("target")
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "start_microwave",
        target_id=target_id,
        interaction="use_microwave",
    ))


def _route_take_out_of_microwave(c, world, action):
    target_id = action.get("target")
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "take_out_of_microwave",
        target_id=target_id,
        interaction="use_microwave",
    ))


# =========================================================
# ROUTE LAUNDRY — same reachability fix as the microwave routes above.
# do_laundry_fill existed since last round but had no dedicated route,
# so it was only ever startable via a direct start_activity() call, never
# by an LLM-driven character choosing it through the normal available-
# actions path — which meant an accepted chore proposal (systems/
# proposals.py) would have had no way to actually get the chore started.
# =========================================================

def _laundry_instead(c, world):
    """The laundry, done at the washing machine -- or, with a load already running, they're told so and the chore goes."""
    from systems.wardrobe import _laundry_running
    from brain.intentions import remove_intention
    household = (world.get("households") or {}).get(c.get("household_id"))
    if household and _laundry_running(world, household):
        remove_intention(c, "do_laundry")
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": "There's already a load in the washing machine -- the laundry is "
                                                       "being done. Nothing more to do there for now."})
        return
    props = world.get("props") or []
    machine = next((p for p in (props.values() if isinstance(props, dict) else props) if "washing_machine" in str(p.get("template") or "")
                    and p.get("building_id") == c.get("building_id")), None)
    if not machine:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": "There's no washing machine here -- the laundry will have to wait."})
        return
    _route_do_laundry_fill(c, world, {"type": "do_laundry_fill", "target": machine.get("id")})


def _route_do_laundry_fill(c, world, action):
    target_id = action.get("target")
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "do_laundry_fill",
        target_id=target_id,
        interaction="do_laundry",
    ))


# =========================================================
# ROUTE CHORES — dishes go through the normal start_activity() anchor
# auto-resolution (kitchen_sink/dishwasher are real anchored props);
# floor/surface cleaning has no single prop to walk to (clean wherever
# you currently are), so those are scaffolded directly instead, same
# shape as jog/sit_ups. See systems/chores.py for the driving mechanism
# that also pushes these as real intentions once a zone's cleanliness
# drops below a character's own threshold.
# =========================================================

def _route_wash_dishes(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "wash_dishes")


def _route_load_dishwasher(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "load_dishwasher")


# clean_floors/dust_and_wipe are ACTIVITIES entries flagged no_target
# (see activities.py::start_activity) -- no anchor to walk to, so this
# just kicks off the short "getting started" gesture; the real
# multi-stage work (sweep/vacuum/scrub, or the per-surface wipe loop)
# plays out afterward via task_process.py's background progression once
# complete_activity()'s hand-off fires, same as laundry/dishes above.
def _route_clean_floors(c, world, action):
    from systems.chores import clean_floors_ready, zone_to_clean
    if not clean_floors_ready(c, world, zone_to_clean(world, c, c.get("_chore_zone"))):
        return
    from systems.activities import start_activity
    start_activity(c, world, "clean_floors")


def _route_organize_items(c, world, action):
    """General-purpose, not document-specific -- per the user's own
    explicit ask. Finds an existing pile with the given tag in the
    character's household (creating one at their current position if
    none exists) and moves the given items out of inventory into it.
    An organized character is simply more likely to choose this action
    in the first place -- nothing here gates ON traits, matching how
    hobby_planner.py's own organized-trait check works elsewhere (a
    real behavioral tendency, not a hard code-level requirement)."""
    item_ids = action.get("item_ids") or []
    tag = action.get("tag")
    if not item_ids or not tag:
        return
    household = world.get("households", {}).get(c.get("household_id"))
    if not household:
        return

    from systems.personal_items import get_inventory, remove_item

    piles = household.setdefault("document_piles", {})
    pile = next((p for p in piles.values() if tag in p.get("tags", [])), None)
    if pile is None:
        import uuid
        pile_id = f"pile_{uuid.uuid4().hex[:6]}"
        pile = {"tags": [tag], "item_ids": [], "x": c.get("x", 0), "y": c.get("y", 0)}
        piles[pile_id] = pile

    inv = get_inventory(c)
    moved = [i for i in inv if i.get("id") in item_ids]
    for item in moved:
        remove_item(c, item["id"])
        pile["item_ids"].append(item["id"])
        item["location"] = "stored"
        item["household_id"] = household["id"]
        # The item stops being a real, rendered/carried object and
        # starts living purely as a reference inside the pile -- see
        # systems/document_search.py, which resolves pile item_ids back
        # to real item dicts via a household-wide item index.
        household.setdefault("stored_items", {})[item["id"]] = item


def _route_make_drawing(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "make_drawing")


def _route_search_documents(c, world, action):
    """Deliberately NOT the broken search_item/search_room machinery
    (confirmed dead code -- referenced, never defined -- see the plan).
    A real query against systems/document_search.py::find_document()
    decides success up front; the activity itself is flavor/pacing
    (a real 1-5 minute wait with the existing "search" animation), not
    a second independent roll."""
    import random
    from systems.document_search import find_document, computer_search_chance, SEARCH_DURATION_TICKS_RANGE
    from systems.personal_items import has_computer

    query = {k: action.get(k) for k in ("category", "person_or_company", "title", "time_period") if action.get(k)}
    result = find_document(c, world, query)
    duration = random.randint(*SEARCH_DURATION_TICKS_RANGE)

    if not result["found"]:
        c["_last_found_document_id"] = None
        return

    if result["location"] in ("inventory", "pile"):
        if result["location"] == "pile":
            household = world.get("households", {}).get(c.get("household_id"))
            pile = household.get("document_piles", {}).get(result["pile_id"]) if household else None
            if pile and (pile.get("x") != c.get("x") or pile.get("y") != c.get("y")):
                from systems.navigation import plan_character_route
                c["move_target"] = {"x": pile["x"], "y": pile["y"], "target_type": "tile"}
                if plan_character_route(world, c, pile["x"], pile["y"]):
                    c["animation_state"] = "walk"
                    from systems.movement import start_moving
                    start_moving(c, world)
        c["activity"] = _occupy(c, world, _scaffold(c, world, "search_documents", interaction="search", duration=duration))
        c["_last_found_document_id"] = result["item"]["id"]
        return

    # Digital-only -- requires a real computer, real trait-scaled chance.
    if not has_computer(c, world):
        c["_last_found_document_id"] = None
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "search_documents", interaction="computer", duration=duration))
    if random.random() < computer_search_chance(c):
        c["_last_found_document_id"] = result["item"]["id"]
    else:
        c["_last_found_document_id"] = None


def _find_pending_clause(c, clause_id):
    pending = c.get("pending_clause_invocations", [])
    return next((p for p in pending if p["clause_id"] == clause_id), None)


def _find_clause_document(c, document_id):
    contract = c.get("employment_contract")
    if contract and contract.get("id") == document_id:
        return contract
    for item in c.get("inventory", []):
        if item.get("id") == document_id:
            return item.get("content") or {}
    return None


def _find_document_item_or_digital(c, world, document_id):
    """Like _find_clause_document, but also resolves a document that
    only exists as a household digital record (found via computer
    search, never physically held) -- used by _route_mail_claim_
    document() specifically, since printing-then-mailing needs a real
    content dict to copy regardless of where it currently lives."""
    for item in c.get("inventory", []):
        if item.get("id") == document_id:
            return item
    household = world.get("households", {}).get(c.get("household_id"))
    if household:
        record = household.get("digital_document_records", {}).get(document_id)
        if record:
            return record
    return None


def _route_invoke_contract_clause(c, world, action):
    clause_id = action.get("clause_id")
    effect_type = action.get("effect_type")
    if not clause_id:
        return
    pending = _find_pending_clause(c, clause_id)
    if not pending:
        return
    document = _find_clause_document(c, pending["document_id"])
    if document is None:
        return
    clause = document.get("conditional_clauses", {}).get(clause_id)
    if not clause:
        return

    options = clause.get("effect_options", [])
    effect = next((o for o in options if o.get("type") == effect_type), options[0] if options else None)
    if not effect:
        return

    from systems.contract_clauses import _CLAUSE_EFFECTS
    fn = _CLAUSE_EFFECTS.get(effect.get("type"))
    if fn:
        fn(c, world, document, effect)
    clause["invocation_count"] = clause.get("invocation_count", 0) + 1
    c["pending_clause_invocations"] = [p for p in c.get("pending_clause_invocations", [])
                                       if p["clause_id"] != clause_id]


def _route_mail_claim_document(c, world, action):
    """Per the user's explicit ask: a confirmed claim (systems/
    contract_clauses.py's refund effect stamps content["claim_value"]
    on the document) only actually pays out once the character mails
    the document in -- printing a fresh physical copy first if all they
    have is a digital record. Schedules a real, delayed payout rather
    than crediting money on the spot."""
    document_id = action.get("document_id")
    record = _find_document_item_or_digital(c, world, document_id)
    if record is None:
        return
    content = record.get("content") if "content" in record else record
    claim_value = content.get("claim_value") if content else None
    if not claim_value:
        return

    item = next((i for i in c.get("inventory", []) if i.get("id") == document_id), None)
    if item is None:
        # Only a digital record exists -- print a fresh physical copy
        # first (requires a real computer; any computer is treated as
        # printer-capable, a documented simplification -- no separate
        # printer-equipment concept exists elsewhere in this codebase).
        from systems.personal_items import has_computer, make_document, add_item
        if not has_computer(c, world):
            return
        item = make_document(record.get("document_type", "document"), dict(content), world=world)
        add_item(c, item)

    from systems.personal_items import remove_item
    remove_item(c, item["id"])

    world.setdefault("pending_payouts", []).append({
        "character_id": c["id"],
        "amount": claim_value,
        "arrives_tick": world.get("tick", 0) + 86400,  # ~1 day, contract_clauses.MAIL_CLAIM_DELIVERY_DAYS
    })
    content["claim_value"] = 0  # already queued for payout, don't double-mail


def _route_waive_contract_clause(c, world, action):
    clause_id = action.get("clause_id")
    if not clause_id:
        return
    c["pending_clause_invocations"] = [p for p in c.get("pending_clause_invocations", [])
                                       if p["clause_id"] != clause_id]


def _route_dust_and_wipe(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "dust_and_wipe")


def _route_water_plants(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "water_plants")


def _route_weed_plants(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "weed_plants")


def _route_harvest_plants(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "harvest_plants")


def _route_redecorate_room(c, world, action):
    from systems.activities import start_activity
    start_activity(c, world, "redecorate_room")


# =========================================================
# SUBSCRIPTIONS / INSURANCE / MOBILE DATA (systems/subscriptions.py,
# systems/telecom.py) -- household-level recurring services, vehicle
# insurance, and mobile-data top-ups. No walk/reachability gate, same
# as the other catalog-purchase-shaped actions in this router -- these
# are phone-call/online-signup actions, not physical visits.
# =========================================================

def _route_subscribe_service(c, world, action):
    """action: {"type": "subscribe_service", "service_id": ...} --
    household-level subscription (home/life insurance, home internet,
    home security monitoring, entertainment). Switching an existing
    subscription in the same category is handled inside
    subscribe_household() itself (replaces, doesn't stack)."""
    service_id = action.get("service_id")
    household = world.get("households", {}).get(c.get("household_id"))
    if not service_id or not household:
        return
    from systems.subscriptions import subscribe_household
    subscribe_household(world, household, service_id, by=c, how="online")


def _route_cancel_subscription(c, world, action):
    """action: {"type": "cancel_subscription", "sub_id": ...}"""
    sub_id = action.get("sub_id")
    household = world.get("households", {}).get(c.get("household_id"))
    if not sub_id or not household:
        return
    from systems.purchases import refuse_minor
    if refuse_minor(c, world, "cancel the household's services or insurance"):
        return
    from systems.subscriptions import cancel_household_subscription
    cancel_household_subscription(household, sub_id)


def _route_insure_vehicle(c, world, action):
    """action: {"type": "insure_vehicle", "target_id": vehicle_id, "service_id": ...}"""
    vehicle_id = action.get("target_id") or action.get("target")
    service_id = action.get("service_id")
    if not vehicle_id or not service_id:
        return
    from systems.props import get_prop_by_id
    from systems.subscriptions import insure_vehicle
    vehicle = get_prop_by_id(world, vehicle_id)
    if not vehicle:
        return
    insure_vehicle(world, vehicle, service_id)


def _route_buy_mobile_data(c, world, action):
    """action: {"type": "buy_mobile_data", "service_id": ..., "gb_amount": float}"""
    service_id = action.get("service_id")
    gb_amount = action.get("gb_amount")
    if not service_id or not gb_amount:
        return
    from systems.telecom import buy_mobile_data
    buy_mobile_data(world, c, service_id, float(gb_amount))


def _route_report_id_lost(c, world, action):
    """Report an ID/license as lost or stolen. Flags any currently-
    carried valid-ID document as reported -- a real paper trail future
    systems could check (e.g. flagging suspicious use of a reported-
    stolen ID -- not built this round, out of scope). If the actual
    document was physically stolen (crime.py::resolve_steal_from()'s
    stolen_document path), there's nothing left on this character's side
    to flag; the report is still recorded on the character."""
    from systems.personal_items import _carried_documents
    reported_any = False
    for doc in _carried_documents(c):
        if "valid_id" in (doc.get("tags") or []):
            doc.setdefault("states", {})["reported_lost"] = True
            reported_any = True
    c.setdefault("lost_id_reports", []).append({
        "tick": world.get("tick", 0),
        "had_document": reported_any,
    })


def _scheduled_block_end_ticks(c, world, activity_name):
    """Ticks remaining until TODAY's scheduled block for this activity ends
    -- None if the character has no such block right now (no schedule, or
    the current block isn't this activity). Handles an overnight block
    (e.g. sleep 23:00-07:00) wrapping past midnight."""
    block = c.get("active_schedule_block") or {}
    if block.get("activity") != activity_name or not block.get("end"):
        return None
    calendar = world.get("calendar", {})
    if not calendar:
        return None
    from systems.expectations import _hhmm_to_tick
    end_tick = _hhmm_to_tick(block["end"], calendar, world)
    tick = world.get("tick", 0)
    if end_tick <= tick:
        end_tick += 86400   # the block's end is technically "tomorrow"
    return max(0, end_tick - tick)


def _route_work(c, world):
    """"work" is no longer offered (brain/context_builder.py), but a model can still answer with it.
    It used to stand the character where they were for up to 8 hours doing nothing. Now: an employed
    character during their work block sets off for the shift (off-grid, systems/offgrid.py::go_to_work);
    anyone else just doesn't, and the memory log says why."""
    from systems.offgrid import go_to_work
    if go_to_work(c, world):
        return
    from systems.debug_log import log_action
    why = ("There is no job to go to." if not c.get("employed")
           else "It isn't time for their shift -- they go when the work block starts.")
    log_action(c, world, "wait", "", reason=f'Asked to "work": {why}')


def _work_duration_ticks(c, world, default=28800):
    """Per the user's explicit ask: work should run to the end of today's
    actual scheduled work block (systems/scheduling.py), not a flat 8h --
    a character who clocked in late still clocks out on schedule, and a
    shift generated shorter or longer than 8h (see generate_week_schedule)
    is honored rather than silently overridden back to a fixed length."""
    remaining = _scheduled_block_end_ticks(c, world, "work")
    return max(600, remaining) if remaining is not None else default


def _sleep_duration_ticks(c):
    """The character's own biological need (fatigue/energy/sleep_debt --
    see compute_needed_sleep_ticks) is what actually decides tonight's
    sleep length; this only offers world/c as an optional second arg via a
    thin wrapper below so genuine over-tiredness can still run past the
    scheduled block rather than cutting a real debt short."""
    from systems.body import compute_needed_sleep_ticks
    return compute_needed_sleep_ticks(c)


DAY_SLEEP_MAX_TICKS = 3 * 3600      # a daytime sleep, however tired: the rest is for the night


def _sleep_duration_ticks_scheduled(c, world):
    """Normally the length of tonight's scheduled sleep block; if the
    character is carrying enough fatigue/energy/sleep debt that they
    genuinely need MORE than that, the real biological calculation wins
    instead -- per the user's explicit ask, sleep follows the schedule
    "unless there is too much debt/fatigue"."""
    from systems.body import compute_needed_sleep_ticks
    raw_need = compute_needed_sleep_ticks(c, floor=False)
    needed = _sleep_duration_ticks(c)
    scheduled = _scheduled_block_end_ticks(c, world, "sleep")
    if scheduled is not None:
        # Going back to bed before the alarm (woke at 5:50, up at 7): until the scheduled wake time -- the 90-minute
        # floor for a fresh sleep used to carry them past it, so a whole household slept through the school run.
        if raw_need <= scheduled:
            return max(600, scheduled)
        return max(600, scheduled, needed)
    # Outside the night's block it is a nap: it makes up fatigue and energy, not the sleep debt -- that is paid at night
    # ("leftover debt carries into the following night(s)", systems/body.py). Live (2026-12-15): Patrick lay down at
    # 14:06 for 6.6 h to clear his debt, fatigue 34 and energy 97 by mid-afternoon and still asleep.
    hour = (world.get("calendar") or {}).get("hour")
    if scheduled is None and hour is not None and 6 <= hour < 19:
        from systems.body import SLEEP_FATIGUE_RECOVERY_PER_TICK, SLEEP_ENERGY_RECOVERY_PER_TICK, SLEEP_MIN_DURATION_TICKS
        b = c.get("body") or {}
        rest = max(b.get("fatigue", 0) / SLEEP_FATIGUE_RECOVERY_PER_TICK,
                   (100 - b.get("energy", 70)) / SLEEP_ENERGY_RECOVERY_PER_TICK)
        needed = int(min(DAY_SLEEP_MAX_TICKS, max(SLEEP_MIN_DURATION_TICKS, rest)))
    # A lie-down outside the night's block doesn't run into the next thing they have to do (school, work).
    nxt = _next_commitment_ticks(c, world)
    if nxt is not None:
        return max(600, min(needed, nxt - 1800))
    return needed


_NOT_COMMITMENTS = {"sleep", "relax", "free", "leisure", "idle", "eat"}


def _next_commitment_ticks(c, world):
    """Ticks until the next scheduled block today that isn't sleep or free time, or None."""
    cal = world.get("calendar") or {}
    if cal.get("hour") is None:
        return None
    now_min = cal.get("minute_of_day", cal["hour"] * 60 + (cal.get("minute") or 0))
    day = str(cal.get("weekday") or "").lower()
    blocks = ((c.get("schedule") or {}).get("week") or {}).get(day) or []
    best = None
    for b in blocks:
        if str(b.get("activity")) in _NOT_COMMITMENTS or not b.get("start"):
            continue
        try:
            h, m = (int(x) for x in str(b["start"]).split(":")[:2])
        except ValueError:
            continue
        start = h * 60 + m
        if start > now_min and (best is None or start < best):
            best = start
    return None if best is None else (best - now_min) * 60


# =========================================================
# ROUTE WAIT
# =========================================================

def _route_wait(c, world, action):
    # Confirmed live bug (player report: "Gary is waiting on nothing, I
    # can't see what... we should not let anyone wait without a
    # condition/reason, then they should be idle"): the live envelope
    # schema (llm_brain.py::_ENVELOPE_FORMAT, what the LLM is ACTUALLY
    # prompted with) never offers a "waiting_for" field at all -- that
    # capability is documented only in the unused legacy SYSTEM_PROMPT,
    # never in the real one. So every LLM-issued "wait" reached here with
    # no reason, yet still got scaffolded into a real ~2-minute blocking
    # "wait" activity, with nothing recorded anywhere (not even for the
    # Inspector) explaining why. A "wait" with no real reason is no
    # different from being idle -- don't create a blocking activity for
    # it at all; leaving c["activity"] unset lets the character just
    # reconsider on their very next decision tick instead of sitting in
    # an unexplained stall for up to two minutes.
    waiting_for = action.get("waiting_for")
    if not (waiting_for and waiting_for.get("kind")):
        return

    # Confirmed live bug: this used to scaffold the activity itself with a
    # flat 120-tick duration -- systems/waiting.py's real patience/give-up
    # timer (900-1800 ticks depending on trait/stress) is the actual thing
    # meant to decide when a wait ends, but execute_activity()'s own generic
    # "elapsed >= duration" check would silently complete/clear the activity
    # via the SHORT 120-tick default first, every time, long before
    # tick_waiting() ever got a chance to escalate ("banging on the door")
    # or genuinely give up -- the whole patience mechanic was unreachable in
    # practice. The scaffolded duration is now just a hard backstop past
    # waiting.py's own longest real ceiling (MAX_TOTAL_WAIT_TICKS), so
    # tick_waiting() is always what actually ends the wait.
    from systems.waiting import start_waiting_for, MAX_TOTAL_WAIT_TICKS
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "wait",
        interaction="wait",
        duration=MAX_TOTAL_WAIT_TICKS,
    ))

    # A real reason to wait (a person, a business, a delivery) arms the
    # patience timer + backlog-stress in systems/waiting.py.
    start_waiting_for(c, world, waiting_for["kind"], waiting_for.get("ref"))


# =========================================================
# ROUTE DESCRIBE (Round 8) — costs no in-world time, only yields more
# description; never sets c["activity"] and never emits activity_* events
# (that would trigger the c["activity"]-truthy gate in agent_loop.py and
# swallow the character's very next think() for the activity's whole
# duration — the exact bug the older _route_examine already has, worth
# not repeating here).
# =========================================================

def _route_describe(c, world, action):
    from brain.describe_registry import produce_description
    from brain.cognition_scheduler import stage_and_wake, record_describe_or_recall

    record_describe_or_recall("describe")

    target_id = action.get("target")
    aspect = action.get("aspect") or "default"

    if not target_id:
        # No target — room, self, or activity, disambiguated by aspect.
        if aspect in ("inventory", "equipped", "body", "feelings"):
            target_kind = "self"
        elif aspect == "activity":
            target_kind, aspect = "activity", "default"
        else:
            target_kind, aspect = "room", "default"
    elif target_id in world.get("characters", {}):
        target_kind = "character"
    else:
        from systems.props import get_prop_by_id
        target_kind = "prop" if get_prop_by_id(world, target_id) else "item"

    text = produce_description(c, world, target_kind, aspect, target_id)
    stage_and_wake(c, world, text, "describe_result")


# =========================================================
# ROUTE RECALL (Round 9) — costs no in-world time, same no-activity rule
# as _route_describe above. No target_description: surfaces last_thought
# + the highest-priority active intention. With one: tries resolving it
# against a nearby/known character's name first (recall's overwhelmingly
# common subject — matching a proper name against memory text works far
# better than matching a vague description against it), falling back to
# the raw query text if that doesn't resolve. Deliberately does NOT go
# through action_resolver.resolve_and_apply()'s normal resolve-or-fail
# path (see action_registry.py's "recall" spec, target="none") — an
# unresolvable subject here should still search memory text, not stage a
# "nothing matches" retry and drop the recall entirely.
# =========================================================

def _route_recall(c, world, action, available_actions=None):
    from brain.memory import biased_recall
    from brain.cognition_scheduler import stage_and_wake, record_describe_or_recall

    record_describe_or_recall("recall")

    query = (action.get("target_description") or "").strip()

    if not query:
        text = _default_recall_text(c)
        stage_and_wake(c, world, text, "recall_result")
        return

    subject_name = _resolve_recall_subject(c, world, query, available_actions)

    # Per the user's explicit ask: when the recall is clearly ABOUT a
    # specific person, try the structured, name-filtered search first
    # (short-term, falling back to long-term -- brain/memory.py::
    # recall_with_filters()) before falling back to the older plain-text
    # biased_recall() below.
    memories = []
    if subject_name:
        from brain.memory import recall_with_filters
        memories = recall_with_filters(c, world, character_name=subject_name, limit=5)
    if not memories:
        memories = biased_recall(c, query=subject_name or query, limit=5, world=world)
    text = _render_recall_result(query, memories)
    stage_and_wake(c, world, text, "recall_result")


def _default_recall_text(c):
    parts = []

    thought = c.get("last_thought")
    if thought:
        parts.append(f'Your last thought: "{thought}"')

    active = c.get("active_intentions") or []
    if active:
        from brain.intentions import final_priority
        top = max(active, key=lambda i: final_priority(i, c))
        reason = top.get("reason")
        if reason:
            parts.append(f"You'd been meaning to: {reason}")

    if not parts:
        return "Nothing in particular comes to mind right now."
    return " ".join(parts)


def _resolve_recall_subject(c, world, query, available_actions):
    from brain.action_resolver import _score, ACCEPT_THRESHOLD

    chars = world.get("characters", {})
    pool = []
    if available_actions:
        for entry in available_actions.get("nearby_characters") or []:
            eid = entry.get("id")
            if eid and entry.get("name"):
                pool.append((eid, [entry["name"]]))
        for entry in available_actions.get("known_contacts") or []:
            eid = entry.get("id")
            if eid and entry.get("name"):
                pool.append((eid, [entry["name"]]))
    else:
        for other_id in c.get("relationships", {}):
            other = chars.get(other_id)
            if other and other.get("name"):
                pool.append((other_id, [other["name"]]))

    best_id, best_score = None, 0.0
    for cid, bag in pool:
        s = _score(query, bag)
        if s > best_score:
            best_id, best_score = cid, s

    if best_id is not None and best_score >= ACCEPT_THRESHOLD:
        target = chars.get(best_id)
        if target:
            return target.get("name")
    return None


def _render_recall_result(query, memories):
    if not memories:
        return f'You try to recall something about "{query}", but nothing comes.'

    now = time.time()
    lines = []
    for m in memories:
        age = _humanize_memory_age(now - m.get("created_at", now))
        text = m.get("text", "")
        if text:
            lines.append(f"({age}) {text}")

    if not lines:
        return f'You try to recall something about "{query}", but nothing comes.'
    return "What you remember:\n" + "\n".join(lines)


def _humanize_memory_age(seconds):
    seconds = max(0, seconds)
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


# =========================================================
# ROUTE EXAMINE / INSPECT
# =========================================================

def _resolve_target_name(world, target_id):
    """Best-effort human-readable name for any target id -- a character,
    a prop, or (rarely) an item/id-only entity -- for narration purposes
    (search/examine speech bubbles). Returns None if it can't be placed."""
    if not target_id:
        return None
    char = world.get("characters", {}).get(target_id)
    if char:
        return char.get("name") or target_id
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, target_id)
    if prop:
        return prop.get("name") or prop.get("template") or target_id
    return None


def _examine_thing(c, world, target_id):
    """The prop or item target_id names (whoever holds or placed it), or None."""
    from systems.props import get_prop_by_id
    from systems.personal_items import get_item_by_id
    thing = get_prop_by_id(world, target_id) or get_item_by_id(c, target_id) or (world.get("placed_items") or {}).get(target_id)
    if thing:
        return thing
    for o in (world.get("characters") or {}).values():          # an item someone else is carrying
        if o is not c:
            it = get_item_by_id(o, target_id)
            if it:
                return it
    return None


def _food_inside(c, world, thing):
    """For a fridge or pantry: what food is in it (the household's stock), in words."""
    t = str(thing.get("template") or thing.get("name") or "").lower()
    if not any(w in t for w in ("fridge", "refrigerator", "freezer", "pantry", "cupboard")):
        return None
    hh = (world.get("households") or {}).get(c.get("household_id"))
    homes = set(hh.get("building_ids") or []) | ({hh["home_id"]} if hh and hh.get("home_id") else set()) if hh else set()
    if not hh or (thing.get("building_id") and homes and thing.get("building_id") not in homes):
        return None                    # someone else's fridge: not their stock
    try:
        from systems import cookware
        rows = sorted(cookware.stock(hh), key=lambda r: -(r.get("quantity") or 0))
    except Exception:
        return None
    if not rows:
        return "empty -- no food in it"
    names = [str(cookware.row_template(r) or "food").replace("_", " ") for r in rows[:8]]
    return ", ".join(names) + (f" and {len(rows) - 8} more" if len(rows) > 8 else "")


def _examine_traces(c, world, thing, name):
    """[(line, trace)] of who used it last and for what -- systems/traces.py."""
    from systems.traces import describe_trace
    out = []
    for tr in reversed(thing.get("traces") or []):
        line = describe_trace(world, tr, str(name).replace("_", " "), viewer_id=c.get("id"))
        if line:
            out.append((line, tr))
    return out[:2]


def _owner_line(c, world, thing):
    oid = thing.get("owner_id")
    if not oid:
        return None
    if oid == c.get("id"):
        return "yours"
    o = (world.get("characters") or {}).get(oid)
    return f"belongs to {o.get('name')}" if o else None


def _build_examine_facts(c, world, target_id, available_actions):
    """Gathers whatever real structured facts are known about a target --
    prop/item/character template data first (category, tags, description,
    edible), plus what matters about THIS one: whose it is, what's in it,
    and who used it last for what (systems/traces.py). Falls back to the
    crude id-only-pool extraction (_find_id_only_entry) when nothing
    template-based resolves. Returns (entity_name, facts_dict)."""
    if not target_id:
        return "something", {}

    from systems.templates import resolve_prop, resolve_item
    from systems.props import get_prop_by_id

    prop = get_prop_by_id(world, target_id)
    thing = prop or _examine_thing(c, world, target_id)
    if thing:
        resolved = resolve_prop(world, thing) if prop else resolve_item(world, thing)
        name = resolved.get("name") or resolved.get("template") or resolved.get("template_id") or target_id
        facts = {
            "category":    resolved.get("category"),
            "description": resolved.get("description"),
        }
        if not prop:
            facts["edible"] = resolved.get("edible")
        facts["whose"] = _owner_line(c, world, thing)
        facts["inside"] = _food_inside(c, world, thing)
        traces = _examine_traces(c, world, thing, name)
        if traces:
            facts["signs_of_use"] = [line for line, _ in traces]
        return name, facts

    char = world.get("characters", {}).get(target_id)
    if char:
        name = char.get("name", target_id)
        facts = {
            "category": "person",
            "job":      (char.get("job") or {}).get("title"),
            "activity": (char.get("activity") or {}).get("type"),
        }
        return name, facts

    pool, entry = _find_id_only_entry(available_actions or {}, target_id)
    if entry is not None:
        name = entry.get("name") or target_id
        facts = {k: v for k, v in entry.items() if k not in ("id", "name")}
        return name, facts

    return target_id, {}


def _aims(c):
    """What c is after right now, in a few words each -- examine looks for what helps with these."""
    ints = sorted(c.get("active_intentions") or [], key=lambda i: -(i.get("priority") or 0))[:3]
    out = []
    for i in ints:
        r = str(i.get("reason") or "").strip()
        out.append(r[:120] if r else str(i.get("type") or "").replace("_", " "))
    return [a for a in out if a]


def _learn_from_traces(c, world, target_id, name):
    """What examining it showed about other people is thought over (systems/learned_about.py)."""
    thing = _examine_thing(c, world, target_id)
    if not thing:
        return
    from systems.learned_about import learned_about
    label = str(name).replace("_", " ")
    owner = (world.get("characters") or {}).get(thing.get("owner_id"))
    where = f"I saw it on {owner['name']}'s {label}" if owner and owner is not c else f"I saw it on the {label}"
    for line, tr in _examine_traces(c, world, thing, name):
        for who in {tr.get("by"), tr.get("with")}:
            if who and who != c.get("id"):
                learned_about(c, world, who, line, where)


def _resolve_examine_target(c, world, target_id, available_actions):
    """Real, synchronous LLM description grounded in the target's own
    facts, looked at in the light of what the character is after right
    now -- not an explanation of what the thing is (they know what a
    fridge is). Stores the result as their thought (not said aloud)
    and a real, retained memory. Returns (entity_name, description_text)."""
    name, facts = _build_examine_facts(c, world, target_id, available_actions)

    from llm.examine_narration import generate_examine_description, fallback_examine_description
    from llm.llm_gate import run_llm_call

    # PRIORITY_NORMAL (the default) -- this is part of an already-active
    # character's own live decision/turn, not one-off background content
    # generation, so it shouldn't be the first thing preempted the moment
    # any other character's own think() call arrives.
    result = run_llm_call(generate_examine_description(c, name, facts, world, aims=_aims(c)))
    text = result if isinstance(result, str) and result.strip() else fallback_examine_description(name, facts)

    scan = c.get("environment_scan") or {"text": ""}
    scan["focused"] = text
    scan["tick"] = world.get("tick", 0)
    c["environment_scan"] = scan

    from brain.memory import store_memory
    store_memory(c, text, importance=0.3, tags=["examine", "observation"], kind="observation", tick=world.get("tick", 0))

    try:
        _learn_from_traces(c, world, target_id, name)
    except Exception as exc:                      # noqa: BLE001
        print(f"[examine] learning from traces: {exc!r}")

    return name, text


def _talking_in_person(c, world):
    """The face-to-face conversation c is in, or None."""
    cid = c.get("id")
    for conv in (world.get("conversations") or {}).values():
        if (isinstance(conv, dict) and conv.get("active") and cid in (conv.get("participants") or [])
                and (conv.get("medium") or "in_person") == "in_person"):
            return conv
    return None


def _not_in_sight(c, world, target_id):
    """The prop or character target_id is, if c has no line of sight to it (behind a wall, in another room); else
    None. A target that is neither (a held item, a proposal, a wall) isn't checked."""
    from brain.perception import can_see
    from systems.props import get_prop_by_id
    target = (world.get("characters") or {}).get(target_id) or get_prop_by_id(world, target_id)
    if not target or target.get("x") is None or target is c:
        return None
    return None if can_see(c, target, world) else target


def _route_examine(c, world, action, available_actions=None):
    target_id = action.get("target")
    hidden = _not_in_sight(c, world, target_id)
    if hidden is not None:
        # Only what you can see can be examined: nothing happens, and they're told why.
        label = str(hidden.get("name") or hidden.get("template") or "that").replace("_", " ")
        cog = c.setdefault("cognition", {})
        cog.setdefault("staged_knowledge", []).append(
            f"You can't see the {label} from where you are -- there's a wall in the way. Go to it first if you "
            f"want a closer look." if not hidden.get("name") else
            f"You can't see {label} from where you are -- there's a wall in the way.")
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "resolution_failed")
        return
    conv = _talking_in_person(c, world)
    if conv is not None:
        # Not in the middle of a conversation. Live (2026-12-04): Pamela inspected the fridge while talking with her
        # mother.
        others = [(world.get("characters") or {}).get(p, {}).get("name") for p in conv.get("participants") or []
                  if p != c.get("id")]
        cog = c.setdefault("cognition", {})
        cog.setdefault("staged_knowledge", []).append(
            f"You're in the middle of talking with {', '.join(n for n in others if n) or 'someone'} -- "
            f"have a closer look at things once the conversation is over.")
        return
    name, text = _resolve_examine_target(c, world, target_id, available_actions)

    # Something looked at closely is remembered (systems/spotted.py).
    from systems.props import get_prop_by_id
    from systems.spotted import notice
    notice(c, world, get_prop_by_id(world, target_id))

    c["animation_state"] = get_phase_animation("examine", "using")
    # A thought, not something said: it went out as an "inform" speech bubble, so a private observation ("he's still
    # asleep, which gives me a reprieve...") was said out loud for anyone nearby to hear (the user, 2026-12-16).
    # Shown as their thought (the Thought line / thought log); kept as a memory above.
    c["last_thought"] = text


# =========================================================
# ROUTE LOOK AROUND / FOCUS -- per the user's ask, everything sent to the
# LLM by default should be a concise narrative description, not a raw
# JSON dump of every wall/device/proposal/held item every single tick
# (see llm_brain.py::_ID_ONLY_KEYS's prior "compact JSON, no natural
# language handle" tradeoff). look_around is the explicit, on-demand way
# to get that full inventory -- still prose, cached onto
# c["environment_scan"] until the character looks around again -- and
# focus drills into one specific thing already known about from it.
# =========================================================

def _route_look_around(c, world, action, available_actions):
    # People/props/contacts are already in every prompt via
    # llm_brain.py::_prose_scene() -- only the id-only pools (walls,
    # devices, proposals, held/worn items, ...) are genuinely new
    # information here, so this doesn't repeat the scene.
    from brain.llm_brain import describe_id_only
    available_actions = available_actions or {}
    text = describe_id_only(available_actions)
    c["environment_scan"] = {
        "text": text or "Nothing further stands out beyond what you can already see.",
        "tick": world.get("tick", 0),
    }
    c["activity"] = _occupy(c, world, _scaffold(c, world, "look_around", interaction="look_around", duration=30))


def _find_id_only_entry(available_actions, target_id):
    """Looks up one entity by id across every pool the LLM could have
    learned it from (look_around's id-only pools, plus nearby people/
    props) -- the pools _route_focus needs to search, since a focus
    target could be named from any of them."""
    from brain.llm_brain import _ID_ONLY_KEYS
    pools = list(_ID_ONLY_KEYS) + ["nearby_characters", "interactable_props", "known_contacts"]
    for key in pools:
        items = available_actions.get(key) or []
        if isinstance(items, dict) and items.get("id") == target_id:
            return key, items
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and (it.get("id") == target_id or it.get("wall_id") == target_id):
                return key, it
    return None, None


def _route_focus(c, world, action, available_actions):
    target_id = action.get("target")
    if not target_id:
        return
    # Same real, LLM-grounded resolution as examine now -- focus was
    # always "examine, but starting from an already-known id-only pool
    # entry rather than a fresh target"; both now go through the same
    # template-facts-first, id-only-pool-fallback path and the same
    # instant (no _scaffold wait) resolution.
    _resolve_examine_target(c, world, target_id, available_actions)


def _route_list_available_actions(c, world, action, available_actions):
    """Builds the fuller, non-"core" action menu on demand instead of
    llm_brain.py::_format_action_menu() dumping every currently-eligible
    action's doc string into every single prompt (per the user's ask --
    that menu alone was measured at ~52% of a whole prompt's size).
    Grouped the same way the existing menu already groups (by
    action_registry.py's own "group" field on each spec -- phone,
    computer, chore, exercise, proposal, prop, ...), with the nearby
    interactable props actually named up front so the "prop"-grouped
    entries (interact/examine/search/carry/clean/sit_down/...) have real
    grounding instead of a bare doc string with no idea what's around to
    use them on."""
    from brain.llm_brain import _render_action_lines
    from systems.action_registry import ACTION_SPECS

    available_actions = available_actions or {}
    offered = available_actions.get("action_types") or []
    extra = [t for t in offered if ACTION_SPECS.get(t, {}).get("group") != "core"]

    lines = []
    props = available_actions.get("interactable_props") or []
    if props:
        names = sorted({p.get("template") or p.get("id") for p in props})
        lines.append(f"Nearby props/appliances you could target: {', '.join(names)}.")

    lines.extend(_render_action_lines(extra, ACTION_SPECS))

    c["action_menu_cache"] = {
        "text": "\n".join(lines) if lines else "Nothing else available right now beyond what's already listed.",
        "tick": world.get("tick", 0),
    }
    c["activity"] = _occupy(c, world, _scaffold(c, world, "list_available_actions", interaction="list_available_actions", duration=10))


# =========================================================
# ROUTE SEARCH FOR ITEM
# =========================================================

def _route_search(c, world, action):
    target_id = action.get("target")
    query = (action.get("query") or "").strip()
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "search",
        target_id=target_id,
        interaction="search",
        duration=600,
    ))
    if query:
        c["activity"]["query"] = query
    c["animation_state"] = get_phase_animation("search", "using")

    target_name = _resolve_target_name(world, target_id)
    if target_name:
        c["activity"]["target_name"] = target_name

    if query and target_name:
        text = f"Searching the {target_name} for {query}..."
    elif query:
        text = f"Looking for {query}..."
    elif target_name:
        text = f"Searching the {target_name}..."
    else:
        text = None
    if text:
        c["last_thought"] = text                          # what they're doing, not something they say


# =========================================================
# ROUTE TRASH / DESTROY
# =========================================================

def _route_trash(c, world, action):
    target_id = action.get("target")
    interaction = "trash" if action.get("type") == "trash" else "destroy"
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, action.get("type", "trash"),
        target_id=target_id,
        interaction=interaction,
        duration=120,
    ))
    c["animation_state"] = get_phase_animation(interaction, "using")


# =========================================================
# ROUTE CARRY
# Character picks up target prop and walks it to destination.
# LLM action must include:
#   target:      prop_id to carry
#   destination: { x, y } tile to deliver to
# =========================================================

def _route_carry(c, world, action):
    target_id = action.get("target")
    if not target_id:
        return

    props = world.get("props", {})
    prop = props.get(target_id) if isinstance(props, dict) else next(
        (p for p in props if p.get("id") == target_id), None
    )

    if not prop:
        return

    # Only props that can actually be picked up (see props.is_carryable)
    from systems.props import is_carryable
    if not is_carryable(world, prop):
        return

    dest = action.get("destination", {})

    act = _scaffold(
        c, world, "carry",
        target_id=target_id,
        interaction="carry",
        duration=0,    # duration not used; phase logic drives carry
    )
    act["phase"] = "walking"           # walk to prop first
    act["destination"] = dest
    act["phase_started_tick"] = world.get("tick", 0)

    # Route character to the prop's current position
    c["move_target"] = {
        "x": prop.get("x", 0),
        "y": prop.get("y", 0),
        "target_id": target_id,
        "target_type": "prop",
    }
    # Only mark as walking if a route was actually found — otherwise the
    # "walking" phase (activities.py) would wait on is_moving forever with
    # no route ever progressing to clear it.
    c["is_moving"] = plan_character_route(world, c, prop.get("x", 0), prop.get("y", 0))
    if c["is_moving"]:
        from systems.movement import start_moving
        start_moving(c, world)
    c["activity"] = _occupy(c, world, act)
    c["animation_state"] = "walk"


# =========================================================
# MOVABLE PROPS — drag / push / let go
# (see systems/prop_movement.py; a prop tagged move_capacity=1 can be
# dragged solo, move_capacity=2 needs a second character to push before
# it actually moves)
# =========================================================

def _route_drag_prop(c, world, action):
    from systems.props import get_prop_by_id
    from systems.prop_movement import get_move_capacity, play_prop_action_once, can_drag

    target_id = action.get("target")
    if not target_id:
        return
    prop = get_prop_by_id(world, target_id)
    if not prop:
        return
    if get_move_capacity(prop) not in (1, 2):
        return
    if not can_drag(c):
        return
    dragger = prop.get("being_dragged_by")
    if dragger and dragger != c["id"]:
        return

    c["dragged_prop_id"] = target_id
    prop["being_dragged_by"] = c["id"]
    play_prop_action_once(c, world, "start_dragging", target_idle="drag_idle")


def _route_push_prop(c, world, action):
    from systems.props import get_prop_by_id
    from systems.prop_movement import get_move_capacity, play_prop_action_once

    target_id = action.get("target")
    if not target_id:
        return
    prop = get_prop_by_id(world, target_id)
    if not prop:
        return
    if get_move_capacity(prop) != 2:
        return
    dragger = prop.get("being_dragged_by")
    if not dragger or dragger == c["id"]:
        return

    c["pushing_prop_id"] = target_id
    prop["being_pushed_by"] = c["id"]
    # Reuses the dragger's "getting into position" clip for the pusher too
    # — no separate pusher-specific start animation was called for.
    play_prop_action_once(c, world, "start_dragging", target_idle="pushing")


def _route_let_go_prop(c, world, action):
    from systems.props import get_prop_by_id
    from systems.prop_movement import play_prop_action_once

    target_id = action.get("target")

    if target_id and c.get("dragged_prop_id") != target_id and c.get("pushing_prop_id") != target_id:
        return

    dragged_id = c.get("dragged_prop_id")
    if dragged_id:
        prop = get_prop_by_id(world, dragged_id)
        c["dragged_prop_id"] = None
        if prop:
            prop["being_dragged_by"] = None
            # A pusher left attached to a now-driverless prop is invalid
            # state — cascade-clear them too.
            pusher_id = prop.pop("being_pushed_by", None)
            if pusher_id:
                pusher = world.get("characters", {}).get(pusher_id)
                if pusher:
                    pusher["pushing_prop_id"] = None
                    play_prop_action_once(pusher, world, "let_go")
        play_prop_action_once(c, world, "let_go")
        return

    pushing_id = c.get("pushing_prop_id")
    if pushing_id:
        prop = get_prop_by_id(world, pushing_id)
        c["pushing_prop_id"] = None
        if prop:
            prop["being_pushed_by"] = None
        play_prop_action_once(c, world, "let_go")


# =========================================================
# ROUTE CLEAN
# Picks the correct animation based on the target prop's tags.
# =========================================================

def _route_clean(c, world, action, definitions):
    target_id = action.get("target")

    props = world.get("props", {})
    prop = props.get(target_id) if isinstance(props, dict) else next(
        (p for p in props if p.get("id") == target_id), None
    )

    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "clean",
        target_id=target_id,
        interaction="clean",
        duration=900,
    ))

    # Use prop-aware animation immediately
    c["animation_state"] = get_clean_animation(prop, "using") if prop else "clean_generic"


# =========================================================
# ROUTE WEAR / UNDRESS
# Put on / take off clothing items from the character's personal inventory.
# action = { "type": "wear",    "item_id": "item_tshirt_abc123" }
# action = { "type": "undress", "slot": "torso" }   or omit slot to undress all
# =========================================================

def _route_wear(c, world, action, definitions=None):
    from systems.clothing import put_on_clothing
    item_id = action.get("item_id")
    if not item_id:
        return
    result = put_on_clothing(c, world, item_id)
    if result.get("swapped_off"):
        # Old item already returned to inventory by put_on_clothing
        pass


def _route_undress(c, world, action):
    from systems.clothing import take_off_clothing, undress_all
    # their own choice: systems/wardrobe.py doesn't dress them again straight away
    c["_undressed_on_purpose_until"] = world.get("tick", 0) + 1800
    slot = action.get("slot")
    if slot:
        take_off_clothing(c, world, slot)
    else:
        undress_all(c, world)



# =========================================================
# ASSEMBLE PROP
# action = { "type": "assemble_prop", "item_id": "item_box_modern_sofa_abc" }
# =========================================================

def _route_assemble_prop(c, world, action):
    from systems.assembly import assemble_prop
    item_id = action.get("item_id")
    if not item_id:
        return
    assemble_prop(c, world, item_id)


# =========================================================
# ASSEMBLE TILE
# action = { "type": "assemble_tile", "item_id": "item_box_wood_floor_01_abc" }
# Places one tile at character's current position; decrements box quantity.
# =========================================================

def _route_assemble_tile(c, world, action):
    from systems.assembly import assemble_tile
    item_id = action.get("item_id")
    if not item_id:
        return
    assemble_tile(c, world, item_id)


# =========================================================
# HIRE SERVICE
# action = {
#   "type":         "hire_service",
#   "service_type": "reconstruction",
#   "subtype":      "floor_tiling",
#   "details":      {"tiles": [{"x":1,"y":2,"material":"wood_floor_01"}, ...]},
#   "quantity":     5
# }
# Legitimate services bill via mailbox; illicit deduct cash immediately.
# =========================================================

def _route_hire_service(c, world, action):
    from systems.services import request_service
    request_service(
        c, world,
        service_type=action.get("service_type"),
        subtype=action.get("subtype"),
        details=action.get("details", {}),
        quantity=action.get("quantity", 1),
    )


# =========================================================
# MAIN ROUTER
# =========================================================

from systems.projects import ACTIONS as _PROJECT_ACTIONS  # noqa: E402
from systems.romances import ACTIONS as _ROMANCE_ACTIONS  # noqa: E402


def route_action(c, world, action, speech, definitions=None, available_actions=None):
    """
    Dispatch the LLM's action and speech into world state.

    action = {
        "type":   str,
        "target": str | None,
        "reason": str | None,
    }
    speech = {
        "utterance": str,
        ...
    }
    definitions = world["definitions"] (optional, for prop lookups)
    """
    if definitions is None:
        definitions = world.get("definitions", {})

    # Always apply speech first so it displays even if action fails
    if speech and (action or {}).get("type") in ("phone_call", "call") and not speech.get("medium"):
        speech["medium"] = "call"                        # what they say with a call is said on the call
        speech.setdefault("target", action.get("target_id") or action.get("target"))
    if speech:
        apply_speech(c, world, speech)

    if not action:
        return

    action_type = action.get("type", "")

    # Not every non-urgent decision is carried straight out: some are dropped, some wait on someone's opinion and
    # resume later (systems/pending_decisions.py)
    if not action.get("_resumed"):
        from systems import pending_decisions as _pd
        if action_type in _pd.DEFERRABLE and _pd.decide(world, c, action) != "go":
            return

    # Per the user's explicit ask: a visible, colored debug bubble (green
    # normally, purple for violent/illegal actions -- see debug_log.py)
    # every time an action actually dispatches, plus a low-importance
    # memory entry of the same event.
    from systems.debug_log import log_action, _resolve_target_name
    log_action(c, world, action_type, action.get("target_description") or "",
              target_id=action.get("target"), reason=action.get("reason"))

    # Per the user's explicit ask: the Inspector already shows a targeted
    # activity's own target (c.activity.target_id) once it's scaffolded --
    # but a quick, one-shot action like "examine" never scaffolds
    # c["activity"] at all (action_router.py::_route_examine just sets
    # animation_state and fires an incidental line), so its target was
    # never visible anywhere in the Inspector at all, confirmed live.
    # log_action()'s own current_debug_event expires in 6 ticks -- meant
    # for the fleeting debug bubble, not a readable Inspector line -- so
    # this is its own, longer-lived stamp instead of reusing that one.
    # Every dispatched action passes through this exact point regardless
    # of type, so this covers "any other action that has a target" the
    # same way, not just examine specifically.
    target_id = action.get("target")
    if target_id:
        c["last_action_target"] = {
            "action_type":  action_type,
            "target_id":    target_id,
            "target_name":  _resolve_target_name(world, target_id),
            "tick":         world.get("tick", 0),
            "expires_at_tick": world.get("tick", 0) + 120,   # 2 sim-minutes
        }

    # Real, evidence-based project task completion (systems/
    # social_projects.py, belief/opinion spec's own "the LLM cannot
    # simply claim 'I bought the food'" principle applied to project
    # tasks) -- every dispatched action passes through this exact point
    # regardless of type, so a task's completion_action_type is checked
    # against what the character actually just did, not what they say.
    if world.get("project_tasks"):
        from systems.social_projects import maybe_complete_tasks_for_action
        maybe_complete_tasks_for_action(c, world, action_type)

    # what using a device or prop leaves on it, for whoever examines it later (systems/traces.py)
    from systems.traces import leave_trace
    leave_trace(c, world, action)

    if (action_type not in MOVE_KINDS and action_type not in (None, "wait", "character_wait")) \
            or (speech or {}).get("utterance"):
        c.pop("_move_log", None)                        # did something: walking to the same place again isn't a loop
    if action_type == "move":
        _route_move(c, world, action)

    elif action_type == "jog_to":
        _route_move(c, world, action, mode="jog")

    elif action_type == "sneak_to":
        _route_move(c, world, action, mode="sneak")

    elif action_type == "interact":
        _route_interact(c, world, action, definitions)

    elif action_type in ("speak", "socialize"):
        # Speech was already applied above.
        # Also point character toward target if given.
        target_id = action.get("target")
        target_char = None
        if target_id:
            chars = world.get("characters", {})
            target_char = chars.get(target_id)
            if target_char:
                c["look_target"] = {
                    "x": target_char.get("x", 0),
                    "y": target_char.get("y", 0),
                }

        # Per the user's explicit ask: talking to someone shouldn't force
        # either side out of their seat. The listener's own activity/posture
        # is never touched by apply_speech() above -- they just keep doing
        # whatever they were doing. The speaker is the one who needs help:
        # if whoever they're approaching is already sitting, look for a free
        # seat nearby and sit there too, rather than standing over them.
        # Only the "already close enough" half (see _seat_near_point) --
        # carrying a chair over for this isn't wired.
        # Only the "already right there" case -- properly walking to a
        # farther seat first needs the same walk-then-arrive phase machinery
        # _route_interact uses, which speak/socialize (still instant/near-
        # instant here) doesn't have; sitting mid-stride would be its own
        # visible bug (the exact class just fixed for interact).
        if (target_char and target_char.get("posture") == "sitting_seat"
                and c.get("posture") != "sitting_seat"):
            seat = _seat_near_point(world, target_char.get("x", 0), target_char.get("y", 0))
            if seat:
                from systems.props import prop_distance
                if prop_distance(c, seat) <= INTERACT_WALK_RADIUS:
                    _sit_in(c, world, seat)
        # Confirmed live bug: "socialize" (unlike speak, eat, sleep, ...) never
        # scaffolded a real activity -- it's instant, sets nothing on
        # c["activity"] -- so nothing gated update_agent()'s cognition gate
        # (which only skips re-deciding while c["activity"] is set) from
        # firing again the moment the short idle cadence (~45-70 ticks)
        # elapsed. A character who picked "spend some time chatting" was
        # immediately eligible to abandon it and pick something else
        # ~1 sim-minute later -- confirmed live: a character cycling through
        # socialize/sit_ups/etc every 1-3 sim-minutes, never actually settling
        # into anything. "speak" (a single line, not a lingering activity) is
        # deliberately left instant.
        if action_type == "socialize":
            # Player report: a character was shown mid-"socialize" with
            # someone who was actually asleep in bed. This is the "don't
            # START it" half of the fix -- never scaffold the activity
            # against a target who's already asleep/off-grid at the
            # moment it's chosen; systems/social.py::
            # interrupt_socializing_with_unavailable_targets() is the
            # other half, for a target who falls asleep partway through
            # an already-running conversation.
            # A socialize needs someone to socialize WITH, awake (systems/social.py::why_cant_talk: asleep, napping,
            # away, unconscious): otherwise no activity -- and they are told why, so the next decision is about that.
            from systems.social import why_cant_talk
            why = why_cant_talk(target_char)
            # Only while they are talking: the line above started a conversation (systems/talk_scripts.py, which has them both stand and
            # talk), or it didn't -- and then there is nothing to be busy with. Live 2026-12-31: Marcus and Elena said goodbye, his next
            # line to her was dropped (they had just talked), and he "socialized" on his own for a quarter of an hour.
            from systems.talk_scripts import just_finished, talking
            if not why and not talking(world, c["id"], target_id):
                if just_finished(world, c["id"], target_id):
                    from brain.cognition_scheduler import wake_character
                    wake_character(c, world, "cant_talk", {"line": (
                        f"You and {str(target_char.get('name') or 'they').split(' ')[0]} have only just finished talking. Leave it for now "
                        "and do something else.")})
            elif not why and (c.get("activity") or {}).get("type") == "socialize" and c["activity"].get("target_id") == target_id:
                pass                                      # already standing and talking
            elif not why:
                c["activity"] = _occupy(c, world, _scaffold(
                    c, world, "socialize", target_id=target_id, interaction="talk",
                    duration=_INTERACTION_DURATIONS.get("socialize", 900),
                ))
            else:
                from brain.cognition_scheduler import wake_character
                who = (target_char or {}).get("name") or "anyone"
                wake_character(c, world, "cant_talk", {"line": (
                    "There's nobody here to chat with -- pick someone who's around and awake." if why == "nobody" else
                    f"{who} is {why} -- you can't sit down for a chat with them now. Let them be, or do something else "
                    "until they're up.")})

    elif action_type == "eat":
        _route_eat(c, world, action)

    elif action_type == "sleep":
        _route_sleep(c, world, action)

    elif action_type == "start_microwave":
        _route_start_microwave(c, world, action)

    elif action_type == "take_out_of_microwave":
        _route_take_out_of_microwave(c, world, action)

    elif action_type == "do_laundry_fill":
        _route_do_laundry_fill(c, world, action)

    elif action_type == "wash_dishes":
        _route_wash_dishes(c, world, action)

    elif action_type == "load_dishwasher":
        _route_load_dishwasher(c, world, action)

    elif action_type == "clean_floors":
        _route_clean_floors(c, world, action)

    elif action_type == "make_drawing":
        _route_make_drawing(c, world, action)

    elif action_type == "organize_items":
        _route_organize_items(c, world, action)

    elif action_type == "search_documents":
        _route_search_documents(c, world, action)

    elif action_type == "renew_insurance":
        from systems.insurance import renew_insurance
        renew_insurance(c, world)

    elif action_type == "invoke_contract_clause":
        _route_invoke_contract_clause(c, world, action)

    elif action_type == "waive_contract_clause":
        _route_waive_contract_clause(c, world, action)

    elif action_type == "mail_claim_document":
        _route_mail_claim_document(c, world, action)

    elif action_type == "dust_and_wipe":
        _route_dust_and_wipe(c, world, action)

    elif action_type == "water_plants":
        _route_water_plants(c, world, action)

    elif action_type == "weed_plants":
        _route_weed_plants(c, world, action)

    elif action_type == "harvest_plants":
        _route_harvest_plants(c, world, action)

    elif action_type == "redecorate_room":
        _route_redecorate_room(c, world, action)

    elif action_type == "subscribe_service":
        _route_subscribe_service(c, world, action)

    elif action_type == "cancel_subscription":
        _route_cancel_subscription(c, world, action)

    elif action_type == "insure_vehicle":
        _route_insure_vehicle(c, world, action)

    elif action_type == "buy_mobile_data":
        _route_buy_mobile_data(c, world, action)

    elif action_type == "report_id_lost":
        _route_report_id_lost(c, world, action)

    elif action_type == "wait":
        _route_wait(c, world, action)

    elif action_type == "work":
        _route_work(c, world)

    elif action_type == "describe":
        _route_describe(c, world, action)

    elif action_type == "recall":
        _route_recall(c, world, action, available_actions)

    elif action_type == "examine":
        _route_examine(c, world, action, available_actions)

    elif action_type == "visit_place":
        from systems.venues import route_visit
        route_visit(c, world, action)

    elif action_type in _ROMANCE_ACTIONS:
        from systems.romances import route as _romance_route
        _romance_route(c, world, action)

    elif action_type in _PROJECT_ACTIONS:
        from systems.projects import route as _project_route
        _project_route(c, world, action)

    elif action_type == "want_to_buy":
        from systems.wants import want_action
        want_action(c, world, action.get("about") or action.get("detail") or action.get("reason") or "")

    elif action_type in ("raise_life_plan", "research_life_plan", "update_life_plan", "book_advisor",
                         "formal_suggestion", "cast_vote"):
        words = action.get("about") or action.get("detail") or action.get("reason") or ""
        from systems import life_plans, formal_suggestions
        if action_type == "raise_life_plan":
            life_plans.raise_plan(c, world, words)
        elif action_type == "research_life_plan":
            life_plans.start_research(c, world, words)
        elif action_type == "book_advisor":
            life_plans.book_advisor(c, world, words)
        elif action_type == "formal_suggestion":
            formal_suggestions.raise_suggestion(c, world, words)
        elif action_type == "cast_vote":
            formal_suggestions.cast_vote_action(c, world, words)
        else:
            life_plans.update_plan(c, world, words)

    elif action_type == "consume":
        from systems.substances import route_consume
        route_consume(c, world, action)

    elif action_type == "look_around":
        _route_look_around(c, world, action, available_actions)

    elif action_type == "focus":
        _route_focus(c, world, action, available_actions)

    elif action_type == "list_available_actions":
        _route_list_available_actions(c, world, action, available_actions)

    elif action_type == "search":
        _route_search(c, world, action)

    elif action_type in ("trash", "destroy"):
        _route_trash(c, world, action)

    elif action_type == "carry":
        _route_carry(c, world, action)

    elif action_type == "clean":
        _route_clean(c, world, action, definitions)

    elif action_type == "wear":
        _route_wear(c, world, action, definitions)

    elif action_type == "undress":
        _route_undress(c, world, action)

    elif action_type == "assemble_prop":
        _route_assemble_prop(c, world, action)

    elif action_type == "assemble_tile":
        _route_assemble_tile(c, world, action)

    elif action_type == "drag_prop":
        _route_drag_prop(c, world, action)

    elif action_type == "push_prop":
        _route_push_prop(c, world, action)

    elif action_type == "let_go_prop":
        _route_let_go_prop(c, world, action)

    elif action_type == "hire_service":
        _route_hire_service(c, world, action)

    elif action_type == "build_wall":
        _route_build_wall(c, world, action)

    elif action_type == "remove_wall":
        _route_remove_wall(c, world, action)

    elif action_type == "paint_wall":
        _route_paint_wall(c, world, action)

    elif action_type in ("put_away_items", "tidy_up_items", "pick_up_items", "put_away_toys"):
        _route_put_away_items(c, world, action)
    elif action_type in ("spy", "spy_on", "eavesdrop", "listen_in"):
        _route_spy(c, world, action, "eavesdrop" if action_type in ("eavesdrop", "listen_in") else "spy")
    elif action_type in ("shop_online", "search_online", "compare_insurance", "browse_services"):
        _route_shop_online(c, world, action, "insurance" if action_type == "compare_insurance" else None)
    elif action_type in ("snoop_phone", "snoop", "look_through_phone"):
        _route_snoop_phone(c, world, action)
    elif action_type in ("wake_up", "wake", "wake_someone"):
        _route_wake(c, world, action)

    elif action_type == "ring_doorbell":
        _route_door_signal(c, world, action, method="ring_doorbell")
    elif action_type == "knock_on_door":
        _route_door_signal(c, world, action, method="knock_on_door")
    elif action_type == "lock_door":
        _route_lock_door(c, world, action, lock=True)
    elif action_type == "unlock_door":
        _route_lock_door(c, world, action, lock=False)
    elif action_type == "watch_tv":
        _route_watch_tv(c, world, action)
    elif action_type == "watch_movie":
        _route_watch_tv(c, world, action, movie=True)
    elif action_type == "play_video_game":                 # a console and its TV (systems/video_games.py)
        from systems.video_games import start as _play
        _play(c, world, action)

    # ── Phone ──────────────────────────────────────────────────────────────────
    elif action_type == "phone_call":
        _route_phone_call(c, world, action)
    elif action_type == "phone_answer":
        _route_phone_answer(c, world, action)
    elif action_type == "order_taxi_by_phone_call":
        _route_order_taxi_by_phone_call(c, world, action)
    elif action_type == "order_taxi_by_phone_app":
        _route_order_taxi_by_phone_app(c, world, action)
    elif action_type == "order_taxi":
        _route_order_taxi(c, world, action)
    elif action_type == "phone_send_text":
        _route_phone_send_text(c, world, action)
    elif action_type == "text" and (action.get("target_id") or action.get("target")):
        # "text" with a recipient is a text, not a glance -- with no words the conversation is written out for it
        # (_route_phone_send_text). Live (2026-12-15): Rebecca's "text Anthony" at 01:20, with no words, fell through to
        # phone_check -- her phone showed "texting Anthony", and nothing ever reached him.
        _route_phone_send_text(c, world, action)
    elif action_type == "call" and (action.get("target_id") or action.get("target")):
        _route_phone_call(c, world, action)
    elif action_type in ("phone_check", "call", "text"):
        _route_phone_check(c, world, action)
    elif action_type == "phone_read_text":
        _route_phone_read_text(c, world, action)
    elif action_type == "retrieve_phone":
        _route_retrieve_phone(c, world, action)
    elif action_type == "check_device":
        _route_check_device(c, world, action)
    elif action_type == "check_computer_history":
        _route_check_computer_history(c, world, action)
    elif action_type == "answer_about_pattern":
        _route_answer_about_pattern(c, world, action)
    elif action_type == "form_theory":
        _route_form_theory(c, world, action)
    elif action_type == "make_argument":
        _route_make_argument(c, world, action)
    elif action_type == "leave_conversation":
        _route_leave_conversation(c, world, action)
    elif action_type == "dismiss_conversation":
        _route_dismiss_conversation(c, world, action)
    elif action_type == "contact_business":
        _route_contact_business(c, world, action)
    elif action_type == "book_appointment":
        _route_book_appointment(c, world, action)

    # ── Computer ───────────────────────────────────────────────────────────────
    elif action_type == "computer_social_media":
        _route_computer(c, world, action, "computer_social_media")
    elif action_type == "computer_videos":
        _route_computer(c, world, action, "computer_videos")
    elif action_type == "computer_game":
        _route_computer(c, world, action, "computer_game")
    elif action_type in ("computer_browse_web", "computer_search_web", "computer_download_media",
                         "computer_ai_generation", "computer_stream", "computer_debate", "file_taxes"):
        _route_computer(c, world, action, action_type)
    elif action_type == "computer_wiki_research":
        _route_computer_wiki_research(c, world, action)
    elif action_type == "computer_news":
        _route_computer_news(c, world, action)
    elif action_type == "read_newspaper":
        _route_read_newspaper(c, world, action)
    elif action_type == "browse_news":
        _route_browse_news(c, world, action)
    elif action_type == "set_phone_alarm_clock":
        _route_set_phone_alarm_clock(c, world, action)
    elif action_type == "computer_window_shopping":
        _route_computer(c, world, action, "computer_window_shopping")
    elif action_type == "computer_dating":
        _route_computer(c, world, action, "computer_dating")
    elif action_type == "computer_job_search":
        _route_computer_job_search(c, world, action)
    elif action_type == "computer_apply_for_job":
        _route_computer_apply_for_job(c, world, action)
    elif action_type == "write_refine_resume":
        _route_write_refine_resume(c, world, action)
    elif action_type in ("computer_send_email", "computer_respond_email", "computer_check_email"):
        _route_computer_email(c, world, action)
    elif action_type == "browse_second_hand_marketplace":
        _route_browse_second_hand_marketplace(c, world, action)
    elif action_type == "sell_prop_item_second_hand":
        _route_sell_prop_item_second_hand(c, world, action)
    elif action_type == "buy_prop_item_second_hand":
        _route_buy_prop_item_second_hand(c, world, action)
    elif action_type == "estimate_avg_sell_value":
        _route_estimate_avg_sell_value(c, world, action)
    elif action_type == "ask_for_number":
        _route_ask_for_number(c, world, action)
    elif action_type == "call_dealer":
        _route_call_dealer(c, world, action)
    elif action_type == "browse_darknet_market":
        _route_browse_darknet_market(c, world, action)
    elif action_type == "order_darknet_listing":
        _route_order_darknet_listing(c, world, action)
    elif action_type == "write_diary":
        _route_write_diary(c, world, action)
    elif action_type == "computer_list_stocks":
        _route_computer_list_stocks(c, world, action)
    elif action_type == "computer_buy_stock":
        _route_computer_buy_stock(c, world, action)
    elif action_type == "computer_sell_stock":
        _route_computer_sell_stock(c, world, action)
    elif action_type == "computer_check_stock_value":
        _route_computer_check_stock_value(c, world, action)
    elif action_type == "computer_order_item":
        _route_computer_order_item(c, world, action)
    elif action_type == "computer_order_service":
        _route_computer_order_service(c, world, action)
    elif action_type == "social_browse_events":
        _route_social_browse_events(c, world, action)
    elif action_type == "social_event_rsvp":
        _route_social_event_rsvp(c, world, action)
    elif action_type == "social_event_comment":
        _route_social_event_comment(c, world, action)
    elif action_type == "social_event_attend":
        _route_social_event_attend(c, world, action)
    elif action_type == "social_event_plan":
        _route_social_event_plan(c, world, action)
    elif action_type == "organize_hobby_session":
        _route_organize_hobby_session(c, world, action)
    elif action_type == "plan_hobby_session":
        _route_plan_hobby_session(c, world, action)

    elif action_type == "leave_note":
        _route_leave_note(c, world, action)
    elif action_type == "give_excuse":
        _route_give_excuse(c, world, action)
    elif action_type == "announce_departure":
        _route_announce_departure(c, world, action)
    elif action_type == "apply_discipline":
        _route_apply_discipline(c, world, action)
    elif action_type == "apply_reward":
        _route_apply_discipline(c, world, action)   # same pipeline
    elif action_type == "negotiate_contract":
        _route_negotiate_contract(c, world, action)

    elif action_type in ("hug", "kiss", "kiss_peck", "kiss_deep", "cuddle", "hold_hands", "handshake", "high_five"):
        _route_propose_touch(c, world, action, action_type)
    elif action_type == "respond_touch":
        _route_respond_touch(c, world, action)

    elif action_type == "confront":
        _route_confront(c, world, action)
    elif action_type in ("announce_leaving", "call_off_leaving"):
        # systems/rifts.py, on the main thread
        from core.event_bus import emit
        emit("leaving_" + ("announced" if action_type == "announce_leaving" else "called_off"),
             {"character_id": c["id"], "about": action.get("about") or action.get("target"),
              "days": action.get("days"), "purpose": action.get("purpose"), "reason": action.get("reason")})
    elif action_type == "call_911":
        _route_call_911(c, world, action)
    elif action_type == "call_parent":
        _route_call_parent(c, world, action)
    elif action_type == "administer_first_aid":
        _route_administer_first_aid(c, world, action)
    elif action_type == "plant_seed":
        _route_plant_seed(c, world, action)
    elif action_type == "water":
        _route_water(c, world, action)
    elif action_type == "pull_weed":
        _route_pull_weed(c, world, action)
    elif action_type == "harvest":
        _route_harvest(c, world, action)
    elif action_type == "collect":
        _route_collect(c, world, action)
    elif action_type == "put_in_container":
        _route_put_in_container(c, world, action)
    elif action_type == "stow_prop":
        _route_stow_prop(c, world, action)
    elif action_type == "retrieve_prop":
        _route_retrieve_prop(c, world, action)
    elif action_type == "jog":
        _route_jog(c, world, action)
    elif action_type == "sit_ups":
        _route_sit_ups(c, world, action)
    elif action_type == "chin_ups":
        _route_chin_ups(c, world, action)
    elif action_type == "lift_weights":
        _route_lift_weights(c, world, action)
    elif action_type == "practice_juggling":
        _route_practice_juggling(c, world, action)
    elif action_type == "sing_karaoke":
        _route_sing_karaoke(c, world, action)
    elif action_type == "listen_to_music":
        _route_listen_to_music(c, world, action)
    elif action_type == "play_instrument":
        _route_play_instrument(c, world, action)
    elif action_type == "dance":
        _route_dance(c, world, action)
    elif action_type == "mimic_adult":
        _route_mimic_adult(c, world, action)
    elif action_type == "play_alone":
        _route_play_alone(c, world, action)
    elif action_type == "homework":
        _route_homework(c, world, action)
    elif action_type == "jump_on_bed":
        _route_jump_on_bed(c, world, action)
    elif action_type in ("grab_offensive", "hold", "punch", "kick", "shove", "threaten", "stab", "knock"):
        _route_hostile_action(c, world, action)
    elif action_type == "steal_from":
        _route_steal_from(c, world, action)
    elif action_type == "dodge":
        _route_dodge(c, world, action)
    elif action_type == "block":
        _route_block(c, world, action)
    elif action_type == "turn_and_run":
        _route_turn_and_run(c, world, action)
    elif action_type == "wrestle":
        _route_wrestle(c, world, action)
    elif action_type == "release_hold":
        _route_release_hold(c, world, action)
    elif action_type == "wield_item":
        _route_wield_item(c, world, action)

    elif action_type == "propose_chore":
        _route_propose_chore(c, world, action)
    elif action_type == "respond_chore":
        _route_respond_chore(c, world, action)
    elif action_type == "advance_chore_round":
        _route_advance_chore_round(c, world, action)
    elif action_type == "propose_recurring":
        _route_propose_recurring(c, world, action)

    elif action_type == "propose_social":
        _route_propose_social(c, world, action)
    elif action_type == "respond_social":
        # respond()/proposer_advance_round() (systems/proposals.py) are
        # already kind-agnostic — they look up by proposal_id, not kind —
        # so the same chore-proposal routers handle social_ask proposals
        # too rather than duplicating identical logic under a new name.
        _route_respond_chore(c, world, action)
    elif action_type == "advance_social_round":
        _route_advance_chore_round(c, world, action)

    elif action_type == "propose_romantic":
        _route_propose_romantic(c, world, action)
    elif action_type == "respond_romantic":
        # Same kind-agnostic reuse as respond_social above.
        _route_respond_chore(c, world, action)

    elif action_type == "propose_rule":
        _route_propose_rule(c, world, action)
    elif action_type == "add_rule_exception":
        _route_add_rule_exception(c, world, action)
    elif action_type == "propose_request":
        _route_propose_request(c, world, action)
    elif action_type == "respond_request":
        # Same reuse trick as respond_social above — respond() dispatches
        # by proposal_id, not by the action-type string that invoked it.
        _route_respond_chore(c, world, action)
    elif action_type == "advance_request_round":
        _route_advance_chore_round(c, world, action)
    elif action_type == "propose_item_loan":
        _route_propose_item_loan(c, world, action)
    elif action_type == "respond_item_loan":
        _route_respond_chore(c, world, action)
    elif action_type == "advance_item_loan_round":
        _route_advance_chore_round(c, world, action)
    elif action_type == "propose_trade":
        target = world.get("characters", {}).get(action.get("target"))
        if target and target is not c:
            from systems.trades import propose_trade
            propose_trade(c, world, target, action.get("terms") or action.get("detail") or action.get("reason") or "")
    elif action_type == "respond_trade":
        from systems.trades import respond_trade
        respond_trade(c, world, action.get("target") or action.get("proposal_id"),
                      action.get("response") or action.get("detail") or "")
    elif action_type == "propose_item_sale":
        _route_propose_item_sale(c, world, action)
    elif action_type == "respond_item_sale":
        _route_respond_chore(c, world, action)
    elif action_type == "advance_item_sale_round":
        _route_advance_chore_round(c, world, action)
    elif action_type == "propose_project":
        _route_propose_project(c, world, action)
    elif action_type == "respond_project":
        _route_respond_project(c, world, action)
    elif action_type == "assign_project_task":
        _route_assign_project_task(c, world, action)
    elif action_type == "complete_project_task":
        _route_complete_project_task(c, world, action)
    elif action_type == "withdraw_from_project":
        _route_withdraw_from_project(c, world, action)
    elif action_type == "post_social_media":
        _route_post_social_media(c, world, action)
    elif action_type == "like_social_post":
        _route_like_social_post(c, world, action)
    elif action_type == "unlike_social_post":
        _route_unlike_social_post(c, world, action)
    elif action_type == "comment_on_social_post":
        _route_comment_on_social_post(c, world, action)

    elif action_type == "breastfeed":
        _route_breastfeed(c, world, action)
    elif action_type == "bottle_feed":
        _route_bottle_feed(c, world, action)
    elif action_type == "hold_baby":
        _route_hold_baby(c, world, action)
    elif action_type == "put_baby_in_carriage":
        _route_put_baby_in_carriage(c, world, action)
    elif action_type == "feed_child":
        _route_feed_child(c, world, action)
    elif action_type == "remind_child":
        _route_remind_child(c, world, action)
    elif action_type == "check_on_kids":
        _route_check_on_kids(c, world, action)

    # ── Posture ──────────────────────────────────────────────────────────
    elif action_type == "sit_down":
        _route_sit_down(c, world, action)
    elif action_type == "sit_and_relax":
        _route_sit_and_relax(c, world, action)
    elif action_type == "stand_up":
        _route_stand_up(c, world, action)
    elif action_type == "lie_down":
        _route_lie_down(c, world, action)
    elif action_type == "lean_against_wall":
        _route_lean_against_wall(c, world, action)
    elif action_type == "push_off_wall":
        _route_push_off_wall(c, world, action)
    elif action_type == "add_to_stack":
        _route_add_to_stack(c, world, action)
    elif action_type == "put_down_stack":
        _route_put_down_stack(c, world, action)
    elif action_type == "search_stack":
        _route_search_stack(c, world, action)
    elif action_type == "take_from_stack":
        _route_take_from_stack(c, world, action)
    elif action_type == "pocket_item":
        _route_pocket_item(c, world, action)
    elif action_type in ("lock_storage", "unlock_storage", "fit_lock", "give_access", "revoke_access", "change_combination"):
        from systems.prop_locks import route as _locks
        _locks(c, world, action_type, action)
    elif action_type in ("issue_ultimatum", "respond_to_ultimatum", "withdraw_ultimatum", "enforce_ultimatum"):
        from systems.conditional_demands import route as _ultimatum
        _ultimatum(c, world, action_type, action)
    elif action_type == "change_outfit":
        from systems.outfits import match_option, start_change
        words = action.get("about") or action.get("detail") or action.get("option") or action.get("reason") or ""
        option, occasion = match_option(c, world, words)
        if option:
            start_change(c, world, option, occasion)

# =========================================================
# SOCIAL CONTRACT HANDLERS
# =========================================================

def _route_announce_departure(c, world, action):
    """
    Character announces they are leaving.
    Sets _announced_departure flag and fires an incidental speech bubble.
    target_id: authority or authorized person to tell (optional — will find one)
    """
    target_id = action.get("target_id") or action.get("target")
    chars     = world.get("characters", {})

    # If no explicit target, find an authority in same location
    if not target_id:
        cur_loc = c.get("current_location") or c.get("building_id")
        for oid, other in chars.items():
            if oid == c["id"]:
                continue
            other_loc = other.get("current_location") or other.get("building_id")
            if other_loc != cur_loc:
                continue
            rel = c.get("relationships", {}).get(oid, {})
            if any(lbl in rel.get("labels", []) for lbl in ("parent","guardian","spouse","partner")):
                target_id = oid
                break

    try:
        from systems.incidental_speech import fire_incidental
        import random
        phrases = [
            "I'm heading out.",
            "Just letting you know I'm leaving.",
            "Going out — be back later.",
        ]
        fire_incidental(c, "announce", random.choice(phrases), world, target_id=target_id)
    except Exception:
        pass

    from systems.incidental_speech import note_announced
    note_announced(c, world)


def _route_apply_discipline(c, world, action):
    """
    Authority applies a disciplinary or reward method to a subject.
    action: {type: "apply_discipline", target_id: subject_id, method_id: "grounding"}
    """
    target_id = action.get("target_id") or action.get("target")
    method_id = action.get("method_id") or action.get("method")
    if not target_id or not method_id:
        return
    subject = world.get("characters", {}).get(target_id)
    if not subject:
        return

    try:
        from systems.conditioning import apply_discipline
        apply_discipline(subject, c, method_id, world)
        # Clear the intention that prompted this (see systems/child_care.py's
        # discipline_child_* intention, injected by _route_call_parent below)
        # -- same close-the-loop pattern feed_child/remind_child already use.
        _clear_parent_intention(c, f"discipline_child_{target_id}")
    except Exception:
        pass


def _route_leave_note(c, world, action):
    """
    Character writes and leaves a note on a message_surface prop.
    action: {type: "leave_note", text: "...", target_id: prop_id (optional)}
    """
    text = action.get("text") or action.get("message")
    try:
        from systems.excuses import leave_note
        leave_note(c, world, text=text)
    except Exception:
        from systems.incidental_speech import note_announced
        note_announced(c, world)
        c["_left_note_this_tick"] = True


def _route_give_excuse(c, world, action):
    """
    Character gives an explanation or excuse when confronted.
    action: {type: "give_excuse", target_id: authority_id, question_type: "who"|"where"|"what"|"when"}
    The system decides: vague truth → omission → lie, based on relationship + privacy.
    """
    target_id     = action.get("target_id") or action.get("target")
    question_type = action.get("question_type", "where")
    if not target_id:
        return
    authority = world.get("characters", {}).get(target_id)
    if not authority:
        return

    try:
        from systems.excuses import generate_excuse
        from systems.incidental_speech import fire_incidental
        result = generate_excuse(c, authority, question_type, world)
        fire_incidental(c, "inform", result["text"], world, target_id=target_id)
        # Log if it was a lie
        if result.get("is_lie"):
            c.setdefault("_recent_lie_to", {})[target_id] = result["lie_detail"]
        # Evasive but not an outright lie (vague deflection/refusal) —
        # weaker evidence than a caught lie, still noticed by the asker
        # who's already standing right here (systems/worries.py).
        elif result.get("vagueness", 0) > 0.5:
            from systems.worries import bump_suspicion
            bump_suspicion(
                authority, c["id"], 0.075, "evasive",
                f"{c.get('name', c['id'])} was evasive when asked about something",
                world,
            )
    except Exception:
        pass


def _route_negotiate_contract(c, world, action):
    """
    Subject proposes modification to an existing social contract.
    action: {type: "negotiate_contract", contract_id: "...",
             proposed_terms: {...}, exchange_offer: "..."}
    """
    contract_id    = action.get("contract_id")
    proposed_terms = action.get("proposed_terms", {})
    exchange_offer = action.get("exchange_offer", "")

    contract = world.get("social_contracts", {}).get(contract_id)
    if not contract:
        # Try to find active contract where c is subject
        for cid_loop in c.get("social_contract_ids", []):
            ct = world.get("social_contracts", {}).get(cid_loop, {})
            if ct.get("status") == "active" and ct.get("subject_id") == c["id"]:
                contract = ct
                break
    if not contract:
        return

    try:
        from systems.social_contracts import propose_contract_modification
        propose_contract_modification(contract, c["id"], proposed_terms,
                                      exchange_offer, world)
    except Exception:
        pass


# =========================================================
# TOUCH PROPOSAL HANDLERS
# =========================================================

def _route_propose_touch(c, world, action, template_id):
    """
    Character proposes a hug / kiss / cuddle to a target.
    Stores touch_negotiation state; recipient resolves on next tick.
    """
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    chars     = world.get("characters", {})
    recipient = chars.get(target_id)
    if not recipient:
        return
    # Must be at same location. building_id is the one live-maintained
    # spatial field (movement.py, room_assignment.py) — current_location
    # is never written anywhere, so comparing it always passed regardless
    # of real proximity.
    if c.get("building_id") != recipient.get("building_id"):
        return

    try:
        from systems.intimacy import propose_touch
        propose_touch(c, recipient, template_id, world)
    except Exception:
        pass


def _route_respond_touch(c, world, action):
    """
    Character manually responds to a pending touch proposal.
    Used when the player overrides the AI decision.
    action: {"type": "respond_touch", "target_id": proposer_id, "response": "accept"|"reject"}
    """
    proposer_id = action.get("target_id") or action.get("target")
    response    = action.get("response", "accept")
    if not proposer_id:
        return
    proposer = world.get("characters", {}).get(proposer_id)
    if not proposer:
        return

    try:
        from systems.intimacy import respond_to_touch_proposal
        respond_to_touch_proposal(c, proposer, response, world)
    except Exception:
        pass


# =========================================================
# HOSTILE INTENTIONS / EMERGENCY HANDLERS — see
# systems/conflict_pipeline.py and systems/emergency.py
# =========================================================

def _route_confront(c, world, action):
    """
    Character deliberately confronts another over accumulated grievances.
    action: {"type": "confront", "target_id": other_id}
    Hands off to the existing trait/dice-driven conflict state machine
    (systems/conflict_pipeline.py) — same formulaic resolution it already
    uses when triggered automatically via confrontation_desired. Only the
    decision to confront is the LLM's; everything after is the same
    non-fluid pipeline used everywhere else, per the user's explicit
    fluid-vs-scripted boundary.
    """
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    target = world.get("characters", {}).get(target_id)
    if not target:
        return
    # Locality — building_id is the one live-maintained spatial field,
    # same fix applied to every other locality gate this session.
    if c.get("building_id") != target.get("building_id"):
        return

    # the confrontation itself (social/confrontations.py) is opened on the main thread; what is said, and how it
    # goes, is the characters' own doing from here
    from core.event_bus import emit
    emit("confront_requested", {"initiator_id": c["id"], "target_id": target_id,
                                "type": action.get("confrontation_type") or action.get("kind"),
                                "problem": action.get("issue") or action.get("problem") or action.get("reason"),
                                "desired_outcome": action.get("desired_outcome")})


def _route_call_911(c, world, action):
    """
    Character calls 911 about a specific incident they're aware of.
    action: {"type": "call_911", "target_id": incident_id}
    Lock-in: the first successful call reports the incident; later calls on
    the same incident are a harmless no-op (see emergency.py::resolve() /
    auto_report_incidents() for the rest of the already-wired dispatch
    chain — create_911_call() itself emits emergency_call_created, which
    core/event_handlers.py already subscribes to dispatch() on).
    """
    incident_id = action.get("target_id") or action.get("target")
    if not incident_id:
        return
    incident = next(
        (i for i in world.get("incidents", []) if i["id"] == incident_id),
        None,
    )
    if not incident or incident.get("reported"):
        return
    if incident.get("offender_id") == c["id"]:
        return                       # nobody phones the police on their own assault

    # Awareness gate: either a direct participant, or physically close
    # enough to have witnessed it — same Manhattan-4 radius
    # emergency.py::resolve() already uses for responder effect.
    loc = incident.get("location", {})
    is_participant = c["id"] in incident.get("participants", [])
    is_nearby = (
        "x" in loc and "y" in loc
        and abs(c.get("x", 0) - loc["x"]) + abs(c.get("y", 0) - loc["y"]) < 4
    )
    if not (is_participant or is_nearby):
        return

    from systems.emergency import INCIDENT_CALL_TYPE
    entry = INCIDENT_CALL_TYPE.get(incident.get("type"))
    emergency_type, report = (entry[0], entry[1]) if entry else ("police", "There's an emergency.")

    try:
        from systems.emergency import create_911_call, call_report
        create_911_call(world, c, emergency_type, call_report(world, incident, report), incident_id=incident["id"])
        incident["reported"] = True
        incident["caller_id"] = c["id"]
    except Exception:
        pass


def _route_call_parent(c, world, action):
    """
    Adult witness to a child's hostile act calls the child's parent(s)
    instead of 911 (see systems/hostile_actions.py's offender_is_minor/
    victim_injured incident tagging). Mirrors _route_call_911's incident
    lookup + awareness gate exactly; the extra gates below are specific to
    this action -- wrong incident shape, or a child trying to call on
    themselves, is a silent no-op, same style call_911 already uses.
    action: {"type": "call_parent", "target_id": incident_id}
    """
    if c.get("age_group") not in ("adult", "elderly"):
        return

    incident_id = action.get("target_id") or action.get("target")
    if not incident_id:
        return
    incident = next(
        (i for i in world.get("incidents", []) if i["id"] == incident_id),
        None,
    )
    if not incident or incident.get("reported"):
        return
    if not incident.get("offender_is_minor") or incident.get("victim_injured"):
        return

    loc = incident.get("location", {})
    is_participant = c["id"] in incident.get("participants", [])
    is_nearby = (
        "x" in loc and "y" in loc
        and abs(c.get("x", 0) - loc["x"]) + abs(c.get("y", 0) - loc["y"]) < 4
    )
    if not (is_participant or is_nearby):
        return

    offender = world.get("characters", {}).get(incident.get("offender_id"))
    if not offender:
        return

    try:
        from systems.child_care import _find_parents_for_child
        from brain.intentions import add_intention

        parents = _find_parents_for_child(offender, world)
        if not parents:
            return

        for parent in parents:
            add_intention(parent, {
                "type":     f"discipline_child_{offender['id']}",
                "category": "health",
                "priority": 85,
                "reason":   f"{offender.get('name', 'your child')} got into a fight and needs to be dealt with",
                "child_id": offender["id"],
            })
        incident["reported"] = True
    except Exception:
        pass


# =========================================================
# FIRST AID — see systems/health.py's per-bodypart damage rework
# (treat_body_part, Round 2). Same "immediate, no _scaffold activity"
# shape as confront/call_911/call_parent above -- resolves in a single
# tick rather than spawning an ongoing activity.
# =========================================================

_FIRST_AID_ITEM_TEMPLATES = ("first_aid_kit", "bandages")
_SEVERITY_RANK = {"severe": 3, "medium": 2, "low": 1}


def _worst_untreated_body_part(target):
    """Pick the body part with the highest-severity untreated hazard, so
    administer_first_aid can be called without the LLM having to name a
    specific body_part."""
    hs = target.get("health_state", {})
    best = None
    best_rank = -1
    for part, bp in hs.get("body_parts", {}).items():
        if not any(not h.get("treated") for h in bp.get("hazards", {}).values()):
            continue
        rank = _SEVERITY_RANK.get(bp.get("severity_level"), 0)
        if rank > best_rank:
            best, best_rank = part, rank
    return best


def _route_administer_first_aid(c, world, action):
    """
    Character applies first aid to a damaged body part -- their own, or a
    nearby other's. Requires a first_aid_kit or bandages item with
    uses > 0 in inventory; one use is consumed per attempt (mirrors
    containers.py's bucket["uses"] decrement pattern -- see
    systems/health.py::treat_body_part for what it actually does:
    marks treatable hazards on that part "treated" and reduces its pain,
    it doesn't cure them outright).
    action: {"type": "administer_first_aid", "target_id": char_id
             (optional, defaults to self), "body_part": one of
             health.BODY_PARTS (optional, defaults to the target's
             worst untreated part)}
    """
    from systems.personal_items import get_item_by_template, remove_item
    from systems.health import treat_body_part, BODY_PARTS

    target_id = action.get("target_id") or action.get("target") or c["id"]
    target = c if target_id == c["id"] else world.get("characters", {}).get(target_id)
    if not target:
        return
    if target is not c and c.get("building_id") != target.get("building_id"):
        return

    item = None
    for template_id in _FIRST_AID_ITEM_TEMPLATES:
        item = get_item_by_template(c, template_id)
        if item and item.get("uses", 0) > 0:
            break
        item = None
    if not item:
        return

    body_part = action.get("body_part")
    if body_part not in BODY_PARTS:
        body_part = _worst_untreated_body_part(target)
    if not body_part:
        return

    treated = treat_body_part(target, world, body_part, method="first_aid")

    item["uses"] = item.get("uses", 1) - 1
    if item["uses"] <= 0:
        remove_item(c, item["id"])

    if treated:
        try:
            from brain.memory import store_memory
            who = "myself" if target is c else target.get("name", "someone")
            store_memory(
                c, f"Gave first aid to {who}'s {body_part.replace('_', ' ')}.",
                0.6, ["health", "first_aid"], "health", world.get("tick", 0),
            )
        except Exception:
            pass


# =========================================================
# PLANTS — see systems/plants.py. Four simple, immediate interactions
# (no _scaffold/multi-tick activity machinery -- same shape as
# confront/call_911/call_parent above), each resolving a prop target and
# calling straight into plants.py.
# =========================================================

def _route_plant_seed(c, world, action):
    """
    action: {"type": "plant_seed", "plant_template_id": "...",
             "target_id": pot_prop_id}  -- plant into an existing empty pot
    OR      {"type": "plant_seed", "plant_template_id": "...",
             "x": ..., "y": ...}         -- new soil-grown plant at a tile
    """
    plant_template_id = action.get("plant_template_id")
    if not plant_template_id:
        return
    from systems.plants import plant_seed
    from systems.props import get_prop_by_id

    target_id = action.get("target_id") or action.get("target")
    if target_id:
        prop = get_prop_by_id(world, target_id)
        if not prop:
            return
        plant_seed(world, plant_template_id, target_prop=prop)
    else:
        x, y = action.get("x"), action.get("y")
        if x is None or y is None:
            return
        plant_seed(world, plant_template_id, x=x, y=y, household_id=c.get("household_id"))


def _route_water(c, world, action):
    """action: {"type": "water", "target_id": plant_prop_id} -- ad hoc,
    single-plant watering (the multi-stage "water_plants" household
    chore, systems/task_process.py, is the normal path for a whole
    round). Still requires a filled watering can (systems/containers.py's
    liquid-capacity helpers), consuming one use -- same capacity concept
    either way."""
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, target_id)
    if not prop:
        return
    from systems.chores import find_watering_can
    from systems.containers import water_uses_remaining, use_water
    can, _source = find_watering_can(c, world)
    if not can or water_uses_remaining(can) <= 0:
        return
    from systems.plants import water_plant
    if not water_plant(prop, world):
        return
    use_water(can)

    # Closes the loop on an accepted "water_plants" chore proposal
    # (systems/proposals.py) -- mirrors do_laundry_fill's _pending_chore
    # hand-off in activities.py, but consumed right here since watering
    # resolves immediately rather than through the multi-tick activity
    # completion pipeline laundry uses.
    household = world.get("households", {}).get(c.get("household_id"))
    if household:
        pending = household.get("_pending_chore")
        if pending and pending.get("chore_id") == "water_plants":
            household.pop("_pending_chore", None)


def _route_pull_weed(c, world, action):
    """action: {"type": "pull_weed", "target_id": plant_prop_id}"""
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, target_id)
    if not prop:
        return
    from systems.plants import pull_weed
    pull_weed(prop, world)


def _route_harvest(c, world, action):
    """action: {"type": "harvest", "target_id": plant_prop_id,
    "dest_id": optional carried/worn container to deposit into --
    defaults to held_stack, same as collect below}.
    Plant-specific sugar over the generic collect mechanic
    (systems/containers.py::collect_item) -- harvest is scoped to a
    plant's own fruit container; maturity gating is implicit, since
    nothing to collect exists until systems/plants.py's tick_plants
    populates that container at the growing->mature transition."""
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, target_id)
    if not prop or not prop.get("plant_state"):
        return
    from systems.containers import collect_item
    collect_item(c, world, prop, dest_id=action.get("dest_id"))


def _route_collect(c, world, action):
    """action: {"type": "collect", "source_id": container_id,
    "item_id": optional specific item, "dest_id": optional carried/worn
    container to deposit into -- defaults to held_stack ("stacked in
    hand")}. Generic version of harvest above: source can be any
    container -- storage furniture, a bag/basket, a worn backpack, or a
    plant's fruit container (see systems/containers.py)."""
    source_id = action.get("source_id") or action.get("target_id") or action.get("target")
    if not source_id:
        return
    from systems.containers import resolve_container, collect_item
    source = resolve_container(c, world, source_id)
    if not source:
        return
    collect_item(c, world, source, item_id=action.get("item_id"), dest_id=action.get("dest_id"))


# =========================================================
# STORE / RETRIEVE -- the reverse of collect above, plus whole-PROP
# storage (systems/containers.py's PROP_SLOT_COST/store_prop_in_
# container/retrieve_prop_from_container -- e.g. a car's trunk, but
# generic to any reachable container). No walk/reachability gate here,
# same as collect/harvest above -- this container system has never
# needed one.
# =========================================================

def _route_put_in_container(c, world, action):
    """action: {"type": "put_in_container", "item_id": ..., "container_id": ...}
    -- take a carried/worn/stored item and put it in any reachable
    container (a car's trunk, a wardrobe, a chest, ...). If the
    container is full or rejects it, the item goes back to wherever it
    came from rather than vanishing."""
    item_id = action.get("item_id")
    container_id = action.get("container_id") or action.get("target_id") or action.get("target")
    if not item_id or not container_id:
        return
    from systems.containers import resolve_container, add_to_container
    from systems.activities import _take_item_anywhere
    container = resolve_container(c, world, container_id)
    if not container:
        return
    if container.get("lock"):                              # locked: only with a key or the code (systems/prop_locks.py)
        from systems.prop_locks import may_open
        if not may_open(c, world, container):
            return
    item = _take_item_anywhere(c, world, item_id)
    if not item:
        return
    result = add_to_container(container, item)
    if not result.get("success"):                          # didn't fit: back in their hands, or set down by them
        from systems.hands import take_into_hands
        if not take_into_hands(c, item):
            item.update(location="placed", x=c.get("x", 0), y=c.get("y", 0), placed_by=c.get("id"),
                        placed_at_tick=world.get("tick", 0))
            world.setdefault("placed_items", {})[item["id"]] = item


def _route_stow_prop(c, world, action):
    """action: {"type": "stow_prop", "target_id": prop_id, "container_id": ...}
    -- pick up a whole prop from the world (not an item) and store it in
    a reachable container, e.g. putting a spare tire in the trunk."""
    target_id = action.get("target_id") or action.get("target")
    container_id = action.get("container_id")
    if not target_id or not container_id:
        return
    from systems.props import get_prop_by_id
    from systems.containers import resolve_container, store_prop_in_container
    prop = get_prop_by_id(world, target_id)
    container = resolve_container(c, world, container_id)
    if not prop or not container or prop is container:
        return
    store_prop_in_container(world, container, prop)


def _route_retrieve_prop(c, world, action):
    """action: {"type": "retrieve_prop", "container_id": ..., "prop_id": ...}
    -- take a stored prop back out of a container and place it in the
    world at the character's current position."""
    container_id = action.get("container_id") or action.get("target_id") or action.get("target")
    prop_id = action.get("prop_id")
    if not container_id or not prop_id:
        return
    from systems.containers import resolve_container, retrieve_prop_from_container
    container = resolve_container(c, world, container_id)
    if not container:
        return
    retrieve_prop_from_container(
        world, container, prop_id,
        x=c.get("x"), y=c.get("y"), building_id=c.get("building_id"),
    )


# =========================================================
# EXERCISE — see systems/exercise.py (fitness_level, injury risk,
# attractiveness bonus, all pre-existing but never wired to a real
# trigger until now) and systems/body_composition.py (calorie burn).
# Duration `_scaffold` activities, not instant -- exercise takes time,
# same as eat/sleep. jog/sit_ups need no target; chin_ups/lift_weights
# require a nearby prop whose template declares the matching anchor
# interaction (do_pull_ups / lift_weights) -- pull_up_bar and
# weight_bench already exist with exactly these anchors.
# =========================================================

_EXERCISE_REQUIRED_INTERACTION = {
    "chin_ups":     "do_pull_ups",
    "lift_weights": "lift_weights",
}
_EXERCISE_DURATION_TICKS = 1800

def _route_exercise_activity(c, world, action, activity_type):
    target_id = action.get("target")
    required_interaction = _EXERCISE_REQUIRED_INTERACTION.get(activity_type)
    if required_interaction:
        if not target_id:
            return
        from systems.props import get_prop_by_id
        prop = get_prop_by_id(world, target_id)
        if not prop:
            return
        tpl = world.get("definitions", {}).get("prop_templates", {}).get(prop.get("template"), {})
        if not any(a.get("interaction") == required_interaction for a in tpl.get("anchors", [])):
            return

    c["activity"] = _occupy(c, world, _scaffold(
        c, world, activity_type,
        target_id=target_id,
        interaction=activity_type,
        duration=_EXERCISE_DURATION_TICKS,
    ))


def _route_jog(c, world, action):
    _route_exercise_activity(c, world, action, "jog")


def _route_sit_ups(c, world, action):
    _route_exercise_activity(c, world, action, "sit_ups")


def _route_chin_ups(c, world, action):
    _route_exercise_activity(c, world, action, "chin_ups")


def _route_lift_weights(c, world, action):
    _route_exercise_activity(c, world, action, "lift_weights")



# =========================================================
# MUSIC -- listen_to_music/play_instrument/sing/dance
# See systems/lt_needs.py's "creative" need. The music-related anchor
# interactions (record_player's play_music, music_room's listen_to_music/
# practice_instrument, piano/keyboard/drum_kit's play_*, karaoke_machine's
# sing_karaoke) already existed in prop_templates -- reachable only
# through the generic, no-payoff "interact" action before this (see the
# module docstring above _INTERACTION_DURATIONS for that same class of
# gap). sing/dance need no prop, same as jog.
# =========================================================

_MUSIC_REQUIRED_INTERACTIONS = {
    "listen_to_music": ("listen_to_music", "play_music"),
    "play_instrument": ("play_piano", "play_keyboard", "play_drums", "practice_instrument"),
}
_MUSIC_DURATION_TICKS = {
    "listen_to_music": 1200,  # 20 min
    "play_instrument": 1800,  # 30 min, matches computer_use
    "dance":            900,  # 15 min
}

def _route_music_activity(c, world, action, activity_type):
    target_id = action.get("target")
    required = _MUSIC_REQUIRED_INTERACTIONS.get(activity_type)
    if required:
        if not target_id:
            return
        from systems.props import get_prop_by_id
        prop = get_prop_by_id(world, target_id)
        if not prop:
            return
        tpl = world.get("definitions", {}).get("prop_templates", {}).get(prop.get("template"), {})
        if not any(a.get("interaction") in required for a in tpl.get("anchors", [])):
            return

    c["activity"] = _occupy(c, world, _scaffold(
        c, world, activity_type,
        target_id=target_id,
        interaction=activity_type,
        duration=_MUSIC_DURATION_TICKS[activity_type],
    ))
    if activity_type == "listen_to_music":
        _what_is_on(c, world, action)


def _route_listen_to_music(c, world, action):
    _route_music_activity(c, world, action, "listen_to_music")


def _route_play_instrument(c, world, action):
    _route_music_activity(c, world, action, "play_instrument")


def _route_dance(c, world, action):
    _route_music_activity(c, world, action, "dance")


# =========================================================
# CHILDISH INTENTIONS -- mimic_adult/play_alone/homework/jump_on_bed
# context_builder.py only ever offers these to age_group=="child"; the
# route handlers themselves don't re-check age since nothing else routes
# these action types in.
# =========================================================

_CHILD_ACTIVITY_DURATION_TICKS = {
    "mimic_adult":  300,   # 5 min -- a quick, in-the-moment copy-cat beat
    "play_alone":   1200,  # 20 min
    "homework":     1800,  # 30 min
    "jump_on_bed":  300,   # 5 min -- a short mischief burst, not a real activity
}


def _route_mimic_adult(c, world, action):
    target_id = action.get("target")
    if not target_id:
        return
    adult = world.get("characters", {}).get(target_id)
    if not adult or adult.get("age_group") not in ("adult", "elderly"):
        return

    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "mimic_adult",
        target_id=target_id,
        interaction="mimic_adult",
        duration=_CHILD_ACTIVITY_DURATION_TICKS["mimic_adult"],
    ))
    c["activity"]["state"]["mimicked_activity"] = (adult.get("activity") or {}).get("type")


def _route_play_alone(c, world, action):
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "play_alone",
        interaction="play_alone",
        duration=_CHILD_ACTIVITY_DURATION_TICKS["play_alone"],
    ))


def _route_homework(c, world, action):
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "homework",
        interaction="homework",
        duration=_CHILD_ACTIVITY_DURATION_TICKS["homework"],
    ))


def _route_jump_on_bed(c, world, action):
    target_id = action.get("target")
    if not target_id:
        return
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, target_id)
    if not prop:
        return
    tpl = world.get("definitions", {}).get("prop_templates", {}).get(prop.get("template"), {})
    if "sleepable" not in tpl.get("tags", []):
        return

    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "jump_on_bed",
        target_id=target_id,
        interaction="jump_on_bed",
        duration=_CHILD_ACTIVITY_DURATION_TICKS["jump_on_bed"],
    ))


def _route_practice_juggling(c, world, action):
    """Special Skills & Abilities (systems/abilities.py) training attempt,
    resolved through the real d100 skill-check engine
    (systems/skill_checks.py) rather than a flavor-only animation.
    Success/fail and any level-up are decided immediately (a juggling
    attempt doesn't need to wait for a multi-minute activity to "finish"
    to know how it went) -- the scaffolded activity below is just the
    visible animation span."""
    _route_exercise_activity(c, world, action, "practice_juggling")

    from systems.skill_checks import resolve_skill_check
    from systems.abilities import record_attempt, get_level_name
    result = resolve_skill_check("practice_juggling", c, world)

    from systems.incidental_speech import fire_incidental
    if not result or result.get("blocked"):
        return

    record_attempt(c, "juggling", world, result["success"], margin=result["actor_margin"])

    defs = world.get("definitions", {})
    levels = defs.get("ability_templates", {}).get("juggling", {}).get("proficiency_levels", [])
    level_key = get_level_name(c, "juggling", world)
    title = next((lvl.get("title", level_key) for lvl in levels if lvl.get("level") == level_key), level_key)

    if result["success"]:
        fire_incidental(c, "inform", f"Nailed that juggling routine! ({title})", world)
    else:
        c["last_thought"] = "Drops the balls -- juggling is harder than it looks."    # narration, not speech


def _route_sing_karaoke(c, world, action):
    """Competitive skill-check proof-of-concept (systems/skill_checks.py):
    the singer rolls once against their own "singing" proficiency, then
    every co-present listener (capped, same reasoning as the debate-spawn
    cap -- a crowded room shouldn't stampede everyone into reacting)
    independently rolls to react, scaled by how well the performance
    actually went (see resolve_skill_check's competitive path)."""
    c["activity"] = _occupy(c, world, _scaffold(c, world, "sing_karaoke", interaction="sing_karaoke", duration=600))

    from systems.skill_checks import resolve_skill_check, MAX_SKILL_CHECK_AUDIENCE
    from systems.abilities import record_attempt, get_level_name
    from systems.incidental_speech import fire_incidental

    audience = _co_present_characters(c, world)[:MAX_SKILL_CHECK_AUDIENCE]
    result = resolve_skill_check("sing_karaoke", c, world, targets=audience)
    if not result or result.get("blocked"):
        return

    record_attempt(c, "singing", world, result["success"], margin=result["actor_margin"])

    defs = world.get("definitions", {})
    levels = defs.get("ability_templates", {}).get("singing", {}).get("proficiency_levels", [])
    level_key = get_level_name(c, "singing", world)
    title = next((lvl.get("title", level_key) for lvl in levels if lvl.get("level") == level_key), level_key)

    if result["success"]:
        c["last_thought"] = f"Belts out a real karaoke performance! ({title})"       # narration, not speech
    else:
        c["last_thought"] = "Butchers the song -- rough one to sit through."          # narration, not speech

    listeners_by_id = {l["id"]: l for l in audience}
    for target_result in result["target_results"]:
        listener = listeners_by_id.get(target_result["target_id"])
        if not listener:
            continue
        if target_result["success"]:
            fire_incidental(listener, "react", f"Genuinely impressed by {c.get('name', 'that')}'s singing.", world, target_id=c["id"])
        else:
            fire_incidental(listener, "react", "Unimpressed by the karaoke performance.", world, target_id=c["id"])


# =========================================================
# HOSTILE ACTIONS — see systems/hostile_actions.py. Individual
# resolvable acts (punch/kick/shove/grab/hold/threaten), each pre-
# resolved hit/evaded/fumble in advance, plus the target's own
# dodge/block defensive stances and turn_and_run flight response.
# =========================================================

def _route_hostile_action(c, world, action):
    """
    action: {"type": "punch"|"kick"|"shove"|"grab_offensive"|"hold"|
             "threaten", "target_id": other_id}
    """
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    target = world.get("characters", {}).get(target_id)
    if not target:
        return
    if c.get("building_id") != target.get("building_id"):
        return

    try:
        from systems.hostile_actions import resolve_hostile_action
        resolve_hostile_action(c, target, action["type"], world)
    except Exception:
        pass


def _route_put_away_items(c, world, action):
    """Put away what's really lying around at home (systems/agreements.py::things_lying_around): their own things back
    on them, someone else's back with its owner. Nothing there: they're told so -- and an agreement to put things away
    is kept for today, there being nothing to put away."""
    from systems.agreements import things_lying_around, on_activity_finished
    items = things_lying_around(world, c)[:6]
    chars = world.get("characters") or {}
    from brain.cognition_scheduler import wake_character
    if not items:
        wake_character(c, world, "cant_talk", {"line": "Nothing is lying around the house -- there's nothing to put away."})
        on_activity_finished({"character_id": c["id"], "activity_type": "put_away_items"}, world)
        return
    from systems.personal_items import add_item
    placed = world.get("placed_items") or {}
    names = []
    for it in items:
        placed.pop(it["id"], None)
        owner = chars.get(it.get("owner_id") or it.get("placed_by") or it.get("left_by")) or c
        it["location"] = "pocket"
        for k in ("x", "y", "placed_by", "placed_at_tick", "on_prop", "left_by"):
            it.pop(k, None)
        add_item(owner, it)
        names.append(it.get("name") or str(it.get("template_id") or "something").replace("_", " "))
        try:
            from sim_loop import _mark_dirty
            _mark_dirty(world, char_ids={c["id"], owner["id"]}, placed_item_ids={it["id"]})
        except Exception:                                 # noqa: BLE001
            pass
    c["activity"] = _occupy(c, world, _scaffold(c, world, "tidy_up", interaction="tidy_up", duration=60 * len(items)))
    c["activity"]["reason"] = "putting away " + ", ".join(names)
    on_activity_finished({"character_id": c["id"], "activity_type": "put_away_items"}, world)


def _route_shop_online(c, world, action, search=None):
    """Look something up online, on their phone or a computer: products and services (systems/online_shopping.py).
    What they find comes back to them, with how to order (computer_order_item) or sign up (subscribe_service)."""
    phone = _require_phone(c, world)
    if not phone and not _require_phone_or_computer(c, world, dict(action, type=action.get("type") or "shop_online",
                                                                      search=search or action.get("search"))):
        return
    search = search or action.get("search") or action.get("query") or action.get("detail") or action.get("target") or ""
    from systems.online_shopping import shop
    text, _ = shop(world, c, search)
    kind = "phone_app" if phone else "computer_window_shopping"
    c["activity"] = _occupy(c, world, _scaffold(c, world, kind, interaction=kind, duration=300))
    c["activity"]["shop_results"] = text
    _mark_at_computer(c)
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "noticed_commotion", {"summary": text})


def _own_home_wall(c, world, wall_id):
    wall = next((w for w in world.get("walls") or [] if w.get("id") == wall_id), None) if wall_id else None
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    homes = set(hh.get("building_ids") or []) | {hh.get("home_id"), c.get("home_id")}
    if not wall or wall.get("building_id") not in homes:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": "That's not a wall in your own home -- you can't change it."})
        return None
    return wall


def _route_build_wall(c, world, action):
    """Build a wall where they stand, in their own home (systems/walls.py). These three routes were named but missing:
    choosing build / remove / paint wall crashed."""
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    if c.get("building_id") not in (set(hh.get("building_ids") or []) | {hh.get("home_id"), c.get("home_id")}):
        return
    from systems.walls import create_wall
    create_wall(world, int(action.get("x", c.get("x", 0))), int(action.get("y", c.get("y", 0))),
                action.get("orientation") or "horizontal", c.get("building_id"))


def _route_remove_wall(c, world, action):
    wall = _own_home_wall(c, world, action.get("wall_id") or action.get("target"))
    if not wall:
        return
    if wall.get("load_bearing"):
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": "That's a load-bearing wall -- taking it out would bring the house "
                                                       "down. It needs a builder (hire_service)."})
        return
    from systems.walls import remove_wall
    remove_wall(world, wall["id"])


def _route_paint_wall(c, world, action):
    wall = _own_home_wall(c, world, action.get("wall_id") or action.get("target"))
    if not wall:
        return
    from systems.personal_items import get_inventory
    bucket = next((i for i in get_inventory(c) if "bucket" in str(i.get("template_id") or i.get("sub_type") or "")
                   and (i.get("material_id") or (i.get("states") or {}).get("material_id"))), None)
    if not bucket:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": "You need a paint bucket to paint the wall."})
        return
    from systems.walls import paint_wall
    paint_wall(world, wall["id"], bucket.get("material_id") or bucket["states"].get("material_id"))


def _route_spy(c, world, action, kind):
    """Spy on / eavesdrop on someone (systems/spying.py): it runs while they're close, and you stay unseen."""
    from systems import spying
    ok, why = spying.start(world, c, action.get("target_id") or action.get("target"), kind)
    if not ok:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": f"You can't {'spy on' if kind == 'spy' else 'listen in on'} them "
                                                       f"right now: {why}."})


def _route_snoop_phone(c, world, action):
    """Go through someone's phone lying around (systems/unguarded.py::snoop)."""
    from systems import unguarded
    target = action.get("target_id") or action.get("target")
    item = (world.get("placed_items") or {}).get(target)
    owner = (item or {}).get("owner_id") or target
    ok, why = unguarded.snoop(world, c, owner)
    if not ok:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": f"You couldn't look through the phone: {why}."})


def _route_steal_from(c, world, action):
    """
    action: {"type": "steal_from", "target_id": other_id, "method":
             "pickpocket"|"snatch"|"demand_at_knifepoint"|
             "demand_at_gunpoint"} -- see interaction_templates
    ["steal_from"] (a real, previously-dead entry) and
    systems/crime.py::resolve_steal_from() for the actual resolution.
    A gunpoint demand needs the actor to actually be holding a real
    firearm; falls back to knifepoint otherwise.
    """
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    target = world.get("characters", {}).get(target_id)
    if not target:
        return
    if c.get("building_id") != target.get("building_id"):
        return

    method = action.get("method", "pickpocket")
    if method == "demand_at_gunpoint":
        from systems.personal_items import get_item_by_template
        if not (get_item_by_template(c, "firearm") or get_item_by_template(c, "rifle")):
            method = "demand_at_knifepoint"

    try:
        from systems.crime import resolve_steal_from
        resolve_steal_from(c, target, method, world)
    except Exception:
        pass


def _route_dodge(c, world, action):
    """Brace to evade an incoming attack — see hostile_actions.py's
    _evasion_chance(), which only grants a bonus while this stance is
    fresh (DEFENSE_STANCE_WINDOW_TICKS)."""
    c["defense_stance"] = {"type": "dodge", "tick": world.get("tick", 0)}


def _route_block(c, world, action):
    """Brace to block an incoming attack — smaller evasion bonus than
    dodge but still consumed the same way."""
    c["defense_stance"] = {"type": "block", "tick": world.get("tick", 0)}


def _route_turn_and_run(c, world, action):
    """
    action: {"type": "turn_and_run", "target_id": aggressor_id}
    Panic flight — move to a point away from the aggressor. Kept
    intentionally minimal (no code exists anywhere for panic/flee
    movement today): just relocate, flag the panic state for narrative
    flavor, nothing scripted beyond that.
    """
    if _movement_blocked(c):
        return

    aggressor_id = action.get("target_id") or action.get("target")
    aggressor = world.get("characters", {}).get(aggressor_id) if aggressor_id else None

    cx, cy = c.get("x", 0), c.get("y", 0)
    if aggressor:
        dx, dy = cx - aggressor.get("x", cx), cy - aggressor.get("y", cy)
        dist = (dx ** 2 + dy ** 2) ** 0.5 or 1
        flee_x = cx + (dx / dist) * 10
        flee_y = cy + (dy / dist) * 10
    else:
        import random
        flee_x = cx + random.uniform(-10, 10)
        flee_y = cy + random.uniform(-10, 10)

    c["_panic_fleeing"] = {"from_id": aggressor_id, "tick": world.get("tick", 0)}
    if plan_character_route(world, c, flee_x, flee_y):
        c["animation_state"] = "run"
        from systems.movement import start_moving
        start_moving(c, world)


# =========================================================
# GRAPPLE — see systems/grapple.py. wrestle/overtake: a repeatable
# hold, not a single resolved exchange like the other hostile actions.
# =========================================================

def _route_wrestle(c, world, action):
    """
    action: {"type": "wrestle", "target_id": other_id}
    The initial grab is resolved exactly like grab_offensive (one
    hit/evaded/fumble roll against catch_and_hold) — only a landed grab
    starts the persistent multi-round hold.
    """
    if c.get("grappled_by") or c.get("grappling"):
        return  # already mid-grapple

    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    target = world.get("characters", {}).get(target_id)
    if not target:
        return
    if c.get("building_id") != target.get("building_id"):
        return

    try:
        from systems.hostile_actions import resolve_hostile_action
        from systems.grapple import start_grapple
        outcome = resolve_hostile_action(c, target, "catch_and_hold", world)
        if outcome == "hit":
            start_grapple(c, target, world)
    except Exception:
        pass


def _route_release_hold(c, world, action):
    """The holder's own choice to let go — see systems/grapple.py::release_hold."""
    try:
        from systems.grapple import release_hold
        release_hold(c, world)
    except Exception:
        pass


# =========================================================
# WEAPONS — see systems/hostile_actions.py's stab/knock branch and
# systems/health.py's apply_injury().
# =========================================================

def _route_wield_item(c, world, action):
    """
    action: {"type": "wield_item", "target_id": item_id}
    Move an item already in inventory (pocket, etc.) directly to
    location="held" — the only existing path to "held" was the awkward
    drop -> add_to_stack -> take_from_stack chain (see
    _route_take_from_stack); this is the generic equip action that chain
    never provided.
    """
    from systems.personal_items import get_item_by_id
    item_id = action.get("target_id") or action.get("target") or action.get("item_id")
    if not item_id:
        return
    item = get_item_by_id(c, item_id)
    if item:
        item["location"] = "held"


# =========================================================
# CHORE PROPOSAL HANDLERS — see systems/proposals.py
# =========================================================

def _route_propose_chore(c, world, action):
    """
    Character proposes doing a household chore together.
    action: {"type": "propose_chore", "chore_id": "laundry_load", "params": {...}}
    """
    chore_id = action.get("chore_id")
    if not chore_id:
        return
    params = action.get("params", {})
    try:
        from systems.proposals import propose_chore_to_household
        propose_chore_to_household(c, world, chore_id, params)
    except Exception:
        pass


def _route_respond_chore(c, world, action):
    """
    Character responds to a pending chore proposal — accept, decline, or
    counter with different params (the AI decides which details, if any,
    it has an opinion on).
    action: {"type": "respond_chore", "proposal_id": ..., "response": "accept"|"decline"|"counter", "counter_params": {...}}
    """
    proposal_id = action.get("proposal_id")
    response    = action.get("response", "accept")
    if not proposal_id:
        return
    counter_params = action.get("counter_params")
    try:
        from systems.proposals import respond
        respond(c, world, proposal_id, response, counter_params)
    except Exception:
        pass


def _route_advance_chore_round(c, world, action):
    """
    The proposer mediates a round of counter-proposals: optionally
    revises the chore's params, then re-opens still-countering recipients
    for another round (up to the round cap).
    action: {"type": "advance_chore_round", "proposal_id": ..., "new_params": {...}}
    """
    proposal_id = action.get("proposal_id")
    if not proposal_id:
        return
    new_params = action.get("new_params")
    try:
        from systems.proposals import proposer_advance_round
        proposer_advance_round(c, world, proposal_id, new_params)
    except Exception:
        pass


def _route_propose_social(c, world, action):
    """
    Character proposes something directly to another character — a favor,
    money, forgiveness, plans — the conversation-level counterpart to
    propose_chore, with no household/building gate (see
    systems/proposals.py::propose_social_ask()).
    action: {"type": "propose_social", "target": character_id, "ask": "...", "params": {...}}
    """
    target_id = action.get("target")
    ask = action.get("ask")
    if not target_id or not ask:
        return
    recipient = world.get("characters", {}).get(target_id)
    if not recipient:
        return
    params = action.get("params", {})
    try:
        from systems.proposals import propose_social_ask
        propose_social_ask(c, recipient, world, ask, params)
    except Exception:
        pass


def _route_propose_romantic(c, world, action):
    """
    Ask someone out or confess feelings — see systems/proposals.py::
    propose_romantic(). Not offered to the LLM yet (context_builder.py
    has no propose_romantic entry in its action_types list) -- the
    Romance & Dating spec pass this round scoped to the REACTIVE half
    (someone asks you out / tells you the answer / your partner flirts
    with someone else / your partner breaks up with you), same as every
    other spec revisited this session; this route exists and is real so
    it's ready the moment something (an upgraded seek_romance mapping,
    or a future situation) actually calls it.
    action: {"type": "propose_romantic", "target": character_id, "chore_id": "ask_out"|"confess_love"}
    """
    target_id = action.get("target")
    chore_id = action.get("chore_id", "ask_out")
    if not target_id:
        return
    recipient = world.get("characters", {}).get(target_id)
    if not recipient:
        return
    try:
        from systems.proposals import propose_romantic
        propose_romantic(c, recipient, world, chore_id)
    except Exception:
        pass


def _route_propose_recurring(c, world, action):
    """
    Offer to turn a just-completed joint chore into a recurring social
    contract. Only valid if this household has a completed joint chore
    (2+ participants) waiting — see task_process.py::finish_process().
    action: {"type": "propose_recurring", "days": [...], "start_hour": ..., "end_hour": ...}
    """
    household = world.get("households", {}).get(c.get("household_id"))
    if not household:
        return
    last = household.get("_last_completed_chore")
    if not last or len(last.get("participants", [])) < 2:
        return

    chars = world.get("characters", {})
    participants = [chars[pid] for pid in last["participants"] if pid in chars]
    schedule_params = {
        "days":       action.get("days", ["monday"]),
        "start_hour": action.get("start_hour", 18),
        "end_hour":   action.get("end_hour", 19),
    }
    try:
        from systems.proposals import offer_recurring
        offer_recurring(c, participants, world, last["chore_id"], schedule_params)
        household["_last_completed_chore"] = None   # consumed
    except Exception:
        pass


def _route_propose_rule(c, world, action):
    """
    Character authors a standing policy about what they'll allow others
    to do -- see systems/social_rules.py. Not a two-party contract: the
    owner is the only party, the other side is simply expected to know
    the rule applies to them.
    action: {"type": "propose_rule", "topic": "borrow_car", "scope": "individual"|"household",
             "target": character_id (required if scope=="individual"),
             "default": "allow"|"deny", "priority": 50, "reason": "..."}
    """
    topic = action.get("topic")
    scope = action.get("scope")
    if not topic or scope not in ("individual", "household"):
        return
    try:
        from systems.social_rules import create_rule
        create_rule(
            c, topic, scope,
            target_id=action.get("target"),
            default=action.get("default", "allow"),
            priority=action.get("priority", 50),
            reason=action.get("reason", ""),
            world=world,
        )
    except Exception:
        pass


def _route_add_rule_exception(c, world, action):
    """
    Character carves an individual exception into one of their own
    existing household-scope rules -- e.g. "not Alex, not for two more
    weeks, they crashed it." No-ops if the owner has no household rule
    for this topic yet (the base rule must exist before it can be
    excepted).
    action: {"type": "add_rule_exception", "topic": "borrow_car", "target": character_id,
             "override": "allow"|"deny", "priority": 70, "reason": "...",
             "duration_ticks": optional int}
    """
    topic = action.get("topic")
    target_id = action.get("target")
    override = action.get("override")
    if not topic or not target_id or override not in ("allow", "deny"):
        return
    try:
        from systems.social_rules import add_exception
        add_exception(
            c, topic, target_id, override,
            priority=action.get("priority", 70),
            reason=action.get("reason", ""),
            duration_ticks=action.get("duration_ticks"),
            world=world,
        )
    except Exception:
        pass


def _route_propose_request(c, world, action):
    """
    Character asks someone (nearby or not) for something. Checked
    immediately against the recipient's own social_rules -- if a rule
    cleanly resolves it (allow/deny), this auto-responds on the
    recipient's behalf right away, no LLM turn needed on their side.
    If no rule matches, the proposal stays open for real negotiation,
    exactly like propose_social.
    action: {"type": "propose_request", "target": character_id, "topic": "borrow_car",
             "situation": "...", "urgency": 0-100}
    """
    target_id = action.get("target")
    topic = action.get("topic")
    situation = action.get("situation", "")
    if not target_id or not topic:
        return
    recipient = world.get("characters", {}).get(target_id)
    if not recipient:
        return
    urgency = action.get("urgency", 30)
    try:
        urgency = max(0, min(100, int(urgency)))
    except (TypeError, ValueError):
        urgency = 30

    try:
        from systems.proposals import propose_request, respond
        from systems.social_rules import resolve_request

        result = propose_request(c, recipient, world, topic, situation, urgency)
        proposal = result["proposal"]

        outcome, reason = resolve_request(recipient, c, topic, urgency, world)
        if outcome is None:
            # No standing rule matched -- fast-path auto-decline only the
            # clearly one-sided case (low urgency + genuinely worn out),
            # mirroring this file's other one-sided-only auto-resolves;
            # everything else still goes to the recipient's own LLM turn,
            # now informed by _build_proposal_context()'s favor-fatigue hint.
            from systems.favors import is_favor_worn_out
            if urgency < 40 and is_favor_worn_out(recipient, c["id"]):
                outcome, reason = "deny", "worn out from unreciprocated favors"
        if outcome in ("allow", "deny"):
            respond(recipient, world, proposal["id"], "accept" if outcome == "allow" else "decline")
            proposal["auto_resolved"] = True
            proposal["auto_resolution_reason"] = reason
    except Exception:
        pass


def _route_propose_item_loan(c, world, action):
    """
    Character asks someone to borrow one of their items for a while.
    Ownership never changes -- only possession, until returned or the
    loan's due date passes (systems/personal_items.py::
    recall_overdue_loans() then returns it automatically).
    action: {"type": "propose_item_loan", "target": character_id,
             "item_id": ..., "duration_days": 7}
    """
    target_id = action.get("target")
    item_id = action.get("item_id")
    if not target_id or not item_id:
        return
    owner = world.get("characters", {}).get(target_id)
    if not owner:
        return
    try:
        duration_days = max(1, int(action.get("duration_days", 7)))
    except (TypeError, ValueError):
        duration_days = 7

    from core.tick_schedule import TICK_RATE_SECONDS
    duration_ticks = round(duration_days * 86400 / TICK_RATE_SECONDS)

    try:
        from systems.proposals import propose_item_loan
        propose_item_loan(c, owner, world, item_id, duration_ticks)
    except Exception:
        pass


def _route_propose_item_sale(c, world, action):
    """
    Character asks whether someone will sell one of their items -- an
    open inquiry (no offer_price) invites the owner to counter with an
    asking price; offer_item_id proposes a trade instead of/alongside
    cash.
    action: {"type": "propose_item_sale", "target": character_id,
             "item_id": ..., "offer_price": optional, "offer_item_id": optional}
    """
    target_id = action.get("target")
    item_id = action.get("item_id")
    if not target_id or not item_id:
        return
    owner = world.get("characters", {}).get(target_id)
    if not owner:
        return
    try:
        from systems.proposals import propose_item_sale
        propose_item_sale(c, owner, world, item_id,
                           offer_price=action.get("offer_price"),
                           offer_item_id=action.get("offer_item_id"))
    except Exception:
        pass


# =========================================================
# SOCIAL PROJECTS -- see systems/social_projects.py
# =========================================================

def _route_propose_project(c, world, action):
    """
    action: {"type": "propose_project", "recipients": [character_id, ...],
             "project_type": str, "title": str, "description": optional str,
             "objectives": optional [{"title", "required", ...}],
             "tasks": optional [{"title", "required", "completion_action_type", ...}],
             "planned_start_tick": optional int}
    """
    recipient_ids = action.get("recipients") or []
    title = action.get("title")
    project_type = action.get("project_type")
    if not title or not project_type:
        return
    chars = world.get("characters", {})
    recipients = [chars[rid] for rid in recipient_ids if rid in chars and rid != c["id"]]

    from systems.social_projects import propose_project
    propose_project(
        c, world, recipients, project_type, title,
        description=action.get("description", ""),
        proposed_objectives=action.get("objectives"),
        proposed_tasks=action.get("tasks"),
        planned_start_tick=action.get("planned_start_tick"),
        source_type="conversation",
    )


def _route_respond_project(c, world, action):
    """action: {"type": "respond_project", "proposal_id": str,
    "response": "accepted"|"declined"}"""
    proposal_id = action.get("proposal_id")
    response = action.get("response")
    if not proposal_id or not response:
        return
    from systems.social_projects import respond_to_project
    respond_to_project(c, world, proposal_id, response)


def _route_assign_project_task(c, world, action):
    """action: {"type": "assign_project_task", "task_id": str,
    "target": character_id, "commitment_required": optional bool}"""
    task_id = action.get("task_id")
    assignee_id = action.get("target")
    if not task_id or not assignee_id:
        return
    from systems.social_projects import assign_task
    assign_task(world, task_id, assignee_id,
                commitment_required=action.get("commitment_required"))


def _route_complete_project_task(c, world, action):
    """action: {"type": "complete_project_task", "task_id": str}. The
    weaker, self-reported completion path -- see systems/
    social_projects.py's module docstring on why this exists alongside
    the real, action-linked one, and only completes a task this
    character is actually assigned to (no marking someone else's task
    done from the outside)."""
    task_id = action.get("task_id")
    if not task_id:
        return
    task = world.get("project_tasks", {}).get(task_id)
    if not task or c["id"] not in task.get("assigned_character_ids", []):
        return
    from systems.social_projects import complete_task
    complete_task(world, task_id)


def _route_withdraw_from_project(c, world, action):
    """action: {"type": "withdraw_from_project", "project_id": str}"""
    project_id = action.get("project_id")
    if not project_id:
        return
    from systems.social_projects import withdraw_from_project
    withdraw_from_project(world, c["id"], project_id)


def _route_post_social_media(c, world, action):
    """
    action: {"type": "post_social_media", "text": "...",
             "media_description": optional str, "tags": optional [str]}
    media_description becomes a photo post's description (see
    systems/social_media.py's module docstring for why this is
    descriptive metadata, not an actual rendered image).
    """
    text = action.get("text")
    if not text:
        return
    media = None
    if action.get("media_description"):
        media = {"kind": "photo", "description": action["media_description"], "subjects": [c["id"]]}
    try:
        from systems.social_media import create_post
        create_post(c, world, text, media=media, tags=action.get("tags"),
                    intent=action.get("intent") if isinstance(action.get("intent"), dict) else None)
    except Exception:
        pass


def _route_like_social_post(c, world, action):
    post_id = action.get("post_id")
    if not post_id:
        return
    try:
        from systems.social_media import like_post
        like_post(c, world, post_id)
    except Exception:
        pass


def _route_unlike_social_post(c, world, action):
    post_id = action.get("post_id")
    if not post_id:
        return
    try:
        from systems.social_media import unlike_post
        unlike_post(c, world, post_id)
    except Exception:
        pass


def _route_comment_on_social_post(c, world, action):
    post_id = action.get("post_id")
    text = action.get("text")
    if not post_id or not text:
        return
    try:
        from systems.social_media import comment_on_post
        comment_on_post(c, world, post_id, text)
    except Exception:
        pass


# =========================================================
# CHILDCARE HANDLERS
# =========================================================

def _route_breastfeed(c, world, action):
    """Mother nurses the baby. Baby must be at the same location."""
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    characters = world.get("characters", {})
    baby = characters.get(target_id)
    if not baby:
        return
    # Validate: baby must be at same location
    if baby.get("current_location") != c.get("current_location"):
        return
    # Validate: mother must not be weaned
    bf = baby.get("breastfeeding_state", {})
    if bf.get("weaned"):
        return

    c["activity"] = _occupy(c, world, _scaffold(c, world, "breastfeed",
                               target_id=target_id,
                               interaction="breastfeed",
                               duration=30))

    # Immediately apply feed (interaction resolves at completion in activities.py,
    # but we also apply on initiation so needs don't stay critical)
    try:
        from systems.baby import do_breastfeed
        do_breastfeed(baby, c, world)
    except Exception:
        pass


def _route_bottle_feed(c, world, action):
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    baby = world.get("characters", {}).get(target_id)
    if not baby or baby.get("current_location") != c.get("current_location"):
        return

    c["activity"] = _occupy(c, world, _scaffold(c, world, "bottle_feed",
                               target_id=target_id,
                               interaction="bottle_feed",
                               duration=25))
    # Apply feed (needs brought up to date first: systems/baby.py)
    from systems.baby import sync_baby_needs
    sync_baby_needs(baby, world)
    needs = baby.setdefault("baby_needs", {})
    needs["hunger"]  = min(1.0, needs.get("hunger",  0) + 0.65)
    needs["comfort"] = min(1.0, needs.get("comfort", 0) + 0.15)
    # Clear cry if needs are met
    if min(needs.values()) >= 0.30:
        baby["is_crying"] = False
    sync_baby_needs(baby, world)       # the next cry timer from the fed state


def _route_hold_baby(c, world, action):
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    baby = world.get("characters", {}).get(target_id)
    if not baby or baby.get("current_location") != c.get("current_location"):
        return

    c["activity"] = _occupy(c, world, _scaffold(c, world, "hold_baby",
                               target_id=target_id,
                               interaction="hold_baby",
                               duration=20))
    needs = baby.setdefault("baby_needs", {})
    needs["comfort"] = min(1.0, needs.get("comfort", 0) + 0.55)
    if needs.get("comfort", 0) >= 0.30:
        baby["is_crying"] = False


def _route_put_baby_in_carriage(c, world, action):
    """Place baby in carriage and set pushed_prop_id on the parent."""
    target_id  = action.get("target_id") or action.get("target")
    prop_id    = action.get("prop_id")
    if not target_id or not prop_id:
        return
    from systems.props import get_prop_by_id
    from systems.templates import get_prop_template

    baby = world.get("characters", {}).get(target_id)
    prop = get_prop_by_id(world, prop_id)
    if not baby or not prop:
        return

    tpl = get_prop_template(world, prop) or {}
    if not tpl.get("pushable"):
        return

    # Seat baby in carriage
    baby["in_carriage"]        = prop_id
    baby["current_location"]   = c.get("current_location")  # follows parent
    # Parent starts pushing
    c["pushed_prop_id"] = prop_id
    c["activity"] = _occupy(c, world, _scaffold(c, world, "put_baby_in_carriage",
                               target_id=target_id,
                               interaction="put_baby_in_carriage",
                               duration=5))


# =========================================================
# CHILD CARE — see systems/child_care.py. Parent-initiated response to a
# child's need notification (tick_child_needs). Locality uses building_id,
# the one live-maintained spatial field this session's other locality gates
# all use (not current_location, which baby.py's routes above use but
# nothing else in the live schema populates).
# =========================================================

def _clear_parent_intention(parent, intent_type):
    parent["active_intentions"] = [
        i for i in parent.get("active_intentions", [])
        if i.get("type") != intent_type
    ]


def _route_feed_child(c, world, action):
    """Parent feeds a hungry child who can't cook for themselves."""
    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    child = world.get("characters", {}).get(target_id)
    if not child or child.get("building_id") != c.get("building_id"):
        return
    if not child.get("_awaiting_caregiver"):
        return

    body = child.setdefault("body", {})
    body["hunger"] = max(0.0, body.get("hunger", 0) - 60)
    child.pop("_awaiting_caregiver", None)
    from systems.child_care import _drop_for_parents
    _drop_for_parents(world, child, f"feed_child_{child['id']}", how=f"{c.get('first_name') or c.get('name', 'someone')} fed them")


def _route_remind_child(c, world, action):
    """Parent reminds a child to handle a need the child can manage
    themselves (toilet/sleep) once prompted."""
    from brain.intentions import add_intention

    target_id = action.get("target_id") or action.get("target")
    if not target_id:
        return
    child = world.get("characters", {}).get(target_id)
    if not child or child.get("building_id") != c.get("building_id"):
        return
    awaiting = child.get("_awaiting_reminder")
    if not awaiting:
        return

    need = awaiting.get("need")
    if need == "clean_room":
        add_intention(child, {
            "type":     "clean_zone",
            "category": "chores",
            "priority": 70,   # higher than a self-driven clean_zone (45) -- a parent just asked directly
            "reason":   "your parent just reminded you to clean your room",
            "zone_key": awaiting.get("zone_key"),
        })
    else:
        prompt_type = "go_to_sleep" if need == "fatigue" else "go_to_toilet"
        add_intention(child, {
            "type":     prompt_type,
            "category": "survival",
            "priority": 90,
            "reason":   f"your parent just reminded you about {need}",
        })
    child.pop("_awaiting_reminder", None)
    # when they were reminded, so the same need isn't raised again the moment the reminder is given (systems/child_care.py)
    child.setdefault("_reminded", {})[need] = world.get("tick", 0)
    _clear_parent_intention(c, f"remind_child_{child['id']}")


def _route_check_on_kids(c, world, action):
    """Parent's scheduled bedtime check (see systems/child_care.py::
    _ensure_bedtime_check_contract, which is what actually puts this on
    the parent's own weekly schedule -- see context_builder.py's
    active_schedule_block gate for how this gets offered). Directly
    addresses the reported bug of young kids being up in the middle of
    the night while the parent sleeps: if the target child isn't
    actually asleep yet, this nudges them toward bed (real add_intention,
    the same "self_with_reminder" shape child_care.py's own
    remind_child already uses for other self-manageable needs) rather
    than just being a flavor action with no real effect."""
    target_id = action.get("target_id") or action.get("target")
    child = world.get("characters", {}).get(target_id) if target_id else None
    if not child or child.get("building_id") != c.get("building_id"):
        # No usable target from the LLM -- fall back to the youngest real
        # dependent still in the same building (dependents is already
        # youngest-first, see child_care.py::_sync_dependents).
        chars = world.get("characters", {})
        child = next(
            (chars[cid] for cid in c.get("dependents", [])
             if cid in chars and chars[cid].get("building_id") == c.get("building_id")),
            None,
        )
    if not child:
        return

    c["activity"] = _occupy(c, world, _scaffold(c, world, "check_on_kids", target_id=child["id"],
                               interaction="check_on_kids"))

    is_asleep = (child.get("activity") or {}).get("type") == "sleep"
    if not is_asleep and child.get("body", {}).get("fatigue", 0) >= 50:
        from brain.intentions import add_intention
        add_intention(child, {
            "type":     "go_to_sleep",
            "category": "survival",
            "priority": 80,
            "reason":   f"{c.get('name', 'your parent')} just checked on you and told you to settle down",
        })

    from systems.expectations import satisfy_expectation
    satisfy_expectation(c, "child_bedtime_check", world)


# =========================================================
# PHONE HANDLERS
# =========================================================

def _require_phone(c, world=None):
    """Return phone item if usable, else None. Lying somewhere in the house: they go and get it first."""
    from systems.personal_items import get_phone, phone_is_usable
    phone = get_phone(c)
    if not phone and world is not None:
        from systems.phone import pick_up_phone
        if pick_up_phone(c, world):
            phone = get_phone(c)
    if not phone or not phone_is_usable(c):
        return None
    return phone


# done on the phone when they have one on them; everything else at the home computer when they're home
PHONE_FIRST = {"computer_social_media", "computer_news", "computer_check_email", "computer_send_email",
               "computer_respond_email", "computer_dating", "browse_darknet_market", "order_darknet_listing",
               "phone_send_text", "shop_online"}


def _require_phone_or_computer(c, world, action=None):
    """Gate for "online action" routes (computer_* below). True: go ahead now -- on the phone, a laptop on them, or
    sitting at the home computer. False: can't, or they're walking to the home computer first and the action runs once
    they sit down there (act["then_action"], systems/activities.py::execute_activity).

    Live (2026-12-15): the family desktop never counted as a computer, and when one did, the game or video ran wherever
    they stood. A kid with no phone never got a computer game at all."""
    action = action or {}
    kind = action.get("type") or ""
    from systems.personal_items import get_inventory, home_computer, has_computer
    if action.get("_at_computer"):
        if action.get("_computer_prop_id"):
            c["_computer_prop_id"] = action["_computer_prop_id"]
        return True
    if any(i.get("object_type") == "computer" for i in get_inventory(c)):
        return True
    pc = home_computer(c, world)
    at_home = bool(pc) and c.get("building_id") == pc.get("building_id") and not c.get("off_grid")
    phone = _require_phone(c, world)
    if phone and (kind in PHONE_FIRST or not at_home):
        return True
    if not at_home:
        return has_computer(c, world) and not pc        # a laptop left at home (the old rule); a desktop needs them home
    free = home_computer(c, world, free_for=c["id"])
    if not free:
        if phone:
            return True
        user = ((world.get("characters") or {}).get(pc.get("occupied_by")) or {}).get("name") or "Someone"
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": (
            f"{user.split(' ')[0]} is on the computer right now. Wait for your turn, ask them, or do something else.")})
        return False
    from systems.props import prop_distance
    if prop_distance(c, free) <= INTERACT_WALK_RADIUS and (c.get("posture") == "sitting_seat" or not _seat_near(
            world, free, "computer_use")):
        free["occupied_by"] = c["id"]
        c["_computer_prop_id"] = free["id"]
        return True
    _route_interact(c, world, {"target": free["id"], "interaction": "computer_use"}, world.get("definitions") or {})
    act = c.get("activity") or {}
    if act.get("target_id") == free["id"] and act.get("phase") == "walking":
        act["then_action"] = dict(action, _at_computer=True, _computer_prop_id=free["id"])
        act["computer_prop_id"] = free["id"]
        return False
    # sat straight down (already beside it): go ahead from here
    free["occupied_by"] = c["id"]
    c["_computer_prop_id"] = free["id"]
    return True


def _mark_at_computer(c):
    """The computer activity just started holds the desk computer they're sitting at (so it isn't freed as stale)."""
    pid = c.pop("_computer_prop_id", None)
    if pid and c.get("activity"):
        c["activity"]["computer_prop_id"] = pid


# Ear-hold (calls) vs screen-tap (text/check/read) -- two distinct loops
# per the animation-loops round. Substituted to the seated variant when
# already sitting (posture.py's "sitting_seat"); phones, unlike computer
# use below, aren't inherently a desk activity so this only applies when
# actually seated, not unconditionally.
_SIT_ANIMATION_MAP = {
    "phone": "sit_phone", "phone_gesture": "sit_phone",
    "phone_screen": "sit_phone_screen",
}


def _set_phone_animation(c, interaction):
    """_scaffold() starts phone/computer activities at phase "using"
    directly, skipping the walking->using transition that's the only
    place get_phase_animation() would otherwise get called -- same fix
    _route_interact already applies for regular prop interactions."""
    anim = get_phase_animation(interaction, "using")
    if c.get("posture") == "sitting_seat":
        anim = _SIT_ANIMATION_MAP.get(anim, anim)
    c["animation_state"] = anim


def _set_computer_animation(c, world):
    _mark_at_computer(c)
    if (c.get("activity") or {}).get("computer_prop_id"):
        c["animation_state"] = "sit_work"
        return
    _set_computer_animation_device(c, world)


def _set_computer_animation_device(c, world):
    """The computer_* routes below are gated by _require_phone_or_computer,
    which accepts a phone as a substitute when no computer prop exists --
    but they used to unconditionally play "sit_work" (a seated-at-a-desk
    pose) even when the character has no computer and is actually just
    holding a phone. Falls back to the same phone_screen/sit_phone_screen
    animation phone_send_text/phone_check/phone_read_text already use in
    that case."""
    from systems.personal_items import has_computer
    if has_computer(c, world):
        c["animation_state"] = "sit_work"
        return
    anim = "phone_screen"
    if c.get("posture") == "sitting_seat":
        anim = _SIT_ANIMATION_MAP.get(anim, anim)
    c["animation_state"] = anim


_PURPOSEFUL_CALL_GOALS = {"favor", "impress", "share_story"}
SMALL_TALK_TURNS_RANGE = (2, 4)


def _route_lock_door(c, world, action, lock):
    """Lock/unlock every door of the character's own home at once -- matches
    systems/personal_items.py::lock_home()/unlock_home()'s own whole-home
    semantics (a real household usually has one working set of keys, not a
    separate lock state per door someone has to remember). Instant, same as
    toggle_light -- no need to walk to a specific door for this."""
    # At home or on the doorstep, with a key unless inside (systems/house_locks.py) -- it used to find no door at all
    from systems.house_locks import lock_action
    from brain.memory import store_memory
    ok, line = lock_action(c, world, lock)
    if ok:
        store_memory(c, "You locked the door." if lock else "You unlocked the door.",
                    importance=0.15, tags=["flavor"], tick=world.get("tick", 0), source="internal")
    else:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": line})


_TV_TAGS = {"entertainment", "tv"}
_TV_LOS_SEARCH_RADIUS = 15  # tiles -- generous enough for a real room (confirmed live: a genuinely-in-view seat 13 tiles off), still bounded so it never reaches into a different room/building


def _find_tv(world, c, target_id):
    """The TV to watch: one in their own household first (the user, 2026-12-21), then a real TV (tagged "tv")
    before anything merely "entertainment" (a TV stand), then one in the building they're in, then the nearest.
    Before, the nearest anything-entertainment won, whichever house it was in -- and the stand, not a TV."""
    from systems.props import get_prop_by_id
    if target_id:
        return get_prop_by_id(world, target_id)
    from systems.props import get_prop_tags, owner_household_id, prop_distance
    hid = c.get("household_id")
    best, best_key = None, None
    for p in world.get("props", []):
        tags = set(get_prop_tags(world, p))
        if not (tags & _TV_TAGS):
            continue
        d = prop_distance(c, p)
        same = bool(c.get("building_id")) and p.get("building_id") == c.get("building_id")
        if not same and d > _TV_LOS_SEARCH_RADIUS:
            continue
        own = bool(hid) and owner_household_id(world, p) == hid
        key = (0 if own else 1, 0 if same else 1, 0 if "tv" in tags else 1, d)
        if best_key is None or key < best_key:
            best, best_key = p, key
    return best


def _seat_with_view_of(world, tv, require_los=True):
    """A free seat near the TV -- with real line-of-sight by default (brain/perception.py::line_of_sight, tile-by-tile,
    blocked by blocks_los props and closed doors), not just "close enough". With require_los=False, the nearest free
    seat in the TV's building is returned even if something is in the way: the user, 2026-12-21, wants the sim to go
    to the TV and *try* to find a seat rather than have the activity refuse to start, so a seat without a perfect view
    still counts as a fallback.

    Any free spot to sit (a sofa, an armchair, a chair) or, for a TV in a bedroom, a bed -- in the TV's building.
    Before, only movable chairs counted (systems/seating_planner.py's carry-a-chair list): never the sofa or the
    armchair in front of the TV. Returns (seat, interaction) or (None, None)."""
    from brain.perception import line_of_sight
    from systems.props import prop_distance
    found = []
    for p in world.get("props", []):
        if p is tv or p.get("carried_by") or p.get("building_id") != tv.get("building_id"):
            continue
        for want in ("sit", "sleep"):
            a = next((a for a in p.get("anchors") or [] if a.get("interaction") == want and not a.get("occupied_by")), None)
            if a:
                d = prop_distance(tv, p)
                if d <= _TV_LOS_SEARCH_RADIUS:
                    found.append((0 if want == "sit" else 1, d, p, want))
                break
    for _, _, seat, want in sorted(found, key=lambda t: (t[1], t[0])):
        if not require_los or line_of_sight(seat, tv, world):
            return seat, want
    return None, None


def _route_watch_tv(c, world, action, movie=False):
    """Go to a TV in the household and watch something. The user, 2026-12-21: a sim picks the activity BEFORE knowing
    whether it can be carried out this second -- the only selection-time requirement is that a TV exists in their
    household. Here, at routing time, they walk to it and try to find a seat: nearest free seat with a real view first,
    then any free seat near the TV, then (all seats taken) sit on the floor and watch whatever's on. systems/fandom.py
    joins an in-progress program on that TV, so somebody already watching is watched along with.

    No real "watch_tv" anchor exists on any prop template today (tv_stand's own only anchor is browse_shelf) -- this
    targets the TV/entertainment prop directly, the same way eat/sleep are their own dedicated action types."""
    tv = _find_tv(world, c, action.get("target"))
    if not tv:
        return

    seat, seat_how = _seat_with_view_of(world, tv)
    on_floor = False
    if not seat:
        seat, seat_how = _seat_with_view_of(world, tv, require_los=False)
    if not seat:
        on_floor = True   # all seats taken -- they still watch, sitting on the floor by the TV

    activity_type = "watch_movie" if movie else "watch_tv"
    from systems.props import prop_distance
    chosen = None
    if movie:
        from systems.fandom import pick_movie
        chosen = pick_movie(c, world, action.get("what") or action.get("detail") or action.get("about"))
        runtime = chosen.get("runtime")
        duration = (int(runtime) * 60) if runtime else random.randint(90, 120) * 60   # 1.5-2 h if runtime unknown
    else:
        duration = _INTERACTION_DURATIONS.get("watch_tv", 2700)   # 45 min, matches the automatic hobby system's own value

    # Reserve the seat now (same convention _route_interact already uses for its own target prop -- claimed at decision
    # time, released by interrupt_activity()/occupancy.release_anchor() if abandoned), not only once they arrive.
    if seat:
        from systems.occupancy import find_free_anchor, reserve_anchor
        seat_anchor = find_free_anchor(seat, "sit")
        if seat_anchor:
            reserve_anchor(c, seat, seat_anchor)
        c["seat_prop_id"] = seat["id"]

    destination = seat or tv
    if prop_distance(c, destination) > INTERACT_WALK_RADIUS:
        if c.get("posture") not in (None, "standing"):
            from systems.posture import set_posture
            set_posture(c, world, "standing")
        from systems.navigation import plan_character_route
        wx, wy = _walk_target_for(destination, seat_how or "watch_tv", world, c)
        if plan_character_route(world, c, wx, wy):
            c["animation_state"] = "walk"
            from systems.movement import start_moving
            start_moving(c, world)
        act = {
            "type": activity_type, "phase": "walking",
            "phase_started_tick": world.get("tick", 0),
            "duration": duration, "target_id": tv["id"], "interaction": "watch_tv", "state": {},
        }
        if chosen:
            act["movie"] = dict(chosen)
        c["activity"] = _occupy(c, world, act)
        _what_is_on(c, world, action)
        return

    from systems.posture import set_posture
    set_posture(c, world, "sitting_floor" if on_floor else "sitting_seat")
    act = _scaffold(c, world, activity_type, target_id=tv["id"], interaction="watch_tv", duration=duration)
    if chosen:
        act["movie"] = dict(chosen)
    c["activity"] = _occupy(c, world, act)
    _what_is_on(c, world, action)


def _what_is_on(c, world, action):
    """The show (or game) they asked for, or one of theirs (systems/fandom.py)."""
    act = c.get("activity")
    if not act or action.get("_for_game"):
        return
    req = action.get("what") or action.get("detail") or action.get("about") or action.get("program")
    key = "music_request" if act.get("type") == "listen_to_music" else "program_request"
    if req:
        act[key] = str(req)[:120]
    try:
        from systems.fandom import begin
        begin(c, world, act)
    except Exception as exc:                               # noqa: BLE001
        print(f"[fandom] {c.get('id')}: {exc!r}")


def _route_wake(c, world, action):
    """Wake someone up -- only if it can't wait (systems/waking.py). Out of reach: walk over first, then wake them."""
    target_id = action.get("target_id") or action.get("target")
    target = world.get("characters", {}).get(target_id) if target_id else None
    if not target:
        return
    why = action.get("reason") or action.get("about") or action.get("utterance") or ""
    from systems.waking import urgent, refuse, wake
    ok, _ = urgent(world, c, target, why)
    if not ok:
        refuse(world, c, target, why)
        return
    near = c.get("room_id") and c.get("room_id") == target.get("room_id")
    if not near:
        _route_move(c, world, {"type": "move", "target": target_id})
        c["_wake_on_arrival"] = {"id": target_id, "why": why, "tick": world.get("tick", 0)}
        return
    if wake(world, c, target, why):
        from systems.incidental_speech import fire_incidental
        name = target.get("first_name") or (target.get("name") or "").split(" ")[0]
        fire_incidental(c, "statement", f"{name}, wake up -- {why}" if why else f"{name}! Wake up!", world,
                        target_id=target_id)


def _route_door_signal(c, world, action, method):
    """Ring the doorbell or knock -- see systems/doorbell.py for who
    actually notices (sleep/shower/music reduce the odds, don't zero
    them out) and what happens next (whoever notices gets woken, and if
    it wasn't the specific person the visitor came for, whoever DID
    notice gets a real intention to go tell them)."""
    target_id = action.get("target_id") or action.get("target")
    target = world.get("characters", {}).get(target_id) if target_id else None
    household = None
    if target and target.get("household_id"):
        household = world.get("households", {}).get(target["household_id"])
    c["activity"] = _occupy(c, world, _scaffold(c, world, method, target_id=target_id, interaction=method))
    if not household:
        return

    from systems.doorbell import resolve_door_signal
    resolve_door_signal(c, world, household, target_id=target_id, method=method)
    # ...and they wait for someone to come -- at most 10 minutes (systems/waiting.py).
    from systems.waiting import start_door_wait
    start_door_wait(c, world, household, target_id=target_id)


def _have_number(c, world, target_id):
    """A call or text needs their number (systems/phone_numbers.py). False (and they're told) when they don't have it."""
    if not target_id or target_id not in (world.get("characters") or {}):
        return True
    from systems.phone_numbers import knows, no_number_line
    if knows(c, target_id, world):
        return True
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "cant_talk", {"line": no_number_line(c, world, target_id)})
    return False


def _route_ask_for_number(c, world, action):
    """ask_for_number: target = who you ask (in person, or on a call/text you're in); detail = whose number -- empty
    for their own, a name, or "someone who sells"."""
    target_id = action.get("target_id") or action.get("target")
    asked = (world.get("characters") or {}).get(target_id)
    from brain.cognition_scheduler import wake_character
    if not asked:
        wake_character(c, world, "cant_talk", {"line": "Ask who? Pick the person to ask."})
        return
    from systems.phone_numbers import ask
    res = ask(world, c, asked, action.get("detail") or action.get("about") or action.get("what"))
    if not res.get("ok"):
        wake_character(c, world, "cant_talk", {"line": res["line"]})
    c["activity"] = _occupy(c, world, _scaffold(c, world, "ask_for_number", target_id=target_id,
                                                interaction="talk", duration=20))


def _route_phone_call(c, world, action):
    phone = _require_phone(c, world)
    if not phone:
        return
    target_id = action.get("target_id") or action.get("target")
    other = (world.get("characters") or {}).get(target_id) if target_id else None
    from systems.child_adult_contact import reject as _reject_child_contact
    blocked = _reject_child_contact(c, other, world, "call")
    if blocked:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": blocked})
        return
    if not _have_number(c, world, target_id):
        return
    from systems import talk_scripts as _talk_live
    live = _talk_live.active_between(world, c["id"], target_id, _talk_live.LIVE_MEDIUMS) if target_id else None
    if live:
        # already talking to them (on a call, or face to face): no second call. Before, the call "happened" on their
        # phone and nothing reached the other person (live 2026-12-15: Anthony, six calls to Rebecca)
        from brain.cognition_scheduler import wake_character
        who = ((world.get("characters") or {}).get(target_id) or {}).get("first_name") or "them"
        wake_character(c, world, "cant_talk", {"line": f"You're already talking with {who} "
                                                       f"({'on the phone' if live.get('medium') == 'call' else 'face to face'})."})
        return
    phone["location"] = "held"
    c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_call",
                               target_id=target_id, interaction="phone_call"))
    _set_phone_animation(c, "phone_call")

    # Per the user's explicit ask: a phone call has a real intention
    # (routine catch-up vs. a genuine agenda) decided the SAME way as
    # any other in-character choice -- reuses conversation_goals.py's
    # already-live per-participant goal system rather than inventing a
    # second one. A purposeful call gets a real small-talk requirement
    # before "the point" counts against goal-trending (see
    # conversation_goals.py::check_goal_trending()).
    if target_id:
        listener = world.get("characters", {}).get(target_id)
        if listener:
            from brain.conversations import get_or_create_conversation, find_conversation
            from systems.conversation_goals import assign_conversation_goal
            from systems import talk_scripts as _talk0
            import random as _random
            # An old call between them still marked active (never hung up) would swallow this one: it had lines, so the
            # new call never rang and nothing was written (live 2026-12-15: Anthony "on a call with Rebecca", nothing
            # on her side). A new call is a new call.
            old = find_conversation(world, [c["id"], target_id], "call")
            if old and old.get("history") and not _talk0.active_between(world, c["id"], target_id, ("call",)):
                _end_stale_call(world, old)
            conv = get_or_create_conversation(world, [c["id"], target_id], medium="call")
            # Both directions, matching this codebase's own established
            # convention at every other assign_conversation_goal() call
            # site (action_router.py's apply_speech()/heard_speech
            # paths) -- both participants' goals populated up front
            # rather than only the caller's.
            goal = assign_conversation_goal(c, world, conv, target_id)
            assign_conversation_goal(listener, world, conv, c["id"])
            if goal and goal["type"] in _PURPOSEFUL_CALL_GOALS:
                conv["small_talk_turns_required"] = _random.randint(*SMALL_TALK_TURNS_RANGE)
            _prime_call_topic_pool(conv, c, listener, world)
            # A call with nothing said yet (systems/talk_scripts.py): does it get picked up -- then it's written whole
            from systems import talk_scripts as _talk
            if _talk.enabled(world) and not conv.get("history") and not _talk.active_between(world, c["id"], target_id, ("call",)):
                _talk.initiate(world, c, listener, "call")


def _end_stale_call(world, conv):
    conv["active"] = False
    conv.setdefault("end_reason", "hung up")
    try:
        from brain.conversations import _archive_conversation
        _archive_conversation(world, conv)
    except Exception as exc:                             # noqa: BLE001
        print(f"[action_router] stale call: {exc!r}")


def _prime_call_topic_pool(conv, caller, listener, world):
    """Being called while at work makes the callee's own recent work
    shift the default topic (unless the caller's own real goal already
    points elsewhere) -- narrated as real context, not a hardcoded
    override. See systems/offgrid.py::_resolve_work_shift() for where
    these memories come from."""
    if not (listener.get("off_grid") and listener.get("off_grid_reason") == "work"):
        return
    recent_beats = [
        m for m in listener.get("memories", [])
        if m.get("kind") == "work_beat"
    ][-3:]
    if recent_beats:
        conv["topic_pool"] = [m["text"] for m in recent_beats]


def _route_phone_answer(c, world, action):
    phone = _require_phone(c, world)
    if not phone:
        return
    phone["location"] = "held"
    c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_answer", interaction="phone_answer"))
    _set_phone_animation(c, "phone_answer")


def _route_order_taxi(c, world, action):
    """Order a taxi, walk to the pickup spot, and wait for it -- see
    activities.py's "order_taxi" phase block (ordering ->
    walking_to_pickup -> waiting_for_taxi), which does the actual
    order_taxi_by_phone_call/_app call once the activity starts ticking."""
    act = _scaffold(c, world, "order_taxi", interaction="order_taxi")
    act["phase"] = "ordering"
    act["params"] = {
        "method":      action.get("method", "phone_app"),
        "destination": action.get("destination"),
    }
    c["activity"] = _occupy(c, world, act)


def _route_order_taxi_by_phone_call(c, world, action):
    """Call the taxi company -- see systems/rideshare.py::request_pickup.
    Orders one to c's current position; action may optionally give a
    "destination" {"x","y"}."""
    phone = _require_phone(c, world)
    if not phone:
        return
    phone["location"] = "held"
    from systems.rideshare import request_pickup
    request_pickup(c, world, {"x": c.get("x"), "y": c.get("y")},
                    method="taxi", destination=action.get("destination"))
    _set_phone_animation(c, "phone_call")


def _route_order_taxi_by_phone_app(c, world, action):
    """Order via a rideshare/taxi app on the smartphone -- same
    dispatch as the phone-call route, gated on the phone actually
    offering this app (see personal_items.py::can_do_phone_action)."""
    from systems.personal_items import can_do_phone_action
    if not can_do_phone_action(c, "order_taxi_by_phone_app", world=world):
        return
    phone = _require_phone(c, world)
    if phone:
        phone["location"] = "held"
    from systems.rideshare import request_pickup
    request_pickup(c, world, {"x": c.get("x"), "y": c.get("y")},
                    method="taxi", destination=action.get("destination"))
    _set_phone_animation(c, "phone_app")


def _route_phone_send_text(c, world, action):
    """Threads into the real conversation system (brain/conversations.py)
    via apply_speech, medium="text" -- was previously calling
    systems/social.py::send_message() directly, a separate flat log that
    never touched conversations.py at all (no tone/turn-taking/
    reflections, and the recipient never saw it in
    build_active_conversations()). Works via a phone or a household
    computer (_require_phone_or_computer) -- "send texts via computer
    too, to represent other applications."""
    phone = _require_phone(c, world)
    if phone:
        phone["location"] = "held"
    elif not _require_phone_or_computer(c, world, action):
        return
    target_id = action.get("target_id") or action.get("target")
    other = (world.get("characters") or {}).get(target_id) if target_id else None
    from systems.child_adult_contact import reject as _reject_child_contact
    blocked = _reject_child_contact(c, other, world, "text")
    if blocked:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": blocked})
        return
    message   = action.get("message", "")
    if not _have_number(c, world, target_id):
        return
    try:                                                  # texting while someone in the room talks to them: noticed
        from systems.voice_channels import rude_to_text_now
        rude_to_text_now(world, c, "texting")
    except Exception as exc:                              # noqa: BLE001
        print(f"[action_router] texting mid-talk: {exc!r}")
    other = (world.get("characters") or {}).get(target_id) if target_id else None
    if other is not None and message:
        # texts with words count as tries too (systems/contact_attempts.py): a few unanswered and they leave it a while
        from systems import contact_attempts as _tries
        if not _tries.allowed(world, c, other):
            return
        _tries.note(world, c, other, "text")
    if target_id and message:
        speech = {
            "target":       target_id,
            "utterance":    message,
            "speech_act":   action.get("speech_act", "smalltalk"),
            "topic":        action.get("topic", "general"),
            "medium":       "text",
        }
        apply_speech(c, world, speech)
    elif target_id and target_id in (world.get("characters") or {}):
        # "text Pamela" with no words (live, 2026-12-15: the one text in 420 decisions, and nothing was sent): the
        # scripted conversation writes the texts (systems/talk_scripts.py), as for a call
        from systems import talk_scripts as _talk
        if _talk.enabled(world) and not _talk.active_between(world, c["id"], target_id):
            _talk.initiate(world, c, world["characters"][target_id], "text")
        else:                                             # not written out: it still went (both message stores)
            from systems.inbox import record
            record(world, c, "text", "out", target_id)
            record(world, world["characters"][target_id], "text", "in", c["id"])
    c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_send_text", interaction="phone_send_text"))
    _set_phone_animation(c, "phone_send_text")


def _route_phone_check(c, world, action):
    try:                                                  # on the phone mid-conversation: noticed
        from systems.voice_channels import rude_to_text_now
        rude_to_text_now(world, c, "checking their phone")
    except Exception:                                     # noqa: BLE001
        pass
    phone = _require_phone(c, world)
    if not phone:
        return
    phone["location"] = "held"
    c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_check", interaction="phone_check"))
    # Expose missed calls/messages count in activity data -- reads the
    # real shared inbox (systems/inbox.py); world["messages"] and
    # c["social"]["missed_calls"] were both permanently empty (nothing
    # ever wrote to either), so this always read 0 before.
    from systems.inbox import get_character_inbox, unread_count
    inbox = get_character_inbox(c)
    missed = unread_count(inbox, "voicemail")
    unread = unread_count(inbox)
    c["activity"]["phone_check_result"] = {"missed_calls": missed, "unread_messages": unread}
    _set_phone_animation(c, "phone_check")
    _maybe_notice_snooping(c, phone, world)


def _maybe_notice_snooping(c, phone, world):
    """~25% chance, once per snoop, that checking a phone someone else
    used while it was left out (systems/worries.py's check_device)
    raises this owner's suspicion of the snooper -- the other half of
    the "behavior-based trust cuts both ways" loop."""
    snooper_id = phone.get("_last_snooped_by")
    if not snooper_id:
        return
    phone["_last_snooped_by"] = None
    phone["_last_snooped_tick"] = None
    if builds(c, "phone_was_moved", 0.25 * (0.5 + float(c.get("curiosity") or 50) / 100)):
        from systems.worries import bump_suspicion
        snooper = world.get("characters", {}).get(snooper_id)
        bump_suspicion(
            c, snooper_id, 0.2, "phone_tampered",
            "your phone feels like someone's been using it"
            + (f" — maybe {snooper['name']}" if snooper else ""),
            world,
        )


def _route_phone_read_text(c, world, action):
    try:                                                  # on the phone mid-conversation: noticed
        from systems.voice_channels import rude_to_text_now
        rude_to_text_now(world, c, "reading texts")
    except Exception:                                     # noqa: BLE001
        pass
    phone = _require_phone(c, world)
    if not phone:
        return
    phone["location"] = "held"
    msg_id = action.get("message_id") or action.get("target")
    if msg_id:
        from systems.inbox import get_character_inbox
        for m in get_character_inbox(c):
            if m.get("id") == msg_id:
                m["read"] = True
    c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_read_text", interaction="phone_read_text"))
    _set_phone_animation(c, "phone_read_text")


# Placeholder split for "assumed nobody would pick up, wrote an email
# instead" on purely-online businesses -- a flat constant for now, per
# the plan; a future refinement could weight this by how urgent the
# character's reason is instead of a coin flip.
_ONLINE_BUSINESS_EMAIL_SHORTCUT_CHANCE = 0.5


def _route_contact_business(c, world, action):
    """Generic customer-support contact -- deliveries, complaints, general
    questions, or a business someone was told to call back
    (waiting_for={"kind":"business",...}, see systems/waiting.py). Always
    lands as a message in the business's inbox; the real tailored
    response/excuse/solution is generated later by
    systems/business_support.py's background job during the business's
    phone hours, not synchronously here -- that's an LLM call, and this
    route runs inside a character's synchronous per-tick agent turn."""
    business_key = action.get("target")
    reason = action.get("reason", "")
    if not business_key:
        return

    from core.definitions import load_definitions
    defs = load_definitions("default")
    business = (defs.get("company_templates") or {}).get(business_key)
    if not business:
        return

    from systems.inbox import get_business_inbox, add_message as add_inbox_message
    tick = world.get("tick", 0)
    inbox = get_business_inbox(world, business_key)
    metadata = {"reason": reason, "caller_name": c.get("name") or c["id"]}

    if (business.get("presence") == "online"
            and builds(c, "writes_instead", _ONLINE_BUSINESS_EMAIL_SHORTCUT_CHANCE)):
        add_inbox_message(inbox, "email", c["id"], business_key, reason, tick, metadata)
        c["activity"] = _occupy(c, world, _scaffold(c, world, "contact_business", interaction="contact_business", duration=60))
        return

    phone = _require_phone(c, world)
    if not phone:
        return

    from systems.business_hours import is_open
    kind = "call" if is_open(business, world, "phone") else "voicemail"
    add_inbox_message(inbox, kind, c["id"], business_key, reason, tick, metadata)

    c["activity"] = _occupy(c, world, _scaffold(c, world, "contact_business", interaction="contact_business", duration=60))
    _set_phone_animation(c, "phone_call")


def _route_book_appointment(c, world, action):
    """Book a service-business appointment -- resolves immediately
    (deterministic slot pick, no LLM) if the business's phone line is
    currently open; otherwise falls through to a voicemail request,
    same as contact_business, for the background job to follow up on."""
    business_key = action.get("target")
    reason = action.get("reason", "")
    if not business_key:
        return

    from core.definitions import load_definitions
    defs = load_definitions("default")
    business = (defs.get("company_templates") or {}).get(business_key)
    if not business or business.get("business_kind") != "service":
        return

    phone = _require_phone(c, world)
    if not phone:
        return

    from systems.business_hours import is_open
    tick = world.get("tick", 0)

    if is_open(business, world, "phone"):
        from systems.appointments import book
        appt = book(c, world, business_key, business, reason)
        c["activity"] = _occupy(c, world, _scaffold(c, world, "book_appointment", interaction="book_appointment", duration=60))
        c["activity"]["state"]["appointment"] = appt
    else:
        from systems.inbox import get_business_inbox, add_message as add_inbox_message
        add_inbox_message(
            get_business_inbox(world, business_key), "voicemail", c["id"], business_key,
            reason, tick,
            {"reason": reason, "wants_appointment": True, "caller_name": c.get("name") or c["id"]},
        )
        c["activity"] = _occupy(c, world, _scaffold(c, world, "book_appointment", interaction="book_appointment", duration=60))

    _set_phone_animation(c, "phone_call")


def _route_check_device(c, world, action):
    """
    Character checks someone else's phone, left unattended, while
    suspicious of them (systems/worries.py). Reveals recent text/call/
    email conversation content via build_active_conversations() -- the
    real, live message store post phone-system-phase-2, NOT the flat
    world["messages"] log (that's only system notices like
    call_parent now). Phones only -- laptops have no stable per-item
    owner in this codebase today. Full gate re-validated here, not
    just trusted from build_available_actions() (owner could have
    walked back in between the action being offered and executed).
    action: {"type": "check_device", "target": item_id}
    """
    item_id = action.get("target")
    if not item_id:
        return
    item = world.get("placed_items", {}).get(item_id)
    if not item or item.get("object_type") != "phone":
        return
    owner_id = item.get("owner_id")
    if not owner_id or owner_id == c["id"]:
        return
    owner = world.get("characters", {}).get(owner_id)
    if not owner:
        return

    # Owner must actually be elsewhere -- "left it out of sight", not
    # just briefly out of arm's reach.
    phone_state = owner.get("phone_state") or {}
    loc = phone_state.get("last_known_location")
    if not loc or loc.get("prop_id") != item_id:
        return
    if owner.get("building_id") == loc.get("building_id"):
        return

    # Observer must physically be right here, near the phone.
    if c.get("building_id") != loc.get("building_id"):
        return
    d = abs(c.get("x", 0) - item.get("x", 0)) + abs(c.get("y", 0) - item.get("y", 0))
    if d > 3:
        return

    worry = c.get("worries", {}).get(owner_id)
    if not worry or worry.get("suspicion_level", 0) <= 0.3:
        return

    try:
        from brain.context_builder import build_active_conversations
        convs = [
            conv for conv in build_active_conversations(owner, world)
            if conv.get("medium") in ("text", "call", "email")
        ]
    except Exception:
        convs = []

    c["activity"] = _occupy(c, world, _scaffold(c, world, "check_device", interaction="check_device"))
    c["activity"]["snooped_conversations"] = convs[:3]

    item["_last_snooped_by"] = c["id"]
    item["_last_snooped_tick"] = world.get("tick", 0)

    # what was on it is thought over (systems/learned_about.py)
    try:
        from systems.learned_about import learned_about
        oname = owner.get("name", "them")
        for conv in convs[:3]:
            lines = [f'{m.get("speaker")}: "{m.get("utterance")}"' for m in (conv.get("recent_messages") or [])[-2:]
                     if m.get("utterance")]
            fact = (f"{oname} has been in touch with {conv.get('with') or 'someone'} by {conv.get('medium')}"
                    + (f" -- {'; '.join(lines)}" if lines else ""))
            for who in [owner_id] + [w for w in conv.get("with_ids") or [] if w != c["id"]]:
                learned_about(c, world, who, fact, f"I looked through {oname}'s phone")
    except Exception as exc:                      # noqa: BLE001
        print(f"[check_device] learning: {exc!r}")


def _route_answer_about_pattern(c, world, action):
    """c (the person who was asked) answers -- writes into the ASKER's
    own tracked pattern (systems/behavior_patterns.py), found by c's id
    + the named activity. c's own LLM turn chooses the actual text,
    honest or not -- this just routes it into the right slot, and
    still says it out loud as a real conversational line."""
    asker_id = action.get("target")
    activity = action.get("activity")
    answer = action.get("answer", "")
    if not asker_id or not activity or not answer:
        return
    asker = world.get("characters", {}).get(asker_id)
    if not asker:
        return

    from systems.behavior_patterns import answer_pattern
    answer_pattern(asker, c["id"], activity, answer)

    apply_speech(c, world, {
        "target": asker_id, "speech_act": "supportive",
        "topic": "pattern_answer", "utterance": answer,
    })


def _route_check_computer_history(c, world, action):
    """
    Household computer has no stable single "owner" the way a phone does
    (see _route_check_device's own docstring) -- gated on household
    co-residency + physical proximity instead of owner-suspicion.
    Reveals systems/personal_items.py::get_computer()'s logged
    "states.history" entries (see activities.py's watch_porn completion
    hook). Discovering an entry nudges the discoverer's opinion of the
    viewer -- see systems/intimate_item_discovery.py's shared
    "creeped_out" effect.
    """
    from systems.personal_items import get_computer
    computer = get_computer(c, world)
    if not computer:
        return
    history = computer.get("states", {}).get("history", [])
    if not history:
        return

    d = abs(c.get("x", 0) - computer.get("x", c.get("x", 0))) + \
        abs(c.get("y", 0) - computer.get("y", c.get("y", 0)))
    if d > 3:
        return

    c["activity"] = _occupy(c, world, _scaffold(c, world, "check_computer_history", interaction="check_computer_history"))
    c["activity"]["computer_history"] = history[-5:]

    from systems.intimate_item_discovery import apply_creeped_out
    for entry in history[-5:]:
        viewer_id = entry.get("viewer")
        if viewer_id and viewer_id != c["id"]:
            apply_creeped_out(c, viewer_id, world)


def _route_form_theory(c, world, action):
    """
    Character voices a theory about what's going on with someone
    they're suspicious of -- deliberately the LLM's own judgment, not
    a system-generated guess, so it can be wrong (systems/worries.py).
    action: {"type": "form_theory", "target": subject_id, "false_belief": "...",
             "suspicion_of": optional other_char_id to blame instead}
    """
    subject_id = action.get("target")
    false_belief = action.get("false_belief")
    if not subject_id or not false_belief:
        return
    worry = c.get("worries", {}).get(subject_id)
    if not worry:
        return
    worry["false_belief"] = false_belief
    suspicion_of = action.get("suspicion_of")
    if suspicion_of:
        worry["suspicion_of"] = suspicion_of


def _maybe_trigger_jealousy(flirter, flirted_with, world):
    """A real, live-witnessed jealousy trigger (Romance & Dating spec
    pass) -- confirmed gap: apply_interaction()'s own flirt handling
    already bumps rel["attraction"]/rel["romantic_interest"] for real,
    but nothing ever told a co-present partner it just happened in front
    of them. Reuses _co_present_characters(), the same "broadcast to
    bystanders" idiom _route_make_argument already relies on, rather
    than a full perception/rumor pipeline (deliberately out of scope
    this pass). Only the FLIRTER's own co-present partner is checked,
    not the recipient's -- "my partner is flirting with someone" and
    "someone is flirting with my partner" are two distinct framings;
    this pass only builds the first."""
    for other in _co_present_characters(flirter, world):
        if other["id"] == flirted_with["id"]:
            continue
        rel = other.get("relationships", {}).get(flirter["id"], {})
        if any(l in rel.get("labels", []) for l in ("partner", "spouse")):
            from brain.cognition_scheduler import wake_character
            wake_character(other, world, "partner_flirted_with_someone_else", {
                "partner_id": flirter["id"],
                "partner_name": flirter.get("name", "your partner"),
                "flirted_with_id": flirted_with["id"],
                "flirted_with_name": flirted_with.get("name", "someone"),
            })


def _co_present_characters(c, world):
    """Everyone else physically here right now -- room_id match
    preferred, building_id fallback -- mirrors
    core/event_handlers.py:159-163's same_room/same_building idiom.
    Used to broadcast an argument's effect to bystanders, not just the
    named target (see _route_make_argument)."""
    room_id = c.get("room_id")
    building_id = c.get("building_id")
    if not room_id and not building_id:
        return []
    result = []
    for other_id, other in world.get("characters", {}).items():
        if other_id == c["id"] or other.get("alive") is False:
            continue
        if room_id and other.get("room_id") == room_id:
            result.append(other)
        elif not room_id and building_id and other.get("building_id") == building_id:
            result.append(other)
    return result


def _relationship_credibility(listener, speaker_id):
    """0..1 -- how much weight this listener gives the speaker, blending
    trust and respect (same terms systems/influence.py's daily value-
    influence resolver uses for its own relationship-quality weight)."""
    rel = listener.get("relationships", {}).get(speaker_id, {})
    return max(0.0, min(1.0, (rel.get("trust", 0) + rel.get("respect", 0)) / 200.0))


def _topic_resistance(listener, relevant_values):
    """0..1 -- how hard this listener's OWN values make them to move on
    this topic (mirrors brain/beliefs.py's resistance=1-certainty
    concept, adapted: high personal importance in the topic's relevant
    value categories = harder to move)."""
    if not relevant_values:
        return 0.3  # mild default when the topic isn't tied to a known category
    values = listener.get("values", {})
    importances = [values.get(cat, {}).get("importance", 0.5) for cat in relevant_values]
    return sum(importances) / len(importances)


def _route_make_argument(c, world, action):
    """
    action: {"type": "make_argument", "target": character_id, "topic": "..."}

    Counters the target's last "argue" message on this topic if there's
    one live in their conversation, otherwise introduces a new
    supporting point for the speaker's own stance -- see
    llm/opinion_formation.py's argument_mode. Resolution (does anyone's
    opinion actually shift) runs independently per co-present listener,
    INCLUDING the named target, using THEIR OWN values/opinion state,
    never the speaker's -- "this goes for anyone in the room," scored
    and tested separately per character.
    """
    from brain.conversations import find_conversation
    from brain.opinions import get_current_opinion, update_opinion, shift_opinion
    from llm.opinion_formation import generate_opinion
    from llm.llm_gate import run_llm_call

    target_id = action.get("target")
    topic = action.get("topic")
    if not target_id or not topic:
        return
    target = world.get("characters", {}).get(target_id)
    if not target:
        return

    tick = world.get("tick", 0)

    conv = find_conversation(world, [c["id"], target_id])
    prior_argument = None
    argument_mode = "new_point"
    if conv:
        for msg in reversed(conv.get("history", [])):
            if msg.get("speech_act") == "argue" and msg.get("speaker") == target_id:
                prior_argument = msg.get("utterance")
                argument_mode = "counter"
                break

    session = c.setdefault("llm_session", {"history": []})
    context = {
        "reason":         f"Discussing this with {target.get('name', 'someone')}.",
        "prior_stance":   get_current_opinion(c, topic),
        "argument_mode":  argument_mode,
        "prior_argument": prior_argument,
        "speaker_name":   target.get("name"),
    }

    result = run_llm_call(generate_opinion(c, topic, context, world, session))
    from llm.llm_gate import gate_failed
    if not result or gate_failed(result):
        return

    speaker_stance = result.get("stance", 0)
    relevant_values = result.get("relevant_values", [])
    update_opinion(
        c, topic, speaker_stance, result.get("confidence", 0.4),
        result.get("reasoning", ""), relevant_values, tick,
    )

    argument_text = (result.get("argument_text") or result.get("reasoning") or "").strip()
    if not argument_text:
        return
    argument_strength = max(0.0, min(1.0, result.get("argument_strength", 0.5)))

    # Opposed check (systems/contested_checks.py): a stressed, unprepared
    # speaker can still make the argument, but a flubbed delivery barely
    # moves anyone -- and a stubborn/confident/suspicious listener can
    # simply resist a well-made one too.
    from systems.contested_checks import resolve_check
    check = resolve_check("make_argument", c, target, world)
    if check and not check["success"]:
        argument_strength *= 0.15

    # Threads into the real conversation + fires the speech bubble --
    # also what triggers apply_speech's own form_opinion scheduling for
    # any listener who doesn't have an opinion on this topic yet.
    apply_speech(c, world, {
        "target": target_id, "utterance": argument_text,
        "speech_act": "argue", "topic": topic,
    })

    for listener in _co_present_characters(c, world):
        listener_opinion = get_current_opinion(listener, topic)
        if listener_opinion is None:
            continue  # nothing to shift yet -- apply_speech above already
                      # scheduled them a form_opinion reflection
        credibility = _relationship_credibility(listener, c["id"])
        resistance = _topic_resistance(listener, relevant_values)
        persuasion = credibility * argument_strength * (1 - resistance)
        delta = (speaker_stance - listener_opinion["stance"]) * persuasion
        if delta == 0:
            continue
        shift_opinion(
            listener, topic, delta, tick,
            reasoning=f"Heard {c.get('name', 'someone')}'s argument.",
            relevant_values=relevant_values,
            source_id=c["id"],
        )


def _route_leave_conversation(c, world, action):
    """Deliberately end an active conversation -- named as a real gap by
    conversation.insult/conversation.accusation's own walk_away option
    (middleware/simsland_mw/situations/library/conversation.py) before
    this: the only way a conversation ever ended was passively, via
    brain/conversations.py::cleanup_conversations()'s timeout sweep --
    nothing let a character deliberately end one mid-exchange. Archives
    it immediately (the same _archive_conversation() the timeout sweep
    itself uses, already idempotent).

    Deliberately does NOT also generate a "walk to some random nearby
    tile" movement -- no existing pathfinding utility picks an arbitrary
    walkable destination, and inventing one just for cosmetic effect
    isn't worth the risk here. The real, meaningful part of "walking
    away" from an argument is ending the conversation itself, which this
    does; physically relocating is a separate, smaller polish item."""
    from brain.conversations import find_active_conversation_for, _archive_conversation

    conv = find_active_conversation_for(world, c["id"])
    if conv:
        conv["active"] = False
        conv.setdefault("end_reason", "left")
        conv.setdefault("left_by", c["id"])            # systems/walkout.py: said why, or asked to
        _archive_conversation(world, conv)

    c["current_speech"] = None
    if (c.get("activity") or {}).get("type") == "socialize":
        c["activity"] = None


def _route_dismiss_conversation(c, world, action):
    """Dismiss/end the current conversation, optionally with an excuse or a
    suggestion to talk later / via another medium. Ends the conversation the
    same way leave_conversation does, and records the dismissal mode."""
    from brain.conversations import find_active_conversation_for, _archive_conversation
    mode = (action or {}).get("mode") or "without_explanation"
    conv = find_active_conversation_for(world, c["id"])
    if conv:
        conv["active"] = False
        conv["dismiss_mode"] = mode
        conv["dismiss_suggested_time"] = (action or {}).get("suggested_time")
        conv["dismiss_medium"] = (action or {}).get("medium")
        _archive_conversation(world, conv)
    c["current_speech"] = None
    if (c.get("activity") or {}).get("type") == "socialize":
        c["activity"] = None
    try:
        from brain.memory import store_memory
        store_memory(c, f"Dismissed a conversation ({mode}).", importance=0.3,
                     tags=["conversation", "dismissed"], source="conversation",
                     tick=world.get("tick", 0))
    except Exception:
        pass


def _route_retrieve_phone(c, world, action):
    """action: {"type": "retrieve_phone"}. Goes and re-acquires a phone
    that was set down (systems/phone.py::maybe_set_phone_down) or
    forgotten in another building -- same immediate-pickup shape as the
    pre-existing _route_pick_up_item (no distance/pathfinding gate
    there either), scaffolded as a short duration activity since this
    represents an actual "go find it" trip, not an instant action."""
    from systems.phone import ensure_phone_state
    state = ensure_phone_state(c)
    loc = state.get("last_known_location")
    if not loc:
        return
    c["activity"] = _occupy(c, world, _scaffold(
        c, world, "retrieve_phone",
        target_id=loc.get("prop_id"),
        interaction="retrieve_phone",
        duration=_INTERACTION_DURATIONS.get("retrieve_phone", 300),
    ))


# =========================================================
# DEVICE CHARGING
# =========================================================

def _route_charge_device(c, world, action):
    """
    Start charging. While activity interaction == "charge" the battery
    charges lazily (systems/power.py::sync_batteries: the "charge" regime,
    brought up to date in the owner's update and timed to "usable"/"full"),
    reading activity["device_item_id"] to know which item to charge and its
    matching charger (systems/power.py::CHARGER_BY_OBJECT_TYPE) --
    generalized from the old phone-only version so any battery-powered
    item (phone, laptop, ...) works the same way. Requires a matching
    charger in inventory AND the target actually being a wall_socket
    prop -- neither was checked at all before the phone round (any prop
    was accepted as a charging target).
    action: {"type": "charge", "target": wall_socket_prop_id,
             "device": optional item_id -- defaults to the phone}
    """
    from systems.personal_items import get_phone, get_item_by_id
    device_item_id = action.get("device")
    device = get_item_by_id(c, device_item_id) if device_item_id else get_phone(c)
    if not device:
        return
    from systems.power import find_charger_for
    if not find_charger_for(c, device):
        return

    target_prop_id = action.get("target") or action.get("prop_id")
    if not target_prop_id:
        return
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, target_prop_id)
    if not prop:
        return
    tpl = world.get("definitions", {}).get("prop_templates", {}).get(prop.get("template"), {})
    if "wall_socket" not in tpl.get("tags", []):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "charge", target_id=target_prop_id,
                               interaction="charge",
                               duration=_INTERACTION_DURATIONS.get("charge", 60)))
    c["activity"]["device_item_id"] = device["id"]


# =========================================================
# POSTURE
# =========================================================

def _route_sit_down(c, world, action):
    """Sit down -- posture on its own, not an activity (systems/stance.py, the user 2026-12-10: "sit down whenever and
    combine that with other activities"): the seat they named, else the nearest free one to what they named, else
    near them. Walks there if needed; once seated there's no activity, so whatever they do next is done sitting."""
    from systems import stance
    from systems.props import get_prop_by_id
    target = get_prop_by_id(world, action.get("target")) if action.get("target") else None
    seat = None
    if target:
        own = _own_seat_anchor(target, "sit") or next(
            (a for a in target.get("anchors") or [] if str(a.get("name", "")).startswith("anchor_sit")
             and not a.get("occupied_by")), None)
        seat = (target, own) if own else stance.seat_for(c, world, near=target, radius=stance.VIEW_RADIUS)
    seat = seat or stance.seat_for(c, world)
    if not seat:
        _tell(c, "There's nowhere free to sit around here.")
        return
    if c.get("activity") and (c["activity"].get("type") not in stance.SEATABLE_ACTIVITIES):
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world, reason="they sat down")
    c["activity"] = None if (c.get("activity") or {}).get("type") not in stance.SEATABLE_ACTIVITIES else c["activity"]
    view = target["id"] if target and target is not seat[0] else None
    stance.sit(c, world, seat, view_target_id=view)


def _route_sit_and_relax(c, world, action):
    """Sit and unwind BY something (the TV, a window, the fireplace): the nearest free seat in view of it, facing it.
    Seated and relaxing -- no activity to interrupt; systems/stance.py eases their stress while they stay put."""
    from systems import stance
    from systems.props import get_prop_by_id
    target = get_prop_by_id(world, action.get("target")) if action.get("target") else None
    seat = stance.seat_for(c, world, near=target or c, radius=stance.VIEW_RADIUS if target else stance.NEAR_SEAT)
    if not seat:
        _tell(c, "There's no free seat " + ("in view of that." if target else "nearby."))
        return
    if c.get("activity"):
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world, reason="they sat down to relax")
    if stance.sit(c, world, seat, view_target_id=target["id"] if target and target is not seat[0] else None):
        c["_relaxing"] = {"since": world.get("tick", 0), "by": (target or {}).get("id")}


def _tell(c, line):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)


def _route_stand_up(c, world, action):
    from systems.posture import set_posture
    from systems.occupancy import release_anchor
    set_posture(c, world, "standing")
    release_anchor(c, world)
    c.pop("seat_prop_id", None)
    c.pop("view_target_id", None)
    c.pop("_relaxing", None)
    act = c.get("activity", {})
    if act.get("interaction") in ("sit_down_seat", "sit", "lie_down", "sleep") or \
            str(act.get("anchor_name") or "").startswith("anchor_sit"):
        c["activity"] = None


def _route_lie_down(c, world, action):
    from systems.posture import set_posture
    c["activity"] = _occupy(c, world, _scaffold(c, world, "lie_down",
                               target_id=action.get("target"),
                               interaction="lie_down"))
    set_posture(c, world, "lying")


def _route_lean_against_wall(c, world, action):
    """
    Lean against a nearby wall.

    Does NOT touch c["activity"] — ongoing conversations, negotiations,
    and touch proposals continue uninterrupted.
    """
    from systems.posture import set_posture
    from systems.walls import find_leanable_wall
    wall_id = action.get("target") or action.get("wall_id")
    if not wall_id:
        result = find_leanable_wall(c, world)
        if not result:
            return
        wall_id = result["wall_id"]
    set_posture(c, world, "leaning_wall")
    c["leaning_wall_id"] = wall_id


def _route_push_off_wall(c, world, action):
    """Stand back up from leaning — does not touch activity."""
    from systems.posture import set_posture
    set_posture(c, world, "standing")
    c["leaning_wall_id"] = None


# =========================================================
# TRANSPORT
# =========================================================

def _route_drive_car_to(c, world, action):
    destination = action.get("destination") or action.get("target")
    c["activity"] = _occupy(c, world, _scaffold(c, world, "drive_car_to",
                               target_id=action.get("target"),
                               interaction="drive_car_to",
                               duration=_INTERACTION_DURATIONS.get("drive", 120)))
    c["activity"]["destination"] = destination
    # Mark as offgrid so sim_loop can skip position updates
    c["offgrid"] = True
    c["offgrid_destination"] = destination


# =========================================================
# COMPUTER — generic scaffold
# =========================================================

def _route_computer(c, world, action, interaction_id):
    if not _require_phone_or_computer(c, world, action):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, interaction_id,
                               target_id=action.get("target"),
                               interaction=interaction_id))
    _set_computer_animation(c, world)
    from systems import computer_activities as CA
    if c.get("activity") and interaction_id in CA.RUN:
        try:
            CA.run(c, world, dict(action, type=interaction_id))
        except Exception as exc:                          # noqa: BLE001
            print(f"[computer] {interaction_id}: {exc!r}")


# ─── wikipedia research ───────────────────────────────────────────────────────

def _route_computer_wiki_research(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    keyword = action.get("keyword") or action.get("args", {}).get("keyword", "")
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_wiki_research",
                               interaction="computer_wiki_research"))
    from systems.pending_choices import able, pick_for_research      # a larger decision to weigh up instead
    c.pop("_weighing", None)
    weigh = pick_for_research(c, world, keyword) if able(c) else None
    if weigh:
        c["_weighing"], c["activity"]["research_keyword"] = weigh["id"], f"whether to {weigh['what']}"
        c["activity"]["label"] = f"looking into whether to {weigh['what']}"
        _set_computer_animation(c, world)
        return
    c["activity"]["research_keyword"] = keyword
    _set_computer_animation(c, world)

    if not keyword:
        return

    # Live Wikipedia API call — store result in character memory
    extract = ""
    try:
        import urllib.request, urllib.parse, json as _json
        params  = urllib.parse.urlencode({
            "action": "query", "format": "json", "prop": "extracts",
            "exintro": True, "explaintext": True, "redirects": True,
            "titles": keyword,
        })
        url = f"https://en.wikipedia.org/w/api.php?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "Holosims/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = _json.loads(resp.read())
        pages = data.get("query", {}).get("pages", {})
        page  = next(iter(pages.values()), {})
        extract = (page.get("extract") or "")[:800]
        if extract:
            c.setdefault("knowledge", []).append({
                "topic":   keyword,
                "summary": extract,
                "tick":    world.get("tick", 0),
            })
            c["knowledge"] = c["knowledge"][-30:]
            c["activity"]["research_result"] = extract[:200]
    except Exception:
        pass   # silently ignore network failures in sim tick

    # A child looking something up that bears on a question they're carrying --
    # see systems/child_cognition.py. Outside the try so a bug here isn't swallowed.
    from systems.child_cognition import on_internet_lookup
    on_internet_lookup(c, world, keyword, extract)


# ─── news (see systems/curiosity.py -- only offered to curious characters) ────

def _route_computer_news(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_news", interaction="computer_news"))
    _set_computer_animation(c, world)

    curiosity_scale = c.get("curiosity", 50) / 100.0
    n_headlines = max(1, round(1 + curiosity_scale * 4))  # 1-5 headlines
    headlines = [n.get("headline") for n in world.get("news", [])[-n_headlines:] if n.get("headline")]
    if not headlines:
        return
    from systems.news_habit import saw
    for n in world["news"][-n_headlines:]:
        saw(c, world, n)

    seen = c.setdefault("_seen_headlines", [])
    seen.extend(h for h in headlines if h not in seen)
    c["_seen_headlines"] = seen[-20:]
    c["activity"]["headlines"] = headlines


# ─── recurring news reading (physical newspaper / phone) ──────────────────────
# Distinct from computer_news above (one-shot headline dump from a
# desktop computer) -- these keep picking a fresh item every few minutes
# for as long as the activity continues, and can escalate into a real
# debate. See systems/reading_process.py.

def _route_read_newspaper(c, world, action):
    from systems.personal_items import get_item_by_template
    if not get_item_by_template(c, "newspaper"):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "read_newspaper", interaction="read"))
    from systems.reading_process import start_reading_news
    start_reading_news(c, world, medium="paper")


def _route_browse_news(c, world, action):
    if not _require_phone(c, world):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "browse_news", interaction="phone"))
    from systems.reading_process import start_reading_news
    start_reading_news(c, world, medium="phone")


def _route_set_phone_alarm_clock(c, world, action):
    """Sets a real, recurring daily wake-up check -- see brain/agent_loop.py's
    per-tick sleep-interrupt block, the actual enforcement side. Confirmed
    live bug this exists to fix: sleep's duration (activities.py::
    compute_duration_ticks) is driven purely by how tired the character
    is (fatigue/mood-randomized, base ~8h), with zero awareness of the
    clock or the character's own schedule -- a character who fell asleep
    late, or resumed sleep after a bathroom interruption, can sleep
    straight through their own scheduled work block with no self-
    correction. An alarm is the character's own defense against that,
    not an automatic fix to sleep duration itself."""
    if not _require_phone(c, world):
        return
    detail = str(action.get("detail") or "").strip()
    import re
    m = re.match(r"^(\d{1,2}):(\d{2})$", detail)
    if not m:
        return
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return
    _set_alarm_for_minute(c, hour * 60 + minute)


def _set_alarm_for_minute(c, minute_of_day):
    """Shared setter -- both the player/LLM-invoked set_phone_alarm_clock
    action above and systems/alarm_habits.py's automatic nightly
    "did they remember to set it" roll go through this one function, so
    there's exactly one place that defines what c["phone_alarm"] looks
    like."""
    c["phone_alarm"] = {"minute_of_day": minute_of_day}


# ─── job search / apply ───────────────────────────────────────────────────────

def _route_computer_job_search(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    listings = world.get("job_listings", [])
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_job_search", interaction="computer_job_search"))
    c["activity"]["job_listings"] = listings[:10]
    _set_computer_animation(c, world)


def _route_write_refine_resume(c, world, action):
    """10-30 real minutes (600-1800 ticks) spent on the resume itself --
    raises c["resume_quality"] (0-1, schema_defaults.py) with diminishing
    returns as it approaches the cap, consumed by
    jobs.py::_interview_invite_chance() as a persistent bonus on every
    future application, not a one-shot consumed boost -- a better resume
    stays better."""
    if not _require_phone_or_computer(c, world, action):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "write_refine_resume",
                               interaction="write_refine_resume",
                               duration=random.randint(600, 1800)))
    _set_computer_animation(c, world)
    quality = c.get("resume_quality", 0.0)
    c["resume_quality"] = min(1.0, quality + (1.0 - quality) * 0.3)


def _route_computer_apply_for_job(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    from systems.jobs import apply_for_job
    job_id = action.get("job_id") or action.get("target")
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_apply_for_job",
                               interaction="computer_apply_for_job"))
    _set_computer_animation(c, world)
    if job_id:
        # apply_for_job(c, world, job_id=None) -- this used to pass
        # (c, job_id, world), binding world=<the job_id string> and
        # job_id=<the world dict>; the first line inside apply_for_job
        # that calls world.get(...) then raised AttributeError on the
        # string, silently killing this character's turn (caught one
        # level up by the per-character worker's own try/except) every
        # single time someone tried to apply to a specific listing.
        apply_for_job(c, world, job_id)


# ─── email ────────────────────────────────────────────────────────────────────

def _route_computer_email(c, world, action):
    """Threads into the same conversation system as phone_send_text,
    medium="email" -- was previously its own disconnected list
    (world["emails"]), read by nothing else in the codebase (not even
    computer_check_email itself, which had zero data behavior beyond
    scaffolding the activity). Retired in favor of the same
    apply_speech/conversations.py path everything else now uses."""
    if not _require_phone_or_computer(c, world, action):
        return
    atype = action.get("type", "computer_check_email")
    c["activity"] = _occupy(c, world, _scaffold(c, world, atype, interaction=atype))
    _set_computer_animation(c, world)

    if atype == "computer_send_email":
        to   = action.get("to", "")
        subj = action.get("subject", "")
        body = action.get("body", "")
        if to and body:
            speech = {
                "target":     to,
                "utterance":  body,
                "speech_act": action.get("speech_act", "smalltalk"),
                "topic":      subj or action.get("topic", "general"),
                "medium":     "email",
            }
            apply_speech(c, world, speech)

    elif atype in ("computer_check_email", "computer_respond_email"):
        # Surface email-medium threads waiting on a reply, mirroring
        # phone_check's missed-calls/unread pattern -- "unread" here is
        # "your_turn" (the other side sent the last message).
        from brain.context_builder import build_active_conversations
        email_threads = [
            conv for conv in build_active_conversations(c, world)
            if conv.get("medium") == "email"
        ]
        c["activity"]["email_threads"] = email_threads
        c["activity"]["unread_email_count"] = sum(
            1 for t in email_threads if t.get("your_turn")
        )


# ─── second-hand marketplace (systems/marketplace.py) ─────────────────────────
# Sims sell/buy household furniture props to/from each other. Reachable from
# phone or computer, same gating shape as every other online action above.

def _route_browse_second_hand_marketplace(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    from systems.marketplace import browse_listings
    listings = browse_listings(world, exclude_household_id=c.get("household_id"))
    c["activity"] = _occupy(c, world, _scaffold(c, world, "browse_second_hand_marketplace",
                               interaction="browse_second_hand_marketplace"))
    c["activity"]["marketplace_listings"] = listings
    _set_computer_animation(c, world)


def _route_sell_prop_item_second_hand(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    prop_id = action.get("prop_id") or action.get("target")
    if not prop_id:
        return
    asking_price = action.get("asking_price")
    from systems.marketplace import list_prop_for_sale
    listing = list_prop_for_sale(c, world, prop_id, asking_price=asking_price)
    c["activity"] = _occupy(c, world, _scaffold(c, world, "sell_prop_item_second_hand",
                               interaction="sell_prop_item_second_hand"))
    c["activity"]["listing"] = listing
    _set_computer_animation(c, world)


def _route_buy_prop_item_second_hand(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    listing_id = action.get("listing_id") or action.get("target")
    if not listing_id:
        return
    from systems.marketplace import buy_marketplace_listing
    result = buy_marketplace_listing(c, world, listing_id)
    c["activity"] = _occupy(c, world, _scaffold(c, world, "buy_prop_item_second_hand",
                               interaction="buy_prop_item_second_hand"))
    c["activity"]["purchase_result"] = result
    _set_computer_animation(c, world)


def _route_estimate_avg_sell_value(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    template_id = action.get("template_id") or action.get("target")
    if not template_id:
        prop_id = action.get("prop_id")
        prop = next((p for p in world.get("props", []) if p.get("id") == prop_id), None)
        template_id = prop.get("template") if prop else None
    if not template_id:
        return
    from systems.marketplace import estimate_avg_sell_value
    estimate = estimate_avg_sell_value(world, template_id)
    c["activity"] = _occupy(c, world, _scaffold(c, world, "estimate_avg_sell_value",
                               interaction="estimate_avg_sell_value"))
    c["activity"]["estimated_value"] = estimate
    _set_computer_animation(c, world)


# ─── darknet marketplace (systems/darknet.py) ──────────────────────────────────
# Reachable from phone or computer, same gating shape as the second-hand
# marketplace above.

def _route_call_dealer(c, world, action):
    """Call a dealer they have a number for (systems/drug_contacts.py) and arrange a handover."""
    if not _require_phone(c, world):
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": "You need your phone for that."})
        return
    from systems.drug_contacts import call
    res = call(c, world, action.get("target") or action.get("target_id") or action.get("target_description") or "",
               action.get("detail") or action.get("what"))
    c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_call", interaction="phone_call", duration=90))
    c["activity"]["dealer_call"] = res
    _set_phone_animation(c, "phone")
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "noticed_commotion", {"summary": res.get("line")})


def _route_browse_darknet_market(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    try:
        from systems.drug_contacts import ensure_darknet_vendors
        ensure_darknet_vendors(world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[darknet] vendors: {exc!r}")
    from systems.darknet import browse_darknet_listings
    listings = browse_darknet_listings(world, category=action.get("category"))
    c["activity"] = _occupy(c, world, _scaffold(c, world, "browse_darknet_market",
                               interaction="browse_darknet_market"))
    c["activity"]["darknet_listings"] = listings
    _set_computer_animation(c, world)
    # what they saw, so they can order one (order_darknet_listing, target = the listing id)
    if listings:
        rows = "; ".join(f"{l['id']}: {l.get('title')} ${l.get('price')}" for l in listings[:8])
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "noticed_commotion", {"summary": (
            f"On the darknet market: {rows}. To buy one: order_darknet_listing with the listing id as target "
            f"(drugs come by mail in a day or two).")})


def _route_order_darknet_listing(c, world, action):
    if not _require_phone_or_computer(c, world, action):
        return
    listing_id = action.get("listing_id") or action.get("target")
    if not listing_id:
        return
    target_id = action.get("target_id")
    from systems.darknet import order_darknet_listing
    result = order_darknet_listing(c, world, listing_id, target_id=target_id)
    c["activity"] = _occupy(c, world, _scaffold(c, world, "order_darknet_listing",
                               interaction="order_darknet_listing"))
    c["activity"]["order_result"] = result
    _set_computer_animation(c, world)


# ─── diary (systems/diary.py) ──────────────────────────────────────────────────

def _route_write_diary(c, world, action):
    """A directly player/LLM-chosen write -- the automatic day-end
    version is systems/diary.py::maybe_write_diary(), same underlying
    generation function either way."""
    from systems.personal_items import get_item_by_template
    if not get_item_by_template(c, "diary"):
        return
    c["activity"] = _occupy(c, world, _scaffold(c, world, "write_diary", interaction="write_diary"))
    from systems.diary import write_diary_entry
    entry = write_diary_entry(c, world)
    c["activity"]["diary_entry"] = entry


# ─── stocks ───────────────────────────────────────────────────────────────────

def _route_computer_list_stocks(c, world, action):
    portfolio = c.get("portfolio", {})
    from systems.stock_market import get_stock_price
    summary = {}
    for ticker, pos in portfolio.items():
        price = get_stock_price(world, ticker)
        shares = pos.get("shares", 0)
        avg    = pos.get("avg_buy_price", price)
        summary[ticker] = {
            "shares": shares,
            "current_price": price,
            "avg_buy_price": avg,
            "gain_pct": round((price - avg) / avg * 100, 1) if avg else 0,
            "value": round(shares * price, 2),
        }
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_list_stocks",
                               interaction="computer_list_stocks"))
    c["activity"]["portfolio"] = summary


def _route_computer_buy_stock(c, world, action):
    from systems.investments import buy_stock
    from systems.stock_market import get_stock_price
    ticker     = (action.get("ticker") or action.get("target", "")).upper()
    shares     = int(action.get("shares", 1))
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_buy_stock",
                               interaction="computer_buy_stock"))
    if ticker:
        price      = get_stock_price(world, ticker)
        cash_amount = shares * price
        result     = buy_stock(c, world, ticker, cash_amount)
        c["activity"]["transaction_result"] = result


def _route_computer_sell_stock(c, world, action):
    from systems.investments import sell_stock
    ticker = (action.get("ticker") or action.get("target", "")).upper()
    shares = int(action.get("shares", 0)) or None
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_sell_stock",
                               interaction="computer_sell_stock"))
    if ticker:
        result = sell_stock(c, world, ticker, shares)
        c["activity"]["transaction_result"] = result


def _route_computer_check_stock_value(c, world, action):
    from systems.stock_market import get_stock_price
    ticker = (action.get("ticker") or action.get("target", "")).upper()
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_check_stock_value",
                               interaction="computer_check_stock_value"))
    if ticker:
        price = get_stock_price(world, ticker)
        c["activity"]["stock_price"] = {"ticker": ticker, "price": price}


# ─── order item / service ─────────────────────────────────────────────────────

def _route_computer_order_item(c, world, action):
    template_id = action.get("template_id") or action.get("target", "")
    quantity    = int(action.get("quantity", 1))
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_order_item",
                               interaction="computer_order_item"))
    if "list" in str(template_id).lower().replace("_", " ").split():      # everything on their shopping list (systems/wants.py)
        from systems.purchases import refuse_minor
        household = (world.get("households") or {}).get(c.get("household_id"))
        if household and not refuse_minor(c, world):
            from systems.wants import buy_wants
            got = buy_wants(c, household, world, method="online")
            c["activity"]["order_result"] = {"success": bool(got), "items": [n for n, _ in got]}
        return
    if template_id:
        # Paid for (wallet, card, credit) and shipped (systems/procurement.py, method "online") -- it used to be delivered
        # without anyone paying a cent
        from systems.procurement import purchase_from_catalog
        household = world.get("households", {}).get(c.get("household_id"))
        if household:
            try:
                ok = all(purchase_from_catalog(c, household, world, template_id, method="online")
                         for _ in range(max(1, min(quantity, 10))))
                c["activity"]["order_result"] = {"success": ok, "template_id": template_id}
                if not ok:
                    c["activity"]["order_result"]["error"] = "couldn't pay for it (or it isn't sold)"
            except Exception as e:
                c["activity"]["order_result"] = {"success": False, "error": str(e)}


def _route_computer_order_service(c, world, action):
    # service_id maps to service_type; use first subtype by default
    service_type = action.get("service_id") or action.get("service_type") or action.get("target", "")
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_order_service",
                               interaction="computer_order_service"))
    if service_type:
        from systems.services import request_service
        # request_service(c, world, service_type, subtype, details, quantity=1)
        subtype = action.get("subtype", "")
        details = action.get("details", {})
        try:
            result = request_service(c, world, service_type, subtype, details)
            c["activity"]["service_result"] = result
        except Exception as e:
            c["activity"]["service_result"] = {"success": False, "error": str(e)}


def _route_computer_list_service_options(c, world, action):
    from data.services import SERVICE_CATALOG
    service_type = (action.get("service_type") or action.get("args", {}).get("service_type") or "").lower()
    c["activity"] = _occupy(c, world, _scaffold(c, world, "computer_list_service_options",
                               interaction="computer_list_service_options"))
    options = {}
    for sid, svc in SERVICE_CATALOG.items():
        if not service_type or service_type in sid or service_type in svc.get("category","").lower():
            options[sid] = {"name": svc.get("name", sid), "price": svc.get("price_per_hour", 0)}
    c["activity"]["service_options"] = options


# =========================================================
# UNIVERSAL ITEM ACTIONS
# =========================================================

def _route_drop_item(c, world, action):
    """Drop an item at the character's current position."""
    from systems.personal_items import drop_item, get_item_by_id, get_phone
    item_id = action.get("item_id") or action.get("target")
    if not item_id:
        return
    drop_item(c, item_id, world)


def _route_put_down_item(c, world, action):
    """Place an item at a specific position."""
    from systems.personal_items import place_item
    item_id = action.get("item_id") or action.get("target")
    x = int(action.get("x", c.get("x", 0)))
    y = int(action.get("y", c.get("y", 0)))
    if item_id:
        place_item(c, item_id, x, y, world)


def _route_give_item(c, world, action):
    """Give an item to another character."""
    from systems.personal_items import give_item
    item_id   = action.get("item_id") or action.get("item")
    target_id = action.get("target")
    receiver  = world.get("characters", {}).get(target_id)
    if item_id and receiver:
        give_item(c, receiver, item_id, world)


def _route_pick_up_item(c, world, action):
    """Pick up an item that is placed in the world."""
    from systems.personal_items import pick_up_item
    item_id = action.get("item_id") or action.get("target")
    if item_id:
        pick_up_item(c, item_id, world)


def _route_break_item(c, world, action):
    """Destroy an item — removes from inventory or world."""
    from systems.personal_items import break_item
    item_id = action.get("item_id") or action.get("target")
    if item_id:
        break_item(c, item_id, world)


# =========================================================
# ITEM STACK ACTIONS  (see systems/item_stack.py)
# =========================================================

def _route_add_to_stack(c, world, action):
    """Add a placed item to the character's held stack — rejected outright
    if the item's stack_position is 'not_stackable'."""
    from systems.item_stack import add_to_held_stack, play_item_action_once
    item_id = action.get("item_id") or action.get("target")
    if not item_id:
        return
    placed = world.setdefault("placed_items", {})
    item = placed.get(item_id)
    if not item:
        return
    from systems.hands import can_stack, stackable, STACK_SLOTS
    if not can_stack(c, item):                            # too big, marked so, or the pile is full (systems/hands.py)
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"The {item.get('name') or 'thing'} won't go on your pile -- "
            + ("it's not something you can stack." if not stackable(item)
               else f"the pile is as much as you can carry ({STACK_SLOTS} slots), or your hands are full."))
        return
    del placed[item_id]
    item.pop("x", None)
    item.pop("y", None)
    item.pop("placed_by", None)
    item.pop("placed_at_tick", None)
    add_to_held_stack(c, item)
    play_item_action_once(c, world, "add_to_stack")


def _route_put_down_stack(c, world, action):
    """Break the stack apart — each item becomes an ordinary placed item
    at the character's current position."""
    from systems.item_stack import play_item_action_once
    stack = c.get("held_stack", [])
    if not stack:
        return
    x, y, tick = c.get("x", 0), c.get("y", 0), world.get("tick", 0)
    placed = world.setdefault("placed_items", {})
    for item in stack:
        item["location"]        = "placed"
        item["x"]               = x
        item["y"]               = y
        item["placed_by"]       = c.get("id")
        item["placed_at_tick"]  = tick
        placed[item["id"]] = item
        try:                                              # remembered where (systems/missing_items.py)
            from systems.missing_items import note_left
            note_left(c, item, world)
        except Exception:                                 # noqa: BLE001
            pass
    c["held_stack"] = []
    play_item_action_once(c, world, "put_down_stack")


def _route_search_stack(c, world, action):
    """Cosmetic only — no data mutation. Stack contents are already
    surfaced to the LLM via build_available_actions()'s held_stack_names
    (see context_builder.py); this is just the rummaging animation beat."""
    from systems.item_stack import play_item_action_once
    play_item_action_once(c, world, "search_stack")


def _route_take_from_stack(c, world, action):
    """Extract a specific item from the stack into the character's free
    hand — held there (location='held') until put down/given/pocketed."""
    from systems.item_stack import remove_from_held_stack, play_item_action_once
    from systems.personal_items import add_item
    item_id = action.get("item_id") or action.get("target")
    if not item_id:
        return
    item = remove_from_held_stack(c, item_id)
    if not item:
        return
    item["location"] = "held"
    add_item(c, item)
    play_item_action_once(c, world, "take_from_stack")


def _route_pocket_item(c, world, action):
    """Stow a location='held' item into the pocket — the 4th disposal path
    for an item taken from the stack (the other 3 — put down / give /
    place — already work unmodified via the existing item routes above,
    since they operate on any inventory item regardless of location)."""
    from systems.personal_items import get_item_by_id
    item_id = action.get("item_id") or action.get("target")
    if not item_id:
        return
    item = get_item_by_id(c, item_id)
    if item and item.get("location") == "held":
        from systems.hands import pocketable
        if not pocketable(item):                          # a vacuum cleaner doesn't go in a pocket
            c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                f"The {item.get('name') or 'thing'} is too big for a pocket -- put it down or carry it.")
            return
        item["location"] = "pocket"


# =========================================================
# SOCIAL EVENTS -- backed by systems/social_projects.py's SocialProject
# model (replacing the retired systems/social_events.py entirely).
# =========================================================

def _route_social_browse_events(c, world, action):
    """Discover events while browsing social media or scrolling phone."""
    from systems.social_projects import discover_projects
    channel = action.get("channel", "social_media")
    found   = discover_projects(c, world, channel=channel)
    if found:
        c["last_discovered_events"] = found


def _route_social_event_rsvp(c, world, action):
    """RSVP to an event: accepted / declined / considering. event_id here
    is a social_projects.py project_id (kept the field name for backward
    compatibility -- this action was already live before the port)."""
    from systems.social_projects import rsvp_to_project, _hard_conflict
    event_id = action.get("event_id") or action.get("args", {}).get("event_id")
    response = action.get("response") or action.get("args", {}).get("response", "accepted")
    if response in ("yes", "no", "maybe"):   # tolerate the old yes/no/maybe vocabulary too
        response = {"yes": "accepted", "no": "declined", "maybe": "considering"}[response]
    decide_by_tick = action.get("decide_ts") or action.get("args", {}).get("decide_ts")
    if not (event_id and response in ("accepted", "declined", "considering")):
        return
    if response == "accepted":
        # One-sided fast-path override (see systems/social_projects.py::
        # _hard_conflict's docstring) -- mirrors _route_social_event_attend's
        # unaffordability check below.
        conflict = _hard_conflict(c, world)
        if conflict:
            response = "declined"
            c.setdefault("notifications", []).append({
                "type": "event_conflict_declined", "event_id": event_id,
                "conflict": conflict, "tick": world.get("tick", 0),
            })
    rsvp_to_project(c, world, event_id, response, decide_by_tick=decide_by_tick)


def _route_social_event_comment(c, world, action):
    """Comment or react to an event post."""
    from systems.social_projects import add_project_comment, react_project_comment
    event_id = action.get("event_id") or action.get("args", {}).get("event_id")
    text     = action.get("text") or action.get("args", {}).get("text", "")
    reaction = action.get("reaction") or action.get("args", {}).get("reaction")
    if not event_id:
        return
    if text:
        add_project_comment(world, event_id, c["id"], text)
    if reaction in ("like", "dislike"):
        project = world.get("social_projects", {}).get(event_id)
        if project and project.get("comments"):
            idx = action.get("comment_idx", len(project["comments"]) - 1)
            react_project_comment(world, event_id, c["id"], idx, reaction)


def _route_social_event_attend(c, world, action):
    """Character attends an event — goes off-grid for the event's real
    duration. All the real logic (hard-conflict check, affordability,
    off-grid duration -- correctly in MINUTES now; see
    social_projects.py::attend_project's own note on the ticks-vs-minutes
    bug this fixes) lives in systems/social_projects.py."""
    from systems.social_projects import attend_project
    event_id = action.get("event_id") or action.get("args", {}).get("event_id")
    if not event_id:
        return
    attend_project(c, world, event_id)


def _route_social_event_plan(c, world, action):
    """Create a new social event -- real immediately (the organizer's own
    participation needs no one else's permission); people invited RSVP
    independently via social_event_rsvp. args accept start_offset_hours/
    duration_hours (relative, LLM-friendly) instead of raw ticks."""
    from systems.social_projects import create_project_directly
    args = action.get("args") or action

    from core.tick_schedule import TICK_RATE_SECONDS
    tick = world.get("tick", 0)
    start_offset_hours = float(args.get("start_offset_hours", 48))
    duration_hours      = float(args.get("duration_hours", 3))
    start_tick = tick + int(start_offset_hours * 3600 / TICK_RATE_SECONDS)
    end_tick   = start_tick + int(duration_hours * 3600 / TICK_RATE_SECONDS)

    chars = world.get("characters", {})
    invite_ids = [cid for cid in (args.get("co_organizers") or args.get("invite_ids") or [])
                  if cid in chars and cid != c["id"]]

    create_project_directly(
        world, c, args.get("category", "party"), args.get("title", "My Event"),
        description     = args.get("description", ""),
        invite_ids      = invite_ids,
        planned_start_tick = start_tick,
        planned_end_tick   = end_tick,
        location        = args.get("location", ""),
        location_type   = args.get("location_type", "venue"),
        max_attendees   = args.get("max_attendees"),
        cost_per_person = float(args.get("cost_per_person", 0.0)),
        min_age         = args.get("min_age"),
        max_age         = args.get("max_age"),
        popularity      = int(args.get("popularity", 50)),
        tags            = args.get("tags") or [],
        visible_to      = args.get("visible_to") or [],
    )

def _route_organize_hobby_session(c, world, action):
    """
    Character goes to computer or phone to organise a hobby session.
    Surfaces hobby-compatible contacts so the LLM can decide who to invite.
    This is the 'browsing/outreach' step before plan_hobby_session.
    """
    from systems.hobbies import find_hobby_contacts, inject_organize_intention
    hobby_id = action.get("hobby_id") or action.get("args", {}).get("hobby_id")
    if not hobby_id:
        return
    contacts = find_hobby_contacts(c, world, hobby_id, max_results=8)
    chars    = world.get("characters", {})
    c.setdefault("hobby_contacts_found", {})[hobby_id] = [
        {"id": cid, "name": chars[cid]["name"]}
        for cid in contacts if cid in chars
    ]


def _route_plan_hobby_session(c, world, action):
    """
    Create a social event for a group hobby session.
    Guests who share the hobby are invited first; if location_type==home
    and the event is published, guests will be spawned as temporary NPCs.
    """
    from systems.hobbies import plan_hobby_session
    hobby_id = (
        action.get("hobby_id")
        or action.get("args", {}).get("hobby_id")
    )
    start_offset = int(
        action.get("start_offset_hours")
        or action.get("args", {}).get("start_offset_hours", 48)
    )
    if hobby_id:
        plan_hobby_session(c, world, hobby_id, start_offset_hours=start_offset)
