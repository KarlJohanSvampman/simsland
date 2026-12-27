"""
systems/spying.py -- spying on and eavesdropping on someone (the user, 2026-12-15: "I want to add spy as an activity that
takes a target that is another sim and for the duration of the activity, say that it goes on as long as the sim can
remain hidden and the target is within sight and no more than a few meters away, for the duration they will add what they
saw the other do and what they heard them say, anyone using their phone in this time and make it a probability check for
whether the spy caught the code").

  spy        watching from out of sight: what the target does (and who's with them), what they say and what's said to
             them, and -- when they use their phone -- a chance of catching the passcode. Needs the target in sight,
             within SPY_RANGE tiles, in the same building (or both outdoors).
  eavesdrop  listening only: what the target says and what's said to them, within EAVESDROP_RANGE tiles in the same
             building -- through a doorway or a wall is fine.

Both run as an activity ("spy" / "eavesdrop", target_id = the target) and write a protocol (systems/intel.py). They go on
until the target is out of range, the spy is spotted (a roll each sweep -- closer, a watchful target, a clumsy spy make it
likelier), or MAX_S. Spotted: the target knows, trusts them less and is woken to react; the spy remembers being seen.
"""

import random

from core import scheduler

OWNER = "spying"
SWEEP_S = 2
SPY_RANGE = 4                 # tiles ("a few metres")
EAVESDROP_RANGE = 6
MAX_S = 45 * 60
BASE_SPOT_PER_SWEEP = 0.004   # ~8 min on average at mid distance with an ordinary target
PHONE_INTERACTIONS = {"phone_call", "phone_answer", "phone_send_text", "phone_check", "phone_read_text", "phone_app",
                      "browse_phone", "computer_social_media", "computer_news", "computer_videos"}

STEALTHY = {"secretive", "observant", "perceptive", "calm", "patient", "disciplined", "deceptive", "high_self_control"}
CLUMSY = {"careless", "impulsive", "impatient", "obnoxious", "reckless", "nervous", "low_self_control"}
WATCHFUL = {"observant", "perceptive", "paranoid", "suspicious", "distrustful"}
SHARP_EYES = {"observant", "perceptive", "keen_eyesight"}


def _traits(c):
    return {str(t).lower() for t in list(c.get("traits") or []) + list(c.get("dynamic_traits") or []) + list(c.get("physical_traits") or [])
            + list(c.get("personality_traits") or [])}


def _dist(a, b):
    return abs((a.get("x") or 0) - (b.get("x") or 0)) + abs((a.get("y") or 0) - (b.get("y") or 0))


def _same_place(a, b):
    if a.get("off_grid") or b.get("off_grid"):
        return False
    return (a.get("building_id") or None) == (b.get("building_id") or None)


def _room(world, c):
    if c.get("room_id"):
        return c["room_id"]
    try:
        from systems.room_assignment import room_at
        return room_at(world, c.get("x", 0), c.get("y", 0))
    except Exception:                                     # noqa: BLE001
        return None


def _room_label(room):
    return str(room or "").split(":")[-1].rstrip("_0123456789").replace("_", " ") or None


def in_range(world, spy, target, kind):
    if not _same_place(spy, target):
        return False
    rng = SPY_RANGE if kind == "spy" else EAVESDROP_RANGE
    return _dist(spy, target) <= rng


def _spies(world):
    return world.setdefault("_spies", [])


# ── starting and stopping ────────────────────────────────────────────────────────────────────────────────────────────

def start(world, c, target_id, kind="spy"):
    """Begin spying / eavesdropping on target_id. Returns (ok, why)."""
    from systems import intel
    target = (world.get("characters") or {}).get(target_id)
    if not target or target_id == c.get("id"):
        return False, "no one to watch"
    if not in_range(world, c, target, kind):
        rng = SPY_RANGE if kind == "spy" else EAVESDROP_RANGE
        return False, (f"{target.get('first_name') or target.get('name')} is too far away -- get within about {rng} "
                       f"tiles of them, in the same building, without being seen")
    from systems.action_router import _scaffold, _occupy
    act = _scaffold(c, world, kind, target_id=target_id, interaction=kind, duration=MAX_S)
    p = intel.start_protocol(world, c, target, kind, where=_room_label(_room(world, target)))
    act.setdefault("state", {})["protocol_id"] = p["id"]
    act["reason"] = f"{'spying on' if kind == 'spy' else 'eavesdropping on'} {target.get('name')}"
    c["activity"] = _occupy(c, world, act)
    if c["id"] not in _spies(world):
        _spies(world).append(c["id"])
    if kind == "spy":
        _note_seen(world, c, target, p, first=True)
    return True, None


