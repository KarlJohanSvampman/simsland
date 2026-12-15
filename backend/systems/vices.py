"""
systems/vices.py -- what someone does away from home that can become a habit: drinking, smoking, drugs, gambling,
partying (the user, 2026-12-15: "if a character picks up habits like smoking, drinking, drugs or gambling, do we
actually display that anywhere?").

Off the map these were story only (systems/offgrid.py's private events: "gambled and lost money", "had a smoke
outside") -- never counted, so nothing built up and nothing showed. Now each one counts:

  a substance   on the addictions record (systems/addictions.py::record_usage): alcohol, cigarettes, cannabis, cocaine
                -- craving and dependence build from it like any other use
  the rest      c["vices"][kind] = {"times", "first_tick", "last_tick", "secret_times"}: gambling, partying, trouble,
                reckless driving -- "secret_times" when they'd rather the household didn't know

The inspector's Health tab shows both (frontend/src/main.js::_renderHabits).
"""

import random

# what an off-map private event's activity counts as
SUBSTANCE = {"drink_alcohol": "alcohol", "drink_heavily": "alcohol", "smoke": "cigarettes"}
DRUGS = ("cannabis", "cannabis", "cannabis", "cocaine", "amphetamines")      # "used drugs while away": mostly weed
OTHER = {"gamble": "gambling", "party_late": "partying", "illegal_activity": "trouble", "street_race": "reckless"}


def note(c, world, activity, secret=False, rng=random):
    """One time they did `activity` (an off-map private event's key). Returns what it was counted as, or None."""
    from systems.addictions import record_usage
    key = SUBSTANCE.get(activity)
    if activity == "use_drugs":
        key = rng.choice(DRUGS)
    if key:
        record_usage(c, key, world)
        if activity == "drink_heavily":
            record_usage(c, key, world)                   # a heavy night counts double
        return key
    kind = OTHER.get(activity)
    if not kind:
        return None
    v = c.setdefault("vices", {}).setdefault(kind, {"times": 0, "first_tick": world.get("tick", 0), "secret_times": 0})
    v["times"] += 1
    v["last_tick"] = world.get("tick", 0)
    if secret:
        v["secret_times"] = v.get("secret_times", 0) + 1
    return kind


def note_events(c, world, events):
    """systems/offgrid.py: the private events of a trip just ended."""
    out = []
    for ev in events or []:
        got = note(c, world, ev.get("activity"), secret=bool(ev.get("lie_id")))
        if got:
            out.append(got)
    return out
