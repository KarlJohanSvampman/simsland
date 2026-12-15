"""
systems/harassment.py
──────────────────────
Models sexual harassment and inappropriate advances driven by the intersection
of libido, intoxication, sexism, and impaired self-control.

Core drive formula
──────────────────
  harassment_drive = effective_libido × sexism_level × (1.0 - self_control)

  effective_libido = base_libido
                   + ALCOHOL_LIBIDO_BOOST × alcohol_level
                   + DRUG_LIBIDO_BOOST    × drug_level
                   + PORN_LIBIDO_BOOST    × porn_habit

Pornography & fantasy reinforcement
─────────────────────────────────────
Each `watch_porn` or `masturbate` session increments porn_habit and slowly
drifts sexism_level upward (conditioning effect — treating women as objects).

Concealment (how openly acts are performed)
────────────────────────────────────────────
  concealment = self_control × (1 − alcohol_level) × (1 − drug_level × 0.5)

  Low concealment → act is visible to bystanders → reputation events fire.

Act severity tiers (by drive level)
────────────────────────────────────
  ≥ DRIVE_LEWD_STARE          → lewd_stare         (no social consequence if unnoticed)
  ≥ DRIVE_CRUDE_REMARK        → crude_remark        (verbal)
  ≥ DRIVE_UNWANTED_TOUCH      → unwanted_touch      (physical)
  ≥ DRIVE_EXPLICIT_PROP       → explicit_proposition (direct advance)

Fields on character
───────────────────
intoxication_state : {
    alcohol_level    : 0–1   (decays ~0.04/hr)
    drug_level       : 0–1   (decays ~0.025/hr)
    porn_habit       : 0–1   (accumulates; decays very slowly)
    libido_boost     : 0–1   (computed each tick from above)
    sessions_today   : int   (porn/masturbation sessions today)
}
"""

import random

# ── tunables ─────────────────────────────────────────────────────────────────
ALCOHOL_LIBIDO_BOOST    = 0.45
DRUG_LIBIDO_BOOST       = 0.35
PORN_LIBIDO_BOOST       = 0.20

ALCOHOL_DECAY_PER_TICK  = 0.00067   # ~0.04/hr at 1 tick/min → sober after ~25 hrs
DRUG_DECAY_PER_TICK     = 0.00042   # slower — ~0.025/hr

# Crossing this once (see on_porn_session below) is what systems/
# detective_work.py's porn_addiction tag treats as "a partner would
# actually start to notice this."
_PORN_ADDICTION_DETECTIVE_THRESHOLD = 0.75

PORN_HABIT_GAIN         = 0.015     # per session
PORN_HABIT_DECAY        = 0.0003    # per day — very slow
PORN_SEXISM_DRIFT       = 0.002     # per session — slow desensitisation

# Drive thresholds
DRIVE_LEWD_STARE        = 0.10
DRIVE_CRUDE_REMARK      = 0.22
DRIVE_UNWANTED_TOUCH    = 0.38
DRIVE_EXPLICIT_PROP     = 0.55

# Harassment cooldown (ticks between acts targeting same person)
HARASSMENT_COOLDOWN     = 60 * 60 * 3  # 3 game-hours

# Trauma severity by act type
TRAUMA_BY_ACT = {
    "lewd_stare":           0.02,
    "crude_remark":         0.04,
    "unwanted_touch":       0.07,
    "explicit_proposition": 0.06,
}

# Reputation damage by act type when witnessed
REP_DAMAGE_BY_ACT = {
    "lewd_stare":           "minor_creep_behaviour",
    "crude_remark":         "verbal_harassment",
    "unwanted_touch":       "sexual_harassment",
    "explicit_proposition": "sexual_harassment",
}

# ── intoxication posture/effects (decision #12) ─────────────────────────────
# intoxication_pct = min(1.0, alcohol_level + drug_level). Same priority-
# ladder shape as health.py's severity-driven posture thresholds -- never
# overrides a real injury posture (checked below via
# apply_severity_consequences' own signals).
INTOX_POSTURE_THRESHOLD       = 0.25   # -> "intoxicated" stance
INTOX_CRAWL_THRESHOLD         = 0.85   # -> "crawling" (80-90% band midpoint)
INTOX_INCAPACITATED_THRESHOLD = 1.0    # -> "incapacitated" (blackout)

