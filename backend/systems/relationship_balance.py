"""
systems/relationship_balance.py -- friendship that grows, fades and is named the way it does between people
(live 2026-12-16: neighbours at friendship 100 and "close friend", a 29-year-old the "close friend" of the 6-year-old
next door, a married couple "enemies" at friendship 99).

  GROWTH   brain/relationships.py::normalize_relationship (every change passes through it) holds friendship to what a
           day can bring: from where it stood at the start of the day, at most DAILY_GAIN more -- less the higher it
           already is. Losses aren't held back.
  FADING   daily, in game time: someone you haven't dealt with for a few days drifts back toward where you'd be with a
           stranger; family barely.
  LABELS   rel["state"]: high hostility AND high friendship is "conflicted", not "enemy".
           designation: hours count only when they were actually together -- same building (or both outside) and
           having dealt with each other in the last hour (sim_loop._near_each_other counted anyone within 8 tiles,
           through the walls between two houses).
  CHILDREN an adult and someone else's child (no kin, another household) stay at friendly-neighbour level: friendship
           capped at CHILD_CAP, no attraction or romantic interest at all.
  ONCE     recalibrate(): rebuild each non-family friendship from the pair's actual positive and negative interactions,
           only ever lowering it, and set the designation to what that friendship supports.
"""

import math

DAILY_GAIN = 6.0
DAY_S = 86400
FADE_AFTER_DAYS = 3
FADE_PER_DAY = 0.04          # of the distance to the baseline, per day without dealing with each other
FAMILY_FADE_PER_DAY = 0.004
BASELINE = 5.0
CHILD_CAP = 30.0
ADULT_AT = 18
VERSION = 1

_DAY = {"n": None, "tick": None}   # the sim day and tick, set each tick (sim_loop) -- normalize_relationship has no world


def set_day(world):
    _DAY["tick"] = int(world.get("tick", 0))
    _DAY["n"] = _DAY["tick"] // DAY_S


def now_tick():
    return _DAY["tick"]


def hold_growth(rel):
    """Called from normalize_relationship after any change: friendship can't outgrow the day."""
    day = _DAY["n"]
    f = rel.get("friendship")
    if day is None or not isinstance(f, (int, float)):
        return
    if rel.get("_f_day") != day:
        rel["_f_day"] = day
        rel["_f_start"] = min(float(f), float(rel.get("_f_last", f)))   # a gain made just now doesn't count as the start
    start = float(rel.get("_f_start", f))
    room = DAILY_GAIN * max(0.15, 1.0 - max(start, 0.0) / 100.0)
    if f > start + room:
        rel["friendship"] = f = start + room
    cap = rel.get("_cap")
    if cap is not None and f > cap:
        rel["friendship"] = f = cap
    if rel.get("_no_romance"):
        rel["attraction"] = rel["attraction_visible"] = rel["romantic_interest"] = rel["sexual_interest"] = 0
    rel["_f_last"] = rel.get("friendship")


def state_for(rel):
    """rel["state"] by the numbers, with "conflicted" for love-and-fighting."""
    friendship, attraction = rel.get("friendship", 0), rel.get("attraction", 0)
    hostility, familiarity, trust = rel.get("hostility", 0), rel.get("familiarity", 0), rel.get("trust", 0)
    if hostility > 60 and friendship > 50:
        return "conflicted"
    if hostility > 60:
        return "enemy"
    if attraction > 60 and not rel.get("_no_romance"):
        return "romantic_interest"
    if friendship > 60:
        return "close_friend"
    if friendship > 30:
        return "friend"
    if familiarity > 15:
        return "acquaintance"
    if trust < -40:
        return "distrusted"
    return "stranger"


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _kin(a, b_id):
    return bool(((a.get("relationships") or {}).get(b_id) or {}).get("kinship"))


_PARTNER_KIN = {"spouse", "husband", "wife", "partner", "fiance", "fiancee", "fiancé", "fiancée", "boyfriend",
                "girlfriend", "ex_spouse", "ex_partner", "ex"}


def _blood_kin(a, b_id):
    """Family that can't be romantic -- not a spouse or a partner. (Live 2026-12-17: _kin() counted "spouse", so every
    married couple got _no_romance and their attraction was zeroed every day.)"""
    k = str(((a.get("relationships") or {}).get(b_id) or {}).get("kinship") or "").lower().replace("-", "_")
    return bool(k) and k not in _PARTNER_KIN


def child_pair(a, b):
    """An adult and someone else's child (or a child and an unrelated adult)."""
    if (_age(a) >= ADULT_AT) == (_age(b) >= ADULT_AT):
        return False
    if a.get("household_id") and a.get("household_id") == b.get("household_id"):
        return False
    return not (_kin(a, b.get("id")) or _kin(b, a.get("id")))


