"""
emotion.py — emotional temperature, emotion labels, and persistent moods.

c["emotional_temperature"]  float 0-100 — current arousal/valence blend
c["emotion"]                str   — short label derived from temperature + mood
c["mood"]                   dict  — active persistent mood state or None
c["emotion_causes"]         list  — what moved the temperature, and by how much: [{ts, delta, why}] (newest last)

The temperature relaxes toward a calm baseline (relax(), every update_emotion): stress and sleep debt raise the
baseline, an active mood keeps it inside its range. Until 2026-11-27 the only decay was inside apply_emotion_inertia(),
which hardly ever ran -- every push (a like, a comment, a passive health trait) only ever added heat, and everyone sat
at 100, "furious", about nothing. Every push now goes through nudge() / apply_emotion_inertia(why=...), which records
why; causes() / explain() say what someone is worked up about (the inspector, their own prompt).

c["mood"] is the state that shows (systems/states.py: sad, depressed, cheerful...), which replaced the timed moods of
definitions["mood_templates"] on 2026-12-27.
"""

# ── baseline emotion labels from temperature ──────────────────────────────────
EMOTION_TEMP = {
    "ecstatic":   95,
    "euphoric":   88,
    "excited":    78,
    "cheerful":   65,
    "content":    50,
    "calm":       35,
    "neutral":    20,
    "bored":      25,
    "melancholy": 40,
    "anxious":    55,
    "annoyed":    60,
    "sad":        45,
    "angry":      72,
    "furious":    88,
    "fearful":    70,
    "smug":       55,
    "suspicious": 50,
    "awkward":    45,
    "curious":    35,
    "warm":       28,
    "agony":      92,
}

# ── temperature → label map (sorted by threshold descending) ─────────────────
_TEMP_TO_LABEL = [
    (90, "furious"),
    (78, "angry"),
    (65, "annoyed"),
    (55, "anxious"),
    (45, "irritable"),
    (35, "content"),
    (22, "calm"),
    (0,  "calm"),
]


def _temp_to_emotion(temp, active_mood=None):
    """Derive an emotion label from temperature, modulated by active mood."""
    if active_mood and active_mood.get("emotion"):             # sad, cheerful...: the state says how it reads
        return active_mood["emotion"] if temp < 72 else "angry" if temp < 88 else "furious"
    if active_mood:
        flags = active_mood.get("behavior_flags", [])
        if "depressed" in flags:
            return "sad"
        if "grieving" in flags:
            return "sad"
        if "furious" in flags and temp > 70:
            return "furious"
        if "cheerful" in flags and temp < 50:
            return "cheerful"
        if "anxious" in flags and temp > 45:
            return "anxious"
        if "lonely" in flags and temp < 50:
            return "lonely"
        if "focused" in flags and temp < 40:
            return "focused"

    for threshold, label in _TEMP_TO_LABEL:
        if temp >= threshold:
            return label
    return "calm"


# ── inertia / drift ───────────────────────────────────────────────────────────

def apply_emotion_inertia(c, llm_emotion=None, why=None, world=None):
    """
    Drift emotional_temperature toward an emotion's temperature (EMOTION_TEMP). Volatility modulates how fast it
    shifts. `why` is recorded as the cause (emotion_causes). Stress and sleep debt work through relax()'s baseline.
    """
    before     = float(c.get("emotional_temperature", 20))
    current    = before
    volatility = float(c.get("volatility", 0.5))

    if llm_emotion:
        target  = EMOTION_TEMP.get(llm_emotion, current)
        current = current * (1 - 0.25 * volatility) + target * (0.25 * volatility)

    c["emotional_temperature"] = _clamp_to_mood(c, max(0.0, min(100.0, current)))
    if why:
        _note_cause(c, c["emotional_temperature"] - before, why, world)


# ── pushes, and what they were about ─────────────────────────────────────────

CAUSES_KEPT = 16
CAUSE_HALF_LIFE_S = 2 * 3600        # how long a reason keeps counting, halving every two sim hours
RELAX_HALF_LIFE_S = 45 * 60         # the temperature halves its distance to the baseline every 45 sim minutes
BASELINE = 30.0


def _clamp_to_mood(c, temp):
    mood = c.get("mood")
    if mood:
        lo, hi = mood.get("emotional_temperature_range", [0, 100])
        return max(lo, min(hi, temp))
    return temp


def _note_cause(c, delta, why, world=None):
    if not why or abs(delta) < 0.05:
        return
    causes_ = c.setdefault("emotion_causes", [])
    causes_.append({"ts": round(_now_ts(c, world), 1), "delta": round(delta, 2), "why": str(why)[:160]})
    del causes_[:-CAUSES_KEPT]


def nudge(c, delta, why, world=None):
    """Move the temperature by `delta` (clamped 0-100 and to the mood's range) and record why."""
    before = float(c.get("emotional_temperature", 20))
    c["emotional_temperature"] = _clamp_to_mood(c, max(0.0, min(100.0, before + delta)))
    _note_cause(c, c["emotional_temperature"] - before, why, world)
    return c["emotional_temperature"]


def baseline(c):
    """Where the temperature settles on its own: calm, raised by stress and by sleep debt."""
    stress = float(c.get("stress", 0) or 0)
    sleep_debt = float((c.get("body") or {}).get("sleep_debt", 0) or 0)
    return min(75.0, BASELINE + max(0.0, stress - 40) * 0.5 + max(0.0, sleep_debt - 25) * 0.25)


