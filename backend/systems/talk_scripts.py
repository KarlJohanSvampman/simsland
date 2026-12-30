"""
systems/talk_scripts.py -- conversations written as a whole, then played out line by line (the user, 2026-11-28):

    "I want the AI to generate the whole conversations once initiated, with both people's state of mind and interests,
    and their standing and reputation, and relationship ... both in person, over phone, and sms / apps / internet. The
    initiating party must get an initial response / acknowledgement, and if they're too busy or otherwise won't talk
    then don't generate any conversation. Each line is then assigned to a queue on each person involved and shown after
    a delay." -- and for texts and other messages "this delay ought to be random and sometimes longer; it should not
    block the sim from doing other things."

How it goes:

  1. Someone starts talking to someone (systems/action_router.py::apply_speech, or a call with nothing said yet:
     initiate()). Whether the other will talk at all is decided first, as before (systems/conversation_interest.py) --
     no, and there's no conversation: the usual excuse in person, a missed call / voicemail on the phone, a text left
     unanswered.
  2. Yes: the acknowledgement comes at once -- in person a quick "Yeah?" (start()), on the phone it rings first and
     then "Hello?"; a text has none, its answer comes when they check their phone. Meanwhile ONE model call
     (llm/talk_script.py, off the tick thread through systems/bg_llm) writes the rest of the conversation from
     everything about the two of them.
  3. Every line goes on its speaker's speech queue (systems/speech_queue.py) and is said in order, each after a delay:
     speaking time in person and on the phone; for texts and emails the time until the other person looks at their
     phone (random, sometimes long, longer while they're busy, never while they sleep) plus typing time. Nobody is held
     up meanwhile: they keep doing whatever they're doing. Each line said goes through everything a line does
     (deliver(): the conversation, memories, relationship, analysis -- cpl/adapters/line_effects.py).
  4. In person, if they're no longer within talking distance when a line is due, the rest is dropped and the
     conversation ends ("left"); a call drops if one of them falls asleep, goes off-grid or loses their phone. After the
     last line it ends ("finished") and is read as usual (agreements, topics, tags: social/discourse.py,
     systems/conversation_archive.py).
  5. If no usable script comes back (three tries, or too long), it carries on the old way: the next person is woken to
     answer for themselves.

While one runs, the two don't talk to each other on their own (apply_speech drops it: the script speaks for them), and
the old turn-taking -- the floor, CPL's turn requests and timeouts, the idle timer -- leaves it alone (conv["scripted"]).

Incoming calls ring, texts and emails wait unread, missed calls are left: c["phone_ringing"] and c["phone_alerts"]
(alert(), clear_alerts()) -- the view shows them above the person and plays a sound (frontend/src/main.js).

CONVERSATION_MODE=scripted (default) | turns (the old line-by-line way); a world can override it: world["conversation_mode"].
"""

import os
import random
import re

from core import scheduler as _scheduler

OWNER = "talk_scripts"
MODE = os.getenv("CONVERSATION_MODE", "scripted").lower()
SCRIPTED_MEDIUMS = ("in_person", "call", "text", "email")

MAX_ATTEMPTS = 3
WRITE_WAIT_TICKS = {"in_person": 420, "call": 420, "text": 3 * 3600, "email": 6 * 3600}
# One bubble at a time, BUBBLE_S seconds each (the user, 2026-12-03): spoken lines are this far apart, a bubble lasts
# exactly this long, and the talk activity (socialize, phone_call) lasts as long as the lines still to say -- it ended
# minutes after the conversation had (a fixed 15 sim-minutes).
BUBBLE_S = 14                      # twice as long as at first (the user, 2026-12-30)
TALK_ACTIVITIES = ("socialize", "phone_call", "speak")
LEAVE_GRACE = 2                    # a line due while they're out of earshot waits this many times (3 s each) first
COOLDOWN_TICKS = 120               # just finished talking: a new line to the same person isn't a new conversation yet
ALERTS_KEPT = 20
ALERT_TTL_TICKS = 6 * 3600


def enabled(world):
    m = (world or {}).get("conversation_mode") or MODE
    return m == "scripted"


def _scripts(world):
    return world.setdefault("talk_scripts", {})


def _stats(world):
    from core.records import record
    return record(world, "_talk_stats", started=0, written=0, lines=0, finished=0, cut_short=0, fell_back=0, declined=0)


def _first(c):
    return ((c or {}).get("name") or "someone").split(" ")[0]


def _dirty(world, *ids):
    """Sent to the view this tick (a character whose agent didn't run isn't otherwise)."""
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[i for i in ids if i])
    except Exception:                                     # noqa: BLE001
        pass


LIVE_MEDIUMS = ("in_person", "call")


def active_between(world, a_id, b_id, mediums=None):
    """The scripted conversation going on between them, if any (mediums: only those -- a call isn't blocked by a text
    thread that's still trickling in for hours, live 2026-12-15)."""
    for e in (world.get("talk_scripts") or {}).values():
        if set(e.get("participants") or []) == {a_id, b_id} and (mediums is None or e.get("medium") in mediums):
            return e
    return None


def active_for(world, char_id):
    return [e for e in (world.get("talk_scripts") or {}).values() if char_id in (e.get("participants") or [])]


