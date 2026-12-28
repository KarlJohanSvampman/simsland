"""
systems/impulse.py

Impulse control system.

Each character has an impulse_state:
  anger_pressure (0-1):  accumulates from grievances, frustration, humiliation,
                         relationship resentment, romantic rivalry.
  self_control   (0-1):  derived from traits; stable but can degrade under stress.
  last_outburst_tick:    cooldown guard.

Traits:
  high_self_control  → self_control +0.40, threshold ×1.60
  low_self_control   → self_control -0.35, threshold ×0.55
  hot_tempered       → decays faster
  Every trait's effect on how much anger is ADDED is in definitions.json (trait_templates: meter_modifiers).

Pressure sources (called by other systems):
  add_anger_pressure(c, amount, source, world)

Tick:
  tick_impulse(world) — called every sim tick (fast — no loops over all chars,
  only chars with pressure > 0.1).  Decays pressure, checks boilover.

Boilover:
  When anger_pressure > OUTBURST_THRESHOLD (adjusted by self_control):
    → _trigger_outburst(c, world)
    Selects the highest-grievance target and emits one of:
      - "threat"          (verbal threat — low escalation)
      - "shove"           (physical — mild, public humiliation)
      - "assault"         (attack — serious, legal + reputation consequences)
    Severity escalates with pressure overage and aggression traits.
    Outburst resets anger_pressure partially (doesn't fully clear — resentment lingers).
"""

import random

# ── Constants ─────────────────────────────────────────────────────────────
OUTBURST_THRESHOLD    = 0.75    # base boilover point
ANGER_DECAY_PER_TICK  = 0.00008 # what it is without definitions.json (meter_templates.anger.decay_per_hour)
HOT_TEMPERED_COOLS    = 2.5     # spikes fast, cools faster
OUTBURST_COOLDOWN     = 60 * 60 * 6   # 6 game hours between outbursts (ticks)
SELF_CONTROL_BASE     = 0.50


# ── Public API ────────────────────────────────────────────────────────────

def init_impulse_state(c):
    """Derive self_control from traits and initialise impulse_state."""
    traits = set(c.get("traits", []) + c.get("personality_traits", []))

    sc = SELF_CONTROL_BASE
    if "high_self_control" in traits:
        sc += 0.40
    if "low_self_control" in traits:
        sc -= 0.35
    if "hot_tempered" in traits:
        sc -= 0.25
    if "patient" in traits or "calm" in traits:
        sc += 0.15
    if "aggressive" in traits:
        sc -= 0.20
    sc = round(max(0.05, min(0.95, sc)), 3)

    # Sexism level — only meaningful for male actors
    sex = c.get("sex", "male")
    sl = 0.0
    if sex == "male":
        sl = 0.15   # population baseline (low but non-zero)
        if "sexist" in traits:
            sl += 0.40
        if "egalitarian" in traits:
            sl = max(0.0, sl - 0.30)
        if "compassionate" in traits or "empathetic" in traits:
            sl = max(0.0, sl - 0.15)
        sl = round(min(1.0, sl), 3)

    imp = c.setdefault("impulse_state", {
        "anger_pressure":     0.0,
        "self_control":       sc,
        "sexism_level":       sl,
        "last_outburst_tick": 0,
    })
    imp["self_control"] = sc
    imp["sexism_level"]  = sl
    return imp


def sync_anger(c, world):
    """Anger pressure cools as a lazy value of sim time (core/lazy.py): at the old per-tick rate, only while it is at
    least 0.05 (it stops just under that, as the per-tick decay did), and not while they are away (off-grid)."""
    from core.lazy import elapsed_ticks
    imp = c.get("impulse_state")
    if not imp:
        return
    ticks = elapsed_ticks(imp, "anger", world)
    if not ticks or c.get("is_offscreen") or c.get("off_grid"):
        return
    p = imp.get("anger_pressure", 0.0)
    if p < 0.05:
        return
    traits = set(c.get("traits", []) + c.get("personality_traits", []))
    from systems.meters import decay as per_hour
    decay = (per_hour("anger", world) / 360000 or 1e-9) * (HOT_TEMPERED_COOLS if "hot_tempered" in traits else 1)
    # the per-tick loop stepped while p >= 0.05: the first step that takes it under (an epsilon for float division)
    steps = min(int(ticks), int((p - 0.05) / decay + 1e-9) + 1)
    imp["anger_pressure"] = round(max(0.0, p - steps * decay), 5)