def relax(c, world=None):
    """Toward the baseline, by how much sim time has passed since the last time (lazy: the same however often it
    runs), then inside the active mood's range."""
    now = _now_ts(c, world)
    last = c.get("_emotion_relax_ts")
    c["_emotion_relax_ts"] = now
    temp = float(c.get("emotional_temperature", 20) or 20)
    if last is not None and now > last:
        dt = min(now - last, 12 * 3600)
        base = baseline(c)
        temp = base + (temp - base) * 0.5 ** (dt / RELAX_HALF_LIFE_S)
    c["emotional_temperature"] = round(_clamp_to_mood(c, max(0.0, min(100.0, temp))), 2)


def causes(c, world=None, limit=3):
    """What has been heating them up: [(why, weight)], the strongest first -- recent pushes count most."""
    now = _now_ts(c, world) if world is not None else c.get("_emotion_seen_ts", 0.0)
    totals = {}
    for e in c.get("emotion_causes") or []:
        age = max(0.0, now - (e.get("ts") or now))
        w = (e.get("delta") or 0) * 0.5 ** (age / CAUSE_HALF_LIFE_S)
        totals[e.get("why")] = totals.get(e.get("why"), 0.0) + w
    out = sorted(((k, round(v, 1)) for k, v in totals.items() if v >= 1.0), key=lambda kv: -kv[1])
    mood = c.get("mood")
    if mood and (mood.get("emotional_temperature_range") or [0])[0] >= 50:
        out.insert(0, (f"in a {str(mood.get('name') or mood.get('id')).lower()} mood", None))
    return out[:limit]


def explain(c, world=None):
    """'mostly because: Rebecca shouted at you; unmet needs: exercise' -- or "" when nothing stands out."""
    found = causes(c, world)
    return "; ".join(why for why, _w in found)


# ── emotion label update ──────────────────────────────────────────────────────

from core.tick_schedule import TICK_RATE_SECONDS


def _now_ts(c, world):
    """Sim time for mood expiry (core/clock.now_ts); with no world at hand, the time the character last saw."""
    if world is not None:
        from core.clock import now_ts
        c["_emotion_seen_ts"] = now_ts(world)
    return c.get("_emotion_seen_ts", 0.0)


# Live (2026-12-09): "everyone is depressed" -- any spike of stress locked them in. States (systems/states.py) read this
# slow average instead of the moment's stress.
SLOW_STRESS_TAU_S = 6 * 3600


def _slow_stress(c, world):
    """A slow average of stress (time constant SLOW_STRESS_TAU_S)."""
    import math
    now = _now_ts(c, world)
    s = float(c.get("stress", 0) or 0)
    prev, at = c.get("_stress_slow"), c.get("_stress_slow_ts")
    if prev is None or at is None or now < at:
        c["_stress_slow"], c["_stress_slow_ts"] = s, now
        return s
    a = 1 - math.exp(-(now - at) / SLOW_STRESS_TAU_S)
    c["_stress_slow"] = round(prev + (s - prev) * a, 3)
    c["_stress_slow_ts"] = now
    return c["_stress_slow"]


def update_emotion(c, world=None):
    relax(c, world)
    if world is not None:
        _slow_stress(c, world)
    temp        = float(c.get("emotional_temperature", 20))
    active_mood = c.get("mood")
    c["emotion"] = _temp_to_emotion(temp, active_mood)

    # A state (systems/states.py) lasts as long as what causes it. What is left here is for a mood from an older save, or
    # one set by hand: it lasts until its expiry time (sim seconds) -- a lazy value, not a per-tick countdown, so it ends at the same
    # moment however often this runs. A mood from an older save (remaining_ticks only) is given its expiry now.
    if active_mood and not active_mood.get("state"):
        now = _now_ts(c, world)
        if "expires_ts" not in active_mood:
            active_mood["expires_ts"] = now + (active_mood.get("remaining_ticks", 0) - 1) * TICK_RATE_SECONDS
        if now >= active_mood["expires_ts"]:
            c["mood"] = None
        elif world is not None:
            from brain import agent_wake
            agent_wake.wake_at(c, world, active_mood["expires_ts"], "mood_ends")


def _apply_mood_need_modifiers(c):
    """
    Mood need_modifiers shift lt_need frustration.
    Keys: "social" → "socialize", "fun" → "play".
    Positive delta in template = more satisfying → frustration goes DOWN.
    """
    mood = c.get("mood")
    if not mood:
        return
    _KEY_MAP = {"social": "socialize", "fun": "play"}
    lt_needs = c.setdefault("lt_needs", {})
    for need_key, delta in mood.get("need_modifiers", {}).items():
        lt_key = _KEY_MAP.get(need_key, need_key)
        nd = lt_needs.get(lt_key)
        if nd is not None:
            # positive old-style delta means more satisfaction → lower frustration
            nd["frustration"] = max(0.0, min(1.0, nd["frustration"] - delta))


def get_emotion_label(c):
    return c.get("emotion", "calm")


# ── helper for external modules ───────────────────────────────────────────────

def set_mood_event(c, event_key, value=True):
    """
    Signal a one-time mood trigger event. These are short-lived flags checked
    during the next mood evaluation pass, then cleared.
    """
    c[f"_{event_key}"] = value