def just_finished(world, a_id, b_id):
    t = ((world.get("_talk_recent") or {}).get("|".join(sorted([a_id, b_id]))))
    return t is not None and world.get("tick", 0) - t < COOLDOWN_TICKS


def holds(conv, world):
    """The old turn-taking leaves this conversation alone: it's being played out from a script."""
    return bool(conv and conv.get("scripted") and conv.get("id") in (world.get("talk_scripts") or {}))


# ── phone notifications ─────────────────────────────────────────────────────────────────────────────────────────────

def alert(world, c, kind, frm=None, text=None, conv_id=None):
    """Something on their phone wants attention: kind "call" | "text" | "email" | "missed_call" | "voicemail" |
    "notification"."""
    if not c:
        return None
    tick = world.get("tick", 0)
    a = {"id": f"al{tick}_{len(c.get('phone_alerts') or [])}", "kind": kind, "from": frm,
         "from_name": _first((world.get("characters") or {}).get(frm)) if frm else None,
         "text": str(text or "")[:140], "tick": tick, "conv_id": conv_id}
    alerts = c.setdefault("phone_alerts", [])
    alerts.append(a)
    del alerts[:-ALERTS_KEPT]
    _dirty(world, c.get("id"))
    return a


def clear_alerts(c, conv_id=None, kinds=None):
    if not c or not c.get("phone_alerts"):
        return
    c["phone_alerts"] = [a for a in c["phone_alerts"]
                         if not ((conv_id is None or a.get("conv_id") == conv_id) and (kinds is None or a.get("kind") in kinds))]


def seen_on_phone(world, c, email=False):
    """They looked at their phone (or email): missed calls, notifications and messages nobody's answering are seen. A
    message whose answer is being written stays until they answer it."""
    if not c or not c.get("phone_alerts"):
        return
    live = set((world.get("talk_scripts") or {}).keys())
    kinds = ("email",) if email else ("missed_call", "voicemail", "notification", "text")
    c["phone_alerts"] = [a for a in c["phone_alerts"] if not (a.get("kind") in kinds and a.get("conv_id") not in live)]


def expire_alerts(world, c):
    t = world.get("tick", 0)
    if c.get("phone_alerts"):
        c["phone_alerts"] = [a for a in c["phone_alerts"] if t - (a.get("tick") or t) < ALERT_TTL_TICKS]


# ── the first answer ────────────────────────────────────────────────────────────────────────────────────────────────

def _warmth(b, a_id):
    rel = (b.get("relationships") or {}).get(a_id) or {}
    n = lambda k: float(rel.get(k) or 0)
    return (n("friendship") + n("trust")) / 2 - (n("hostility") + n("resentment")) / 2


def _calls_them(world, b, a):
    """What b calls a: "Mom" / "Dad" for a kid's parent, else a's first name."""
    try:
        from systems.family_address import parents
        for pid, term, kind in parents(b, world):
            if pid == a.get("id") and term and not kind:
                return term
    except Exception:                                     # noqa: BLE001
        pass
    return _first(a)


_DOING = [(r"cook|bak|prepare_food|heat_meal", "cooking"), (r"eat|meal|snack", "eating"), (r"wash_dishes|dishwasher", "doing the dishes"),
          (r"clean|dust|vacuum|mop|tidy", "cleaning"), (r"laundry", "doing the laundry"), (r"homework", "doing my homework"),
          (r"work", "working"), (r"watch_tv|tv", "watching something"), (r"read", "reading"), (r"computer|laptop", "on the computer"),
          (r"phone|call|text", "on the phone"), (r"shower|bath", "in the bathroom"), (r"garden|plant", "in the garden"),
          (r"play|game|toy", "playing"), (r"exercise|workout|yoga", "working out"), (r"brush_teeth|wash_up|hygiene", "getting ready")]

ACK_REMEMBER = 6


def _doing(c):
    t = str((c.get("activity") or {}).get("type") or "")
    for pat, words in _DOING:
        if t and re.search(pat, t):
            return words
    return None