_INTOX_FALL_CHANCE_PER_TICK   = 0.0006   # small per-tick roll once crawling-band+
_INTOX_VOMIT_CHANCE_PER_TICK  = 0.0004

# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def init_intoxication_state(c):
    c.setdefault("intoxication_state", {
        "alcohol_level":   0.0,
        "drug_level":      0.0,
        "porn_habit":      0.0,
        "libido_boost":    0.0,
        "sessions_today":  0,
        "last_harass_tick": {},   # {target_id: tick}
    })


def consume_alcohol(c, units, world):
    """
    Called when a character drinks something with alcohol_units.
    units: standard alcohol units (1 unit ≈ 1 glass of wine)
    """
    try:
        from systems.ai_blackout import on_intoxicant
        on_intoxicant(c, world, "a drink")
    except Exception:
        pass
    init_intoxication_state(c)
    sync_intoxication(c, world)                  # wear off what was there before adding to it
    state = c["intoxication_state"]
    # Each unit raises level by ~0.08 (capped at 1.0)
    state["alcohol_level"] = min(1.0, state["alcohol_level"] + units * 0.08)
    _recompute_libido_boost(c)
    _arm_intoxication_wakes(c, world)


def consume_drug(c, drug_id, world):
    """Called when a character consumes a drug item."""
    try:
        from systems.ai_blackout import on_intoxicant
        on_intoxicant(c, world, str(drug_id).replace("_", " "))
    except Exception:
        pass
    init_intoxication_state(c)
    sync_intoxication(c, world)
    state = c["intoxication_state"]
    # Generic drug effect — can be tuned by drug_id later
    state["drug_level"] = min(1.0, state["drug_level"] + 0.30)
    _recompute_libido_boost(c)
    _arm_intoxication_wakes(c, world)


def on_porn_session(c, world):
    """
    Called after watch_porn or masturbate interaction completes.
    Reinforces porn_habit and slowly drifts sexism_level.
    """
    init_intoxication_state(c)
    state = c["intoxication_state"]
    was_below_threshold = state["porn_habit"] < _PORN_ADDICTION_DETECTIVE_THRESHOLD
    state["porn_habit"]    = min(1.0, state["porn_habit"] + PORN_HABIT_GAIN)
    state["sessions_today"] = state.get("sessions_today", 0) + 1
    _recompute_libido_boost(c)
    try:                                                  # on the one addictions list (systems/addictions.py)
        from systems.addictions import record_usage
        record_usage(c, "porn", world)
    except Exception:                                     # noqa: BLE001
        pass

    if was_below_threshold and state["porn_habit"] >= _PORN_ADDICTION_DETECTIVE_THRESHOLD:
        try:
            from systems.detective_work import notice_porn_addiction
            notice_porn_addiction(c, world)
        except Exception:
            pass

    # Sexism drift — treating women as objects reinforces sexist attitudes
    imp = c.setdefault("impulse_state", {})
    current_sexism = imp.get("sexism_level", 0.0)
    # Drift only for male characters (main pathway described)
    if c.get("sex") == "male":
        imp["sexism_level"] = min(1.0, current_sexism + PORN_SEXISM_DRIFT)


def sync_intoxication(c, world):
    """Alcohol and drugs wear off as lazy values of sim time (core/lazy.py): brought up to date here, at the old per-tick
    rates integrated over the elapsed ticks."""
    from core.lazy import elapsed_ticks, decayed
    init_intoxication_state(c)
    state = c["intoxication_state"]
    ticks = elapsed_ticks(state, "intox", world)
    if ticks:
        if state["alcohol_level"] > 0:
            state["alcohol_level"] = decayed(state["alcohol_level"], ALCOHOL_DECAY_PER_TICK, ticks)
        if state["drug_level"] > 0:
            state["drug_level"] = decayed(state["drug_level"], DRUG_DECAY_PER_TICK, ticks)
    _recompute_libido_boost(c)