def _proto(c):
    from systems import intel
    act = c.get("activity") or {}
    if act.get("type") not in ("spy", "eavesdrop"):
        return None, None
    return act, intel.protocol(c, (act.get("state") or {}).get("protocol_id"))


def stop(world, c, reason):
    from systems import intel
    act, p = _proto(c)
    if p:
        intel.end_protocol(world, c, p, reason)
    if act:
        c["activity"] = None
    if c.get("id") in _spies(world):
        _spies(world).remove(c["id"])
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "activity_finished", {"line": f"You stopped {act.get('reason') if act else 'watching'}: {reason}."})
    except Exception:                                     # noqa: BLE001
        pass


# ── what is seen ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _others_with(world, target, spy):
    room = _room(world, target)
    out = []
    for o in (world.get("characters") or {}).values():
        if o.get("id") in (target.get("id"), spy.get("id")) or o.get("off_grid") or not room:
            continue
        if o.get("building_id") == target.get("building_id") and _room(world, o) == room:
            out.append(o["id"])
    return out


def _note_seen(world, spy, target, p, first=False):
    """A spy notes what the target is doing whenever it changes (and who's with them, and where)."""
    from systems import intel
    from systems.doing import describe_doing
    doing = describe_doing(target, world)
    room = _room_label(_room(world, target))
    with_ids = _others_with(world, target, spy)
    sig = (doing, room, tuple(sorted(with_ids)))
    if p.get("_seen") == list(sig) and not first:
        return
    p["_seen"] = list(sig)
    intel.log(world, p, "saw", f"{target.get('first_name') or target.get('name')} was {doing}", with_ids=with_ids,
              where=room)


def _phone_code(world, spy, target, p):
    """Using their phone in view: one roll per phone session for catching the passcode."""
    from systems import intel
    act = target.get("activity") or {}
    if act.get("interaction") not in PHONE_INTERACTIONS and act.get("type") not in PHONE_INTERACTIONS:
        return
    session = act.get("started_tick") or act.get("phase_started_tick") or world.get("tick", 0)
    if p.get("_code_rolled") == session:
        return
    p["_code_rolled"] = session
    phone, _ = intel.phone_of(world, target["id"])
    if not phone:
        return
    code = intel.phone_code(phone)
    if intel.knows_code(spy, target["id"], phone):
        return
    d = _dist(spy, target)
    chance = 0.45 if d <= 2 else 0.25 if d <= 3 else 0.12
    t = _traits(spy)
    chance += 0.12 * len(t & SHARP_EYES)
    if "poor_eyesight" in t:
        chance -= 0.12
    name = target.get("first_name") or target.get("name")
    if random.random() < max(0.03, min(0.8, chance)):
        intel.learn(world, spy, "phone_code", target["id"], code, "watched them unlock it", label="phone code")
        intel.log(world, p, "saw", f"{name} unlocked their phone -- caught the code: {code}")
    else:
        intel.log(world, p, "saw", f"{name} unlocked their phone -- couldn't make out the code")


# ── being spotted ────────────────────────────────────────────────────────────────────────────────────────────────────

def _spot_chance(world, spy, target, kind):
    if (target.get("activity") or {}).get("type") in ("sleep", "nap") or target.get("posture") == "lying" and \
            (target.get("activity") or {}).get("type") == "sleep":
        return 0.0
    d = max(1, _dist(spy, target))
    rng = SPY_RANGE if kind == "spy" else EAVESDROP_RANGE
    near = max(0.5, min(2.0, (rng + 1 - d) / 2.0))
    t, ts = _traits(target), _traits(spy)
    p = BASE_SPOT_PER_SWEEP * near * (1 + 0.5 * len(t & WATCHFUL)) * (0.6 ** len(ts & STEALTHY)) * (1.5 ** len(ts & CLUMSY))
    busy = (target.get("activity") or {}).get("interaction") in PHONE_INTERACTIONS or target.get("conversation")
    if busy:
        p *= 0.5
    if kind == "eavesdrop":
        p *= 0.5
    return p


