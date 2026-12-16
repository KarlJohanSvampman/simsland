"""
systems/waking.py -- waking someone up, only when it can't wait.

The user, 2026-12-15: "Alexander Carter tried to wake up family members for stupid reasons, to discuss a hobby, but
failed to wake anyone, lets see why he failed and also make it more urgent things only that will have someone wake
someone".

Why he failed: there was no way to. "wake_up" was no action at all -- the model chose it and it was thrown out as
invalid -- and a line only woke someone if it said "wake up" / "get up" in so many words (systems/action_router.py::
_speak_to_sleeper); "Mom? Mom, can we talk about Pictionary?" was muttered at a sleeping woman and went nowhere.

Now waking is one action ("wake_up", a target and a reason) and the words "wake up" said to a sleeper are the same thing.
Either way it's looked at first (urgent()):
  URGENT  an emergency: fire, smoke, someone hurt, bleeding, sick, can't breathe, a break-in, someone at the door at
          night, a flood, the police
          a small child (under 10) needing their parent or carer: scared, a nightmare, sick, threw up, wet the bed,
          hurt, can't find them, hungry with nobody else up
          they'll miss work or school: oversleeping (their alarm, an early start, already late)
          they asked to be woken
  else    not woken -- the waker is told: "Let {name} sleep -- {that} can wait till they're up." (and it's logged)
Woken: walked over if need be, then woken (systems/occupancy.interrupt_activity "... woke them up"), what they're woken
for said to them, and systems/woken.py makes sure whatever they then take on comes before going back to bed.
"""

import re

from core import scheduler as _scheduler

OWNER = "waking"
ARRIVE_GIVE_UP_S = 5 * 60

# Tightened 2026-12-16 (the user: "the stupidest reasons for waking people"): bare "hurt" ("I'm hurt you didn't call"),
# "missing" ("missing you"), "alarm", "gas", "ill" and "breath" let small talk through as an emergency.
URGENT_RE = re.compile(
    r"\b(fire|smoke|burning|(is|are|'s|got|been|badly|getting) hurt|hurt (my|his|her|their)(self| \w+)|injur\w*|"
    r"bleed\w*|blood|sick|fever|vomit\w*|threw up|throw(ing)? up|puk\w*|can'?t breathe|not breathing|chok\w*|faint\w*|"
    r"collaps\w*|emergenc\w*|ambulance|hospital|police|burglar|break-?in|intruder|"
    r"someone('s| is)? (in the house|outside|at the door)|stranger|flood\w*|leak\w*|smell\w* gas|gas leak|"
    r"(fire|smoke|burglar) alarm|danger|help me|fell|fallen|broke (my|his|her)|accident|dying|heart attack|seizure|"
    r"poison\w*|(is|are|'s|went|gone) missing)\b", re.I)
CHILD_NEED_RE = re.compile(
    r"\b(scared|afraid|frightened|nightmare|bad dream|monster|dark|wet (the|my) bed|peed|potty|toilet|hungry|thirsty|"
    r"tummy|stomach|ache|cry\w*|lonely|can'?t sleep|cold|hot)\b", re.I)
LATE_RE = re.compile(r"\b(late|overslept|oversleep\w*|alarm|work|school|bus|shift|appointment|flight|train)\b", re.I)


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _carer_of(world, parent, child):
    try:
        from systems.family_roles import in_charge_of
        return in_charge_of(world, parent, child)
    except Exception:                                    # noqa: BLE001
        rel = ((child.get("relationships") or {}).get(parent.get("id")) or {}).get("kinship")
        return rel in ("parent", "mother", "father", "guardian")


def _due_soon(world, target):
    """target has work / school starting within the hour (or already started)."""
    try:
        from core.clock import seconds_into_day
        now = seconds_into_day(world)
    except Exception:                                    # noqa: BLE001
        return False
    for e in (target.get("expectations") or {}).values():
        if not isinstance(e, dict):
            continue
        label = f"{e.get('id', '')} {e.get('label', '')}".lower()
        if not any(k in label for k in ("work", "school")):
            continue
        start = e.get("window_start_s") or e.get("start_s")
        if isinstance(start, (int, float)) and -3600 <= start - now <= 3600:
            return True
    return False


def urgent(world, c, target, text=""):
    """(True, why) if c may wake target for this; (False, why not)."""
    text = str(text or "")
    if URGENT_RE.search(text):
        return True, "an emergency"
    if (target.get("_wake_me") or {}).get("by") in (None, c.get("id")) and target.get("_wake_me"):
        return True, "they asked to be woken"
    if _age(c) < 10 and _carer_of(world, target, c) and (CHILD_NEED_RE.search(text) or not text.strip()):
        return True, "a small child needs them"
    if LATE_RE.search(text) and _due_soon(world, target):
        return True, "they'll be late"
    return False, "it can wait till they're up"