def _arm_intoxication_wakes(c, world):
    """When intoxication has to be looked at again: the moment the level falls under the next posture threshold (sobering
    up, getting back up) and when a hangover ends. A scheduler timer (not the agent's own wake): someone incapacitated
    is not updated by the agent loop at all, and still has to come round."""
    from core import scheduler
    from core.lazy import time_until_below
    from core.clock import now_ts
    state = c.get("intoxication_state") or {}
    parts = [(state.get("alcohol_level", 0.0), ALCOHOL_DECAY_PER_TICK), (state.get("drug_level", 0.0), DRUG_DECAY_PER_TICK)]
    level = min(1.0, sum(v for v, _ in parts))
    now = now_ts(world)
    due = []
    for thr in sorted((INTOX_POSTURE_THRESHOLD, INTOX_CRAWL_THRESHOLD, INTOX_INCAPACITATED_THRESHOLD), reverse=True):
        if level >= thr:
            secs = time_until_below(parts, thr)
            if secs is not None:
                due.append(now + secs)
            break
    expires = ((c.get("condition_state") or {}).get("hangover") or {}).get("hangover_expires_sim_time")
    if expires is not None:
        due.append(expires)
    owner = f"intox:{c.get('id')}"
    if due:
        scheduler.schedule_at(world, owner, "next", min(due))
    else:
        scheduler.cancel(world, owner, "next")


def _on_intox_timer(world, entry):
    c = (world.get("characters") or {}).get(entry["owner"].split(":", 1)[1])
    if not c:
        return
    sync_intoxication(c, world)
    _apply_intoxication_posture(c, world)
    _check_hangover_expiry(c, world)
    _arm_intoxication_wakes(c, world)
    from brain import agent_wake
    agent_wake.wake(c, world, "intoxication")


def tick_harassment(world):
    """Every character at once (older callers and tests). The sim runs tick_harassment_for() in each character's own
    update (brain/agent_loop.py), which runs when they are due (brain/agent_wake.py)."""
    for c in world.get("characters", {}).values():
        tick_harassment_for(c, world)


def tick_harassment_for(c, world):
    """Intoxication brought up to date and its effects (posture, hangover), then the chance of a harassment act."""
    tick = world.get("tick", 0)
    sync_intoxication(c, world)
    state = c["intoxication_state"]
    _apply_intoxication_posture(c, world)
    _check_hangover_expiry(c, world)
    _arm_intoxication_wakes(c, world)
    # Only evaluate harassment for adults
    if c.get("age", 0) < 18:
        return

    drive = _compute_harassment_drive(c)
    if drive < DRIVE_LEWD_STARE:
        return
    # Pick a target in the same location (someone coming near wakes them: brain/agent_wake.py)
    target = _pick_target(c, world)
    if not target:
        return
    # Cooldown check
    t_id = target.get("id", "")
    last = state["last_harass_tick"].get(t_id, 0)
    if tick - last < HARASSMENT_COOLDOWN:
        from brain import agent_wake
        agent_wake.wake_at(c, world, agent_wake.at_tick(world, last + HARASSMENT_COOLDOWN), "harass_cooldown")
        return

    act_type = _drive_to_act(drive)
    concealment = _compute_concealment(c)

    _execute_harassment(c, target, act_type, concealment, world)
    state["last_harass_tick"][t_id] = tick


def tick_harassment_daily(world):
    """
    Daily: decay porn_habit, reset sessions_today.
    Called from sim_loop daily bucket.
    """
    for c in world.get("characters", {}).values():
        state = c.get("intoxication_state")
        if not state:
            continue
        state["porn_habit"]    = max(0.0, state["porn_habit"] - PORN_HABIT_DECAY)
        state["sessions_today"] = 0
        _recompute_libido_boost(c)


