"""
systems/meters.py -- every meter a character has (1-100), what moves them, and what their traits do to that.

The user (2026-12-28): the conditions for a state of mind "need to be based in meters ... I suspect none of these can
actually kick in as it is"; and traits (permanent and dynamic) should "include modifiers to meters, 50% on loneliness
meter would mean any value added to it is cut in half".

"could we have an extendable system of meters also based in definitions/templates"; and, instead of tags, "a new data object type
namely impressions, this is how anything and everything might be perceived ... and as far as activities performed by the subject
sim I would rather be able to define how the various meters are affected, on each activity template".

All of it is in definitions.json (the Definitions page):
    meter_templates[meter]   name, description, good; decay_points and decay_every_hours: what it loses, and how
                             often (every 1, 3, 6, 24... hours; on the hour, by the clock); per_hour: points it gets (or
                             loses) an hour by what they are doing (idle, busy, fun, fun_too_long, talking, asleep, away, or
                             awake for any but the last two); opposite_of: 100 minus another. A new one just works: it is kept, shown, moved by impressions and usable in a state's conditions.
    impression_templates[id] {"meters": {meter: points}} -- added, or taken off when negative. The AI picks them for what others do
                             and say (systems/impressions.py)
    event_templates[event]   {"impressions": {id: percent}} -- what happens to them with nobody to judge, and how strongly
    activity_templates[a]    {"meters": {meter: points}} -- what doing it does to the one who did it, once, when it is finished
    need_templates[need]     what a weekly need (systems/lt_needs.py), or food and sleep, does: when_met: {meter: points}, once;
                             while_unmet_per_hour: {meter: points}; unmet_modifiers: {meter: percent}, as a trait's, for as long as
                             it is unmet -- from unmet_at (0-100, how badly they miss it) until it is met again
    trait_templates[trait]["meter_modifiers"]   {meter: percent} -- what is ADDED to the meter counts for that much; several
                             multiply. state_templates[state]["meter_modifiers"]: the same, for as long as the state holds.

No meter moves another (the user, 2026-12-28: "that will convolute things ... meter thresholds cause states, states cause modifiers to
scores added to certain meters including focus, and impressions alone will actually add to the individual meters"):
    impressions, what they do, a need met or going unmet, and time passing  ->  meters  ->  states  ->  percentages on what is added
Code that has something to say about how they feel says what happened (felt / happened), and event_templates says what that does.

An event reaches them from: the tags of a memory they store; a grievance ("wronged_" + its type; without such an event it adds
anger by how bad it was); and what is subscribed to at the end of this file. The same impression, or activity, again within
SAME_S counts half.

    c["meters"]         the ones kept here: {meter: {"level", "tick", "log": [{tick, by, why}]}} -- joy, embarrassment, grief,
                        romance, loneliness, boredom. The others live where they always did: stress (c["stress"]), tiredness
                        (body), anger (systems/impulse.py), self-pity (systems/self_pity.py), libido (systems/libido.py).
    c["meter_levels"]   all of them as whole numbers, for the inspector

    happened(c, world, events, why)    something happened to them: the impressions it makes
    felt(c, world, event, share, why)  the same for something that comes in larger or smaller doses, or goes on for a while
    impressed(c, world, ids, why)      they were left with these impressions: what each does to their meters
    did(c, world, activity, why)       they finished doing something
    add(c, world, meter, by, why)      points on one meter; what is added counts by their traits, what is taken off doesn't
    level(c, meter, world)             1-100 now
    modifier(c, meter, world)          1 = as usual
"""

from core.event_bus import subscribe

HOUR = 3600
MIN, MAX = 1.0, 100.0                  # every meter reads 1-100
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
SLIGHT, GRAVE_SHARE, SLIGHT_MOST, GRAVE_MOST = 0.035, 0.055, 0.45, 0.7
SAME_S, ECHO_S = 6 * HOUR, 60          # the same event within ECHO_S is the same thing told twice (an event and its memory)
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


def by_state(c, meter, world=None):
    """{state: percent} of the state of mind they are in."""
    t = section(world, "state_templates")
    out = {s: ((t.get(s) or {}).get("meter_modifiers") or {}).get(meter) for s in c.get("states") or {}}
    return {s: p for s, p in out.items() if isinstance(p, (int, float)) and p != 100}


