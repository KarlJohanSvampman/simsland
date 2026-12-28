"""
systems/states.py -- the state someone is in (sad, depressed, irritable, cheerful...) and the traits it lends them.

The user (2026-12-27): some traits "ought to be changed dynamically and don't really belong in the context of a
persona", like self-destructive; states with conditions, "a combination of factors", should add "dynamic traits" for as
long as they last, which make some activities likelier -- and states should replace moods.

    simulations/<sim>/states.json   the states: how severe each is, what adds up to it, when it starts and ends, the traits it lends
    c["states"]          {id: {"since": tick, "score": n}}    the one state they're in (the user, 2026-12-28: "there can only
                                                              be one active state at the time")
    c["dynamic_traits"]  the traits it lends them (never saved among who they are)
    c["mood"]            the same state, for showing: {id, name, polarity, why}. mind(c) is its id

Looked at once an hour. As long as the state they're in still holds, only more severe ones are looked at, the most severe
first; once it has ended, all of them are. When none applies they're in the default one (neutral). No chance is involved.

On 2026-12-27 the user had the "feeling" word (c["emotion"]) and the worked-up temperature behind it removed: "this is
why we have a stress meter already ... show only state of mind". What used to heat someone up adds stress (strain), and
Furious comes from anger pressure (systems/impulse.py) and what they were just provoked by.

Whether a trait can come from a state, belong to the personality, or both is "kind" in definitions.json trait_templates:
"permanent" | "dynamic" | "both". A dynamic one is taken out of the personality of anyone who has it (the trait log says so),
and a state can't lend a permanent one.

    now(c)          who they are plus what their states add
    lean(c, what)   how much likelier than usual: "substances", "quarrel", "chores", "fun", "company", "screen"
"""

import json
import math
import os

from core import scheduler as _scheduler
from core.definitions import BASE

OWNER = "states"
HOUR = 3600
DAY = 86400
WHY_NOT_THEIRS = "this comes and goes with how they feel now (a state), so it isn't part of who they are"
# What just happened counts in full for FULL_S -- states are looked at once an hour, so it is always seen -- and then fades.
FULL_S = HOUR
GOOD_FADES_S, SHAME_FADES_S, LOSS_FADES_S, PROVOKED_FADES_S = 3 * HOUR, 2 * HOUR, 14 * DAY, 2 * HOUR
SLOW_STRESS_TAU_S = 6 * 3600
# Bad enough to make someone furious on its own. Anything else makes them irritable (live 2026-12-28: two sims were
# furious over a broken promise) -- unless it piles up: that is anger pressure (systems/impulse.py).
GRAVE = {"betrayed", "threatened", "stole", "flirting_with_partner", "partner_jealousy", "partner_harassed", "sexual_harassment",
         "ignored_rejection", "absence_lie_caught", "identity_shame", "fight_loss_humiliation", "gang_violence", "gang_war"}
GONE = ("emotion", "emotional_temperature", "emotion_causes", "_emotion_seen_ts", "_emotion_relax_ts", "_mood_cooldown_until_ts", "_mood_cooldown_until")
SHAME = {"embarrassed", "humiliation", "ridiculed"}
LOSS = {"death", "bereavement", "funeral"}
ADULT_ONLY = {"self_destructive"}                  # the young get "withdrawn" alone from the same state
_cache = {}


def data(world=None):
    sim = (world or {}).get("sim_id")
    p = BASE / (sim if isinstance(sim, str) else "default") / "states.json"
    if not p.exists():
        p = BASE / "default" / "states.json"
    try:
        mtime = os.path.getmtime(p)
        hit = _cache.get(str(p))
        if not hit or hit[0] != mtime:
            with open(p, encoding="utf-8") as f:
                hit = _cache[str(p)] = (mtime, json.load(f))
        return hit[1]
    except (OSError, ValueError) as exc:
        print(f"[states] {p}: {exc!r}")
        return {"states": {}, "trait_effects": {}, "trait_means": {}}