def ack_line(world, a, b, medium, engagement=None):
    """b's first answer to a, at once -- what the script is then written to follow. Picked from a broad set and never
    one of the last ACK_REMEMBER this person said (live 2026-12-04: "Mm? Go on, I'm a bit busy." nine times between
    the same two people); the busy ones say what they're busy with."""
    name = _calls_them(world, b, a)
    w = _warmth(b, a.get("id"))
    doing = _doing(b)
    busy = f"I'm {doing}" if doing else "I'm in the middle of something"
    if b.get("age_group") in ("child", "toddler"):        # a kid answers like a kid, busy or not
        options = ([f"Yeah, {name}?", "What?", f"{name}?", "Yeah?", "Huh?", "What is it?", "Mm?", f"What, {name}?"]
                   if medium != "call" else [f"Hi {name}!", "Hello?", f"{name}!"])
        if engagement == "engage_briefly" and medium != "call":
            options += ["I'm busy!", f"Wha-at? {busy}!", "Not now -- okay, what?"]
    elif engagement == "engage_briefly":                  # will talk, but not for long
        options = ([f"Hi {name} -- I can't talk long.", "Hello? I've only got a minute.", f"{name}, hi -- quickly, what's up?",
                    "Hey -- can it be quick?", f"Hi. {busy} -- what is it?"] if medium == "call" else
                   [f"Yeah? Make it quick -- {busy}.", f"{name}, I've only got a minute -- what is it?",
                    "Mm? Go on.", f"Hang on -- {busy}. What is it?", "Quickly, what's up?", f"Yes? {busy}.",
                    "Can it wait a sec? ...Okay, go on.", f"Mm-hm? {busy}, but go on.", "What is it? I'm a bit busy.",
                    f"Oh -- {name}. Make it quick?"])
    elif medium == "call":
        options = ([f"Hey {name}!", f"Hi {name}, what's up?", f"{name}! Hi!", "Hey, you!", f"Oh hi, {name} -- how are you?"]
                   if w >= 30 else [f"{name}. What is it?", "Yeah?", "What do you want?", f"...{name}."] if w <= -20 else
                   ["Hello?", f"Hi {name}.", f"Hi, {name} -- what's up?", "Hello, yes?"])
    else:
        options = ([f"Hey! What's up?", f"Oh, hi {name}!", f"Yeah, {name}?", "Hey you.", "Mm-hm? What's going on?",
                    "Oh -- hey. What's up?", "Hi! Everything okay?", f"{name}! What's up?"] if w >= 30 else
                   ["What?", "What is it?", "Yes?", "What now?", "Mm. What?", "Can I help you?", "...Yes?"] if w <= -20 else
                   ["Yeah?", f"Hi {name}.", "Hm?", "Oh, hey.", "What's up?", "Yes?", "Hey -- what's going on?", f"Oh -- hi, {name}."])
    try:                                                  # b was looking for a: glad they turned up / called
        from systems.house_search import looking_for
        if looking_for(b, world, a.get("id")):
            options = ([f"Oh good, {name} -- I was just trying to reach you!", f"{name}! I was trying to get hold of you.",
                        f"Hey {name}, finally!"] if medium == "call" else
                       [f"There you are, {name}!", f"Oh good -- {name}, I was looking for you.", "Finally! There you are.",
                        f"{name}! I've been looking all over for you.", "Ah, there you are."])
            b.pop("_house_search", None)
    except Exception:                                     # noqa: BLE001
        pass
    recent = b.get("_recent_acks") or []
    fresh = [o for o in options if o.lower() not in recent] or options
    line = random.choice(fresh)
    b["_recent_acks"] = (recent + [line.lower()])[-ACK_REMEMBER:]
    return line


# ── starting ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _clean_answer(text):
    t = re.sub(r"^\s*(REASON|ANSWER|REPLY)\s*:\s*", "", str(text or ""), flags=re.I).strip().strip('"').strip()
    return t[:300] or "Yeah?"


def _place(world, a):
    try:
        from systems.room_assignment import room_at
        r = room_at(world, a.get("x", 0), a.get("y", 0))
        return re.sub(r"[\s_]*\d+$", "", str(r).split(":")[-1]).replace("_", " ") if r else "outside"   # "kitchen_0"
    except Exception:                                     # noqa: BLE001
        return None


def _occupy_talk(world, c, other, activity, expected_ticks):
    try:
        from systems.action_router import _scaffold
        from systems.occupancy import occupy
        act = c.get("activity") or {}
        if act.get("type") in ("socialize", "speak", "phone_call") and act.get("target_id") == other["id"]:
            return
        c["activity"] = occupy(c, world, _scaffold(c, world, activity, target_id=other["id"], interaction=activity,
                                                   duration=expected_ticks))
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_scripts] occupy {activity}: {exc!r}")