def refuse(world, c, target, why_text):
    c.setdefault("_wake_refused", {})[target.get("id")] = {"tick": world.get("tick", 0),
                                                           "why": str(why_text or "")[:80]}
    name = target.get("first_name") or (target.get("name") or "them").split(" ")[0]
    what = (why_text or "that").strip().rstrip(".")[:80] or "that"
    msg = f"Let {name} sleep -- {what} can wait till they're up."
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(msg)
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "wake", f"didn't wake {name}: not urgent ({what})")
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "cant_talk", {"line": msg})
    except Exception:                                    # noqa: BLE001
        pass


def wake(world, c, target, why_text=""):
    """Wake target (asleep) for why_text, if it's urgent enough. Returns True if they were woken."""
    from systems.social import why_cant_talk
    if why_cant_talk(target) != "asleep":
        return False
    ok, why = urgent(world, c, target, why_text)
    if not ok:
        refuse(world, c, target, why_text)
        return False
    from systems.woken import note as _woken
    _woken(target, world, c["id"], why_text)
    from systems.occupancy import interrupt_activity
    interrupt_activity(target, world, reason=f"{c.get('name', 'someone')} woke them up")
    from systems.pestering import note as _pester         # counted once they're actually up
    _pester(world, c, target, "waking them")
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "wake", f"woke {target.get('name')}: {why}")
    except Exception:                                    # noqa: BLE001
        pass
    return True


def sweep(world, entry=None):
    """Walked over to wake someone (action_router._route_wake): there now -- wake them."""
    tick = world.get("tick", 0)
    chars = world.get("characters") or {}
    for c in list(chars.values()):
        w = c.get("_wake_on_arrival")
        if not w:
            continue
        t = chars.get(w.get("id"))
        if not t or tick - w.get("tick", tick) > ARRIVE_GIVE_UP_S:
            c.pop("_wake_on_arrival", None)
            continue
        if c.get("is_moving") or c.get("room_id") != t.get("room_id"):
            continue
        c.pop("_wake_on_arrival", None)
        if wake(world, c, t, w.get("why") or ""):
            try:
                from systems.incidental_speech import fire_incidental
                name = t.get("first_name") or (t.get("name") or "").split(" ")[0]
                why = w.get("why")
                fire_incidental(c, "statement", f"{name}, wake up -- {why}" if why else f"{name}! Wake up!", world,
                                target_id=t["id"])
            except Exception:                            # noqa: BLE001
                pass


_scheduler.register_recurring(OWNER, sweep, 5, 3)


RULE = ("Waking someone is only for an emergency (fire, someone hurt or sick, a break-in), a small child's real need "
        "(scared, sick, wet the bed), so they won't be late for work or school, or because they asked you to. Anything "
        "else -- news, a chat, a question, a complaint, the chores, a plan -- waits till they're up. People hate being "
        "woken for nothing, and they'll be angry with you.")
REFUSED_KEPT_S = 3 * 3600


def context_line(c, world):
    """For the prompt: who at home is asleep right now, the rule, and any wake-up you were already told to drop."""
    chars = world.get("characters") or {}
    here = c.get("building_id")
    if not here:
        return None
    from systems.privacy import do_not_disturb
    home = [o for o in chars.values() if o is not c and o.get("building_id") == here and not o.get("off_grid")]
    asleep = [o for o in home if do_not_disturb(o) == "asleep"]
    in_bath = [o for o in home if do_not_disturb(o) == "bathroom"]
    if not asleep and not in_bath:
        return None
    first = lambda o: o.get("first_name") or (o.get("name") or "").split(" ")[0]   # noqa: E731
    lines = []
    if asleep:
        lines.append(f"DO NOT DISTURB -- asleep: {', '.join(first(o) for o in asleep[:6])}. {RULE}")
    if in_bath:
        lines.append(f"DO NOT DISTURB -- in the bathroom: {', '.join(first(o) for o in in_bath[:4])}. Don't knock, "
                     f"call through the door or barge in -- unless you urgently need to go yourself, or it's an "
                     f"emergency. Anything else waits till they come out.")
    tick = world.get("tick", 0)
    for oid, r in (c.get("_wake_refused") or {}).items():
        o = chars.get(oid)
        if o in asleep and tick - int(r.get("tick") or 0) < REFUSED_KEPT_S:
            first = o.get("first_name") or (o.get("name") or "").split(" ")[0]
            lines.append(f"You already tried to wake {first} (\"{r.get('why')}\") and let it go: it can wait till "
                         f"{first} is up. Don't try again for that.")
    return "\n".join(lines)
