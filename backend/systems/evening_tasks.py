"""
systems/evening_tasks.py -- back from school with homework, back from work with some left to do at home.

The user (2026-12-01): "at that point [the work / school summary] also randomly have the character plan some work from
home later in the evening or else homework, say between 1-2 hours, they should find a free space in their calendar for
this and add it to plans (only one time though)".

When a work shift or a school day ends (systems/offgrid.py::process_return), a roll: a schoolchild may have homework
(HOMEWORK_CHANCE by age), a worker may take some work home (WFH_CHANCE, more for the ambitious, less for the lazy). If so,
1-2 hours go into tonight's plan, in the first free gap from EARLIEST (or half an hour from now) that ends by their
LATEST_END -- a one-off (systems/dated_plans.py), never more than one a day. The block raises a "homework" /
"work_from_home" intention when it starts (systems/scheduling.py), which is the do_homework / work_from_home activity.
"""

import random

from systems import dated_plans as DP

EARLIEST = 17 * 60
MIN_MINUTES, MAX_MINUTES = 60, 120
WFH_CHANCE = 0.25
WFH_KEEN = ("ambitious", "career_ambitious", "diligent", "determined")
WFH_SLACK = ("lazy", "irresponsible", "apathetic")


def homework_chance(age):
    if age is None or age < 7:
        return 0.0
    if age < 10:
        return 0.3
    if age < 13:
        return 0.5
    return 0.6


def latest_end(age):
    if age is not None and age < 13:
        return 20 * 60 + 30
    if age is not None and age < 18:
        return 21 * 60 + 30
    return 22 * 60


def wfh_chance(c):
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    chance = WFH_CHANCE + 0.15 * bool(traits & set(WFH_KEEN)) - 0.15 * bool(traits & set(WFH_SLACK))
    return max(0.0, min(0.8, chance))


def maybe_plan(c, world, reason, rnd=random):
    """Called when a work or school trip ends. Returns the plan made, or None."""
    if reason not in ("work", "school"):
        return None
    today = DP.today_key(world)
    if c.get("_evening_task_day") == today:
        return None                               # one a day
    age = c.get("age")
    if reason == "school":
        chance, activity, label = homework_chance(age), "homework", "Homework"
    else:
        if age is not None and age < 16:
            return None
        chance, activity, label = wfh_chance(c), "work_from_home", "Work from home"
    if rnd.random() >= chance:
        return None
    minutes = rnd.choice(range(MIN_MINUTES, MAX_MINUTES + 1, 15))
    earliest = max(EARLIEST, DP.now_minutes(world) + 30)
    start = DP.free_slot(c, world, today, earliest, latest_end(age), minutes)
    if start is None and minutes > MIN_MINUTES:
        minutes = MIN_MINUTES
        start = DP.free_slot(c, world, today, earliest, latest_end(age), minutes)
    if start is None:
        return None                               # no free hour tonight
    c["_evening_task_day"] = today
    plan = DP.add(c, world, {"date": today, "start": DP.hhmm(start), "end": DP.hhmm(start + minutes),
                             "activity": activity, "label": label, "source": reason})
    try:
        from brain.memory import store_memory
        what = "homework to do" if activity == "homework" else "some work to finish at home"
        store_memory(c, f"You have {what} tonight -- planned for {plan['start']}-{plan['end']}.",
                     importance=0.3, tags=["plan", activity], tick=world.get("tick", 0), source="internal")
    except Exception:                             # noqa: BLE001
        pass
    return plan
