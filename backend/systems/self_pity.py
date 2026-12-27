"""
systems/self_pity.py -- how sorry someone feels for themselves, what it does to them, and what gets them out of it.

The user (2026-12-27): bad experiences add to it, more or less depending on how prone they are (pessimist or optimist,
cynical or naive, dramatic or self-ironic); good ones, or just time, take it away. Past some thresholds: more risk of
drink and drugs, less responsibility, more confrontational, more defensive -- and it decides whether they get
depressed. The more of it, the likelier they are to look for help, and the likelier others are to see it and offer.

    c["self_pity"] = {"level": 0-100, "at": tick, "log": [{tick, by, why}], ...}

  up       new bad memories (BAD), being shamed, a new grievance; hours of high stress. x prone(c), less for the same
           kind of thing again within SAME_S.
  down     good memories, kind words, a real talk about it (talked), a therapist (on_returned); half of it every
           HALF_LIFE_H hours, slower for the prone.
  what it does (LOW 35 / HIGH 55 / DEEP 75):
           systems/coping.py          distress and susceptibility: drink, smoking, drugs (its own age limits hold)
           brain/intentions.py        chores matter less (slack)
           conversation_acts.py       blames sooner, defends instead of meeting halfway (edge)
           conversation_motivation.py smaller grievances are enough to bring up; wants someone to notice
           brain/emotion.py           the "sad" mood (nothing ever set it off before)
           systems/demeanour.py       what others see
           depression, after DEEP_DAYS days above DEEP
  help     wanting it is one wish that can go two ways: a therapist (a booked appointment, an off-grid trip), or asking
           someone to hear them out ("seek_counsel"). Someone who notices may offer ("offer_counsel").

It never leads to anyone hurting themselves: what it does is what's listed here.
"""

import math
import random

from core import scheduler as _scheduler
from core.event_bus import subscribe

OWNER = "self_pity"
SWEEP_S = 600
DAY = 86400
LOW, HIGH, DEEP = 35, 55, 75
HALF_LIFE_H = 30
MAX = 100
GAIN = 14                       # x importance (0-1) x prone
EASE = 10                       # a good memory, x importance
SAME_S = 6 * 3600
STRESSED, STRESS_PER_H = 60, 0.6
DEEP_DAYS = 3
DEPRESSION_PER_DAY = 0.12       # x prone, once DEEP_DAYS have passed
TALK_RELIEF, TALK_EVERY_S, TALK_LINES = 12, 3 * 3600, 4
THERAPY_RELIEF = 25
THERAPY = {"individual_therapy", "crisis_session"}
THERAPIST_AGE = 13
SEEK_PER_DAY = 0.5              # at MAX: how likely a day brings "I need to talk to someone about this"
NOTICE_PER_SWEEP = 0.08         # at MAX, someone of ordinary empathy in the same room
OFFER_EVERY_S = DAY
OFFER_AGE = 13

MORE = {"pessimistic": .4, "cynical": .25, "dramatic": .4, "defeatist": .5, "low_self_esteem": .4, "envious": .2, "entitled": .3,
        "moody": .2, "self_destructive": .3, "sensitive": .25, "melancholic": .4, "passive": .15, "validation_seeking": .2,
        "distrustful": .1}
LESS = {"optimistic": .4, "naive": .2, "self_ironic": .4, "resilient": .4, "cheerful": .3, "humble": .15, "playful": .15,
        "calm": .2, "confident": .2, "forgiving": .15, "determined": .15}
PRIVATE = {"secretive", "independent", "stubborn", "arrogant", "distrustful"}      # slower to ask
OPEN = {"honest", "thoughtful", "open_minded", "cognition_selfaware", "codependent", "validation_seeking", "dramatic"}

GOOD = {"leisure", "leisure_event", "achievement", "promotion", "hired", "won", "good_news", "learned", "hobby", "positive"}
BAD = {"missed", "rejected", "fired", "argument", "insult", "setback", "failed", "sick", "injury", "loss", "humiliation",
       "embarrassed", "money_trouble", "ridiculed"}


def _traits(c):
    return {str(t).lower() for t in (c.get("traits") or []) + (c.get("personality_traits") or [])}


def of(c):
    st = c.get("self_pity")
    if not isinstance(st, dict) or "level" not in st:
        st = c["self_pity"] = {"level": 0.0, "log": []}
    return st


def level(c):
    return float((c.get("self_pity") or {}).get("level") or 0)


def prone(c):
    """0.3-2.2: how much of a bad experience turns into feeling sorry for themselves."""
    t = _traits(c)
    p = 1.0 + sum(v for k, v in MORE.items() if k in t) - sum(v for k, v in LESS.items() if k in t)
    if "depression" in (c.get("mental_health") or []):
        p += 0.3
    return max(0.3, min(2.2, p))


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def add(c, world, by, why, kind=None):
    """by > 0: what happened, before how prone they are; < 0: what eased it. The same `kind` again soon counts half."""
    st, tick = of(c), world.get("tick", 0)
    if by > 0:
        by *= prone(c)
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

