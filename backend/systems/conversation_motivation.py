"""
systems/conversation_motivation.py -- why a character wants to talk to someone: their social intentions.

Design: "Conversation intentions, threads and moves" (2026-12-01). An intention is what a character wants from a person
right now (simulations/<sim>/conversation_intentions.json: catch_up, seek_reassurance, share_excitement, confide,
resolve_tension, make_amends, flirt, gossip, ask_for_help, ...). It exists before any line is written; starting a
conversation means acting on one that fits who is around -- drawn by strength, not always the strongest.

    c["social_intentions"] = [{"intention", "target_id" (None = anyone suitable), "strength" 0-1, "priority" 1-5,
                               "reason", "topic"?, "subject"?, "since_tick", "renewed_tick"}]

  * At most MAX_INTENTIONS, each with its own priority rank (1 = strongest; no two share one); a new one that is
    weaker than all five doesn't get in, otherwise the weakest drops off. The rank is for showing and for keeping a
    slot; it doesn't decide what's said.
  * Tension (resolve_tension, make_amends) toward at most TENSION_MAX_PEOPLE people, raised only by grievances that
    add up to GRIEVANCE_MIN and scaled up to GRIEVANCE_FULL (systems/grievances.py's weights).
  * Once a conversation served one (acted_on), its source can't renew it for SPENT_COOLDOWN_S.
  * Strength halves over the intention's half_life_hours unless something renews it.
  * refresh() (every REFRESH_S, everyone) raises them from life: grievances and things to repair, what they want to
    vent about, worries and stress, loneliness, crushes, people they haven't caught up with, friends not seen for days,
    and the notable things that happened to them since the last look (their memories: good news to share, a setback to
    confide).
  * for_partner(c, other) -- the intention c acts on with this person now: a strength-weighted draw among those aimed
    at them (stable for ten minutes), else among the "anyone" ones, else a light default.
"""

from systems.states import mind
import re

from core import scheduler as _scheduler
from systems import conversation_registry as REG

OWNER = "conversation_motivation"
MAX_INTENTIONS = 5
REFRESH_S = 600
MIN_STRENGTH = 0.08
# Tension (resolve_tension / make_amends) -- 2026-12-02: every grievance raised it at 0.8 (grievance weights run 0-30+,
# systems/grievances.py; this read them as 0-2), so nine of fourteen characters had it toward three or four people and
# nothing else got a slot. Now: only grievances that add up to something, scaled to how much, toward at most two people.
TENSION = ("resolve_tension", "make_amends")
TENSION_MAX_PEOPLE = 2
GRIEVANCE_MIN = 4.0                    # summed weight against someone below this: not worth a conversation
GRIEVANCE_FULL = 30.0                  # systems/grievances.py::CONFRONT_THRESHOLD
REPAIR_STRENGTH = 0.45                 # wanting to repair things with someone (c["wants_to_repair"])
# A conversation served an intention: its source can't push it back up for this long (or it would be renewed at full
# strength at the next refresh, ten minutes later, and be the topic of every conversation with that person).
SPENT_COOLDOWN_S = 6 * 3600
PAIR_REST_S = 3600                     # after a conversation, the rest of what they wanted with that person waits this long
REST_FACTOR = 0.6
NOT_NEWS_TAGS = {"blocked", "interrupted", "failed_attempt"}   # "I couldn't manage it (...)": not news to share
RECONNECT_AFTER_S = 3 * 86400
GOOD_NEWS_TAGS = {"leisure", "leisure_event", "achievement", "promotion", "hired", "won", "good_news", "purchase",
                  "learned", "plan"}
BAD_NEWS_TAGS = {"missed", "rejected", "fired", "argument", "insult", "setback", "failed", "sick", "injury", "loss",
                 "humiliation", "embarrassed"}
GOSSIP_TAGS = {"rumor", "rumour", "gossip", "overheard", "witnessed"}
LONELY = {"lonely"}
LOW = {"sad", "depressed", "grieving", "anxious"}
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


def tension_strength(total_weight):
    """0.15 at a grievance worth talking about, up to 0.65 at the point they'd confront them."""
    return round(0.15 + 0.5 * min(1.0, max(0.0, total_weight) / GRIEVANCE_FULL), 3)