def _by_traits(c, world):
    """What their traits make of any anger added (meter_modifiers in definitions.json, systems/meters.py)."""
    from systems.meters import modifier
    return modifier(c, "anger", world)


def _flared(c, imp):
    from systems.meters import peak
    peak(c, "anger", 100 * imp["anger_pressure"])


def ease_anger(c, amount, world):
    """Something took the edge off (an apology)."""
    sync_anger(c, world)
    imp = c.get("impulse_state")
    if imp:
        imp["anger_pressure"] = round(max(0.0, imp.get("anger_pressure", 0.0) - amount), 4)


def bump_anger(c, world, amount):
    """Add anger pressure -- brought up to date first, and the character's update runs next so a
    boilover is checked at once (brain/agent_wake.py)."""
    imp = c.setdefault("impulse_state", {})
    sync_anger(c, world)
    imp["anger_pressure"] = min(1.0, imp.get("anger_pressure", 0) + amount * _by_traits(c, world))
    _flared(c, imp)
    from brain import agent_wake
    agent_wake.wake(c, world, "anger")


def add_anger_pressure(c, amount, source, world):
    """
    Increase anger pressure on character c.
    amount: 0-1 raw addition (will be scaled by trait modifiers).
    source: string label for the cause (used in event/context).
    """
    sync_anger(c, world)
    imp = c.setdefault("impulse_state", {
        "anger_pressure": 0.0, "self_control": SELF_CONTROL_BASE,
        "last_outburst_tick": 0,
    })
    imp["anger_pressure"] = round(min(1.0, imp.get("anger_pressure", 0.0) + amount * _by_traits(c, world)), 4)
    _flared(c, imp)
    from brain import agent_wake          # a boilover is checked in their own update, which runs next
    agent_wake.wake(c, world, "anger")


def tick_impulse(world):
    """
    Fast tick — decay anger pressure and check for boilover.
    Only processes chars with non-trivial pressure.
    """
    chars = world.get("characters", {})
    if isinstance(chars, list):
        chars = {c["id"]: c for c in chars}

    for c in chars.values():
        tick_impulse_for(c, world)


def tick_impulse_for(c, world):
    """Anger brought up to date, and a boilover if it is over the character's threshold and the cooldown is over. Runs in
    the character's own update (brain/agent_loop.py) -- when they are due; anger only rises through add_anger_pressure /
    bump_anger, which wake them."""
    if c.get("is_offscreen") or c.get("off_grid"):         # nothing happens to someone who is away (see offgrid summaries)
        return
    imp = c.get("impulse_state")
    if not imp:
        return
    sync_anger(c, world)
    if imp.get("anger_pressure", 0) < 0.05:
        return
    tick = world.get("tick", 0)
    # Boilover check
    sc = imp.get("self_control", SELF_CONTROL_BASE)
    threshold = OUTBURST_THRESHOLD * (0.5 + sc)   # range ~0.53 (low SC) to ~0.95 (high SC)
    if imp["anger_pressure"] < threshold:
        return
    cooldown_end = imp.get("last_outburst_tick", 0) + OUTBURST_COOLDOWN
    if tick < cooldown_end:
        from brain import agent_wake          # still that angry when the cooldown is over? looked at then
        agent_wake.wake_at(c, world, agent_wake.at_tick(world, cooldown_end), "outburst_cooldown")
        return
    _trigger_outburst(c, imp, threshold, world)