def kind(trait, world=None):
    """"permanent", "dynamic" or "both"; "both" for one without a definition (the director's own words)."""
    t = ((world or {}).get("definitions") or {}).get("trait_templates")
    if not t:
        from core.definitions import load_definitions
        sim = (world or {}).get("sim_id")
        t = load_definitions(sim if isinstance(sim, str) else "default").get("trait_templates") or {}
    return (t.get(trait) or {}).get("kind") or ("permanent" if trait in t else "both")


def personality_only(templates):
    """The trait templates someone can have as part of who they are (character generation)."""
    return {k: v for k, v in (templates or {}).items() if not (isinstance(v, dict) and v.get("kind") == "dynamic")}


# ── what a state is made of: each 0-1 ─────────────────────────────────────────────────────────────────────────────────

def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _unmet(c, *needs):
    lt = c.get("lt_needs") or {}
    return max([_n((lt.get(k) or {}).get("frustration")) for k in needs] or [0.0])


def _worst_needs(c, world):
    fr = sorted((_n((n or {}).get("frustration")) for n in (c.get("lt_needs") or {}).values()), reverse=True)[:3]
    return sum(fr) / 3


def _left(now_, what, fades):
    return min(1.0, 1 - (now_ - (what.get("tick") or 0) - FULL_S) / fades)


def _fresh(c, world, tags, fades, weight=lambda m: 1.0):
    """The strongest memory with one of these tags: in full for FULL_S, then fading to 0 over `fades`."""
    now, best = world.get("tick", 0), 0.0
    for m in (c.get("memories") or [])[-60:]:
        if isinstance(m, dict) and tags & set(m.get("tags") or []):
            left = _left(now, m, fades)
            best = max(best, min(1.0, left) * weight(m))
    return best


def _good_news(c, world):
    from systems.self_pity import GOOD
    return _fresh(c, world, GOOD - {"hobby", "leisure", "learned"}, GOOD_FADES_S, lambda m: 0.4 + _n(m.get("importance")))


def _loss(c, world):
    def near(m):
        rels = c.get("relationships") or {}
        return max([1.0 if (rels.get(p) or {}).get("kinship") or _n((rels.get(p) or {}).get("friendship")) >= 60 else 0.3
                    for p in m.get("people") or []] or [0.3])
    return _fresh(c, world, LOSS, LOSS_FADES_S, near)


def _partner_near(c, world):
    pid = c.get("partner_id") or c.get("spouse_id")
    p = (world.get("characters") or {}).get(pid) or {}
    return float(bool(pid and c.get("room_id") and p.get("room_id") == c["room_id"] and not p.get("off_grid") and not c.get("off_grid")))


def _provoked(c, world, grave=False):
    """(how much, the grievance): the worst thing done to them just now (grave: of the GRAVE ones), fading over
    PROVOKED_FADES_S."""
    now_, best, what = world.get("tick", 0), 0.0, None
    for g in c.get("grievances") or []:
        if g.get("resolved") or (grave and g.get("event_type") not in GRAVE):
            continue
        left = _left(now_, g, PROVOKED_FADES_S)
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


def strain(c, by):
    """Something got to them (or eased things): stress, 0-100."""
    c["stress"] = max(0.0, min(100.0, _n(c.get("stress")) + by))


def _tired(c, world):
    b = c.get("body") or {}
    return max(_n(b.get("fatigue")), _n(b.get("sleep_debt"))) / 100


def _using(c, world, stimulants):
    """How deep they are in what drags them down (drink, drugs), or in what winds them up."""
    from systems.work_attendance import DEPRESSANTS, STIMULANTS
    from systems.addictions import craving
    return max([craving(c, k, world) for k in (c.get("addictions") or {}) if k in DEPRESSANTS and (k in STIMULANTS) == stimulants] or [0.0])


