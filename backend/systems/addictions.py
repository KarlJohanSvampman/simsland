"""
systems/addictions.py

Generalized usage-tracking/cooldown/craving system covering food, alcohol,
coffee, energy drinks, cigarettes, painkillers, cocaine, amphetamines,
ketamine, cannabis, tea, candy, and soda (definitions.json's
addiction_templates registry, decision #10 of the nutrition/energy/weight/
addiction/intoxication overhaul).

c["addictions"] = {addiction_key: {"usages": int,
                                    "last_used_sim_time": float|None,
                                    "next_decay_sim_time": float|None,
                                    "severity": 0-3,          # see severity() -- kept up to date here
                                    "first_used_tick", "hidden_times",
                                    "picked_up_tick", "asked"  # systems/coping.py: started as a way to cope}}

ONE LIST (the user, 2026-12-15: "each character should have one common list for all addictions and this is where it
should live, make sure whatever things causes addictions to be added to add them there ... each addiction should also have
a severity level 1 to 3"). Everything habit-forming lands here:
  items consumed           body.py::on_consume_complete (addiction_type): drink, cigarettes, drugs, coffee, sweets...
  eating too much          nutrition.py (food)
  coping                   systems/coping.py starts a habit here (picked_up_tick), was c["substance_habits"]
  gambling                 any gambling activity finished (poker, slots, betting... -- on_activity_finished below)
  porn                     harassment.py::on_porn_session (porn_habit still drives libido; the addiction is here)
  away from the map        systems/offgrid.py's private trip events: drinking, smoking, drugs, gambling (note_offgrid)

SEVERITY (severity()): 0 using, not hooked; 1 mild (half the template's threshold); 2 dependent (threshold -- where the
health hazards start); 3 severe (twice the threshold, craving maxed).

All elapsed-time math uses world["sim_time"] (real seconds, the calendar's
own clock -- see sim_loop.py::advance_calendar), not raw tick counts, per
this round's time-convention choice (systems/body.py's own docstring).
"""

import random

SECONDS_PER_HOUR = 3600.0


SEVERITY_WORDS = {0: "using", 1: "mild", 2: "dependent", 3: "severe"}


def _ensure_entry(c, key, world=None):
    addictions = c.setdefault("addictions", {})
    entry = addictions.get(key)
    if entry is None:
        entry = {"usages": 0, "last_used_sim_time": None, "next_decay_sim_time": None, "severity": 0,
                 "first_used_tick": (world or {}).get("tick", 0)}
        addictions[key] = entry
    return entry


def severity_for(usages, threshold):
    t = threshold or 5
    if usages >= 2 * t:
        return 3
    if usages >= t:
        return 2
    if usages >= t / 2:
        return 1
    return 0


def severity(c, key, world=None):
    """0-3 for one addiction (module docstring)."""
    tmpl = ((world or {}).get("definitions") or {}).get("addiction_templates", {}).get(key) or {}
    return severity_for(((c.get("addictions") or {}).get(key) or {}).get("usages", 0), tmpl.get("threshold", 5))


def _refresh_severity(c, key, world):
    entry = (c.get("addictions") or {}).get(key)
    if entry is not None:
        entry["severity"] = severity(c, key, world)


def record_usage(c, key, world):
    """Called from the unified consumption pipeline (body.py::
    on_consume_complete) for item-driven vices, from the drug-consumption
    activity branch, and from nutrition.py's daily excess-nutrition check
    (key="food")."""
    tmpl = world.get("definitions", {}).get("addiction_templates", {}).get(key)
    if not tmpl:
        return
    entry = _ensure_entry(c, key, world)
    entry["usages"] = entry.get("usages", 0) + 1
    sim_time = world.get("sim_time", 0.0)
    entry["last_used_sim_time"] = sim_time
    entry["last_used_tick"] = world.get("tick", 0)
    # Any fresh use resets the decay clock -- decay only resumes once
    # cooldown_hours has passed since the *most recent* use.
    entry["next_decay_sim_time"] = sim_time + tmpl.get("cooldown_hours", 24) * SECONDS_PER_HOUR
    _refresh_severity(c, key, world)
    return entry


