"""
systems/conversation_topics.py -- what a conversation is about: a topic from the registry, with a subject from the
character's own world.

Topics live in simulations/<sim>/conversation_topics.json (systems/conversation_registry.py). Each names a subject
resolver; a topic with nothing to fill it is not offered -- "work" becomes "the shift at the hospital", "chores" becomes
"the living room", "gossip" becomes what they heard about a neighbour.

    candidates(c, other, world, intention=None, act=None)  [{topic, label, subject, event, when, weight}]
    pick(c, other, world, intention=None, act=None, rng)   one of them, weighted
    tag_text(text)                                         the topic ids whose keywords a text mentions (memories
                                                           get these when written -- brain/memory.py)
    recall(c, keywords=None, topic=None, scope="short"|"long", with_id=None)   a short clause from memory
    note_talked(c, other_id, topic, world)                 the pair's cooldown on that topic

Sensitivity (0-3) is how close two people must be before a topic comes up unprompted (closeness_level()).
"""

import random
import re
import zlib

from systems import conversation_registry as REG

SHORT_TERM_TICKS = 48 * 3600
CLOSE_LEVELS = ((0.7, 3), (0.45, 2), (0.2, 1))        # warmth -> the most sensitive topic they'd bring up
OUTSPOKEN = {"opinionated", "fanatical", "outspoken", "blunt", "tactless"}


# ── small helpers ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _first(c):
    return str((c or {}).get("name") or (c or {}).get("id") or "them").split(" ")[0]


def _rel(c, oid):
    return ((c.get("relationships") or {}).get(oid) or {}) if oid else {}


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _pretty(s):
    return str(s or "").replace("_", " ").strip()


def _stable_choice(seq, *seed):
    seq = list(seq)
    if not seq:
        return None
    return seq[zlib.crc32("|".join(str(s) for s in seed).encode()) % len(seq)]


def _day(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"


def _chars(world):
    return world.get("characters") or {}


def closeness_level(c, other):
    """0-3: the most sensitive topic c would bring up with other unprompted."""
    rel = _rel(c, (other or {}).get("id"))
    warmth = (_num(rel.get("friendship")) + _num(rel.get("trust"))) / 200.0
    level = 0
    for at, lv in CLOSE_LEVELS:
        if warmth >= at:
            level = lv
            break
    if rel.get("kinship") or (c.get("household_id") and c.get("household_id") == (other or {}).get("household_id")):
        level = max(level, 2)
    if rel.get("kinship") == "spouse" or "spouse" in (rel.get("labels") or []) or c.get("partner_id") == (other or {}).get("id"):
        level = 3
    if set(c.get("traits") or []) & OUTSPOKEN:
        level = min(3, level + 1)
    return level


# ── memory: topic tags and recall ─────────────────────────────────────────────────────────────────────────────────────

_kw_cache = {"key": None, "rx": {}}


def _keyword_rx():
    tops = REG.topics()
    key = id(tops)
    if _kw_cache["key"] != key:
        rx = {}
        for tid, t in tops.items():
            words = [re.escape(w.lower()) for w in t.get("keywords") or [] if w]
            if words:
                rx[tid] = re.compile(r"\b(" + "|".join(words) + r")\b", re.I)
        _kw_cache.update(key=key, rx=rx)
    return _kw_cache["rx"]


def tag_text(text):
    """The topic ids whose keywords the text mentions."""
    if not text or not isinstance(text, str):
        return []
    return [tid for tid, rx in _keyword_rx().items() if rx.search(text)]


def _clause(text, n=90):
    t = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".!")
    if len(t) > n:
        t = t[:n].rsplit(" ", 1)[0] + "..."
    return t[:1].lower() + t[1:] if t[:2] != "I " else t