def stamp_limits(world):
    """The caps on each relationship (children / no romance with a minor)."""
    chars = world.get("characters") or {}
    for a in chars.values():
        for oid, rel in (a.get("relationships") or {}).items():
            b = chars.get(oid)
            if not b or not isinstance(rel, dict):
                continue
            minor_involved = (_age(a) < ADULT_AT) != (_age(b) < ADULT_AT) or (_age(a) < ADULT_AT and _age(b) < ADULT_AT
                                                                                and abs(_age(a) - _age(b)) > 3)
            if child_pair(a, b):
                rel["_cap"] = CHILD_CAP
            else:
                rel.pop("_cap", None)
            if minor_involved or _blood_kin(a, oid) or _blood_kin(b, a.get("id")):
                rel["_no_romance"] = True
            else:
                rel.pop("_no_romance", None)


def fade_daily(world):
    """Once a game day: the ones you haven't dealt with in a while drift back."""
    tick = world.get("tick", 0)
    for a in (world.get("characters") or {}).values():
        for oid, rel in (a.get("relationships") or {}).items():
            if not isinstance(rel, dict):
                continue
            last = rel.get("last_interaction_tick")
            if last is None:
                rel["last_interaction_tick"] = tick       # start counting from now
                continue
            days = (tick - int(last)) / DAY_S
            if days < FADE_AFTER_DAYS:
                continue
            f = float(rel.get("friendship") or 0)
            rate = FAMILY_FADE_PER_DAY if rel.get("kinship") else FADE_PER_DAY
            if f > BASELINE:
                rel["friendship"] = round(f - (f - BASELINE) * rate, 2)
                rel["_f_last"] = rel["friendship"]
            rel["state"] = state_for(rel)


def designation_for(rel):
    f = float(rel.get("friendship") or 0)
    if f > 80:
        return "best_friend" if rel.get("kinship") or rel.get("designation") == "best_friend" else "close_friend"
    if f > 60:
        return "close_friend"
    if f > 30:
        return "friend"
    if float(rel.get("familiarity") or 0) > 15:
        return "acquaintance"
    return "stranger"


def target_friendship(rel):
    """What the pair's history supports: positive interactions build it, negative ones cost more."""
    pos = float(rel.get("positive_interactions") or 0)
    neg = float(rel.get("negative_interactions") or 0)
    raw = 8 + 3 * pos - 4 * neg + 0.15 * float(rel.get("familiarity") or 0)
    if raw <= 0:
        return max(-60.0, raw)
    return round(90 * (1 - math.exp(-raw / 60)), 1)


ORDER = ["stranger", "acquaintance", "friend", "close_friend", "best_friend"]


def recalibrate(world):
    """Once (VERSION): lower inflated friendships to what the history supports; family untouched."""
    if world.get("_rel_balance_v") == VERSION:
        return 0
    stamp_limits(world)
    n = 0
    tick = world.get("tick", 0)
    for a in (world.get("characters") or {}).values():
        for oid, rel in (a.get("relationships") or {}).items():
            if not isinstance(rel, dict):
                continue
            rel.setdefault("last_interaction_tick", tick)
            if rel.get("kinship"):
                rel["state"] = state_for(rel)
                continue
            f = float(rel.get("friendship") or 0)
            t = target_friendship(rel)
            if rel.get("_cap") is not None:
                t = min(t, rel["_cap"])
            if f > t:
                rel["friendship"] = t
                n += 1
            if rel.get("_no_romance"):
                rel["attraction"] = rel["attraction_visible"] = rel["romantic_interest"] = rel["sexual_interest"] = 0
            rel["_f_last"] = rel["friendship"]
            rel["state"] = state_for(rel)
            want = designation_for(rel)
            if rel.get("designation") in ORDER and ORDER.index(rel["designation"]) > ORDER.index(want):
                rel["designation"] = want
    world["_rel_balance_v"] = VERSION
    print(f"[relationship_balance] recalibrated {n} friendships")
    try:
        from core import world_view as WV
        for cid in (world.get("characters") or {}):
            WV.touch("characters", cid)
    except Exception:                                     # noqa: BLE001
        pass
    return n


def together(a, b, world):
    """For the designation's hours: actually together -- same building or both outside, and dealt with each other in
    the last hour."""
    if a.get("building_id") != b.get("building_id"):
        return False
    tick = world.get("tick", 0)
    rel = (a.get("relationships") or {}).get(b.get("id")) or {}
    last = rel.get("last_interaction_tick")
    return last is not None and tick - int(last) <= 3600