def pick_up(c, key, world):
    """systems/coping.py: they've started -- on the list before the first use."""
    entry = _ensure_entry(c, key, world)
    entry.setdefault("picked_up_tick", world.get("tick", 0))
    return entry


def picked_up(c):
    """Keys started as a way to cope (systems/coping.py)."""
    return [k for k, e in (c.get("addictions") or {}).items() if (e or {}).get("picked_up_tick") is not None]


# ── away from the map (systems/offgrid.py private events) ───────────────────
OFFGRID_USE = {"drink_alcohol": ("alcohol", 1), "drink_heavily": ("alcohol", 2), "party_late": ("alcohol", 1),
               "smoke": ("cigarettes", 1), "gamble": ("gambling", 1)}
OFFGRID_DRUGS = ("cannabis", "cannabis", "cannabis", "cocaine", "amphetamines")      # "used drugs": mostly weed


def note_offgrid(c, world, events, rng=random):
    """The private events of a trip just ended: each drink, smoke, drug or bet counts. Returns the keys counted."""
    out = []
    for ev in events or []:
        act = ev.get("activity")
        key, times = OFFGRID_USE.get(act, (None, 0))
        if act == "use_drugs":
            key, times = rng.choice(OFFGRID_DRUGS), 1
        if not key:
            continue
        entry = None
        for _ in range(times):
            entry = record_usage(c, key, world)
        if entry is not None:
            if ev.get("lie_id"):
                entry["hidden_times"] = entry.get("hidden_times", 0) + 1
            out.append(key)
    return out


# ── gambling on the map: any gambling activity (poker, slots, betting, bingo, lottery...) ─
def _is_gambling(world, activity_type):
    d = world.get("definitions") or {}
    for reg in ("activity_templates", "interaction_templates"):
        if ((d.get(reg) or {}).get(activity_type) or {}).get("category") == "gambling":
            return True
    return False


def on_activity_finished(data, world):
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    t = (data or {}).get("activity_type")
    if c and t and _is_gambling(world, t):
        record_usage(c, "gambling", world)


def migrate(c, world):
    """Into the one list: coping's c["substance_habits"] (picked up), harassment.py's porn_habit (as uses)."""
    old = c.pop("substance_habits", None)
    if isinstance(old, dict):
        for k, h in old.items():
            e = _ensure_entry(c, k, world)
            e.setdefault("picked_up_tick", (h or {}).get("since", world.get("tick", 0)))
            if (h or {}).get("asked") is not None:
                e["asked"] = h["asked"]
    ph = float(((c.get("intoxication_state") or {}).get("porn_habit") or 0))
    if ph >= 0.1 and "porn" not in (c.get("addictions") or {}) and \
            (world.get("definitions") or {}).get("addiction_templates", {}).get("porn"):
        e = _ensure_entry(c, "porn", world)
        e["usages"] = int(round(ph / 0.015))              # harassment.PORN_HABIT_GAIN a session
        e["last_used_sim_time"] = world.get("sim_time", 0.0)
    for k in list((c.get("addictions") or {}).keys()):
        _refresh_severity(c, k, world)


def craving(c, key, world=None):
    """0-1 craving score, used to bias LLM intention/action selection
    (decision #10) -- min(1.0, usages / (threshold * 2))."""
    tmpl = (world or {}).get("definitions", {}).get("addiction_templates", {}).get(key) if world else None
    threshold = tmpl.get("threshold", 5) if tmpl else 5
    usages = c.get("addictions", {}).get(key, {}).get("usages", 0)
    return min(1.0, usages / (threshold * 2)) if threshold else 0.0


def _roll_hazards(c, world, key, tmpl):
    hazard_registry = world.get("definitions", {}).get("health_hazard_templates", {})
    from systems.health import BODY_PARTS, _blank_body_part, _functional_status_for, _hazard_locality
    hs = c.setdefault("health_state", {})
    for hazard_key, prob in tmpl.get("hazards", {}).items():
        if hazard_key not in hazard_registry or random.random() >= prob:
            continue
        locality = _hazard_locality(hazard_registry[hazard_key])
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


