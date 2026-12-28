"""
systems/meters.py -- every meter a character has (0-100), what moves them, and what their traits do to that.

The user (2026-12-28): the conditions for a state of mind "need to be based in meters ... I suspect none of these can
actually kick in as it is"; and traits (permanent and dynamic) should "include modifiers to meters, 50% on loneliness
meter would mean any value added to it is cut in half".

"could we have an extendable system of meters also based in definitions/templates ... what changes a meter ... based on
tags, and then a register of tags where each tag can affect any number of meters".

All of it is in definitions.json (the Definitions page):
    meter_templates[meter]   name, description, good; decay_per_hour: points it loses every hour; per_hour: points it gets (or
                             loses) an hour by what they are doing (idle, busy, fun, fun_too_long, talking, asleep, away, or
                             awake for any but the last two); opposite_of: 100 minus another. A new one just works: it is kept, shown, moved by tags and usable in a state's conditions.
    tag_templates[tag]       {"meters": {meter: points}} -- points added, or taken off when negative
    need_templates[need]     what a weekly need (systems/lt_needs.py), or food and sleep, does: when_met: {meter: points}, once;
                             while_unmet_per_hour: {meter: points}; unmet_modifiers: {meter: percent}, as a trait's, for as long as
                             it is unmet -- from unmet_at (0-100, how badly they miss it) until it is met again
    trait_templates[trait]["meter_modifiers"]   {meter: percent} -- what is ADDED to the meter counts for that much; several
                             traits multiply. For focus, which is worked out and not added to, it counts on the meter itself.

A tag reaches them from: the tags of a memory they store; something finished (the activity's id and its category); a line said
to them ("got_" + the speech act) or by them ("gave_"); a grievance ("wronged_" + its type; without such a tag it adds anger
by how bad it was); and the events at the end of this file. The same tag again within SAME_S counts half.

    c["meters"]         the ones kept here: {meter: {"level", "tick", "log": [{tick, by, why}]}} -- joy, embarrassment, grief,
                        romance, loneliness, boredom. The others live where they always did: stress (c["stress"]), tiredness
                        (body), anger (systems/impulse.py), self-pity (systems/self_pity.py); focus is worked out.
    c["meter_levels"]   all of them as whole numbers, for the inspector

    tagged(c, world, tags, why)        something happened to them: every meter its tags move
    add(c, world, meter, by, why)      points on one meter; what is added counts by their traits, what is taken off doesn't
    level(c, meter, world)             0-100 now
    modifier(c, meter, world)          1 = as usual
"""

from core.event_bus import subscribe

HOUR = 3600
MAX = 100.0
LEAST, MOST = 0.1, 4.0
LOG_KEPT = 8
MIN_AGE = 5
NEW_AGAIN_S = 14 * 24 * HOUR          # something they haven't done for this long is new again
NEW_ONCE_S = 24 * HOUR
REAL_TALK_LINES = 6
FUN = {"entertainment", "leisure", "games", "music", "art", "sports", "social", "creative", "literary", "performing_arts",
       "culinary", "nature", "collections", "history", "romance", "romantic_physical", "social_romantic", "sexual", "media",
       "fun", "hobby", "exercise"}
FUN_TYPES = {"do_hobby", "play", "watch_tv", "watch_movie", "watch_movie_together", "read_book", "play_computer_game",
             "watch_online_videos", "watch_videos_online", "browse_social_media", "listen_to_music", "hangout"}
IDLE = {"wait", "daydream", "reflect", "sit_and_relax", "use_seat", "stand", "interact"}
SLEEP = {"sleep", "nap", "take_nap"}
TIRED_FROM, TIRED_COSTS, ANGER_COSTS = 50, 0.6, 0.2       # focus: 100 points of tiredness take 30, of anger 20
SLIGHT, GRAVE_SHARE, SLIGHT_MOST, GRAVE_MOST = 0.035, 0.055, 0.45, 0.7
SAME_S, ECHO_S = 6 * HOUR, 60          # the same tag within ECHO_S is the same thing told twice (an event and its memory)
QUEUE_KEPT = 40
MIN_IMPORTANCE = 0.25                 # a memory less important than this moves nothing


def section(world, name):
    d = (world or {}).get("definitions") or {}
    if not d.get(name):
        from core.definitions import load_definitions
        sim = (world or {}).get("sim_id")
        d = load_definitions(sim if isinstance(sim, str) else "default")
        if not d.get(name) and sim not in (None, "default"):
            d = load_definitions("default")
    return d.get(name) or {}