def recall(c, world, keywords=None, topic=None, scope="short", with_id=None):
    """A short clause from a memory that relates: by keyword when keywords are given, else by the topic tag memories
    get when they're written. scope "short": the last 48 sim hours; "long": older, and long-term memory."""
    tick = world.get("tick", 0)
    rx = re.compile(r"\b(" + "|".join(re.escape(k.lower()) for k in keywords) + r")\b", re.I) if keywords else None
    mems = list(c.get("memories") or [])
    if scope == "long":
        mems = mems + list(c.get("long_term_memory") or [])
    for m in sorted(mems, key=lambda m: -(m.get("tick") or 0)):
        if not isinstance(m, dict):
            continue
        age = tick - (m.get("tick") or 0)
        if scope == "short" and age > SHORT_TERM_TICKS:
            break
        if scope == "long" and age <= SHORT_TERM_TICKS and m not in (c.get("long_term_memory") or []):
            continue
        if m.get("kind") in ("sighting",) or "sighting" in (m.get("tags") or []):
            continue
        if with_id and with_id not in (m.get("people") or []):
            continue
        text = m.get("text") or ""
        if rx is not None:
            if not rx.search(text):
                continue
        elif topic and topic not in (m.get("topics") or []):
            continue
        elif not topic and not with_id:
            continue
        if (m.get("importance") or 0) < 0.3:
            continue
        return _clause(text)
    return None


# ── subject resolvers: (c, other, world, topic) -> {"subject", "event"?, "when"?} or None ─────────────────────────────

def _latest_summary(c, kind=None, reason=None, max_age_ticks=36 * 3600, world=None):
    tick = (world or {}).get("tick", 0)
    for s in reversed(c.get("offgrid_summaries") or []):
        if world and tick - (s.get("end_tick") or 0) > max_age_ticks:
            break
        if (reason and s.get("reason") == reason) or (kind and s.get("kind") == kind):
            return s
    return None


def _r_the_day(c, other, world, t):
    return {"subject": "today"}


def _r_weather(c, other, world, t):
    w = world.get("weather") or {}
    label = w.get("label") or w.get("condition")
    return {"subject": f"the weather ({label})" if label else "the weather", "weather": _weather_word(w)} if label else None


def _weather_word(w):
    cond = str((w or {}).get("condition") or "").lower()
    return {"rain": "Raining", "rainy": "Raining", "snow": "Snowing", "snowy": "Snowing", "cloudy": "Grey",
            "sunny": "Sunny", "clear": "Clear skies", "storm": "Stormy", "fog": "Foggy", "windy": "Windy"}.get(cond, "This weather")


def _r_food(c, other, world, t):
    meal = c.get("last_meal") or {}
    name = meal.get("name") or meal.get("recipe") if isinstance(meal, dict) else None
    return {"subject": _pretty(name)} if name else None


def _next_plan(who, world):
    from systems import dated_plans as DP
    today, now = DP.today_key(world), DP.now_minutes(world)
    for p in sorted(who.get("dated_plans") or [], key=lambda p: (p.get("date", ""), p.get("start", ""))):
        if p.get("date") > today or (p.get("date") == today and (DP.minutes_of(p.get("start")) or 0) >= now):
            return p
    return None


def _r_plans(c, other, world, t):
    for who in (other, c):
        p = _next_plan(who, world)
        if p:
            return {"subject": str(p.get("label") or _pretty(p.get("activity"))).lower(), "when": _when(p, world)}
    return {"subject": "later"}


def _when(p, world):
    from systems import dated_plans as DP
    if p.get("date") == DP.today_key(world):
        return f"at {p.get('start')}"
    return f"on {DP.weekday_of(p['date']).capitalize()} at {p.get('start')}"


def _r_sleep(c, other, world, t):
    fat = _num((c.get("health") or {}).get("fatigue"))
    return {"subject": "how tired you are"} if fat > 0.5 else None


def _r_chores(c, other, world, t):
    try:
        from systems.chores import worst_zone_below_threshold
        zone = worst_zone_below_threshold(world, c)
    except Exception:                                     # noqa: BLE001
        zone = None
    if zone:
        return {"subject": "the " + _pretty(str(zone).split(":")[-1].rsplit("_", 1)[0])}
    for a in c.get("agreements") or []:
        if (a.get("kind") in ("task", "once")) and any(x in (a.get("obligation") or "").lower() for x in ("clean", "dish", "laundry", "tidy")):
            if a.get("responsible") == (other or {}).get("id"):
                return {"subject": str(a.get("obligation")).lower()}
    return None


def _r_repairs(c, other, world, t):
    home = ((world.get("households") or {}).get(c.get("household_id")) or {}).get("home_id")
    for p in world.get("props") or []:
        if p.get("building_id") == home and (p.get("broken") or (p.get("states") or {}).get("broken")):
            return {"subject": "the " + _pretty(p.get("template")).split(" ")[0]}
    return None