def get_harassment_context(c, world):
    """Context lines for LLM."""
    lines = []
    state = c.get("intoxication_state", {})

    al = state.get("alcohol_level", 0.0)
    dl = state.get("drug_level",    0.0)
    ph = state.get("porn_habit",    0.0)
    lb = state.get("libido_boost",  0.0)

    imp    = c.get("impulse_state", {})
    sexism = imp.get("sexism_level", 0.0)
    sc     = imp.get("self_control", 0.5)

    intox = min(1.0, al + dl)
    if al >= 0.25:
        lines.append(
            f"Intoxicated (alcohol level {al:.2f}) — inhibitions lowered, "
            "libido elevated, self-control impaired."
        )
    if intox >= INTOX_CRAWL_THRESHOLD:
        lines.append(
            "Severely intoxicated — barely able to stand or speak coherently, "
            "at real risk of blacking out."
        )
    elif intox >= 0.5:
        lines.append(
            "Very drunk/high — mood swings between reckless euphoria and sudden "
            "aggression or self-pitying depression are plausible; slurred, blunt, "
            "or provocative speech is likely."
        )
    elif intox >= INTOX_POSTURE_THRESHOLD:
        lines.append(
            "Buzzed — looser-lipped and bolder than usual, mildly more likely to "
            "say something crude or provoking without meaning to."
        )
    if dl >= 0.20:
        lines.append(
            f"Under influence of drugs (level {dl:.2f}) — significantly impaired judgement."
        )
    if ph >= 0.40:
        lines.append(
            f"Heavy pornography habit ({ph:.2f}) — conditioned to view partners as objects; "
            "feeds into sexist attitudes and reduced empathy."
        )
    if lb >= 0.25 and (sexism >= 0.40 or sc <= 0.35):
        drive = _compute_harassment_drive(c)
        if drive >= DRIVE_CRUDE_REMARK:
            lines.append(
                f"Harassment drive {drive:.2f}: likely to make inappropriate advances, "
                f"crude remarks, or act on sexual impulses with little restraint "
                f"(sexism={sexism:.2f}, self-control={sc:.2f})."
            )
    return lines


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _recompute_libido_boost(c):
    state  = c["intoxication_state"]
    al     = state.get("alcohol_level", 0.0)
    dl     = state.get("drug_level",    0.0)
    ph     = state.get("porn_habit",    0.0)
    boost  = (ALCOHOL_LIBIDO_BOOST * al
              + DRUG_LIBIDO_BOOST  * dl
              + PORN_LIBIDO_BOOST  * ph)
    state["libido_boost"] = min(1.0, boost)


def _apply_intoxication_posture(c, world):
    """Posture/effects ladder driven by intoxication_pct (decision #12).
    Mirrors health.py::apply_severity_consequences' priority-ladder shape,
    but for intoxication instead of severity -- and, like that function,
    never overrides a real injury/emergency posture (checked via the
    same active_emergencies signal apply_severity_consequences itself
    reads, so a badly hurt-AND-drunk character stays on the more urgent
    injury posture)."""
    from systems.posture import set_posture

    if not c.get("alive", True):
        return

    state = c.get("intoxication_state", {})
    intox = min(1.0, state.get("alcohol_level", 0.0) + state.get("drug_level", 0.0))

    # Hangover bookkeeping -- track how long intoxication stayed above the
    # posture threshold so the comedown disease (decision #13) can last
    # exactly that long once it drops back below.
    since = state.get("over_threshold_since_sim_time")
    sim_time = world.get("sim_time", 0.0)
    if intox >= INTOX_POSTURE_THRESHOLD and since is None:
        state["over_threshold_since_sim_time"] = sim_time
    elif intox < INTOX_POSTURE_THRESHOLD and since is not None:
        hours_over = max(0.0, (sim_time - since) / 3600.0)
        state["over_threshold_since_sim_time"] = None
        if hours_over >= 0.5:
            _apply_hangover(c, world, hours_over)

    if intox < INTOX_POSTURE_THRESHOLD:
        if c.get("posture") == "intoxicated":
            set_posture(c, world, "standing")
        return

    # Never override a real injury/emergency posture -- severity takes
    # priority (apply_severity_consequences runs its own tick and will keep
    # re-asserting crawling/incapacitated as needed).
    em = c.get("health_state", {}).get("active_emergencies", {})
    if em or c.get("posture") in ("crawling", "incapacitated"):
        return

    if intox >= INTOX_INCAPACITATED_THRESHOLD:
        set_posture(c, world, "incapacitated")
        return
    if intox >= INTOX_CRAWL_THRESHOLD:
        set_posture(c, world, "crawling")
        return

    # 0.25-0.85 band: the "intoxicated" stance, plus small per-tick fall/
    # vomit risk that scales with how far into the band the character is.
    if c.get("posture") not in ("intoxicated",):
        set_posture(c, world, "intoxicated")

    band_frac = (intox - INTOX_POSTURE_THRESHOLD) / (INTOX_CRAWL_THRESHOLD - INTOX_POSTURE_THRESHOLD)
    from brain import agent_wake              # per-tick chances, drawn ahead (the update need not run every tick)
    if agent_wake.chance(c, world, "intox_fall", _INTOX_FALL_CHANCE_PER_TICK * (1 + band_frac)):
        from systems.reactions import push_reaction
        push_reaction(c, "wince", world.get("tick", 0))
    if agent_wake.chance(c, world, "intox_vomit", _INTOX_VOMIT_CHANCE_PER_TICK * (1 + band_frac)):
        from systems.reactions import push_reaction
        push_reaction(c, "vomit", world.get("tick", 0))