def meters(world=None):
    return section(world, "meter_templates")


def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _person(c):
    return bool(c) and c.get("alive") is not False and not c.get("is_workplace_npc") and _n(c.get("age") or 30) >= MIN_AGE


# ── traits ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def by_trait(c, meter, world=None):
    """{trait: percent} of what they have now -- who they are, and what their state of mind lends them."""
    from systems.states import now
    t = section(world, "trait_templates")
    out = {}
    for trait in sorted(now(c)):
        pct = ((t.get(trait) or {}).get("meter_modifiers") or {}).get(meter)
        if isinstance(pct, (int, float)) and pct != 100:
            out[trait] = pct
    return out


def by_need(c, meter, world=None):
    """{need: percent} of the needs that are going unmet."""
    unmet = (c.get("meters") or {}).get("unmet") or {}
    if not unmet:
        return {}
    t = section(world, "need_templates")
    out = {n: ((t.get(n) or {}).get("unmet_modifiers") or {}).get(meter) for n in unmet}
    return {n: p for n, p in out.items() if isinstance(p, (int, float)) and p != 100}


def modifier(c, meter, world=None):
    m = 1.0
    for pct in [*by_trait(c, meter, world).values(), *by_need(c, meter, world).values()]:
        m *= pct / 100
    return max(LEAST, min(MOST, m))


# ── needs ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

DAILY = {"food": lambda b: _n(b.get("hunger")), "sleep": lambda b: _n(b.get("fatigue"))}
WANTING, SATED = 50, 25                # a daily need counts as met when it goes from above the one to below the other


def missed(c, need):
    """0-100: how badly they miss it."""
    b = c.get("body") or {}
    if need == "sleep":
        return _tired(c)
    if need in DAILY:
        return DAILY[need](b)
    return 100 * _n(((c.get("lt_needs") or {}).get(need) or {}).get("frustration"))


def look_at_needs(c, world):
    """Which needs are unmet now: their percentages count from here, and stop the moment it is met (need_met)."""
    ms, now = c.setdefault("meters", {}), world.get("tick", 0)
    was, unmet, wanting = ms.get("unmet") or {}, {}, ms.setdefault("wanting", [])
    for need, spec in section(world, "need_templates").items():
        if spec.get("daily"):
            if need not in DAILY:
                continue
            v = DAILY[need](c.get("body") or {})
            if v >= WANTING and need not in wanting:
                wanting.append(need)
            elif v < SATED and need in wanting:
                wanting.remove(need)
                need_met(c, world, need)
        else:
            nd = (c.get("lt_needs") or {}).get(need) or {}
            if not nd.get("points") or (nd.get("last_satisfied_tick") and now - nd["last_satisfied_tick"] < 24 * HOUR):
                continue
        if missed(c, need) >= _n(spec.get("unmet_at") or 60):
            unmet[need] = was.get(need, now)
    if unmet != was:
        ms["unmet"] = unmet


def need_met(c, world, need):
    """systems/lt_needs.py when a weekly one is, look_at_needs for food and sleep."""
    if not _person(c):
        return
    (c.setdefault("meters", {}).get("unmet") or {}).pop(need, None)
    spec = section(world, "need_templates").get(need) or {}
    _move(c, world, f"need:{need}", spec.get("when_met") or {}, f"got {str(spec.get('name') or need).lower()}")


# ── the ones kept here ───────────────────────────────────────────────────────────────────────────────────────────────

def _kept(world):
    return {k for k, m in meters(world).items() if k not in OTHERS and not m.get("opposite_of")}


def of(c, meter, world):
    """Its record, with what it has lost by now."""
    ms = c.setdefault("meters", {})
    now = (world or {}).get("tick", 0)
    st = ms.get(meter)
    if not isinstance(st, dict):
        st = ms[meter] = {"level": 0.0, "tick": now, "log": []}
    gone = now - (st.get("tick") or 0)
    if gone > 0:
        st["level"] = round(max(0.0, st["level"] - decay(meter, world) * gone / HOUR), 3)
    st["tick"] = now
    return st


def decay(meter, world=None):
    """Points it loses every hour (meter_templates: decay_per_hour)."""
    return max(0.0, _n((meters(world).get(meter) or {}).get("decay_per_hour")))


