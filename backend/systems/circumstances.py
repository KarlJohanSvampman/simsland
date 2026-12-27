"""
systems/circumstances.py -- circumstances the simulation can check, for "not when ..." verdicts in the Review tab
(systems/mind_review.py): the time of day, weekday or weekend, where they are, who's there, what they're doing, how
they feel.

Each has an id "group:value". Several of one group: any of them; different groups: all of them at once -- "evening",
"night" and "alone" is: in the evening or at night, while alone.
"""

HOURS = {"morning": (6, 12), "afternoon": (12, 18), "evening": (18, 22), "night": (22, 6)}
TIRED = 70
HUNGRY = 65
STRESSED = 60


def _n(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _here(c, world):
    """Who's in the room with them (someone away on a trip keeps their last room_id: not there)."""
    if not c.get("room_id") or c.get("off_grid"):
        return set()
    return {o.get("id") for o in (world.get("characters") or {}).values()
            if o is not c and o.get("alive", True) and not o.get("off_grid") and o.get("room_id") == c["room_id"]}


def _place(c, world):
    trip = " ".join(str(c.get(k) or "") for k in ("off_grid_reason", "travel_reason")).lower()
    if (c.get("activity") or {}).get("type") == "work" or (c.get("off_grid") and "work" in trip):
        return "work"
    if c.get("off_grid"):
        return "out"
    try:
        from systems.privacy import at_home
        return "home" if at_home(world, c) else "out"
    except Exception:                                     # noqa: BLE001
        return "out"


def _mood(c):
    m = c.get("mood")
    return str(m.get("id") or m.get("name") or m.get("type") or "") if isinstance(m, dict) else ""


def holds(cid, c, world):
    """Is it so right now?"""
    group, _, value = str(cid).partition(":")
    cal = world.get("calendar") or {}
    if group == "time" and value in HOURS:
        a, b = HOURS[value]
        h = int(_n(cal.get("hour")))
        return a <= h < b if a < b else h >= a or h < b
    if group == "day":
        weekend = str(cal.get("weekday") or "").lower() in ("saturday", "sunday")
        return weekend if value == "weekend" else not weekend
    if group == "place":
        return _place(c, world) == value
    if group == "company":
        here = _here(c, world)
        return not here if value == "alone" else value in here
    if group == "doing":
        return (c.get("activity") or {}).get("type") == value
    if group == "feeling":
        b = c.get("body") or {}
        return {"tired": lambda: _n(b.get("fatigue")) >= TIRED, "hungry": lambda: _n(b.get("hunger")) >= HUNGRY,
                "stressed": lambda: _n(c.get("stress")) >= STRESSED}.get(value, lambda: _mood(c) == value)()
    return False


def all_hold(ids, c, world):
    groups = {}
    for i in ids or []:
        groups.setdefault(str(i).split(":")[0], []).append(i)
    return all(any(holds(i, c, world) for i in g) for g in groups.values())


def label(cid, world, who="they"):
    """"it's night", "Robert is there", "they're at home" (who="you": "you're at home")."""
    group, _, value = str(cid).partition(":")
    re = f"{who}'re"
    if group == "time":
        return f"it's {value}"
    if group == "day":
        return f"it's {'the weekend' if value == 'weekend' else 'a weekday'}"
    if group == "place":
        return {"home": f"{re} at home", "work": f"{re} at work"}.get(value, f"{re} out")
    if group == "company":
        if value == "alone":
            return f"{re} alone"
        o = (world.get("characters") or {}).get(value) or {}
        return f"{str(o.get('name') or value).split(' ')[0]} is there"
    if group == "doing":
        return f"{re} busy with: {value.replace('_', ' ')}"
    return f"{re} {value.replace('_', ' ')}"


def sentence(ids, world, who="you"):
    """"it's evening or it's night, and you're alone"."""
    groups = {}
    for i in ids or []:
        groups.setdefault(str(i).split(":")[0], []).append(label(i, world, who))
    return ", and ".join(" or ".join(g) for g in groups.values())


def offer(c, world):
    """What can be chosen for this character: [{id, label, now}], in groups' order."""
    ids = [f"time:{t}" for t in HOURS] + ["day:weekday", "day:weekend", "place:home", "place:work", "place:out", "company:alone"]
    here = _here(c, world)
    ids += [f"company:{o['id']}" for o in (world.get("characters") or {}).values() if o is not c and o.get("alive", True)
            and (o.get("id") in here or (c.get("household_id") and o.get("household_id") == c["household_id"]))]
    act = (c.get("activity") or {}).get("type")
    if act:
        ids.append(f"doing:{act}")
    ids += ["feeling:tired", "feeling:hungry", "feeling:stressed"]
    if _mood(c) and f"feeling:{_mood(c)}" not in ids:
        ids.append(f"feeling:{_mood(c)}")
    return [{"id": i, "label": label(i, world), "now": bool(holds(i, c, world))} for i in ids]


def known(cid, world):
    group, _, value = str(cid).partition(":")
    return bool(value) and (group in ("doing", "feeling") or (group == "time" and value in HOURS)
                            or (group == "day" and value in ("weekday", "weekend"))
                            or (group == "place" and value in ("home", "work", "out"))
                            or (group == "company" and (value == "alone" or value in (world.get("characters") or {}))))
