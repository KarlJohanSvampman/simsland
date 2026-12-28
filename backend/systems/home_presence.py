"""
systems/home_presence.py

General-purpose "how much of today (and recent days) has this character
spent at home" tracking -- its own small module rather than buried
inside systems/telecom.py (the first consumer) since systems/
withdrawal_concern.py (a sustained-high-home-time drama mechanic) needs
the SAME data too. That second consumer is exactly why this round
replaced the original consume-and-reset single-shot API with a proper
daily rollover into a rolling history: two independent systems both
wanting "today's fraction" can't both destructively consume it.

Counted from when they come and go (character.building_changed, away and back), not by looking every hour: time off-grid
counts neither way, as before.
"""

from core.event_bus import subscribe

HOME_FRACTION_HISTORY_DAYS = 14


def is_character_home(c, world):
    household = world.get("households", {}).get(c.get("household_id"))
    if not household:
        return False
    home_building_id = household.get("home_id")
    return home_building_id is not None and c.get("building_id") == home_building_id


def _where(c, world, building=False):
    if c.get("off_grid"):
        return "off"
    if building is False:
        return "home" if is_character_home(c, world) else "out"
    home = (world.get("households", {}).get(c.get("household_id")) or {}).get("home_id")
    return "home" if home is not None and building == home else "out"


def count(c, world, building=False):
    """The time since the last look, by where they were. building: where they are now, when the event says so."""
    from core.clock import now_ts
    now, mark = now_ts(world), c.get("_home_mark")
    if isinstance(mark, dict) and 0 <= now - mark["ts"] <= 2 * 86400 and mark["where"] != "off":
        hours = (now - mark["ts"]) / 3600
        c["_home_hours_total_today"] = round(c.get("_home_hours_total_today", 0) + hours, 4)
        if mark["where"] == "home":
            c["_home_hours_today"] = round(c.get("_home_hours_today", 0) + hours, 4)
    c["_home_mark"] = {"ts": now, "where": _where(c, world, building)}


def _on_move(d, world):
    c = (world.get("characters") or {}).get((d or {}).get("character_id"))
    if c and c.get("household_id") and not c.get("is_workplace_npc"):
        count(c, world, d["building_id"] if "building_id" in d else False)


for _e in ("character.building_changed", "character.offgrid", "character.returned"):
    subscribe(_e, _on_move)


def roll_over_home_presence_day(c, world=None):
    """Called once per real calendar day (see sim_loop.py -- the SAME
    daily cadence systems/telecom.py's data tick and systems/
    subscriptions.py's peer-desire check already run on). Computes the
    day that just completed, appends it to a rolling, capped history,
    resets the counters, and returns the fraction -- the ONE
    place responsible for the daily reset, so multiple consumers can
    each read the history afterward without stepping on each other via
    a destructive read (the original design's mistake -- fixed here)."""
    if world is not None:
        count(c, world)
    total = c.get("_home_hours_total_today", 0)
    home = c.get("_home_hours_today", 0)
    fraction = (home / total) if total else 0.0

    history = c.setdefault("_home_fraction_history", [])
    history.append(fraction)
    del history[:-HOME_FRACTION_HISTORY_DAYS]

    c["_home_hours_total_today"] = 0
    c["_home_hours_today"] = 0
    return fraction


def recent_home_fraction_average(c, days=3):
    history = c.get("_home_fraction_history", [])
    recent = history[-days:] if days else history
    return sum(recent) / len(recent) if recent else 0.0


def consecutive_high_home_days(c, threshold):
    """How many of the most recent COMPLETED days (walking backward from
    yesterday) had a home fraction at/above threshold -- stops counting
    at the first day that dips below. Used to detect a SUSTAINED
    pattern (systems/withdrawal_concern.py), not a single unusual day."""
    history = c.get("_home_fraction_history", [])
    count = 0
    for frac in reversed(history):
        if frac >= threshold:
            count += 1
        else:
            break
    return count


def consecutive_low_home_days(c, threshold):
    """The mirror image of consecutive_high_home_days() -- how many of the
    most recent COMPLETED days had a home fraction AT/BELOW threshold,
    i.e. a sustained pattern of being away too much rather than staying
    home too much. Used by systems/absence_suspicion.py."""
    history = c.get("_home_fraction_history", [])
    count = 0
    for frac in reversed(history):
        if frac <= threshold:
            count += 1
        else:
            break
    return count