def _doing(c):
    """(kind of time, what) -- how boredom and loneliness count it."""
    if c.get("off_grid"):
        return "away", None
    t = (c.get("activity") or {}).get("type")
    if t in SLEEP:
        return "asleep", t
    if c.get("conversation"):
        return "talking", t
    if not t or t in IDLE:
        return "idle", t
    return ("fun" if _is_fun(t) else "busy"), t


_categories = {}


def _category(t):
    if t not in _categories:
        from core.definitions import load_definitions
        d = load_definitions("default")
        _categories[t] = str(next((((d.get(reg) or {}).get(t) or {}).get("category") for reg in ("interaction_templates", "activity_templates")
                                   if t in (d.get(reg) or {})), None) or "").lower()
    return _categories[t]


def _is_fun(t):
    return t in FUN_TYPES or _category(t) in FUN


def pass_time(c, world):
    """Boredom and loneliness up to now: the time since the last look, by what they were doing."""
    if not _person(c):
        return
    now, ms = world.get("tick", 0), c.setdefault("meters", {})
    t = ms.get("time")
    kind, what = _doing(c)
    if not isinstance(t, dict) or now < t.get("tick", 0):
        ms["time"] = {"tick": now, "kind": kind, "what": what, "since": now}
        return
    hours, was = min(now - t["tick"], 24 * HOUR) / HOUR, t.get("kind")
    t["tick"] = now
    if hours > 0:
        if was != "asleep":
            for need in list(ms.get("unmet") or {}):
                for meter, rate in ((section(world, "need_templates").get(need) or {}).get("while_unmet_per_hour") or {}).items():
                    add(c, world, meter, _n(rate) * hours)
        for meter, spec in meters(world).items():
            rates = spec.get("per_hour")
            if not rates:
                continue
            k = "fun_too_long" if was == "fun" and "fun_too_long" in rates and now - t.get("since", now) > spec.get("too_long_h", 2) * HOUR else was
            rate = rates.get(k, 0 if was in ("asleep", "away") else rates.get("awake", 0))
            _shift(c, world, meter, _n(rate) * hours)
    if (kind, what) != (was, t.get("what")):
        t.update(kind=kind, what=what, since=now)
        if kind == "fun" and what:
            _new_to_them(c, world, t, what)


def _new_to_them(c, world, t, what):
    now, done = world.get("tick", 0), t.setdefault("done", {})
    new = now - done.get(what, -NEW_AGAIN_S) >= NEW_AGAIN_S
    known = bool(done)
    done[what] = now
    for k in [k for k, at in done.items() if now - at >= NEW_AGAIN_S]:
        del done[k]
    if new and known and now - t.get("new", -NEW_ONCE_S) >= NEW_ONCE_S:
        t["new"] = now
        _tag(c, world, "something_new", f"something new: {what.replace('_', ' ')}")


def _shift(c, world, meter, by, why=None):
    """Points on one of ours. What is added counts by their traits."""
    if not by:
        return 0.0
    st = of(c, meter, world)
    if by > 0:
        by *= modifier(c, meter, world)
    was = st["level"]
    st["level"] = round(max(0.0, min(MAX, was + by)), 3)
    st["tick"] = world.get("tick", 0)
    moved = st["level"] - was
    if why and abs(moved) >= 1:
        st["log"] = (st.get("log") or [])[-(LOG_KEPT - 1):] + [{"tick": st["tick"], "by": round(moved), "why": str(why)[:120]}]
    if by > 0:
        peak(c, meter, st["level"])
    return moved


# ── the most it has been since their state of mind was last looked at (once an hour): what boiled over in between counts ─

def peak(c, meter, value=None):
    p = c.setdefault("meters", {}).setdefault("peak", {})
    if value is not None:
        p[meter] = max(p.get(meter, 0.0), round(value, 1))
    return p.get(meter, 0.0)


def forget_peaks(c):
    if (c.get("meters") or {}).get("peak"):
        c["meters"]["peak"] = {}


# ── moving them ───────────────────────────────────────────────────────────────────────────────────────────────────────

