"""
systems/offgrid_roster.py -- the roster of everything a character can be away for (simulations/<sim>/offgrid_activities.json).

One entry per kind of trip: work, school, the errands (shopping, the gym, a coffee...), appointments (the doctor, a job
interview...), and the leisure activities a character can sign up for (lessons, groups and teams -- systems/leisure.py).
Every entry has a `kind`, so a generic errand can be told apart from a leisure activity (the Off-Grid tab shows it), and
most have a one-way `distance_km` range: the travel time there and back is part of the trip.

    entry(reason)          the roster entry for a trip reason ("gym", "leisure:band", "watch:band", ...)
    kind_of(reason)        "work" | "school" | "errand" | "appointment" | "leisure" | "watching" | "stay" | "other"
    leisure_templates()    {id: entry} for kind == "leisure"
    distance_for(c, reason)  this character's own distance for an errand (picked once from the range, then kept)
    travel_minutes(km)     one way: walking up to WALK_KM, else driving at DRIVE_KMH plus parking
"""

import json
import os
import random

from core.definitions import BASE

WALK_KM = 1.2                 # further than this, they drive (or are driven, or take the bus)
WALK_MIN_PER_KM = 12
DRIVE_KMH = 40
DRIVE_OVERHEAD_MIN = 5        # getting the car out, parking

_cache = {}                   # sim_id -> (mtime, data)


def path(sim_id="default"):
    return BASE / sim_id / "offgrid_activities.json"


def load(sim_id="default"):
    p = path(sim_id)
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        return {}
    hit = _cache.get(sim_id)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        with open(p, encoding="utf-8") as f:
            data = (json.load(f) or {}).get("activities") or {}
    except (OSError, ValueError) as exc:
        print(f"[offgrid_roster] {p}: {exc!r}")
        data = {}
    _cache[sim_id] = (mtime, data)
    return data


def _base_reason(reason):
    reason = str(reason or "")
    for prefix in ("leisure:", "watch:"):
        if reason.startswith(prefix):
            return reason[len(prefix):]
    return reason


def entry(reason):
    return load().get(_base_reason(reason))


def kind_of(reason):
    reason = str(reason or "")
    if reason.startswith("watch:"):
        return "watching"
    if reason.startswith("event:"):
        return "leisure"
    e = entry(reason)
    return (e or {}).get("kind") or "other"


def label_of(reason):
    e = entry(reason) or {}
    if str(reason).startswith("watch:"):
        return f"Watching: {e.get('label') or _base_reason(reason)}"
    return e.get("label")


def leisure_templates():
    return {k: v for k, v in load().items() if v.get("kind") == "leisure"}


def key_events(reason):
    return [tuple(x) for x in (entry(reason) or {}).get("key_events") or []]


def travel_minutes(km):
    """One way."""
    if not km:
        return 0
    if km <= WALK_KM:
        return max(2, round(km * WALK_MIN_PER_KM))
    return round(DRIVE_OVERHEAD_MIN + km / DRIVE_KMH * 60)


def pick_distance(rng_range, rnd=random):
    lo, hi = (list(rng_range) + [0, 0])[:2] if rng_range else (0, 0)
    return round(rnd.uniform(float(lo), float(hi or lo)), 1) if hi or lo else 0.0


def distance_for(c, reason):
    """This character's own one-way distance for an errand or appointment: picked from the roster's range the first
    time, then always the same (their gym, their pharmacy)."""
    base = _base_reason(reason)
    e = entry(base) or {}
    if not e.get("distance_km"):
        return 0.0
    mine = c.setdefault("place_distances", {})
    if base not in mine:
        mine[base] = pick_distance(e["distance_km"])
    return mine[base]
