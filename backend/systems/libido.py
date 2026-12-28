"""
systems/libido.py

Standalone sexual-release need, deliberately separate from
intimacy.py's relationship-scoped arousal_level (which only rises from
partnered contact, per-pair). Rather than a steady drip, this models
"hornier than usual" days: a small daily roll into a multi-day spike,
weighted by the character's own attraction_profile.libido. What a
spiking character actually DOES about it (spouse first, then a booty
call, then masturbation with privacy) lives in systems/sexual_release.py
-- this module is just the need itself, its build-up, and its context
narration.

c["libido_state"] = {
    "baseline":          0-1, slow personal average, seeded from
                          attraction_profile.libido,
    "current":            0-1, today's actual level (baseline + spike),
    "spike_until_tick":   int | None,
    "denied_count":       consecutive failed release attempts THIS
                          spike (systems/sexual_release.py bumps this;
                          feeds stress and, eventually, the Phase D
                          prostitute-hiring gate),
    "last_release_tick":  int | None,
}

Day-gated by world["calendar"]'s actual date (mirrors
systems/expectations.py's period-key approach) rather than a raw tick
count -- this codebase's CADENCE constants don't reliably mean what
their comments claim in real elapsed time (confirmed inconsistent
against TICK_RATE_SECONDS=1 elsewhere this session), so "roll once per
day" is gated on the calendar actually advancing a day, decoupled from
however often sim_loop happens to call tick_libido().
"""

import random

SPIKE_DAILY_CHANCE_BASE = 0.04     # per sim-day, scaled by libido below
SPIKE_DURATION_DAYS     = (2, 5)
SPIKE_BONUS             = 0.4
DENIAL_STRESS_DELTA     = 4.0
TICKS_PER_DAY           = 86400    # 1 tick == 1 sim-second, confirmed elsewhere this session

SEEK_RELEASE_THRESHOLD  = 0.55
RELEASED_BELOW          = 0.40

# ── sexual tension (the user, 2026-12-01: "make both men and women (grown ups) have stronger sexual needs, and everyday
# it should stack up as sexual tension every time such urges go unmet, and with each time it gets more a need for
# sexual release rather than intimacy") ────────────────────────────────────────────────────────────────────────────
#
#   state["tension"]      the "libido" meter (systems/meters.py shows it as 1-100; the user, 2026-12-28: "change whatever
#                         we do atm to be the same sort of meter"): its points an hour are in meter_templates, and traits,
#                         impressions and activities move it like any other. Kept here as 0-1. Builds every sim hour for every adult, faster with a high libido (and during a spike);
#                         released by sex (to 0) or masturbation (nearly 0). Past SEEK_RELEASE_THRESHOLD they want it
#                         dealt with: the "Relieve Sexual Tension" intention (partner, booty call, alone and private).
#   state["unmet_days"]   days in a row that ended with the urge there and nothing done about it -- each one stacks
#                         more tension on (UNMET_DAY_BONUS) and tips what they want from closeness toward release.
#   release_share(c)      0-1: how much of it is about release rather than intimacy (grows with unmet_days). Sex meets
#                         both; masturbation meets the intimacy need too once it's mostly about release.
PER_HOUR                = 2.3      # if meter_templates has none: points an hour for someone average (55 a day)
SPIKE_TENSION_FACTOR    = 2.0      # a "hornier than usual" spell doubles the build-up
UNMET_DAY_BONUS         = 0.10     # each day that ends unmet stacks this much on top
SOLO_LEFTOVER           = 0.05     # masturbation takes the edge off, not quite all of it
ADULT_AGE               = 18
LOOK_EVERY_S            = 1800     # how often building tension is looked at while it's under the threshold


def _day_key(calendar):
    if not calendar:
        return None
    return f"{calendar.get('year', 0):04d}-{calendar.get('month', 0):02d}-{calendar.get('day', 0):02d}"


def ensure_libido_state(c):
    base = (c.get("attraction_profile") or {}).get("libido", 0.5)
    return c.setdefault("libido_state", {
        "baseline":          base,
        "current":           base,
        "spike_until_tick":  None,
        "denied_count":      0,
        "last_release_tick": None,
        "_last_roll_day":    None,
    })


def is_spiking(c):
    return bool((c.get("libido_state") or {}).get("spike_until_tick"))


def is_adult(c):
    return (c.get("age") or 0) >= ADULT_AGE and c.get("age_group") not in ("child", "teen")


def tension(c):
    return float((c.get("libido_state") or {}).get("tension") or 0.0)


def wants_release(c):
    """Their sexual tension is past the point of wanting it dealt with (or they're in a spike) -- adults only."""
    if not is_adult(c):
        return False
    return tension(c) >= SEEK_RELEASE_THRESHOLD or is_spiking(c)


