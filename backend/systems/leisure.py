"""
systems/leisure.py -- lessons, groups and teams a character belongs to, and the week they make.

The user (2026-12-01): leisure activities "could be private lessons in language learning or learning to play an instrument,
or it could be group or team based such as being part of a soccer team or a theatrical group, or a band, how much time it
takes up in a week we can sort of generate at the beginning of the week like work ... parameters that control what days
these appointments would possibly take place, the length per session, and whether its a public spectacle, such as a
concert, a gig, a soccer match, since those things should mean that a character makes others aware and they should add it
to their planning should they want to be there to show their support, it should also state a distance that should be an
indicator of whether a kid for example will nag about getting a ride".

What they can sign up for is the roster's leisure entries (simulations/<sim>/offgrid_activities.json, kind "leisure").

  * Memberships -- c["leisure_activities"]: picked once per character (assign()): children more often than grown-ups,
    (ensure_membership() tops it up to at least one -- POST /admin/plan_week),
    an activity that matches their hobbies or traits far more likely. A lesson (format "private") is theirs alone; a group
    or team is shared -- world["leisure_groups"], one per activity and age bracket, filled up to its group_size.
  * The week -- plan_week(): at the start of each week (and for anyone not yet planned this week, within the hour), each
    membership's sessions go into the schedule as one-off plans (systems/dated_plans.py) on the activity's days, inside its
    hours, wherever they're free: a lesson at a time that suits them, a group's sessions at the group's time (decided once
    for the group) -- miss it if they're busy. Every session is the travel there, the session, and the travel back.
  * Public events -- a match, a gig, a performance (the entry's public_event, chance_per_week): the members play, and
    tell their household and friends; each of those who can make it, and wants to (a parent for their child far more than
    a friend), puts "watch them" in their own plans (invite()).
  * Rides -- a child whose activity is further than they can go alone (needs_ride) asks a parent for a ride before it
    (an "ask_for_ride" plan, then intention), and at the time a grown-up at home with a licence drives them (off the map
    for the drive there and back) -- or, with nobody to drive them, they miss it, and are upset about it.
  * Departure / return -- systems/offgrid.py: "leisure:<id>" and "watch:<id>" trips; story() writes what it was.
"""

import random
import uuid

from core import scheduler as _scheduler
from systems import dated_plans as DP
from systems import offgrid_roster as R

OWNER = "leisure"
CHILD_JOIN = (0.65, 0.30)          # chance of a first, then a second activity (ages 5-17)
ADULT_JOIN = (0.35, 0.10)          # 18-64
SENIOR_JOIN = (0.25, 0.05)         # 65+
DEPART_WINDOW_MIN = 20             # how long after the block starts they can still set off
ARRIVE_EARLY_MIN = 15              # performers are there before a public event starts
WATCH_CHANCE = {"parent": 0.85, "partner": 0.65, "household": 0.45, "friend": 0.25}


# ── who belongs to what ───────────────────────────────────────────────────────────────────────────────────────────────

def bracket(age):
    if age is None:
        return "adults"
    return "kids" if age < 13 else "teens" if age < 18 else "adults"


def _weight(c, tmpl):
    hobbies = set(c.get("hobbies") or [])
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    return 1.0 + 3.0 * len(hobbies & set(tmpl.get("hobbies") or [])) + 1.5 * len(traits & set(tmpl.get("traits") or []))


def eligible(c, tmpl):
    lo, hi = (tmpl.get("ages") or [0, 120])[:2]
    age = c.get("age")
    if age is None or not lo <= age <= hi:
        return False
    sport = tmpl.get("sport")
    return not (sport and (c.get("local_team") or {}).get(sport))     # already plays in the local league (sports.py)


def assign(c, world, rnd=random):
    """Pick this character's leisure activities, once. Returns the memberships."""
    if c.get("_leisure_assigned") or c.get("is_workplace_npc") or c.get("alive") is False:
        return c.get("leisure_activities") or []
    c["_leisure_assigned"] = True
    age = c.get("age")
    if age is None or age < 5:
        return []
    chances = CHILD_JOIN if age < 18 else SENIOR_JOIN if age >= 65 else ADULT_JOIN
    pool = {k: v for k, v in R.leisure_templates().items() if eligible(c, v)}
    for chance in chances:
        if not pool or rnd.random() >= chance:
            break
        ids = sorted(pool)
        tid = rnd.choices(ids, weights=[_weight(c, pool[i]) for i in ids])[0]
        join(c, world, tid, rnd=rnd)
        pool.pop(tid, None)
    return c.get("leisure_activities") or []