def _apply_hangover(c, world, duration_hours):
    """New passive 'hangover' disease lasting exactly as long as
    intoxication stayed above the posture threshold. physical_health_
    templates has no per-instance dynamic-duration field, so expiry is
    tracked here directly (sim_time-based, per decision #0) and checked
    each tick from _check_hangover_expiry below -- self_resolves/curable
    are both false on the template so _check_recoveries never touches it."""
    conditions = c.setdefault("physical_health", [])
    if "hangover" not in conditions:
        conditions.append("hangover")
    state = c.setdefault("condition_state", {}).setdefault("hangover", {
        "severity_index": 0.0, "days_elapsed": 0,
    })
    state["hangover_expires_sim_time"] = world.get("sim_time", 0.0) + duration_hours * 3600.0


def _check_hangover_expiry(c, world):
    if "hangover" not in c.get("physical_health", []):
        return
    state = c.get("condition_state", {}).get("hangover", {})
    expires = state.get("hangover_expires_sim_time")
    if expires is not None and world.get("sim_time", 0.0) >= expires:
        c["physical_health"].remove("hangover")
        c.get("condition_state", {}).pop("hangover", None)


def _compute_harassment_drive(c):
    """
    harassment_drive = effective_libido × sexism_level × (1 - self_control)
    """
    profile  = c.get("attraction_profile") or {}
    base_lib = profile.get("libido", 0.50)
    boost    = c.get("intoxication_state", {}).get("libido_boost", 0.0)
    eff_lib  = min(1.0, base_lib + boost)

    imp      = c.get("impulse_state", {})
    sexism   = imp.get("sexism_level", 0.0)
    sc       = imp.get("self_control", 0.5)

    return eff_lib * sexism * (1.0 - sc)


def _compute_concealment(c):
    """
    How much the character tries to hide the harassment.
    0 = completely open/blatant; 1 = covert.
    """
    imp  = c.get("impulse_state", {})
    sc   = imp.get("self_control", 0.5)
    al   = c.get("intoxication_state", {}).get("alcohol_level", 0.0)
    dl   = c.get("intoxication_state", {}).get("drug_level",    0.0)
    return sc * (1.0 - al) * (1.0 - dl * 0.5)


def _drive_to_act(drive):
    if drive >= DRIVE_EXPLICIT_PROP:
        return "explicit_proposition"
    elif drive >= DRIVE_UNWANTED_TOUCH:
        return "unwanted_touch"
    elif drive >= DRIVE_CRUDE_REMARK:
        return "crude_remark"
    else:
        return "lewd_stare"


