"""
systems/todo.py -- a character's intentions and expectations as one priority list.

What a character has to do (survival and health needs, the schedule, an expectation to meet, a child to look after) and what they
would like to do (a hobby, a creative outlet, time alone, a compliment, some gossip) are not the same kind of thing. The first are
PRESSING: they have to be attended to, in order, before anything else. The second are for WHEN THERE IS TIME: they are what a
character does once nothing pressing is open, and never instead of it. Expectations already appear among the active intentions
(`expectation:*`), so one list covers both.

    todo_list(c)       -> {"pressing": [intentions, most pressing first], "when_free": [intentions, most wanted first]}
    tier(i)            -> "pressing" | "when_free"

An intention is pressing when it is a survival, health or schedule matter; or a household, chore or social matter that is
important (priority >= PRESSING_PRIORITY) or that has already gone unanswered through a check-in (stage >= 1); anything else
(leisure, identity, impulse, and the less important rest) is for when there is time. The order inside each tier is the existing
brain/intentions.py::final_priority.
"""

from brain.intentions import final_priority

PRESSING_CATEGORIES = {"survival", "health", "schedule"}
CONDITIONAL_CATEGORIES = {"household", "chores", "social", "private"}
PRESSING_PRIORITY = 70
PRESSING_TYPES = {"relieve_worry"}          # a worry that is crowding out their focus is seen to as a need, whatever its category


DAY = 24 * 60 * 60
NOT_YET_OPEN_LEAD = 30 * 60   # an expectation whose window opens further off than this is not pressing yet
SHORT_WINDOW = 3 * 60 * 60     # a window this short (a schedule block) is "due now" while open; a whole day or week is not
CLOSING_LEAD = 2 * 60 * 60     # a daily expectation still unmet this close to the end of the day becomes pressing...
DAY_ENDS_EARLY = 90 * 60       # ...where the day, for doing things with people, ends at 22:30, not midnight


def opens_later(i, lead=60 * 60):
    """Its time hasn't come: the window opens more than `lead` from now (dinner, at four in the afternoon)."""
    from brain import intentions as _ints
    start = i.get("window_start_tick")
    return bool(start is not None and _ints._CURRENT_TICK and start - _ints._CURRENT_TICK > lead)


def tier(i):
    # make_dinner for tomorrow evening, pending all day today: nothing to do about it yet (2026-11-08: two parents'
    # whole day was "pressing", so nothing they wanted for themselves ever ran)
    from brain import intentions as _ints
    start = i.get("window_start_tick")
    if start is not None and _ints._CURRENT_TICK and start - _ints._CURRENT_TICK > NOT_YET_OPEN_LEAD:
        return "when_free"
    # ...and one whose window is open right now is due now, whatever its category (dinner together, "social": it was
    # always behind something pressing and never happened)
    # -- only a real, short window (dinner's hour): a weekly or daily expectation with no schedule block gets the whole
    # period as its window, and counting that as "due now" made it pressing all day (2026-11-09: nothing "when free"
    # ever ran, not even an event reminder)
    end = i.get("window_end_tick")
    if (start is not None and end is not None and _ints._CURRENT_TICK and end - start <= SHORT_WINDOW
            and start - NOT_YET_OPEN_LEAD <= _ints._CURRENT_TICK < end):
        return "pressing"
    # a daily one still not done as the day runs out (relax with someone, a whole-day window: always behind something
    # pressing, so "caught up with other things" every evening -- 24-hour run, 2026-11-12): from 20:30 it's due now
    if (start is not None and end is not None and _ints._CURRENT_TICK and SHORT_WINDOW < end - start <= DAY
            and start <= _ints._CURRENT_TICK and end - DAY_ENDS_EARLY - CLOSING_LEAD <= _ints._CURRENT_TICK < end - DAY_ENDS_EARLY):
        return "pressing"
    if i.get("type") in PRESSING_TYPES:
        return "pressing"
    category = i.get("category")
    if category in PRESSING_CATEGORIES:
        return "pressing"
    if category in CONDITIONAL_CATEGORIES and ((i.get("priority") or 0) >= PRESSING_PRIORITY or (i.get("stage") or 0) >= 1):
        return "pressing"
    return "when_free"


def todo_list(c):
    pressing, when_free = [], []
    for i in c.get("active_intentions", []):
        if (i.get("strength", 1) or 0) <= 0:
            continue
        (pressing if tier(i) == "pressing" else when_free).append(i)
    key = lambda i: -final_priority(i, c)
    return {"pressing": sorted(pressing, key=key), "when_free": sorted(when_free, key=key)}


def has_pressing(c):
    return any(tier(i) == "pressing" for i in c.get("active_intentions", []) if (i.get("strength", 1) or 0) > 0)