def add(c, world, meter, by, why=None):
    if not _person(c) or not by:
        return
    if meter == "stress":
        c["stress"] = max(0.0, min(MAX, _n(c.get("stress")) + (by * modifier(c, "stress", world) if by > 0 else by)))
        c["_stress_seen"] = c["stress"]
    elif meter == "anger":
        from systems.impulse import ease_anger, add_anger_pressure
        (add_anger_pressure(c, by / 100, why or "", world) if by > 0 else ease_anger(c, -by / 100, world))
    elif meter == "self_pity":
        from systems.self_pity import add as pity
        pity(c, world, by, why or "")
    elif meter in _kept(world):
        pass_time(c, world)
        _shift(c, world, meter, by, why)


def _tag(c, world, tag, why=None):
    moves = (section(world, "tag_templates").get(tag) or {}).get("meters")
    return bool(moves) and _move(c, world, tag, moves, why)


def _move(c, world, tag, moves, why=None):
    now, seen = world.get("tick", 0), c.setdefault("meters", {}).setdefault("tags", {})
    for k in [k for k, ticks in seen.items() if now - ticks[-1] >= SAME_S]:
        del seen[k]
    lately = [x for x in seen.get(tag, []) if 0 <= now - x < SAME_S]
    if lately and now - lately[-1] < ECHO_S:
        return True
    seen[tag] = (lately + [now])[-6:]
    for meter, by in moves.items():
        add(c, world, meter, _n(by) * 0.5 ** len(lately), why or tag.replace("_", " "))
    return True


def tagged(c, world, tags, why=None):
    """Something happened to them. Never raises: it is called from the middle of other things."""
    try:
        if not _person(c):
            return False
        hit = [t for t in dict.fromkeys([tags] if isinstance(tags, str) else tags or []) if isinstance(t, str) and _tag(c, world, t, why)]
        if hit:
            refresh(c, world)
        return bool(hit)
    except Exception as exc:                              # noqa: BLE001
        print(f"[meters] {tags} {(c or {}).get('id')}: {exc!r}")
        return False


def remember(c, mem):
    """brain/memory.py: a memory was stored. Its tags are taken in at the next look (there is no world to hand there)."""
    if mem.get("tags") or abs(_n(mem.get("emotional_impact"))) > 0.1:
        q = c.setdefault("_memory_tags", [])
        q.append({"tick": mem.get("tick") or 0, "tags": [t for t in mem.get("tags") or [] if isinstance(t, str)][:10],
                  "why": str(mem.get("text") or "")[:120], "importance": _n(mem.get("importance")), "felt": _n(mem.get("emotional_impact"))})
        del q[:-QUEUE_KEPT]


def take_in(c, world):
    """What they have remembered since the last look."""
    q = c.pop("_memory_tags", None)
    if not q or not _person(c):
        return
    from systems.conversation_motivation import NOT_NEWS_TAGS
    for m in q:
        if m["importance"] < MIN_IMPORTANCE or set(m["tags"]) & NOT_NEWS_TAGS or "self_pity" in m["tags"]:
            continue
        hit = [t for t in dict.fromkeys(m["tags"]) if _tag(c, world, t, m["why"])]
        if not hit and m["felt"] < -0.1:
            _tag(c, world, "felt_bad", m["why"])


def count_stress(c, world):
    """Stress is added to in some fifty places: what came on top since the last look is counted by their traits here."""
    s, seen = _n(c.get("stress")), c.get("_stress_seen")
    if seen is not None and s > seen:
        m = modifier(c, "stress", world)
        if m != 1:
            s = c["stress"] = round(min(MAX, seen + (s - seen) * m), 3)
    if seen != s:
        c["_stress_seen"] = s


# ── reading them ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _worst_needs(c):
    fr = sorted((_n((n or {}).get("frustration")) for n in (c.get("lt_needs") or {}).values()), reverse=True)[:3]
    return 100 * sum(fr) / 3


def _illness(c, world):
    if "depression" not in (c.get("mental_health") or []):
        return 0.0
    from systems.work_attendance import mental_severity
    return 100 * mental_severity(c, "depression", world)


def _using(c, world, stimulants):
    from systems.addictions import craving
    from systems.work_attendance import DEPRESSANTS, STIMULANTS
    return 100 * max([craving(c, k, world) for k in (c.get("addictions") or {})
                      if k in DEPRESSANTS and (k in STIMULANTS) == stimulants] or [0.0])


def _worries(c):
    return 100 * sum(x.get("status") == "active" for x in (c.get("worry_cases") or {}).values()) / 3


