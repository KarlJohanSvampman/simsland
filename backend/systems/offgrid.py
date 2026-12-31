import random, uuid
from brain.memory import store_memory
from core.event_bus import emit
from core.tick_schedule import TICK_RATE_SECONDS
from systems import lateness
from systems.offgrid_narrative import request_offgrid_summary, roll_normalcy, _find_trip_cover_lie
from systems.build_up import builds, taste

# Every send_offgrid()/_send_offgrid_immediate() "duration" argument across
# the codebase (maybe_go_offgrid, law.py's jail sentences, emergency.py's
# ambulance hospital stay, appointments-driven doctor/hospital/pharmacy
# visits) was always authored as a plausible number of MINUTES (15-120) --
# but _send_offgrid_immediate() was setting return_tick = tick + duration
# directly, silently treating that number as raw ticks instead. At 1 tick =
# 1 TICK_RATE_SECONDS (see core/tick_schedule.py), that made every off-grid
# trip resolve in seconds. Converting once here, at the single lowest-level
# function that actually sets return_tick, fixes every call site at once
# without needing to touch any of their already-correctly-scaled numbers.
_TICKS_PER_MINUTE = 60 / TICK_RATE_SECONDS


def _minutes_to_ticks(minutes):
    return round(minutes * _TICKS_PER_MINUTE)


# Explicit user direction: no discretionary off-grid trip should eat more
# than 2 hours of sim time -- a work shift, a school day, a hospital
# admission, or a jail sentence are all legitimately long by nature; a
# cafe/shopping/leisure/errand trip is not. Enforced as a hard ceiling
# inside _send_offgrid_immediate() itself (not just at each call site) so
# it holds regardless of caller, present or future.
MAX_OFFGRID_MINUTES = 120
_UNCAPPED_DURATION_REASONS = {
    "work", "school", "hospital", "hospital_treatment", "surgery", "jail",
    # A multi-day stay with family/friends after a bad fight at home
    # (systems/temporary_separation.py) -- fully abstract/off-screen, the
    # same shape as every other uncapped reason above, just triggered by
    # relationship drama instead of an obligation.
    "temporary_separation",
    # systems/law.py's real custody-at-arrest span (held without bail,
    # pending trial) -- multi-day, same shape as "jail" itself.
    "held_pending_trial",
    # systems/child_welfare.py's real CPS placement -- a child sent away
    # for the duration of their only caregiver's own unavailability.
    "cps_care",
    # systems/life_plans.py: a household vacation or camping trip, the nights planned
    "vacation",
}

# ── LLM narrator ─────────────────────────────────────────────────────────────
# Off-grid categories migrated off the procedural _story() dice-roller onto
# the real narrator pipeline (systems/offgrid_narrative.py). Each category
# owns a stage-1 detail generator (c, world, reason, normalcy) -> dict and
# its own normalcy weights; _NARRATOR_CATEGORIES is the registry
# process_return() dispatches through. Categories not in this registry
# still resolve via _story() below.
_ERRANDS_NORMALCY_WEIGHTS = {"normal": 0.85, "notable": 0.13, "rare": 0.02}
_VENUE_FLAVOR = {
    "shopping":   ["the mall", "a corner store", "a big-box store", "an outdoor market"],
    "leisure":    ["a park", "a movie theater", "downtown", "a friend's neighborhood"],
    "gym":        ["the gym"],
    "cafe":       ["a coffee shop", "a diner"],
}


def _shopping_leisure_details(c, world, reason, normalcy):
    """Stage-1 detail generator for the errands categories -- deliberately
    thin, since no venue/participant data exists for these reasons today
    (maybe_go_offgrid() sends characters off with only a reason string)."""
    return {
        "reason": reason,
        "venue_flavor": random.choice(_VENUE_FLAVOR.get(reason, ["somewhere in town"])),
    }


_WORK_NORMALCY_WEIGHTS = {"normal": 0.82, "notable": 0.15, "rare": 0.03}
_WORK_SITUATIONAL_HOOKS = [
    "a customer or client complained about something",
    "a piece of equipment broke down",
    "got praised by a manager for something",
    "a coworker called in sick, leaving things short-staffed",
    "there was an unannounced inspection or visit",
    "a deadline got moved up unexpectedly",
    "there was a mix-up with a delivery or order",
]


def _find_colleagues(c, world, limit=3):
    """
    Best-effort "who else works with this character" -- there is no real
    per-company employee roster in this codebase: c["company_id"] is only
    ever set via jobs.py::process_interview() (characters hired through the
    job-market flow), and c["job"] itself carries no company reference at
    all. Falls back to same-industry characters as a colleague proxy when
    no literal company match exists.
    """
    job = c.get("job") or {}
    my_company = c.get("company_id")
    my_industry = job.get("industry")

    same_company, same_industry = [], []
    for oc in world.get("characters", {}).values():
        if oc.get("id") == c.get("id"):
            continue
        if my_company and oc.get("company_id") == my_company:
            same_company.append(oc)
        elif my_industry and (oc.get("job") or {}).get("industry") == my_industry:
            same_industry.append(oc)

    pool = same_company or same_industry
    random.shuffle(pool)
    return [oc.get("name", "a coworker") for oc in pool[:limit]]


def _resolve_work_shift(c, world, duration_minutes):
    """Real, hourly-granular work-shift narration -- replaces the
    single flat 1-3-sentence summary for "work" trips specifically
    (every other off-grid category is untouched). One LLM call for the
    whole shift (see llm/work_shift_narration.py), each hour stored as
    its own memory so systems/stories.py can independently evaluate a
    single notable hour instead of it being diluted into one blob."""
    from systems.workplace_reputation import adjust_reputation, adjust_dependency

    hours = max(1, round(duration_minutes / 60))
    job_title = (c.get("job") or {}).get("title", "their job")
    beats, roster = _shift_beats(c, world, hours, job_title)
    name_to_id = {r["name"]: r["id"] for r in roster}

    notable_count = 0
    tick = world.get("tick", 0)
    for i, beat in enumerate(beats):
        mentions_ids = [name_to_id[n] for n in beat.get("mentions_names", []) if n in name_to_id]
        notable = bool(beat.get("notable"))
        if notable:
            notable_count += 1

        # (no memory per beat: the beats become the key events of the shift's summary object, systems/offgrid_summary.py)

        sentiment = beat.get("sentiment", "neutral")
        for mid in mentions_ids:
            if sentiment == "positive":
                adjust_reputation(c, mid, 3.0)
            elif sentiment == "negative":
                adjust_reputation(c, mid, -4.0)
            if notable:
                adjust_dependency(c, mid, 2.0)

        busy_minutes = beat.get("busy_minutes")
        if busy_minutes:
            c["_work_busy_until_tick"] = tick + int(busy_minutes) * 60

        stuck = beat.get("stuck_in_mind")
        if stuck and isinstance(stuck, dict) and stuck.get("thought"):
            c["_stuck_in_mind"] = {
                "thought": stuck.get("thought"), "reason": stuck.get("reason"), "tick": tick,
            }

    summary = f"Worked a {hours}-hour shift as a {job_title}"
    summary += f" -- {notable_count} notable moment{'s' if notable_count != 1 else ''}." if notable_count else "."

    return {
        "_beats": beats,                      # consumed by process_return() for the summary object, never stored on the story
        "id": f"story_{uuid.uuid4().hex[:6]}",
        "summary": summary,
        "emotion": "surprised" if notable_count else "calm",
        "impact": {"stress": 2 * notable_count, "temp": 0},
        "tags": ["work", "hourly_beats"],
    }


def _work_roster(c, world):
    from systems.workplace_npc import get_or_create_workplace_contact
    if not c.get("workplace_contact_ids"):
        get_or_create_workplace_contact(c, world, "colleague")
    roster = []
    for oid in c.get("workplace_contact_ids", []):
        other = world.get("characters", {}).get(oid)
        if not other:
            continue
        rel = c.get("relationships", {}).get(oid, {})
        roster.append({
            "id": oid,
            "name": other.get("name", "a coworker"),
            "role": other.get("role", "colleague"),
            "reputation": rel.get("workplace_reputation", 0.0),
            "dependency": rel.get("workplace_dependency", 0.0),
        })
    return roster


def request_shift_story(c, world, duration_minutes):
    """When a shift starts: ask the background worker for its hour-by-hour story, so it is ready when they come home. It used
    to be written on the return, on the tick thread -- the sim froze up to 3 s and the call was cut off (live, 2026-12-15)."""
    from systems import bg_llm
    from llm.work_shift_narration import beats_blocking
    hours = max(1, round(duration_minutes / 60))
    job_title = (c.get("job") or {}).get("title", "their job")
    roster = _work_roster(c, world)
    rolls = [roll_normalcy(_WORK_NORMALCY_WEIGHTS) for _ in range(hours)]
    key = f"shift:{c['id']}:{world.get('tick', 0)}"
    c["_shift_story"] = {"key": key, "hours": hours, "rolls": rolls, "roster": roster, "job_title": job_title}
    bg_llm.submit(key, beats_blocking, c.get("name", "Someone"), c["id"], hours, job_title, roster, rolls)


def _shift_beats(c, world, hours, job_title):
    """(beats, roster) for the shift that just ended: the story asked for when it started if it is in, else the plain
    hour-by-hour fallback. A shift that ran shorter or longer keeps the hours it has and fills the rest plainly."""
    from llm.work_shift_narration import _fallback_beats
    asked = c.pop("_shift_story", None) or {}
    beats, roster, rolls = None, asked.get("roster"), asked.get("rolls")
    if asked.get("key"):
        from systems import bg_llm
        ready, value = bg_llm.take(asked["key"])
        if ready and isinstance(value, list) and value:
            beats = value
    if roster is None:
        roster = _work_roster(c, world)
    rolls = list(rolls or [])[:hours]
    rolls += [roll_normalcy(_WORK_NORMALCY_WEIGHTS) for _ in range(hours - len(rolls))]
    plain = _fallback_beats(hours, job_title, rolls)
    if not beats:
        return plain, roster
    beats = [b for b in beats if isinstance(b, dict)][:hours]
    return beats + plain[len(beats):], roster


def _work_details(c, world, reason, normalcy):
    """Stage-1 detail generator for work. A situational hook is only
    included on notable/rare normalcy rolls -- a normal day gets none."""
    job = c.get("job") or {}
    details = {
        "reason": "work",
        "job_title": job.get("title", "their job"),
        "industry": job.get("industry"),
        "coworkers_present": _find_colleagues(c, world),
    }
    if normalcy != "normal":
        details["situational_hook"] = random.choice(_WORK_SITUATIONAL_HOOKS)
    return details


_DOCTOR_NORMALCY_WEIGHTS   = {"normal": 0.90, "notable": 0.09, "rare": 0.01}
_HOSPITAL_NORMALCY_WEIGHTS = {"normal": 0.55, "notable": 0.30, "rare": 0.15}
# Riskier than a routine hospital stay -- an operating table is where
# treatments[]' side_effects (including a "death" key, decision #9) can
# actually resolve, so "rare" gets weighted higher than any other category.
_SURGERY_NORMALCY_WEIGHTS  = {"normal": 0.45, "notable": 0.30, "rare": 0.25}
_PHARMACY_NORMALCY_WEIGHTS = {"normal": 0.92, "notable": 0.07, "rare": 0.01}
_MEDICAL_SITUATIONAL_HOOKS = {
    "doctor": [
        "the waiting room was unusually crowded",
        "the doctor ordered an extra test",
        "there was a mix-up with the appointment scheduling",
        "the doctor mentioned something unexpected",
    ],
    "hospital": [
        "the ER was busy when they arrived",
        "a complication came up during treatment",
        "the stay ran longer than expected",
        "a nurse or doctor took extra time to explain things",
    ],
    "hospital_treatment": [
        "the treatment took longer than expected",
        "a nurse checked in more than once to monitor progress",
        "there was a scheduling delay before the treatment began",
        "the care team adjusted the treatment plan partway through",
    ],
    "surgery": [
        "the surgery ran longer than the surgeon expected",
        "the anesthesia took a while to fully wear off afterward",
        "the surgical team explained the risks again beforehand",
        "recovery in the immediate aftermath was rockier than usual",
    ],
    "pharmacy": [
        "the pharmacy was out of the usual brand and had to substitute",
        "there was a short wait for the prescription to be filled",
        "the pharmacist gave an unusually detailed rundown of side effects",
    ],
}


