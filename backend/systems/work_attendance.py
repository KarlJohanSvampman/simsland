"""
systems/work_attendance.py -- showing up for work and school: sick days, the boss's ultimatum, performance reviews.

Work and school come first (their expectations are "schedule" intentions, which escalate to the top). The exceptions:
the character is unwell, or someone at home they have to look after is. "Unwell" counts physical illness and injury,
mental illness (each condition has a severity that escalates or eases, below) and addiction (withdrawal, a hangover).

CALLING IN SICK
  About 12 hours before each shift (or school day) the decision is made once: the chance to stay home rises with how
  unwell they are, or how unwell a child/partner at home is. Staying home is called in: the shift is excused (the
  go_to_work expectation is waived, they don't set off), the boss is told, it is remembered. A child too sick for school
  stays home and the parents know.

THE LEDGER (c["attendance"], one per employment, reset after each performance review)
  missed minutes (whole shifts missed, sick or not, and late starts) against overtime minutes (shifts that ran over);
  sick days, days at home caring for someone, no-shows, late starts; the run of shifts missed in a row; a warning.
  The balance (overtime - missed) weighs on discipline, promotion and layoffs (systems/jobs.py::maybe_fire).

THE ULTIMATUM
  Two no-shows in a row (or three missed shifts in a row of any kind): the boss phones -- one more and you're out. The
  character's AI decides whether to pick up; if they don't, the boss leaves a voicemail (systems/voicemail.py). Another
  no-show while warned: fired.

PERFORMANCE REVIEWS
  Every six months, an appointment in the calendar on a random weekday within office hours (09:00-17:00) with the boss --
  at work if it falls in their shift, otherwise a trip in (off-grid). The ledger decides it: a promotion or a raise, met
  expectations, an attendance warning, or -- already warned and still behind -- dismissal. Then the ledger starts over.
"""

import random
from datetime import timedelta

from core import scheduler as _scheduler

OWNER = "work_attendance"
SWEEP_S = 600                      # every 10 sim-minutes
DECIDE_AHEAD_MIN = 12 * 60         # the call-in decision, this long before the shift starts
REVIEW_EVERY_DAYS = 182
REVIEW_MIN = 60
OFFICE_START, OFFICE_END = 9 * 60, 17 * 60
WARNING_DAYS = 60                  # a warning stands this long
ULTIMATUM_NO_SHOWS = 2             # no-shows in a row before the boss calls
ULTIMATUM_ANY = 3                  # ... or missed shifts of any kind in a row
SICK_DAYS_ALLOWED = 5              # per review period, before they count against you
HANGOVER_UNWELL = 0.45
DEPRESSANTS = {"alcohol", "cocaine", "amphetamines", "ketamine", "cannabis"}
STIMULANTS = {"cocaine", "amphetamines"}


# ── unwell ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _defs(world):
    return world.get("definitions") or {}


def _hours_since_use(c, key, world):
    last = ((c.get("addictions") or {}).get(key) or {}).get("last_used_sim_time")
    if last is None:
        return None
    return (world.get("sim_time", 0.0) - last) / 3600.0


def _craving(c, key, world):
    try:
        from systems.addictions import craving
        return craving(c, key, world)
    except Exception:                                    # noqa: BLE001
        return 0.0


def mental_severity(c, cond, world=None):
    """0-1. Starts from the condition's own severity (1-10 in mental_health_templates), moves day by day (daily())."""
    sev = (c.get("mental_severity") or {}).get(cond)
    if sev is None:
        tmpl = (_defs(world or {}).get("mental_health_templates") or {}).get(cond) or {}
        sev = 0.06 * float(tmpl.get("severity", 5) or 5)
    return max(0.0, min(1.0, float(sev)))