def _rank(c):
    """Unique priorities: strongest first, then the most recently renewed, then by name. The order is for showing
    (the Live tab) and for which five keep a slot; it doesn't decide what's said -- for_partner() draws by strength.
    Tension toward more than TENSION_MAX_PEOPLE people: only the strongest ones stay."""
    lst = intentions_of(c)
    lst.sort(key=lambda i: (-i["strength"], -(i.get("renewed_tick") or 0), i["intention"], str(i.get("target_id"))))
    people = []
    for i in list(lst):
        if i["intention"] in TENSION:
            if i.get("target_id") not in people:
                if len(people) >= TENSION_MAX_PEOPLE:
                    lst.remove(i)
                    continue
                people.append(i.get("target_id"))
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
    from systems.mind_review import blocks_topic, raised_from, use_world
    use_world(world)
    if blocks_topic(c, intention, target_id, subject, now):
        return None                                       # the director didn't want it (systems/mind_review.py)
    lst = intentions_of(c)
    for i in lst:
        if i["intention"] == intention and i.get("target_id") == target_id:
            if strength >= i["strength"] or not i.get("reason"):
                i.update(reason=reason or i.get("reason"), topic=topic or i.get("topic"), subject=subject or i.get("subject"))
            if (i.get("spent_tick") is not None and now - i["spent_tick"] < SPENT_COOLDOWN_S) or \
                    (i.get("rest_tick") is not None and now - i["rest_tick"] < PAIR_REST_S):
                _rank(c)                                  # just talked it through: it doesn't come straight back
                return i
            i["strength"] = round(max(i["strength"], strength), 4)
            i["renewed_tick"] = i["_decayed_tick"] = now
            _rank(c)
            return i
    if len(lst) >= MAX_INTENTIONS and strength <= min(x["strength"] for x in lst):
        return None
    item = {"intention": intention, "target_id": target_id, "strength": round(strength, 4), "reason": reason,
            "topic": topic, "subject": subject, "since_tick": now, "renewed_tick": now, "_decayed_tick": now,
            "_from": raised_from()}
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
            i["_decayed_tick"] = i["spent_tick"] = _tick(world)
    decay(c, world)


def rest_with(c, world, target_id):
    """They've just had a conversation with target_id: everything else they wanted with them eases off and isn't renewed
    for PAIR_REST_S. Live (2026-12-05): Pamela and Rachel talked eleven times in two hours -- each conversation spent the
    one intention it was about, and the next (vent, ask for help, share news, catch up) started another, every one of
    them ending up on the same household row."""
    now = _tick(world)
    for i in intentions_of(c):
        if i.get("target_id") == target_id and i.get("spent_tick") != now and \
                not (i.get("rest_tick") is not None and now - i["rest_tick"] < 60):
            i["strength"] = round(i["strength"] * REST_FACTOR, 4)
            i["_decayed_tick"] = i["rest_tick"] = now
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


def _edge(c):
    from systems.states import edge
    return edge(c)


# ── raising them from life ───────────────────────────────────────────────────────────────────────────────────────────

