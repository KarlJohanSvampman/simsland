"""
lt_needs.py — long-term need tracking and frustration system.

Each character has c["lt_needs"]:
  {
    "socialize":   {"points": 25, "last_satisfied_tick": 0, "week_count": 0, "frustration": 0.0},
    "exercise":    {"points": 15, ...},
    ...
  }

- "points" comes from a 100-point budget distributed at character creation.
  A need with 0 points is ignored.
- "last_satisfied_tick" is updated when a satisfying activity completes.
- "week_count" resets each game week; tracks how many times satisfied this week.
- "frustration" (0-1) accumulates as the need goes unmet. At high frustration it
  raises emotional_temperature baseline and stress.

Called from sim_loop on a slow cadence (e.g., every 30 sim-minutes).
"""

import math
import random

# Game ticks per week (1 tick = 1 sec, 1 game-min = 60 ticks, week = 10080 game-min)
TICKS_PER_GAME_MINUTE = 60
TICKS_PER_GAME_WEEK   = TICKS_PER_GAME_MINUTE * 60 * 24 * 7   # 3,628,800

# How many satisfying events per week are "enough" (scaled by points)
# A 100-pt need wants 3 satisfactions/week; a 20-pt need wants 1.
def weekly_target(points):
    return max(1, round(points / 33))

# Frustration accrues per tick when unmet. Decays when met.
FRUSTRATION_ACCRUAL_PER_TICK = 1 / (TICKS_PER_GAME_WEEK * 2)  # full frustration = 2 weeks unmet
FRUSTRATION_DECAY_ON_SATISFY = 0.4
LT_INTENTION_AT = 0.3      # frustration from which a long-term need becomes a want on the list
MAX_INTENTIONS = 20        # brain/agent_loop.py caps the list at this many


# ── DEFAULT NEED BUDGET DISTRIBUTION ─────────────────────────────────────────
# Used when character is created without a personalised budget.
# Traits can shift weights later.
DEFAULT_BUDGET_WEIGHTS = {
    "socialize":   20,
    "exercise":    15,
    "creative":    10,
    "nature":      10,
    "learning":     8,
    "romance":      8,
    "intimacy":     7,
    "solitude":     7,
    "spirituality": 5,
    "purpose":      5,
    "adventure":    3,
    "play":         2,
}