def _pick_target(harasser, world):
    """
    Pick a nearby female (or same-sex if gay) adult character as target.
    Prefers strangers or low-relationship characters (less social inhibition).
    """
    h_id  = harasser.get("id", "")
    h_sex = harasser.get("sex", "male")
    h_ori = harasser.get("sexual_orientation", "heterosexual")
    loc   = harasser.get("current_location")
    if not loc:
        return None

    by_loc = world.get("characters_by_location", {})
    chars  = world.get("characters", {})
    nearby = [chars.get(cid) for cid in by_loc.get(loc, []) if cid != h_id]
    nearby = [c for c in nearby if c and c.get("age", 0) >= 18]

    # Filter by orientation
    if h_ori in ("heterosexual",):
        targets = [c for c in nearby if c.get("sex") in ("female", "intersex")]
    elif h_ori == "homosexual":
        targets = [c for c in nearby if c.get("sex") == h_sex]
    else:
        targets = [c for c in nearby if c.get("sex") in ("female", "intersex", h_sex)]

    if not targets:
        return None

    # Prefer targets with lower relationship trust (harasser is less inhibited toward strangers)
    def trust_score(t):
        rel = harasser.get("relationships", {}).get(t.get("id", ""), {})
        return rel.get("trust", 0)

    targets.sort(key=trust_score)
    return targets[0]


def _execute_harassment(harasser, target, act_type, concealment, world):
    h_id = harasser.get("id", "")
    t_id = target.get("id",   "")
    tick = world.get("tick",   0)

    # Trauma on target
    severity = TRAUMA_BY_ACT.get(act_type, 0.04)
    try:
        from systems.trauma import add_trauma_event
        add_trauma_event(target, f"harassment_{act_type}", h_id, world,
                         severity_override=severity)
    except Exception:
        pass

    # Grievance: target holds grievance against harasser
    try:
        from systems.grievances import add_grievance
        add_grievance(target, h_id, "sexual_harassment", world)
    except Exception:
        pass

    # Self-confidence hit for target
    sc_hit = {"lewd_stare": 0.01, "crude_remark": 0.02,
              "unwanted_touch": 0.03, "explicit_proposition": 0.02}
    target["self_confidence"] = max(
        0.05, target.get("self_confidence", 0.60) - sc_hit.get(act_type, 0.02)
    )

    # Reputation damage if witnessed (low concealment or witnessed)
    if concealment < 0.50 or act_type in ("unwanted_touch", "explicit_proposition"):
        loc = harasser.get("current_location")
        if loc:
            observers = [
                cid for cid in world.get("characters_by_location", {}).get(loc, [])
                if cid not in (h_id, t_id)
            ]
            if observers or concealment < 0.25:
                try:
                    from systems.reputation import apply_reputation_event
                    rep_event = REP_DAMAGE_BY_ACT.get(act_type, "sexual_harassment")
                    apply_reputation_event(harasser, rep_event, world)
                except Exception:
                    pass

                # Gossip: witnesses tell others
                if observers and act_type in ("unwanted_touch", "explicit_proposition"):
                    try:
                        from core.events import emit
                        emit("social_transgression_gossip", {
                            "transgressor_id": h_id,
                            "victim_id":       t_id,
                            "gossiper_id":     observers[0],
                            "severity":        severity * 12,
                            "tick":            tick,
                        }, world)
                    except Exception:
                        pass

    # Target's partner gets anger
    _notify_partner(target, h_id, act_type, world)

    # Emit event for LLM awareness
    try:
        from core.events import emit
        emit("harassment_act", {
            "harasser_id":  h_id,
            "target_id":    t_id,
            "act_type":     act_type,
            "concealment":  round(concealment, 2),
            "tick":         tick,
        }, world)
    except Exception:
        pass


def _notify_partner(target, harasser_id, act_type, world):
    """If target has a partner, they get an anger grievance against the harasser."""
    t_rels = target.get("relationships", {})
    chars  = world.get("characters", {})
    for pid, rel in t_rels.items():
        if rel.get("relationship_type") in ("partner", "spouse", "boyfriend", "girlfriend"):
            partner = chars.get(pid)
            if partner:
                try:
                    from systems.grievances import add_grievance
                    add_grievance(partner, harasser_id, "partner_harassed", world)
                    # Anger pressure spike
                    from systems.impulse import bump_anger
                    bump_anger(partner, world, 0.20)
                except Exception:
                    pass
            break


from core import scheduler as _scheduler      # noqa: E402
_scheduler.register("intox", _on_intox_timer)