def _r_children(c, other, world, t):
    chars = _chars(world)
    kids = [chars[k] for k in c.get("dependents") or [] if k in chars and k != (other or {}).get("id")]
    if not kids:
        return None
    kid = _stable_choice(kids, c.get("id"), _day(world))
    return {"subject": _first(kid)}


def _r_relative(c, other, world, t):
    chars = _chars(world)
    kin = [oid for oid, r in (c.get("relationships") or {}).items()
           if r.get("kinship") and oid != (other or {}).get("id") and oid in chars]
    if not kin:
        return None
    return {"subject": _first(chars[_stable_choice(kin, c.get("id"), _day(world))])}


def _r_work_day(c, other, world, t):
    for who, you in ((other, "your"), (c, "my")):
        s = _latest_summary(who, reason="work", world=world)
        if s:
            job = (who.get("job") or {}).get("title") if isinstance(who.get("job"), dict) else None
            return {"subject": f"{you} shift" + (f" at the {_pretty(job).lower()} job" if job else "")}
    if (other.get("job") or c.get("job")):
        return {"subject": "work"}
    return None


def _r_colleague(c, other, world, t):
    try:
        from systems.offgrid import _find_colleagues
        names = _find_colleagues(c, world, limit=3)
    except Exception:                                     # noqa: BLE001
        names = []
    names = [n for n in names if isinstance(n, str)]
    return {"subject": _stable_choice(names, c.get("id"), _day(world)).split(" ")[0]} if names else None


def _r_career(c, other, world, t):
    if c.get("job_searching"):
        return {"subject": "the job hunt"}
    mem = recall(c, world, keywords=t.get("keywords"), scope="long")
    return {"subject": mem} if mem else None


def _r_school_day(c, other, world, t):
    for who in (other, c):
        s = _latest_summary(who, reason="school", world=world)
        if s or who.get("current_school"):
            return {"subject": "school"}
    return None


def _r_homework(c, other, world, t):
    from systems import dated_plans as DP
    for who, you in ((other, "your homework"), (c, "my homework")):
        if DP.plans_on(who, DP.today_key(world), activity="homework"):
            return {"subject": you}
    return None


def _membership(who):
    ms = who.get("leisure_activities") or []
    return ms[0] if ms else None


def _r_lessons(c, other, world, t):
    for who in (other, c):
        m = next((m for m in who.get("leisure_activities") or [] if m.get("format") == "private"), None)
        if m:
            return {"subject": str(m.get("label")).lower()}
    return None


def _r_leisure_membership(c, other, world, t):
    for who in (other, c):
        m = _membership(who)
        if m:
            label = str(m.get("label") or "").lower()
            return {"subject": label + (f" with {m['group_name']}" if m.get("group_name") else "")}
    return None


def _r_illness(c, other, world, t):
    for who, whose in ((other, "you"), (c, "me")):
        h = who.get("health") or {}
        conds = [x for x in h.get("conditions") or [] if x]
        if conds:
            cond = conds[0]
            return {"subject": _pretty(cond.get("name") if isinstance(cond, dict) else cond)}
        if h.get("sick"):
            return {"subject": "being ill"}
    return None


def _r_doctor(c, other, world, t):
    for who in (c, other):
        for reason in ("doctor", "hospital"):
            if _latest_summary(who, reason=reason, max_age_ticks=7 * 86400, world=world):
                return {"subject": "the " + ("doctor's appointment" if reason == "doctor" else "hospital visit")}
    return None


def _r_fitness(c, other, world, t):
    if _latest_summary(c, reason="gym", max_age_ticks=3 * 86400, world=world):
        return {"subject": "the gym"}
    hob = set(c.get("hobbies") or []) & set((t.get("drawn_to") or {}).get("hobbies") or [])
    return {"subject": _pretty(sorted(hob)[0])} if hob else None


def _events_for(c, other, world):
    from systems import dated_plans as DP
    today = DP.today_key(world)
    evs = []
    for ev in (world.get("leisure_events") or {}).values():
        if ev.get("date", "") < today:
            continue
        involved = {c.get("id"), (other or {}).get("id")} & (set(ev.get("performers") or []) | set(ev.get("audience") or []))
        if involved:
            evs.append(ev)
    return sorted(evs, key=lambda e: (e.get("date"), e.get("start")))


