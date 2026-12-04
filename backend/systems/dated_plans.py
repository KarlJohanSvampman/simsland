"""
systems/dated_plans.py -- one-off plans on a particular date, in the week schedule.

The week schedule (systems/scheduling.py) is the same every week: sleep, work, school, meals, an evening to relax. A
dated plan is for one day only -- homework tonight, a guitar lesson this Thursday, the band's gig on Saturday, going to
watch your son's match. It is kept on the character (c["dated_plans"]) and put into that weekday's blocks with its date,
so it is re-added when the week is regenerated and ignored on any other date (todays_blocks()).

    plan = {"id", "date": "2026-12-04", "start": "17:00", "end": "18:30", "activity", "label", "source", ...}

    add(c, world, plan)                    keep it and put it in the schedule now
    free_slot(c, world, date, earliest, latest, minutes)   the first gap of that length, or None
    todays_blocks(c, world)                today's blocks, other dates' one-offs left out
"""

import uuid
from datetime import date as _date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# free time, or a meal that can move: a plan can go on top of it (it is cut around the plan) -- out at practice over
# dinner time, they eat when they're back
FLEXIBLE = {"relax", "eat"}
# Free for a plan when another grown-up at home can do it instead (2026-12-03: every parent with a "check_on_kids"
# block at 20-21 missed every evening practice, rehearsal and match -- the other parent tucks the kids in that night).
COVERABLE = {"check_on_kids"}
STEP_MIN = 15


# ── dates ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def today(world):
    cal = world.get("calendar") or {}
    try:
        return _date(int(cal.get("year", 2026)), int(cal.get("month", 1)), int(cal.get("day", 1)))
    except (TypeError, ValueError):
        return _date(2026, 1, 1)


def today_key(world):
    return today(world).isoformat()


def weekday_of(date_key):
    return WEEKDAYS[_date.fromisoformat(date_key).weekday()]


def week_dates(world):
    """{weekday: "YYYY-MM-DD"} for the current week, Monday to Sunday."""
    t = today(world)
    monday = t - timedelta(days=t.weekday())
    return {WEEKDAYS[i]: (monday + timedelta(days=i)).isoformat() for i in range(7)}


def week_key(world):
    y, w, _ = today(world).isocalendar()
    return f"{y}-W{w:02d}"


def hhmm(minutes):
    minutes = max(0, min(24 * 60 - 1, int(minutes)))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def minutes_of(text):
    try:
        h, m = str(text).split(":")[:2]
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return None


def now_minutes(world):
    cal = world.get("calendar") or {}
    return int(cal.get("hour", 0)) * 60 + int(cal.get("minute", 0))


# ── the schedule ──────────────────────────────────────────────────────────────────────────────────────────────────────

def todays_blocks(c, world):
    day = str((world.get("calendar") or {}).get("weekday", "")).lower()
    return blocks_on(c, today_key(world), day)


def blocks_on(c, date_key, weekday=None):
    weekday = weekday or weekday_of(date_key)
    return [b for b in ((c.get("schedule") or {}).get("week") or {}).get(weekday, [])
            if not b.get("date") or b["date"] == date_key]


def _away_over_kids(c, date_key):
    """c already has a plan that day that went over their own COVERABLE block (the other parent covering for them)."""
    return any(p.get("date") == date_key and p.get("covers_kids") for p in c.get("dated_plans") or [])


def _covered(c, world, date_key=None):
    """Another grown-up in c's household who can do c's COVERABLE blocks -- on date_key, one who isn't out over
    their own that day (2026-12-04: Anthony and Rebecca were both out at 20-21 the same evening, each counting on the
    other, and nobody checked on the kids)."""
    if not c or not world:
        return False
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    chars = world.get("characters") or {}
    for m in hh.get("members") or []:
        o = chars.get(m)
        if m == c.get("id") or not o or (o.get("age") or 0) < 18 or o.get("alive") is False:
            continue
        if date_key and _away_over_kids(o, date_key):
            continue
        return True
    return False


def _over_coverable(c, date_key, plan):
    """The plan goes over one of c's COVERABLE blocks that day."""
    s, e = minutes_of(plan.get("start")), minutes_of(plan.get("end"))
    if s is None or e is None:
        return False
    for b in blocks_on(c, date_key):
        bs, be = minutes_of(b.get("start")), minutes_of(b.get("end"))
        if b.get("activity") in COVERABLE and bs is not None and be is not None and bs < e and s < be:
            return True
    return False