def _anger(c, world):
    if world and c.get("impulse_state"):
        from systems.impulse import sync_anger
        sync_anger(c, world)
    return 100 * _n((c.get("impulse_state") or {}).get("anger_pressure"))


def _tired(c):
    b = c.get("body") or {}
    return max(_n(b.get("fatigue")), _n(b.get("sleep_debt")))


def _focus(c, world):
    from systems.worry_cases import focus_available
    left = focus_available(c, world) - max(0.0, _tired(c) - TIRED_FROM) * TIRED_COSTS - level(c, "anger", world) * ANGER_COSTS
    return left * modifier(c, "focus", world)


# readings that aren't kept as meters of their own: worked out from things that are measured elsewhere
OTHERS = {
    "stress": lambda c, w: _n(c.get("stress")),
    "lasting_stress": lambda c, w: _n(c.get("_stress_slow", c.get("stress"))),     # a slow average: not one bad moment
    "tiredness": lambda c, w: _tired(c),
    "self_pity": lambda c, w: _n((c.get("self_pity") or {}).get("level")),
    "anger": lambda c, w: _anger(c, w),
    "focus": _focus,
    "unmet_needs": lambda c, w: _worst_needs(c),
    "worries": lambda c, w: _worries(c),
    "illness": _illness,
    "substances": lambda c, w: _using(c, w, False),
    "stimulants": lambda c, w: _using(c, w, True),
    "family_pressure": lambda c, w: 100 * _n((c.get("repression_state") or {}).get("repression_score")),
}


def names(world=None):
    return set(meters(world)) | set(OTHERS)


def level(c, meter, world=None):
    opp = (meters(world).get(meter) or {}).get("opposite_of")
    if opp:
        return MAX - level(c, opp, world)
    if meter in OTHERS:
        return max(0.0, min(MAX, OTHERS[meter](c, world)))
    return of(c, meter, world)["level"] if meter in _kept(world) else 0.0


def refresh(c, world):
    """Bring them up to date, for the inspector."""
    if not _person(c):
        return
    count_stress(c, world)
    look_at_needs(c, world)
    take_in(c, world)
    pass_time(c, world)
    out = {m: round(level(c, m, world)) for m, spec in meters(world).items() if not spec.get("opposite_of")}
    if c.get("meter_levels") != out:
        c["meter_levels"] = out


def view(c, world):
    """For the Persona tab."""
    out = []
    for m, spec in meters(world).items():
        if spec.get("opposite_of"):
            continue
        out.append({"id": m, "name": spec.get("name", m), "good": bool(spec.get("good")), "description": spec.get("description"),
                    "level": round(level(c, m, world)), "traits": by_trait(c, m, world), "needs": by_need(c, m, world), "decay": decay(m, world), "modifier": round(100 * modifier(c, m, world)),
                    "log": [{"tick": e["tick"], "by": e["by"], "why": e["why"]}
                            for e in reversed(((c.get("meters") or {}).get(m) or {}).get("log") or [])][:5]})
    return out


# ── being wronged (systems/grievances.py) ─────────────────────────────────────────────────────────────────────────────

def wronged(c, world, event_type, severity):
    """A tag of its own ("wronged_" + the type), or anger by how bad it was: slights alone take nobody past SLIGHT_MOST, grave
    ones past GRAVE_MOST -- neither makes them lash out by itself."""
    if tagged(c, world, f"wronged_{event_type}"):
        return
    from systems.states import GRAVE
    grave = event_type in GRAVE
    room, m = max(0.0, (GRAVE_MOST if grave else SLIGHT_MOST) - level(c, "anger", world) / 100), modifier(c, "anger", world)
    by = min(room, severity * (GRAVE_SHARE if grave else SLIGHT) * m)
    if by > 0:
        add(c, world, "anger", 100 * by / m, str(event_type).replace("_", " "))


# ── what happens to them ──────────────────────────────────────────────────────────────────────────────────────────────

def _who(world, pid):
    return (world.get("characters") or {}).get(pid)


def _on(event, key="character_id", why=None):
    def handler(d, world):
        c = _who(world, (d or {}).get(key))
        if c:
            tagged(c, world, event, why)
    handler.__name__ = f"meters_{event}"
    return handler


def _on_activity(d, world):
    c = _who(world, (d or {}).get("character_id"))
    if c:
        pass_time(c, world)


