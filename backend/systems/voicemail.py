"""
systems/voicemail.py -- a call nobody picks up leaves a voicemail that says who called and what about.

Every unanswered call (phone off or flat, in a meeting, or the person chose not to pick up -- that choice is the AI's,
systems/conversation_interest.py) comes here. Before, the voicemail held only the caller's first line ("Hi!"), or
nothing at all (systems/talk_scripts.py::initiate), and sat in an inbox nothing read.

Now one message, in the caller's voice: "Hi Rachel, it's Daniel. I wanted to talk about the dishes. Call me back when you
get this." It goes:
  - into the callee's inbox (systems/inbox.py, kind "voicemail") and onto their phone (a missed-call alert);
  - into what they know (staged knowledge, and a memory), so the next time they think they know who called and why;
  - as a reason to call back: a conversation intention toward the caller (systems/conversation_motivation.py);
and the caller remembers leaving it.
"""

import re

_GREETING = re.compile(r"^\s*(hi|hey|hello|hiya|yo|heya|good (morning|afternoon|evening))\b[\s,!.\w']{0,24}[.!?]?\s*$", re.I)

# what a conversation intention toward them says, as a reason on a voicemail
_PURPOSE = {
    "catch_up": "Just calling to catch up",
    "reconnect": "It's been a while -- I wanted to hear how you're doing",
    "resolve_tension": "I wanted to talk about {subject}",
    "make_amends": "I wanted to say sorry about {subject}",
    "seek_reassurance": "I could really use a chat",
    "seek_companionship": "I wanted to see if you're free to hang out",
    "share_excitement": "I've got some news I want to tell you",
    "gossip": "You won't believe what I heard",
    "ask_for_help": "I need a favour",
    "flirt": "I was thinking about you",
    "bond": "I just wanted to hear your voice",
}


def _first(c):
    return str((c or {}).get("first_name") or (c or {}).get("name") or "someone").split(" ")[0]


def _sentence(s):
    s = " ".join(str(s or "").split()).strip()
    if not s:
        return ""
    s = s[0].upper() + s[1:]
    return s if s[-1] in ".!?" else s + "."


def purpose(world, caller, callee, said=None, topic=None):
    """What the caller is calling about, as they'd say it on a voicemail."""
    s = " ".join(str(said or "").split())
    if s and not _GREETING.match(s):
        return _sentence(s)
    for i in caller.get("social_intentions") or []:                      # what they meant to bring up with them
        if i.get("target_id") == callee.get("id") and i.get("intention") in _PURPOSE:
            subj = i.get("subject") or i.get("topic") or "what happened"
            return _sentence(_PURPOSE[i["intention"]].format(subject=str(subj).replace("_", " ")))
    if topic and str(topic) not in ("general", "smalltalk", "small talk"):
        return _sentence(f"I wanted to talk to you about {str(topic).replace('_', ' ')}")
    return "Just calling to see how you're doing."


def compose(world, caller, callee, said=None, topic=None, business=None):
    what = _sentence(business) if business else purpose(world, caller, callee, said, topic)
    return f"Hi {_first(callee)}, it's {_first(caller)}. {what} Call me back when you get this."


def leave(world, caller, callee, said=None, topic=None, business=None, excuse=None, callback=True, follow_up=None):
    """The call went unanswered: leave the voicemail (see the module docstring). Returns the message text.
    follow_up: the 2nd or later try in a row (systems/contact_attempts.py) -- a short "me again", not the whole message."""
    if not caller or not callee:
        return None
    tick = world.get("tick", 0)
    text = follow_up or compose(world, caller, callee, said, topic, business)
    from systems.inbox import get_character_inbox, add_message
    add_message(get_character_inbox(callee), "voicemail", caller["id"], callee["id"], text, tick,
                metadata={"topic": topic, "missed_call": True, "decline_reason": excuse,
                          "from_name": caller.get("name") or _first(caller)})
    try:                                                  # the caller's side, on their message store too
        from systems.inbox import record
        record(world, caller, "voicemail", "out", callee["id"], text, tick, note="no answer")
    except Exception:                                    # noqa: BLE001
        pass

    try:
        from systems import talk_scripts
        talk_scripts.alert(world, callee, "missed_call", caller["id"], text)
    except Exception:                                    # noqa: BLE001
        pass
    who = caller.get("name") or _first(caller)
    callee.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"Missed call from {who} -- they left a voicemail: \"{text}\"")
    try:
        from brain.memory import store_memory
        store_memory(callee, f"{who} called and left a voicemail: \"{text}\"", importance=0.4,
                     tags=["phone", "voicemail"], people=[caller["id"]], tick=tick, source="phone")
        store_memory(caller, f"I called {callee.get('name') or _first(callee)}, no answer -- I left a voicemail: \"{text}\"",
                     importance=0.3, tags=["phone", "voicemail"], people=[callee["id"]], tick=tick, source="internal")
    except Exception:                                    # noqa: BLE001
        pass
    if callback and not caller.get("is_workplace_npc") and not caller.get("npc"):
        try:
            from systems.conversation_motivation import raise_intention
            raise_intention(callee, world, "catch_up", caller["id"], 0.45,
                            f"{who} left you a voicemail: {text}", subject="their voicemail")
        except Exception:                                # noqa: BLE001
            pass
    return text