def _spans(blocks, covered=False):
    """(start, end) minutes of every block that isn't free time; an overnight block is split at midnight."""
    out = []
    for b in blocks:
        if b.get("activity") in FLEXIBLE or (covered and b.get("activity") in COVERABLE):
            continue
        s, e = minutes_of(b.get("start")), minutes_of(b.get("end"))
        if s is None or e is None:
            continue
        if e <= s:
            out += [(s, 24 * 60), (0, e)]
        else:
            out.append((s, e))
    return out


def free_slot(c, world, date_key, earliest, latest, minutes, extra_busy=()):
    """The first start (minutes after midnight, on a STEP_MIN boundary) from `earliest` such that [start, start+minutes]
    overlaps nothing but free time and ends by `latest`; None if there is no such gap."""
    busy = _spans(blocks_on(c, date_key), _covered(c, world, date_key)) + list(extra_busy)
    start = -(-int(earliest) // STEP_MIN) * STEP_MIN
    while start + minutes <= latest:
        end = start + minutes
        if not any(s < end and start < e for s, e in busy):
            return start
        start += STEP_MIN
    return None


def is_free(c, world, date_key, start, end):
    """[start, end] (minutes) overlaps nothing on that date but free time."""
    return not any(s < end and start < e for s, e in _spans(blocks_on(c, date_key), _covered(c, world, date_key)))


def _cut_free_time(blocks, s, e, coverable=False):
    """Free time overlapping [s, e] is cut around it (kept where at least STEP_MIN of it is left) -- and, for a plan made
    while another grown-up at home could cover them, the COVERABLE blocks too."""
    out = []
    cut = FLEXIBLE | (COVERABLE if coverable else set())
    for b in blocks:
        bs, be = minutes_of(b.get("start")), minutes_of(b.get("end"))
        if b.get("activity") not in cut or bs is None or be is None or be <= bs or not (bs < e and s < be):
            out.append(b)
            continue
        if s - bs >= STEP_MIN:
            out.append({**b, "end": hhmm(s)})
        if be - e >= STEP_MIN:
            out.append({**b, "start": hhmm(e)})
    return out


def _put(schedule, plan):
    week = schedule.setdefault("week", {})
    day = weekday_of(plan["date"])
    blocks = [b for b in week.get(day, []) if b.get("plan_id") != plan["id"]]
    blocks = _cut_free_time(blocks, minutes_of(plan["start"]), minutes_of(plan["end"]), bool(plan.get("cut_coverable")))
    block = {k: v for k, v in plan.items() if k not in ("id",)}
    block["plan_id"] = plan["id"]
    blocks.append(block)
    week[day] = sorted(blocks, key=lambda b: b.get("start", ""))


def add(c, world, plan):
    """Keep the plan and put it in this week's schedule. Returns the plan (with its id)."""
    plan = dict(plan)
    plan.setdefault("id", f"dp_{uuid.uuid4().hex[:8]}")
    plan.setdefault("source", "plan")
    if _covered(c, world, plan.get("date")):
        plan.setdefault("cut_coverable", True)            # someone else at home tucks the kids in that night
        if _over_coverable(c, plan.get("date"), plan):
            plan["covers_kids"] = True                    # ... so that evening the other one has to be home
    prune(c, world)
    c.setdefault("dated_plans", []).append(plan)
    if plan["date"] in week_dates(world).values():
        _put(c.setdefault("schedule", {"week": {}}), plan)
    if plan["date"] == today_key(world) and c.get("schedule"):
        try:                                      # today: the schedule's next wake-up includes the new block
            from systems.scheduling import update_schedule_runtime
            update_schedule_runtime(c, world)
        except Exception as exc:                  # noqa: BLE001
            print(f"[dated_plans] {exc!r}")
    return plan


def remove(c, plan_id):
    c["dated_plans"] = [p for p in c.get("dated_plans") or [] if p.get("id") != plan_id]
    for day, blocks in ((c.get("schedule") or {}).get("week") or {}).items():
        (c["schedule"]["week"])[day] = [b for b in blocks if b.get("plan_id") != plan_id]


def prune(c, world):
    """Plans for days already gone are dropped."""
    t = today_key(world)
    if c.get("dated_plans"):
        c["dated_plans"] = [p for p in c["dated_plans"] if p.get("date", "") >= t]


def insert_into(c, world, schedule):
    """A freshly generated week schedule gets this week's dated plans back (systems/scheduling.py)."""
    prune(c, world)
    dates = set(week_dates(world).values())
    for plan in c.get("dated_plans") or []:
        if plan.get("date") in dates:
            _put(schedule, plan)
    return schedule


def plans_on(c, date_key, **match):
    return [p for p in c.get("dated_plans") or []
            if p.get("date") == date_key and all(p.get(k) == v for k, v in match.items())]