def ensure_membership(c, world, at_least=1, rnd=random):
    """At least `at_least` activities for this character (an admin asked for everyone to have one): the usual assign()
    first, then picks the same way -- matching hobbies and traits far more likely -- until they have enough or nothing
    suits them (under 5, or no activity for their age). Returns the memberships added."""
    if c.get("is_workplace_npc") or c.get("alive") is False or (c.get("age") or 0) < 5:
        return []
    have_before = list(c.get("leisure_activities") or [])
    assign(c, world, rnd)
    have = {m.get("template") for m in c.get("leisure_activities") or []}
    pool = {k: v for k, v in R.leisure_templates().items() if eligible(c, v) and k not in have}
    while len(c.get("leisure_activities") or []) < at_least and pool:
        ids = sorted(pool)
        tid = rnd.choices(ids, weights=[_weight(c, pool[i]) for i in ids])[0]
        join(c, world, tid, rnd=rnd)
        pool.pop(tid, None)
    return [m for m in c.get("leisure_activities") or [] if m not in have_before]


def join(c, world, template_id, rnd=random):
    tmpl = R.leisure_templates().get(template_id)
    if not tmpl:
        return None
    label = tmpl.get("label") or template_id
    if tmpl.get("variants"):
        label = f"{rnd.choice(tmpl['variants'])} lessons" if "lesson" in label.lower() else label
    m = {"id": f"lm_{uuid.uuid4().hex[:8]}", "template": template_id, "label": label,
         "format": tmpl.get("format", "private"), "since_tick": world.get("tick", 0),
         "sessions_attended": 0, "sessions_missed": 0}
    if m["format"] == "private":
        m["distance_km"] = R.pick_distance(tmpl.get("distance_km"), rnd)
    else:
        g = _group_for(c, world, template_id, tmpl, rnd)
        m["group_id"], m["group_name"], m["distance_km"] = g["id"], g["name"], g["distance_km"]
    c.setdefault("leisure_activities", []).append(m)
    return m


def _group_for(c, world, template_id, tmpl, rnd):
    groups = world.setdefault("leisure_groups", {})
    br = bracket(c.get("age"))
    cap = (tmpl.get("group_size") or [8, 16])[-1]
    for g in groups.values():
        if g["template"] == template_id and g["bracket"] == br and len(g["members"]) < cap:
            if c["id"] not in g["members"]:
                g["members"].append(c["id"])
            return g
    taken = {g["name"] for g in groups.values()}
    names = [n for n in tmpl.get("group_names") or [] if n not in taken] or [f"{tmpl.get('label', template_id)} {len(groups) + 1}"]
    name = rnd.choice(names)
    if br == "kids" and tmpl.get("format") == "team":
        name += " U13"
    g = {"id": f"lg_{uuid.uuid4().hex[:8]}", "template": template_id, "bracket": br, "name": name,
         "members": [c["id"]], "distance_km": R.pick_distance(tmpl.get("distance_km"), rnd), "week": {}}
    groups[g["id"]] = g
    return g


def membership(c, membership_id):
    return next((m for m in c.get("leisure_activities") or [] if m.get("id") == membership_id), None)


# ── rides ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def walk_limit_km(age):
    if age is None or age >= 18:
        return 99.0
    return 0.5 if age < 10 else 1.5 if age < 13 else 3.0


def needs_ride(c, km):
    return (c.get("age") or 99) < 18 and (km or 0) > walk_limit_km(c.get("age"))


def _household_adults(world, c):
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    chars = world.get("characters") or {}
    return [chars[m] for m in hh.get("members") or [] if m in chars and m != c["id"] and (chars[m].get("age") or 0) >= 18]