def unwell(c, world):
    """(0-1, why): how unwell they are right now -- body, mind, addiction, exhaustion; the worst of them counts."""
    out = [(0.0, "")]
    try:
        from systems.health import compute_severity
        score, tier = compute_severity(c)
        if score >= 10:
            out.append((min(1.0, score / 60.0), f"you're ill ({tier})"))
    except Exception:                                    # noqa: BLE001
        pass
    symptoms = ((c.get("health_state") or {}).get("active_symptoms") or {})
    if symptoms:
        names = ", ".join(str(k).replace("_", " ") for k in list(symptoms)[:2])
        out.append((min(0.9, 0.3 + 0.2 * len(symptoms)), f"you're sick ({names})"))
    hang = ((c.get("condition_state") or {}).get("hangover") or {}).get("hangover_expires_sim_time")
    if hang and hang > world.get("sim_time", 0.0):
        out.append((HANGOVER_UNWELL, "you're badly hungover"))
    for cond in c.get("mental_health") or []:
        sev = mental_severity(c, cond, world)
        if sev >= 0.35:
            out.append((min(1.0, sev * 0.9), f"your {str(cond).replace('_', ' ')} is bad right now"))
    for key in c.get("addictions") or {}:
        if key not in DEPRESSANTS:
            continue
        crave, since = _craving(c, key, world), _hours_since_use(c, key, world)
        if crave >= 0.6 and since is not None and since >= 12:
            out.append((min(0.9, crave * 0.75), f"withdrawal ({key.replace('_', ' ')})"))
    fatigue = ((c.get("body") or {}).get("fatigue") or 0)
    if fatigue >= 85:
        out.append((0.3, "you're exhausted"))
    return max(out, key=lambda t: t[0])


def caring(c, world):
    """(0-1, who, why): someone at home who needs looking after -- a child most of all, a partner too -- and nobody else
    there to do it."""
    chars = world.get("characters") or {}
    household = (world.get("households") or {}).get(c.get("household_id")) or {}
    members = [chars[m] for m in household.get("members", []) if m in chars and m != c.get("id")]
    best = (0.0, None, "")
    for o in members:
        u, why = unwell(o, world)
        if u < 0.45:
            continue
        weight = 1.0 if (o.get("age") or 99) < 14 else 0.6
        if weight * u > best[0]:
            detail = why.replace("you're ", "").replace("your ", "their ")
            best = (weight * u, o, f"{o.get('first_name') or o.get('name')} is home unwell ({detail}) and needs looking after")
    if best[1] is None:
        return best
    others = [o for o in members if (o.get("age") or 0) >= 18 and o is not best[1] and not o.get("employed")]
    return (best[0] * (0.4 if others else 1.0), best[1], best[2])


# ── the ledger ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _job_key(c):
    return f"{c.get('job_id') or c.get('profession')}@{c.get('current_job_start_tick')}"


def ledger(c, world):
    a = c.get("attendance")
    if not a or a.get("job_key") != _job_key(c):              # a new job: a new ledger
        a = c["attendance"] = {"job_key": _job_key(c), "since_tick": world.get("tick", 0), "missed_min": 0,
                               "overtime_min": 0, "sick_days": 0, "caring_days": 0, "no_shows": 0, "late_starts": 0,
                               "run": 0, "no_show_run": 0, "warning": None, "log": []}
    return a


def balance_hours(c, world):
    a = ledger(c, world)
    return (a["overtime_min"] - a["missed_min"]) / 60.0


def _log(c, world, kind, minutes=0, why=""):
    a = ledger(c, world)
    from systems import dated_plans as DP
    a["log"].append({"date": DP.today_key(world), "kind": kind, "minutes": int(minutes), "why": str(why)[:100]})
    del a["log"][:-40]
    return a


def warned(c, world):
    w = ledger(c, world).get("warning")
    return bool(w) and world.get("tick", 0) - w.get("tick", 0) < WARNING_DAYS * 86400


