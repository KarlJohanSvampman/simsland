"""
systems/conversation_motivation.py -- why a character wants to talk to someone: their social intentions.

Design: "Conversation intentions, threads and moves" (2026-12-01). An intention is what a character wants from a person
right now (simulations/<sim>/conversation_intentions.json: catch_up, seek_reassurance, share_excitement, confide,
resolve_tension, make_amends, flirt, gossip, ask_for_help, ...). It exists before any line is written; starting a
conversation means acting on the strongest one that fits who is around.

    c["social_intentions"] = [{"intention", "target_id" (None = anyone suitable), "strength" 0-1, "priority" 1-5,
                               "reason", "topic"?, "subject"?, "since_tick", "renewed_tick"}]

  * At most MAX_INTENTIONS, each with its own priority rank (1 = most pressing; no two share one); a new one that is
    weaker than all five doesn't get in, otherwise the weakest drops off.
  * Strength halves over the intention's half_life_hours unless something renews it.
  * refresh() (every REFRESH_S, everyone) raises them from life: grievances and things to repair, what they want to
    vent about, worries and stress, loneliness, crushes, people they haven't caught up with, friends not seen for days,
    and the notable things that happened to them since the last look (their memories: good news to share, a setback to
    confide).
  * for_partner(c, other) -- the intention c acts on with this person now.
"""

import re

from core import scheduler as _scheduler
from systems import conversation_registry as REG

OWNER = "conversation_motivation"
MAX_INTENTIONS = 5
REFRESH_S = 600
MIN_STRENGTH = 0.08
RECONNECT_AFTER_S = 3 * 86400
GOOD_NEWS_TAGS = {"leisure", "leisure_event", "achievement", "promotion", "hired", "won", "good_news", "purchase",
                  "learned", "plan"}
BAD_NEWS_TAGS = {"missed", "rejected", "fired", "argument", "insult", "setback", "failed", "sick", "injury", "loss",
                 "humiliation", "embarrassed"}
GOSSIP_TAGS = {"rumor", "rumour", "gossip", "overheard", "witnessed"}
LONELY = {"lonely"}
LOW = {"sad", "anxious", "melancholy", "fearful", "agony"}
WARM_TRAITS = {"cooperative", "charismatic", "friendly", "sociable", "kind", "cheerful", "supportive"}


