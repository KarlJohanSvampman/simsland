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
from systems.build_up import builds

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
    from systems.states import now
    traits = now(c)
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
    if not builds(c, "takes_work_home", chance):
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


# ── what it takes ───────────────────────────────────────────────────────────────────────────────────────────────────
#
# The user (2026-12-01): "working from home requires a computer or a table to sit at, same for homework, and it should
# require a school book ... for work from home to occasionally mean a meeting on the phone or video link with computer
# and also privacy".
#
#   homework        their school books (a schoolchild has them -- ensure_school_books), at the desk computer or a chair
#                   at a table (systems/interactions.py's "desk" fallbacks)
#   work from home  the desk computer, or a chair at a table with a laptop of their own ("computer" fallbacks)
#   a meeting       once in a while (MEETING_CHANCE, at most once per evening of it): a video call (the computer, or a
#                   laptop on the bed) or a phone call (their phone, sitting on the bed) -- only somewhere private: a room
#                   with nobody else in it, which they lock if they can (systems/privacy.py, "required").

SCHOOL_BOOKS = "school_books"
MEETING_CHANCE = 0.3
MEETING_MINUTES = (30, 45)


def is_schoolchild(c):
    age = c.get("age")
    return age is not None and 6 <= age < 18 and (c.get("current_school") or c.get("age_group") in ("child", "teen"))


def has_school_books(c):
    return any(i.get("template_id") == SCHOOL_BOOKS or i.get("object_type") == SCHOOL_BOOKS for i in c.get("inventory") or [])


def ensure_school_books(c, world=None):
    """A schoolchild has their school books -- given once."""
    if c.get("_school_books_given") or not is_schoolchild(c) or c.get("alive") is False:
        return False
    c["_school_books_given"] = True
    if has_school_books(c):
        return False
    try:
        from systems.personal_items import make_item, add_item
        add_item(c, make_item(SCHOOL_BOOKS, world=world, location="backpack", owner_id=c.get("id")))
        return True
    except Exception as exc:                      # noqa: BLE001
        print(f"[evening_tasks] school books for {c.get('id')}: {exc!r}")
        return False


def _home(world, c):
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    return hh.get("home_id") or c.get("building_id")


def private_spot(c, world, interactions, bedroom_only=False):
    """The nearest free spot of these kinds at home in a room nobody else is in (and nobody has locked): (prop, anchor)."""
    from systems.privacy import prop_room, others_in_room, locked_against, room_kind
    from systems.props import prop_distance
    home = _home(world, c)
    best, best_d = None, None
    for p in world.get("props") or []:
        if p.get("building_id") != home or p.get("carried_by"):
            continue
        a = next((a for a in p.get("anchors") or [] if a.get("interaction") in interactions and not a.get("occupied_by")), None)
        if not a:
            continue
        room = prop_room(world, p)
        if not room or others_in_room(world, c, room) or locked_against(c, world, room):
            continue
        if bedroom_only and room_kind(room) != "bedroom":
            continue
        d = prop_distance(c, p)
        if best_d is None or d < best_d:
            best, best_d = (p, a), d
    return best


def choose_wfh_activity(c, world, rnd=random):
    """What an evening of work from home is right now: once in a while a meeting first -- a video call or a phone call,
    somewhere private -- else the work itself."""
    block = c.get("active_schedule_block") or {}
    key = block.get("plan_id") or DP.today_key(world)
    if c.get("_wfh_meeting_for") == key or rnd.random() >= MEETING_CHANCE:
        return "work_from_home"
    c["_wfh_meeting_for"] = key
    from systems.personal_items import has_computer, phone_is_usable
    options = []
    spot = private_spot(c, world, ("computer_use", "use_computer"))
    if not spot and has_computer(c, world):
        spot = private_spot(c, world, ("sleep",), bedroom_only=True)          # the laptop, on the bed
    if spot:
        options.append(("video", spot))
    if phone_is_usable(c):
        spot = private_spot(c, world, ("sleep",), bedroom_only=True)
        if spot:
            options.append(("phone", spot))
    if not options:
        return "work_from_home"                   # nowhere private for a call: just the work
    kind, (prop, anchor) = rnd.choice(options)
    c["_meeting"] = {"kind": kind, "prop_id": prop["id"], "anchor": anchor.get("name"), "interaction": anchor.get("interaction"),
                     "minutes": rnd.randint(*MEETING_MINUTES)}
    return "work_video_call" if kind == "video" else "work_phone_call"


def meeting_done(c, world):
    """A work call over: who it was with goes in their memory."""
    m = c.pop("_meeting", None) or {}
    names = []
    try:
        from systems.offgrid import _find_colleagues
        names = [x.get("name", "").split(" ")[0] for x in _find_colleagues(c, world, limit=3) if isinstance(x, dict)]
    except Exception:                             # noqa: BLE001
        pass
    how = "a video call" if m.get("kind") == "video" else "a phone call"
    who = f" with {', '.join(n for n in names if n)}" if any(names) else " with colleagues"
    from brain.memory import store_memory
    store_memory(c, f"You had {how}{who} for work, from home.", importance=0.3, tags=["work", "meeting"],
                 tick=world.get("tick", 0), source="internal")