def _r_leisure_event(c, other, world, t):
    from systems import dated_plans as DP
    evs = _events_for(c, other, world)
    if not evs:
        return None
    ev = evs[0]
    when = f"at {ev['start']}" if ev["date"] == DP.today_key(world) else f"on {DP.weekday_of(ev['date']).capitalize()}"
    return {"subject": ev.get("title"), "event": f"the {str(ev.get('label', 'event')).lower()}", "when": when}


def _r_outfit(kind):
    """What other is wearing, when it stands out to c the right way (systems/outfits.py) -- and c is the kind to say."""
    def resolve(c, other, world, t):
        if not other:
            return None
        from systems.outfits import notable, would_say
        got = notable(c, other, world)
        if not got or got[0] != kind or not would_say(c, other, kind, world):
            return None
        return {"subject": got[1]}
    return resolve


def _r_trends(c, other, world, t):
    """What everyone's talking about -- the trend they keep coming across (systems/trends.py)."""
    from systems.trends import topic_subject
    return topic_subject(c, other, world)


def _r_upcoming(c, other, world, t):
    hit = _r_leisure_event(c, other, world, t)
    if hit:
        return hit
    for who in (c, other):
        p = _next_plan(who, world)
        if p and p.get("activity") in ("leisure_activity", "attend_event"):
            return {"subject": p.get("label"), "event": p.get("label"), "when": _when(p, world)}
    return None


def _r_hobby(c, other, world, t):
    mine, theirs = set(c.get("hobbies") or []), set((other or {}).get("hobbies") or [])
    shared = sorted(mine & theirs)
    pick = shared[0] if shared else _stable_choice(sorted(mine), c.get("id"), _day(world))
    return {"subject": _pretty(pick), "hobby": _pretty(pick)} if pick else None


def _r_sports(c, other, world, t):
    teams = c.get("supported_teams") or {}
    team = next(iter(teams.values()), None) if isinstance(teams, dict) else (teams[0] if teams else None)
    if isinstance(team, dict):
        team = team.get("name")
    lt = c.get("local_team") or {}
    if not team and lt:
        team = _pretty(next(iter(lt.values()))).replace("local ", "")
    return {"subject": str(team)} if team else None


def _r_politics(c, other, world, t):
    el = world.get("election") or {}
    if el.get("active") or el.get("campaign_active"):
        return {"subject": "the election"}
    if el.get("result"):
        from systems.politics import parties
        return {"subject": f"the {(parties(world).get(el['result']) or {}).get('name') or el['result']} winning the election"}
    return None


_RELIGIOUS = {"christian", "catholic", "protestant", "muslim", "jewish", "hindu", "buddhist", "atheist", "agnostic",
              "spiritual", "pagan"}


def _r_religion(c, other, world, t):
    b = [x for x in c.get("held_beliefs") or [] if isinstance(x, str) and x.lower() in _RELIGIOUS]
    return {"subject": "being " + b[0]} if b else None


def _r_rumor(c, other, world, t):
    rumors = world.get("rumors") or []
    rumors = list(rumors.values()) if isinstance(rumors, dict) else rumors
    by_id = {r.get("id"): r for r in rumors if isinstance(r, dict)}
    best, best_c = None, -1
    for rid, info in (c.get("known_rumours") or {}).items():
        r = by_id.get(rid)
        if not r or r.get("subject_id") in (c.get("id"), (other or {}).get("id")):
            continue
        conf = _num((info or {}).get("confidence"))
        if conf > best_c:
            best, best_c = r, conf
    if not best:
        return None
    subj = _chars(world).get(best.get("subject_id")) or {}
    return {"subject": f"{_first(subj)} -- {_clause(best.get('claim'), 70)}"}


def _r_mutual_contact(c, other, world, t):
    chars = _chars(world)
    mine = {oid for oid, r in (c.get("relationships") or {}).items() if _num(r.get("friendship")) > 10}
    theirs = {oid for oid, r in ((other or {}).get("relationships") or {}).items() if _num(r.get("friendship")) > 10}
    both = sorted((mine & theirs) - {c.get("id"), (other or {}).get("id")})
    both = [b for b in both if b in chars]
    return {"subject": _first(chars[_stable_choice(both, c.get("id"), other.get("id"), _day(world))])} if both else None


def _r_relationships(c, other, world, t):
    chars = _chars(world)
    crush = c.get("_crush") or {}
    cid = crush.get("target_id") if isinstance(crush, dict) else None
    if cid and cid in chars and cid != (other or {}).get("id"):
        return {"subject": _first(chars[cid])}
    pid = c.get("partner_id") or c.get("spouse_id")
    if pid and pid in chars and pid != (other or {}).get("id"):
        return {"subject": _first(chars[pid])}
    return None