def _shift_minutes(block):
    from systems.dated_plans import minutes_of
    s, e = minutes_of(block.get("start")), minutes_of(block.get("end"))
    return max(0, (e or 0) - (s or 0))


# ── shifts and the call-in ──────────────────────────────────────────────────────────────────────────────────────────

def _kind(c):
    if c.get("employed") and (c.get("age") or 0) >= 16:
        return "work"
    if (c.get("age") or 99) < 18 and c.get("current_school"):
        return "school"
    return None


def next_shift(c, world):
    """The next work (or school) block starting within the coming day: {"date", "start", "end", "kind", "in_min"}."""
    from systems import dated_plans as DP
    kind = _kind(c)
    if not kind:
        return None
    now = DP.now_minutes(world)
    today = DP.today(world)
    for offset in (0, 1):
        d = (today + timedelta(days=offset)).isoformat()
        for b in DP.blocks_on(c, d):
            if b.get("activity") != kind:
                continue
            start = DP.minutes_of(b.get("start"))
            if start is None:
                continue
            in_min = offset * 1440 + start - now
            if in_min > 0:
                return {"date": d, "start": b["start"], "end": b.get("end"), "kind": kind, "in_min": in_min,
                        "minutes": _shift_minutes(b)}
    return None


def called_in(c, world, kind=None, date=None):
    from systems import dated_plans as DP
    rec = (c.get("sick_days") or {}).get(date or DP.today_key(world))
    return bool(rec) and (kind is None or rec.get("kind") == kind)


def stay_home_chance(c, world, kind):
    u, why = unwell(c, world)
    care, _who, care_why = caring(c, world) if kind == "work" else (0.0, None, "")
    p = max(0.0, (u - 0.2) * 1.25) + max(0.0, (care - 0.3) * 1.3)
    if kind == "work" and warned(c, world):
        p *= 0.5                                              # on a final warning you drag yourself in
    reason = why if (u - 0.2) * 1.25 >= (care - 0.3) * 1.3 else care_why
    return min(0.95, p), reason, ("caring" if reason == care_why and care_why else "sick")


def decide(c, world, shift, rng=random):
    """The once-per-shift decision, ~12 h ahead. Returns the call-in record or None (they'll go)."""
    done = c.setdefault("_attend_decided", {})
    key = f"{shift['kind']}:{shift['date']}"
    if done.get(shift["kind"]) == key:
        return None
    done[shift["kind"]] = key
    p, reason, why_kind = stay_home_chance(c, world, shift["kind"])
    if p <= 0 or rng.random() >= p:
        return None
    return call_in(c, world, shift, reason, why_kind)


def call_in(c, world, shift, reason, why_kind="sick"):
    """They'll stay home for that shift / school day: excused, the boss (or the parents) told, remembered."""
    from systems import dated_plans as DP
    rec = {"kind": shift["kind"], "why": reason, "as": why_kind, "start": shift.get("start"), "tick": world.get("tick", 0)}
    c.setdefault("sick_days", {})[shift["date"]] = rec
    for d in [d for d in c["sick_days"] if d < (DP.today(world) - timedelta(days=30)).isoformat()]:
        del c["sick_days"][d]
    when = "today" if shift["date"] == DP.today_key(world) else "tomorrow"
    tell = c.setdefault("cognition", {}).setdefault("staged_knowledge", [])
    if shift["kind"] == "work":
        a = _log(c, world, why_kind, shift.get("minutes", 0), reason)
        a["missed_min"] += shift.get("minutes", 0)
        a["sick_days" if why_kind == "sick" else "caring_days"] += 1
        a["run"] += 1
        boss = boss_of(c, world)
        bname = (boss or {}).get("name", "your boss")
        tell.append(f"You called in to {bname}: you won't be at work {when} ({reason}).")
        _remember(c, world, f"I called in to work for {when}: {reason}.", ["work", "sick_day"])
        if a["run"] >= ULTIMATUM_ANY and not warned(c, world):
            _ultimatum(c, world, f"that's {a['run']} shifts in a row you've missed")
    else:
        tell.append(f"You're staying home from school {when} -- {reason}.")
        chars = world.get("characters") or {}
        household = (world.get("households") or {}).get(c.get("household_id")) or {}
        for pid in household.get("members", []):
            p = chars.get(pid)
            if p and p is not c and (p.get("age") or 0) >= 18:
                p.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                    f"{c.get('first_name') or c.get('name')} is too unwell for school {when} ({_third(reason)}) "
                    f"and is staying home.")
    if shift["date"] == DP.today_key(world):
        waive(c, world, shift["kind"])
        if shift["kind"] == "school":
            _waive_school_run(c, world)
    return rec