def start(world, conv, a, b, medium, opener=None, engagement=None, opener_said=True, first_answer=None,
          opener_act=None, opener_topic=None, talk=None):
    """a started a conversation with b and b will talk: b's first answer, and the rest is written. Returns the entry.
    first_answer: b's own answer to what a said, when there is one (systems/conversation_interest.py::check_and_answer)
    -- otherwise a stock one (ack_line), which only fits a greeting or a call being picked up."""
    have = active_between(world, a["id"], b["id"], LIVE_MEDIUMS if medium in LIVE_MEDIUMS else (medium,))
    if have:
        return have
    # Do not let a scripted route bypass the same child/adult boundary used by
    # direct speech and phone/text actions.
    from systems.child_adult_contact import reject as _reject_child_contact
    if _reject_child_contact(a, b, world, medium):
        return None
    if medium == "in_person":
        # on the phone (either of them, with someone else): no conversation in the room till they hang up
        from systems.voice_channels import blocks_in_person
        if blocks_in_person(world, a, b):
            return None
    try:
        from systems import contact_attempts as _tries     # they're talking: nobody is waiting on an answer any more
        _tries.answered(world, a["id"], b["id"])
    except Exception:                                     # noqa: BLE001
        pass
    if medium not in ("call", "text", "email"):           # (a call / text was counted when placed: initiate)
        try:
            from systems.pestering import note as _pester  # coming at them again and again: it boils over
            _pester(world, a, b, "starting another conversation")
        except Exception:                                 # noqa: BLE001
            pass
    from llm.talk_script import build_request
    tick = world.get("tick", 0)
    ack = None
    if medium == "call":
        ack = ack_line(world, a, b, medium, engagement)                # picking up: "Hello?"
    elif first_answer:
        ack = _clean_answer(first_answer)                              # their own answer to what was said
    elif medium == "in_person":
        ack = ack_line(world, a, b, medium, engagement)
    entry = {"conv_id": conv["id"], "medium": medium, "participants": [a["id"], b["id"]], "a": a["id"], "b": b["id"],
             "status": "writing", "attempt": 0, "requested_tick": tick, "engagement": engagement,
             "next_seq": 0, "next_due": None, "read_due": None, "last_tick": tick, "total": None, "waits": 0,
             "opener": opener, "ack": ack}
    entry["req"] = build_request(world, a, b, medium, opener, ack, engagement, _place(world, a) if medium == "in_person" else None,
                                 opener_act=opener_act, opener_topic=opener_topic, talk=talk)
    if talk:
        conv["talk"] = talk                               # its category and topic (systems/topic_lists.py)
    _scripts(world)[conv["id"]] = entry
    conv["scripted"] = True
    req = entry["req"]
    if req.get("a_plan") or req.get("topic"):
        # why each of them is in it, what it's about, how deep -- kept with the conversation (the doc's "plan")
        conv["plan"] = {"speaker": dict(req.get("a_plan") or {}, id=a["id"]),
                        "listener": dict(req.get("b_plan") or {}, id=b["id"]),
                        "topic": req.get("topic"), "depth": {"target": req.get("depth")}, "moves_used": []}
    _stats(world)["started"] += 1
    from systems import speech_queue as Q
    seq = 0
    if medium == "call":
        b["phone_ringing"] = {"from": a["id"], "from_name": _first(a), "since_tick": tick, "conv_id": conv["id"]}
        Q.push(world, b["id"], conv["id"], seq, a["id"], ack, "greet", medium, kind="ack")
        entry["next_due"] = tick + random.randint(4, 14)               # it rings first
        seq += 1
        if opener and not opener_said:                                 # what the caller says once it's picked up
            Q.push(world, a["id"], conv["id"], seq, b["id"], opener, "smalltalk", medium)
            seq += 1
        _occupy_talk(world, a, b, "phone_call", 900)
    elif medium == "in_person":
        Q.push(world, b["id"], conv["id"], seq, a["id"], ack, "greet", medium, kind="ack")
        entry["next_due"] = tick + random.randint(1, 3)
        seq += 1
        _occupy_talk(world, a, b, "socialize", 900)
        _occupy_talk(world, b, a, "socialize", 900)
    else:                                                              # a text / email: waits until they look
        alert(world, b, "email" if medium == "email" else "text", a["id"], opener, conv["id"])
        if ack:                                                        # their first answer, when they look
            Q.push(world, b["id"], conv["id"], seq, a["id"], ack, "answer", medium, kind="ack")
            seq += 1
            entry["next_seq"] = 0
            _schedule_next(world, entry)
    entry["queued"] = seq
    _dirty(world, a["id"], b["id"])
    _submit(entry)
    return entry


def initiate(world, a, b, medium="call"):
    """A call with nothing said yet (systems/action_router.py::_route_phone_call): will they pick up? Then as start(),
    with the caller's own first words written too. Returns the entry, or None (no answer: a missed call)."""
    if active_between(world, a["id"], b["id"], LIVE_MEDIUMS if medium in LIVE_MEDIUMS else (medium,)):
        return None
    from systems import contact_attempts as _tries      # tried them a few times already: leave it a while
    if not _tries.allowed(world, a, b):
        return None
    _tries.note(world, a, b, medium)
    try:
        from systems.pestering import note as _pester     # rung / texted again and again by the same one
        _pester(world, a, b, "calling" if medium == "call" else "texting")
    except Exception:                                     # noqa: BLE001
        pass
    from brain.conversations import get_or_create_conversation
    from cpl import participants as _parts
    if medium == "call" and not _parts.channel_open(world, b, "call"):
        _missed(world, a, b, None, medium)
        return None
    if medium == "call":
        # one live voice conversation at a time (systems/voice_channels.py): on another call -> busy; talking to
        # someone in the room -> take it (that talk ends) or let it ring out
        from systems.voice_channels import incoming_call
        if not incoming_call(world, b, a):
            _missed(world, a, b, b.pop("_call_busy_excuse", None), medium)
            return None
    from systems.conversation_interest import check_conversation_interest
    accepted, engagement, excuse = check_conversation_interest(b, world, "general", a["id"], medium=medium)
    if not accepted:
        _missed(world, a, b, excuse, medium)
        _stats(world)["declined"] += 1
        return None
    conv = get_or_create_conversation(world, [a["id"], b["id"]], topic="general", medium=medium)
    talk = None
    try:                                                  # what they're calling about, from their list
        from systems import topic_lists as TL
        talk = TL.for_call(a, b, world)
        if talk and talk.pop("common", None):
            TL.common_interest(a, b, world, talk["category"])
        elif talk and talk.get("declined"):
            engagement = "engage_briefly"
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_scripts] topic list: {exc!r}")
    return start(world, conv, a, b, medium, opener=None, engagement=engagement, talk=talk)