def _medical_details(c, world, reason, normalcy):
    """
    Stage-1 detail generator for doctor/hospital visits. No real clinic or
    hospital identity data exists in this codebase -- company_templates
    isn't populated in this checked-out repo (process_return()'s own
    cost_range lookup already defends against that with a fallback range)
    -- so this stays grounded in what's actually tracked: which conditions
    are being treated and how severe things currently are.
    """
    from core.definitions import load_definitions
    from systems.health import compute_severity

    defs = load_definitions(world.get("sim_id", "default"))
    ph_templates = defs.get("physical_health_templates", {})

    conditions = [
        ph_templates.get(cond_key, {}).get("name", cond_key)
        for cond_key in c.get("physical_health", [])
    ]
    _, tier = compute_severity(c)

    details = {
        "reason": reason,
        "conditions_being_treated": conditions or ["a general checkup"],
        "severity_tier": tier,
    }
    if normalcy != "normal":
        details["situational_hook"] = random.choice(_MEDICAL_SITUATIONAL_HOOKS[reason])
    return details


# Higher variance than the other categories -- jail time has more inherent
# tension than a shopping trip, so "notable"/"rare" are rolled more often.
_JAIL_NORMALCY_WEIGHTS = {"normal": 0.70, "notable": 0.22, "rare": 0.08}
_JAIL_SITUATIONAL_HOOKS = [
    "got into a tense confrontation with another inmate",
    "made an unlikely ally among the other inmates",
    "had a rough encounter with a guard",
    "spent time in solitary for a rule violation",
    "helped someone out and earned a bit of respect",
    "kept mostly to themselves and stayed out of trouble",
]


def _in_jail(c):
    """How they carry themselves in there: by temper and nature."""
    t = {str(x).lower() for x in (c.get("traits") or []) + (c.get("personality_traits") or [])}
    anger = float((c.get("impulse_state") or {}).get("anger_pressure") or 0)
    if anger >= 0.6 or t & {"aggressive", "hot_headed", "hotheaded", "violent"}:
        return _JAIL_SITUATIONAL_HOOKS[3 if anger >= 0.8 else 0]
    if t & {"rebellious", "defiant", "stubborn"}:
        return _JAIL_SITUATIONAL_HOOKS[2]
    if t & {"kind", "generous", "helpful", "empathetic", "compassionate"}:
        return _JAIL_SITUATIONAL_HOOKS[4]
    if t & {"outgoing", "extroverted", "charming", "charismatic", "friendly"}:
        return _JAIL_SITUATIONAL_HOOKS[1]
    return _JAIL_SITUATIONAL_HOOKS[5]


def _find_fellow_inmates(c, world, limit=2):
    """Best-effort 'who else is in jail right now' proxy -- there is no real
    jail/facility model in this codebase (c["legal"] tracks only status/
    jail_until/record, no location or inmate roster)."""
    pool = [
        oc for oc in world.get("characters", {}).values()
        if oc.get("id") != c.get("id") and oc.get("legal", {}).get("status") == "jailed"
    ]
    random.shuffle(pool)
    return [oc.get("name", "another inmate") for oc in pool[:limit]]


def _jail_details(c, world, reason, normalcy):
    """Stage-1 detail generator for jail. Crime comes from the most recent
    legal.record entry -- schedule_trial()/process_trials() append to it at
    the exact moment this sentence was handed down, so the last entry is
    always this stint's crime."""
    record = c.get("legal", {}).get("record", [])
    crime = record[-1]["crime"] if record else "an offense"
    details = {
        "reason": "jail",
        "crime": crime,
        "fellow_inmates": _find_fellow_inmates(c, world),
    }
    if normalcy != "normal":
        details["situational_hook"] = _in_jail(c)
    return details


# Social events are more eventful than a routine errand -- gatherings are
# where drama/chemistry/conflict actually happens -- so this skews closer
# to jail's variance than the errand categories.
_SOCIAL_EVENT_NORMALCY_WEIGHTS = {"normal": 0.60, "notable": 0.28, "rare": 0.12}
_SOCIAL_EVENT_SITUATIONAL_HOOKS = [
    "had a great conversation with someone new",
    "there was some tension between two attendees",
    "ran into someone unexpected",
    "the event ran later than planned",
    "something about the venue or setup went wrong",
    "made a real connection with someone there",
]


def _social_event_details(c, world, reason, normalcy):
    """
    Stage-1 detail generator for social events. reason is
    f"event:{project_id}" (see systems/social_projects.py::attend_project)
    -- unlike every other off-grid category, real project data (title,
    type, location, who else is attending) already exists there, so this
    is mostly a matter of reading it rather than building a proxy.
    """
    project_id = reason.split(":", 1)[1] if ":" in reason else None
    project = world.get("social_projects", {}).get(project_id) if project_id else None
    if not project:
        return {"reason": "social_event", "title": "a social event"}

    chars = world.get("characters", {})
    other_attendees = [
        chars[cid].get("name", "someone")
        for cid in project.get("participant_ids", [])
        if cid != c.get("id") and cid in chars
    ]

    details = {
        "reason": "social_event",
        "title": project.get("title", "a social event"),
        "category": project.get("project_type", "other"),
        "location": project.get("location") or "somewhere",
        "description": project.get("description", ""),
        "other_attendees": other_attendees[:4],
    }
    if normalcy != "normal":
        details["situational_hook"] = random.choice(_SOCIAL_EVENT_SITUATIONAL_HOOKS)
    return details


# Not a literal off_grid_reason key like the others -- reason for events is
# dynamic (f"event:{event_id}"), matched by prefix in process_return() and
# bucketed under this one stable category name so continuity accumulates
# across every event attended, rather than each unique event id getting
# its own single-use, never-reused memory bucket.
_SOCIAL_EVENT_NARRATOR = (_social_event_details, _SOCIAL_EVENT_NORMALCY_WEIGHTS)


_NARRATOR_CATEGORIES = {
    "shopping":   (_shopping_leisure_details, _ERRANDS_NORMALCY_WEIGHTS),
    "leisure":    (_shopping_leisure_details, _ERRANDS_NORMALCY_WEIGHTS),
    "gym":        (_shopping_leisure_details, _ERRANDS_NORMALCY_WEIGHTS),
    "cafe":       (_shopping_leisure_details, _ERRANDS_NORMALCY_WEIGHTS),
    "work":       (_work_details,             _WORK_NORMALCY_WEIGHTS),
    "doctor":     (_medical_details,          _DOCTOR_NORMALCY_WEIGHTS),
    "hospital":   (_medical_details,          _HOSPITAL_NORMALCY_WEIGHTS),
    "hospital_treatment": (_medical_details,  _HOSPITAL_NORMALCY_WEIGHTS),
    "surgery":    (_medical_details,          _SURGERY_NORMALCY_WEIGHTS),
    "pharmacy":   (_medical_details,          _PHARMACY_NORMALCY_WEIGHTS),
    "jail":       (_jail_details,             _JAIL_NORMALCY_WEIGHTS),
}


# ── Private event catalogue ────────────────────────────────────────────────
# Each entry: (tag_or_trait, activity_key, description_template, fear_tag)
# triggered when character has the matching behavior_tag or trait
_VICE_EVENTS = [
    ("heavy_drinker",  "drink_heavily",  "drank more than intended",         "drinking"),
    ("drug_user",      "use_drugs",      "used drugs while away",            "drugs"),
    ("party_animal",   "party_late",     "stayed out partying much later than planned", "partying"),
    ("gambler",        "gamble",         "gambled and lost money",           "gambling"),
    ("smoker",         "smoke",          "smoked, something they try to hide","smoking"),
    ("troublemaker",   "illegal_activity","got into trouble with the wrong crowd","trouble"),
    ("reckless",       "street_race",    "did something reckless they'd rather not mention","reckless"),
]

# Objectionable activities that can happen based on off-grid reason alone
_REASON_VICE_CHANCE = {
    "leisure":   [("drink_alcohol", "had a drink or two",          "drinking",  0.12)],
    "gym":       [],
    "cafe":      [("smoke",         "had a smoke outside",         "smoking",   0.08)],
    "shopping":  [("gamble",        "stopped by and gambled a bit","gambling",  0.05)],
    "work":      [("drink_alcohol", "had drinks with coworkers",   "drinking",  0.07)],
    "outing":    [("drink_alcohol", "had a drink",                 "drinking",  0.10),
                  ("party_late",    "stayed out far later than usual","partying",0.06)],
}


def _get_household_authorities(c, world):
    """Return characters in the same household who have authority over c."""
    hid   = c.get("household_id")
    if not hid:
        return []
    chars  = world.get("characters", {})
    result = []
    for oc in chars.values():
        if oc["id"] == c["id"] or oc.get("household_id") != hid:
            continue
        rel = oc.get("relationships", {}).get(c["id"], {})
        if rel.get("authority_over"):
            result.append(oc)
        elif any(l in rel.get("labels", []) for l in ("parent", "guardian", "spouse", "partner")):
            result.append(oc)
    return result


def _would_fear_discovery(c, world, activity_key, description):
    """
    True if the character has reason to fear a household member learning
    about this activity. Uses same sensitivity logic as excuses.py.
    """
    try:
        from systems.excuses import _authority_disapproves_of_activity
    except ImportError:
        return activity_key in {
            "drink_heavily", "use_drugs", "gamble", "illegal_activity",
            "street_race", "party_late", "smoke",
        }

    authorities = _get_household_authorities(c, world)
    if not authorities:
        return False

    # Minors always fear drinking/drugs being discovered
    age = c.get("age", 25)
    if age < 21 and activity_key in ("drink_alcohol", "drink_heavily", "use_drugs", "smoke", "party_late"):
        return True

    # Check if any authority would object to this activity
    for auth in authorities:
        if _authority_disapproves_of_activity(auth, activity_key, world):
            return True

    return False


def _private_story(c, world, reason):
    """
    Generate the hidden/secret portion of an off-grid story.
    Returns a list of private event dicts, or [] if nothing to hide.
    """
    traits  = set(c.get("traits", []) + c.get("personality_traits", []) + c.get("behavior_tags", []))
    events  = []

    # 1. Vice-driven events — character's known habits that may surface during outing
    for (tag, activity, desc, fear_tag) in _VICE_EVENTS:
        if tag not in traits:
            continue
        prob = 0.45 if tag in ("heavy_drinker", "drug_user") else 0.30
        prob *= 0.5 + float(c.get("stress") or 0) / 80           # more on a bad day
        if not builds(c, f"vice:{activity}", prob):
            continue
        if not _would_fear_discovery(c, world, activity, desc):
            continue
        events.append({
            "activity":    activity,
            "description": desc,
            "fear_tag":    fear_tag,
            "source":      "vice",
        })

    # 2. Reason-contextual events — situational temptations based on trip type
    for (activity, desc, fear_tag, base_prob) in _REASON_VICE_CHANCE.get(reason, []):
        if not builds(c, f"tempted:{activity}", base_prob * (0.5 + float(c.get("stress") or 0) / 80)):
            continue
        if not _would_fear_discovery(c, world, activity, desc):
            continue
        if any(e["activity"] == activity for e in events):
            continue  # avoid duplicates
        events.append({
            "activity":    activity,
            "description": desc,
            "fear_tag":    fear_tag,
            "source":      "context",
        })

    # 3. Secret relationship meetings
    for s in c.get("secrets", []):
        if s.get("category") not in ("affair", "forbidden_relationship", "crush_secret"):
            continue
        target_id = s.get("about_character_id") or s.get("target_id")
        if not target_id:
            continue
        target = world.get("characters", {}).get(target_id)
        if not target:
            continue
        if not builds(c, f"meets:{target_id}", 0.35):
            continue
        events.append({
            "activity":    "secret_meeting",
            "description": f"met secretly with {target.get('name', 'someone')}",
            "fear_tag":    "secret_relationship",
            "target_id":   target_id,
            "secret_id":   s["id"],
            "source":      "secret",
        })
        break  # one secret meeting per outing

    # 4. Forbidden venue visit
    if reason in ("leisure", "outing") and builds(c, "goes_where_not_allowed", 0.15 * (2 if traits & {"rebellious", "reckless", "defiant"} else 0.5)):
        for loc_type in c.get("disliked_location_types", []):
            if loc_type in ("bar", "club", "casino"):
                if not any(e["fear_tag"] in ("partying", "drinking") for e in events):
                    if _would_fear_discovery(c, world, "party_late", "visited a restricted venue"):
                        events.append({
                            "activity":    "visit_forbidden_venue",
                            "description": f"went to a {loc_type} without permission",
                            "fear_tag":    "forbidden_venue",
                            "source":      "location",
                        })
                break

    return events


def _seed_lie_for_private_event(c, world, event):
    """
    Pre-seed an active lie so the LLM knows the character already has a cover
    story before anyone confronts them. Uses canonical active_lies schema.
    """
    activity = event.get("activity", "something")
    desc     = event.get("description", "something")
    reason   = c.get("off_grid_reason") or "outing"
    lie = {
        "id":            f"lie_{uuid.uuid4().hex[:6]}",
        "question_type": "what",
        "lie_text":      f"just had a normal {reason} trip",
        "actual_truth":  desc,
        "told_to":       [],   # not told to anyone yet — pre-seeded
        "tick":          world.get("tick", 0),
        "detected":      False,
        "source":        "offgrid_private",
        "activity":      activity,
    }
    c.setdefault("active_lies", []).append(lie)
    c["active_lies"] = c["active_lies"][-20:]
    return lie["id"]