# Prolonged alcohol/hard-drug use is a real, likely cause of depression
# -- per explicit user direction. Deliberately NOT caffeine/nicotine/
# food-adjacent addictions (cigarettes, coffee, energy_drinks, candy,
# soda, tea) or painkillers -- scoped to what was actually asked for
# ("drug or alcohol"), not every substance this registry tracks.
_DEPRESSION_INDUCING_ADDICTIONS = {"alcohol", "cocaine", "amphetamines", "ketamine", "cannabis"}
DEPRESSION_INDUCTION_CHANCE = 0.03  # rolled each time usages cross threshold, same moment _roll_hazards() checks


def maybe_induce_depression_from_addiction(c, key, world):
    if key not in _DEPRESSION_INDUCING_ADDICTIONS:
        return
    mental_health = c.setdefault("mental_health", [])
    if "depression" in mental_health:
        return
    if random.random() < DEPRESSION_INDUCTION_CHANCE:
        mental_health.append("depression")


def tick_addictions(world, entry=None):
    """Hourly cadence (sim_time-gated, not a raw tick divisor -- see module
    docstring). Called from a moderate CADENCE entry in sim_loop.py; no-ops
    internally until a full sim-hour has actually passed."""
    templates = world.get("definitions", {}).get("addiction_templates", {})
    if not templates:
        return
    sim_time = world.get("sim_time", 0.0)
    last_check = world.get("_addictions_last_check_sim_time")
    if last_check is not None and sim_time - last_check < SECONDS_PER_HOUR:
        return
    world["_addictions_last_check_sim_time"] = sim_time

    for c in world.get("characters", {}).values():
        _addictions_hour(c, world, templates, sim_time)


def addictions_active(c, world):
    """Has this character an addiction still counting down (core/flow.py PERCHAR `addictions`, hourly)."""
    return bool(world.get("definitions", {}).get("addiction_templates")) and any(
        (e or {}).get("usages", 0) > 0 for e in (c.get("addictions") or {}).values())


def addictions_for(c, world):
    """One hour of cravings for one character."""
    templates = world.get("definitions", {}).get("addiction_templates", {})
    if templates:
        _addictions_hour(c, world, templates, world.get("sim_time", 0.0))


def _addictions_hour(c, world, templates, sim_time):
    addictions = c.get("addictions")
    if not addictions:
        return
    try:                                                  # hooked on something illegal: comes across a dealer
        from systems.drug_contacts import maybe_find_contact
        maybe_find_contact(c, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[drug_contacts] {exc!r}")
    for key, entry in addictions.items():
        tmpl = templates.get(key)
        if not tmpl or entry.get("usages", 0) <= 0:
            continue

        last_used = entry.get("last_used_sim_time")
        if last_used is None:
            continue
        hours_since_use = (sim_time - last_used) / SECONDS_PER_HOUR
        if hours_since_use < tmpl.get("cooldown_hours", 24):
            continue

        next_decay = entry.get("next_decay_sim_time")
        refresh_seconds = tmpl.get("refresh_rate_hours", 24) * SECONDS_PER_HOUR
        if next_decay is None:
            entry["next_decay_sim_time"] = sim_time + refresh_seconds
            continue
        while sim_time >= next_decay and entry["usages"] > 0:
            entry["usages"] -= 1
            next_decay += refresh_seconds
        entry["next_decay_sim_time"] = next_decay
        entry["severity"] = severity_for(entry["usages"], tmpl.get("threshold", 5))

        if entry.get("usages", 0) >= tmpl.get("threshold", 9999):
            _roll_hazards(c, world, key, tmpl)
            maybe_induce_depression_from_addiction(c, key, world)
            if key in _DEPRESSION_INDUCING_ADDICTIONS:
                try:
                    from systems.detective_work import notice_substance_abuse
                    notice_substance_abuse(c, key, world)
                except Exception:
                    pass


from core.event_bus import subscribe as _subscribe       # noqa: E402
_subscribe("activity_finished", on_activity_finished)
