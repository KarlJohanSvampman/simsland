"""
systems/states.py -- the state someone is in (sad, depressed, irritable, cheerful...) and the traits it lends them.

The user (2026-12-27): some traits "ought to be changed dynamically and don't really belong in the context of a
persona", like self-destructive; states with conditions, "a combination of factors", should add "dynamic traits" for as
long as they last, which make some activities likelier -- and states should replace moods.

    definitions.json state_templates   the states: how severe each is ("severity"), what adds up to it ("from": points for each
                                       meter when it is at 100, systems/meters.py), when it starts and ends ("enter", "leave"),
                                       the traits it lends ("dynamic_traits"), how strongly they count ("strength")
    c["states"]          {id: {"since": tick, "score": n}}    the one state they're in (the user, 2026-12-28: "there can only
                                                              be one active state at the time")
    c["dynamic_traits"]  the traits it lends them (never saved among who they are)
    c["mood"]            the same state, for showing: {id, name, polarity, why}. mind(c) is its id

Looked at once an hour. As long as the state they're in still holds, only more severe ones are looked at, the most severe
first; once it has ended, all of them are. When none applies they're in the default one (neutral). No chance is involved.

On 2026-12-27 the user had the "feeling" word (c["emotion"]) and the worked-up temperature behind it removed: "this is
why we have a stress meter already ... show only state of mind". What used to heat someone up adds stress (strain), and
Furious comes from anger pressure (systems/impulse.py) and what they were just provoked by.

The conditions are meters, nothing else (the user, 2026-12-28: "all of these need to be based in meters"). To start a state a
meter counts at the highest it has been since the last look, so what flared up in between is seen; to stay in it, as it is now.

Whether a trait can come from a state, belong to the personality, or both is "kind" in definitions.json trait_templates:
"permanent" | "dynamic" | "both". A dynamic one is taken out of the personality of anyone who has it (the trait log says so),
and a state can't lend a permanent one.

    now(c)          who they are plus what their states add
    lean(c, what)   how much likelier than usual: "substances", "quarrel", "chores", "fun", "company", "screen"
"""

import math

from core import scheduler as _scheduler

OWNER = "states"
HOUR = 3600
DAY = 86400
WHY_NOT_THEIRS = "this comes and goes with how they feel now (a state), so it isn't part of who they are"
PROVOKED_FADES_S = 3 * HOUR
SLOW_STRESS_TAU_S = 6 * 3600
# Bad enough to make someone furious on its own. Anything else makes them irritable (live 2026-12-28: two sims were
# furious over a broken promise) -- unless it piles up: that is anger pressure (systems/impulse.py).
GRAVE = {"betrayed", "threatened", "stole", "flirting_with_partner", "partner_jealousy", "partner_harassed", "sexual_harassment",
         "ignored_rejection", "absence_lie_caught", "identity_shame", "fight_loss_humiliation", "gang_violence", "gang_war"}
GONE = ("emotion", "emotional_temperature", "emotion_causes", "_emotion_seen_ts", "_emotion_relax_ts", "_mood_cooldown_until_ts", "_mood_cooldown_until")
ADULT_ONLY = {"self_destructive"}                  # the young get "withdrawn" alone from the same state


_by_trait = (None, {}, {})


def data(world=None):
    from systems.meters import section
    global _by_trait
    t = section(world, "trait_templates")
    if _by_trait[0] is not t:                             # the definitions were read again
        _by_trait = (t, {k: v["makes_likelier"] for k, v in t.items() if isinstance(v, dict) and v.get("makes_likelier")},
                     {k: v["put_to_ai"] for k, v in t.items() if isinstance(v, dict) and v.get("put_to_ai")})
    return {"states": section(world, "state_templates"),
            "trait_effects": _by_trait[1], "trait_means": _by_trait[2]}


def kind(trait, world=None):
    """"permanent", "dynamic" or "both"; "both" for one without a definition (the director's own words)."""
    from systems.meters import section
    t = section(world, "trait_templates")
    return (t.get(trait) or {}).get("kind") or ("permanent" if trait in t else "both")


def personality_only(templates):
    """The trait templates someone can have as part of who they are (character generation)."""
    return {k: v for k, v in (templates or {}).items() if not (isinstance(v, dict) and v.get("kind") == "dynamic")}