def _missed(world, a, b, excuse, medium="call"):
    """No answer. A call leaves a voicemail -- who and why the first time, a short "me again" after that. A text that
    isn't taken up still arrives: it sits unanswered on their phone (it used to leave a "voicemail")."""
    from systems import voicemail             # who called and why, not an empty message (systems/voicemail.py)
    from systems import contact_attempts as _tries
    n = _tries.unanswered(a, b["id"])
    if medium in ("text", "email"):
        from systems.inbox import record
        body = _tries.follow_up(a, b, n, medium) if n >= 2 else voicemail.purpose(world, a, b)
        record(world, a, medium, "out", b["id"], body, note="no reply yet")
        record(world, b, medium, "in", a["id"], body)
        try:
            alert(world, b, "message", a["id"], body)
        except Exception:                                 # noqa: BLE001
            pass
        try:
            from brain.memory import store_memory
            store_memory(a, f"I texted {b.get('name') or 'them'}: \"{body}\" -- no reply yet", importance=0.25,
                         tags=["phone", "text"], people=[b["id"]], tick=world.get("tick", 0), source="internal")
        except Exception:                                 # noqa: BLE001
            pass
        return
    voicemail.leave(world, a, b, excuse=excuse, follow_up=(_tries.follow_up(a, b, n, "call") if n >= 2 else None))


def _submit(entry):
    from systems import bg_llm
    from llm.talk_script import write
    entry["req"]["attempt"] = entry["attempt"]
    bg_llm.submit(f"talk:{entry['conv_id']}:{entry['attempt']}", write, entry["req"])


# ── the script comes back ───────────────────────────────────────────────────────────────────────────────────────────

def _collect(world, entry):
    from systems import bg_llm
    from systems import speech_queue as Q
    key = f"talk:{entry['conv_id']}:{entry['attempt']}"
    _submit(entry)                                        # no-op while it's running; re-sent after a restart
    ready, lines = bg_llm.take(key)
    if not ready:
        if world.get("tick", 0) - entry["requested_tick"] > WRITE_WAIT_TICKS.get(entry["medium"], 240):
            _fall_back(world, entry, "took too long")
        return
    if not lines:
        entry["attempt"] += 1
        if entry["attempt"] >= MAX_ATTEMPTS:
            _fall_back(world, entry, "nothing usable")
        return
    ids = {"a": entry["a"], "b": entry["b"]}
    seq = entry.get("queued", 0)
    conv = (world.get("conversations") or {}).get(entry["conv_id"])
    if conv is not None and isinstance(conv.get("plan"), dict):
        conv["plan"]["moves_used"] = [{"seq": seq + i, "speaker": ids.get(ln.get("speaker")), "move": ln.get("move"),
                                       "act": ln.get("act")} for i, ln in enumerate(lines)]
    for ln in lines:
        speaker = ids.get(ln.get("speaker")) or entry["a"]
        other = entry["b"] if speaker == entry["a"] else entry["a"]
        Q.push(world, speaker, entry["conv_id"], seq, other, ln.get("line") or "...", ln.get("act") or "smalltalk",
               entry["medium"])
        seq += 1
    entry["total"] = seq
    entry["status"] = "playing"
    pick = next((ln.get("topic_pick") for ln in lines if ln.get("topic_pick")), None)
    if pick and conv is not None:
        from systems.topic_lists import picked
        picked(world, conv, pick)
    mc = next((ln.get("misconception") for ln in lines if ln.get("misconception") is not None), None)
    if mc is not None and (entry.get("req") or {}).get("misunderstanding"):
        try:                                              # what one of them still wrongly believes (misunderstanding.py)
            from systems.misunderstanding import record
            record(world, entry["req"]["misunderstanding"], mc)
        except Exception as exc:                          # noqa: BLE001
            print(f"[talk_scripts] misconception: {exc!r}")
    _stats(world)["written"] += 1
    if entry.get("next_due") is None:
        _schedule_next(world, entry)
    fit_talk_activity(world, entry)                       # now it's known how long it will take


LET_GO = {"warm": [("Never mind -- it can wait. We'll talk later.", "Okay. Later, then."), ("You know what, let's do this another time.", "Sure."),
                   ("It's nothing that can't wait. Go on with what you were doing.", "All right. Thanks."),
                   ("I've lost my thread. I'll find you when I remember.", "Ha -- okay.")],
          "cool": [("Forget it. Another time.", "Fine."), ("Never mind.", "Okay..."), ("Doesn't matter. Later.", "If you say so.")]}


def _let_go(world, entry, why):
    """The rest was never written, and the other one has answered: the one who started it says so and leaves it, rather than standing
    there without a word (live 2026-12-29: "Can it wait a sec? ...Okay, go on." -- and nothing). What they wanted is still unsaid, so it
    can come up again."""
    from systems import speech_queue as Q
    if entry["medium"] not in ("in_person", "call") or entry["status"] != "writing":
        return False
    conv = (world.get("conversations") or {}).get(entry["conv_id"])
    a, b = ((world.get("characters") or {}).get(entry[k]) for k in ("a", "b"))
    if not conv or not conv.get("active") or not a or not b:
        return False
    print(f"[talk_scripts] {entry['conv_id']}: no script ({why}); they leave it for now")
    _stats(world)["let_go"] = _stats(world).get("let_go", 0) + 1
    if isinstance(conv.get("plan"), dict):
        conv["plan"]["closed"] = True
    bye, answer = random.choice(LET_GO["warm" if _warmth(a, b["id"]) > -20 else "cool"])
    seq = entry.get("queued", 0)
    Q.push(world, a["id"], entry["conv_id"], seq, b["id"], bye, "dismissive", entry["medium"])
    Q.push(world, b["id"], entry["conv_id"], seq + 1, a["id"], answer, "agree", entry["medium"])
    entry["queued"] = entry["total"] = seq + 2
    entry["status"] = "playing"
    if entry.get("next_due") is None:
        _schedule_next(world, entry)
    fit_talk_activity(world, entry)
    return True


