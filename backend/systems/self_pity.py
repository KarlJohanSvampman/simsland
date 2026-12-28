"""
systems/self_pity.py -- how sorry someone feels for themselves, what it does to them, and what gets them out of it.

The user (2026-12-27): bad experiences add to it, more or less depending on how prone they are (pessimist or optimist,
cynical or naive, dramatic or self-ironic); good ones, or just time, take it away. Past some thresholds: more risk of
drink and drugs, less responsibility, more confrontational, more defensive -- and it decides whether they get
depressed. The more of it, the likelier they are to look for help, and the likelier others are to see it and offer.

    c["self_pity"] = {"level": 0-100, "at": tick, "log": [{tick, by, why}], ...}

  up       what happened to them (the tags in definitions.json that move the self_pity meter, systems/meters.py), being
           shamed, a new grievance; hours of high stress. x prone(c), less for the same kind of thing again within SAME_S.
  down     good memories, kind words, a real talk about it (talked), a therapist (on_returned); some of it every
           hour (meter_templates.self_pity in definitions.json: decay_points, decay_every_hours), slower for the prone.
  what it does
           systems/states.py          most of what makes someone sad, and part of what makes them depressed: those states
                                      lend them traits (self-destructive, apathetic, defensive...) for as long as they
                                      last, which is what makes drink likelier, chores slip and quarrels start
           systems/coping.py          distress
           systems/demeanour.py       what others see
  help     wanting it is one wish that can go two ways: a therapist (a booked appointment, an off-grid trip), or asking
           someone to hear them out ("seek_counsel"). Someone who notices may offer ("offer_counsel").

It never leads to anyone hurting themselves: what it does is what's listed here.
"""

import math
import random

from core import scheduler as _scheduler
from core.event_bus import subscribe

OWNER = "self_pity"
AT = 18 * 3600                  # once a day, when people are home
DAY = 86400
LOW, HIGH, DEEP = 35, 55, 75
MAX = 100
SAME_S = 6 * 3600
STRESSED, STRESS_PER_H = 60, 0.6
TALK_RELIEF, TALK_EVERY_S, TALK_LINES = 12, 3 * 3600, 4
THERAPY_RELIEF = 25
THERAPY = {"individual_therapy", "crisis_session"}
THERAPIST_AGE = 13
SEEK_PER_DAY = 0.5              # at MAX: how likely a day brings "I need to talk to someone about this"
NOTICE_PER_DAY = 0.5            # at MAX, someone of ordinary empathy they live with or are with
OFFER_EVERY_S = DAY
OFFER_AGE = 13

PRIVATE = {"secretive", "independent", "stubborn", "arrogant", "distrustful"}      # slower to ask
OPEN = {"honest", "thoughtful", "open_minded", "cognition_selfaware", "codependent", "validation_seeking", "dramatic"}


def _traits(c):
    return {str(t).lower() for t in (c.get("traits") or []) + (c.get("personality_traits") or [])}


def of(c):
    st = c.get("self_pity")
    if not isinstance(st, dict) or "level" not in st:
        st = c["self_pity"] = {"level": 0.0, "log": []}
    return st


def level(c):
    return float((c.get("self_pity") or {}).get("level") or 0)


def prone(c, world=None):
    """0.3-2.2: how much of a bad experience turns into feeling sorry for themselves -- what their traits do to this meter
    (definitions.json trait_templates: meter_modifiers)."""
    from systems.meters import modifier
    return max(0.3, min(2.2, modifier(c, "self_pity", world) + (0.3 if "depression" in (c.get("mental_health") or []) else 0)))


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def add(c, world, by, why, kind=None):
    """by > 0: what happened, before how prone they are; < 0: what eased it. The same `kind` again soon counts half."""
    st, tick = of(c), world.get("tick", 0)
    if by > 0:
        by *= prone(c, world)
        again = sum(1 for e in st["log"] if kind and e.get("kind") == kind and tick - e["tick"] < SAME_S)
        by *= 0.5 ** again * (1 - st["level"] / (MAX * 1.2))
    was = st["level"]
    st["level"] = round(max(0.0, min(MAX, was + by)), 2)
    if abs(st["level"] - was) >= 0.5 or (by > 0 and kind):
        st["log"] = (st["log"] + [{"tick": tick, "by": round(st["level"] - was, 1), "why": str(why)[:140], "kind": kind}])[-20:]
    return st["level"]