def refresh(c, world):
    """Raise the intentions this character's life gives them right now (and let the old ones fade)."""
    if c.get("alive") is False or c.get("is_workplace_npc"):
        return
    decay(c, world)
    c["social_intentions"] = [i for i in intentions_of(c)                 # raised from a failed plan before 2026-12-05
                              if not str(i.get("subject") or "").startswith("I couldn't manage it")]
    chars = world.get("characters") or {}
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    emotion = mind(c) or ""
    now = _tick(world)

    # a child's grievances about the household against the grown-ups in charge of them go (systems/family_roles.py;
    # worlds from before 2026-12-03 have them, and they kept a six-year-old arguing about who cleans)
    from systems.family_roles import kid_may_hold, is_child, in_charge_of
    if c.get("grievances"):
        c["grievances"] = [g for g in c["grievances"] if kid_may_hold(world, c, g.get("caused_by"), g.get("event_type")
                                                                     or g.get("type"), g.get("details"))]
    # grievances and things that need repairing with someone: what adds up to something, scaled to how much
    total = {}
    for g in c.get("grievances") or []:
        oid = g.get("caused_by")
        if oid in chars and not g.get("resolved"):
            total[oid] = total.get(oid, 0.0) + _n(g.get("weight"))
    # tension no stronger than the grievances still justify (they fade; and worlds saved before 2026-12-02 have it at
    # 0.8 toward everyone) -- unless they also want to repair things with that person
    repair = set((c.get("wants_to_repair") or {}).keys())
    for i in intentions_of(c):
        if i["intention"] in TENSION:
            w = total.get(i.get("target_id"), 0.0) * (1 + _edge(c))
            cap = tension_strength(w) if w >= GRIEVANCE_MIN else 0.0
            if i.get("target_id") in repair:
                cap = max(cap, REPAIR_STRENGTH)
            if i["strength"] > cap:
                i["strength"] = round(cap, 4)
    c["social_intentions"] = [i for i in intentions_of(c) if i["strength"] >= MIN_STRENGTH]
    _rank(c)
    # sad, irritable...: smaller things are enough (systems/states.py), and the sorry for themselves want it noticed
    e = _edge(c)
    from systems.self_pity import HIGH, level
    if level(c) >= HIGH:
        raise_intention(c, world, "get_attention", None, 0.25 + 0.15 * e, "nobody seems to notice how hard you have it")
    for oid, w in sorted(total.items(), key=lambda kv: -kv[1])[:TENSION_MAX_PEOPLE]:
        w *= 1 + e
        if w < GRIEVANCE_MIN:
            continue
        raise_intention(c, world, "resolve_tension", oid, tension_strength(w),
                        f"something {chars[oid].get('name', 'they').split(' ')[0]} did is still bothering you",
                        topic="people.between_us")
    for oid, rep in (c.get("wants_to_repair") or {}).items():
        if oid not in chars:
            continue
        sorry = bool(traits & {"forgiving", "cooperative", "empathetic", "compassionate", "diplomatic", "guilt_prone"})
        raise_intention(c, world, "make_amends" if sorry else "resolve_tension", oid, REPAIR_STRENGTH,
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
        if tags & NOT_NEWS_TAGS or str(m.get("text") or "").startswith("I couldn't manage it"):
            continue          # live: "something good happened -- I couldn't manage it (drink_water was interrupted)"
        text = _clause(m.get("text"))
        topic = (m.get("topics") or [None])[0]
        if tags & GOOD_NEWS_TAGS and "conversation" not in tags and _n(m.get("emotional_impact")) >= 0:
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
            if who in chars and is_child(c) and i.get("type") != "ask_for_ride" and in_charge_of(world, chars[who], c):
                break                                     # a child doesn't ask Mom to help them clean the house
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


def _draw(cands, c=None, credit=None):
    """The strongest; with `credit` (what they have saved up to say to this one) they take turns, each as often as it is strong. c: whose -- the director's rankings of what they talk about count (systems/mind_review.py)."""
    if not cands:
        return None
    from systems.mind_review import topic_weight

    def weight(i):
        return max(0.0, i.get("strength") or 0) * (topic_weight(c, i["intention"]) if c else 1)
    total = sum(weight(i) for i in cands)
    if total <= 0:
        return cands[0]
    if credit is None:
        return max(cands, key=weight)
    for i in cands:
        credit[i["intention"]] = round(credit.get(i["intention"], 0) + weight(i), 4)
    best = max(cands, key=lambda i: credit[i["intention"]])
    credit[best["intention"]] = round(credit[best["intention"]] - total, 4)
    for k in [k for k in credit if k not in {i["intention"] for i in cands}]:
        del credit[k]
    return best


def for_partner(c, other, world):
    """The intention c acts on with other now: one aimed at them, else an "anyone" one that suits them, else a light
    default (catch up with people they know, keep company with others). Returns a dict (never None)."""
    oid = (other or {}).get("id")
    decay(c, world)
    # The one they feel most strongly about, but not always that one: what is left unsaid counts more the next time, so a strong
    # grievance comes up most of the time and they still sometimes just catch up. The same for ten minutes (one conversation asks
    # it several times: the act, the script writer's brief, the end).
    said = c.setdefault("_brought_up", {}).get(oid) or {"credit": {}}
    fresh = "what" in said and _tick(world) - said["tick"] < 600
    from systems.mind_review import blocks_topic, use_world
    use_world(world)
    wants = [i for i in intentions_of(c)                  # none the director has ruled out (systems/mind_review.py)
             if not blocks_topic(c, i["intention"], i.get("target_id"), i.get("subject"), _tick(world), count=False)]
    best = _draw([i for i in wants if i.get("target_id") == oid and (not fresh or i["intention"] == said["what"])], c, None if fresh else said["credit"])
    if best is None:
        from systems.conversation_topics import closeness_level
        level = closeness_level(c, other or {})
        best = _draw([i for i in wants if i.get("target_id") is None
                      and level >= _NEEDS_CLOSENESS.get(i["intention"], 1)], c)
    if best is not None:
        if not fresh:
            c["_brought_up"].pop(oid, None)
            c["_brought_up"][oid] = {"what": best["intention"], "tick": _tick(world), "credit": said["credit"]}
            for k in list(c["_brought_up"])[:-20]:
                del c["_brought_up"][k]
        return dict(best)
    known = oid in (c.get("relationships") or {}) or (c.get("household_id") and c.get("household_id") == (other or {}).get("household_id"))
    return {"intention": "catch_up" if known else "seek_companionship", "target_id": oid, "strength": 0.15,
            "priority": None, "reason": "you're just talking", "default": True}


_scheduler.register_recurring(OWNER, refresh_all, REFRESH_S, offset=300)
