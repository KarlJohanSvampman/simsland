"""
systems/news_habit.py -- the news reaches those who read, watch or hear it, once a day as an activity.

The user (2026-12-28): "consumption of news cycle could work the same as spending an activity researching a choice", "and the same
consumption lets have it run daily to randomly lift the news category up to the top, so a binary thing".
Before, every headline worried everybody within the hour, asleep or not.

    day(c, world)          once a day, at a random time from morning to evening: the newspaper if they have one on them, else their phone or a
                           computer. Something more important first (looked at again later); something less important is dropped and
                           picked up again afterwards (systems/making_room.py)
    saw(c, world, item)    they've come across a news item: c["_news_seen"] (ids) -- what they can talk about, and what may worry them
                           (new_to_them, systems/worry_cases.py)
    finished               the first read of the day is done: the news goes to the top of what they like to talk about, or not
                           (`news_lift_chance`, systems/topic_lists.py::news)
"""

import random

OWNER = "news_habit"
HOURS, UNTIL = (7, 20), 22
MIN_AGE, KEPT = 13, 30
READING = ("read_newspaper", "browse_news", "computer_news")


def items(world, ids):
    by = {n.get("id"): n for n in world.get("news") or [] if isinstance(n, dict)}
    return [by[i] for i in ids if i in by]


def seen(c, world):
    return items(world, c.get("_news_seen") or [])


def saw(c, world, item):
    i = (item or {}).get("id")
    if not i or i in (c.get("_news_seen") or []):
        return
    c["_news_seen"] = (c.get("_news_seen") or [])[-(KEPT - 1):] + [i]
    from systems.politics_personal import heard_news
    heard_news(c, world, item)
    from systems import policies
    policies.heard(c, world, item)
    c["_news_fresh"] = (c.get("_news_fresh") or [])[-(KEPT - 1):] + [i]


def new_to_them(c, world):
    """What they've come across since this was last asked, the newest first."""
    return list(reversed(items(world, c.pop("_news_fresh", None) or [])))


def _later(c, world):
    from core import scheduler
    if ((world.get("calendar") or {}).get("hour") or 0) < UNTIL:
        scheduler.schedule_in(world, f"{OWNER}:{c['id']}", "today", random.randint(1200, 2400))


def day(c, world):
    if (c.get("age") or 0) < MIN_AGE or c.get("alive") is False or not world.get("news") or c.get("_news_day") == _today(world):
        return
    from systems.hobby_time import _free
    from systems.making_room import CAN_RESUME, can_leave, remember
    act = (c.get("activity") or {}).get("type")
    if act in READING:
        return
    if not _free(c, world):
        if act not in CAN_RESUME or not can_leave(c, world) or not _free({**c, "activity": None}, world):
            _later(c, world)
            return
        remember(c, world)
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world, reason="time for the news")
    from systems import action_router as AR
    was, c["activity"] = c.get("activity"), None
    for kind, go in (("read_newspaper", AR._route_read_newspaper), ("browse_news", AR._route_browse_news), ("computer_news", AR._route_computer_news)):
        go(c, world, {"type": kind})
        if (c.get("activity") or {}).get("type") == kind:
            c["_news_day"] = _today(world)
            return
    c["activity"] = c.get("activity") or was
    _later(c, world)


def _today(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"


def finished(data, world, rng=random):
    if (data or {}).get("activity_type") not in READING:
        return
    c = (world.get("characters") or {}).get(data.get("character_id"))
    if c and c.get("_news_thrown") != _today(world):      # once a day, however often they look
        c["_news_day"] = c["_news_thrown"] = _today(world)
        from systems.topic_lists import news
        news(c, world, rng)


from core import scheduler as _scheduler, spread as _spread   # noqa: E402
from core.event_bus import subscribe as _subscribe            # noqa: E402

_scheduler.register_daily(OWNER, _spread.daily(OWNER, day, hours=HOURS), at=0)
_subscribe("activity_finished", finished)
