"""
systems/conviction.py -- how firmly someone believes, and what they are on their way to believing.

The user (2026-12-28): "each belief should have a meter for conviction ... goes -100 to 100 and starts at 0 ... anywhere above 50 is a
fundamentalist believer", low enough "and we run a daily check on whether to drop this belief, I would also like to introduce
candidates for beliefs, these will have the same meter but starting at -25 and anywhere above -1 means a daily check for whether this
is adopted as a belief, when they drop beliefs adopt the belief candidate with most conviction to replace it".

    definitions.json belief_rules     start, candidate_start, drop_below, adopt_above, fundamentalist_above; drop_chance and
                                      adopt_chance: percent a day at the line, rising to 100 at the end of the scale; and what moves it:
                                      confirmed / unconfirmed / contradicted (an impression of someone, systems/impressions.py) and
                                      from_others (100 x how much an hour with someone who believes it rubs off, peer_influence.py)

    c["conviction"][belief]           -100..100, of what they believe
    c["belief_candidates"][belief]    {"conviction", "since", "from"}: not theirs yet
    c["conviction_log"]               the latest changes: {tick, belief, by, why}

How firm it is counts in how much it colours what they see (systems/belief_bias.py): from nothing at -100 to double at 100.
"""

import random

LEAST, MOST, LOG_KEPT = -100.0, 100.0, 40
DEFAULTS = {"start": 0, "candidate_start": -25, "drop_below": -50, "adopt_above": -1, "fundamentalist_above": 50, "drop_chance": 10,
            "adopt_chance": 10, "confirmed": 3, "unconfirmed": -0.5, "contradicted": -4, "from_others": 40}


def rules(world=None):
    from systems.meters import section
    return {**DEFAULTS, **{k: v for k, v in section(world, "belief_rules").items() if isinstance(v, (int, float))}}


def of(c, belief, world=None):
    """How firmly, or None when it is neither theirs nor a candidate."""
    if belief in (c.get("held_beliefs") or []):
        return float((c.get("conviction") or {}).get(belief, rules(world)["start"]))
    cand = (c.get("belief_candidates") or {}).get(belief)
    return float(cand["conviction"]) if cand else None


def fundamentalist(c, belief, world=None):
    v = of(c, belief, world)
    return belief in (c.get("held_beliefs") or []) and v > rules(world)["fundamentalist_above"]


def weight(c, belief, world=None):
    v = of(c, belief, world)
    return 1.0 if v is None else 1 + v / 100


def word(v):
    return "fundamentalist" if v > 50 else "firm" if v > 15 else "steady" if v >= -15 else "wavering" if v >= -50 else "about to let go"


def _log(c, world, belief, by, why):
    c["conviction_log"] = (c.get("conviction_log") or [])[-(LOG_KEPT - 1):] + [
        {"tick": (world or {}).get("tick", 0), "belief": belief, "by": round(by, 1), "why": str(why)[:140]}]


def move(c, world, belief, by, why, source_id=None):
    """More (or less) sure of it. Of something that is new to them: a candidate, from candidate_start."""
    from systems.meters import section
    if not by or belief not in section(world, "belief_templates"):
        return
    v, r = of(c, belief, world), rules(world)
    if v is None:
        if by < 0 or not _suits(c, belief, world):
            return
        c.setdefault("belief_candidates", {})[belief] = {"conviction": float(r["candidate_start"]), "since": world.get("tick", 0), "from": source_id}
        _log(c, world, belief, 0, f"came across it: {why}")
        v = float(r["candidate_start"])
    new = round(max(LEAST, min(MOST, v + by)), 2)
    if belief in (c.get("held_beliefs") or []):
        c.setdefault("conviction", {})[belief] = new
    else:
        c["belief_candidates"][belief]["conviction"] = new
        if new <= LEAST:
            del c["belief_candidates"][belief]
    if abs(new - v) >= 0.1:
        _log(c, world, belief, new - v, why)


def impressed(c, world, found, ids, who):
    """An impression was left where something they believe had a say in it. found: belief_bias.leanings()."""
    r = rules(world)
    for o in found:
        liked, less = {i for i, p in o["impressions"].items() if p > 0}, {i for i, p in o["impressions"].items() if p < 0}
        got = set(ids)
        by, how = (r["contradicted"], "didn't fit") if got & less else (r["confirmed"], "just as they'd thought") if got & liked else \
            (r["unconfirmed"], "wasn't what they'd expected") if liked else (0, "")
        move(c, world, o["belief"], by, f"{who}: {how}")