def _n(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _tick(world):
    return world.get("tick", 0)


def _spec(intention):
    return REG.intentions().get(intention) or {}


def _half_life_ticks(intention):
    return max(1.0, float(_spec(intention).get("half_life_hours", 24))) * 3600


def intentions_of(c):
    return c.setdefault("social_intentions", [])


def _rank(c):
    """Unique priorities: strongest first, then the most recently renewed, then by name."""
    lst = intentions_of(c)
    lst.sort(key=lambda i: (-i["strength"], -(i.get("renewed_tick") or 0), i["intention"], str(i.get("target_id"))))
    del lst[MAX_INTENTIONS:]
    for n, i in enumerate(lst, 1):
        i["priority"] = n


def decay(c, world):
    now = _tick(world)
    keep = []
    for i in intentions_of(c):
        last = i.get("_decayed_tick") or i.get("renewed_tick") or now
        if now > last:
            i["strength"] = round(i["strength"] * 0.5 ** ((now - last) / _half_life_ticks(i["intention"])), 4)
            i["_decayed_tick"] = now
        if i["strength"] >= MIN_STRENGTH:
            keep.append(i)
    c["social_intentions"] = keep
    _rank(c)


def raise_intention(c, world, intention, target_id=None, strength=0.5, reason="", topic=None, subject=None):
    """Raise (or renew) an intention. Returns it, or None if it didn't make the top MAX_INTENTIONS."""
    spec = _spec(intention)
    if not spec:
        return None
    if spec.get("min_age") and (c.get("age") or 99) < spec["min_age"]:
        return None
    strength = max(0.0, min(1.0, float(strength)))
    now = _tick(world)
    lst = intentions_of(c)
    for i in lst:
        if i["intention"] == intention and i.get("target_id") == target_id:
            if strength >= i["strength"] or not i.get("reason"):
                i.update(reason=reason or i.get("reason"), topic=topic or i.get("topic"), subject=subject or i.get("subject"))
            i["strength"] = round(max(i["strength"], strength), 4)
            i["renewed_tick"] = i["_decayed_tick"] = now
            _rank(c)
            return i
    if len(lst) >= MAX_INTENTIONS and strength <= min(x["strength"] for x in lst):
        return None
    item = {"intention": intention, "target_id": target_id, "strength": round(strength, 4), "reason": reason,
            "topic": topic, "subject": subject, "since_tick": now, "renewed_tick": now, "_decayed_tick": now}
    lst.append(item)
    _rank(c)
    return item if item in intentions_of(c) else None


def drop(c, intention, target_id=None):
    c["social_intentions"] = [i for i in intentions_of(c)
                              if not (i["intention"] == intention and i.get("target_id") == target_id)]
    _rank(c)


def acted_on(c, world, intention, target_id=None):
    """A conversation served it: most of it is spent (what's left fades as usual)."""
    for i in intentions_of(c):
        if i["intention"] == intention and i.get("target_id") in (target_id, None):
            i["strength"] = round(i["strength"] * 0.3, 4)
            i["_decayed_tick"] = _tick(world)
    decay(c, world)


# ── who matters to them ───────────────────────────────────────────────────────────────────────────────────────────────

def _rel(c, oid):
    return (c.get("relationships") or {}).get(oid) or {}


def _warmth(c, oid):
    r = _rel(c, oid)
    return (_n(r.get("friendship")) + _n(r.get("trust"))) / 200.0


def _household(c, world):
    chars = world.get("characters") or {}
    return [o for oid, o in chars.items() if oid != c.get("id") and c.get("household_id")
            and o.get("household_id") == c.get("household_id") and o.get("alive", True)]


def _confidant(c, world, exclude=()):
    """Who they'd turn to: a partner, else the warmest person they know (household counts)."""
    chars = world.get("characters") or {}
    pid = c.get("partner_id") or c.get("spouse_id")
    if pid in chars and pid not in exclude:
        return pid
    best, best_w = None, 0.15
    for oid in list((c.get("relationships") or {}).keys()) + [o["id"] for o in _household(c, world)]:
        if oid in exclude or oid not in chars or oid == c.get("id") or chars[oid].get("is_workplace_npc"):
            continue
        w = _warmth(c, oid) + (0.3 if chars[oid].get("household_id") == c.get("household_id") else 0)
        if (chars[oid].get("age") or 30) < 13 and (c.get("age") or 30) >= 18:
            w -= 0.4                                       # grown-ups don't unload on young children
        if w > best_w:
            best, best_w = oid, w
    return best


def _clause(text, n=80):
    t = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".!")
    return (t[:n].rsplit(" ", 1)[0] + "...") if len(t) > n else t


# ── raising them from life ───────────────────────────────────────────────────────────────────────────────────────────