# Reasons routed through a real physical trip (garage/car or bus stop --
# see travel.py) instead of vanishing instantly. jail/hospital are excluded:
# both already imply involuntary transport (police custody / ambulance),
# so routing an incapacitated or arrested character through "walk to the
# garage and drive yourself" would be narratively wrong.
_TRAVEL_ELIGIBLE_REASONS = {
    "work", "shopping", "leisure", "gym", "cafe", "doctor", "pharmacy",
    "interview", "sign_contract", "driving_lesson", "driving_test", "performance_review",
    # "practice_driving" deliberately excluded -- the point of that trip is
    # the driving itself (a companion's car, off-screen), not travelling to
    # a destination, so it resolves via the plain immediate off-grid path.
}


# A trip that has just ended does not start again straight away: nobody goes to the gym twice in the same hour, or practises
# driving with the same companion a second time before the first has had any chance to sink in. Appointments and obligations
# that have their own state machines (work, school, medical, the licence pipeline, a stay with relatives, ...) are exempt.
DEFAULT_REPEAT_GAP_SECONDS = 2 * 3600
REPEAT_GAP_SECONDS = {"practice_driving": 20 * 3600}
REPEAT_EXEMPT = {
    "work", "school", "jail", "held_pending_trial", "hospital", "hospital_treatment", "surgery", "cps_care", "temporary_separation",
    "interview", "sign_contract", "driving_test", "driving_lesson", "credit_card_application", "account_setup", "loan_application", "performance_review",
    "attend_game", "play_local_match", "doctor", "pharmacy",
}


def _today(world):
    cal = world.get("calendar", {})
    return [cal.get("year"), cal.get("month"), cal.get("day")]


def same_as_last_trip_today(c, world, reason):
    """Is this the same kind of trip as the LAST one they took, and was that today? The gym straight after the gym, or a second
    shopping trip the same day, does not make sense."""
    last = c.get("_offgrid_last_trip") or {}
    return last.get("reason") == reason and list(last.get("day") or []) == _today(world)


def repeat_blocked(c, world, reason):
    """True when this trip makes no sense so soon after the last one: the same kind as the trip they last took, the same day, or
    the same kind that ended too recently (a gap per kind)."""
    if reason in REPEAT_EXEMPT or reason.startswith(("event:", "leisure:", "watch:")) or reason == "giving_ride":
        return False
    if same_as_last_trip_today(c, world, reason):
        return True
    last = (c.get("_offgrid_last") or {}).get(reason)
    return last is not None and world.get("tick", 0) - last < REPEAT_GAP_SECONDS.get(reason, DEFAULT_REPEAT_GAP_SECONDS)


YOUNG_ALONE_ALWAYS = 6       # under this age, never left home alone for an optional trip
YOUNG_ALONE_EVENING = 10     # under this age, not in the evening or at night


def young_left_alone(c, world):
    """The young dependents an optional trip would leave with no grown-up of theirs at home."""
    chars = world.get("characters") or {}
    hour = (world.get("calendar") or {}).get("hour", 12)
    evening = hour >= 18 or hour < 8
    out = []
    for cid in c.get("dependents") or []:
        k = chars.get(cid)
        if not k or k.get("alive") is False or k.get("off_grid") or k.get("_temp_caretaker"):
            continue
        try:
            age = float(k.get("age") or 99)
        except (TypeError, ValueError):
            continue
        if not (age < YOUNG_ALONE_ALWAYS or (evening and age < YOUNG_ALONE_EVENING)):
            continue
        hh = (world.get("households") or {}).get(k.get("household_id")) or {}
        minder = any(m != c["id"] and (chars.get(m) or {}).get("age_group") in ("adult", "elderly")
                     and not (chars.get(m) or {}).get("off_grid")
                     and (chars.get(m) or {}).get("building_id") == k.get("building_id")
                     for m in hh.get("members") or [])
        if not minder:
            out.append(k)
    return out


def send_offgrid(c, world, reason, duration_minutes):
    """duration_minutes: how long this trip should take, in minutes (see
    _minutes_to_ticks/MAX_OFFGRID_MINUTES above) -- converted to ticks and
    capped at the single lowest-level function that actually sets
    return_tick (_send_offgrid_immediate), so every call site here just
    authors a plausible real-world duration and doesn't need to think about
    ticks at all.

    Live bug report: the old MAX_OFFGRID_TRIPS_PER_DAY counter treated a
    scheduled work trip exactly the same as a shopping/leisure/gym trip --
    whichever fired first each day could silently lock the others out for
    the rest of the day, work included, with zero tracking of the miss.
    Per user request, that flat daily cap is gone entirely; in its place,
    every trip now costs real fatigue/energy on return (see
    process_return()) which maybe_go_offgrid()'s own leisure-roll gate
    reads directly -- a tired character organically stops volunteering
    for another outing instead of being blocked by an arbitrary counter,
    and work is never subject to this gate at all (see
    _work_block_starting_now())."""
    if c.get("off_grid") or c.get("legal", {}).get("status") == "jailed":
        return False
    if c.get("travel_state"):
        return False
    if repeat_blocked(c, world, reason):
        return False
    if reason in DISCRETIONARY_TRIPS and _would_miss_shift(c, world, duration_minutes):
        # Live (2026-12-07): Patrick went shopping for 71 minutes half an hour before his shift and missed work,
        # three days running.
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"You can't go {reason.replace('_', ' ')} now -- you'd miss your shift.")
        return False

    from systems import diplomacy                          # the centre closed off, a protest in the way
    shut = diplomacy.closed(world, reason)
    if shut:
        known = c.setdefault("cognition", {}).setdefault("staged_knowledge", [])
        if shut not in known:
            known.append(shut)
        return False
    duration_minutes += 2 * diplomacy.delay_minutes(world, reason)

    left = young_left_alone(c, world) if (reason.split(":")[0] in DISCRETIONARY_TRIPS
                                         or reason.startswith(("leisure:", "watch:"))) else []
    if left:
        # Live 2026-12-11: both Carters were out at 22:40 (shopping, a leisure trip), leaving Christopher (9) and
        # Alexander (6) home alone -- he ended up planning dinner with the neighbour. An optional trip waits.
        names = " and ".join((k.get("name") or "the kids").split(" ")[0] for k in left)
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"You can't go {reason.split(':')[-1].replace('_', ' ')} now -- {names} would be home alone. "
            f"Wait until someone's home to watch them, or arrange a sitter.")
        return False

    # Real check, every departure reason included (work shifts too, per
    # the user's explicit ask) -- see systems/childcare_arrangement.py.
    # Purely a side-effecting attempt, never blocks/delays this trip.
    from systems.childcare_arrangement import maybe_arrange_childcare_before_departure
    maybe_arrange_childcare_before_departure(c, world, reason)

    from systems.making_room import remember               # what they're dropping for it, to pick up again later
    remember(c, world)

    # Dressed for where they're going -- or a quick change at the door (systems/outfits.py)
    from systems.outfits import on_departure
    on_departure(c, world, reason)

    # Getting there and back is part of the trip (simulations/<sim>/offgrid_activities.json's distance_km): an errand or an
    # appointment takes its travel time on top. A leisure session's plan already holds its travel (systems/leisure.py).
    c.pop("_trip_travel", None)
    from systems import offgrid_roster
    if reason.startswith(("leisure:", "watch:")):
        trip = c.get("_leisure_trip") or {}
        c["_trip_travel"] = {"minutes": trip.get("travel_minutes") or 0, "km": trip.get("distance_km"), "included": True}
    elif offgrid_roster.kind_of(reason) in ("errand", "appointment"):
        km = offgrid_roster.distance_for(c, reason)
        travel = offgrid_roster.travel_minutes(km)
        if travel:
            c["_trip_travel"] = {"minutes": travel, "km": km, "included": False}
            duration_minutes = duration_minutes + 2 * travel

    if reason.startswith(("leisure:", "watch:")) or reason == "giving_ride":
        return _send_offgrid_immediate(c, world, reason, duration_minutes)

    if reason in _TRAVEL_ELIGIBLE_REASONS or reason.startswith("event:"):
        from systems.travel import begin_travel
        return begin_travel(c, world, reason, duration_minutes)

    return _send_offgrid_immediate(c, world, reason, duration_minutes)


def send_offgrid_chain(c, world, stops):
    """Send a character off-grid through multiple stops in a row -- e.g. the
    bank, then the grocery store, then home -- without walking back in
    between each one. stops: a list of (reason, duration_minutes) pairs,
    run in order. Only the FIRST stop's physical trip (bus/car, see
    travel.py) is actually simulated; process_return() below chains
    straight into each subsequent stop's own off-grid clock the moment the
    previous one's story resolves (skipping the "go home" leg), and only
    does the real drive/bus-ride home once every stop is done."""
    if not stops:
        return False
    first_reason, first_minutes = stops[0]
    if not send_offgrid(c, world, first_reason, first_minutes):
        return False
    c["offgrid_queue"] = list(stops[1:])
    return True