def release_share(c):
    """0-1: how much of what they want is release rather than intimacy -- grows with every day it goes unmet."""
    state = c.get("libido_state") or {}
    days = int(state.get("unmet_days") or 0)
    tilt = float(state.get("romance_tilt") or 0.0)     # resentment / an unmet score -> release; warmth -> closeness
    return round(max(0.0, min(1.0, 0.2 + 0.2 * days + tilt)), 2)


def add_points(c, by, world=None):
    """Points (0-100) on the libido meter (systems/meters.py::add, which has counted their traits)."""
    if not is_adult(c):
        return
    state = ensure_libido_state(c)
    state["tension"] = round(max(0.0, min(1.0, tension(c) + by / 100)), 4)
    if state["tension"] >= SEEK_RELEASE_THRESHOLD:
        state["_look_at"] = None                          # looked at right away


def tension_rate_per_day(c, world=None):
    lib = max(0.0, min(1.0, (c.get("attraction_profile") or {}).get("libido", 0.5)))
    from systems.meters import meters, modifier
    per_hour = (meters(world).get("libido") or {}).get("per_hour") or {}
    asleep = (c.get("activity") or {}).get("type") in ("sleep", "nap")
    rate = float(per_hour.get("asleep" if asleep and "asleep" in per_hour else "awake", PER_HOUR)) * 24 / 100
    rate *= (0.30 + 0.50 * lib) / 0.55 * modifier(c, "libido", world)       # the person they are, then their traits
    from systems.romance_intimacy import drive_factor    # mood: stress, sadness, tiredness slow it; a good mood speeds it
    return rate * (SPIKE_TENSION_FACTOR if is_spiking(c) else 1.0) * drive_factor(c, None)


def tick_libido(world, entry=None):
    """Call on any reasonably frequent cadence (see sim_loop.py) -- the
    actual once-per-day roll is gated internally by calendar date, not
    by call frequency."""
    calendar = world.get("calendar", {})
    day_key = _day_key(calendar)
    if day_key is None:
        return
    tick = world.get("tick", 0)

    for c in world.get("characters", {}).values():
        _libido_step(c, world, day_key, tick)


def libido_active(c, world):
    """Has libido anything to do for this character now (core/flow.py PERCHAR `libido`): a new day to roll for, a spike
    to end, or a drive high enough to act on -- else the sim time of the next day's roll (core/flow.py PERCHAR)."""
    if c.get("is_offscreen") or not is_adult(c):
        return False
    state = c.get("libido_state")
    if not isinstance(state, dict):
        return True
    if state.get("_last_roll_day") != _day_key(world.get("calendar", {})):
        return True
    if state.get("spike_until_tick") or (state.get("tension") or 0) >= SEEK_RELEASE_THRESHOLD:
        return True
    look_at = state.get("_look_at")
    if "tension" not in state or look_at is None:
        return True                                   # never looked at since tension existed: now
    # tension builds: the next look is a fixed moment set by the last one (a moving "half an hour from now" was pushed
    # back by every check and never came -- live, 2026-12-01: nobody's tension started)
    return min(_next_midnight(world), look_at)


def _next_midnight(world):
    from core.clock import now_ts, seconds_into_day, DAY
    return now_ts(world) + (DAY - seconds_into_day(world))


def libido_for(c, world):
    day_key = _day_key(world.get("calendar", {}))
    if day_key is not None:
        _libido_step(c, world, day_key, world.get("tick", 0))


def _libido_step(c, world, day_key, tick):
    if c.get("is_offscreen") or not is_adult(c):
        return
    state = ensure_libido_state(c)
    if "tension" not in state:
        state["tension"] = round(0.6 * float(state.get("current") or 0.0), 4)   # a start from how they've been lately
    state.setdefault("unmet_days", 0)

    # the build-up since the last look (capped: a character offscreen for a week doesn't come back at 1.0 from it alone)
    last = state.get("_tension_tick")
    if last is not None and tick > last:
        days = min(1.0, (tick - last) / TICKS_PER_DAY)
        state["tension"] = round(min(1.0, state["tension"] + days * tension_rate_per_day(c, world)), 4)
    state["_tension_tick"] = tick
    try:
        from core.clock import now_ts
        state["_look_at"] = now_ts(world) + LOOK_EVERY_S
    except Exception:                                     # noqa: BLE001
        state["_look_at"] = None

    if state.get("spike_until_tick") and tick >= state["spike_until_tick"]:
        state["spike_until_tick"] = None
        state["denied_count"] = 0

    if state.get("_last_roll_day") != day_key:
        if state.get("_last_roll_day") is not None:
            if state["tension"] >= SEEK_RELEASE_THRESHOLD:
                # a day that ended with the urge there and nothing done about it: it stacks up
                state["unmet_days"] = int(state.get("unmet_days") or 0) + 1
                state["tension"] = round(min(1.0, state["tension"] + UNMET_DAY_BONUS), 4)
        state["_last_roll_day"] = day_key
        libido_trait = (c.get("attraction_profile") or {}).get("libido", 0.5)
        if not state.get("spike_until_tick"):
            if random.random() < SPIKE_DAILY_CHANCE_BASE * (0.3 + libido_trait):
                days = random.randint(*SPIKE_DURATION_DAYS)
                state["spike_until_tick"] = tick + days * TICKS_PER_DAY

    state["current"] = round(min(1.0, max(state["tension"], state["baseline"] +
                                  (SPIKE_BONUS if state.get("spike_until_tick") else 0.0))), 3)

    if wants_release(c):
        from systems.persistent_desires import add_desire
        add_desire(c, "seek_sexual_release", importance=state["current"])

        # Autonomous, once-per-day attempt while spiking -- mirrors
        # this codebase's existing pattern of AI-computed-but-
        # automatically-applied background drives (e.g.
        # attraction.py::recipient_decision(), tick_domestic_control())
        # rather than requiring a dedicated LLM action every roll.
        # See systems/sexual_release.py for the actual cascade.
        # With "Relieve Sexual Tension" live (simulations/default/behaviour.json) the autopilot's ActionPlans
        # decide what to do -- partner, booty call, or somewhere private -- and walk there, one activity at a
        # time; the old in-place cascade below only runs while that intention is not live.
        from brain.actionplans.runner import live_intention_for
        if live_intention_for(world, "seek_sexual_release"):
            if not any(i.get("type") == "seek_sexual_release" for i in c.get("active_intentions") or []):
                from brain.intentions import add_intention
                add_intention(c, {"type": "seek_sexual_release", "category": "private",
                                  "priority": int(40 + 40 * state["tension"]),
                                  "reason": "sexually frustrated" if release_share(c) >= 0.6 else "wanting closeness"})
            return
        try:
            from systems.sexual_release import attempt_release
            attempt_release(c, world)
        except Exception:
            pass