def _fall_back(world, entry, why):
    """No script. Face to face or on the phone, whoever started it lets it go for now; otherwise the conversation carries on the old
    way -- whoever's turn it is is woken to answer for themselves."""
    from systems import speech_queue as Q
    if _let_go(world, entry, why):
        return
    print(f"[talk_scripts] {entry['conv_id']}: no script ({why}); carrying on line by line")
    _stats(world)["fell_back"] += 1
    conv = (world.get("conversations") or {}).get(entry["conv_id"])
    _scripts(world).pop(entry["conv_id"], None)
    Q.drop_conversation(world, entry["conv_id"])
    chars = world.get("characters") or {}
    for pid in entry["participants"]:
        (chars.get(pid) or {}).pop("phone_ringing", None)
    if not conv or not conv.get("active"):
        return
    conv["scripted"] = False
    hist = conv.get("history") or []
    if not hist:
        return
    last = hist[-1]
    listener = next((p for p in entry["participants"] if p != last.get("speaker")), None)
    speaker = chars.get(last.get("speaker"))
    if listener and speaker:
        from core.event_bus import emit
        emit("heard_speech", {"listener_id": listener, "speaker_id": speaker["id"],
                              "speaker_name": speaker.get("name") or speaker["id"], "utterance": last.get("utterance")})


# ── timing ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _words(text):
    return len(str(text or "").split())


def speak_delay(prev_text):
    """In person / on the phone: the time the last line took to say, and a breath."""
    return max(2, int(1.0 + 0.35 * _words(prev_text) + random.uniform(0, 1.5)))


def check_delay(world, reader, medium):
    """Texts / emails: how long until they look at it -- random, sometimes long, longer while they're busy."""
    r = random.random()
    if medium == "email":
        minutes = (random.uniform(10, 60) if r < 0.4 else random.uniform(60, 240) if r < 0.8 else random.uniform(240, 720))
    else:
        minutes = (random.uniform(0.3, 4) if r < 0.55 else random.uniform(4, 20) if r < 0.8 else
                   random.uniform(20, 90) if r < 0.95 else random.uniform(90, 300))
    act = ((reader or {}).get("activity") or {}).get("type") or ""
    if (reader or {}).get("off_grid") or act in ("work", "work_shift", "school", "attend_school", "exercise", "shower"):
        minutes *= 2
    return int(minutes * 60)


def type_delay(text, medium):
    if medium == "email":
        return int(60 + 4 * _words(text) + random.uniform(0, 120))
    return int(5 + 1.5 * _words(text) + random.uniform(0, 20))


def _schedule_next(world, entry):
    """When the next line is said, from the one just said."""
    from systems import speech_queue as Q
    item = Q.find(world, entry["conv_id"], entry["next_seq"])
    if item is None:
        entry["next_due"] = None
        return
    tick = world.get("tick", 0)
    medium = entry["medium"]
    conv = (world.get("conversations") or {}).get(entry["conv_id"]) or {}
    hist = conv.get("history") or []
    prev = hist[-1] if hist else {}
    if medium in ("text", "email"):
        reply = prev.get("speaker") != item["speaker"]
        reader = (world.get("characters") or {}).get(item["speaker"])
        if reply:
            entry["read_due"] = tick + check_delay(world, reader, medium)
            entry["next_due"] = entry["read_due"] + type_delay(item["text"], medium)
        else:                                             # another one straight after their own
            entry["read_due"] = None
            entry["next_due"] = tick + type_delay(item["text"], medium) // 2
    else:
        entry["next_due"] = tick + BUBBLE_S


def _talk_activities(world, entry):
    """The talk activity (socialize, phone_call) each of them has toward the other, if any."""
    chars = world.get("characters") or {}
    a, b = chars.get(entry.get("a")), chars.get(entry.get("b"))
    out = []
    for me, other in ((a, b), (b, a)):
        if not me or not other:
            continue
        act = me.get("activity") or {}
        if act.get("type") in TALK_ACTIVITIES and act.get("target_id") in (other["id"], None) \
                and act.get("phase", "using") == "using":
            out.append((me, act))
    return out


def fit_talk_activity(world, entry):
    """Their talk activities end when the last line still to say has had its bubble: now + the lines left x BUBBLE_S.
    While the script is still being written, nothing is shortened (it's unknown how long it will be)."""
    if entry.get("medium") not in ("in_person", "call") or entry.get("status") != "playing":
        return
    from systems import speech_queue as Q
    tick = world.get("tick", 0)
    left = Q.count(world, entry["conv_id"])
    first = entry.get("next_due") if entry.get("next_due") is not None else tick
    end = max(tick, first) + left * BUBBLE_S if left else tick + BUBBLE_S
    for me, act in _talk_activities(world, entry):
        act["duration"] = max(1, end - int(act.get("phase_started_tick") or tick))
        _dirty(world, me.get("id"))