# ── what a state is made of ─────────────────────────────────────────────────────────────────────────────────────────

def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _provoked(c, world, grave=False):
    """(how much, the grievance): the worst thing done to them just now (grave: of the GRAVE ones), fading over
    PROVOKED_FADES_S."""
    now_, best, what = world.get("tick", 0), 0.0, None
    for g in c.get("grievances") or []:
        if g.get("resolved") or (grave and g.get("event_type") not in GRAVE):
            continue
        left = 1 - (now_ - (g.get("tick") or 0)) / PROVOKED_FADES_S
        v = min(1.0, left) * min(1.0, _n(g.get("severity") or g.get("weight")) / 8)
        if v > best:
            best, what = v, g
    return best, what


def _slow_stress(c, world):
    """A slow average of stress. Live (2026-12-09), "everyone is depressed": any spike of stress locked them in."""
    now_, s = world.get("tick", 0), _n(c.get("stress"))
    prev, at = c.get("_stress_slow"), c.get("_stress_slow_ts")
    if prev is None or at is None or now_ < at or now_ - at > 30 * DAY:
        c["_stress_slow"] = s
    else:
        c["_stress_slow"] = round(prev + (s - prev) * (1 - math.exp(-(now_ - at) / SLOW_STRESS_TAU_S)), 3)
    c["_stress_slow_ts"] = now_


def strain(c, by, world=None, event=None):
    """Something got to them (or, by < 0, eased things), in points of ten a dose: `event` in event_templates says what it does."""
    from systems.meters import felt
    felt(c, world, event or ("strained" if by > 0 else "eased"), abs(by) / 10)


def _tired(c, world):
    b = c.get("body") or {}
    return max(_n(b.get("fatigue")), _n(b.get("sleep_debt"))) / 100


def score(c, world, spec, seen=None, peaks=False):
    from systems import meters as M
    seen = {} if seen is None else seen
    total = 0.0
    for name, points in (spec.get("from") or {}).items():
        if name not in seen:
            seen[name] = M.level(c, name, world)
        v = max(seen[name], M.peak(c, name)) if peaks and _n(points) > 0 else seen[name]
        total += _n(points) * v / 100
    return round(total, 1)


# ── being in them ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _young(c):
    return (c.get("age") if isinstance(c.get("age"), (int, float)) else 30) < 18


def _lent(c, sid, spec, world=None):
    """The traits this state lends them: the state's own, and what the director wrote for them in it."""
    own = (c.get("mood_traits") or {}).get(sid) or []
    return [t for t in dict.fromkeys([*(spec.get("dynamic_traits") or []), *own]) if not (_young(c) and t in ADULT_ONLY) and kind(t, world) != "permanent"]


def by_severity(specs):
    """The states that have conditions, the most severe first."""
    return sorted((sid for sid, s in specs.items() if not s.get("default")), key=lambda sid: -_n(specs[sid].get("severity")))


def default(specs):
    return next((sid for sid, s in specs.items() if s.get("default")), None)


def update(c, world):
    """Work out which state they're in now."""
    specs, tick, seen = data(world).get("states") or {}, world.get("tick", 0), {}
    for k in GONE:                                        # from an older save
        c.pop(k, None)
    _slow_stress(c, world)
    age = c.get("age") if isinstance(c.get("age"), (int, float)) else 30
    was = c.get("states") if isinstance(c.get("states"), dict) else {}
    order = by_severity(specs)
    theirs = next((sid for sid in order if sid in was), None)       # an older save can hold several: the most severe
    pts, look = 0, order
    if theirs:
        pts = score(c, world, specs[theirs], seen)
        if pts >= specs[theirs]["leave"] and age >= specs[theirs].get("min_age", 0):
            look = order[:order.index(theirs)]
        else:
            theirs = None
    for sid in look:
        if age >= specs[sid].get("min_age", 0):
            p = score(c, world, specs[sid], seen, peaks=True)
            if p >= specs[sid]["enter"]:
                theirs, pts = sid, p
                break
    if theirs is None:
        theirs, pts = default(specs), 0
    now = {theirs: {"since": (was.get(theirs) or {}).get("since", tick), "score": pts}} if theirs else {}
    c["states"] = now
    c["dynamic_traits"] = [t for sid in now for t in _lent(c, sid, specs[sid], world)]
    _show(c, world, theirs, specs)
    from systems.meters import forget_peaks
    forget_peaks(c)
    return now