def _from_memories(c, world, since):
    from systems.conversation_motivation import NOT_NEWS_TAGS
    for m in c.get("memories") or []:
        if not isinstance(m, dict) or (m.get("tick") or 0) <= since or "self_pity" in (m.get("tags") or []):
            continue
        tags, imp = set(m.get("tags") or []), float(m.get("importance") or 0)
        if tags & NOT_NEWS_TAGS or imp < 0.25:
            continue
        impact = m.get("emotional_impact")
        impact = impact if isinstance(impact, (int, float)) else 0
        bad = sorted(tags & BAD)
        if bad or impact < -0.1:
            add(c, world, GAIN * imp, m.get("text"), (bad or ["felt_bad"])[0])
        elif tags & GOOD:
            add(c, world, -EASE * imp, m.get("text"))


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
        return
    hours = min(tick - since, DAY) / 3600
    st["level"] = round(st["level"] * 0.5 ** (hours / (HALF_LIFE_H * math.sqrt(prone(c)))), 2)
    if float(c.get("_stress_slow", c.get("stress")) or 0) >= STRESSED:
        st["level"] = round(min(MAX, st["level"] + STRESS_PER_H * hours * prone(c)), 2)
    _from_memories(c, world, since)
    _from_grievances(c, world, since)
    c["_negative_life_event"] = st["level"] >= HIGH       # the "sad" mood's trigger (brain/emotion.py)
    if st["level"] < DEEP:
        st["deep_since"] = None
    elif st.get("deep_since") is None:
        st["deep_since"] = tick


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


def susceptible(c):
    lv = level(c)
    return 0.3 if lv >= DEEP else 0.15 if lv >= HIGH else 0.0


def edge(c):
    """0 / 0.5 / 1: how much more they blame and defend."""
    lv = level(c)
    return 1.0 if lv >= DEEP else 0.5 if lv >= HIGH else 0.0


SLACK_CATEGORIES = {"chore", "chores", "household", "maintenance", "domestic"}
_NOT_SLACK = ("child", "baby", "kid", "feed", "pet", "medic", "fire", "emergency")


def slack(c, intention):
    """Points off a chore: "why should I". Never off children, pets, medicine or danger."""
    e = edge(c)
    if not e or intention.get("category") not in SLACK_CATEGORIES or intention.get("child_id"):
        return 0
    if any(w in str(intention.get("type", "")).lower() for w in _NOT_SLACK):
        return 0
    return int(20 * e)


def _maybe_depression(c, world, rng):
    st = of(c)
    if (c.get("age") or 0) < 13 or st.get("deep_since") is None or "depression" in (c.get("mental_health") or []):
        return
    if world.get("tick", 0) - st["deep_since"] >= DEEP_DAYS * DAY and rng.random() < DEPRESSION_PER_DAY * prone(c) * SWEEP_S / DAY:
        c.setdefault("mental_health", []).append("depression")
        _remember(c, world, "I've felt sorry for myself for days, and it doesn't lift any more. Nothing seems worth doing.", 0.75)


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
    if tick - st.get("sought", -DAY) >= DAY / 2 and rng.random() < p * SWEEP_S / DAY * 1.5:
        st["sought"] = tick
        seek(c, world, rng)


def _can_offer(o, c, world):
    if (o.get("age") or 0) < OFFER_AGE or (o.get("activity") or {}).get("type") == "sleep" or o.get("is_workplace_npc"):
        return False
    rel = (o.get("relationships") or {}).get(c.get("id")) or {}
    return bool(o.get("household_id") and o.get("household_id") == c.get("household_id")) or float(rel.get("friendship") or 0) >= 20


def _seen_by(c, world, rng):
    """Those in the room: the more it shows, and the more they care, the likelier they notice and want to help."""
    s = _shown(c)
    if s < LOW or (c.get("activity") or {}).get("type") == "sleep":
        return
    from systems.circumstances import _here
    from systems.conversation_acts import empathy
    from systems.conversation_motivation import raise_intention
    chars, tick = world.get("characters") or {}, world.get("tick", 0)
    for oid in _here(c, world):
        o = chars[oid]
        seen = o.setdefault("_noticed_low", {}) if _can_offer(o, c, world) else None
        if seen is None or tick - seen.get(c["id"], -DAY) < OFFER_EVERY_S:
            continue
        if rng.random() < NOTICE_PER_SWEEP * min(s, MAX) / MAX * (1 + empathy(o)):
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


# ── every ten minutes ─────────────────────────────────────────────────────────────────────────────────────────────────

def sweep(world, entry=None, rng=random):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False or c.get("is_workplace_npc") or (c.get("age") or 0) < 5:
            continue
        try:
            live(c, world)
            _maybe_depression(c, world, rng)
            _maybe_seek(c, world, rng)
            _seen_by(c, world, rng)
        except Exception as exc:                          # noqa: BLE001
            print(f"[self_pity] {c.get('id')}: {exc!r}")


def view(c):
    """For the Persona tab."""
    t, st = _traits(c), of(c)
    lv = level(c)
    return {"level": round(lv), "prone": round(prone(c), 2), "low": LOW, "high": HIGH, "deep": DEEP,
            "more": [k for k in MORE if k in t], "less": [k for k in LESS if k in t],
            "says": say(c), "shows": shows(c),
            "log": [{"by": e["by"], "why": e["why"], "tick": e["tick"]} for e in reversed(st["log"][-8:]) if abs(e["by"]) >= 0.5],
            "therapist": next((a["tick"] for a in c.get("appointments") or [] if a.get("business") == "therapist" and not a.get("fulfilled")), None)}


subscribe("speech_spoken", on_speech)
subscribe("character.returned", on_returned)
_scheduler.register_recurring(OWNER, sweep, SWEEP_S, 45)