def _waive_school_run(kid, world):
    """A child home sick today: a parent with no other child to take in has no school run to miss."""
    from systems.expectations import _has_school_run_today
    chars = world.get("characters") or {}
    for pid in ((world.get("households") or {}).get(kid.get("household_id")) or {}).get("members", []):
        p = chars.get(pid)
        nd = ((p or {}).get("expectations") or {}).get("get_kids_to_school")
        if nd and not nd.get("satisfied_this_period") and not _has_school_run_today(p, world):
            nd.update(satisfied_this_period=True, status="satisfied", not_applicable=True)


def _third(reason):
    return str(reason).replace("you're ", "").replace("your ", "their ").replace("you ", "they ")


def waive(c, world, kind):
    """Called in for today: nothing to miss today."""
    nd = (c.get("expectations") or {}).get("go_to_work" if kind == "work" else "go_to_school")
    if nd:
        nd["satisfied_this_period"] = True
        nd["status"] = "satisfied"
        nd["not_applicable"] = True
    try:
        from brain.intentions import remove_intention
        remove_intention(c, "expectation:go_to_work" if kind == "work" else "expectation:go_to_school")
    except Exception:                                    # noqa: BLE001
        pass


def note_departure(c, world, block_start_min):
    """They set off for work: a late start is missed time; the run of missed shifts is over."""
    from systems import dated_plans as DP
    a = ledger(c, world)
    late = DP.now_minutes(world) - int(block_start_min)
    if late > 5:
        a["missed_min"] += late
        a["late_starts"] += 1
        _log(c, world, "late", late)
    a["run"] = 0
    a["no_show_run"] = 0


def note_shift_done(c, world):
    """Back from a shift: if it ran over, that's overtime."""
    over = ((c.get("_trip_late") or {}).get("over") or {}).get("minutes") or 0
    if over:
        ledger(c, world)["overtime_min"] += int(over)
        _log(c, world, "overtime", over)


def note_no_show(c, world, why, minutes=0):
    """systems/offgrid.py::notice_missed_shift: they missed the shift without calling in."""
    a = _log(c, world, "no_show", minutes, why)
    a["missed_min"] += int(minutes)
    a["no_shows"] += 1
    a["run"] += 1
    a["no_show_run"] += 1
    if warned(c, world):
        return dismiss(c, world, "kept missing shifts after a final warning")
    if a["no_show_run"] >= ULTIMATUM_NO_SHOWS or a["run"] >= ULTIMATUM_ANY:
        _ultimatum(c, world, f"you didn't show up {a['no_show_run']} days running" if a["no_show_run"] >= 2
                   else f"that's {a['run']} shifts in a row you've missed")
    return None


# ── the boss ────────────────────────────────────────────────────────────────────────────────────────────────────────

def boss_of(c, world):
    chars = world.get("characters") or {}
    company = (world.get("companies") or {}).get(c.get("company_id")) or {}
    for bid in (company.get("boss_id"), c.get("_boss_id")):
        if bid and bid in chars:
            return chars[bid]
    try:
        from systems.workplace_npc import generate_workplace_npc, _link_workplace_contact
        tmpl = (_defs(world).get("job_templates") or {}).get(c.get("job_template_id"))
        boss = generate_workplace_npc("boss", c.get("company_id") or f"employer_{c['id']}", tmpl, world)
        _link_workplace_contact(c, boss["id"])
        c["_boss_id"] = boss["id"]
        return boss
    except Exception:                                    # noqa: BLE001
        return None


