"""
systems/jobs.py

Company-sourced job market with daily turnover, expiry, and work-history tracking.

Architecture:
  - job_templates      (definitions.json) — full catalog of every possible role
  - company_templates  (definitions.json) — each has typical_roles + max_staff
  - world["job_listings"]                 — currently open postings (ephemeral)
  - world["company_slots"]                — {company_key: {job_id: {filled, capacity}}}
  - character["work_history"]             — list of past jobs
  - character["current_job_start_tick"]   — tick when hired into current role
"""

import copy
import random
import uuid

from brain.memory import store_memory
from core.event_bus import emit

# How many ticks represent one simulated year (for experience calculation)
TICKS_PER_YEAR = 365 * 86400   # a real year (1 tick = 1 second)

# Real tick-per-day convention (1 tick = 1 second, see core/tick_schedule.py
# TICK_RATE_SECONDS / health.py's identical TICKS_PER_DAY) -- deliberately
# NOT the same convention as TICKS_PER_YEAR above (an old, self-contained
# "years of experience" scoring constant this module already had before
# this round, left as-is rather than risk breaking its existing scoring).
# This one is for real elapsed wait-time in the application pipeline below.
TICKS_PER_DAY = 86400
LISTING_DAYS = (14, 42)       # how long an ad stands


def _days_to_ticks(lo_days, hi_days):
    return int(random.randint(lo_days, hi_days) * TICKS_PER_DAY)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_defs(world):
    """Return (job_templates, company_templates) dicts from the world's definitions."""
    defs = world.get("definitions", {})
    return defs.get("job_templates", {}), defs.get("company_templates", {})


def _ticks_to_years(ticks):
    return round(ticks / TICKS_PER_YEAR, 1)


def _qualification_fit(c, job, defs=None):
    """Combines education-rank margin over the job's degree_required, a
    field-of-study match bonus (c["field_of_study"] vs the job's own
    "industry" -- both real, populated values, see character_gen.py::
    _assign_field_of_study), and same-industry work experience
    (c["industry_experience"], already tracked, previously never read for
    this). Used both to gate whether an application is even accepted
    into the hiring pipeline (see advance_job_application) and to weight
    each interview stage's pass roll alongside the existing SES formula.
    Roughly 0-1.25; not hard-capped on the high end so a strongly
    over-qualified, experienced candidate genuinely stands out."""
    from systems.job_complexity import DEGREE_RANK

    my_rank = DEGREE_RANK.get(c.get("education", "none"), 0)
    required_rank = DEGREE_RANK.get(job.get("degree_required", "none"), 0)
    margin = my_rank - required_rank
    # Meeting the requirement is what mostly matters; a little credit for
    # margin above it, a real penalty for falling short (shouldn't
    # normally happen -- this same score gates pipeline acceptance in the
    # first place -- but a schedule/listing can drift after generation).
    education_score = max(-0.5, min(0.5, 0.15 + margin * 0.1))

    field_score = 0.0
    if c.get("field_of_study") and c["field_of_study"] == job.get("industry"):
        field_score = 0.25

    experience_score = 0.0
    industry = job.get("industry")
    if industry:
        ticks = c.get("industry_experience", {}).get(industry, 0)
        years = ticks / TICKS_PER_YEAR
        experience_score = min(0.5, years * 0.08)

    return max(0.0, education_score + field_score + experience_score)


# ---------------------------------------------------------------------------
# Company slot initialisation
# ---------------------------------------------------------------------------