def _licensed(c):
    try:
        from systems.personal_items import has_valid_license
        return has_valid_license(c)
    except Exception:                                     # noqa: BLE001
        return True


def ride_asker_target(world, c):
    """Who a child asks for a ride: a grown-up of the household, one who can drive first."""
    adults = _household_adults(world, c)
    adults.sort(key=lambda a: (not _licensed(a), a["id"]))
    return adults[0] if adults else None


def find_driver(world, c):
    """A grown-up of the household who can drive them now: at home (where the child is), awake, not off the map."""
    for a in _household_adults(world, c):
        if a.get("off_grid") or a.get("travel_state") or a.get("alive") is False:
            continue
        if (a.get("activity") or {}).get("type") in ("sleep", "nap"):
            continue
        if not a.get("building_id") or a.get("building_id") != c.get("building_id"):
            continue
        if _licensed(a):
            return a
    return None


# ── the week ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _minutes_range(r, rnd):
    lo, hi = (list(r or [60, 60]) + [60])[:2]
    return rnd.choice(range(int(lo), int(hi) + 1, 15)) if hi > lo else int(lo)


def _future_days(world, days):
    dates = DP.week_dates(world)
    t = DP.today_key(world)
    return [(d, dates[d]) for d in days if d in dates and dates[d] >= t]


def _session_plan(c, world, m, tmpl, date, start, session_min, kind="session", event_id=None, label=None):
    travel = R.travel_minutes(m.get("distance_km"))
    early = ARRIVE_EARLY_MIN if kind == "event" else 0
    return {"date": date, "start": DP.hhmm(start - travel - early), "end": DP.hhmm(start + session_min + travel),
            "activity": "leisure_activity", "label": label or m["label"], "source": "leisure",
            "leisure": {"membership_id": m["id"], "template": m["template"], "session_minutes": session_min,
                        "travel_minutes": travel, "distance_km": m.get("distance_km"), "kind": kind,
                        "event_id": event_id, "group_id": m.get("group_id"), "group_name": m.get("group_name"),
                        "needs_ride": needs_ride(c, m.get("distance_km"))}}


def _fits(c, world, date, s, e):
    return DP.is_free(c, world, date, s, e)


def _plan_private(c, world, m, tmpl, rnd):
    n = rnd.randint(*((tmpl.get("sessions_per_week") or [1, 1])[:2]))
    days = _future_days(world, tmpl.get("days") or DP.WEEKDAYS)
    rnd.shuffle(days)
    lo, hi = [h * 60 for h in (tmpl.get("hours") or [16, 20])[:2]]
    travel = R.travel_minutes(m.get("distance_km"))
    made = []
    now = DP.now_minutes(world)
    for day, date in days:
        if len(made) >= n:
            break
        mins = _minutes_range(tmpl.get("session_minutes"), rnd)
        earliest = lo - travel
        if date == DP.today_key(world):
            earliest = max(earliest, now + 60)
        start = DP.free_slot(c, world, date, earliest, hi + travel, mins + 2 * travel)
        if start is None:
            continue
        made.append(DP.add(c, world, _session_plan(c, world, m, tmpl, date, start + travel, mins)))
    return made


def _group_week(world, g, tmpl, rnd):
    """The group's sessions (and public event) this week -- decided once, for every member."""
    wk = DP.week_key(world)
    if (g.get("week") or {}).get("key") == wk:
        return g["week"]
    n = rnd.randint(*((tmpl.get("sessions_per_week") or [1, 1])[:2]))
    lo, hi = (tmpl.get("hours") or [17, 21])[:2]
    days = _future_days(world, tmpl.get("days") or DP.WEEKDAYS)
    rnd.shuffle(days)
    sessions = []
    for day, date in sorted(days[:n], key=lambda d: d[1]):
        mins = _minutes_range(tmpl.get("session_minutes"), rnd)
        latest_start = max(lo * 60, hi * 60 - mins)
        start = rnd.choice(range(lo * 60, latest_start + 1, 15))
        sessions.append({"date": date, "start": start, "minutes": mins})
    event = None
    pe = tmpl.get("public_event")
    if pe and rnd.random() < float(pe.get("chance_per_week", 0)):
        edays = _future_days(world, pe.get("days") or ["saturday"])
        if edays:
            day, date = rnd.choice(edays)
            mins = _minutes_range(pe.get("minutes"), rnd)
            elo, ehi = (pe.get("hours") or [18, 22])[:2]
            start = rnd.choice(range(elo * 60, max(elo * 60, ehi * 60 - mins) + 1, 15))
            event = {"id": f"le_{uuid.uuid4().hex[:8]}", "group_id": g["id"], "template": g["template"],
                     "label": pe.get("label", "Event"), "title": f"{pe.get('label', 'Event')}: {g['name']}",
                     "date": date, "start": DP.hhmm(start), "end": DP.hhmm(start + mins), "minutes": mins,
                     "distance_km": g["distance_km"], "performers": [], "audience": [], "declined": []}
            world.setdefault("leisure_events", {})[event["id"]] = event
            _prune_events(world)
    g["week"] = {"key": wk, "sessions": sessions, "event_id": event["id"] if event else None}
    return g["week"]