def boss_calls(c, world, message, topic="work"):
    """The boss phones. Their AI decides whether to pick up (systems/conversation_interest.py); unreachable or not
    picking up, the boss leaves a voicemail. Returns "answered" | "voicemail"."""
    boss = boss_of(c, world)
    if not boss:
        return None
    from cpl import participants as _parts
    picked = False
    excuse = None
    if _parts.channel_open(world, c, "call") and not c.get("off_grid"):
        try:
            from systems.conversation_interest import check_conversation_interest
            picked, _eng, excuse = check_conversation_interest(c, world, topic, boss["id"])
        except Exception:                                # noqa: BLE001
            picked = True
    if picked:
        tell = f"{boss.get('name')}, your boss, phoned you: \"{message}\""
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(tell)
        _remember(c, world, tell, ["work", "boss", "phone"], people=[boss["id"]], importance=0.7)
        try:
            from systems import talk_scripts
            talk_scripts.alert(world, c, "call", boss["id"], message)
        except Exception:                                # noqa: BLE001
            pass
        return "answered"
    from systems import voicemail
    voicemail.leave(world, boss, c, business=message, topic=topic, excuse=excuse, callback=False)
    return "voicemail"


def _ultimatum(c, world, why):
    a = ledger(c, world)
    a["warning"] = {"tick": world.get("tick", 0), "why": why, "level": "final"}
    _log(c, world, "warning", 0, why)
    boss_calls(c, world, f"I need to talk to you about your attendance -- {why}. "
                         f"This is your final warning: miss one more shift without a good reason and you're out.")
    from brain.intentions import add_intention
    add_intention(c, {"type": "keep_job", "category": "schedule", "priority": 80, "source": OWNER,
                      "reason": f"Your boss gave you a final warning ({why}). Don't miss another shift."})


def dismiss(c, world, why):
    """Fired for cause: the job ends (systems/jobs.py's bookkeeping)."""
    if not c.get("employed"):
        return None
    boss = boss_of(c, world)
    boss_calls(c, world, f"I'm sorry, but we're letting you go -- {why}. Don't come in tomorrow.")
    from systems import jobs
    jobs._record_job_end(c, world, reason="fired")
    ckey = c.get("company_id")
    slot = ((world.get("company_slots") or {}).get(ckey) or {}).get(c.get("job_template_id"))
    if slot:
        slot["filled"] = max(0, slot["filled"] - 1)
    c["employed"], c["job_searching"], c["job_id"] = False, True, None
    jobs.clear_job(c, world)
    _remember(c, world, f"I was fired: {why}.", ["job", "fired", "stress"], importance=0.9,
              people=[boss["id"]] if boss else None)
    c["stress"] = min(100.0, (c.get("stress") or 0) + 30)
    _drop_reviews(c)
    try:
        from core.event_bus import emit
        emit("character_fired", {"character_id": c["id"], "reason": why})
    except Exception:                                    # noqa: BLE001
        pass
    return "fired"


def layoff_factor(c, world):
    """How much more (or less) likely a layoff is for this character: behind on hours and warned, more; ahead, less."""
    if not c.get("employed"):
        return 1.0
    f = 1.0 - balance_hours(c, world) / 40.0
    if warned(c, world):
        f *= 2.0
    return max(0.3, min(4.0, f))


# ── performance reviews ─────────────────────────────────────────────────────────────────────────────────────────────

def _review_booked(c):
    return any(b.get("activity") == "performance_review" for b in c.get("dated_plans") or [])