def _about(c, n=1):
    """What they feel sorry for themselves about: the heaviest of what went in lately."""
    top = sorted((e for e in (c.get("self_pity") or {}).get("log") or [] if e["by"] > 0), key=lambda e: -e["by"])[:n]
    return "; ".join(e["why"].rstrip(".") for e in top)


# ── what goes in and out ──────────────────────────────────────────────────────────────────────────────────────────────

def _from_grievances(c, world, since):
    chars = world.get("characters") or {}
    for g in c.get("grievances") or []:
        if (g.get("tick") or 0) > since and not g.get("resolved"):
            what = str(g.get("event_type") or "what they did").replace("_", " ")
            add(c, world, min(10.0, float(g.get("weight") or 0) * 0.6), f"{_first(chars.get(g.get('caused_by')))}: {what}", f"grievance:{what}")


def live(c, world):
    """One sweep of someone's life: time passing, what has happened since, and what being this low leads to."""
    st, tick = of(c), world.get("tick", 0)
    since = st.get("at")
    st["at"] = tick
    if since is None or since > tick:                     # first look: their past isn't news
        c.pop("_memory_tags", None)
        return
    hours = min(tick - since, DAY) / 3600
    from systems.meters import lost, take_in
    st["level"] = round(max(0.0, st["level"] - lost("self_pity", world, max(since, tick - DAY), tick) / math.sqrt(prone(c, world))), 2)
    if float(c.get("_stress_slow", c.get("stress")) or 0) >= STRESSED:
        st["level"] = round(min(MAX, st["level"] + STRESS_PER_H * hours * prone(c, world)), 2)
    take_in(c, world)
    _from_grievances(c, world, since)
    st.pop("deep_since", None)


def on_speech(data, world):
    """Kind words ease it, being shamed adds to it (what counts as which: systems/social_script.py)."""
    from systems.social_script import is_kind, is_shaming
    chars = world.get("characters") or {}
    a, b = chars.get(data.get("character_id")), chars.get(data.get("target_id"))
    if not a or not b or a is b:
        return
    line, act = data.get("utterance") or "", data.get("speech_act")
    if is_shaming(line, act):
        add(b, world, 6, f'{_first(a)} said "{line[:80]}"', "shamed")
    elif is_kind(line, act) and level(b) > 0:
        add(b, world, -1.5, f"kind words from {_first(a)}")


# ── what it does ──────────────────────────────────────────────────────────────────────────────────────────────────────

def distress(c):
    """For systems/coping.py: nothing below LOW, then the level itself."""
    lv = level(c)
    return lv / MAX if lv >= LOW else 0.0


def _remember(c, world, text, importance, people=None):
    from brain.memory import store_memory
    store_memory(c, text, importance=importance, tags=["self_pity"], people=people, tick=world.get("tick", 0), source="internal")


# ── how it shows, and how it's told ───────────────────────────────────────────────────────────────────────────────────

def _shown(c):
    lv = level(c)
    return lv - 20 if _traits(c) & {"secretive", "high_self_control"} else lv + 10 if "dramatic" in _traits(c) else lv


def shows(c):
    """What others can see of it (systems/demeanour.py)."""
    s = _shown(c)
    if s >= DEEP:
        return "shoulders slumped, eyes on the floor, long sighs, looks worn down"
    if s >= HIGH:
        return "slumped shoulders, sighing a lot, hardly smiles"
    return "a bit flat, sighs now and then" if s >= LOW else ""


def say(c):
    """For their own prompt."""
    lv = level(c)
    if lv < LOW:
        return ""
    about = _about(c, 2)
    about = f" ({about})" if about else ""
    if lv >= DEEP:
        return (f"You feel deeply sorry for yourself{about}. Everything seems to happen to you, nobody sees how hard it is, "
                "and what others say easily sounds like blame.")
    if lv >= HIGH:
        return f"You feel sorry for yourself{about}. You take things personally and get defensive quickly."
    return f"You feel a little sorry for yourself{about}."


def for_the_writer(c):
    """For whoever writes their lines (llm/talk_script.py)."""
    lv = level(c)
    if lv < LOW:
        return ""
    about = _about(c)
    out = "Feeling " + ("very " if lv >= DEEP else "a little " if lv < HIGH else "") + "sorry for themselves" + (f" (over: {about})" if about else "")
    if lv >= HIGH:
        out += ": takes things personally, gets defensive when asked for something or criticised, brings it back to how hard they have it"
    return out