def within_reach(actor, other, world):
    """Can `actor` get at `other` right now: both on the grid, the actor able to see, and the other in the same room or in the
    same building (or both outdoors) within the actor's own vision -- the distance at which they can tell who it is
    (systems/vision.py: Normal, Exceptional, Impaired, indoors and at night shortened). An outburst used to pick the most
    resented person anywhere in the world and assault them from across town (or while the actor was off-grid at the gym),
    with the arrest, the 911 call and the guilt following."""
    if actor.get("off_grid") or other.get("off_grid") or other.get("is_workplace_npc"):
        return False
    from systems.vision import distance_tiles, recognize_tiles
    reach = recognize_tiles(actor, world)
    if reach <= 0:
        return False                                             # blind
    if actor.get("room_id") and actor.get("room_id") == other.get("room_id"):
        return True
    if actor.get("building_id") != other.get("building_id"):
        return False
    return distance_tiles(actor, other) <= reach


# ── Internal ──────────────────────────────────────────────────────────────

def _trigger_outburst(c, imp, threshold, world):
    """Select target and act type; emit outburst event."""
    cid   = c["id"]
    tick  = world.get("tick", 0)
    traits = set(c.get("traits", []) + c.get("personality_traits", []))

    # Pick highest-grievance target who is present in the world
    chars = world.get("characters", {})
    if isinstance(chars, list):
        chars = {ch["id"]: ch for ch in chars}

    # Domestic abuser: preferentially target intimate partner
    try:
        from systems.domestic_control import get_domestic_target
        override = get_domestic_target(c, chars)
        if override and override in chars and within_reach(c, chars[override], world):
            target = chars[override]
            _apply_outburst_consequences(c, target, "assault", world)
            imp["anger_pressure"] = round(imp["anger_pressure"] * 0.45, 4)
            imp["last_outburst_tick"] = tick
            try:
                from core.event_bus import emit
                emit("impulsive_outburst", {"actor_id": cid, "target_id": override,
                     "act_type": "domestic_assault", "pressure": imp["anger_pressure"], "tick": tick})
            except Exception:
                pass
            return
    except Exception:
        pass

    from systems.grievances import get_grievance_score
    best_target_id = None
    best_score     = 0.0
    for oid, rel in c.get("relationships", {}).items():
        if oid not in chars or not within_reach(c, chars[oid], world):
            continue
        score = get_grievance_score(c, oid)
        # Weight by resentment too
        score += rel.get("resentment", 0) * 0.3
        if score > best_score:
            best_score     = score
            best_target_id = oid

    if not best_target_id:
        # No clear target — spill into environment (property damage / general aggression)
        imp["anger_pressure"] *= 0.5
        imp["last_outburst_tick"] = tick
        try:
            from core.event_bus import emit
            emit("impulsive_outburst", {
                "actor_id":  cid,
                "target_id": None,
                "act_type":  "general_aggression",
                "pressure":  imp["anger_pressure"],
                "tick":      tick,
            })
        except Exception:
            pass
        return

    target = chars[best_target_id]
    pressure_over  = imp["anger_pressure"] - threshold
    aggression_mod = 0.20 if "aggressive" in traits else 0.0

    # Determine act severity
    # Sexism modifier — male actor targeting female raises aggression
    sexism_mod = 0.0
    if c.get("sex") == "male" and target.get("sex") in ("female", "intersex"):
        sl = imp.get("sexism_level", 0.0)
        sexism_mod = sl * 0.30   # up to +0.30 on severity roll

    severity_roll = pressure_over + aggression_mod + sexism_mod + random.gauss(0, 0.05)
    if severity_roll < 0.15:
        act_type = "threat"          # verbal
    elif severity_roll < 0.40:
        act_type = "shove"           # physical minor
    else:
        act_type = "assault"         # serious

    # Apply consequences
    _apply_outburst_consequences(c, target, act_type, world)

    # Partial reset — anger lingers but not at peak
    imp["anger_pressure"] = round(imp["anger_pressure"] * 0.45, 4)
    imp["last_outburst_tick"] = tick

    try:
        from core.event_bus import emit
        emit("impulsive_outburst", {
            "actor_id":   cid,
            "target_id":  best_target_id,
            "act_type":   act_type,
            "pressure":   imp["anger_pressure"],
            "tick":       tick,
        })
    except Exception:
        pass