def distribute_lt_needs(c, budget=100, world=None):
    """
    Assign c["lt_needs"] based on a personalised 100-point budget.
    If the character already has lt_needs with non-zero points, skip.
    """
    existing = c.get("lt_needs", {})
    if any(v.get("points", 0) > 0 for v in existing.values()):
        return

    # Start from default weights
    weights = dict(DEFAULT_BUDGET_WEIGHTS)

    # Trait modifiers
    traits = c.get("traits", [])
    if "introvert" in traits:
        weights["solitude"] = weights.get("solitude", 7) + 15
        weights["socialize"] = max(0, weights.get("socialize", 20) - 10)
    if "extrovert" in traits:
        weights["socialize"] = weights.get("socialize", 20) + 15
        weights["solitude"]  = max(0, weights.get("solitude", 7) - 5)
    if "athletic" in traits or "disciplined" in traits:
        weights["exercise"] = weights.get("exercise", 15) + 12
    if "lazy" in traits or "apathetic" in traits:
        weights["exercise"] = max(0, weights.get("exercise", 15) - 8)
    if "creative" in traits:
        weights["creative"] = weights.get("creative", 10) + 12
    if "curious" in traits or "intellectual" in traits:
        weights["learning"] = weights.get("learning", 8) + 10
    if "spiritual" in traits:
        weights["spirituality"] = weights.get("spirituality", 5) + 15
    if "romantic" in traits:
        weights["romance"] = weights.get("romance", 8) + 10
        weights["intimacy"] = weights.get("intimacy", 7) + 8
    if "adventurous" in traits or "thrill_seeking" in traits:
        weights["adventure"] = weights.get("adventure", 3) + 12
    if "nature_lover" in traits:
        weights["nature"] = weights.get("nature", 10) + 12
    if "playful" in traits:
        weights["play"] = weights.get("play", 2) + 10

    # Confirmed live bug: a young child (Dennis Davis, 5 years old) had
    # real, LLM-surfaced "seek_romance"/"seek_intimacy" intentions --
    # romance/intimacy weights had no age gate at all, unlike every other
    # age-inappropriate-content gate this codebase already has elsewhere
    # (expectations.py's cohabiting tag, character_gen.py's belief/
    # persona generation, ...). Zeroed for a child regardless of trait
    # modifiers above (placed last so it always wins); their share is
    # simply redistributed across the remaining categories below rather
    # than needing a second budget re-balance.
    #
    # Confirmed live bug (player report): same gap for "exercise" (a
    # 6-year-old had a real "physical exercise" want that resolved into
    # doing sit-ups) and for "spirituality"/"purpose" -- a structured
    # fitness regimen and an identity-level "sense of purpose" search are
    # both adult-typical, not something a young child forms an unmet-need
    # frustration over. See context_builder.py's matching is_child gate
    # on the raw jog/sit_ups/chin_ups/lift_weights actions -- that one
    # stops a child from being offered the action even opportunistically;
    # this one stops the underlying "want" (and its frustration/stress
    # buildup) from ever being generated for them in the first place.
    if c.get("age_group") == "child":
        weights["romance"] = 0
        weights["intimacy"] = 0
        weights["exercise"] = 0
        weights["spirituality"] = 0
        weights["purpose"] = 0

    # Normalise to budget
    total = sum(weights.values())
    lt = {}
    remaining = budget
    keys = list(weights.keys())
    for i, k in enumerate(keys):
        if i == len(keys) - 1:
            pts = remaining
        else:
            pts = round(weights[k] / total * budget)
        remaining -= pts
        if pts > 0:
            lt[k] = {
                "points":               pts,
                "last_satisfied_tick":  0,
                "week_count":           0,
                "frustration":          0.0,
                # Confirmed live bug (player report: 8 lt_need intentions
                # all created in the same minute): every category starts
                # from the same last_satisfied_tick=0 and grows frustration
                # via the same formula, so for a fresh character they all
                # cross the intention threshold in lockstep on the same
                # cadence tick. A per-category random phase offset spreads
                # out when each one's "overdue" clock effectively starts,
                # so needs come up for real one at a time instead of as a
                # single simultaneous batch.
                "phase_offset_ticks":   random.randint(0, TICKS_PER_GAME_WEEK),
            }

    c["lt_needs"] = lt


# ── TICK UPDATE ───────────────────────────────────────────────────────────────

def update_lt_needs(c, world):
    """
    Update frustration for each long-term need. Call on slow cadence (~30 game-min).
    """
    lt   = c.get("lt_needs", {})
    tick = world.get("tick", 0)

    total_frustration = 0.0

    for need_id, nd in lt.items():
        pts = nd.get("points", 0)
        if pts == 0:
            continue

        # Migration backfill for characters generated before phase
        # offsets existed -- without this, every already-live character
        # keeps the old lockstep behavior forever (a phase_offset_ticks
        # of 0 is a valid roll too, so this only fires for genuinely
        # missing entries, not to "fix" an unlucky 0).
        if "phase_offset_ticks" not in nd:
            nd["phase_offset_ticks"] = random.randint(0, TICKS_PER_GAME_WEEK)

        # Frustration grows proportional to need weight and time since last satisfied
        ticks_since = tick - nd.get("last_satisfied_tick", 0)
        # If never satisfied and tick=0, don't penalise immediately
        if nd.get("last_satisfied_tick", 0) == 0 and tick < TICKS_PER_GAME_WEEK:
            ticks_since = 0
        # Per-category phase offset (set once at distribution time) so
        # different needs don't all become "overdue" at the exact same
        # tick -- see distribute_lt_needs()'s comment for why this exists.
        ticks_since += nd.get("phase_offset_ticks", 0)

        max_comfortable = TICKS_PER_GAME_WEEK   # frustration starts after 1 week
        if ticks_since > max_comfortable:
            overdue_fraction = (ticks_since - max_comfortable) / TICKS_PER_GAME_WEEK
            target_frustration = min(1.0, overdue_fraction * (pts / 50))
        else:
            target_frustration = 0.0

        # Lerp toward target
        current = nd.get("frustration", 0.0)
        nd["frustration"] = current + (target_frustration - current) * 0.05

        total_frustration += nd["frustration"] * (pts / 100)

    # Push frustration into stress and emotional temperature
    _apply_lt_frustration(c, total_frustration)