# ── getting help ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _asks(c):
    t = _traits(c)
    return max(0.3, 1 + 0.25 * len(t & OPEN) - 0.25 * len(t & PRIVATE))


def _busy(c, world, day, hour):
    from systems.dated_plans import blocks_on
    for b in blocks_on(c, None, day):
        if b.get("activity") in ("work", "school") or b.get("source") == "contract":
            if int(b["start"][:2]) - 1 <= hour < int(b["end"][:2]) + 1:
                return True
    return False


DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def book_therapist(c, world, days=(1, 4), rng=random):
    """An appointment on a weekday, when they aren't at work or school. The trip itself: systems/offgrid.py::
    resolve_due_appointments. None if they have one already, are too young, or no time fits."""
    from systems import appointments as AP
    if (c.get("age") or 0) < THERAPIST_AGE or AP.has_upcoming_appointment(c, "therapist"):
        return None
    biz = ((world.get("definitions") or {}).get("company_templates") or {}).get("therapist") or {}
    hours = biz.get("opening_hours") or {"open": 9, "close": 18}
    cal = world.get("calendar") or {}
    today = str(cal.get("weekday") or "monday").lower()
    today = DAYS.index(today) if today in DAYS else 0
    free = [(d, h) for d in range(days[0], days[1] + 5) for h in range(hours["open"], hours["close"])
            if (today + d) % 7 < 5 and not _busy(c, world, DAYS[(today + d) % 7], h)]
    if not free:
        return None
    soon = [x for x in free if x[0] <= days[1]] or free
    d, h = rng.choice(soon)
    appt = AP.book(c, world, "therapist", biz, "individual_therapy")
    midnight = world.get("tick", 0) - (cal.get("hour", 0) * 3600 + cal.get("minute", 0) * 60)
    appt["tick"] = midnight + d * DAY + h * 3600
    return appt


def seek(c, world, rng=random):
    """They want help: a therapist, or someone they know to hear them out."""
    from systems.conversation_motivation import _confidant
    who = _confidant(c, world)
    if (who is None or rng.random() < 0.4) and book_therapist(c, world, rng=rng):
        _remember(c, world, "I can't get out of this on my own. I've booked a time with a therapist.", 0.5)
        return "therapist"
    if who and _ask(c, world, who, 0.9):
        return who
    return None


def _ask(c, world, who, strength):
    from systems.conversation_motivation import _clause, raise_intention
    return raise_intention(c, world, "seek_counsel", who, strength, "you feel low and need someone to hear you out",
                           topic="people.relationships", subject=_clause(_about(c)) or None)


def _maybe_seek(c, world, rng):
    lv = level(c)
    if lv < LOW:
        return
    st, tick = of(c), world.get("tick", 0)
    p = SEEK_PER_DAY * (lv - LOW + 10) / (MAX - LOW + 10) * _asks(c)
    if tick - st.get("sought", -DAY) >= DAY / 2 and rng.random() < p:
        st["sought"] = tick
        seek(c, world, rng)


def _can_offer(o, c, world):
    if (o.get("age") or 0) < OFFER_AGE or (o.get("activity") or {}).get("type") == "sleep" or o.get("is_workplace_npc"):
        return False
    rel = (o.get("relationships") or {}).get(c.get("id")) or {}
    return bool(o.get("household_id") and o.get("household_id") == c.get("household_id")) or float(rel.get("friendship") or 0) >= 20


def _seen_by(c, world, rng):
    """Those they live with, and those around them: the more it shows, and the more they care, the likelier they notice and want to help."""
    s = _shown(c)
    if s < LOW or c.get("off_grid"):
        return
    from systems.circumstances import _here
    from systems.conversation_acts import empathy
    from systems.conversation_motivation import raise_intention
    chars, tick = world.get("characters") or {}, world.get("tick", 0)
    home = {o["id"] for o in chars.values() if o is not c and c.get("household_id") and o.get("household_id") == c["household_id"]
            and not o.get("off_grid") and o.get("alive") is not False}
    for oid in sorted(home | set(_here(c, world))):
        o = chars[oid]
        seen = o.setdefault("_noticed_low", {}) if _can_offer(o, c, world) else None
        if seen is None or tick - seen.get(c["id"], -DAY) < OFFER_EVERY_S - 3600:
            continue
        if rng.random() < NOTICE_PER_DAY * min(s, MAX) / MAX * (1 + empathy(o)):
            seen[c["id"]] = tick
            raise_intention(o, world, "offer_counsel", c["id"], min(1.0, 0.4 + s / 200),
                            f"{_first(c)} seems low -- {shows(c)}", topic="people.relationships")