def note_denied(c, world):
    """A release attempt (spouse unwilling, no FWB prospects, or no
    privacy for masturbation) failed -- see systems/sexual_release.py.
    Builds real stress, the gate Phase D's prostitute-hiring desire
    watches."""
    state = ensure_libido_state(c)
    state["denied_count"] = state.get("denied_count", 0) + 1
    c["stress"] = min(100.0, c.get("stress", 0.0) + DENIAL_STRESS_DELTA)


def note_released(c, world, how="sex"):
    """Released -- how: "sex" (with someone: tension gone, the intimacy need met too) or "solo" (masturbation: nearly
    all of the tension; the intimacy need only counts as met once it had become mostly about release)."""
    state = ensure_libido_state(c)
    share = release_share(c)
    state["denied_count"] = 0
    state["last_release_tick"] = world.get("tick", 0)
    state["last_release_how"] = how
    state["spike_until_tick"] = None
    state["tension"] = SOLO_LEFTOVER if how == "solo" else 0.0
    state["unmet_days"] = 0
    state["_tension_tick"] = world.get("tick", 0)
    state["current"] = state["baseline"]
    if how != "solo" or share >= 0.6:
        try:
            from systems.lt_needs import satisfy_lt_need
            satisfy_lt_need(c, "intimacy", world)
        except Exception:                                 # noqa: BLE001
            pass


def note_closeness(c, world):
    """Sex that didn't end in release: closeness, and some of the edge off."""
    state = ensure_libido_state(c)
    state["tension"] = round(state.get("tension", 0.0) * 0.6, 4)
    try:
        from systems.lt_needs import satisfy_lt_need
        satisfy_lt_need(c, "intimacy", world)
    except Exception:                                     # noqa: BLE001
        pass


def get_libido_context(c, world, listener=None):
    """LLM context -- what their sexual tension feels like, once it's there (adults only): closeness wanted while it's
    fresh, release once it has gone unmet for days. listener: pass the other conversation participant to get the
    same-sex-only cruder/sexist-remark hint (impulse_state["sexism_level"], drifted by harassment.py::on_porn_session())."""
    if not is_adult(c):
        return {}
    state = c.get("libido_state") or {}
    t = state.get("tension") or 0.0
    if t < 0.35 and not state.get("spike_until_tick"):
        return {}
    days = int(state.get("unmet_days") or 0)
    share = release_share(c)
    if t < SEEK_RELEASE_THRESHOLD:
        lines = ["in the mood for some physical closeness lately"]
    elif share < 0.6:
        lines = ["wanting intimacy -- craving closeness and sex with someone; more likely to flirt or pursue a partner"]
    else:
        lines = [f"sexually frustrated ({days} day{'s' if days != 1 else ''} without any release) -- it's less about "
                 "closeness now and more about simply needing release; restless, easily distracted, more likely to "
                 "flirt, pursue someone, or find a private moment alone"]
    if listener and listener.get("sex") == c.get("sex"):
        sexism = c.get("impulse_state", {}).get("sexism_level", 0.0)
        if sexism > 0.15:
            lines.append(
                "talking to someone of the same sex -- might make cruder, more "
                "sexist remarks or suggestions about pursuing women/men, or "
                "suggest going out somewhere together to try to meet someone"
            )
    return {"libido": lines}