def _prune_events(world):
    t = DP.today_key(world)
    ev = world.get("leisure_events") or {}
    for eid in [k for k, v in ev.items() if v.get("date", "") < t]:
        ev.pop(eid, None)


def _plan_group(c, world, m, tmpl, rnd):
    g = (world.get("leisure_groups") or {}).get(m.get("group_id"))
    if not g:
        return []
    week = _group_week(world, g, tmpl, rnd)
    made = []
    travel = R.travel_minutes(m.get("distance_km"))
    now_date, now = DP.today_key(world), DP.now_minutes(world)
    for s in week.get("sessions") or []:
        if s["date"] == now_date and s["start"] - travel <= now:
            continue
        if _fits(c, world, s["date"], s["start"] - travel, s["start"] + s["minutes"] + travel):
            made.append(DP.add(c, world, _session_plan(c, world, m, tmpl, s["date"], s["start"], s["minutes"])))
        else:
            m["sessions_missed"] = m.get("sessions_missed", 0) + 1
    ev = (world.get("leisure_events") or {}).get(week.get("event_id"))
    if ev and c["id"] not in ev["performers"]:
        start = DP.minutes_of(ev["start"])
        if _fits(c, world, ev["date"], start - travel - ARRIVE_EARLY_MIN, start + ev["minutes"] + travel):
            made.append(DP.add(c, world, _session_plan(c, world, m, tmpl, ev["date"], start, ev["minutes"], kind="event",
                                                       event_id=ev["id"], label=ev["title"])))
            ev["performers"].append(c["id"])
            invite(c, world, ev, rnd)
    return made


def _ask_for_ride_plan(c, world, plan):
    """A child who needs a ride asks for one beforehand: a quarter of an hour, some time in the three hours before."""
    target = ride_asker_target(world, c)
    if not target:
        return None
    leave = DP.minutes_of(plan["start"])
    slot = DP.free_slot(c, world, plan["date"], max(0, leave - 180), leave - 15, 15)
    if slot is None:
        return None
    return DP.add(c, world, {"date": plan["date"], "start": DP.hhmm(slot), "end": DP.hhmm(slot + 15),
                             "activity": "ask_for_ride", "label": f"Ask for a ride to {plan['label']}",
                             "source": "leisure", "target_id": target["id"], "for_plan": plan["id"],
                             "for_label": plan["label"], "leave_at": plan["start"]})


def plan_character(c, world, force=False, rnd=random):
    """This week's sessions for one character. Returns the plans made."""
    wk = DP.week_key(world)
    if c.get("_leisure_week") == wk and not force:
        return []
    assign(c, world, rnd)
    c["_leisure_week"] = wk
    if force:                                             # re-planned: this week's leisure plans go first
        for p in list(c.get("dated_plans") or []):
            if p.get("source") == "leisure" and p.get("activity") != "attend_event":
                DP.remove(c, p["id"])
    made = []
    templates = R.leisure_templates()
    for m in c.get("leisure_activities") or []:
        tmpl = templates.get(m.get("template"))
        if not tmpl:
            continue
        made += _plan_private(c, world, m, tmpl, rnd) if m.get("format") == "private" else _plan_group(c, world, m, tmpl, rnd)
    for p in list(made):
        if (p.get("leisure") or {}).get("needs_ride"):
            asked = _ask_for_ride_plan(c, world, p)
            if asked:
                made.append(asked)
    return made