HEART_TO_HEART = {"seek_counsel", "confide", "seek_reassurance"}


def talked(world, conv, lines, participants):
    """A conversation is over (systems/conversation_archive.py). If it was one where someone low was heard, it helps:
    more with someone caring and close. Not if the other shamed them."""
    if len(participants) != 2 or len(lines) < TALK_LINES or conv.get("_heard_out"):
        return
    chars, tick, plan = world.get("characters") or {}, world.get("tick", 0), conv.get("plan") or {}
    first = (plan.get("speaker") or {}).get("id") or lines[0].get("speaker")
    want = {p: (plan.get("speaker" if p == first else "listener") or {}).get("intention") for p in participants}
    from systems.conversation_acts import empathy
    from systems.conversation_topics import closeness_level
    from systems.social_script import is_shaming
    for p, q in (participants, participants[::-1]):
        c, o = chars.get(p), chars.get(q)
        theirs = [l for l in lines if l.get("speaker") == q]
        if not c or not o or level(c) < 10 or len(theirs) < 2:
            continue
        heard = want.get(p) in HEART_TO_HEART or want.get(q) == "offer_counsel" or any(l.get("conv_act") == "comfort" for l in theirs)
        if not heard or any(is_shaming(l.get("utterance"), l.get("speech_act")) for l in theirs):
            continue
        st = of(c)
        if tick - st.get("talked", -DAY) < TALK_EVERY_S:
            continue
        st["talked"], conv["_heard_out"] = tick, True
        by = TALK_RELIEF * (1 + 0.5 * empathy(o)) * (0.7 + 0.2 * closeness_level(c, o))
        low = level(c) >= LOW
        add(c, world, -by, f"talked it over with {_first(o)}")
        if low:
            _remember(c, world, f"I told {_first(o)} how things have been for me. It helped to be heard.", 0.5, [q])


def on_returned(data, world):
    """Back from the therapist: it helps, it counts as treatment, and they go again while they need it."""
    c = (world.get("characters") or {}).get(data.get("character_id"))
    if not c or data.get("reason") not in THERAPY:
        return
    c.pop("_pending_appointment_business", None)
    add(c, world, -THERAPY_RELIEF, "talked to a therapist")
    ill = "depression" in (c.get("mental_health") or [])
    if ill:
        c.setdefault("mental_health_treatment", {}).setdefault("depression", {})["in_therapy"] = True
    _remember(c, world, "Saw my therapist. Saying it out loud made it feel a little lighter.", 0.45)
    if ill or level(c) >= LOW:
        book_therapist(c, world, days=(6, 8))


# ── once a day (the level itself is kept up with the state of mind, systems/states.py) ───────────────────────────────

def daily(world, entry=None, rng=random):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False or c.get("is_workplace_npc") or (c.get("age") or 0) < 5:
            continue
        try:
            live(c, world)
            _maybe_seek(c, world, rng)
            _seen_by(c, world, rng)
        except Exception as exc:                          # noqa: BLE001
            print(f"[self_pity] {c.get('id')}: {exc!r}")


def view(c, world=None):
    """For the Persona tab."""
    from systems.meters import by_trait
    t, st = by_trait(c, "self_pity", world), of(c)
    lv = level(c)
    return {"level": round(lv), "prone": round(prone(c, world), 2), "low": LOW, "high": HIGH, "deep": DEEP,
            "more": [k for k, p in t.items() if p > 100], "less": [k for k, p in t.items() if p < 100],
            "says": say(c), "shows": shows(c),
            "log": [{"by": e["by"], "why": e["why"], "tick": e["tick"]} for e in reversed(st["log"][-8:]) if abs(e["by"]) >= 0.5],
            "therapist": next((a["tick"] for a in c.get("appointments") or [] if a.get("business") == "therapist" and not a.get("fulfilled")), None)}


subscribe("speech_spoken", on_speech)
subscribe("character.returned", on_returned)
_scheduler.register_daily(OWNER, daily, at=AT)
