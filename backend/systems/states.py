"""
systems/states.py -- the state someone is in (sad, depressed, irritable, cheerful...) and the traits it lends them.

The user (2026-12-27): some traits "ought to be changed dynamically and don't really belong in the context of a
persona", like self-destructive; states with conditions, "a combination of factors", should add "dynamic traits" for as
long as they last, which make some activities likelier -- and states should replace moods.

    simulations/<sim>/states.json   the states: what adds up to each, when it starts and ends, the traits it lends
    c["states"]          {id: {"since": tick, "score": n}}    every state they're in now
    c["dynamic_traits"]  the traits those lend them (never saved among who they are)
    c["mood"]            the one that shows, in the old moods' shape: everything that read moods reads this

Unlike the old moods, which ran on a timer, a state lasts exactly as long as what causes it -- it starts at `enter`
points and ends below `leave`, so it doesn't flicker. RETIRED traits are states now: taken out of the personality of
anyone who has one (the trait log says so).

    now(c)          who they are plus what their states add
    lean(c, what)   how much likelier than usual: "substances", "quarrel", "chores", "fun", "company", "screen"
"""

import json
import os

from core import scheduler as _scheduler
from core.definitions import BASE

OWNER = "states"
SWEEP_S = 60
DAY = 86400
RETIRED = {"self_destructive", "apathetic", "defeatist", "moody", "nervous"}
WHY_RETIRED = "this comes and goes with how they feel now (a state), so it isn't part of who they are"
GOOD_FADES_S, SHAME_FADES_S, LOSS_FADES_S = 3 * 3600, 2 * 3600, 14 * DAY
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


# ── what a state is made of: each 0-1 ─────────────────────────────────────────────────────────────────────────────────

def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _unmet(c, *needs):
    lt = c.get("lt_needs") or {}
    return max([_n((lt.get(k) or {}).get("frustration")) for k in needs] or [0.0])


def _worst_needs(c, world):
    fr = sorted((_n((n or {}).get("frustration")) for n in (c.get("lt_needs") or {}).values()), reverse=True)[:3]
    return sum(fr) / 3


def _fresh(c, world, tags, fades, weight=lambda m: 1.0):
    """The strongest memory with one of these tags, fading to 0 over `fades`."""
    now, best = world.get("tick", 0), 0.0
    for m in (c.get("memories") or [])[-60:]:
        if isinstance(m, dict) and tags & set(m.get("tags") or []):
            left = 1 - (now - (m.get("tick") or 0)) / fades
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


def _tired(c, world):
    b = c.get("body") or {}
    return max(_n(b.get("fatigue")), _n(b.get("sleep_debt"))) / 100


FACTORS = {
    "self_pity": lambda c, w: _n((c.get("self_pity") or {}).get("level")) / 100,
    "stress": lambda c, w: _n(c.get("_stress_slow", c.get("stress"))) / 100,      # a slow average: not one bad moment
    "calm": lambda c, w: 1 - _n(c.get("stress")) / 100,
    "heat": lambda c, w: _n(c.get("emotional_temperature")) / 100,
    "grievance": lambda c, w: max([_n(g.get("weight")) for g in c.get("grievances") or [] if not g.get("resolved")] or [0]) / 15,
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


def _lent(c, sid, spec):
    """The traits this state lends them: the state's own, and what the director wrote for them in it."""
    own = (c.get("mood_traits") or {}).get(sid) or []
    return [t for t in dict.fromkeys([*(spec.get("dynamic_traits") or []), *own]) if not (_young(c) and t in ADULT_ONLY)]


def update(c, world):
    """Work out which states they're in now."""
    d, tick, seen = data(world), world.get("tick", 0), {}
    was, now = c.get("states") if isinstance(c.get("states"), dict) else {}, {}
    age = c.get("age") if isinstance(c.get("age"), (int, float)) else 30
    for sid, spec in (d.get("states") or {}).items():
        if age < spec.get("min_age", 0):
            continue
        pts = score(c, world, spec, seen)
        if pts >= (spec["leave"] if sid in was else spec["enter"]):
            now[sid] = {"since": (was.get(sid) or {}).get("since", tick), "score": pts}
    specs = d.get("states") or {}
    for sid in list(now):
        for milder in specs[sid].get("instead_of") or []:
            now.pop(milder, None)
    if any(specs[s].get("dark") for s in now):
        now = {s: v for s, v in now.items() if specs[s].get("polarity") != "positive"}
    c["states"] = now
    traits = []
    for sid in now:
        traits += [t for t in _lent(c, sid, specs[sid]) if t not in traits]
    c["dynamic_traits"] = traits
    _show(c, world, next(iter(now), None), specs)
    return now


def _show(c, world, sid, specs):
    mood = c.get("mood") if isinstance(c.get("mood"), dict) else None
    if sid is None:
        if mood and mood.get("state"):
            c["mood"] = None
        return
    if mood and mood.get("state") and mood.get("id") == sid:
        return
    from brain import emotion as E
    spec, floor = specs[sid], specs[sid].get("heat_floor", 0)
    c["mood"] = {"id": sid, "state": True, "name": spec.get("name", sid), "polarity": spec.get("polarity", "neutral"),
                 "emotion": spec.get("emotion"), "behavior_flags": [sid], "need_modifiers": spec.get("need_modifiers") or {},
                 "emotional_temperature_range": [floor, 100], "started_ts": E._now_ts(c, world)}
    c.pop("_mood_cooldown_until_ts", None)
    E._apply_mood_need_modifiers(c)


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
        for t in _lent(c, sid, spec):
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
    """Traits that are states now go from who they are."""
    from systems.personality_profile import TRAIT_LISTS, note_trait_change
    for f in TRAIT_LISTS:
        gone = [t for t in c.get(f) or [] if t in RETIRED]
        if gone:
            c[f] = [t for t in c[f] if t not in RETIRED]
            note_trait_change(c, world, removed=gone, why=WHY_RETIRED, field=f)


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False:
            continue
        try:
            update(c, world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[states] {c.get('id')}: {exc!r}")


def view(c, world):
    """For the Persona tab: every state, which they're in, what makes it, and the traits it lends them."""
    d, held, seen = data(world), c.get("states") or {}, {}
    out = []
    for sid, spec in (d.get("states") or {}).items():
        pts = score(c, world, spec, seen)
        made = sorted(((p * seen[f], f) for f, p in (spec.get("from") or {}).items() if abs(p * seen.get(f, 0)) >= 1), key=lambda x: -abs(x[0]))
        out.append({"id": sid, "name": spec.get("name", sid), "polarity": spec.get("polarity"), "description": spec.get("description"),
                    "in": sid in held, "score": pts, "enter": spec["enter"], "leave": spec["leave"],
                    "traits": [t for t in spec.get("dynamic_traits") or [] if not (_young(c) and t in ADULT_ONLY)],
                    "made_of": [{"what": f.replace("_", " "), "points": round(p)} for p, f in made]})
    return out


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, 50)