def _apply_outburst_consequences(actor, target, act_type, world):
    """Apply relationship, reputation, and legal consequences."""
    from systems.grievances  import add_grievance
    from systems.reputation  import apply_reputation_event

    aid = actor["id"]
    tid = target["id"]

    # Target gets a grievance against actor
    sev_map = {"threat": 12.0, "shove": 16.0, "assault": 22.0}
    add_grievance(target, aid, act_type if act_type != "shove" else "threatened",
                  world, severity=sev_map[act_type])

    # Actor reputation hit (public acts visible to bystanders)
    rep_hit = {"threat": 0.05, "shove": 0.08, "assault": 0.15}
    apply_reputation_event(actor, act_type, world,
                           magnitude_override=-rep_hit[act_type])

    # Physical acts: target may be injured
    if act_type == "assault":
        from systems.health import apply_injury
        apply_injury(target, world, "bruise", "assault", world.get("tick", 0))
    elif act_type == "shove" and random.random() < 0.30:
        from systems.health import apply_injury
        apply_injury(target, world, "bruise", "shove", world.get("tick", 0))

    # Assault: legal record
    if act_type == "assault":
        try:
            legal = actor.setdefault("legal", {})
            legal.setdefault("record", []).append({
                "offense": "assault",
                "tick":    world.get("tick", 0),
                "victim":  tid,
            })
            # Emit for law system pickup
            from core.event_bus import emit
            emit("fight_physical", {
                "parties": [aid, tid],
                "winner":  None,
                "loser":   tid,
                "context": "impulsive_assault",
                "tick":    world.get("tick", 0),
            })
        except Exception:
            pass


# ── Pressure feed from grievances ────────────────────────────────────────

def sync_anger_from_grievances(c, world):
    """
    Called periodically: translate grievance score into anger pressure.
    High total grievance → higher anger pressure floor.
    """
    from systems.grievances import get_grievance_score

    chars = world.get("characters", {})
    if isinstance(chars, list):
        chars = {ch["id"]: ch for ch in chars}

    max_score = 0.0
    for oid in c.get("relationships", {}):
        if oid in chars:
            sc = get_grievance_score(c, oid)
            if sc > max_score:
                max_score = sc

    # CONFRONT_THRESHOLD (30) → maps to ~0.60 anger pressure
    pressure_from_grievances = min(0.80, max_score / 50.0)

    imp = c.setdefault("impulse_state", {
        "anger_pressure": 0.0, "self_control": SELF_CONTROL_BASE,
        "last_outburst_tick": 0,
    })
    # Nudge anger pressure toward the grievance floor (don't snap — drift)
    sync_anger(c, world)
    current = imp.get("anger_pressure", 0.0)
    if pressure_from_grievances > current:
        imp["anger_pressure"] = round(
            min(1.0, current + (pressure_from_grievances - current) * 0.05 * _by_traits(c, world)), 4
        )


# ── Context helper ────────────────────────────────────────────────────────

def get_impulse_context(c, world):
    imp = c.get("impulse_state", {})
    pressure = imp.get("anger_pressure", 0.0)
    if pressure < 0.30:
        return {}
    sc = imp.get("self_control", 0.5)
    threshold = OUTBURST_THRESHOLD * (0.5 + sc)
    lines = []
    if pressure >= threshold * 0.85:
        lines.append(f"NEAR BOILOVER — anger_pressure={pressure:.2f}, threshold={threshold:.2f}")
    elif pressure >= 0.50:
        lines.append(f"elevated anger (pressure={pressure:.2f})")
    else:
        lines.append(f"simmering frustration (pressure={pressure:.2f})")
    return {"impulse": lines}