def _show(c, world, sid, specs):
    mood = c.get("mood") if isinstance(c.get("mood"), dict) else None
    if sid is None:
        c["mood"] = None
        return
    if not mood or mood.get("id") != sid:
        spec = specs[sid]
        c["mood"] = {"id": sid, "name": spec.get("name", sid), "polarity": spec.get("polarity", "neutral"), "since": world.get("tick", 0)}
        for need, delta in (spec.get("need_modifiers") or {}).items():
            nd = (c.get("lt_needs") or {}).get({"social": "socialize", "fun": "play"}.get(need, need))
            if nd is not None:
                nd["frustration"] = max(0.0, min(1.0, _n(nd.get("frustration")) - delta))
    c["mood"]["why"] = _why(c, world, sid)


def _why(c, world, sid):
    """In a few words, for the ones worth explaining: "Rebecca: a broken promise"."""
    if sid in ("furious", "irritable"):
        g = _provoked(c, world, grave=sid == "furious")[1]
        if g:
            from systems.fights import ISSUE_PHRASES
            who = str(((world.get("characters") or {}).get(g.get("caused_by")) or {}).get("name") or "someone").split(" ")[0]
            return f"{who}: {ISSUE_PHRASES.get(g.get('event_type')) or str(g.get('event_type')).replace('_', ' ')}"
        return "worn out and stressed" if sid == "irritable" and _tired(c, world) >= 0.6 else ""
    if sid in ("sad", "depressed"):
        from systems.self_pity import _about
        return _about(c)
    return ""


def mind(c):
    """Their state of mind: a state's id, or "neutral"."""
    m = (c or {}).get("mood")
    return str(m.get("id") or "neutral") if isinstance(m, dict) else "neutral"


def why(c):
    m = (c or {}).get("mood")
    return str(m.get("why") or "") if isinstance(m, dict) else ""


def now(c):
    """Lowercase set: who they are, plus what their states add."""
    return {str(t).lower() for t in [*(c.get("traits") or []), *(c.get("personality_traits") or []), *(c.get("dynamic_traits") or [])]}


def lean(c, what, world=None):
    """1 = as usual. Each trait their states lend counts, by how strong the state is; what they are by nature is counted
    where it always was."""
    held = c.get("states")
    if not held or not c.get("dynamic_traits"):
        return 1.0
    d = data(world)
    effects, strongest = d.get("trait_effects") or {}, {}
    for sid in held:
        spec = (d.get("states") or {}).get(sid) or {}
        for t in _lent(c, sid, spec, world):
            strongest[t] = max(strongest.get(t, 0), spec.get("strength", 1.0))
    out = 1.0
    for t, s in strongest.items():
        out *= 1 + ((effects.get(t) or {}).get(what, 1.0) - 1) * s
    return max(0.25, min(3.0, out))


def edge(c):
    """0-1: how much more they blame and defend (systems/conversation_acts.py, conversation_motivation.py)."""
    return max(0.0, min(1.0, lean(c, "quarrel") - 1))


KIND = {"chore": "chores", "chores": "chores", "household": "chores", "maintenance": "chores", "domestic": "chores",
        "leisure": "fun", "creative": "fun", "social": "company"}
_ALWAYS = ("child", "baby", "kid", "feed", "pet", "medic", "fire", "emergency", "apolog", "crisis")
MOST = 20


def need_pct(c, need, world=None):
    """How much a need matters to them in this state of mind, in percent (state_templates: need_priority)."""
    specs = data(world).get("states") or {}
    for sid in c.get("states") or {}:
        pct = ((specs.get(sid) or {}).get("need_priority") or {}).get(need)
        if isinstance(pct, (int, float)):
            return max(0.0, float(pct))
    return 100.0


NEEDS_OF = {"eat_food": "food", "eat": "food", "sleep": "sleep", "take_nap": "sleep", "nap": "sleep"}
CANT_WAIT = {"food": 90, "sleep": 90}              # this hungry or worn out, no state of mind makes it matter less
NEED_CAP = 94                                       # below what really can't wait (a full bladder)