def _drop_reviews(c, upto=None):
    from systems import dated_plans as DP
    for b in list(c.get("dated_plans") or []):
        if b.get("activity") == "performance_review" and (upto is None or b.get("date", "") <= upto):
            DP.remove(c, b["id"])


def book_review(c, world, days_ahead=None, rng=random):
    """A review on a random weekday in office hours, about days_ahead from today (default: six months after the last
    one; a first one somewhere in the next six months, so a household's reviews don't all land at once)."""
    from systems import dated_plans as DP
    if days_ahead is None:
        last = c.get("_last_review_date")
        days_ahead = REVIEW_EVERY_DAYS if last else rng.randint(14, REVIEW_EVERY_DAYS)
    day = DP.today(world) + timedelta(days=int(days_ahead))
    day += timedelta(days=rng.randint(0, 6))
    while day.weekday() >= 5:
        day += timedelta(days=1)
    start = rng.randrange(OFFICE_START, OFFICE_END - REVIEW_MIN + 1, DP.STEP_MIN)
    boss = boss_of(c, world)
    plan = DP.add(c, world, {"date": day.isoformat(), "start": DP.hhmm(start), "end": DP.hhmm(start + REVIEW_MIN),
                             "activity": "performance_review", "source": "work",
                             "label": f"Performance review with {(boss or {}).get('name', 'your boss')}"})
    return plan


def on_review(c, world, block):
    """systems/scheduling.py: the review block has started."""
    if not c.get("employed"):
        return None
    if c.get("off_grid") and c.get("off_grid_reason") != "work":
        a = _log(c, world, "missed_review", 0, f"away ({c.get('off_grid_reason')})")
        a["missed_min"] += REVIEW_MIN
        from systems.dated_plans import today_key
        _drop_reviews(c, upto=today_key(world))
        book_review(c, world, days_ahead=7)
        return None
    if not c.get("off_grid"):
        try:
            from systems.offgrid import send_offgrid
            send_offgrid(c, world, "performance_review", REVIEW_MIN)
        except Exception:                                # noqa: BLE001
            pass
    return review(c, world)


def review(c, world, rng=random):
    """The review itself: the ledger decides it; then it starts over and the next one is booked."""
    a = ledger(c, world)
    bal = balance_hours(c, world)
    score = 65 + rng.uniform(-8, 8)
    score += max(-30.0, min(25.0, bal * 1.5))                 # +/- 1.5 points an hour, ahead or behind
    score -= 10 * a["no_shows"]
    score -= 3 * max(0, a["sick_days"] - SICK_DAYS_ALLOWED)
    score -= 2 * a["late_starts"]
    if warned(c, world):
        score -= 10
    boss = boss_of(c, world)
    bname = (boss or {}).get("name", "your boss")
    summary = (f"{a['no_shows']} no-shows, {a['sick_days']} sick days, {a['caring_days']} days caring for family, "
               f"{a['late_starts']} late starts, {a['overtime_min'] // 60} h overtime against {a['missed_min'] // 60} h missed")
    if score >= 80:
        outcome = _promote_or_raise(c, world, rng)
    elif score >= 50:
        outcome = "met expectations"
    elif score >= 35 or not warned(c, world):
        outcome = "an attendance warning"
    else:
        outcome = "dismissed"
    from systems.dated_plans import today_key
    entry = {"date": today_key(world), "score": round(score),
             "outcome": outcome, "summary": summary, "balance_h": round(bal, 1)}
    c.setdefault("performance_reviews", []).append(entry)
    del c["performance_reviews"][:-10]
    line = f"Your performance review with {bname}: {outcome}. ({summary}.)"
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
    _remember(c, world, line, ["work", "review"], importance=0.7, people=[boss["id"]] if boss else None)
    c["_last_review_date"] = entry["date"]
    if outcome == "dismissed":
        dismiss(c, world, "your review: attendance still not good enough after a warning")
        return entry
    warning = {"tick": world.get("tick", 0), "why": "the performance review", "level": "final"} \
        if outcome == "an attendance warning" else None
    c.pop("attendance", None)                                 # the ledger starts over
    if warning:
        ledger(c, world)["warning"] = warning
    _drop_reviews(c, upto=entry["date"])
    book_review(c, world)
    return entry