def end_talk_activity(world, entry):
    """The conversation is over (said to the end, or cut short): their talk activities end at the next tick."""
    tick = world.get("tick", 0)
    for me, act in _talk_activities(world, entry):
        act["duration"] = max(0, tick - int(act.get("phase_started_tick") or tick))
        _dirty(world, me.get("id"))


# ── playing it out ──────────────────────────────────────────────────────────────────────────────────────────────────

def _gone(c):
    return (c is None or c.get("alive") is False or c.get("off_grid") or c.get("jailed")
            or (c.get("activity") or {}).get("type") == "sleep")


def _can_still_talk(world, entry, speaker, listener):
    """'ok' | 'wait' | 'left' | 'dropped'."""
    medium = entry["medium"]
    if medium == "in_person":
        if _gone(speaker) or _gone(listener):
            return "left"
        try:
            from systems.conversation_reach import check_pair
            if not check_pair(world, speaker, listener).get("heard"):
                return "wait" if entry["waits"] < LEAVE_GRACE else "left"
        except Exception:                                 # noqa: BLE001
            pass
        return "ok"
    if medium == "call":
        if _gone(speaker) or _gone(listener):
            return "dropped"
        return "ok"
    # texts / emails: asleep -> later
    if (speaker.get("activity") or {}).get("type") == "sleep":
        return "wait"
    return "ok"


def say(world, entry, item, conv, speaker, listener):
    """One line said: through the conversation and everything a delivered line does (cpl/adapters/line_effects.py)."""
    from brain.conversations import add_message
    tick = world.get("tick", 0)
    medium = entry["medium"]
    text, act = item["text"], item.get("act") or "smalltalk"
    topic = conv.get("topic") or "general"
    if medium in ("in_person", "call"):
        speaker["current_speech"] = {"utterance": text, "speech_act": act, "topic": topic, "target": listener["id"],
                                     "volume": "medium", "medium": medium,
                                     "expires_at_tick": tick + BUBBLE_S}          # gone as the next one appears
    log = speaker.setdefault("speech_log", [])
    log.append({"tick": tick, "utterance": text, "target": listener["id"]})
    del log[:-20]
    from core.event_bus import emit
    emit("speech_spoken", {"character_id": speaker["id"], "utterance": text, "target_id": listener["id"],
                           "speech_act": act, "x": speaker.get("x"), "y": speaker.get("y"),
                           "building_id": speaker.get("building_id"), "medium": medium, "scripted": True})
    add_message(world, conv, speaker["id"], text, act, topic, tick)
    hist = conv.get("history") or []
    if hist and hist[-1].get("speaker") == speaker["id"]:
        hist[-1]["scripted"] = True
        hist[-1]["medium"] = medium
    try:
        from systems.catch_up import on_line as _catch_up_line
        _catch_up_line(world, speaker, listener, topic=None, act=None)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_scripts] catch-up: {exc!r}")
    if medium in ("text", "email"):                      # on both message stores already (brain/conversations.py)
        alert(world, listener, medium, speaker["id"], text, conv["id"])
    import cpl.adapters.line_effects  # noqa: F401 -- registers them
    from cpl.adapters.events import deliver
    deliver(world, {"speaker": speaker, "listener": listener, "conv": conv, "utterance": text, "speech_act": act,
                    "topic": topic, "tick": tick, "medium": medium, "volume": "medium",
                    "speech": {"utterance": text, "speech_act": act, "topic": topic, "medium": medium, "scripted": True},
                    "conversation_type": conv.get("conversation_type"), "target_id": listener["id"]})
    _stats(world)["lines"] += 1
    _dirty(world, speaker["id"], listener["id"])


def _finish(world, entry, reason):
    from systems import speech_queue as Q
    end_talk_activity(world, entry)                       # the conversation's over: so is the socialize / call
    dropped = Q.drop_conversation(world, entry["conv_id"])
    _scripts(world).pop(entry["conv_id"], None)
    st = _stats(world)
    st["cut_short" if dropped else "finished"] += 1
    chars = world.get("characters") or {}
    world.setdefault("_talk_recent", {})["|".join(sorted(entry["participants"]))] = world.get("tick", 0)
    _dirty(world, *entry["participants"])
    for pid in entry["participants"]:
        c = chars.get(pid)
        if not c:
            continue
        c.pop("phone_ringing", None)
        act = c.get("activity") or {}
        if entry["medium"] == "call" and act.get("type") == "phone_call" and act.get("target_id") in entry["participants"]:
            c["activity"] = None
    conv = (world.get("conversations") or {}).get(entry["conv_id"])
    if conv is not None:
        conv["script_end"] = {"reason": reason, "lines": entry.get("next_seq", 0), "dropped": dropped}
        _close_plan(world, conv, entry, chars)
        if conv.get("active"):
            from systems.conversation_outcome import end
            end(world, conv, reason)