def _need_of(kind_of):
    if kind_of in NEEDS_OF:
        return NEEDS_OF[kind_of]
    from systems.lt_needs import _LT_NEED_INTENTION_CONFIG as L
    return next((n for n, cfg in L.items() if cfg["type"] == kind_of), None)


def priority(c, intention):
    """What their state does to how much this matters. A need: by its percentage in that state (need_priority), except food and
    sleep when they can't wait. Anything else: -MOST..+10 points by the traits it lends. Never children, pets, medicine or
    danger."""
    need = _need_of(intention.get("type"))
    if need and not intention.get("child_id"):
        pct, base = need_pct(c, need), intention.get("priority") or 0
        if pct != 100:
            if pct < 100 and need in CANT_WAIT:
                from systems.meters import DAILY
                if DAILY[need](c.get("body") or {}) >= CANT_WAIT[need]:
                    return 0
                intention["interrupts"] = False
            return int(min(max(base, NEED_CAP), base * pct / 100) - base)
    kind = KIND.get(intention.get("category"))
    if not kind or not c.get("dynamic_traits") or intention.get("child_id") or any(w in str(intention.get("type", "")).lower() for w in _ALWAYS):
        return 0
    return int(max(-MOST, min(10, (intention.get("priority") or 0) * (lean(c, kind) - 1))))


def means(t, world=None):
    return (data(world).get("trait_means") or {}).get(t) or str(t).replace("_", " ")


def retire(c, world):
    """Traits that only ever come from a state go from who they are."""
    from systems.personality_profile import TRAIT_LISTS, note_trait_change
    for f in TRAIT_LISTS:
        gone = [t for t in c.get(f) or [] if kind(t, world) == "dynamic"]
        if gone:
            c[f] = [t for t in c[f] if t not in gone]
            note_trait_change(c, world, removed=gone, why=WHY_NOT_THEIRS, field=f)


def hour(c, world):
    if (c.get("age") or 0) >= 5:
        from systems.meters import refresh
        from systems.self_pity import live
        live(c, world)                                    # how low they are by now
        refresh(c, world)
    update(c, world)
    if (c.get("age") or 0) >= 5:                          # what it leads to (the user: all of it "should be part of state of mind check")
        from systems import coping, self_pity
        for what in (self_pity.leads_to, coping.maybe_start):
            try:
                what(c, world)
            except Exception as exc:                      # noqa: BLE001
                print(f"[states] {what.__module__} {c.get('id')}: {exc!r}")


def sweep(world, entry=None):
    """Everyone at once (tests); the clock gives each a moment of their own within the hour (core/spread.py)."""
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False:
            continue
        try:
            if not c.get("is_workplace_npc") and (c.get("age") or 0) >= 5:
                from systems.meters import refresh
                from systems.self_pity import live
                live(c, world)                            # how low they are by now
                refresh(c, world)
            update(c, world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[states] {c.get('id')}: {exc!r}")


def view(c, world):
    """For the Persona tab: every state, which one they're in, what makes it, and the traits it lends them."""
    d, held, seen = data(world), c.get("states") or {}, {}
    out = []
    for sid, spec in (d.get("states") or {}).items():
        pts = score(c, world, spec, seen)
        made = sorted(((p * seen[f] / 100, f) for f, p in (spec.get("from") or {}).items() if abs(p * seen.get(f, 0) / 100) >= 1), key=lambda x: -abs(x[0]))
        out.append({"id": sid, "name": spec.get("name", sid), "polarity": spec.get("polarity"), "description": spec.get("description"),
                    "severity": spec.get("severity", 0), "default": bool(spec.get("default")),
                    "in": sid in held, "score": pts, "enter": spec.get("enter"), "leave": spec.get("leave"),
                    "traits": [t for t in spec.get("dynamic_traits") or [] if not (_young(c) and t in ADULT_ONLY) and kind(t, world) != "permanent"],
                    "made_of": [{"what": f.replace("_", " "), "points": round(p)} for p, f in made]})
    return out


from core import spread as _spread                         # everyone at a time of their own
_scheduler.register_hourly(OWNER, _spread.hourly(OWNER, hour), at=0)
