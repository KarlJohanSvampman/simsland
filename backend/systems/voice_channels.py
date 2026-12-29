"""
systems/voice_channels.py -- one live voice conversation at a time (the user, 2026-12-16: "we don't allow
conversations in person to take place at the same time as calls or texts do we?" -- they did: only the same pair was
checked, so someone could be on a call and in a conversation in the room at once).

  A CALL COMES IN while they're talking face to face (talk_scripts.initiate): they take it or let it ring out, by who's
    calling (their child, partner, boss, a parent ... a stranger) against what they're in the middle of (an argument
    with their partner holds them more than small talk). Taken: "Sorry, I have to take this" to whoever they were
    talking to, and that conversation ends -- a slight when the call wasn't worth it. Not taken: a missed call and a
    voicemail, "in the middle of something".
  ALREADY ON A CALL: a second caller gets the busy line (missed call); someone in the room who starts talking to them
    gets "hang on, I'm on the phone" and waits; and they can't start a conversation in the room themselves until they
    hang up (talk_scripts.start).
  TEXTING while talking face to face is allowed, but whoever they're talking to notices: a small slight
    (rude_to_text_now, action_router's text routes).
"""

import random
from systems.build_up import leans

LIVE = ("in_person", "call")

# how much a call from them pulls someone out of a conversation in the room (0..1)
CALLER_PULL = {"child": 0.85, "partner": 0.75, "boss": 0.65, "parent": 0.6, "family": 0.5, "friend": 0.35,
               "known": 0.2, "stranger": 0.08}
PARTNER_STATES = {"partner", "spouse", "dating", "married", "engaged", "girlfriend", "boyfriend"}


def _first(c):
    return (c or {}).get("first_name") or ((c or {}).get("name") or "someone").split(" ")[0]


def live_with(world, c, medium):
    """The live talk script c is in by that medium (with whom: entry["participants"]), or None."""
    from systems.talk_scripts import active_for
    for e in active_for(world, c.get("id")):
        if e.get("medium") == medium:
            return e
    return None


def other_in(entry, c):
    return next((p for p in (entry or {}).get("participants") or [] if p != c.get("id")), None)


def on_call(world, c, besides=None):
    """The call c is on with someone other than `besides`, or None."""
    e = live_with(world, c, "call")
    if e and besides and besides in (e.get("participants") or []):
        return None
    if e:
        return e
    act = c.get("activity") or {}
    if act.get("type") == "phone_call" and act.get("target_id") and act.get("target_id") != besides:
        return {"participants": [c.get("id"), act["target_id"]], "medium": "call", "_activity_only": True}
    return None


def talking_in_person(world, c, besides=None):
    e = live_with(world, c, "in_person")
    if e and besides and besides in (e.get("participants") or []):
        return None
    if e:
        return e
    # Not every conversation has a talk-script entry (for example during
    # fallback/legacy playback), but it still occupies the person's attention.
    for conv in (world.get("conversations") or {}).values():
        if not conv.get("active") or conv.get("medium", "in_person") != "in_person":
            continue
        if c.get("id") not in (conv.get("participants") or []):
            continue
        if besides and besides in (conv.get("participants") or []):
            continue
        return conv
    return None


def caller_kind(callee, caller_id, world):
    rel = (callee.get("relationships") or {}).get(caller_id) or {}
    kin = str(rel.get("kinship") or "")
    if kin == "parent":                                   # callee is the caller's parent: their child is calling
        return "child"
    if kin == "child":
        return "parent"
    if kin == "spouse" or str(rel.get("state") or "") in PARTNER_STATES or callee.get("partner_id") == caller_id:
        return "partner"
    if kin:
        return "family"
    if str(caller_id).startswith("npc_boss") or (callee.get("job") or {}).get("boss_id") == caller_id:
        return "boss"
    if str(rel.get("state") or "") in ("friend", "close_friend") and float(rel.get("friendship") or 0) >= 40:
        return "friend"
    if rel:
        return "known"
    return "stranger"