def plan_week(world, force=False, rnd=random):
    """Everyone's leisure week (adults first, so a child's spectators are planned by the time the child's own match is)."""
    chars = [c for c in (world.get("characters") or {}).values()
             if not c.get("is_workplace_npc") and c.get("alive", True) and c.get("schedule")]
    chars.sort(key=lambda c: -(c.get("age") or 0))
    made = []
    for c in chars:
        try:
            made += plan_character(c, world, force=force, rnd=rnd)
        except Exception as exc:                          # noqa: BLE001
            print(f"[leisure] plan {c.get('id')}: {exc!r}")
    return made


def replan_week_now(world, at_least=1, ids=None, rnd=random):
    """What the week boundary does for planning (systems/calendar_handlers.py::on_week), now: everyone gets at least
    `at_least` leisure activity, a fresh week schedule, and this week's sessions planned (forced). Not the rest of
    on_week -- no bills, pensions, premiums or reset weekly counts, so nothing is paid or counted twice.
    Returns {char_id: {"name", "added", "activities", "sessions"}}."""
    import sim_loop as S
    chars = world.get("characters") or {}
    out = {}
    for cid, c in chars.items():
        if (ids and cid not in ids) or not isinstance(c, dict) or c.get("is_workplace_npc") or c.get("alive") is False:
            continue
        added = ensure_membership(c, world, at_least=at_least, rnd=rnd) if at_least else []
        try:
            c["schedule"] = S.generate_week_schedule(c, world)
            S.adjust_for_household(c, world)
            S.distribute_lt_needs(c, world=world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[leisure] schedule {cid}: {exc!r}")
        out[cid] = {"name": c.get("name"), "added": [m["label"] for m in added],
                    "activities": [m["label"] + (f" ({m['group_name']})" if m.get("group_name") else "")
                                   for m in c.get("leisure_activities") or []]}
    plan_week(world, force=True, rnd=rnd)
    week = set(DP.week_dates(world).values())
    for cid, row in out.items():                          # what leisure put in their plans this week
        row["sessions"] = sorted(f"{p.get('date')} {p.get('start')}-{p.get('end')}: {p.get('label') or p.get('activity')}"
                                 for p in chars[cid].get("dated_plans") or []
                                 if p.get("source") == "leisure" and p.get("date") in week)
    return out


def ensure_week(world, entry=None):
    """Anyone not planned yet this week (a load mid-week, a new character): now."""
    plan_week(world)


# ── telling people ────────────────────────────────────────────────────────────────────────────────────────────────────

def _relation(world, performer, other):
    if performer.get("household_id") and performer.get("household_id") == other.get("household_id"):
        if (other.get("age") or 0) >= 18 and (performer.get("age") or 99) < 18:
            return "parent"
        rel = (other.get("relationships") or {}).get(performer["id"]) or {}
        if rel.get("romance", 0) > 50 or other.get("partner_id") == performer["id"] or other.get("spouse_id") == performer["id"]:
            return "partner"
        return "household"
    rel = (other.get("relationships") or {}).get(performer["id"]) or {}
    if rel.get("romance", 0) > 50:
        return "partner"
    return "friend"


def _contacts(world, c):
    chars = world.get("characters") or {}
    out = set()
    if c.get("household_id"):
        out |= {i for i, o in chars.items() if i != c["id"] and o.get("household_id") == c["household_id"]}
    out |= {i for i, rel in (c.get("relationships") or {}).items() if (rel or {}).get("friendship", 0) > 50}
    return [chars[i] for i in sorted(out) if i in chars]


def _when(ev):
    return f"{DP.weekday_of(ev['date']).capitalize()} {ev['start']}"


def invite(performer, world, ev, rnd=random):
    """The performer tells their household and friends; who can make it, and wants to, plans to go and watch."""
    from brain.memory import store_memory
    tick = world.get("tick", 0)
    told = []
    contacts = _contacts(world, performer)
    contacts.sort(key=lambda o: -(o.get("age") or 0))     # grown-ups decide first: a child goes with one of them
    for o in contacts:
        if o["id"] in ev["performers"] or o["id"] in ev["audience"] or o["id"] in ev["declined"]:
            continue
        if o.get("is_workplace_npc") or o.get("alive") is False:
            continue
        told.append((o.get("name") or o["id"]).split(" ")[0])
        rel = _relation(world, performer, o)
        chance = WATCH_CHANCE[rel] + (0.15 if "supportive" in (o.get("traits") or []) else 0.0)
        travel = R.travel_minutes(ev.get("distance_km"))
        start, end = DP.minutes_of(ev["start"]), DP.minutes_of(ev["end"])
        minor = (o.get("age") or 99) < 18
        with_adult = any(a in ev["audience"] for a in [x["id"] for x in _household_adults(world, o)]) if minor else True
        free = _fits(o, world, ev["date"], start - travel, end + travel)
        pname = (performer.get("name") or performer["id"]).split(" ")[0]
        if free and with_adult and rnd.random() < chance:
            ev["audience"].append(o["id"])
            DP.add(o, world, {"date": ev["date"], "start": DP.hhmm(start - travel), "end": DP.hhmm(end + travel),
                              "activity": "attend_event", "label": f"Watch {pname}: {ev['title']}", "source": "leisure",
                              "leisure": {"event_id": ev["id"], "template": ev["template"], "kind": "watch",
                                          "travel_minutes": travel, "distance_km": ev.get("distance_km"),
                                          "performer_id": performer["id"]}})
            store_memory(o, f"{pname} told you about the {ev['label'].lower()} ({ev['title']}) on {_when(ev)} -- "
                            f"you're going to watch.", importance=0.4, tags=["plan", "leisure_event"], tick=tick,
                         source="internal")
        else:
            ev["declined"].append(o["id"])
            why = "you can't make it" if not free else "you're not going"
            store_memory(o, f"{pname} told you about the {ev['label'].lower()} ({ev['title']}) on {_when(ev)}; {why}.",
                         importance=0.25, tags=["leisure_event"], tick=tick, source="internal")
    if told:
        store_memory(performer, f"You told {', '.join(told[:6])} about the {ev['label'].lower()} on {_when(ev)}.",
                     importance=0.3, tags=["leisure_event"], tick=tick, source="internal")
    return told


# ── going, and coming back ────────────────────────────────────────────────────────────────────────────────────────────

def due_block(c, world):
    """The leisure / watch block they should be setting off for now, if any."""
    now = DP.now_minutes(world)
    for b in DP.todays_blocks(c, world):
        if b.get("activity") not in ("leisure_activity", "attend_event"):
            continue
        s, e = DP.minutes_of(b.get("start")), DP.minutes_of(b.get("end"))
        if s is None or e is None or c.get("_left_for_plan") == b.get("plan_id"):
            continue
        if s <= now < min(e - 10, s + DEPART_WINDOW_MIN):
            return b
    return None


def _miss(c, world, block, why):
    from brain.memory import store_memory
    m = membership(c, (block.get("leisure") or {}).get("membership_id"))
    if m:
        m["sessions_missed"] = m.get("sessions_missed", 0) + 1
    store_memory(c, f"You missed {block.get('label')}: {why}.", importance=0.45, tags=["leisure", "missed"],
                 tick=world.get("tick", 0), source="internal")
    try:
        from brain.emotion import apply_emotion_inertia
        apply_emotion_inertia(c, "annoyed", why=f"missed {block.get('label')}", world=world)
    except Exception:                                     # noqa: BLE001
        pass


def depart(c, world, block):
    """Set off for a leisure session / to watch one. True if they left."""
    from systems.offgrid import send_offgrid
    c["_left_for_plan"] = block.get("plan_id")
    info = block.get("leisure") or {}
    now = DP.now_minutes(world)
    minutes = max(15, (DP.minutes_of(block.get("end")) or now) - now)
    driver = None
    if block.get("activity") == "leisure_activity" and needs_ride(c, info.get("distance_km")):
        driver = find_driver(world, c)
        if not driver:
            _miss(c, world, block, f"it's {info.get('distance_km')} km away and nobody could drive you")
            return False
    reason = ("leisure:" if block.get("activity") == "leisure_activity" else "watch:") + str(info.get("template"))
    c["_leisure_trip"] = {**info, "plan_id": block.get("plan_id"), "label": block.get("label"),
                          "driver_id": driver["id"] if driver else None}
    if not send_offgrid(c, world, reason, minutes):
        c.pop("_leisure_trip", None)
        return False
    if driver:
        travel = info.get("travel_minutes") or R.travel_minutes(info.get("distance_km"))
        driver["_ride_for"] = {"child_id": c["id"], "label": block.get("label"), "distance_km": info.get("distance_km")}
        send_offgrid(driver, world, "giving_ride", 2 * travel)
    return True


def story(c, world, reason):
    """The return story for a leisure: / watch: / giving_ride trip (systems/offgrid.py::process_return)."""
    trip = c.pop("_leisure_trip", None) or {}
    first = (c.get("name") or c.get("id", "")).split(" ")[0]
    name = c.get("name") or first
    km, travel = trip.get("distance_km"), trip.get("travel_minutes")
    away = f" ({km} km away, about {travel} min each way)" if km else ""
    chars = world.get("characters") or {}
    if reason == "giving_ride":
        ride = c.pop("_ride_for", None) or {}
        kid = chars.get(ride.get("child_id")) or {}
        text = f"{name} drove {(kid.get('name') or 'the kids').split(' ')[0]} to {ride.get('label') or 'their activity'} and back."
        tags = ["ride"]
    elif reason.startswith("watch:"):
        ev = (world.get("leisure_events") or {}).get(trip.get("event_id")) or {}
        names = [(chars[p].get("name") or p).split(" ")[0] for p in ev.get("performers") or [] if p in chars]
        text = (f"{name} went to watch {', '.join(names) or 'them'} at the {ev.get('label', 'event').lower()} "
                f"({ev.get('title', trip.get('label', ''))}){away}.")
        tags = ["leisure", "watching"]
    else:
        m = membership(c, trip.get("membership_id")) or {}
        m["sessions_attended"] = m.get("sessions_attended", 0) + 1
        group = f" with {trip['group_name']}" if trip.get("group_name") else ""
        if trip.get("kind") == "event":
            ev = (world.get("leisure_events") or {}).get(trip.get("event_id")) or {}
            crowd = [(chars[p].get("name") or p).split(" ")[0] for p in ev.get("audience") or [] if p in chars]
            text = (f"{name} took part in the {ev.get('label', 'event').lower()}{group}{away}."
                    + (f" {', '.join(crowd)} came to watch." if crowd else ""))
        else:
            text = f"{name} went to {m.get('label') or trip.get('label', 'their activity').lower()}{group}{away}."
        if trip.get("driver_id") and trip["driver_id"] in chars:
            text += f" {(chars[trip['driver_id']].get('name') or '').split(' ')[0]} drove them."
        tags = ["leisure", trip.get("template") or "activity"]
    return {"id": f"story_{uuid.uuid4().hex[:6]}", "summary": text, "emotion": "content",
            "impact": {"stress": -3, "temp": 0}, "tags": tags}, trip


def summary_events(reason, trip, session_label=None):
    """(title, share, note) segments for the summary: the session (or the event), without the travel."""
    if reason == "giving_ride":
        return [("Driving there", 0.5, "Dropped them off."), ("Driving back", 0.5, "Drove home.")]
    if reason.startswith("watch:") or trip.get("kind") == "event":
        label = (session_label or "event").split(":")[0]
        if reason.startswith("watch:"):
            return [("Finding a seat", 0.1, "Got there and found somewhere to watch."),
                    (f"Watching the {label.lower()}", 0.9, "Watched and cheered them on.")]
        return [("Getting ready", 0.15, "Warmed up and got ready."), (f"The {label.lower()}", 0.85, "Gave it everything.")]
    return R.key_events(reason)


_scheduler.register_recurring(OWNER, ensure_week, 3600, offset=600)