def init_company_slots(world):
    """
    Build world["company_slots"] from company_templates the first time.
    Called once during world generation.
    """
    _, company_tmpl = _get_defs(world)
    slots = world.setdefault("company_slots", {})

    for ckey, co in company_tmpl.items():
        if ckey in slots:
            continue
        company_slots = {}
        max_staff = co.get("max_staff", 5)
        typical   = co.get("typical_roles", [])
        if not typical:
            continue
        # Distribute capacity evenly across roles
        per_role = max(1, max_staff // max(1, len(typical)))
        for role in typical:
            company_slots[role] = {
                "capacity": per_role,
                "filled":   0,
            }
        slots[ckey] = company_slots

    return slots


# ---------------------------------------------------------------------------
# Listing generation
# ---------------------------------------------------------------------------

def _listing_id():
    return f"job_{uuid.uuid4().hex[:6]}"


def _make_listing(ckey, job_id, job_tmpl, world_env):
    """Create a single job listing dict."""
    base_wage = job_tmpl.get("hourly_wage", job_tmpl.get("average_salary", 30000) / 2080)
    wage      = base_wage * world_env.get("average_salary_index", 1.0) * random.uniform(0.9, 1.12)

    # Per the user's explicit ask: a job needing weekend/inconvenient-
    # hours coverage (systems/scheduling.py::job_requires_shift_work())
    # pays a real premium, applied once here at listing time so it's
    # baked into the wage a character actually gets hired at -- not a
    # per-shift bonus recomputed elsewhere.
    from systems.scheduling import job_requires_shift_work, SHIFT_WORK_PAY_PREMIUM
    if job_requires_shift_work(job_tmpl):
        wage *= (1 + SHIFT_WORK_PAY_PREMIUM)
    return {
        "id":              _listing_id(),
        "company_id":      ckey,
        "job_template_id": job_id,
        "title":           job_tmpl.get("name", job_id),
        "industry":        job_tmpl.get("industry", ""),
        "sector":          job_tmpl.get("sector", ""),
        "degree_required": job_tmpl.get("degree_required", "none"),
        "complexity_tier": job_tmpl.get("complexity_tier", 1),
        "hourly_wage":     round(wage, 2),
        "average_salary":  job_tmpl.get("average_salary", 0),
        "work_mode":       job_tmpl.get("work_mode", "On-site"),
        "work_hours":      job_tmpl.get("work_hours", [9, 17]),
        "work_days":       job_tmpl.get("work_days", [1,2,3,4,5]),
        "illegal":         job_tmpl.get("illegal", False),
        "adult_industry":  job_tmpl.get("adult_industry", False),
        "criminal_tier":   job_tmpl.get("criminal_tier", 0),
        "open":            True,
        "applicants":      [],
        "posted_tick":     0,
        "expires_tick":    -1,   # -1 = no expiry; set by tick_job_market
    }


def generate_job_listings(world):
    """
    Called once at world creation to populate initial open positions.
    Fills ~60-80% of each company's slots and posts the unfilled remainder.
    """
    job_tmpl, company_tmpl = _get_defs(world)
    if not job_tmpl or not company_tmpl:
        return

    init_company_slots(world)
    slots   = world["company_slots"]
    env     = world.get("environment", {})
    listings = world.setdefault("job_listings", [])

    for ckey, co_slots in slots.items():
        co = company_tmpl.get(ckey, {})
        for job_id, slot in co_slots.items():
            jt = job_tmpl.get(job_id)
            if not jt:
                continue
            cap = slot["capacity"]
            # Pre-fill 60-80% as background hires
            prefill = int(cap * random.uniform(0.6, 0.8))
            slot["filled"] = prefill
            # Post openings for the rest
            open_count = cap - prefill
            for _ in range(open_count):
                listing = _make_listing(ckey, job_id, jt, env)
                listing["posted_tick"] = world.get("tick", 0)
                listing["expires_tick"] = world.get("tick", 0) + _days_to_ticks(*LISTING_DAYS)
                listings.append(listing)


# ---------------------------------------------------------------------------
# Daily market tick
# ---------------------------------------------------------------------------

def tick_job_market(world):
    """
    Once a day, however often it is called.
    - Expires stale listings
    - Applies turnover: opens new positions based on company turnover_rate
    - Scales opening rate by unemployment (high unemployment → fewer new posts)
    """
    job_tmpl, company_tmpl = _get_defs(world)
    if not job_tmpl or not company_tmpl:
        return

    day_key = _day_key(world.get("calendar"))
    if day_key and world.get("_job_market_day") == day_key:
        return
    world["_job_market_day"] = day_key

    init_company_slots(world)
    slots     = world["company_slots"]
    env       = world.get("environment", {})
    tick      = world.get("tick", 0)
    unemp     = env.get("unemployment_rate", 5.5) / 100  # convert % to fraction
    listings  = world.setdefault("job_listings", [])

    # 1. Expire old listings: somebody else got the job
    for l in listings:
        slot = (slots.get(l.get("company_id")) or {}).get(l.get("job_template_id"))
        if slot and l.get("open") and 0 <= l.get("expires_tick", -1) <= tick and slot["filled"] < slot["capacity"]:
            slot["filled"] += 1
    listings[:] = [l for l in listings if l.get("expires_tick", -1) < 0 or l["expires_tick"] > tick]

    # 2. Turnover: some filled slots open up
    for ckey, co_slots in slots.items():
        co = company_tmpl.get(ckey, {})
        turnover = co.get("turnover_rate", 0.02)
        for job_id, slot in co_slots.items():
            if slot["filled"] <= 0:
                continue
            # Scale by inverse unemployment — in hot market, more openings
            effective_rate = turnover * (1 - unemp * 0.5)
            # turnover_rate: the share of staff that leaves in a month
            if random.random() < 1 - (1 - effective_rate / 30) ** slot["filled"]:
                slot["filled"] = max(0, slot["filled"] - 1)

    # 3. Post new listings for unfilled slots
    for ckey, co_slots in slots.items():
        co = company_tmpl.get(ckey, {})
        for job_id, slot in co_slots.items():
            if slot["filled"] >= slot["capacity"]:
                continue
            # Don't double-post if an active listing already exists for this role/company
            already_listed = any(
                l["company_id"] == ckey and l["job_template_id"] == job_id and l["open"]
                for l in listings
            )
            if already_listed:
                continue
            jt = job_tmpl.get(job_id)
            if not jt:
                continue
            listing = _make_listing(ckey, job_id, jt, env)
            listing["posted_tick"]  = tick
            listing["expires_tick"] = tick + _days_to_ticks(*LISTING_DAYS)
            listings.append(listing)

    # 4. Keep list bounded
    world["job_listings"] = listings[-500:]


# ---------------------------------------------------------------------------
# Character job actions
# ---------------------------------------------------------------------------

def generate_job_listings_legacy(world):
    """Backwards-compat wrapper — calls generate_job_listings."""
    if not world.get("job_listings"):
        generate_job_listings(world)


def _day_key(calendar):
    if not calendar:
        return None
    return f"{calendar.get('year', 0):04d}-{calendar.get('month', 0):02d}-{calendar.get('day', 0):02d}"


def maybe_fire(c, world):
    """fire_chance below is sized as a DAILY layoff risk (~0.1-0.3%), but
    this is polled on CADENCE["job_market"] (every 60 ticks -- ~once a
    simulated MINUTE, not once a day) -- confirmed live: without a
    real day-key gate this re-rolled ~1440x too often, inflating a
    freshly-hired character's chance of getting laid off within an hour
    to a double-digit percentage instead of the intended fraction of a
    percent per day. Same day-key idiom as libido.py::tick_libido."""
    if not c.get("employed"):
        return
    day_key = _day_key(world.get("calendar"))
    if day_key is None or c.get("_last_fire_check_day") == day_key:
        return
    c["_last_fire_check_day"] = day_key
    env        = world.get("environment", {})
    unemp      = env.get("unemployment_rate", 5.5) / 100
    fire_chance = 0.001 + unemp * 0.002
    try:                    # behind on hours / on a warning: more likely; ahead with overtime: less (systems/work_attendance.py)
        from systems.work_attendance import layoff_factor
        fire_chance *= layoff_factor(c, world)
    except Exception:                                     # noqa: BLE001
        pass
    if random.random() < fire_chance:
        _record_job_end(c, world, reason="laid_off")
        c["employed"]      = False
        c["job_searching"] = True
        c["job_id"]        = None
        clear_job(c, world)
        store_memory(c, "Got laid off from work.", 0.85, ["job", "layoff", "stress"], "job", world["tick"])
        emit("character_fired", {"character_id": c["id"]})


# Per user feedback: getting invited to interview should be a real,
# education/experience-scaled ROLL each time someone applies -- not a
# single hard pass/fail line. A poorly qualified candidate can still
# eventually land an interview, it just genuinely takes persistence
# (many applications); a highly qualified one usually succeeds quickly,
# often on the first try. APPLICATION_COOLDOWN_DAYS keeps repeat
# attempts realistically paced (update_economy calls apply_for_job every
# tick for anyone unemployed -- without a cooldown this would be
# "reapplying" many times per simulated second).
APPLICATION_COOLDOWN_DAYS = (1, 4)


def _interview_invite_chance(fit, resume_quality=0.0):
    return max(0.05, min(0.9, 0.08 + fit * 0.7 + resume_quality * 0.2))

# Stage lists, keyed by complexity_tier (see job_complexity.py) --
# interview_1 is always online, interview_2 (tier 3+ only) is a real
# on-site trip, reference_check (tier 4 only) is a pure employer-side
# wait with no character action. Tier isn't stored per-application --
# job.get("complexity_tier", 1) is looked up fresh each time from the
# still-open listing.
def _stage_plan(tier):
    if tier >= 4:
        return ["interview_1", "interview_2", "reference_check"]
    if tier == 3:
        return ["interview_1", "interview_2"]
    return ["interview_1"]

_STAGE_WAIT_DAYS = {
    "interview_1":     (1, 14),   # initial employer response
    "interview_2":     (2, 5),    # after interview_1 passes
    "reference_check": (3, 7),    # after interview_2 passes
}
_ONSITE_STAGES = {"interview_2"}


def apply_for_job(c, world, job_id=None):
    """job_id: when given (a character/LLM explicitly picked a specific
    listing -- see action_router.py::_route_computer_apply_for_job),
    applies to exactly that one if still open/eligible. When omitted
    (the automatic per-economy-tick path, brain/agent_loop.py::
    update_economy), picks among eligible listings via
    systems/choice.py rather than always taking the highest wage.

    Applying doesn't immediately schedule an interview -- see
    advance_job_application() for the real multi-day, multi-stage
    pipeline this now enters."""
    # Confirmed live bug (player report: a just-retired character showed
    # employed again moments later): this had no concept of "retired" at
    # all -- systems/retirement.py::maybe_retire() sets employed=False,
    # which looked exactly like an ordinary unemployed adult to this
    # automatic per-tick path, so it just re-hired them right back into
    # a new job before the retirement was ever visibly confirmed.
    if c.get("employed") or c.get("job_application") or c.get("retired"):
        return
    if world.get("tick", 0) < c.get("_next_application_tick", 0):
        return
    if not world.get("job_listings"):
        generate_job_listings(world)

    from systems.job_complexity import DEGREE_RANK as edu_rank
    my_rank = edu_rank.get(c.get("education", "none"), 0)

    # Illegal listings (drug_dealer/mobster/etc -- see systems/crime.py)
    # are deliberately invisible to the normal public job-board flow, same
    # as the generation-time exclusion in character_gen.py::_assign_job.
    # Entry into crime is an opportunity-driven runtime path
    # (maybe_recruit_into_crime), not something a character just applies
    # to off a listing.
    eligible = [
        j for j in world["job_listings"]
        if j.get("open")
        and edu_rank.get(j.get("degree_required", "none"), 0) <= my_rank
        and (c.get("age_group") != "child")
        and not j.get("illegal")
    ]
    if not eligible:
        return

    if job_id:
        job = next((j for j in eligible if j["id"] == job_id), None)
        if not job:
            return
    else:
        options = [
            {"id": j["id"], "label": j.get("title", j["id"]),
             "tags": [t for t in (j.get("industry"), j.get("work_mode")) if t]}
            for j in eligible
        ]
        from systems.choice import choose
        picked = choose(c, world, "job to apply for", options)
        if not picked:
            return
        job = next(j for j in eligible if j["id"] == picked["id"])

    from systems.validation import queue_choice_for_validation
    queue_choice_for_validation(c, world, "workplace", job.get("title", job["id"]))

    job.setdefault("applicants", []).append(c["id"])

    fit = _qualification_fit(c, job, world.get("definitions", {}))
    c["_next_application_tick"] = world["tick"] + _days_to_ticks(*APPLICATION_COOLDOWN_DAYS)

    if random.random() > _interview_invite_chance(fit, c.get("resume_quality", 0.0)):
        # Not invited THIS time -- a real, education/experience-scaled
        # roll (see _interview_invite_chance), not a hard qualification
        # cutoff. A poorly qualified candidate can still eventually land
        # an interview, it just takes real persistence; job_search_attempts
        # tracks that persistence (surfaced in the Inspector, and read by
        # crime.py's recruitment gate -- genuine, prolonged struggle to
        # find work is what makes crime an option, not just being
        # unemployed for a moment).
        c["job_search_attempts"] = c.get("job_search_attempts", 0) + 1
        store_memory(c, f"Applied for {job['title']} but never heard back.", 0.45,
                     ["job", "rejection"], "job", world["tick"])
        emit("job_application_rejected", {"character_id": c["id"], "job_id": job["id"], "stage": "screening"})
        return

    tier = job.get("complexity_tier", 1)

    # A real, named point of contact for this specific application --
    # ephemeral (never added to workplace_contact_ids, see systems/
    # workplace_npc.py's cap) unless the same person coincidentally
    # already is a real colleague there. Generated straight via
    # generate_workplace_npc(), not get_or_create_workplace_contact(),
    # precisely so it does NOT consume a workplace_contact_ids slot.
    from systems.workplace_npc import generate_workplace_npc
    defs = world.get("definitions", {})
    recruiter_template = defs.get("job_templates", {}).get(job.get("job_template_id")) or {"name": job.get("title")}
    recruiter = generate_workplace_npc("recruiter", job.get("company_id"), recruiter_template, world)

    c["job_application"] = {
        "job_id":                 job["id"],
        "company_id":             job.get("company_id"),
        "recruiter_id":           recruiter["id"],
        "stages":                 _stage_plan(tier),
        "stage_index":            0,
        "stage_deadline_tick":    world["tick"] + _days_to_ticks(*_STAGE_WAIT_DAYS["interview_1"]),
        "qualification_fit":      fit,
        "awaiting_travel_return": False,
    }
    store_memory(c, f"Applied for {job['title']}.", 0.55,
                 ["job", "application"], "job", world["tick"])
    emit("job_application_submitted", {"character_id": c["id"], "job_id": job["id"]})


def advance_job_application(c, world):
    """Polled on the same CADENCE["job_market"] cadence process_interview
    used to be -- walks c["job_application"] through its real, multi-day
    stage list (see _stage_plan). Replaces the old single-shot
    c["interview"]/process_interview() entirely."""
    app = c.get("job_application")
    if not app:
        return
    if app.get("awaiting_travel_return"):
        return  # resolved by _on_interview_return (offgrid.py hook) instead
    if world["tick"] < app["stage_deadline_tick"]:
        return

    job = next((j for j in world.get("job_listings", []) if j["id"] == app["job_id"]), None)
    if not job or not job.get("open"):
        c["job_application"] = None
        store_memory(c, "The job you applied for is no longer available.", 0.4,
                     ["job", "rejection"], "job", world["tick"])
        return

    stage_name = app["stages"][app["stage_index"]]

    if stage_name in _ONSITE_STAGES:
        from systems.offgrid import send_offgrid
        if send_offgrid(c, world, "interview", random.randint(60, 120)):
            app["awaiting_travel_return"] = True
            store_memory(c, f"Went in for an on-site interview for {job['title']}.", 0.5,
                         ["job", "interview"], "job", world["tick"])
        else:
            # Couldn't make it there this cycle (already off_grid, jailed,
            # ...) -- retry shortly rather than losing the whole pipeline
            # over one bad-timing tick.
            app["stage_deadline_tick"] = world["tick"] + random.randint(3600, 7200)
        return

    _resolve_interview_stage(c, world, app, job, stage_name)


def _resolve_interview_stage(c, world, app, job, stage_name):
    if stage_name == "reference_check":
        # A pure employer-side formality here -- the education/field/
        # experience and interview-performance filtering already happened
        # at application screening and the interview stages themselves;
        # this stage is the multi-day WAIT the user asked for, not a
        # second independent fail point.
        passed = True
    else:
        env   = world.get("environment", {})
        unemp = env.get("unemployment_rate", 5.5) / 100
        passed = random.random() < min(0.95, (
            0.40
            + c.get("ses", 0.5) * 0.20
            + env.get("education_quality", 0.7) * 0.10
            + app["qualification_fit"] * 0.35
            - unemp * 0.15
        ))

    if not passed:
        c["job_application"] = None
        job["applicants"] = [a for a in job.get("applicants", []) if a != c["id"]]
        store_memory(c, f"Didn't get past the {stage_name.replace('_', ' ')} for {job['title']}.", 0.65,
                     ["job", "rejection", "stress"], "job", world["tick"])
        emit("job_application_rejected", {"character_id": c["id"], "job_id": job["id"], "stage": stage_name})
        return

    app["stage_index"] += 1
    if app["stage_index"] < len(app["stages"]):
        next_stage = app["stages"][app["stage_index"]]
        app["stage_deadline_tick"] = world["tick"] + _days_to_ticks(*_STAGE_WAIT_DAYS[next_stage])
        app["awaiting_travel_return"] = False
        return

    _extend_offer(c, world, app, job)


def _on_interview_return(c, world):
    """Called from offgrid.py::process_return() when an "interview"
    off-grid trip concludes -- the on-site interview stage actually
    resolves here, not at the travel-dispatch moment above."""
    app = c.get("job_application")
    if not app or not app.get("awaiting_travel_return"):
        return
    app["awaiting_travel_return"] = False
    job = next((j for j in world.get("job_listings", []) if j["id"] == app["job_id"]), None)
    if not job or not job.get("open"):
        c["job_application"] = None
        return
    stage_name = app["stages"][app["stage_index"]]
    _resolve_interview_stage(c, world, app, job, stage_name)


NEGOTIATION_SUCCESS_BASE = 0.3


def _extend_offer(c, world, app, job):
    """Final stage passed -- salary negotiation (Confirmed Decision #6):
    accept outright at/above the character's last known wage, otherwise
    one qualification-scaled counter attempt, otherwise decline and stay
    in the search."""
    offered_wage = job["hourly_wage"]
    current_wage = c.get("hourly_wage")  # persists through unemployment -- see maybe_fire()/layoff, never cleared

    if current_wage and offered_wage < current_wage:
        counter_chance = min(0.85, NEGOTIATION_SUCCESS_BASE + app["qualification_fit"] * 0.5)
        if random.random() < counter_chance:
            offered_wage = current_wage
            store_memory(c, f"Negotiated {job['title']}'s pay up to match your old wage.", 0.6,
                         ["job", "negotiation"], "job", world["tick"])
        else:
            c["job_application"] = None
            job["applicants"] = [a for a in job.get("applicants", []) if a != c["id"]]
            store_memory(c, f"Turned down {job['title']} -- the pay was a step down and they wouldn't budge.",
                         0.6, ["job", "negotiation", "rejection"], "job", world["tick"])
            emit("job_offer_declined", {"character_id": c["id"], "job_id": job["id"]})
            return

    _dispatch_sign_contract(c, world, app, job, offered_wage)


def _dispatch_sign_contract(c, world, app, job, offered_wage):
    """Per the user's explicit ask: accepting an offer isn't the same
    moment as actually being employed -- a real, scheduled appointment
    to go sign the paperwork sits between them. Employment only
    finalizes (see _on_sign_contract_return -> _hire()) once that trip
    actually resolves."""
    from systems.offgrid import send_offgrid
    app["offered_wage"] = offered_wage
    app["stage"] = "sign_contract"
    if send_offgrid(c, world, "sign_contract", random.randint(30, 60)):
        app["awaiting_travel_return"] = True
        store_memory(c, f"Accepted the offer for {job['title']} -- heading in to sign the paperwork.",
                     0.55, ["job", "offer_accepted"], "job", world["tick"])
    else:
        # Couldn't make the trip this cycle -- retry shortly, same
        # pattern as the on-site interview stage's own retry above.
        app["stage_deadline_tick"] = world["tick"] + random.randint(3600, 7200)


def _on_sign_contract_return(c, world):
    """Called from offgrid.py::process_return() when a "sign_contract"
    trip concludes -- this is where employment actually finalizes."""
    app = c.get("job_application")
    if not app or app.get("stage") != "sign_contract" or not app.get("awaiting_travel_return"):
        return
    app["awaiting_travel_return"] = False
    job = next((j for j in world.get("job_listings", []) if j["id"] == app["job_id"]), None)
    if not job or not job.get("open"):
        c["job_application"] = None
        return
    _hire(c, world, job, app.get("offered_wage", job.get("hourly_wage", 15)))


DEFAULT_PROJECTED_RAISE_PER_YEAR_PCT = 2.0


def _get_or_create_contract_template(world, company_key, job_template_id):
    """A standard contract TEMPLATE, shared by every hire into the same
    (company, job_template) pair -- lazily created once, cloned (deep
    copy) by _stamp_employment_contract() rather than hardcoded inline
    per hire. Holds the real fields every hire into that exact role
    should share: responsibilities, conditional_clauses, the projected
    raise rate."""
    company = world.setdefault("companies", {}).setdefault(company_key, {})
    templates = company.setdefault("contract_templates", {})
    existing = templates.get(job_template_id)
    if existing:
        return existing

    template = {
        "employee_responsibilities": [
            {"id": "show_up_for_shifts", "label": "Show up for scheduled shifts",
             "cadence": "daily", "category": "work"},
            {"id": "follow_workplace_conduct", "label": "Follow workplace conduct standards",
             "cadence": "weekly", "category": "work"},
        ],
        "employer_responsibilities": [
            {"id": "pay_wages_on_time", "label": "Pay wages on time",
             "cadence": "weekly", "category": "financial"},
            {"id": "provide_scheduled_hours", "label": "Provide the contracted hours",
             "cadence": "weekly", "category": "work"},
        ],
        "conditional_clauses": {
            "late_payment_termination": {
                "description": "You may quit without notice if wages are 7+ days late",
                "check_type": "payment_overdue", "params": {"days": 7},
                "trigger_mode": "optional", "beneficiary": "employee",
                "effect_options": [{"type": "quit_without_penalty"}],
                "valid_until_tick": None, "max_invocations": None,
                "invocation_count": 0, "triggered": False,
            },
            "chronic_understaffing_bonus": {
                "description": "Automatic 5% raise if your scheduled hours are cut below half your contracted hours",
                "check_type": "hours_shortfall", "params": {"weeks": 3},
                "trigger_mode": "automatic", "beneficiary": "employee",
                "effect_options": [{"type": "wage_adjustment", "pct": 0.05}],
                "valid_until_tick": None, "max_invocations": None,
                "invocation_count": 0, "triggered": False,
            },
        },
        "projected_raise_per_year_pct": DEFAULT_PROJECTED_RAISE_PER_YEAR_PCT,
    }
    templates[job_template_id] = template
    return template


def _stamp_employment_contract(c, world, job):
    """New, real employment contract (start date/hours/wage/working
    hours) -- see brain.relationships/scheduling.py::
    generate_week_schedule() for the contract-driven schedule branch
    that reads this. Derived from the job template's own already-real
    work_hours/work_days fields."""
    defs = world.get("definitions", {})
    tmpl = defs.get("job_templates", {}).get(job.get("job_template_id"), {})
    work_hours = tmpl.get("work_hours", [9, 17])
    work_days = tmpl.get("work_days", [1, 2, 3, 4, 5])
    hours_per_week = max(0, work_hours[1] - work_hours[0]) * len(work_days)
    contract_id = f"contract_{uuid.uuid4().hex[:8]}"

    # Real, structured responsibilities/clauses shared by everyone hired
    # into this same (company, role) -- deep-copied so per-character
    # mutations (an invoked clause, a wage bump) never leak back into
    # the shared template.
    company_key = job.get("company_id")
    template = _get_or_create_contract_template(world, company_key, job.get("job_template_id"))
    employee_responsibilities = copy.deepcopy(template["employee_responsibilities"])
    employer_responsibilities = copy.deepcopy(template["employer_responsibilities"])
    conditional_clauses = copy.deepcopy(template["conditional_clauses"])
    projected_raise_per_year_pct = template.get("projected_raise_per_year_pct", DEFAULT_PROJECTED_RAISE_PER_YEAR_PCT)

    hourly_wage = c.get("hourly_wage")
    salary = round((hourly_wage or 0) * hours_per_week * 52, 2)

    c["employment_contract"] = {
        "id":              contract_id,
        "company_id":      company_key,
        "job_template_id": job.get("job_template_id"),
        "start_date":      dict(world.get("calendar", {})),
        "hourly_wage":     hourly_wage,
        "salary":          salary,
        "projected_raise_per_year_pct": projected_raise_per_year_pct,
        "hours_per_week":  hours_per_week,
        "work_hours":      list(work_hours),
        "work_days":       list(work_days),
        "signed_tick":     world.get("tick", 0),
        "last_paid_tick":  world.get("tick", 0),
        "employee_responsibilities": employee_responsibilities,
        "employer_responsibilities": employer_responsibilities,
        "conditional_clauses": conditional_clauses,
    }

    app = c.get("job_application")
    if app and app.get("recruiter_id"):
        c["employment_contract"]["recruiter_id"] = app["recruiter_id"]

    _synthesize_contract_expectations(c, world, contract_id,
                                       employee_responsibilities, employer_responsibilities,
                                       job.get("company_id"))

    # A real, physical copy of the paperwork -- per the user's explicit
    # ask, the contract shouldn't be just a data dict; this is the
    # holdable/losable representation, cross-referenced back to the
    # dict above (which stays the fast, structured source every other
    # system -- e.g. scheduling.py -- reads).
    from systems.personal_items import make_document, add_item
    contract_content = dict(c["employment_contract"])
    contract_content["has_digital_copy"] = True  # the employer keeps its own record too
    doc = make_document("employment_contract", contract_content, world=world)
    add_item(c, doc)
    c["employment_contract"]["document_item_id"] = doc["id"]

    from systems.document_search import register_digital_copy
    register_digital_copy(c, world, doc)


def _synthesize_contract_expectations(c, world, contract_id, employee_resps, employer_resps, company_id):
    """Turns a contract's two responsibility arrays into real, tracked
    c["expectations"] entries -- see expectations.py::synthesize_
    expectation(). Employee-side ones are the character's own checkbox
    (of_self); employer-side ones are what the character expects of
    their EMPLOYER, with blame pre-attributed to the real boss NPC (see
    systems/workplace_npc.py) since a contract already states who's
    responsible for a given promise -- no dynamic discovery needed."""
    from systems.expectations import synthesize_expectation

    for resp in employee_resps:
        synthesize_expectation(
            c, f"contract:{contract_id}:{resp['id']}",
            cadence=resp["cadence"], category=resp["category"], of_self=True,
        )

    boss_id = (world.get("companies", {}).get(company_id) or {}).get("boss_id")
    blame_ids = [boss_id] if boss_id else []
    for resp in employer_resps:
        synthesize_expectation(
            c, f"contract:{contract_id}:{resp['id']}",
            cadence=resp["cadence"], category=resp["category"], of_self=False,
            requires_others=True, blame_ids=blame_ids, grievance_event_type="contract_violated",
        )



def _generate_workplace_circle(c, world, job):
    """A boss + 2 colleagues, generated once a hire actually finalizes
    -- see systems/workplace_npc.py::get_or_create_workplace_contact()
    (real generation, capped/reused roster, links both sides)."""
    from systems.workplace_npc import get_or_create_workplace_contact
    defs = world.get("definitions", {})
    tmpl = defs.get("job_templates", {}).get(job.get("job_template_id")) or {"name": job.get("title")}
    company_key = job.get("company_id")
    if not company_key:
        return
    company = world.get("companies", {}).get(company_key, {})
    if not company.get("boss_id"):
        get_or_create_workplace_contact(c, world, "boss", company_key=company_key, job_template=tmpl)
    for _ in range(2):
        get_or_create_workplace_contact(c, world, "colleague", company_key=company_key, job_template=tmpl)


def _hire(c, world, job, wage):
    ckey = job.get("company_id")
    if ckey and ckey in world.get("company_slots", {}):
        slot = world["company_slots"][ckey].get(job["job_template_id"])
        if slot:
            slot["filled"] = min(slot["capacity"], slot["filled"] + 1)

    c["employed"]               = True
    c["job_searching"]          = False
    c["job_id"]                 = job["id"]
    c["job_template_id"]        = job.get("job_template_id")
    c["company_id"]             = ckey
    c["profession"]             = job.get("job_template_id", job.get("profession"))
    c["hourly_wage"]            = wage
    c["current_job_start_tick"] = world["tick"]
    c.setdefault("industry_experience", {})
    # Unified c["job"] shape -- matches crime.py::_hire_into_criminal_job's
    # nested dict (average_salary/hourly_wage/salary/title/industry/...) so
    # both hiring paths agree on what "a job" looks like on a character,
    # closing a shape inconsistency the flat-fields-only version had.
    c["job"] = {
        "id":             job.get("job_template_id"),
        "title":          job.get("title"),
        "industry":       job.get("industry"),
        "sector":         job.get("sector"),
        "average_salary": job.get("average_salary"),
        "hourly_wage":    wage,
        "salary":         round(wage * 8 * 5 * 52 / 12, 2),
        "illegal":        False,
        "work_mode":      job.get("work_mode"),
    }
    job["open"] = False
    c["job_application"] = None
    # The struggle is over -- both counters exist specifically to gate
    # crime.py::maybe_recruit_into_crime() on genuine, ongoing hardship,
    # not a permanent scar from one past rough patch.
    c["job_search_attempts"] = 0
    c["sketchy_contact_uses"] = 0

    _stamp_employment_contract(c, world, job)
    _generate_workplace_circle(c, world, job)

    from systems.career_ladder import choose_career_path
    choose_career_path(c, world)

    store_memory(c, f"Got hired as {job['title']}.", 0.8, ["job", "success"], "job", world["tick"])
    emit("character_hired", {
        "character_id": c["id"],
        "job_id":       job["id"],
        "title":        job["title"],
        "company_id":   ckey,
    })

    c["interview"] = None


# ---------------------------------------------------------------------------
# Work history helpers
# ---------------------------------------------------------------------------

def _record_job_end(c, world, reason="quit"):
    """Move current job into work_history with elapsed time."""
    start_tick = c.get("current_job_start_tick")
    # a job they started with (generated) has no start tick: it still ends, and goes in the history
    elapsed = world["tick"] - start_tick if start_tick is not None else 0
    years   = _ticks_to_years(elapsed)

    job = c.get("job") if isinstance(c.get("job"), dict) else {}
    entry = {
        "job_template_id": c.get("job_template_id") or c.get("profession"),
        "job_id":          c.get("job_id"),
        "company_id":      c.get("company_id"),
        "title":           job.get("title") if job else c.get("profession"),
        "industry":        job.get("industry") if job else None,
        "start_tick":      start_tick,
        "end_tick":        world["tick"],
        "years":           years,
        "reason_left":     reason,
        # Per the user's explicit ask: retirement pension math needs a
        # real salary figure per past job -- neither field existed on a
        # work_history entry before this.
        "average_salary":  job.get("average_salary") if job else None,
        "hourly_wage":     job.get("hourly_wage") if job else None,
    }
    c.setdefault("work_history", []).append(entry)

    # Accumulate industry experience
    industry = entry.get("industry") or ""
    if industry:
        c.setdefault("industry_experience", {})[industry] = (
            c.get("industry_experience", {}).get(industry, 0) + elapsed
        )

    # Clear current-job fields
    c["current_job_start_tick"] = None
    c["company_id"]             = None
    c["job_template_id"]        = None

    # Confirmed live bug (player report: a retired character's Life tab
    # still showed their old career/hourly wage): c["occupation"]
    # (character_gen.py, generation-time only) and c["profession"]/
    # c["hourly_wage"] (apply_for_job(), set on hire) are separate flat
    # fields several frontend/narration call sites read as a fallback
    # independent of job_template_id/employed -- nothing cleared them on
    # ANY job separation (quit, layoff, retirement all funnel through
    # here), so they kept reading as still-employed indefinitely.
    c["occupation"] = "none"
    c["profession"] = None
    c["hourly_wage"] = None



def clear_ended_jobs(world):
    """Once at start: anyone out of work still carrying the job they lost (before clear_job existed)."""
    for c in (world.get("characters") or {}).values():
        job = c.get("job") if isinstance(c.get("job"), dict) else {}
        if not c.get("employed") and job.get("id") and job.get("id") != "retired" and not c.get("is_workplace_npc"):
            clear_job(c, world)


def clear_job(c, world):
    """After a job ends (fired, laid off, quit): no trace of it left driving their days. Live 2026-12-17: Anthony, fired on
    the 14th, kept "senior_host" as his job -- so every week's schedule still gave him work blocks
    (systems/scheduling.py reads c["job"]) -- and the boss's "don't miss another shift" intention."""
    c["job"] = {}
    c["current_job_start_tick"] = None
    for k in ("job_template_id", "company_id", "_late_for_work", "_last_work_miss_reason", "_pre_work_outfit"):
        c.pop(k, None)
    c["active_intentions"] = [i for i in c.get("active_intentions") or [] if i.get("type") not in ("keep_job", "explain_absence")]
    week = (c.get("schedule") or {}).get("week") or {}
    for day, blocks in week.items():
        if isinstance(blocks, list):
            week[day] = [b for b in blocks if b.get("activity") not in ("work", "work_from_home")
                         and b.get("source") != "work"]

def quit_job(c, world):
    """Called when a character voluntarily leaves a job."""
    if not c.get("employed"):
        return
    _record_job_end(c, world, reason="quit")
    # Free the company slot
    ckey = c.get("company_id")
    if ckey and ckey in world.get("company_slots", {}):
        slot = world["company_slots"][ckey].get(c.get("job_template_id"))
        if slot:
            slot["filled"] = max(0, slot["filled"] - 1)
    c["employed"]      = False
    c["job_searching"] = True
    c["job_id"]        = None
    clear_job(c, world)
    store_memory(c, "Quit my job.", 0.6, ["job", "quit"], "job", world["tick"])
    emit("character_quit_job", {"character_id": c["id"]})


def get_work_summary(c, world):
    """Return a human-readable work experience summary for LLM context."""
    lines = []
    start = c.get("current_job_start_tick")
    if c.get("employed") and start is not None:
        years_here = _ticks_to_years(world["tick"] - start)
        title = c.get("job", {}).get("title") if isinstance(c.get("job"), dict) else c.get("profession", "current job")
        company = c.get("company_id", "")
        lines.append(f"Currently: {title}{' at ' + company if company else ''} ({years_here}y)")

    for entry in reversed(c.get("work_history", [])[-4:]):
        t = entry.get("title") or entry.get("job_template_id", "?")
        y = entry.get("years", 0)
        co = entry.get("company_id", "")
        r  = entry.get("reason_left", "")
        lines.append(f"Previously: {t}{' at ' + co if co else ''} — {y}y ({r})")

    exp = c.get("industry_experience", {})
    if exp:
        top = sorted(exp.items(), key=lambda x: -x[1])[:3]
        lines.append("Industry exp: " + ", ".join(f"{k}: {_ticks_to_years(v)}y" for k, v in top))

    return "\n".join(lines) if lines else "No work history."