def takes_call(world, callee, caller, in_room, rng=random):
    """Pick up while talking to someone in the room? (bool, why)."""
    kind = caller_kind(callee, caller.get("id"), world)
    p = CALLER_PULL.get(kind, 0.2)
    conv = (world.get("conversations") or {}).get((in_room or {}).get("conv_id")) or {}
    if str(conv.get("conversation_type") or "") in ("argument", "confrontation", "apology", "confession", "breakup"):
        p *= 0.5                                          # in the middle of something that matters
    here = other_in(in_room, callee)
    here_kind = caller_kind(callee, here, world) if here else "stranger"
    if here_kind in ("partner", "child") and kind not in ("child", "partner", "boss"):
        p *= 0.7                                          # their partner or child is right there
    return leans(p), kind


def incoming_call(world, callee, caller, rng=random):
    """talk_scripts.initiate, before they pick up: True = goes on (they're free, or take it); False = not answered
    (the caller gets a missed call -- the excuse is in callee["_call_busy_excuse"])."""
    callee.pop("_call_busy_excuse", None)
    if on_call(world, callee, besides=caller.get("id")):
        callee["_call_busy_excuse"] = "already on another call"
        return False
    in_room = talking_in_person(world, callee, besides=caller.get("id"))
    if not in_room:
        return True
    take, kind = takes_call(world, callee, caller, in_room, rng)
    here = (world.get("characters") or {}).get(other_in(in_room, callee))
    if not take:
        callee["_call_busy_excuse"] = "in the middle of a conversation"
        _note(callee, f"Your phone rang -- {_first(caller)} -- but you were talking to {_first(here)} and let it ring.")
        return False
    # they take it: the conversation in the room ends, with a word to the one they were talking to
    try:
        from systems.incidental_speech import fire_incidental
        fire_incidental(callee, "inform", "Sorry -- I have to take this.", world, target_id=(here or {}).get("id"))
    except Exception:                                     # noqa: BLE001
        pass
    try:
        from systems.talk_scripts import _finish
        _finish(world, in_room, "took a call")
    except Exception as exc:                              # noqa: BLE001
        print(f"[voice_channels] ending the talk for a call: {exc!r}")
    if here:
        _note(here, f"{_first(callee)} took a call from {_first(caller)} in the middle of talking to you.")
        if kind in ("known", "stranger", "friend"):
            _slight(here, callee, 0.6, f"broke off talking to me to take a call from {_first(caller)}", world)
    return True


def blocks_in_person(world, a, b):
    """talk_scripts.start for a conversation in the room: None = fine, or the reason it can't start now (and the
    right people are told)."""
    if on_call(world, a, besides=b.get("id")):
        _note(a, f"You're on the phone -- finish the call before you start talking to {_first(b)}.")
        return "on a call"
    if on_call(world, b, besides=a.get("id")):
        try:
            from systems.incidental_speech import fire_incidental
            fire_incidental(b, "inform", "Hang on, I'm on the phone.", world, target_id=a.get("id"))
        except Exception:                                 # noqa: BLE001
            pass
        _note(a, f"{_first(b)} is on the phone -- wait till they hang up.")
        return "they're on a call"
    return None


def rude_to_text_now(world, c, about="texting"):
    """Texting or reading their phone while someone in the room is talking to them: allowed, but noticed."""
    e = talking_in_person(world, c)
    if not e:
        return None
    here = (world.get("characters") or {}).get(other_in(e, c))
    if not here:
        return None
    _slight(here, c, 0.3, f"was {about} on their phone while we were talking", world)
    return here


def _slight(who, by, size, what, world):
    """A small hit to how `who` sees `by`, and a memory of it."""
    try:
        from brain.relationships import ensure_relationship
        r = ensure_relationship(who, by.get("id"))
        r["respect"] = float(r.get("respect") or 0) - size
        r["friendship"] = float(r.get("friendship") or 0) - size * 0.5
    except Exception:                                     # noqa: BLE001
        pass
    try:
        from brain.memory import store_memory
        store_memory(who, f"{by.get('name')} {what}.", importance=0.3, tags=["slight", "phone"],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def _note(c, line):
    if c:
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