def _r_between_us(c, other, world, t):
    oid = (other or {}).get("id")
    rep = (c.get("wants_to_repair") or {}).get(oid) or {}
    if rep.get("topic"):
        return {"subject": str(rep["topic"]).lower()}
    for g in sorted(c.get("grievances") or [], key=lambda g: -_num(g.get("weight"))):
        if g.get("caused_by") == oid:
            d = g.get("details") or {}
            what = d.get("commitment") or d.get("what") or _pretty(g.get("event_type"))
            return {"subject": str(what).lower()}
    for v in reversed(c.get("_wants_to_vent") or []):
        if v.get("about") == oid:
            return {"subject": re.sub(r"\s*\(unresolved\)", "", str(v.get("what") or "")).lower()}
    return None


def _r_media(c, other, world, t):
    for rec in reversed(c.get("screen_log") or []):
        if rec.get("activity") in ("watch_tv", "browse_web", "watch_video") and rec.get("what"):
            return {"subject": _clause(rec["what"], 60)}
    return None


def _r_pool(c, other, world, t):
    pool = t.get("pool") or []
    pick = _stable_choice(pool, c.get("id"), (other or {}).get("id"), _day(world), t.get("label"))
    return {"subject": pick} if pick else None


def _r_memory(c, other, world, t):
    mem = recall(c, world, keywords=t.get("keywords"), scope="short") or recall(c, world, keywords=t.get("keywords"), scope="long")
    return {"subject": mem} if mem else None


RESOLVERS = {
    "the_day": _r_the_day, "weather": _r_weather, "food": _r_food, "plans": _r_plans, "sleep": _r_sleep,
    "chores": _r_chores, "repairs": _r_repairs, "children": _r_children, "relative": _r_relative,
    "work_day": _r_work_day, "colleague": _r_colleague, "career": _r_career, "school_day": _r_school_day,
    "homework": _r_homework, "lessons": _r_lessons, "leisure_membership": _r_leisure_membership,
    "illness": _r_illness, "doctor": _r_doctor, "fitness": _r_fitness, "upcoming": _r_upcoming,
    "leisure_event": _r_leisure_event, "hobby": _r_hobby, "sports": _r_sports, "politics": _r_politics,
    "religion": _r_religion, "rumor": _r_rumor, "mutual_contact": _r_mutual_contact,
    "relationships": _r_relationships, "between_us": _r_between_us, "media": _r_media,
    "outfit_compliment": _r_outfit("compliment"), "outfit_tease": _r_outfit("tease"),
    "trends": _r_trends,
}


def resolve(c, other, world, topic_id):
    """The subject for this topic between these two, or None when there's nothing real to talk about."""
    t = REG.topics().get(topic_id)
    if not t:
        return None
    fn = RESOLVERS.get(t.get("subject"))
    hit = None
    try:
        hit = fn(c, other, world, t) if fn else None
    except Exception as exc:                              # noqa: BLE001
        print(f"[conversation_topics] {topic_id}: {exc!r}")
    if not hit and t.get("pool"):
        hit = _r_pool(c, other, world, t)
    if not hit:
        hit = _r_memory(c, other, world, t)
    return hit


# ── picking ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _cooled(c, other_id, topic_id, t, world):
    last = ((c.get("_topics_talked") or {}).get(other_id) or {}).get(topic_id)
    return last is not None and world.get("tick", 0) - last < float(t.get("cooldown_hours", 24)) * 3600


def note_talked(c, other_id, topic_id, world):
    if not (c and other_id and topic_id):
        return
    c.setdefault("_topics_talked", {}).setdefault(other_id, {})[topic_id] = world.get("tick", 0)


def _drawn(c, t):
    d = t.get("drawn_to") or {}
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    score = 1.5 * len(traits & set(d.get("traits") or [])) + 1.5 * len(set(c.get("hobbies") or []) & set(d.get("hobbies") or []))
    if d.get("jobs") and c.get("job"):
        score += 1.0
    return score