def _unmet_needs_phrase(c):
    worst = sorted(((k, n.get("frustration", 0)) for k, n in (c.get("lt_needs") or {}).items()), key=lambda kv: -kv[1])
    names = [k.replace("_", " ") for k, f in worst[:3] if f > 0.5]
    return "unmet needs: " + ", ".join(names) if names else "unmet needs"


def _apply_lt_frustration(c, total_frustration):
    """total_frustration is 0-1 weighted average. Raise stress + emotional temp."""
    if total_frustration < 0.1:
        return
    stress_bump = total_frustration * 20          # up to +20 stress
    c["stress"] = min(100, c.get("stress", 0) + stress_bump * 0.005)  # gentle drift

    # Raise emotional temperature toward "irritable" baseline
    from brain.emotion import apply_emotion_inertia
    if total_frustration > 0.5:
        apply_emotion_inertia(c, llm_emotion="annoyed", why=_unmet_needs_phrase(c))


# ── SATISFY A NEED ────────────────────────────────────────────────────────────

def satisfy_lt_need(c, need_id, world, hobby_id=None, has_companion=False, via=None):
    """
    via: the activity it was met by -- one the director ruled out for them doesn't count (systems/need_ways.py).
    Call when a character completes an activity that satisfies a long-term need.
    hobby_id: optional — used to route exercise sessions into the exercise system.
    has_companion: True if the character exercised with someone (affects social-only archetype).
    """
    lt = c.get("lt_needs", {})
    if need_id not in lt:
        return

    if via:
        from systems.need_ways import is_out
        if is_out(c, world, need_id, via):
            if need_id == "exercise":                    # it still trains the body
                try:
                    from systems.exercise import complete_exercise_session
                    complete_exercise_session(c, hobby_id or "running", world, has_companion=has_companion)
                except Exception:                        # noqa: BLE001
                    pass
            return

    nd = lt[need_id]
    nd["last_satisfied_tick"] = world.get("tick", 0)
    nd["week_count"] = nd.get("week_count", 0) + 1
    nd["frustration"] = max(0.0, nd["frustration"] - FRUSTRATION_DECAY_ON_SATISFY)

    # Reduce stress slightly
    c["stress"] = max(0, c.get("stress", 0) - 5)

    # The want it raised is seen to: ticked off (brain/intention_history.py) and taken off the list. Live (2026-12-04):
    # nothing ever marked these, so every exercise / creative_outlet / outdoor_time / seek_solitude in the history was
    # "dropped" -- 180 of 346 drops -- even after the jog or the music that met it.
    cfg = _LT_NEED_INTENTION_CONFIG.get(need_id)
    if cfg and nd["frustration"] < LT_INTENTION_AT:
        from brain.intention_history import mark
        from brain.intentions import remove_intention
        if any(i.get("type") == cfg["type"] for i in c.get("active_intentions") or []):
            mark(c, world, cfg["type"], "done", f"made time for {cfg['label']}")
        remove_intention(c, cfg["type"])

    # Exercise need: route into full exercise system
    if need_id == "exercise":
        try:
            from systems.exercise import complete_exercise_session
            ex_hobby = hobby_id or "running"   # default to cardio if no specific hobby
            result   = complete_exercise_session(c, ex_hobby, world,
                                                 has_companion=has_companion)
            # If session was skipped (social-only alone) undo the need satisfaction
            if result.get("status") == "skipped_solo":
                nd["week_count"] = max(0, nd["week_count"] - 1)
                nd["frustration"] = min(1.0, nd["frustration"] + FRUSTRATION_DECAY_ON_SATISFY * 0.5)
        except Exception:
            pass


