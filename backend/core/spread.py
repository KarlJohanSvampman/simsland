"""
core/spread.py -- checks that can lead to something don't happen to everyone at the same moment.

The user (2026-12-28), after three people had left for a driving lesson at four in the morning: "checks that run daily will pick a
random hour of the day (office hours) in case it leads to plans, for hourly checks in case it triggers something, delay it for
anywhere between 1 and 60 minutes".

    daily(owner, one, who, hours)    a handler for scheduler.register_daily(owner, ..., at=0): at midnight everyone gets a time of
                                     their own that day, and one(entity, world) runs then
    hourly(owner, one, who)          the same within the hour, 1 to 60 minutes on
    some_day(world, days, hours)     a tick, so many days from now, at a random time within those hours

Each one's turn is a timer of its own ("<owner>:<id>", "today"), so it survives a restart and goes with the character.
"""

import random

from core import scheduler
from core.clock import DAY, HOUR, seconds_into_day

OFFICE = (9, 17)
TURN = "today"


def people(world):
    return {k: c for k, c in (world.get("characters") or {}).items() if c.get("alive") is not False and not c.get("is_workplace_npc")}


def households(world):
    return world.get("households") or {}


def _handler(owner, one, who, delay, also):
    def handler(world, entry=None):
        if entry and entry.get("key") == TURN:
            it = who(world).get(entry["owner"].split(":", 1)[1])
            if it is not None:
                one(it, world)
        elif entry and entry.get("key") != "recurring" and also:
            also(world, entry)
        else:
            for i in list(who(world)):
                scheduler.schedule_in(world, f"{owner}:{i}", TURN, delay(world))
    handler.__name__ = f"spread_{owner}"
    return handler


def daily(owner, one, who=people, hours=OFFICE, also=None, rng=random):
    def delay(world):
        return max(60, int(rng.uniform(hours[0] * HOUR, hours[1] * HOUR) - seconds_into_day(world)))
    return _handler(owner, one, who, delay, also)


def hourly(owner, one, who=people, also=None, rng=random):
    return _handler(owner, one, who, lambda world: int(rng.uniform(60, HOUR)), also)


def some_day(world, days=(0, 0), hours=OFFICE, rng=random):
    now, d = seconds_into_day(world), rng.randint(*days)
    lo = hours[0] * HOUR if d else max(hours[0] * HOUR, now + 60)
    if lo >= hours[1] * HOUR:                             # too late today
        d, lo = d + 1, hours[0] * HOUR
    return int(world.get("tick", 0) + d * DAY - now + rng.uniform(lo, hours[1] * HOUR))