def candidates(c, other, world, intention=None, act=None):
    """The topics c could bring up with other now, each with its subject and a weight."""
    from systems import conversation_registry as R
    want = (R.intentions().get(intention) or {}) if intention else {}
    level = closeness_level(c, other)
    out = []
    from systems.family_roles import is_child, in_charge_of
    kid_to_boss = bool(other) and is_child(c) and in_charge_of(world, other, c)
    for tid, t in REG.topics().items():
        if int(t.get("sensitivity", 0)) > level:
            continue
        if kid_to_boss and (t.get("category") == "household" or tid.startswith("household.")):
            continue                                      # a child doesn't bring up the housework with Mom
        min_age = int(t.get("min_age", 0))
        if (c.get("age") or 99) < min_age or ((other or {}).get("age") or 99) < min_age:
            continue
        if other and _cooled(c, other.get("id"), tid, t, world):
            continue
        types = {R.act_of(k): v for k, v in (t.get("types") or {}).items()}
        if act and act not in types:
            continue
        w = 1.0 + (types.get(act, 0) if act else max(types.values() or [1])) * 0.5
        if want:
            if tid in (want.get("topics") or []):
                w += 3.0
            elif tid.split(".")[0] in {x.split(".")[0] for x in want.get("topics") or []}:
                w += 1.0
        w += _drawn(c, t)
        hit = resolve(c, other, world, tid)
        if not hit:
            continue
        out.append({"topic": tid, "label": t.get("label"), "weight": round(w, 2), **hit})
    if other:
        out += _thread_candidates(c, other, world, want, act, level)
    return out


_THREAD_PULL = {"awaiting_response": 4.0, "developing": 4.0, "ongoing": 2.0, "introduced": 2.5}


def _thread_candidates(c, other, world, want, act, level):
    """Live threads between them (systems/conversation_threads.py) are things they come back to: a question left
    open, news not yet passed on, something mentioned last time."""
    from systems import conversation_registry as R
    try:
        from systems.conversation_threads import between
    except Exception:                                     # noqa: BLE001
        return []
    out = []
    for th in between(world, c.get("id"), other.get("id"))[:4]:
        st, whose = th.get("state"), th.get("whose")
        if st == "developing" and whose != c.get("id"):
            continue                                      # their news isn't c's to bring up
        q = th.get("open_question") or {}
        if st == "awaiting_response" and q.get("asked_by") not in (c.get("id"), None):
            continue
        tid = th.get("topic")
        if tid not in REG.topics():
            tid = "daily_life.the_day" if whose else "people.between_us"
        t = REG.topics().get(tid) or {}
        if int(t.get("sensitivity", 0)) > level or _cooled(c, other.get("id"), tid, t, world):
            continue
        types = {R.act_of(k) for k in (t.get("types") or {})}
        if act and types and act not in types and act not in ("inquiry", "share", "smalltalk"):
            continue
        w = _THREAD_PULL.get(st, 1.0) + 3.0 * float(th.get("weight") or 0)
        if want and tid in (want.get("topics") or []):
            w += 1.0
        out.append({"topic": tid, "label": t.get("label"), "weight": round(w, 2), "subject": th["subject"],
                    "thread_id": th["id"], "thread_state": st, "source": "thread"})
    return out


_PICK_CACHE = {}
_PICK_CACHE_MAX = 2000


def pick(c, other, world, intention=None, act=None, rng=None, prefer=None):
    """One topic for c with other: weighted by the intention, the act, what draws them, and freshness. Worked out once
    per pair (and intention, act) every ten sim minutes -- the prompt asks for it often."""
    key = (c.get("id"), (other or {}).get("id"), intention, act, prefer, int(world.get("tick", 0)) // 600)
    if rng is None and key in _PICK_CACHE:
        return _PICK_CACHE[key]
    hit = _pick(c, other, world, intention, act, rng, prefer)
    if rng is None:
        if len(_PICK_CACHE) >= _PICK_CACHE_MAX:
            _PICK_CACHE.clear()
        _PICK_CACHE[key] = hit
    return hit


def _pick(c, other, world, intention=None, act=None, rng=None, prefer=None):
    cands = candidates(c, other, world, intention, act)
    if prefer:
        hits = [x for x in cands if x["topic"] == prefer]
        if hits:
            return hits[0]
    if not cands:
        return None
    rng = rng or random.Random(f"{c.get('id')}:{(other or {}).get('id')}:{intention}:{int(world.get('tick', 0)) // 600}")
    return rng.choices(cands, weights=[x["weight"] for x in cands])[0]