def _close_plan(world, conv, entry, chars):
    """The conversation served their intentions and touched its topic: the intentions are mostly spent (unless what
    someone wanted was refused or brushed off), the pair won't come back to the topic before its cooldown, and the
    moves said have their effect (systems/conversation_motivation.py, conversation_topics.py,
    conversation_consequences.py)."""
    plan = conv.get("plan")
    if not isinstance(plan, dict) or plan.get("closed") or not entry.get("next_seq"):
        return
    plan["closed"] = True                                 # once: here, or from the archive if it ended another way
    a, b = chars.get(entry["a"]), chars.get(entry["b"])
    said = [m for m in plan.get("moves_used") or [] if (m.get("seq") or 0) < entry["next_seq"]]
    plan["moves_used"] = said
    try:
        from systems.conversation_motivation import acted_on
        from systems.conversation_topics import note_talked
        from systems.conversation_consequences import wanted_met
        topic_id = (plan.get("topic") or {}).get("id")
        for me, other, side in ((a, b, "speaker"), (b, a, "listener")):
            if not me or not other:
                continue
            want = (plan.get(side) or {}).get("intention")
            if want and not (plan.get(side) or {}).get("default") and wanted_met(said, me["id"], other["id"]):
                acted_on(me, world, want, other["id"])
            if topic_id:
                note_talked(me, other["id"], topic_id, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_scripts] plan: {exc!r}")
    try:
        from systems.conversation_consequences import from_moves
        plan["consequences"] = from_moves(world, conv, a, b, said)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_scripts] consequences: {exc!r}")


def close_plan_for(world, conv):
    """The conversation ended some other way than its script running out (systems/conversation_archive.py calls this
    before archiving it): close its plan now, from what was said so far."""
    entry = _scripts(world).get(conv.get("id"))
    if entry:
        _close_plan(world, conv, entry, world.get("characters") or {})


def _step(world, entry):
    from systems import speech_queue as Q
    tick = world.get("tick", 0)
    chars = world.get("characters") or {}
    conv = (world.get("conversations") or {}).get(entry["conv_id"])
    if not conv or not conv.get("active"):
        Q.drop_conversation(world, entry["conv_id"])
        end_talk_activity(world, entry)
        _scripts(world).pop(entry["conv_id"], None)
        # ended from outside the script: they have still just talked, so the cooldown applies (as in _finish)
        world.setdefault("_talk_recent", {})["|".join(sorted(entry["participants"]))] = world.get("tick", 0)
        return
    if entry.get("read_due") is not None and tick >= entry["read_due"]:
        reader = chars.get((Q.find(world, entry["conv_id"], entry["next_seq"]) or {}).get("speaker"))
        clear_alerts(reader, conv_id=entry["conv_id"])    # they've looked at it
        _dirty(world, (reader or {}).get("id"))
        entry["read_due"] = None
    if entry.get("next_due") is None and entry["status"] == "playing" and Q.find(world, entry["conv_id"], entry["next_seq"]):
        _schedule_next(world, entry)                      # written, but something went wrong before its first line was timed
    if entry.get("next_due") is None or tick < entry["next_due"]:
        return
    item = Q.find(world, entry["conv_id"], entry["next_seq"])
    if item is None:
        if entry["status"] == "playing":
            _finish(world, entry, "finished")
        return                                            # still being written
    speaker, listener = chars.get(item["speaker"]), chars.get(item["to"])
    if not speaker or not listener:
        _finish(world, entry, "participant_gone")
        return
    ok = _can_still_talk(world, entry, speaker, listener)
    if ok == "wait":
        entry["waits"] += 1
        entry["next_due"] = tick + (3 if entry["medium"] == "in_person" else 600)
        return
    if ok in ("left", "dropped"):
        _finish(world, entry, "left" if ok == "left" else "call_dropped")
        return
    entry["waits"] = 0
    if item.get("kind") == "ack" and entry["medium"] == "call":
        speaker.pop("phone_ringing", None)               # picked up
        _occupy_talk(world, speaker, listener, "phone_call", 900)
    Q.remove(world, item)
    say(world, entry, item, conv, speaker, listener)
    if entry["medium"] in ("text", "email"):
        clear_alerts(speaker, conv_id=entry["conv_id"])  # answering means they've read it
    entry["next_seq"] += 1
    entry["last_tick"] = tick
    entry["next_due"] = None
    _schedule_next(world, entry)
    if entry.get("next_due") is None and entry["status"] == "playing" and Q.count(world, entry["conv_id"]) == 0:
        _finish(world, entry, "finished")
        return
    fit_talk_activity(world, entry)


def tick(world, timer_entry=None):
    """Every couple of seconds: scripts collected, due lines said."""
    for c in (world.get("characters") or {}).values():
        if c.get("phone_alerts"):
            expire_alerts(world, c)
    scripts = world.get("talk_scripts")
    if not scripts:
        return
    for conv_id in list(scripts):
        entry = scripts.get(conv_id)
        if not entry:
            continue
        try:
            if entry["status"] == "writing":
                _collect(world, entry)
            if conv_id in scripts:
                _step(world, entry)
        except Exception as exc:                          # noqa: BLE001
            import traceback
            traceback.print_exc()
            print(f"[talk_scripts] {conv_id}: {exc!r}")


_scheduler.register_recurring(OWNER, tick, 2, offset=1)