def _spotted(world, spy, target, kind):
    from brain.relationships import ensure_relationship
    rel = ensure_relationship(target, spy["id"])
    rel["trust"] = max(-100, (rel.get("trust") or 0) - 15)
    rel["hostility"] = min(100, (rel.get("hostility") or 0) + 8)
    what = "watching" if kind == "spy" else "listening in on"
    try:
        from brain.memory import store_memory
        tick = world.get("tick", 0)
        store_memory(target, f"I caught {spy.get('name')} {what} me.", importance=0.6, tags=["spied_on"],
                     people=[spy["id"]], tick=tick, source="perception")
        store_memory(spy, f"{target.get('name')} noticed me {what} them.", importance=0.5, tags=["caught"],
                     people=[target["id"]], tick=tick, source="internal")
        from brain.cognition_scheduler import wake_character
        wake_character(target, world, "noticed_commotion", {"summary": (
            f"You notice {spy.get('name')} {what} you, trying not to be seen. Do you say something?")})
    except Exception:                                     # noqa: BLE001
        pass
    stop(world, spy, f"{target.get('first_name') or target.get('name')} spotted them")


# ── the sweep ────────────────────────────────────────────────────────────────────────────────────────────────────────

def sweep(world, entry=None):
    chars = world.get("characters") or {}
    for cid in list(_spies(world)):
        spy = chars.get(cid)
        act, p = _proto(spy) if spy else (None, None)
        if not spy or not act or not p:
            if cid in _spies(world):
                _spies(world).remove(cid)
            if spy and p:
                from systems import intel
                intel.end_protocol(world, spy, p, "stopped")
            continue
        kind = act["type"]
        target = chars.get(act.get("target_id"))
        if not target or not in_range(world, spy, target, kind):
            stop(world, spy, "lost track of them" if kind == "spy" else "out of earshot")
            continue
        if random.random() < _spot_chance(world, spy, target, kind):
            _spotted(world, spy, target, kind)
            continue
        if kind == "spy":
            _note_seen(world, spy, target, p)
            _phone_code(world, spy, target, p)
            from systems.prop_locks import spy_on_code                # opening a combination lock (systems/prop_locks.py)
            spy_on_code(world, spy, target, p, _dist(spy, target))


def on_line(world, conv, speaker_id, utterance):
    """brain/conversations.py::add_message -- a line said: anyone spying on / listening in on someone in the conversation,
    and close enough to hear the speaker, notes it. On a phone call only the near end is heard."""
    if not utterance or not _spies(world):
        return
    from systems import intel
    chars = world.get("characters") or {}
    parts = [x for x in conv.get("participants") or [] if x]
    medium = conv.get("medium") or "in_person"
    speaker = chars.get(speaker_id)
    if not speaker or medium in ("text", "email"):
        return
    for cid in list(_spies(world)):
        spy = chars.get(cid)
        act, p = _proto(spy) if spy else (None, None)
        if not p or act.get("target_id") not in parts or cid in parts:
            continue
        kind = act["type"]
        if not in_range(world, spy, speaker, kind):
            continue                                      # the far end of a call, or someone out of earshot
        to = [x for x in parts if x != speaker_id]
        to_names = ", ".join((chars.get(x) or {}).get("first_name") or (chars.get(x) or {}).get("name") or "someone"
                             for x in to)
        how = f" (on the phone to {to_names})" if medium == "call" else (f" to {to_names}" if to_names else "")
        intel.log(world, p, "heard", f"{speaker.get('first_name') or speaker.get('name')}{how}: \"{utterance}\"",
                  speaker_id=speaker_id, with_ids=to, where=_room_label(_room(world, speaker)))


scheduler.register_recurring(OWNER, sweep, SWEEP_S, 1)