def modifier(c, meter, world=None):
    m = 1.0
    for pct in [*by_state(c, meter, world).values(), *by_trait(c, meter, world).values(), *by_need(c, meter, world).values()]:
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
        st = ms[meter] = {"level": _n((meters(world).get(meter) or {}).get("start")), "tick": now, "log": []}
    gone = now - (st.get("tick") or 0)
    if gone > 0:
        st["level"] = round(max(0.0, st["level"] - lost(meter, world, now - gone, now)), 3)
    st["tick"] = now
    return st


def decay(meter, world=None):
    """(points it loses, every so many hours)."""
    m = meters(world).get(meter) or {}
    return max(0.0, _n(m.get("decay_points"))), max(1 / 60, _n(m.get("decay_every_hours")) or 1.0)


def lost(meter, world, since, now):
    """What it loses between two moments: decay_points each time its interval comes round, counted from midnight."""
    points, hours = decay(meter, world)
    if not points or now <= since:
        return 0.0
    midnight, clock = 0, (world or {}).get("sim_time")    # the tick at which the day began, to the minute
    if clock is not None:
        from datetime import datetime
        d = datetime.fromtimestamp(clock)
        midnight = 60 * round(((world.get("tick", 0)) - d.hour * HOUR - d.minute * 60 - d.second) / 60)
    every = hours * HOUR
    return points * ((now - midnight) // every - (since - midnight) // every)


def talking(c, world):
    """The conversation they are in now, or None (a character doesn't carry it; the conversation knows who is in it)."""
    return next((v for v in ((world or {}).get("conversations") or {}).values()
                 if v.get("active") and c.get("id") in (v.get("participants") or [])), None)


def _doing(c, world):
    """(kind of time, what) -- how boredom and loneliness count it."""
    if c.get("off_grid"):
        return "away", None
    t = (c.get("activity") or {}).get("type")
    if t in SLEEP:
        return "asleep", t
    if talking(c, world):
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
    kind, what = _doing(c, world)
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
            if not rates or meter == "libido":            # (that one builds in systems/libido.py)
                continue
            k = "fun_too_long" if was == "fun" and "fun_too_long" in rates and now - t.get("since", now) > spec.get("too_long_h", 2) * HOUR else was
            rate = rates.get(k, 0 if was in ("asleep", "away") else rates.get("awake", 0))
            (add if meter in OTHERS else _shift)(c, world, meter, _n(rate) * hours)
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
        _event(c, world, "something_new", f"something new: {what.replace('_', ' ')}")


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
    if meter in OTHERS and why and abs(by) >= 1:          # why, for the ones that are kept elsewhere
        logs = c.setdefault("meters", {}).setdefault("why", {})
        logs[meter] = (logs.get(meter) or [])[-(LOG_KEPT - 1):] + [{"tick": (world or {}).get("tick", 0), "by": round(by), "why": str(why)[:120]}]
    if meter == "stress":
        c["stress"] = max(0.0, min(MAX, _n(c.get("stress")) + (by * modifier(c, "stress", world) if by > 0 else by)))
        c["_stress_seen"] = c["stress"]
    elif meter == "anger":
        from systems.impulse import ease_anger, add_anger_pressure
        (add_anger_pressure(c, by / 100, why or "", world) if by > 0 else ease_anger(c, -by / 100, world))
    elif meter == "libido":
        from systems.libido import add_points
        add_points(c, by * modifier(c, "libido", world) if by > 0 else by, world)
    elif meter == "self_pity":
        from systems.self_pity import add as pity
        pity(c, world, by, why or "")
    elif meter in _kept(world):
        pass_time(c, world)
        _shift(c, world, meter, by, why)


def impressed(c, world, ids, why=None, witnessed=False, echo=0):
    """ids: impression ids, or {id: percent}. witnessed: they only saw or overheard it, it wasn't aimed at them."""
    t, hit = section(world, "impression_templates"), []
    if not _person(c):
        return hit
    for i, pct in (ids if isinstance(ids, dict) else dict.fromkeys(ids or [], 100)).items():
        spec = t.get(i)
        if not spec:
            continue
        hit.append(i)
        moves = {m: _n(by) * _n(pct) / 100 for m, by in (spec.get("meters_witnessed" if witnessed else "meters") or {}).items()}
        if moves:
            _move(c, world, i, moves, why or spec.get("name"), echo)
    return hit


def felt(c, world, event, share=1.0, why=None):
    """Something that got to them (or eased things), in a dose: event_templates[event], times share. Nothing is counted half for
    coming again: waiting goes on, a grudge is held. Never raises."""
    try:
        if not _person(c) or not share:
            return
        t, ids = section(world, "impression_templates"), (section(world, "event_templates").get(event) or {}).get("impressions") or {}
        for i, pct in ids.items():
            for meter, by in ((t.get(i) or {}).get("meters") or {}).items():
                add(c, world, meter, _n(by) * _n(pct) / 100 * share, why or event.replace("_", " "))
    except Exception as exc:                              # noqa: BLE001
        print(f"[meters] felt {event} {(c or {}).get('id')}: {exc!r}")


def activity(what, world=None, act=None):
    """The template for something they do: a hobby has its own ("hobby_" + its id)."""
    regs = section(world, "activity_templates"), section(world, "interaction_templates")
    for k in ([f"hobby_{act['hobby']}"] if (act or {}).get("hobby") else []) + [what]:
        for reg in regs:
            if k in reg and (reg is regs[0] or "meters" in reg[k] or k not in regs[0]):
                return reg[k]
    return None


def did(c, world, what, why=None, hobby=None):
    """They finished doing it."""
    try:
        spec = activity(what, world, {"hobby": hobby}) or {}
        if _person(c) and spec.get("meters"):
            _move(c, world, f"did:{hobby or what}", spec["meters"], why or str(spec.get("name") or what).lower())
            refresh(c, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[meters] did {what} {(c or {}).get('id')}: {exc!r}")


def _event(c, world, event, why=None):
    ids = (section(world, "event_templates").get(event) or {}).get("impressions")
    return bool(ids) and bool(impressed(c, world, ids, why or event.replace("_", " "), echo=ECHO_S))


def _move(c, world, tag, moves, why=None, echo=ECHO_S):
    now, seen = world.get("tick", 0), c.setdefault("meters", {}).setdefault("tags", {})
    for k in [k for k, ticks in seen.items() if now - ticks[-1] >= SAME_S]:
        del seen[k]
    lately = [x for x in seen.get(tag, []) if 0 <= now - x < SAME_S]
    if lately and now - lately[-1] < echo:
        return True
    seen[tag] = (lately + [now])[-6:]
    for meter, by in moves.items():
        add(c, world, meter, _n(by) * 0.5 ** len(lately), why or tag.replace("_", " "))
    return True


def happened(c, world, events, why=None):
    """Something happened to them. Never raises: it is called from the middle of other things."""
    try:
        if not _person(c):
            return False
        hit = [t for t in dict.fromkeys([events] if isinstance(events, str) else events or []) if isinstance(t, str) and _event(c, world, t, why)]
        if hit:
            refresh(c, world)
        return bool(hit)
    except Exception as exc:                              # noqa: BLE001
        print(f"[meters] {events} {(c or {}).get('id')}: {exc!r}")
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
        hit = [t for t in dict.fromkeys(m["tags"]) if _event(c, world, t, m["why"])]
        if not hit and m["felt"] < -0.1:
            _event(c, world, "felt_bad", m["why"])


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


def _libido(c):
    from systems.libido import is_adult, tension
    return 100 * tension(c) if is_adult(c) else 0.0


def _has(c, spec):
    """Not every meter is for everyone: grown_ups_only."""
    return not (spec.get("grown_ups_only") and _n(c.get("age") or 0) < 18)


# readings that aren't kept as meters of their own: worked out from things that are measured elsewhere
OTHERS = {
    "stress": lambda c, w: _n(c.get("stress")),
    "lasting_stress": lambda c, w: _n(c.get("_stress_slow", c.get("stress"))),     # a slow average: not one bad moment
    "tiredness": lambda c, w: _tired(c),
    "self_pity": lambda c, w: _n((c.get("self_pity") or {}).get("level")),
    "anger": lambda c, w: _anger(c, w),
    "unmet_needs": lambda c, w: _worst_needs(c),
    "worries": lambda c, w: _worries(c),
    "illness": _illness,
    "substances": lambda c, w: _using(c, w, False),
    "stimulants": lambda c, w: _using(c, w, True),
    "libido": lambda c, w: _libido(c),
    "family_pressure": lambda c, w: 100 * _n((c.get("repression_state") or {}).get("repression_score")),
}


def names(world=None):
    return set(meters(world)) | set(OTHERS)


def level(c, meter, world=None):
    opp = (meters(world).get(meter) or {}).get("opposite_of")
    if opp:
        return MIN + MAX - level(c, opp, world)
    if meter in OTHERS:
        return max(MIN, min(MAX, OTHERS[meter](c, world)))
    return max(MIN, of(c, meter, world)["level"]) if meter in _kept(world) else MIN


def refresh(c, world):
    """Bring them up to date, for the inspector."""
    if not _person(c):
        return
    count_stress(c, world)
    from systems.impressions import think_over
    think_over(c, world)
    look_at_needs(c, world)
    take_in(c, world)
    pass_time(c, world)
    out = {m: round(level(c, m, world)) for m, spec in meters(world).items() if not spec.get("opposite_of") and _has(c, spec)}
    if c.get("meter_levels") != out:
        c["meter_levels"] = out


def view(c, world):
    """For the Persona tab."""
    out = []
    for m, spec in meters(world).items():
        if spec.get("opposite_of") or not _has(c, spec):
            continue
        out.append({"id": m, "name": spec.get("name", m), "good": bool(spec.get("good")), "description": spec.get("description"),
                    "level": round(level(c, m, world)), "traits": by_trait(c, m, world), "needs": by_need(c, m, world), "states": by_state(c, m, world), "decay": dict(zip(("points", "hours"), decay(m, world))), "modifier": round(100 * modifier(c, m, world)),
                    "log": [{"tick": e["tick"], "by": e["by"], "why": e["why"]}
                            for e in reversed(((c.get("meters") or {}).get("why") or {}).get(m) or ((c.get("meters") or {}).get(m) or {}).get("log") or [])][:5]})
    return out


# ── being wronged (systems/grievances.py) ─────────────────────────────────────────────────────────────────────────────

def wronged(c, world, event_type, severity):
    """An event of its own ("wronged_" + the type), or anger by how bad it was: slights alone take nobody past SLIGHT_MOST, grave
    ones past GRAVE_MOST -- neither makes them lash out by itself."""
    if happened(c, world, f"wronged_{event_type}"):
        return
    from systems.states import GRAVE
    grave = event_type in GRAVE
    room, m = max(0.0, (GRAVE_MOST if grave else SLIGHT_MOST) - level(c, "anger", world) / 100), modifier(c, "anger", world)
    by = min(room, severity * (GRAVE_SHARE if grave else SLIGHT) * m)
    if by > 0:
        felt(c, world, "wronged_by_someone", 10 * by / m, str(event_type).replace("_", " "))


# ── what happens to them ──────────────────────────────────────────────────────────────────────────────────────────────

def _who(world, pid):
    return (world.get("characters") or {}).get(pid)


def _on(event, key="character_id", why=None):
    def handler(d, world):
        c = _who(world, (d or {}).get(key))
        if c:
            happened(c, world, event, why)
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
        if t != "do_hobby":                               # systems/hobby_time.py::finished says which
            did(c, world, t)


def _on_born(d, world):
    for k in ("mother_id", "father_id"):
        c = _who(world, (d or {}).get(k))
        if c:
            happened(c, world, "child_born")


def _on_milestone(d, world):
    child = _who(world, (d or {}).get("child_id"))
    for c in list((world.get("characters") or {}).values()):
        if child and c is not child and c.get("household_id") and c.get("household_id") == child.get("household_id"):
            happened(c, world, "child_milestone", (d or {}).get("description"))


def _on_nudity(d, world):
    a, b = _who(world, (d or {}).get("observer_id")), _who(world, (d or {}).get("target_id"))
    if not a or not b or b["id"] in (a.get("partner_id"), a.get("spouse_id")):
        return
    if _n(b.get("age") or 30) >= MIN_AGE:
        happened(b, world, "seen_naked", f"{_first(a)} saw them undressed")
    if (d or {}).get("reaction") == "embarrassed":
        happened(a, world, "saw_naked")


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
        happened(c, world, "death_close" if near else "death_friend" if f >= 40 else "death_known", f"{_first(dead)} died")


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
            happened(c, world, "real_talk" if deep and near else "small_talk",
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