def refresh(c, world):
    """Raise the intentions this character's life gives them right now (and let the old ones fade)."""
    if c.get("alive") is False or c.get("is_workplace_npc"):
        return
    decay(c, world)
    chars = world.get("characters") or {}
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    emotion = c.get("emotion") or ""
    now = _tick(world)

    # grievances and things that need repairing with someone
    worst = {}
    for g in c.get("grievances") or []:
        oid = g.get("caused_by")
        if oid in chars:
            worst[oid] = max(worst.get(oid, 0.0), _n(g.get("weight")))
    for oid, w in worst.items():
        raise_intention(c, world, "resolve_tension", oid, 0.3 + 0.25 * min(2.0, w),
                        f"something {chars[oid].get('name', 'they').split(' ')[0]} did is still bothering you",
                        topic="people.between_us")
    for oid, rep in (c.get("wants_to_repair") or {}).items():
        if oid not in chars:
            continue
        sorry = bool(traits & {"forgiving", "cooperative", "empathetic", "compassionate", "diplomatic", "guilt_prone"})
        raise_intention(c, world, "make_amends" if sorry else "resolve_tension", oid, 0.55,
                        _clause((rep or {}).get("recalled")) or "things have been bad between you",
                        topic="people.between_us", subject=(rep or {}).get("topic"))

    # something to get off their chest: told to someone else, not to the person it's about
    for v in (c.get("_wants_to_vent") or [])[-2:]:
        about = v.get("about")
        who = _confidant(c, world, exclude={about})
        if who:
            raise_intention(c, world, "seek_reassurance", who, 0.45, "you need to vent",
                            subject=re.sub(r"\s*\(unresolved\)", "", str(v.get("what") or "")))

    # worry, stress, a low mood: support from the person they'd turn to
    stress = _n(c.get("stress"))
    if stress >= 60 or emotion in LOW or c.get("worries"):
        who = _confidant(c, world)
        if who:
            raise_intention(c, world, "seek_reassurance", who, min(1.0, 0.3 + stress / 200 + (0.2 if emotion in LOW else 0)),
                            f"you're {emotion or 'stressed'} and could use some support")

    # lonely: anyone's company
    if emotion in LONELY or "lonely" in traits or _n((c.get("social") or {}).get("loneliness")) > 60:
        raise_intention(c, world, "seek_companionship", None, 0.55, "you're lonely")

    # attraction: someone they're drawn to (grown-ups, never family)
    if (c.get("age") or 0) >= 16:
        for oid, r in (c.get("relationships") or {}).items():
            if oid in chars and not r.get("kinship") and max(_n(r.get("attraction")), _n(r.get("romantic_interest"))) >= 45 \
                    and (chars[oid].get("age") or 0) >= 16:
                raise_intention(c, world, "flirt", oid, 0.3 + _n(r.get("attraction")) / 200,
                                f"you're drawn to {chars[oid].get('name', 'them').split(' ')[0]}")

    # people they haven't caught up with today, and friends not seen for days
    talked = c.get("_talked") or {}
    try:
        from core.clock import now_ts
        now_s = now_ts(world)
    except Exception:                                     # noqa: BLE001
        now_s = None
    for o in _household(c, world):
        try:
            from systems.catch_up import checkin_due
            why = checkin_due(c, o, world)
        except Exception:                                 # noqa: BLE001
            why = None
        if why:
            raise_intention(c, world, "catch_up", o["id"], 0.3, why)
    if now_s is not None:
        for oid, r in (c.get("relationships") or {}).items():
            if oid in chars and _n(r.get("friendship")) >= 40 and oid in talked and now_s - talked[oid] >= RECONNECT_AFTER_S:
                raise_intention(c, world, "reconnect", oid, 0.4, "you haven't talked in days")

    # what happened to them since the last look: good news to share, a setback to confide, something about someone
    since = c.get("_motivation_seen_tick", now - REFRESH_S)
    for m in c.get("memories") or []:
        if not isinstance(m, dict) or (m.get("tick") or 0) <= since or (m.get("importance") or 0) < 0.45:
            continue
        tags = set(m.get("tags") or [])
        text = _clause(m.get("text"))
        topic = (m.get("topics") or [None])[0]
        if tags & GOOD_NEWS_TAGS and _n(m.get("emotional_impact")) >= 0:
            who = _confidant(c, world)
            if who:
                raise_intention(c, world, "share_excitement", who, 0.5, "something good happened", topic=topic, subject=text)
        elif tags & BAD_NEWS_TAGS or _n(m.get("emotional_impact")) < -0.3:
            who = _confidant(c, world)
            if who:
                kind = "confide" if _warmth(c, who) >= 0.45 else "seek_reassurance"
                raise_intention(c, world, kind, who, 0.5, "something has been weighing on you", topic=topic, subject=text)
        elif tags & GOSSIP_TAGS:
            about = set(m.get("people") or [])
            who = _confidant(c, world, exclude=about)
            if who:
                raise_intention(c, world, "gossip", who, 0.35, "you heard something", topic="people.gossip", subject=text)
    c["_motivation_seen_tick"] = now

    # something on their plate they'd like a hand with
    for i in c.get("active_intentions") or []:
        if i.get("category") in ("chores", "errand", "errands", "household") or i.get("type") == "ask_for_ride":
            who = i.get("target_id") or _confidant(c, world)
            if who and who in chars:
                raise_intention(c, world, "ask_for_help", who, 0.45,
                                i.get("reason") or "you could use a hand", subject=str(i.get("type") or "").replace("_", " "))
            break

    # threads: a question they never got an answer to, or news of their own they haven't passed on
    # (systems/conversation_threads.py)
    try:
        from systems.conversation_threads import of as _threads_of
        for oid, t in list(_threads_of(world, c.get("id"), ("awaiting_response", "developing"))):
            if oid not in chars:
                continue
            strength = 0.35 + 0.45 * _n(t.get("weight"))
            first = chars[oid].get("name", "them").split(" ")[0]
            if t["state"] == "awaiting_response" and (t.get("open_question") or {}).get("asked_by") == c.get("id"):
                raise_intention(c, world, "catch_up", oid, strength, f"you never heard from {first} how {t['subject']} "
                                f"turned out", topic=t.get("topic"), subject=t["subject"])
            elif t["state"] == "developing" and t.get("whose") == c.get("id"):
                kind = "share_excitement" if t.get("news_good") else \
                    ("confide" if _warmth(c, oid) >= 0.45 else "catch_up")
                raise_intention(c, world, kind, oid, strength, f"there's news about {t['subject']} you haven't told "
                                f"{first}", topic=t.get("topic"), subject=t["subject"])
    except Exception as exc:                              # noqa: BLE001
        print(f"[motivation] threads: {exc!r}")

    # personality: wanting attention, wanting to share opinions, wanting to get to know people
    if traits & {"validation_seeking", "attention_seeking", "narcissistic", "dramatic"}:
        raise_intention(c, world, "get_attention", None, 0.3, "you'd like someone to notice you")
    if traits & {"opinionated", "fanatical", "outspoken"}:
        strong = [k for k, hist in (c.get("opinions") or {}).items()
                  if isinstance(hist, list) and hist and abs(_n(hist[-1].get("stance"))) >= 1 and _n(hist[-1].get("confidence")) >= 0.8]
        if strong:
            raise_intention(c, world, "seek_validation", None, 0.3, "you have opinions you want heard",
                            subject=str(strong[0]).replace("_", " "))
    if traits & WARM_TRAITS:
        acquaint = [oid for oid, r in (c.get("relationships") or {}).items()
                    if oid in chars and 5 <= _n(r.get("friendship")) < 40 and not r.get("kinship")]
        if acquaint:
            oid = sorted(acquaint)[now // 86400 % len(acquaint)]
            raise_intention(c, world, "bond", oid, 0.25, "you'd like to get to know them better")


def refresh_all(world, entry=None):
    for c in (world.get("characters") or {}).values():
        try:
            refresh(c, world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[conversation_motivation] {c.get('id')}: {exc!r}")


# ── which one, with this person ───────────────────────────────────────────────────────────────────────────────────────

# intentions aimed at "anyone" need some closeness for these
_NEEDS_CLOSENESS = {"seek_reassurance": 1, "confide": 2, "gossip": 1, "get_attention": 0, "seek_validation": 0,
                    "seek_companionship": 0}


def for_partner(c, other, world):
    """The intention c acts on with other now: one aimed at them, else an "anyone" one that suits them, else a light
    default (catch up with people they know, keep company with others). Returns a dict (never None)."""
    oid = (other or {}).get("id")
    decay(c, world)
    best = None
    for i in intentions_of(c):
        if i.get("target_id") == oid:
            best = i
            break
    if best is None:
        from systems.conversation_topics import closeness_level
        level = closeness_level(c, other or {})
        for i in intentions_of(c):
            if i.get("target_id") is None and level >= _NEEDS_CLOSENESS.get(i["intention"], 1):
                best = i
                break
    if best is not None:
        return dict(best)
    known = oid in (c.get("relationships") or {}) or (c.get("household_id") and c.get("household_id") == (other or {}).get("household_id"))
    return {"intention": "catch_up" if known else "seek_companionship", "target_id": oid, "strength": 0.15,
            "priority": None, "reason": "you're just talking", "default": True}


_scheduler.register_recurring(OWNER, refresh_all, REFRESH_S, offset=300)