# ── LT NEED -> INTENTION WIRING ──────────────────────────────────────────────
# Mirrors body_intentions.py's threshold/priority/reason shape. "socialize" is
# deliberately excluded here -- systems/social.py::generate_social_intentions()
# already does the same job for it (and additionally picks a specific contact
# to reach out to), it just wasn't being called from anywhere (see sim_loop.py's
# lt_needs block, where it's now wired in alongside this). Before this, none of
# the 12 lt_needs categories ever produced a real active_intentions entry --
# frustration silently fed stress/mood but never became something a character
# was shown wanting to actually go and do.
_LT_NEED_INTENTION_CONFIG = {
    "exercise":     {"type": "exercise",          "category": "leisure",  "label": "physical exercise"},
    "creative":     {"type": "creative_outlet",   "category": "leisure",  "label": "a creative outlet"},
    "nature":       {"type": "outdoor_time",      "category": "leisure",  "label": "time outdoors"},
    "learning":     {"type": "learn_something",   "category": "identity", "label": "learning something new"},
    "romance":      {"type": "seek_romance",      "category": "social",   "label": "romance"},
    "intimacy":     {"type": "seek_intimacy",     "category": "social",   "label": "intimacy"},
    "solitude":     {"type": "seek_solitude",     "category": "leisure",  "label": "time alone"},
    "spirituality": {"type": "spiritual_practice","category": "identity", "label": "spiritual reflection"},
    "purpose":      {"type": "pursue_purpose",    "category": "identity", "label": "a sense of purpose"},
    "adventure":    {"type": "seek_adventure",    "category": "leisure",  "label": "adventure"},
    "play":         {"type": "play",              "category": "leisure",  "label": "play and fun"},
}


def generate_lt_need_intentions(c, world):
    """
    Turn overdue lt_needs frustration into a real active_intentions entry,
    the same way body_intentions.py does for survival needs. No resolve_
    strategy mapping is needed -- these ride the existing active_intentions
    -> _sec_intentions narration pipeline into LLM context as-is, letting
    the LLM's own action choice decide how (or whether) to act on a Want.
    """
    from brain.intentions import add_intention, remove_intention
    from systems.need_ways import say

    lt = c.get("lt_needs", {})
    for need_id, cfg in _LT_NEED_INTENTION_CONFIG.items():
        nd = lt.get(need_id)
        if not nd or nd.get("points", 0) == 0:
            continue

        frustration = nd.get("frustration", 0.0)
        if frustration < LT_INTENTION_AT:
            # Confirmed live bug: this only ever skipped ADDING a fresh
            # intention here -- an entry already added on some earlier tick
            # (when frustration WAS over 0.3) was never taken back down,
            # even once the need was actually satisfied. A character who'd
            # just done their sit-ups kept being offered "exercise" every
            # idle wake, at a priority computed from the frustration level
            # that no longer applied.
            remove_intention(c, cfg["type"])
            continue

        priority = int(30 + frustration * 45)
        ints = c.get("active_intentions") or []
        if len(ints) >= MAX_INTENTIONS and not any(i.get("type") == cfg["type"] for i in ints):
            # A full list: adding it would only push it (or another low want) straight back off at the next cap
            # (brain/agent_loop.py) -- live, the four leisure wants came and went together every few seconds to minutes.
            continue
        # how they'd go about it: a hobby of theirs more often than not (systems/hobby_time.py), and for something
        # creative how inspired they are (systems/inspiration.py)
        from systems import hobby_time, inspiration
        hobby_time.choose(c, world, need_id)
        extra = hobby_time.say(c, world, need_id)
        if need_id == "creative":
            priority += int((inspiration.level(c) - 50) / 5)          # -6 .. +10
            extra += inspiration.say(c)
        add_intention(c, {
            "type":     cfg["type"],
            "category": cfg["category"],
            "priority": priority,
            "reason":   f"You've been neglecting {cfg['label']} lately -- you want to make time for it." + extra + say(c, world, need_id),
            "source":   "lt_need",
        })


def reset_weekly_counts(c):
    """Call at start of each game week."""
    for nd in c.get("lt_needs", {}).values():
        nd["week_count"] = 0


# ── NEEDS MET BY HOW AN ACTIVITY WAS SPENT ───────────────────────────────────