def _promote_or_raise(c, world, rng):
    prog = c.get("career_progress") or {}
    company = (world.get("companies") or {}).get(prog.get("company_id")) or {}
    level = ((company.get("career_ladder") or {}).get(prog.get("title")) or {}).get(prog.get("ambition"))
    if level and prog.get("hours_worked", 0) >= 0.6 * level.get("hours_required", 1e9):
        from systems.career_ladder import _apply_promotion
        _apply_promotion(c, world, prog["title"], level)
        return f"promoted to {prog['title']}"
    pct = rng.uniform(3, 6)
    c["hourly_wage"] = round((c.get("hourly_wage") or 0) * (1 + pct / 100), 2)
    if isinstance(c.get("job"), dict) and c["job"].get("hourly_wage"):
        c["job"]["hourly_wage"] = c["hourly_wage"]
    contract = c.get("employment_contract")
    if contract:
        contract["hourly_wage"] = c["hourly_wage"]
        contract["salary"] = round(c["hourly_wage"] * contract.get("hours_per_week", 40) * 52, 2)
    return f"a {pct:.0f}% raise"


# ── mental illness and addiction escalating ─────────────────────────────────────────────────────────────────────────

def escalate(c, world, rng=random):
    """Once a day: each mental condition gets worse with stress and heavy drinking/drug use, better with treatment;
    heavy use can bring on depression (downers) or anxiety (stimulants)."""
    sev_map = c.setdefault("mental_severity", {})
    heavy = [k for k in (c.get("addictions") or {}) if k in DEPRESSANTS and _craving(c, k, world) >= 0.5]
    stress = float(c.get("stress") or 0)
    treated = c.get("mental_health_treatment") or {}
    for cond in list(c.get("mental_health") or []):
        sev = mental_severity(c, cond, world)
        base = mental_severity({}, cond, world)
        d = 0.0
        if stress >= 60:
            d += 0.02
        d += 0.03 * len(heavy)
        if treated.get(cond):
            d -= 0.04
        d += (base - sev) * 0.05                               # drifts back toward its usual level
        sev_map[cond] = round(max(0.0, min(1.0, sev + d)), 3)
    for k in heavy:
        cond = "anxiety_disorder" if k in STIMULANTS else "depression"
        if cond not in (c.get("mental_health") or []) and rng.random() < 0.01 + 0.04 * _craving(c, k, world):
            c.setdefault("mental_health", []).append(cond)
            sev_map[cond] = 0.4
            _remember(c, world, f"I've been feeling worse and worse lately -- the {k.replace('_', ' ')} isn't helping.",
                      ["health", "mental"], importance=0.5)


def prompt_lines(c, world):
    """For the prompt (brain/context_builder.py, core section): where they stand at work."""
    if not c.get("employed") or c.get("is_workplace_npc"):
        return []
    from systems import dated_plans as DP
    out = []
    rec = (c.get("sick_days") or {}).get(DP.today_key(world))
    if rec and rec.get("kind") == "work":
        out.append(f"You called in for today's shift ({rec.get('why')}) -- you're not expected at work.")
    a = c.get("attendance")
    if a and a.get("job_key") == _job_key(c):
        bal = balance_hours(c, world)
        if abs(bal) >= 2 or a.get("no_shows") or a.get("sick_days"):
            out.append(f"At work since your last review: {a['missed_min'] // 60} h missed, {a['overtime_min'] // 60} h "
                       f"overtime, {a['sick_days']} sick days, {a['no_shows']} no-shows.")
        if warned(c, world):
            out.append(f"You're on a final warning at work ({a['warning'].get('why')}): one more missed shift without "
                       f"a good reason and you'll be fired.")
    nxt = next((b for b in c.get("dated_plans") or [] if b.get("activity") == "performance_review"), None)
    if nxt:
        days = (DP._date.fromisoformat(nxt["date"]) - DP.today(world)).days
        if 0 <= days <= 14:
            out.append(f"Your performance review is on {nxt['date']} at {nxt['start']}.")
    return out