def _on_finished(d, world):
    c, t = _who(world, (d or {}).get("character_id")), (d or {}).get("activity_type")
    if c and t:
        pass_time(c, world)
        tagged(c, world, [t, _category(t)], f"finished {str(t).replace('_', ' ')}")


def _on_speech(d, world):
    a, b, act = _who(world, (d or {}).get("character_id")), _who(world, (d or {}).get("target_id")), str((d or {}).get("speech_act") or "").lower()
    if not a or not b or a is b or not act:
        return
    if act == "flirt":
        from systems.conversation_consequences import _may_flirt
        rel = (b.get("relationships") or {}).get(a["id"]) or {}
        if not _may_flirt(a, b):
            return
        if a["id"] not in (b.get("partner_id"), b.get("spouse_id")) and max(_n(rel.get("attraction")), _n(rel.get("romantic_interest"))) < 25:
            tagged(a, world, "gave_flirt")                # not welcome: it does nothing for the other
            return
    tagged(a, world, f"gave_{act}", f"to {_first(b)}: {act.replace('_', ' ')}")
    tagged(b, world, f"got_{act}", f"{_first(a)}: {act.replace('_', ' ')}")


def _on_born(d, world):
    for k in ("mother_id", "father_id"):
        c = _who(world, (d or {}).get(k))
        if c:
            tagged(c, world, "child_born")


def _on_milestone(d, world):
    child = _who(world, (d or {}).get("child_id"))
    for c in list((world.get("characters") or {}).values()):
        if child and c is not child and c.get("household_id") and c.get("household_id") == child.get("household_id"):
            tagged(c, world, "child_milestone", (d or {}).get("description"))


def _on_nudity(d, world):
    a, b = _who(world, (d or {}).get("observer_id")), _who(world, (d or {}).get("target_id"))
    if not a or not b or b["id"] in (a.get("partner_id"), a.get("spouse_id")):
        return
    if _n(b.get("age") or 30) >= MIN_AGE:
        tagged(b, world, "seen_naked", f"{_first(a)} saw them undressed")
    if (d or {}).get("reaction") == "embarrassed":
        tagged(a, world, "saw_naked")


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def on_death(dead, world):
    for c in list((world.get("characters") or {}).values()):
        rel = (c.get("relationships") or {}).get(dead.get("id"))
        if c is dead or not rel:
            continue
        near = rel.get("kinship") or dead["id"] in (c.get("partner_id"), c.get("spouse_id")) or \
            (c.get("household_id") and c.get("household_id") == dead.get("household_id"))
        f = _n(rel.get("friendship"))
        tagged(c, world, "death_close" if near else "death_friend" if f >= 40 else "death_known", f"{_first(dead)} died")


SMALL = {"greet", "small_talk", "catch_up", "say_goodbye"}


def talked(world, conv, lines, participants):
    """A conversation is over (systems/conversation_archive.py): a real talk with someone close, or small talk."""
    if len(participants) < 2 or len({l.get("speaker") for l in lines}) < 2:
        return
    from systems.conversation_topics import closeness_level
    chars, plan = world.get("characters") or {}, conv.get("plan") or {}
    wants = {(plan.get(k) or {}).get("intention") for k in ("speaker", "listener")} - {None}
    deep = len(lines) >= REAL_TALK_LINES and (not wants or bool(wants - SMALL))
    for p in participants:
        c = chars.get(p)
        near = [q for q in participants if q != p and q in chars and c and closeness_level(c, chars[q]) >= 2]
        if c:
            tagged(c, world, "real_talk" if deep and near else "small_talk",
                     f"talked with {_first(chars.get((near or [q for q in participants if q != p])[0]))}")


subscribe("character_hired", _on("hired"))
subscribe("character_fired", _on("fired"))
subscribe("job_application_rejected", _on("job_rejected", why="turned down for a job"))
subscribe("character_blushing", _on("blushed"))
subscribe("walked_in_on", _on("walked_in_on", "participant_id", "was walked in on"))
subscribe("walked_in_on_sex", _on("walked_in", "observer_id", "walked in on someone"))
subscribe("nudity_witnessed", _on_nudity)
subscribe("child_born", _on_born)
subscribe("child_milestone", _on_milestone)
subscribe("activity_started", _on_activity)
subscribe("activity_finished", _on_finished)
subscribe("speech_spoken", _on_speech)