# ── once a day ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _suits(c, belief, world):
    from systems.trait_conflicts import belief_ok
    return belief_ok(c, belief, (world or {}).get("definitions") or {})


def _chance(v, line, end, at_line):
    """Percent: at_line at the line, 100 at the end of the scale."""
    return at_line + (100 - at_line) * max(0.0, min(1.0, (v - line) / (end - line)))


def _name(world, b):
    from systems.meters import section
    return str((section(world, "belief_templates").get(b) or {}).get("name") or b)


def drop(c, world, belief, why):
    from systems.trait_conflicts import _drop_belief
    _drop_belief(c, world, belief, why)
    v = (c.get("conviction") or {}).pop(belief, None)
    _log(c, world, belief, 0, f"no longer believes it: {why}")
    return v


def adopt(c, world, belief, why):
    cand = (c.get("belief_candidates") or {}).pop(belief, None) or {}
    from systems.peer_influence import _make_room_for_belief
    if not _make_room_for_belief(c, belief, world):
        return False
    c.setdefault("held_beliefs", []).append(belief)
    c.setdefault("conviction", {})[belief] = max(float(rules(world)["start"]), float(cand.get("conviction") or 0))
    for gone in [b for b in c["conviction"] if b not in c["held_beliefs"]]:
        del c["conviction"][gone]
    c["_mentality_pending"] = True
    c.setdefault("absorbed_beliefs", []).append({"belief": belief, "source": "conviction", "source_person_id": cand.get("from"),
                                                 "acquired_tick": world.get("tick", 0)})
    c.setdefault("belief_log", []).append({"tick": world.get("tick", 0), "added": belief, "why": why})
    del c["belief_log"][:-30]
    _log(c, world, belief, 0, f"believes it now: {why}")
    from brain.memory import store_memory
    store_memory(c, f"I've come to believe in it: {_name(world, belief)}.", importance=0.6, tags=["belief"], tick=world.get("tick", 0), source="internal")
    return True


def _beats(c, belief, world):
    """A new religion or ideology takes the old one's place, and there is only room for so many: never at the cost of one they are
    surer of."""
    from systems.meters import section
    from systems.peer_influence import MAX_PERSONALITY_TRAITS
    from systems.schema_defaults import EXCLUSIVE_BELIEF_CATEGORIES
    held, T = c.get("held_beliefs") or [], section(world, "belief_templates")
    cat = (T.get(belief) or {}).get("category")
    out = [b for b in held if cat in EXCLUSIVE_BELIEF_CATEGORIES and (T.get(b) or {}).get("category") == cat]
    if not out and len(held) >= MAX_PERSONALITY_TRAITS:
        out = [min(held, key=lambda b: of(c, b, world))]
    return all(of(c, b, world) < of(c, belief, world) for b in out)


def _best(c, world):
    """The candidate they are surest of."""
    fits = [(d["conviction"], b) for b, d in (c.get("belief_candidates") or {}).items()
            if b not in (c.get("held_beliefs") or []) and _suits(c, b, world) and _beats(c, b, world)]
    return max(fits)[1] if fits else None


def day(c, world, rng=random):
    """What has worn too thin may go -- the surest candidate takes its place -- and what they are sure enough of may become theirs."""
    r = rules(world)
    for b in list(c.get("held_beliefs") or []):
        v = of(c, b, world)
        if v < r["drop_below"] and rng.random() * 100 < _chance(v, r["drop_below"], LEAST, r["drop_chance"]):
            drop(c, world, b, "it had worn too thin")
            new = _best(c, world)
            if new:
                adopt(c, world, new, f"in place of {_name(world, b)}")
    best = _best(c, world)
    if best:
        v = of(c, best, world)
        if v > r["adopt_above"] and rng.random() * 100 < _chance(v, r["adopt_above"], r["fundamentalist_above"], r["adopt_chance"]):
            adopt(c, world, best, "had grown sure enough of it")


from core import scheduler, spread                        # noqa: E402

scheduler.register_daily("conviction", spread.daily("conviction", day), at=0)