MADE_SOMETHING = ("paint", "write", "make_drawing", "sing_karaoke")       # met the creative need all along, uncounted
SPENT_MIN_S = 300          # an activity this long or longer counts
NOT_ME_TIME = {"use_toilet", "use_toilet_bowels", "take_shower", "take_bath", "brush_teeth", "wash_hands", "sleep",
               "work", "work_from_home", "work_video_call", "work_phone_call", "do_homework", "homework",
               "dust_and_wipe", "wash_dishes", "clean", "vacuum", "do_laundry", "do_laundry_fill", "cook_recipe",
               "cook", "feed_child", "change_diaper"}


def satisfy_from_activity(c, world, act, activity_type):
    """Time outdoors and time alone are met by WHERE and WITH WHOM something was done, not by an activity of their own.
    Live (2026-12-04): nothing satisfied "nature" or "solitude" at all, so outdoor_time and seek_solitude could only
    ever be dropped (34 and 46 of them)."""
    if activity_type == "do_hobby":
        from systems.hobby_time import activity_done
        activity_done(c, world, act)
    elif activity_type in MADE_SOMETHING:
        satisfy_lt_need(c, "creative", world, via=activity_type)
    if (act.get("duration") or 0) < SPENT_MIN_S:
        return
    try:
        from brain.actionplans.resolvers import is_outdoors, nobody_in_view
        if is_outdoors(c, world):
            satisfy_lt_need(c, "nature", world)
        if activity_type not in NOT_ME_TIME and nobody_in_view(c, world):
            satisfy_lt_need(c, "solitude", world)
    except Exception:
        pass


# ── LT NEED CONTEXT FOR LLM ──────────────────────────────────────────────────

def build_lt_need_context(c):
    """Return text lines describing unfulfilled long-term needs for LLM prompt."""
    lt     = c.get("lt_needs", {})
    issues = []
    for need_id, nd in lt.items():
        pts = nd.get("points", 0)
        if pts == 0:
            continue
        frustration = nd.get("frustration", 0.0)
        if frustration > 0.6:
            issues.append(
                f"You've been neglecting your need for {need_id.replace('_', ' ')} "
                f"for too long — you feel a deep restlessness and frustration about it."
            )
        elif frustration > 0.3:
            issues.append(
                f"You haven't had enough {need_id.replace('_', ' ')} lately "
                f"and it's starting to weigh on you."
            )
    return issues


# ── step 5a: the character's own (core/flow.py PERCHAR "lt_needs") ───────────────────────────────────────────────────

def lt_needs_tick(c, world):
    """One 30-second step of a character's long-term needs: frustration moves toward its target, and the wants it
    raises become intentions."""
    update_lt_needs(c, world)
    if (c.get("lt_needs") or {}).get("creative"):
        from systems.inspiration import tick as inspiration_tick
        inspiration_tick(c, world)
    generate_lt_need_intentions(c, world)


def lt_needs_active(c, world):
    """PERCHAR check: a need still carries frustration, or is overdue (or has never been looked at). Otherwise there is
    nothing to step until the first one becomes overdue: that moment is returned."""
    if c.get("is_workplace_npc"):
        return False
    tick = world.get("tick", 0)
    soonest = None
    for nd in (c.get("lt_needs") or {}).values():
        pts = nd.get("points", 0)
        if pts == 0:
            continue
        if nd.get("frustration", 0.0) > 0.001 or "phase_offset_ticks" not in nd:
            return True
        last = nd.get("last_satisfied_tick", 0)
        since = (0 if (last == 0 and tick < TICKS_PER_GAME_WEEK) else tick - last) + nd.get("phase_offset_ticks", 0)
        if since > TICKS_PER_GAME_WEEK:
            return True
        due = tick + (TICKS_PER_GAME_WEEK - since) + 1
        if last == 0 and tick < TICKS_PER_GAME_WEEK:
            due = max(due, TICKS_PER_GAME_WEEK)
        soonest = due if soonest is None else min(soonest, due)
    if soonest is not None:
        from brain import agent_wake
        return agent_wake.at_tick(world, soonest)       # due from then (core/flow.py PERCHAR: no wake needed)
    return False