def _send_offgrid_immediate(c, world, reason, duration_minutes):
    if c.get("off_grid") or c.get("legal", {}).get("status") == "jailed":
        return False
    if reason not in _UNCAPPED_DURATION_REASONS and not reason.startswith(("leisure:", "watch:")):
        travel = (c.get("_trip_travel") or {})
        extra = 0 if travel.get("included") else 2 * (travel.get("minutes") or 0)
        duration_minutes = min(duration_minutes, MAX_OFFGRID_MINUTES + extra)
    # A live bug: this never cleared c["activity"], so a character who was
    # mid-activity (sleeping in their own bed, say) when something sent
    # them off-grid (most visibly: emergency.py's ambulance dispatch)
    # stayed frozen showing that activity forever -- update_agent() returns
    # immediately once off_grid is True (see brain/agent_loop.py), so
    # nothing was ever going to clear or progress it on its own. A
    # genuinely simultaneous "asleep in bed" + "away at the hospital" state
    # doesn't make sense regardless of reason, so this always clears it.
    try:                                                  # out of the house: the phone comes too (systems/phone.py)
        from systems.phone import take_phone_along
        take_phone_along(c, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[offgrid] phone: {exc!r}")
    try:                                                  # what they were using is free (a tap, a chair, the toilet)
        from systems.occupancy import release_anchor
        release_anchor(c, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[offgrid] release: {exc!r}")
    c["activity"]      = None
    c["off_grid"]      = True
    c["off_grid_reason"] = reason
    c["return_tick"]   = world["tick"] + _minutes_to_ticks(duration_minutes)
    from core.event_bus import emit
    emit("character.offgrid", {"character_id": c["id"], "reason": reason})
    # Stashed so process_return() can charge a real fatigue/energy cost
    # scaled by how long the trip actually took (see Confirmed Decision
    # #8) -- this is the single lowest-level function every off-grid
    # reason eventually funnels through, travel-based or immediate.
    c["_offgrid_departure_tick"] = world["tick"]
    c["off_grid_detail"] = trip_detail(world, world["tick"], c["return_tick"])
    if reason == "work":
        try:
            request_shift_story(c, world, duration_minutes)
        except Exception as exc:                          # noqa: BLE001
            print(f"[offgrid] shift story: {exc!r}")

    # Per the user's explicit ask: commit a real memory of leaving --
    # where and for how long -- tagged with a trip id that process_return
    # ()'s own arrival-summary memory reuses, so memory_consolidation.py
    # can later recognize the two as one trip and merge them instead of
    # keeping two separate half-stories about the same outing.
    trip_id = f"trip_{uuid.uuid4().hex[:8]}"
    c["_offgrid_trip_id"] = trip_id
    reason_label = reason.replace("_", " ")
    store_memory(
        c, f"You left for {reason_label}, planning to be gone about {duration_minutes:.0f} minutes.",
        importance=0.2, tags=["offgrid_departure", f"trip:{trip_id}"],
        kind="offgrid_departure", tick=world["tick"], aggregate=True,
    )
    world.setdefault("offmap", []).append({
        "character_id": c["id"], "reason": reason, "return_tick": c["return_tick"],
    })
    # Live bug report: this never marked the character dirty, so a client
    # already tracking their model (main.js's sims[id]) never received the
    # off_grid:True update and kept rendering them frozen, visible, at
    # their pre-trip position -- confirmed live for an ambulance-dispatched
    # patient, still shown standing on the map while the Inspector
    # correctly said "Off-grid: hospital". travel.py/transit.py already
    # mark dirty on their own car/bus departures; this path (used by
    # anything not going through begin_travel -- ambulance, jail, most
    # immediate off-grid reasons) never did.
    from sim_loop import _mark_dirty
    _mark_dirty(world, char_ids={c["id"]})
    return True


_ERRAND_CHAIN_POOL = ("shopping", "leisure", "gym", "cafe")


def _send_errand(c, world, reason, minutes):
    """Sends a single errand off-grid, with a modest chance of chaining one
    more short stop onto it (see send_offgrid_chain) -- e.g. "went shopping,
    then swung by a cafe" as one continuous trip instead of two separate
    round trips home in between."""
    stops = [(reason, minutes)]
    from systems.lt_needs import bored
    if builds(c, "one_more_stop", 0.5 * bored(c)):
        extra = taste(c, f"stop:{len(c.get('memories') or [])}", [r for r in _ERRAND_CHAIN_POOL if r != reason])
        stops.append((extra, random.randint(20, 45)))
    send_offgrid_chain(c, world, stops)


def _todays_schedule_blocks(c, world):
    from systems.dated_plans import todays_blocks
    return todays_blocks(c, world)          # a one-off plan (systems/dated_plans.py) only on its own date


def _work_block_starting_now(c, world):
    """True for a real, generous window (the block's whole first 10
    minutes) around THIS character's own scheduled work start time --
    live bug report: this used to be a hardcoded calendar minute_of_day
    check (480/490 -- a global 8:00am), completely independent of
    scheduling.py::generate_week_schedule()'s real, trait-influenced,
    per-character start time (a night owl's real start can be as late as
    noon; housemates are staggered ±1h) -- so anyone whose actual
    schedule didn't happen to start at 8am simply never went to work at
    all. Falls back to the old global 8am check when a character has no
    generated schedule yet, so this isn't a regression for anyone
    schedule.py hasn't run for."""
    now_minute = world.get("calendar", {}).get("minute_of_day", -1)
    blocks = _todays_schedule_blocks(c, world)
    if not blocks:
        return now_minute in (480, 490)
    work_block = next((b for b in blocks if b["activity"] == "work"), None)
    if not work_block:
        return False
    start_minute = int(work_block["start"][:2]) * 60
    return start_minute <= now_minute < start_minute + 10


def _work_block_open(c, world):
    """Between the start and the end of today's work block (a late start can still set off, but never after the shift is over)."""
    now_minute = world.get("calendar", {}).get("minute_of_day", -1)
    block = next((b for b in _todays_schedule_blocks(c, world) if b.get("activity") == "work"), None)
    return bool(block) and int(block["start"][:2]) * 60 <= now_minute < int(block["end"][:2]) * 60


def go_to_work(c, world):
    """Set off for today's shift: off-grid for the work block. The one way a character goes to work --
    the schedule's dispatch in maybe_go_offgrid() and a model that still asks for "work"
    (systems/action_router.py) both come here. True if they left. Only an employed character, during
    their work block."""
    if not c.get("employed") or not _work_block_open(c, world):
        return False
    from systems import work_attendance
    if work_attendance.called_in(c, world, "work"):
        return False                                  # called in sick / to look after someone: staying home today
    # Per the user's explicit ask: a job whose template defines an
    # optional work_uniform (slot -> item template id) gets worn for
    # the trip -- restored back to whatever they had on before, on
    # return (see process_return()'s "work" branch below). A no-op
    # for the vast majority of jobs, which define no work_uniform.
    job_template = (world.get("definitions", {}) or {}).get("job_templates", {}).get(c.get("job_template_id"))
    from systems.clothing import equip_work_uniform
    equip_work_uniform(c, world, job_template)
    if send_offgrid(c, world, "work", 8 * 60):
        from systems import lateness
        lateness.departed(c, world, "work")
        block = next((b for b in _todays_schedule_blocks(c, world) if b.get("activity") == "work"), None)
        if block:
            work_attendance.note_departure(c, world, int(block["start"][:2]) * 60 + int(block["start"][3:5]))
        return True
    return False


def _day_key(world):
    cal = world.get("calendar", {})
    return (cal.get("year"), cal.get("month"), cal.get("day"))


FATIGUE_FREE_AFTER_AWAY_SECONDS = 14 * 3600
MEAL_AFTER_AWAY_SECONDS = 3 * 3600      # away at least this long: they ate and drank while out
MEAL_HUNGER_RELIEF_PER_HOUR = 9.0
MEAL_MAX_HUNGER_RELIEF = 60.0
SCHOOL_LATE_WINDOW_MINUTES = 60          # a child can still be sent to school this long after the bell
SCHOOL_LAST_DEPARTURE_BEFORE_END = 30    # ... but never in the last half hour of the school day


def _school_block(c, world):
    return next((b for b in _todays_schedule_blocks(c, world) if b.get("activity") == "school"), None)


def school_starting_now(c, world):
    """True for a child with a school, on a school day, from the bell to an hour after it, who has not been sent today.
    (The child's `_school_day` is stamped when they leave, so it is once a day.)"""
    if (c.get("age") or 99) >= 18 or not c.get("current_school") or c.get("off_grid"):
        return False
    block = _school_block(c, world)
    if not block or c.get("_school_day") == _day_key(world):
        return False
    from systems import work_attendance
    if work_attendance.called_in(c, world, "school"):
        return False                                  # too unwell for school today
    now_minute = world.get("calendar", {}).get("minute_of_day", -1)
    start, end = int(block["start"][:2]) * 60, int(block["end"][:2]) * 60
    return start <= now_minute < min(start + SCHOOL_LATE_WINDOW_MINUTES, end - SCHOOL_LAST_DEPARTURE_BEFORE_END)


def send_to_school(c, world):
    """The child leaves for school and is gone until the school day ends. Their parents' "get the kids to school" is done."""
    block = _school_block(c, world)
    now_minute = world.get("calendar", {}).get("minute_of_day", 0)
    minutes = max(30, int(block["end"][:2]) * 60 - now_minute)
    if not send_offgrid(c, world, "school", minutes):
        return False
    c["_school_day"] = _day_key(world)
    from systems.expectations import satisfy_expectation
    chars = world.get("characters", {})
    for parent_id in ((world.get("households") or {}).get(c.get("household_id")) or {}).get("members", []):
        parent = chars.get(parent_id)
        # only a parent who is actually there got them off to school
        if parent and parent["id"] != c["id"] and (parent.get("age") or 0) >= 18 and not parent.get("off_grid"):
            try:
                satisfy_expectation(parent, "get_kids_to_school", world)
            except Exception:
                pass
    return True


def school_run_pending(c, world):
    """True for a grown-up of a household where a school child has not yet left for school today and the school run is about to
    happen (from two hours before the bell until the late window closes): the grown-ups stay home for it rather than going
    out for leisure, a coffee or a workout."""
    if (c.get("age") or 0) < 18:
        return False
    household = (world.get("households") or {}).get(c.get("household_id")) or {}
    chars = world.get("characters", {})
    now_minute = world.get("calendar", {}).get("minute_of_day", -1)
    for mid in household.get("members", []):
        kid = chars.get(mid)
        if not kid or kid["id"] == c["id"] or (kid.get("age") or 99) >= 18 or not kid.get("current_school") or kid.get("off_grid"):
            continue
        block = _school_block(kid, world)
        if not block or kid.get("_school_day") == _day_key(world):
            continue
        start = int(block["start"][:2]) * 60
        if start - 120 <= now_minute < start + SCHOOL_LATE_WINDOW_MINUTES:
            return True
    return False


def trip_detail(world, started_tick, return_tick):
    """When they left and when they are due back, as clock times (the inspector shows them next to the countdown)."""
    from systems.offgrid_summary import _clock
    now = world.get("tick", started_tick)
    return {"started_tick": started_tick, "started_clock": _clock(world, started_tick, now), "returns_clock": _clock(world, return_tick, now)}


def backfill_detail(c, world):
    """A character already away when this was added: work out when they left and are due back, and for a separation what the
    fight was (from their own memory of it)."""
    if not c.get("off_grid") or (c.get("off_grid_detail") or {}).get("started_clock"):
        return False
    started = c.get("_offgrid_departure_tick")
    if started is None or not c.get("return_tick"):
        return False
    detail = dict(c.get("off_grid_detail") or {}, **trip_detail(world, started, c["return_tick"]))
    if c.get("off_grid_reason") == "temporary_separation" and not detail.get("why"):
        from systems.temporary_separation import explain
        fight = next((m for m in reversed(c.get("memories") or []) if m.get("conflict_outcome") or str(m.get("text", "")).startswith("Had a real fight that ended in")), None)
        outcome = None
        if fight:
            text = fight["text"]
            outcome = fight.get("conflict_outcome") or next((k for k, w in (("storm_off", "storm"), ("cold_shoulder", "cold"), ("physical_resolved", "physical"), ("suppressed", "suppress")) if w in text), None)
        detail.update(explain(world, c, {"with_ids": list((fight or {}).get("people") or []), "outcome": outcome, "topic": (fight or {}).get("fight_topic")}))
        if not fight:
            detail["why"] = "a falling-out at home (the cause was not recorded)"
    c["off_grid_detail"] = detail
    return True


def _separation_story(c, world, elapsed):
    detail = c.get("off_grid_detail") or {}
    days = max(1, round(elapsed / 86400.0)) if elapsed else 0
    spent = f"{days} day{'s' if days != 1 else ''}" if days else "a while"
    why = detail.get("why") or "everything that had happened at home"
    where = detail.get("where") or "with family or friends somewhere else"
    return {
        "id": f"story_{uuid.uuid4().hex[:6]}",
        "summary": f"{c['name']} stayed away from home for {spent}, {where}, after {why}.",
        "emotion": "sad", "impact": {"stress": -4, "temp": 0}, "tags": ["temporary_separation"],
    }


def _school_story(c, world):
    from systems.age_rules import grade_label
    school = ((world.get("definitions") or {}).get("school_templates") or {}).get(c.get("current_school") or "") or {}
    grade = c.get("school_grade")
    where = school.get("name", "school")
    return {
        "id": f"story_{uuid.uuid4().hex[:6]}",
        "summary": f"{c['name']} spent the day at {where}" + (f" in {grade_label(grade)}." if grade is not None else "."),
        "emotion": "calm", "impact": {"stress": 0, "temp": 0}, "tags": ["school"],
    }


def _work_block_active_or_imminent(c, world):
    """Used to gate LEISURE, not work itself -- true while a work or
    contract-commitment block is currently active or starts within the
    next hour, so a leisure/shopping/gym/cafe roll can't fire during (or
    right before) time the character is actually supposed to be
    working."""
    now_minute = world.get("calendar", {}).get("minute_of_day", -1)
    for b in _todays_schedule_blocks(c, world):
        if b["activity"] != "work" and b.get("source") != "contract":
            continue
        start_minute = int(b["start"][:2]) * 60
        end_minute = int(b["end"][:2]) * 60
        if start_minute - 60 <= now_minute < end_minute:
            return True
    return False


GROCERY_TRIP_MINUTES = 45
HUNGRY_ENOUGH_TO_SHOP = 50

# Trips that are a choice, not an obligation: never taken when they would run into today's shift (send_offgrid).
DISCRETIONARY_TRIPS = {"shopping", "leisure", "outing", "cafe", "gym", "mall", "park", "visit", "errand", "bank",
                       "spa", "salon", "barbershop", "cinema", "bar", "restaurant", "practice_driving"}
SHIFT_MARGIN_MIN = 15
LATE_WINDOW_FRACTION = 0.5     # a missed shift start can still be made up to this far into the shift


def worked_today(c, world):
    nd = (c.get("expectations") or {}).get("go_to_work") or {}
    return bool(nd.get("satisfied_this_period")) or c.get("off_grid_reason") == "work"


def _would_miss_shift(c, world, minutes):
    """The trip would still be going at the start of today's work block (or during it), and they haven't worked today."""
    if not c.get("employed") or worked_today(c, world) or _called_in(c, world):
        return False
    now = world.get("calendar", {}).get("minute_of_day", -1)
    back = now + int(minutes or 0) + SHIFT_MARGIN_MIN
    for b in _todays_schedule_blocks(c, world):
        if b["activity"] != "work" and b.get("source") != "contract":
            continue
        start, end = int(b["start"][:2]) * 60 + int(b["start"][3:5]), int(b["end"][:2]) * 60 + int(b["end"][3:5])
        if now < end and back > start:
            return True
    return False


def _called_in(c, world):
    from systems import work_attendance
    return work_attendance.called_in(c, world, "work")


def late_for_shift(c, world):
    """Their shift started without them (they were out, asleep, busy) and they're free now, early enough in it to
    still go: go late. Before, a missed start was a missed day -- nobody ever set off for work late."""
    if not c.get("employed") or worked_today(c, world) or _called_in(c, world):
        return False
    now = world.get("calendar", {}).get("minute_of_day", -1)
    block = next((b for b in _todays_schedule_blocks(c, world) if b.get("activity") == "work"), None)
    if not block:
        return False
    start, end = int(block["start"][:2]) * 60, int(block["end"][:2]) * 60
    return start + 10 <= now < start + (end - start) * LATE_WINDOW_FRACTION


def _fatigue_too_high_to_go_out(c):
    return _leisure_fatigue_multiplier(c) <= 0


def needs_groceries(c, world):
    """A grown-up who is hungry, in a household whose larder cannot feed it, and nobody from the household is already out shopping.
    Deterministic: the same situation always sends the same person (the household's first hungry grown-up)."""
    from systems.household_pantry import food_units
    if (c.get("age") or 0) < 18 or ((c.get("body") or {}).get("hunger", 0) or 0) < HUNGRY_ENOUGH_TO_SHOP:
        return False
    household = (world.get("households") or {}).get(c.get("household_id"))
    if not household:
        return False
    if (household.get("_shopping_until") or 0) > world.get("tick", 0):
        return False
    from systems import cookware
    members = max(1, len(household.get("members", [])))
    if food_units(household) >= max(2, members) and cookware.feasible_recipes(household, min(members, 2)):
        return False
    chars = world.get("characters", {})
    hungry_adults = sorted((chars[m] for m in household.get("members", []) if m in chars and (chars[m].get("age") or 0) >= 18
                            and not chars[m].get("off_grid") and ((chars[m].get("body") or {}).get("hunger", 0) or 0) >= HUNGRY_ENOUGH_TO_SHOP),
                           key=lambda p: p["id"])
    return bool(hungry_adults) and hungry_adults[0]["id"] == c["id"]


def _list_is_due(c, world):
    """Their shopping list sends them out: once a day at most, nobody else from home at the shops already, and awake with nothing on."""
    household = (world.get("households") or {}).get(c.get("household_id")) or {}
    if (household.get("_shopping_until") or 0) > world.get("tick", 0) or not c.get("building_id"):
        return False
    act = c.get("activity") or {}
    if act and not act.get("filler"):                     # in the middle of something
        return False
    if same_as_last_trip_today(c, world, "shopping") or repeat_blocked(c, world, "shopping"):
        return False
    from systems.wants import due
    return due(c, world)


def _leisure_fatigue_multiplier(c):
    """0-1 multiplier on leisure-trip likelihood -- replaces the old flat
    MAX_OFFGRID_TRIPS_PER_DAY counter (removed from send_offgrid()) with
    something that actually reads as "too tired to go out again so
    soon", fed directly by the real fatigue/energy cost process_return()
    now charges per trip."""
    body = c.get("body", {})
    fatigue = body.get("fatigue", 20.0)   # 0=rested, 100=exhausted
    energy  = body.get("energy", 70.0)    # 0=depleted, 100=full
    if fatigue >= 80 or energy <= 20:
        return 0.0
    return max(0.0, min(1.0, 1 - fatigue / 80)) * max(0.0, min(1.0, energy / 70))


# Confirmed live bug: no time-of-day gate existed for these abstract
# errand trips at all -- pure random-roll every tick, same odds at 4am
# as at 2pm. These reasons never bind to a specific real business
# instance (confirmed: no company_template ever gets looked up for a
# "shopping"/"gym"/"cafe" trip, just flavor text describing where they
# went), so these are sensible TYPICAL-hours windows rather than any one
# store's real opening_hours -- "shopping"'s matches the one real
# business-hours data point that does exist in this codebase
# (company_templates.convenience_store: 6-23) for consistency.
_ERRAND_HOURS = {
    "shopping": (6, 23),
    "gym":      (5, 23),
    "cafe":     (6, 22),
    "leisure":  (8, 24),   # daytime leisure only -- a "night out" (bars/
                            # clubs, rolled separately below) bypasses
                            # this, since those are legitimately open late.
}


def _errand_hours_ok(reason, world):
    window = _ERRAND_HOURS.get(reason)
    if not window:
        return True
    hour = world.get("calendar", {}).get("hour")
    if hour is None:
        return True
    open_h, close_h = window
    if close_h > 24:
        return hour >= open_h or hour < (close_h - 24)
    return open_h <= hour < close_h


def notice_missed_shift(c, world):
    """Past the point where they could still go late and they haven't worked today: they KNOW they missed it, why, and
    that work will want an explanation -- an intention to call in with an excuse (or the truth). Once a day."""
    if not c.get("employed") or worked_today(c, world) or _called_in(c, world):
        return False
    cal = world.get("calendar", {})
    day = (cal.get("year"), cal.get("month"), cal.get("day"))
    if c.get("_shift_missed_day") == list(day) or c.get("_shift_missed_day") == day:
        return False
    now = cal.get("minute_of_day", -1)
    block = next((b for b in _todays_schedule_blocks(c, world) if b.get("activity") == "work"), None)
    if not block:
        return False
    start, end = int(block["start"][:2]) * 60, int(block["end"][:2]) * 60
    if now < start + (end - start) * LATE_WINDOW_FRACTION:
        return False
    c["_shift_missed_day"] = list(day)
    act = (c.get("activity") or {}).get("type")
    if c.get("off_grid"):
        why = f"you were out ({(c.get('off_grid_reason') or 'away').replace('_', ' ')})"
    elif act == "sleep":
        why = "you overslept"
    elif c.get("_last_work_miss_reason"):          # snapshotted at the shift's start (brain/agent_loop.py), today's
        why = c.pop("_last_work_miss_reason")
    elif act:
        why = f"you got caught up {act.replace('_', ' ')}"
    else:
        why = "you lost track of time"
    # (it was stored back here, so the first day's reason -- "you got caught up eat meal" -- was given for every miss after)
    absences = c.setdefault("work_absences", [])
    absences.append({"tick": world.get("tick", 0), "why": why})
    del absences[:-10]
    recent = len([a for a in absences if world.get("tick", 0) - a["tick"] < 7 * 86400])
    worry = " That's the third time this week -- your job could be on the line." if recent >= 3 else ""
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"You missed work today -- {why}.{worry} Your boss will want to know why.")
    from brain.intentions import add_intention
    add_intention(c, {"type": "explain_absence", "category": "work", "priority": 55 + 10 * min(2, recent - 1),
                      "source": "offgrid", "reason": f"You missed your shift today ({why}). Call or message your boss "
                                                      f"and explain -- the truth, or an excuse."})
    from systems import work_attendance                  # the ledger; two in a row and the boss calls
    work_attendance.note_no_show(c, world, why, minutes=end - start)
    try:
        from brain.memory import store_memory
        store_memory(c, f"I missed work today: {why}.", importance=0.5, tags=["work", "missed_work"],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    return True


def maybe_go_offgrid(c, world):
    notice_missed_shift(c, world)
    # Confirmed live bug (real player report): this had no guard against
    # a character currently asleep at all -- a routine leisure/shopping
    # roll (or even the work-dispatch check right below) could pull
    # someone out of a full, scheduled night's sleep to go "shopping" at
    # 4am. Per the user's explicit ask, sleep is only ever legitimately
    # interrupted by a real physical urgency (bladder/bowels -- see
    # brain/agent_loop.py's sleep-specific urgent-need handling), being
    # woken by someone, or noise -- never a routine, discretionary trip.
    if (c.get("activity") or {}).get("type") == "sleep":
        return

    # A lesson, a practice, a match or a gig -- theirs, or someone's they're going to watch (systems/leisure.py): planned
    # for this week, it's time to go.
    if not c.get("off_grid") and not c.get("conversation"):
        from systems import leisure
        block = leisure.due_block(c, world)
        if block:
            from brain.intentions import remove_intention
            remove_intention(c, "ask_for_ride")
            leisure.depart(c, world, block)
            return

    # Nor out for the evening when it is bedtime before a work or school day (systems/bedtime.py): a leisure outing or a
    # driving lesson at one in the morning. (A work shift is daytime, so this never blocks the dispatch of one.)
    from systems.bedtime import wants_bed
    if wants_bed(c, world):
        return

    if c.get("off_grid") or c.get("conversation"):
        return

    if school_starting_now(c, world):
        send_to_school(c, world)
        return

    if c.get("employed") and (_work_block_starting_now(c, world) or (lateness.start_pending(c, world, "work") and _work_block_open(c, world))):
        if lateness.holds_start(c, world, "work"):
            return                                  # running late for the shift (systems/lateness.py)
        go_to_work(c, world)
        return
    if late_for_shift(c, world) and (c.get("activity") or {}).get("type") not in ("sleep", "use_toilet", "use_toilet_bowels"):
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            "You're late for work -- you're going now.")
        c["_late_for_work"] = world.get("calendar", {}).get("minute_of_day")
        go_to_work(c, world)
        return

    # A child (age_group=="child") never independently rolls into a
    # leisure/shopping/gym/cafe trip -- no unsupervised solo outings,
    # same real-world reasoning as "doesn't have a job" already
    # naturally excludes them from the work-dispatch branch above.
    # Confirmed live gap: this had no age gate at all before, so a
    # 6-year-old could roll an unsupervised trip to the gym alone.
    # systems/child_care.py's parent-authority "announce_departure"
    # contract is a separate, narrower mechanic (only applies once a
    # real resolved parent exists in the household) -- this is the
    # blanket floor underneath it.
    if c.get("age_group") == "child":
        return

    # Job searching/applying is real, on-grid, computer/phone-driven work
    # now (jobs.py::apply_for_job(), called automatically every tick for
    # any unemployed character, plus the computer_apply_for_job/
    # computer_job_search actions) -- there used to be a separate, purely
    # cosmetic off-grid "job_search" trip here (1% chance per tick, so
    # effectively guaranteed within seconds of becoming unemployed) left
    # over from before that real pipeline existed. Only an actual
    # interview (advance_job_application()'s on-site interview_2 stage,
    # reason "interview") sends anyone off-grid for job-market reasons now.

    # No dice. Leisure outings, a coffee, the gym and "a bit of shopping" used to be rolled every tick (0.4-0.8% a tick: every few
    # minutes for everybody), which had characters leaving the house for nothing while their intentions and expectations went
    # unmet. Characters are creatures of habit: a trip happens because the schedule (work, school), an expectation or appointment's
    # own pipeline, or a real need calls for it. What sends a grown-up out of the house is an empty larder, or their shopping list
    # (systems/wants.py).
    if _work_block_active_or_imminent(c, world):
        return
    if school_run_pending(c, world):          # the kids still have to get to school
        return
    if _fatigue_too_high_to_go_out(c):
        return
    if _errand_hours_ok("shopping", world) and (needs_groceries(c, world) or _list_is_due(c, world)):
        household = (world.get("households") or {}).get(c.get("household_id")) or {}
        if send_offgrid(c, world, "shopping", GROCERY_TRIP_MINUTES):
            household["_shopping_until"] = c.get("return_tick")
            from systems import grocery
            grocery.make_plan(world, household, c)         # decided before they left: which dinners, how many units they can afford


def maybe_schedule_doctor_visit(c, world):
    """Doctor/hospital visits now go through a real booked appointment
    (systems/appointments.py) instead of an instant teleport -- a
    character doesn't know gp_clinic/hospital's hours in advance any
    more than a real person does, so this can't resolve immediately.
    Frequency of *deciding* they need to be seen is still scaled by
    systems/health.py::_compute_doctor_visits_needed's severity-weighted
    target, same as before; process_return's "doctor"/"hospital" branch
    still applies the treatment once the trip actually happens. True
    emergencies go through emergency.py's 911 dispatch instead and are
    unaffected by this gate."""
    if c.get("off_grid") or c.get("conversation"):
        return
    if c.get("alive") is False or c.get("posture") in ("incapacitated", "crawling"):
        return
    needed = c.get("health_state", {}).get("doctor_visits_needed", 0)
    if needed <= 0:
        return

    business_key = "hospital" if needed >= 4 else "gp_clinic"
    reason       = "hospital" if needed >= 4 else "doctor"

    from systems.appointments import has_upcoming_appointment, is_appointment_due, book
    appt = has_upcoming_appointment(c, business_key)
    if appt:
        if is_appointment_due(appt, world):
            appt["fulfilled"] = True
            duration = 4 * 60 if reason == "hospital" else 45
            send_offgrid(c, world, reason, duration)
        return

    # No appointment booked yet -- same probability gate as before decides
    # *whether* the character now realizes they need to be seen, but the
    # trip itself waits for the booked slot rather than firing instantly.
    if 9 * 60 <= world.get("calendar", {}).get("minute_of_day", -1) < 9 * 60 + 5:        # a health need is seen to the next morning, not left to a dice roll
        from core.definitions import load_definitions
        business = (load_definitions("default").get("company_templates") or {}).get(business_key)
        if business:
            book(c, world, business_key, business, reason)


# Reasons owned by a dedicated scheduler (maybe_schedule_doctor_visit above)
# that decides on the character's own behalf, rather than the character/AI
# consciously choosing to book -- excluded from resolve_due_appointments so
# the two pollers never double-fire the same appointment.
_DEDICATED_SCHEDULER_REASONS = {"doctor", "hospital"}


def resolve_due_appointments(c, world):
    """Generic appointment-due -> off-grid-trip trigger. Every reason NOT
    already owned by a dedicated scheduler (doctor/hospital) reaches this
    point purely through action_router.py::_route_book_appointment (the
    character/AI actively chose to call and book, e.g. a bank visit for
    "credit_card_application") -- nothing else currently polls those for
    fulfillment, so without this they'd sit "booked" forever. Mirrors
    maybe_schedule_doctor_visit's due-check, minus the need-driven booking
    half (that already happened via the phone call)."""
    if c.get("off_grid") or c.get("conversation"):
        return
    from systems.appointments import is_appointment_due
    for appt in c.get("appointments", []):
        if appt.get("fulfilled") or appt.get("reason") in _DEDICATED_SCHEDULER_REASONS:
            continue
        if is_appointment_due(appt, world):
            key = f"appt:{appt.get('id') or appt.get('tick')}"
            if lateness.holds_start(c, world, "appt", key=key):
                return                              # running late for it (systems/lateness.py)
            appt["fulfilled"] = True
            c["_pending_appointment_business"] = appt.get("business")
            if send_offgrid(c, world, appt.get("reason", "outing"), 50 if appt.get("business") == "therapist" else 30):
                lateness.departed(c, world, "appt", key=key)
            return


def _story(c, world, reason):
    env    = world["environment"]
    parts  = []
    emotion = "calm"
    impact  = {"stress": 0, "temp": 0}
    tags    = [reason]
    if random.random() > 0.25:
        parts.append(f"had a routine {reason} trip")
    else:
        if random.random() < env.get("crime_rate", .2):
            parts.append("saw something suspicious and felt unsafe")
            emotion = "fearful"; impact["stress"] += 8; tags += ["crime", "fear"]
        if random.random() > env.get("traffic_safety", .7):
            parts.append("was delayed by a traffic scare")
            emotion = "annoyed"; impact["stress"] += 5; tags += ["traffic"]
        if ((c.get("body") or {}).get("sickness") or 0) >= 30 or (c.get("health_state") or {}).get("active_conditions"):
            parts.append("felt unwell while out")
            emotion = "sad"; impact["stress"] += 4; tags += ["health"]
        if reason == "shopping" and env.get("cost_of_living_index", 1) >= 1.15:
            parts.append("was shocked by high prices")
            emotion = "annoyed"; impact["stress"] += 5; tags += ["money", "cost_of_living"]
        if not parts:
            parts.append(f"had an unexpectedly meaningful {reason} outing")
            tags += ["positive"]
    return {
        "id":      f"story_{uuid.uuid4().hex[:6]}",
        "summary": f"{c['name']} " + " and ".join(parts) + ".",
        "emotion": emotion,
        "impact":  impact,
        "tags":    tags,
    }




def _has_available_ride_contact(c, world):
    """Loose proxy for "someone who could plausibly come get them" -- this
    sim doesn't actually simulate who's physically present at an
    off-grid destination (it's narrated, not simulated), so this checks
    for a real close contact who's currently free (not off-grid
    themselves) rather than trying to track true co-presence."""
    chars = world.get("characters", {})
    for oid, rel in c.get("relationships", {}).items():
        other = chars.get(oid)
        if not other or other.get("off_grid"):
            continue
        if rel.get("friendship", 0) > 50 or rel.get("kinship") in ("parent", "spouse", "sibling"):
            return oid
    return None


def _resolve_return_mode(c, world):
    """Weighted roll among bus/taxi/friend for a non-car departure.
    Household members returning together (same household, same
    off_grid_reason, resolved this same tick) share ONE roll rather than
    each rolling independently -- see the shared cache below."""
    household_id = c.get("household_id")
    reason = c.get("off_grid_reason")
    tick = world.get("tick", 0)
    cache = world.setdefault("_return_mode_cache", {})
    # String key, not a tuple -- world state gets JSON-serialized for the
    # Redis cache/websocket broadcast (core/cache.py::safe_json_dumps),
    # and a tuple dict key isn't valid JSON. A real, previously-live bug:
    # this crashed every single tick's cache write once any household
    # ever returned via bus/taxi/friend.
    key = f"{household_id}|{reason}|{tick}"
    if key in cache:
        return cache[key]

    # worn out, late or in bad weather: a taxi for those who can afford it, a friend's car for the others; otherwise the bus
    hour = (world.get("calendar") or {}).get("hour") or 12
    outside = str((world.get("weather") or {}).get("condition") or "")
    hard = ((c.get("body") or {}).get("fatigue") or 0) >= 70 or hour >= 22 or hour < 5 or outside in ("rain", "heavy_rain", "storm", "snow", "blizzard")
    rich = float(((world.get("households") or {}).get(household_id) or {}).get("wealth") or 0) >= 2000
    mode = "bus" if not hard else "taxi" if rich else "friend" if _has_available_ride_contact(c, world) else "bus"

    cache[key] = mode
    return mode


def _return_via_taxi(c, world):
    from systems.vehicles import household_home_entrance
    from systems.rideshare import request_pickup
    home = household_home_entrance(world, c.get("household_id"))
    if not home:
        return False
    from systems.vehicles import bus_stop
    stop = bus_stop(world)
    pickup = stop or {"x": c.get("x", 0), "y": c.get("y", 0)}
    result = request_pickup(c, world, {"x": pickup["x"], "y": pickup["y"]},
                             method="taxi", destination={"x": home[0], "y": home[1]})
    if not result.get("ok"):
        return False
    c["x"], c["y"] = pickup["x"], pickup["y"]
    c["travel_hidden"] = False
    c["travel_state"] = None
    c["travel_mode"] = None
    return True


def _return_via_friend(c, world):
    """propose_request() is asynchronous (resolved by the contact's own
    AI turn later, not synchronously here), so this can't just wait for
    the real proposal to resolve before deciding the return trip -- it
    resolves willingness with the same lightweight, synchronous roll
    systems/sexual_release.py::_booty_call_accepted() uses (attraction/
    trust-driven), and still opens a real proposal via
    systems/rideshare.py::request_pickup for the narrative/ledger
    record. Consistent with sexual_release.py's _bring_together(): no
    real "drive to and pick up from an off-grid destination" pathing
    exists yet, so an accepted ride relocates the character home
    directly rather than simulating the drive."""
    contact_id = _has_available_ride_contact(c, world)
    contact = world.get("characters", {}).get(contact_id) if contact_id else None
    if not contact:
        return False

    rel = contact.get("relationships", {}).get(c["id"], {})
    willingness = rel.get("friendship", 0) / 100.0 * 0.7 + rel.get("trust", 0) / 100.0 * 0.3
    if willingness < 0.3:
        return False

    from systems.rideshare import request_pickup
    request_pickup(c, world, {"x": c.get("x", 0), "y": c.get("y", 0)},
                    method="friend", contact_id=contact_id)

    from systems.vehicles import household_home_entrance
    home = household_home_entrance(world, c.get("household_id"))
    if home:
        c["x"], c["y"] = home
    c["travel_hidden"] = False
    c["travel_state"] = None
    c["travel_mode"] = None
    return True


def handle_return_transport(c, world):
    if c.get("transport", {}).get("mode") == "bus":
        bus_id = c["transport"]["bus_id"]
        bus    = world["entities"].get(bus_id)
        if bus:
            pos        = bus["components"]["position"]
            c["x"], c["y"] = pos["x"], pos["y"]
        c["transport"] = None


def scheduled_trip_over(c, world):
    """A school day or a work shift ends when the schedule says it does, by the calendar -- not only when the tick count they were
    given at departure runs out (a restart that moves the calendar on would otherwise keep a child at school until a quarter to four)."""
    reason = c.get("off_grid_reason")
    if reason not in ("school", "work"):
        return False
    block = next((b for b in _todays_schedule_blocks(c, world) if b.get("activity") == reason), None)
    departed = c.get("_offgrid_departure_tick")
    if not block or departed is None or world["tick"] - departed > 16 * 3600:
        return False
    return world.get("calendar", {}).get("minute_of_day", -1) >= int(block["end"][:2]) * 60


def _held_up_at_the_end(c, world):
    """A shift ends by the schedule, an appointment by its return tick: either may run over (systems/lateness.py)."""
    if c.get("off_grid_reason") == "work":
        return scheduled_trip_over(c, world) and lateness.holds_end(c, world, "work")
    if (c.get("_trip_late") or {}).get("kind") == "appt":
        return lateness.holds_end(c, world, "appt")
    return False


def process_return(c, world):
    if not c.get("off_grid") or (world["tick"] < (c.get("return_tick") or 0) and not scheduled_trip_over(c, world)):
        return
    if _held_up_at_the_end(c, world):
        return

    # Bring home any dependent currently placed with a temporary
    # caretaker on this parent's behalf -- see systems/
    # childcare_arrangement.py::maybe_return_dependents.
    from systems.childcare_arrangement import maybe_return_dependents
    maybe_return_dependents(c, world)

    reason = c.get("off_grid_reason") or "outing"
    is_event = reason.startswith("event:")
    if reason == "hospital":
        from systems.ai_blackout import on_hospital_return
        on_hospital_return(c, world)

    # Real fatigue/energy cost, scaled by how long the trip actually took --
    # replaces the old flat MAX_OFFGRID_TRIPS_PER_DAY counter (removed from
    # send_offgrid() this round, per user request) with something that
    # actually behaves like needing rest: maybe_go_offgrid()'s own leisure-
    # roll gate reads these same body.py fields directly, so a character
    # who just got back tired is organically much less likely to head out
    # again until they've recovered, rather than being blocked by an
    # arbitrary per-day count. A full ~8h workday costs roughly 90 fatigue/
    # 60 energy; a quick ~45min errand costs proportionally little.
    departed = c.pop("_offgrid_departure_tick", None)
    if departed is not None:
        elapsed = max(0, world["tick"] - departed)
        if elapsed:
            body = c.setdefault("body", {})
            cost = 0.35 if reason == "school" else 1.0          # a school day tires a child far less than a shift does
            if elapsed > FATIGUE_FREE_AFTER_AWAY_SECONDS:
                cost = 0.0                                      # days away (at a relative's...) were spent resting, not working
            from systems.meters import modifier
            body["fatigue"] = min(100.0, body.get("fatigue", 20.0) + cost * modifier(c, "tiredness", world) * elapsed * (90.0 / (8 * 3600)))
            body["energy"]  = max(0.0,   body.get("energy", 70.0)  - cost * elapsed * (60.0 / (8 * 3600)))
            # A long stay away (a school day, a work shift, days at a relative's) includes meals and drinks: they do not come
            # back from a seven-hour school day or an eight-hour shift having eaten nothing since breakfast.
            if elapsed >= MEAL_AFTER_AWAY_SECONDS:
                hours_away = elapsed / 3600.0
                body["hunger"] = max(0.0, body.get("hunger", 20.0) - min(MEAL_MAX_HUNGER_RELIEF, MEAL_HUNGER_RELIEF_PER_HOUR * hours_away))
                body["hydration"] = min(100.0, body.get("hydration", 80.0) + min(40.0, 6.0 * hours_away))

    # (No exchange with anyone is rolled for the trip any more: nothing happens to a character while they are away, what they
    # did is told by the summary object built below -- systems/offgrid_summary.py.)
    work_beats = None

    if reason == "cps_care":
        # A real, if deliberately simple, return -- the child just comes
        # home once their off-grid clock runs out, matching every other
        # off-grid trip; see systems/child_welfare.py for the dispatch
        # side and its own documented "duration doesn't dynamically
        # re-sync with the caregiver's own return" limitation.
        from systems.child_welfare import process_cps_care_return
        process_cps_care_return(c, world)

    private_events = []
    leisure_trip = None
    if reason.startswith(("leisure:", "watch:")) or reason == "giving_ride":
        from systems import leisure
        story, leisure_trip = leisure.story(c, world, reason)     # a lesson, a practice, a match, watching one, a ride
    elif reason == "school":
        story = _school_story(c, world)           # no private events, no cover stories for a child's school day
    elif reason == "temporary_separation":
        story = _separation_story(c, world, (world["tick"] - departed) if departed is not None else 0)
    elif reason in _NARRATOR_CATEGORIES or is_event:
        if reason == "jail":
            # law.py::process_jail() only checks jail_until on a cadence
            # (CADENCE["trials"], ~every 60 ticks), while this function
            # checks return_tick every tick -- since Round 0's fix made
            # jail_until and return_tick the same value, this function now
            # reliably wins the race and would otherwise leave
            # legal.status=="jailed" for up to ~60 ticks after off_grid
            # actually clears below. Release immediately so the two never
            # drift apart; process_jail()'s own release becomes a safe
            # no-op afterward (its guard requires status=="jailed").
            c["legal"]["status"] = "free"
            emit("character_released", {"character_id": c["id"]})

        # New LLM narrator pipeline. Private events + lie-seeding run FIRST
        # (unlike the branch below) so the public narration can be made
        # consistent with any cover story that results -- the old order
        # (public story before private/lies) meant no lie existed yet when
        # the public account was built.
        private_events = _private_story(c, world, reason)
        for ev in private_events:
            if ev.get("source") in ("vice", "context", "location"):
                ev["lie_id"] = _seed_lie_for_private_event(c, world, ev)
        try:                                              # drinking, smoking, drugs, gambling while away count
            from systems.addictions import note_offgrid   # (the one addictions list)
            note_offgrid(c, world, private_events)
        except Exception as exc:                          # noqa: BLE001
            print(f"[offgrid] addictions: {exc!r}")

        cover_story = _find_trip_cover_lie(c, world["tick"])
        if reason == "work":
            # Real, hourly-granular narration instead of one flat
            # 1-3-sentence summary for the whole shift -- see
            # _resolve_work_shift(). Falls through to the generic path
            # below for every other off-grid category, unchanged.
            shift_minutes = max(60, (elapsed if departed is not None else 480 * 60) // 60)
            story = _resolve_work_shift(c, world, shift_minutes)
            work_beats = story.pop("_beats", None)
        elif is_event:
            details_fn, weights = _SOCIAL_EVENT_NARRATOR
            category = "social_event"
            normalcy = roll_normalcy(weights)
            details  = details_fn(c, world, reason, normalcy)
            story = request_offgrid_summary(
                c, world, category, details, normalcy,
                enforced_cover_story=cover_story,
            )
        else:
            details_fn, weights = _NARRATOR_CATEGORIES[reason]
            category = reason
            normalcy = roll_normalcy(weights)
            details  = details_fn(c, world, reason, normalcy)
            story = request_offgrid_summary(
                c, world, category, details, normalcy,
                enforced_cover_story=cover_story,
            )
        if story is None:
            # LLM unreachable/failed -- graceful fallback to the existing
            # procedural narrator. _story() doesn't recognize the dynamic
            # "event:<id>" reason format (would render it literally, e.g.
            # "had a routine event:evt_a1b2c3 trip"), so events fall back
            # to a clean generic label instead -- same "social_event"
            # framing the success path already uses for tags.
            story = _story(c, world, "social event" if is_event else reason)
        if private_events:
            story["private"] = private_events
    else:
        story = _story(c, world, reason)

        # Generate private events — things that happened but mustn't get out
        private_events = _private_story(c, world, reason)
        if private_events:
            story["private"] = private_events
            # Pre-seed cover lies for vice/context/location events
            for ev in private_events:
                if ev.get("source") in ("vice", "context", "location"):
                    ev["lie_id"] = _seed_lie_for_private_event(c, world, ev)

    c["off_grid"]        = False
    c.pop("off_grid_detail", None)
    from core.event_bus import emit
    emit("character.returned", {"character_id": c["id"], "reason": reason})
    c.setdefault("_offgrid_last", {})[reason] = world["tick"]
    c["_offgrid_last_trip"] = {"reason": reason, "day": _today(world), "tick": world["tick"]}
    c["off_grid_reason"] = None
    c["return_tick"]     = None
    c.setdefault("off_grid_story_arc", []).append(story)
    c["off_grid_story_arc"] = c["off_grid_story_arc"][-8:]

    # Mirrors the dirty-mark added at the off_grid:True transition above --
    # without this, a client that had already hidden the model (correctly,
    # while off_grid) would never learn the character came back and stays
    # invisible/frozen at the old pre-trip position forever.
    from sim_loop import _mark_dirty
    _mark_dirty(world, char_ids={c["id"]})

    # Private history — separate, never shared with observers or in world events
    if private_events:
        entry = {"tick": world["tick"], "reason": reason, "events": private_events}
        c.setdefault("private_off_grid_history", []).append(entry)
        c["private_off_grid_history"] = c["private_off_grid_history"][-12:]

    if reason == "work" and c.get("employed"):
        from systems.clothing import restore_pre_work_outfit
        restore_pre_work_outfit(c, world)

        h      = world["households"].get(c["household_id"])
        # Real shift length, not a hardcoded 8h -- shift_minutes (set
        # just above by the "work"-reason narration branch) already
        # carries the actual duration; this fix also feeds the career-
        # ladder hour tracking below the exact same real number.
        shift_hours = shift_minutes / 60.0
        earned = c.get("hourly_wage", 15) * shift_hours
        if h:
            h["wealth"] += earned
        story["summary"] += f" Earned ${earned:.0f}."

        # Real, checkable "was I actually paid recently" signal -- see
        # systems/contract_clauses.py's payment_overdue checker.
        contract = c.get("employment_contract")
        if contract:
            contract["last_paid_tick"] = world.get("tick", 0)

        from systems.crime import resolve_criminal_shift
        crime_note = resolve_criminal_shift(c, world)
        if crime_note:
            story["summary"] += crime_note

        # go_to_work (expectations.py) was real, tracked content with a
        # real daily stress penalty on a miss, but was structurally
        # incapable of ever being satisfied -- the only code path that
        # could call satisfy_expectation() for it had zero callers
        # anywhere. A completed work trip is the obvious, cheapest fix.
        from systems.expectations import satisfy_expectation
        satisfy_expectation(c, "go_to_work", world)
        from brain.intentions import remove_intention
        remove_intention(c, "explain_absence")     # back at work: the missed day is behind them
        from systems import work_attendance        # a shift that ran over is overtime on the ledger
        work_attendance.note_shift_done(c, world)

        # The contract's own synthesized "show up for shifts"
        # responsibility (systems/jobs.py::_synthesize_contract_
        # expectations()) -- a real, separate, contract-specific entry
        # alongside the generic go_to_work one, additive not a replacement.
        contract = c.get("employment_contract")
        if contract:
            satisfy_expectation(c, f"contract:{contract['id']}:show_up_for_shifts", world)

        # Real hour accumulation toward whichever promotion path this
        # character has chosen (systems/career_ladder.py) -- fires a
        # real promotion once the threshold is reached. Re-picks a path
        # whenever there isn't one (freshly hired, or just promoted) --
        # this naturally happens on every worked shift, which is exactly
        # as often as an employed character can make progress anyway.
        from systems.career_ladder import advance_career_progress, choose_career_path
        advance_career_progress(c, world, shift_hours)
        if not c.get("career_progress"):
            choose_career_path(c, world)
    elif reason == "school":
        try:
            from systems.lt_needs import satisfy_lt_need
            satisfy_lt_need(c, "learning", world)
        except Exception:
            pass
    elif reason in ("doctor", "hospital"):
        from systems.stis import diagnosed as _sti_diagnosed
        for _k in _sti_diagnosed(world, c):                # named before the treatment below, which then covers it
            story["summary"] += f" The doctor found {_k.replace('std_', '')}."
        from core.definitions import load_definitions
        defs = load_definitions(world.get("sim_id", "default"))
        ph_templates = defs.get("physical_health_templates", {})
        meds = c.setdefault("health_state", {}).setdefault("medications_taken", {})
        treated_any = []
        for cond_key in c.get("physical_health", []):
            tmpl = ph_templates.get(cond_key, {})
            for med in tmpl.get("medicine", []):
                if med not in meds:
                    meds[med] = {"tick": world["tick"], "treats": cond_key}
                    treated_any.append(med)
                    break

        # A hospital visit (unlike a routine doctor visit) also addresses
        # acute trauma -- systems/health.py::compute_severity()'s
        # per-bodypart hazards and blood-loss signals previously had
        # zero connection to this mechanic, so a character rushed to
        # hospital for a stabbing came back just as stabbed. Only the
        # acute-trauma cluster is touched here (unconscious/bleeding/
        # severe_trauma, plus every body part's hazards) -- heart_attack/
        # stroke/coma/cardiac_arrest each have their own dedicated
        # resolution arcs (resolve_heart_attack/tick_stroke/tick_coma) and
        # are left alone so this doesn't short-circuit that narrative.
        # Re-pointed at the per-bodypart damage rework's body_parts/hazards
        # shape (Round 8) -- the old flat injuries[]/bleeding_severity/
        # force/severity fields this used to mutate don't exist anymore.
        # treat_body_part(method="hospital") matches every hazard's
        # treatable_by (hospital treats everything first_aid can plus the
        # hospital-only ones like broken_bone/internal_bleeding) and keeps
        # the same partial-not-full-healing philosophy -- a severe enough
        # wound can still need a second visit rather than being trivialized.
        acute_treated = False
        if reason == "hospital":
            from systems.health import treat_body_part
            hs = c.setdefault("health_state", {})
            em = hs.setdefault("active_emergencies", {})
            for key in ("unconscious", "bleeding", "severe_trauma"):
                if em.pop(key, None) is not None:
                    acute_treated = True
            for part in list(hs.get("body_parts", {}).keys()):
                if treat_body_part(c, world, part, method="hospital"):
                    acute_treated = True
            if hs.get("total_blood_lost", 0) > 0:
                hs["total_blood_lost"] = max(0, hs["total_blood_lost"] - 0.5)
                acute_treated = True

        company = defs.get("company_templates", {}).get(
            "hospital" if reason == "hospital" else "gp_clinic", {})
        lo, hi = company.get("cost_range", [50, 300])
        cost = random.uniform(lo, hi)
        h = world.get("households", {}).get(c.get("household_id"))
        if h:
            h["wealth"] = max(0, h.get("wealth", 0) - cost)
        if treated_any:
            story["summary"] += f" Was prescribed {', '.join(treated_any)}. Cost ${cost:.0f}."
        elif acute_treated:
            story["summary"] += f" Received emergency treatment. Cost ${cost:.0f}."
        else:
            story["summary"] += f" Routine checkup. Cost ${cost:.0f}."
    elif reason in ("hospital_treatment", "surgery"):
        # treatments[] step resolution (health.py::advance_treatment_progress,
        # _drive_appointment_step) -- distinct from the legacy "doctor"/
        # "hospital" branch above, which is keyed off physical_health_
        # templates' own top-level medicine[] list. The step object itself
        # was stashed on health_state["_active_treatment_step"] right before
        # send_offgrid() so it survives the off-grid round trip.
        step = c.setdefault("health_state", {}).pop("_active_treatment_step", None) or {}
        cost = step.get("cost", 0)
        h = world.get("households", {}).get(c.get("household_id"))
        if h and cost:
            h["wealth"] = max(0, h.get("wealth", 0) - cost)

        died = False
        for hazard_key, prob in (step.get("side_effects") or {}).items():
            if random.random() >= prob:
                continue
            if hazard_key == "death":
                from systems.health import _trigger_death
                _trigger_death(c, world, f"{reason}_complication")
                died = True
                break
            defs = world.get("definitions", {})
            hazard_registry = defs.get("health_hazard_templates", {})
            hazard_tmpl = hazard_registry.get(hazard_key)
            if hazard_tmpl:
                from systems.health import BODY_PARTS, _blank_body_part, _functional_status_for, _hazard_locality
                hs = c.setdefault("health_state", {})
                locality = _hazard_locality(hazard_tmpl)
                instance = {
                    "tick_applied": world.get("tick", 0), "last_ticked": world.get("tick", 0),
                    "treated": False, "hazard_template": hazard_key,
                    "expires_tick": None, "current_stage": None,
                }
                if locality in BODY_PARTS:
                    bp = hs.setdefault("body_parts", {}).setdefault(locality, _blank_body_part())
                    bp["hazards"][hazard_key] = instance
                    if not bp.get("severity_level"):
                        bp["severity_level"] = "low"
                    bp["functional_status"] = _functional_status_for(bp["severity_level"], bp["hazards"])
                else:
                    hs.setdefault("systemic_hazards", {})[hazard_key] = instance
            story.setdefault("tags", []).append(f"side_effect:{hazard_key}")

        if died:
            story["summary"] += " Complications proved fatal."
        elif cost:
            story["summary"] += f" Cost ${cost:.0f}."
    elif reason == "shopping":
        from systems.household_pantry import restock
        bought = restock(world, (world.get("households") or {}).get(c.get("household_id")), c)
        if bought:
            story["summary"] += f" Came home with groceries (${bought['cost']:.0f})."
        from systems.condoms import restock as _condoms_restock
        _got = _condoms_restock(c, world)
        if _got:
            story["summary"] += f" {_got}"
        # choose_from_catalog()/purchase_from_catalog() (procurement.py)
        # already existed as real, working infrastructure but had zero
        # callers anywhere -- a "shopping" trip was pure narrative flavor
        # text with no effect on money or inventory. This is that missing
        # caller.
        # Only what they WANT (systems/wants.py), and only if the money is really there -- it used to pick anything off
        # the whole catalog with the legacy c["money"] as the budget (Patrick: $35 in his wallet, a $147 wetsuit).
        household = world.get("households", {}).get(c.get("household_id"))
        if household:
            from systems.wants import buy_wants
            for name, price in buy_wants(c, household, world, method="in_person"):
                from systems.validation import queue_choice_for_validation
                queue_choice_for_validation(c, world, "purchase", name)
                story["summary"] += f" Bought {name} for ${price:.0f}."
    elif reason == "pharmacy":
        from systems.condoms import restock as _condoms_restock
        _got = _condoms_restock(c, world)
        if _got:
            story["summary"] += f" {_got}"
        from core.definitions import load_definitions
        defs = load_definitions(world.get("sim_id", "default"))
        company = defs.get("company_templates", {}).get("pharmacy", {})
        lo, hi = company.get("cost_range", [10, 60])
        cost = random.uniform(lo, hi)
        h = world.get("households", {}).get(c.get("household_id"))
        if h:
            h["wealth"] = max(0, h.get("wealth", 0) - cost)
        story["summary"] += f" Cost ${cost:.0f}."
    elif reason == "interview":
        # The on-site interview stage's pass/fail roll actually happens
        # here, on return -- not at dispatch time -- see jobs.py::
        # advance_job_application()/_on_interview_return().
        from systems.jobs import _on_interview_return
        _on_interview_return(c, world)
    elif reason == "sign_contract":
        # The pipeline's real terminal stage -- showing up and signing is
        # what actually finalizes employment (jobs.py::_hire()), not
        # accepting the offer over the phone. See jobs.py::
        # _on_sign_contract_return().
        from systems.jobs import _on_sign_contract_return
        _on_sign_contract_return(c, world)
    elif reason in ("driving_lesson", "driving_test", "practice_driving"):
        # Same pattern as the interview branch above -- the lesson
        # counter/test pass-fail roll happens on return, not dispatch.
        from systems.driver_license import on_driver_license_return
        on_driver_license_return(c, world, reason)
    elif reason in ("credit_card_application", "account_setup", "loan_application"):
        # _pending_appointment_business was stashed by
        # resolve_due_appointments() right before send_offgrid() -- the
        # book_appointment action only ever records reason+business on
        # the appointment itself, not on the character, so this is the
        # only way process_return() (which only gets `reason`) still
        # knows which bank was actually called.
        business_key = c.pop("_pending_appointment_business", None)
        defs = world.get("definitions", {})
        business = (defs.get("company_templates") or {}).get(business_key or "")
        bank_name = business.get("name") if business else None

        if reason == "credit_card_application" and bank_name:
            from systems.credit import apply_for_credit_card, is_eligible
            approved = apply_for_credit_card(c, world, bank_name)
            if approved:
                story["summary"] += f" Approved for a {bank_name} credit card (${approved['max_credit']:.0f} limit)."
            elif is_eligible(c):
                story["summary"] += f" Already had a {bank_name} credit card on file."
            else:
                story["summary"] += f" {bank_name} declined the application -- credit score too low."
        elif reason == "account_setup" and bank_name:
            from systems.banking import bank_key_for_name, open_account
            from systems.personal_items import make_bank_card, add_item, get_item
            bank_key = bank_key_for_name(bank_name)
            if bank_key:
                account_number = open_account(world, bank_key, c["id"], initial_balance=0.0)
                card = make_bank_card(bank=bank_name, account_number=account_number, owner_id=c["id"])
                wallet = get_item(c, "wallet")
                if wallet:
                    from systems.containers import add_to_container
                    add_to_container(wallet, card)
                else:
                    add_item(c, card)
                story["summary"] += f" Opened a new account at {bank_name}."
        elif reason == "loan_application" and bank_name:
            # Solo, unsecured application, requesting the max this
            # character alone qualifies for. book_appointment's action
            # shape (target + free-text reason, see action_registry.py)
            # has no field for a requested amount, a co-borrower, or
            # pledged collateral -- so neither a true joint application
            # nor a secured loan (loans.py::take_loan() supports both)
            # can reach the AI through this generic booking flow yet;
            # this is the solo/unsecured path that's actually wired end
            # to end today.
            from systems.loans import take_loan, max_loan_amount, _eligible as loan_eligible
            from systems.personal_items import get_item
            amount = max_loan_amount([c], "unsecured")
            wallet = get_item(c, "wallet")
            target = next((i for i in (wallet.get("items", []) if wallet else [])
                           if i.get("object_type") == "bank_card"), None)
            loan = None
            if target and amount > 0 and loan_eligible([c], "unsecured"):
                from systems.banking import bank_key_for_name
                loan = take_loan(world, [c], bank_name, "unsecured", amount,
                                  bank_key_for_name(target["bank"]), target["account_number"])
            if loan:
                story["summary"] += (f" Took out a ${amount:.0f} loan from {bank_name} "
                                      f"(${loan['monthly_payment']:.0f}/month).")
            else:
                story["summary"] += f" {bank_name} declined the loan application."
    elif reason in ("attend_game", "play_local_match"):
        from systems.sports import resolve_attendee_return
        note = resolve_attendee_return(c, world)
        if note:
            story["summary"] += " " + note

    handle_return_transport(c, world)

    # What the stay amounted to: ONE summary object, with the key events of the stay. It rides on the return announcement (the
    # world event) and is listed on the character; the memory below carries only the text.
    from systems.offgrid_summary import build_summary, keep
    late = lateness.finish(c, world)
    if late:
        story["summary"] += " " + lateness.note(late)
    travel = c.pop("_trip_travel", None) or {}
    session = None
    if leisure_trip is not None:
        from systems import leisure
        session = leisure.summary_events(reason, leisure_trip, leisure_trip.get("label"))
    summary_object = keep(c, build_summary(c, world, reason, story["summary"], departed, world["tick"], beats=work_beats,
                                           lateness=late, travel=travel, session=session,
                                           label=(leisure_trip or {}).get("label")))

    # Back from work or school: maybe some work to do at home tonight, or homework (systems/evening_tasks.py)
    if reason in ("work", "school"):
        try:
            from systems.evening_tasks import maybe_plan
            maybe_plan(c, world, reason)
        except Exception as exc:                  # noqa: BLE001
            print(f"[evening_tasks] {exc!r}")

    # Only the PUBLIC summary goes into shared memory and world events
    public_story = {k: v for k, v in story.items() if k != "private"}
    # Reuses the SAME trip id stamped at departure (_send_offgrid_
    # immediate) so memory_consolidation.py can recognize the departure
    # note and this arrival summary as one trip and merge them.
    trip_id = c.pop("_offgrid_trip_id", None)
    trip_tags = [f"trip:{trip_id}"] if trip_id else []
    store_memory(c, story["summary"], .75, ["offgrid"] + story["tags"] + trip_tags,
                 "offgrid_story", world["tick"], story=public_story)
    # what it was like for them: the AI judges the summary (systems/impressions.py); without an answer, what the story itself says
    from systems.impressions import been_away
    strained = (story.get("impact") or {}).get("stress") or 0
    been_away(c, world, reason, summary_object.get("label"), story["summary"], story.get("tags"), story.get("id"), summary_object["id"],
              ("hard_time_away" if strained > 0 else "good_time_away", abs(strained) / 10) if strained else None)
    events = world.setdefault("events", [])
    events.append({
        "id":           story["id"],
        "type":         "offgrid_story",
        "character_id": c["id"],
        "tick":         world["tick"],
        "story":        dict(public_story, summary_object=summary_object),
    })
    del events[:-300]  # world["events"] otherwise grows forever

    # Chained multi-stop outing (see send_offgrid_chain()): this leg's story/
    # money/treatment effects just applied above like any other, but instead
    # of heading home, go straight from this stop to the next one -- still
    # off the grid, no drive/bus-ride home in between. travel_mode/
    # travel_state are left exactly as they are (still "car"/"bus", still
    # hidden) so the eventual real trip home, once the queue empties, is the
    # only physical leg simulated.
    queue = c.get("offgrid_queue")
    if queue:
        next_reason, next_minutes = queue[0]
        c["offgrid_queue"] = queue[1:]
        _send_offgrid_immediate(c, world, next_reason, next_minutes)
        return
    c.pop("offgrid_queue", None)

    # Errand is narratively complete, but a travel-mode character (see
    # travel.py) isn't home yet.
    if c.get("travel_mode") == "car":
        # Driving back still defers the visible reveal to that leg --
        # nowhere sensible to place them mid-drive. A character who drove
        # themselves off-grid always returns via that same car (there's
        # only ever one car per household, claimed exclusively for the
        # whole trip -- see travel.py::begin_travel()) -- no change here.
        from systems.travel import _start_driving_back
        _start_driving_back(c, world)
    elif c.get("travel_mode") == "bus":
        # A bus/no-car departure gets a real return-mode evaluation
        # (taxi / a contact's car / the default bus) instead of always
        # assuming the bus back -- see _resolve_return_mode() below.
        mode = _resolve_return_mode(c, world)
        if mode == "taxi" and _return_via_taxi(c, world):
            pass
        elif mode == "friend" and _return_via_friend(c, world):
            pass
        else:
            # Default/fallback -- unchanged existing behavior.
            from systems.vehicles import bus_stop
            stop = bus_stop(world)
            if stop:
                c["x"], c["y"] = stop["x"], stop["y"]
                c["travel_hidden"] = False
            c["travel_state"] = "awaiting_bus_arrival"


# ── Long-stay periodic check-ins ────────────────────────────────────────────
# Real, mid-stay narration for any character off-grid on a long/uncapped-
# duration reason (jail, cps_care, temporary_separation, held_pending_trial,
# hospital, ...) -- these would otherwise sit completely silent for weeks.
_LONG_STAY_CHECKIN_DAYS = 30
TICKS_PER_DAY = 86400


def tick_long_stay_checkins(world):
    """Day-gated sweep (mirrors reminders.py's own once-per-real-day
    shape) -- every character currently off-grid on an
    _UNCAPPED_DURATION_REASONS reason gets a real check-in roughly once
    per _LONG_STAY_CHECKIN_DAYS, lazily initializing
    c["_next_long_stay_checkin_tick"] the first time it's seen (same
    "lazy on first need" convention this codebase already uses
    elsewhere)."""
    stamp_key = "_last_long_stay_checkin_day"
    today = world.get("tick", 0) // TICKS_PER_DAY
    if world.get(stamp_key) == today:
        return
    world[stamp_key] = today

    for c in world.get("characters", {}).values():
        if not c.get("off_grid") or c.get("off_grid_reason") not in _UNCAPPED_DURATION_REASONS:
            c.pop("_next_long_stay_checkin_tick", None)
            continue

        next_checkin = c.get("_next_long_stay_checkin_tick")
        if next_checkin is None:
            c["_next_long_stay_checkin_tick"] = world["tick"] + _LONG_STAY_CHECKIN_DAYS * TICKS_PER_DAY
            continue
        if world["tick"] < next_checkin:
            continue

        reason = c["off_grid_reason"]
        from llm.long_stay_checkin_narration import generate_checkin_summary
        from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND
        summary = run_llm_call(generate_checkin_summary(c, world, reason), priority=PRIORITY_BACKGROUND)
        if not summary or isinstance(summary, dict):
            flavor = {
                "jail": "Still serving time.", "held_pending_trial": "Still awaiting trial.",
                "cps_care": "Still in the care of social services.",
                "temporary_separation": "Still staying away from home.",
                "hospital": "Still recovering in the hospital.",
                "hospital_treatment": "Still undergoing treatment.", "surgery": "Still recovering from surgery.",
            }.get(reason, "Still away.")
            summary = flavor

        from brain.memory import store_memory
        store_memory(c, summary, 0.5, ["long_stay_checkin", reason], "long_stay_checkin", world["tick"], story={"id": f"checkin_{c['id']}_{world['tick']}"})
        from systems.impressions import been_away
        been_away(c, world, reason, reason.replace("_", " "), summary, ["long_stay"], f"checkin_{c['id']}_{world['tick']}")
        c["_next_long_stay_checkin_tick"] = world["tick"] + _LONG_STAY_CHECKIN_DAYS * TICKS_PER_DAY