# ── plumbing ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _remember(c, world, text, tags, people=None, importance=0.5):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=importance, tags=tags, people=people, tick=world.get("tick", 0),
                     source="internal")
    except Exception:                                    # noqa: BLE001
        pass


def sweep(world, entry=None):
    """Every 10 sim-minutes: each worker / schoolchild whose next shift is ~12 h away decides whether they'll go;
    every employed character has a review booked."""
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False or c.get("is_workplace_npc") or c.get("is_service_worker"):
            continue
        try:
            shift = next_shift(c, world)
            if shift and shift["in_min"] <= DECIDE_AHEAD_MIN:
                decide(c, world, shift)
            if c.get("employed") and (c.get("age") or 0) >= 16 and not _review_booked(c):
                book_review(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[work_attendance] {c.get('id')}: {exc!r}")


def daily(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False or c.get("is_workplace_npc"):
            continue
        try:
            escalate(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[work_attendance] escalate {c.get('id')}: {exc!r}")


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=3)
_scheduler.register_daily(OWNER + ":daily", daily, at=5 * 3600 + 30 * 60)


# ---- the workday alarm ----------------------------------------------------------------------------------------------------------------
# Live 2026-12-10..14: shifts missed asleep ("you were sleep") -- nobody woke a sleeping grown-up for work; only an alarm the model
# itself thought to set could. Everyone with a job has one set for work days: an hour before the shift (WORK_ALARM_LEAD_MIN), unless
# their own alarm already rings earlier. It can still fail to wake them (the snooze roll in brain/agent_loop.py), as alarms do.
WORK_ALARM_LEAD_MIN = 60
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _work_start(blocks):
    b = next((b for b in blocks or [] if b.get("activity") == "work" and b.get("start")), None)
    if not b:
        return None
    try:
        h, m = (int(x) for x in str(b["start"]).split(":")[:2])
    except ValueError:
        return None
    return h * 60 + m


def _alarm_for(c, start):
    if start is None:
        return None
    minute = max(0, start - WORK_ALARM_LEAD_MIN)
    own = (c.get("phone_alarm") or {}).get("minute_of_day")
    if own is not None and own <= minute:
        return None                                      # their own alarm goes off first
    return minute


def work_alarm_minute(c, world):
    """Today's workday alarm (minute of day), or None: no job, no shift today, called in, or their own alarm is earlier."""
    if not c.get("employed") or (c.get("age") or 0) < 16 or called_in(c, world):
        return None
    from systems.offgrid import _todays_schedule_blocks
    return _alarm_for(c, _work_start(_todays_schedule_blocks(c, world)))


def next_work_alarm_minute(c, world):
    """The next workday alarm to wake for -- today's if it's still ahead, else tomorrow's (for scheduling the wake-up)."""
    if not c.get("employed") or (c.get("age") or 0) < 16:
        return None
    now = (world.get("calendar") or {}).get("minute_of_day", 0)
    today = work_alarm_minute(c, world)
    if today is not None and today > now:
        return today
    day = str((world.get("calendar") or {}).get("weekday") or "").lower()
    if day not in _WEEKDAYS:
        return None
    tomorrow = _WEEKDAYS[(_WEEKDAYS.index(day) + 1) % 7]
    blocks = [b for b in (((c.get("schedule") or {}).get("week") or {}).get(tomorrow) or []) if not b.get("date")]
    return _alarm_for(c, _work_start(blocks))