FACTORS = {
    "self_pity": lambda c, w: _n((c.get("self_pity") or {}).get("level")) / 100,
    "stress": lambda c, w: _n(c.get("_stress_slow", c.get("stress"))) / 100,      # a slow average: not one bad moment
    "calm": lambda c, w: 1 - _n(c.get("stress")) / 100,
    "anger": lambda c, w: _n((c.get("impulse_state") or {}).get("anger_pressure")),       # boils over at 0.75
    "provoked": lambda c, w: _provoked(c, w)[0],
    "wronged": lambda c, w: _provoked(c, w, grave=True)[0],
    "worries": lambda c, w: sum(x.get("status") == "active" for x in (c.get("worry_cases") or {}).values()) / 3,
    "illness": lambda c, w: float("depression" in (c.get("mental_health") or [])),
    "unmet_needs": _worst_needs,
    "loneliness": lambda c, w: _unmet(c, "socialize"),
    "longing": lambda c, w: _unmet(c, "romance"),
    "boredom": lambda c, w: _unmet(c, "play"),
    "fun_met": lambda c, w: 1 - _unmet(c, "play") if (c.get("lt_needs") or {}).get("play") else 0.0,
    "cooped_up": lambda c, w: _unmet(c, "adventure", "nature"),
    "tired": _tired,
    "rested": lambda c, w: 1 - _tired(c, w),
    "good_news": _good_news,
    "shame": lambda c, w: _fresh(c, w, SHAME, SHAME_FADES_S),
    "loss": _loss,
    "partner_near": _partner_near,
    "substances": lambda c, w: _using(c, w, False),
    "stimulants": lambda c, w: _using(c, w, True),
    "family_pressure": lambda c, w: _n((c.get("repression_state") or {}).get("repression_score")),
}


def score(c, world, spec, seen=None):
    seen = {} if seen is None else seen
    total = 0.0
    for name, points in (spec.get("from") or {}).items():
        if name not in seen:
            seen[name] = max(0.0, min(1.0, FACTORS[name](c, world))) if name in FACTORS else 0.0
        total += points * seen[name]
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
            p = score(c, world, specs[sid], seen)
            if p >= specs[sid]["enter"]:
                theirs, pts = sid, p
                break
    if theirs is None:
        theirs, pts = default(specs), 0
    now = {theirs: {"since": (was.get(theirs) or {}).get("since", tick), "score": pts}} if theirs else {}
    c["states"] = now
    c["dynamic_traits"] = [t for sid in now for t in _lent(c, sid, specs[sid], world)]
    _show(c, world, theirs, specs)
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


def priority(c, intention):
    """What their state does to how much this matters: -MOST..+10 points. Never children, pets, medicine or danger."""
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


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False:
            continue
        try:
            if not c.get("is_workplace_npc") and (c.get("age") or 0) >= 5:
                from systems.self_pity import live
                live(c, world)                            # how low they are by now: several states are made of it
            update(c, world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[states] {c.get('id')}: {exc!r}")


def view(c, world):
    """For the Persona tab: every state, which one they're in, what makes it, and the traits it lends them."""
    d, held, seen = data(world), c.get("states") or {}, {}
    out = []
    for sid, spec in (d.get("states") or {}).items():
        pts = score(c, world, spec, seen)
        made = sorted(((p * seen[f], f) for f, p in (spec.get("from") or {}).items() if abs(p * seen.get(f, 0)) >= 1), key=lambda x: -abs(x[0]))
        out.append({"id": sid, "name": spec.get("name", sid), "polarity": spec.get("polarity"), "description": spec.get("description"),
                    "severity": spec.get("severity", 0), "default": bool(spec.get("default")),
                    "in": sid in held, "score": pts, "enter": spec.get("enter"), "leave": spec.get("leave"),
                    "traits": [t for t in spec.get("dynamic_traits") or [] if not (_young(c) and t in ADULT_ONLY) and kind(t, world) != "permanent"],
                    "made_of": [{"what": f.replace("_", " "), "points": round(p)} for p, f in made]})
    return out


_scheduler.register_hourly(OWNER, sweep, at=50)
