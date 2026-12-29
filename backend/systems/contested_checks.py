"""
systems/contested_checks.py

A general, data-driven check engine for any action that tries to
influence/impress someone, infringe on their freedom by force, or
manipulate them -- replaces nervosity.py's solo-only difficulty model
(kept as a thin compatibility wrapper below) with a real two-sided
test wherever a target exists.

The algebra (exactly as specified):

    actor_score   = roll() + sum(actor_characteristic[i].value * weight[i])
                            + sum(actor_trait_bonus[tag] for tag the actor has)
    actor_margin  = actor_score - threshold

A SOLO check (no real target, or the action's own definition has no
"defender_characteristics"/"defender_trait_bonuses" entries) stops here:
    success = actor_margin >= 0

An OPPOSED check (a real target exists) turns that margin into the
target's own difficulty, which the target's own characteristics/traits
can further raise or lower, then the target rolls against it -- a real
test on BOTH sides, not just the actor's:

    defender_difficulty = clamp(actor_margin
                               + sum(defender_characteristic[i].value * weight[i])
                               + sum(defender_trait_bonus[tag] for tag the defender has),
                               0.05, 0.95)
    defender_roll = roll()
    resisted      = defender_roll >= defender_difficulty
    landed        = not resisted

WORDS (a compliment, a joke, flirting, an argument, a guilt trip, a threat) have no dice: both rolls are left out, and it lands when what
speaks for it weighs at least as much as what speaks against it.

CHECK_DEFINITIONS is the "flexible format" this was asked for -- one
entry per action (or shared action family) declares which
characteristics feed each side's roll (with a weight/sign -- positive
helps, negative hurts) and which trait tags grant a flat bonus/penalty
to each side. Adding a new checkable action is pure data, no new code,
as long as it can be expressed with the existing CHARACTERISTIC_FNS
vocabulary below (extend that table first if a new action needs a
genuinely new stat).
"""

import random

DIFFICULTY_FLOOR = 0.05
DIFFICULTY_CEIL = 0.95


def _traits(c):
    from systems.states import now
    return now(c)


def _rel(c, other):
    if not other:
        return {}
    return c.get("relationships", {}).get(other.get("id"), {})


UPSET = {"sad", "depressed", "grieving", "anxious", "irritable", "furious", "lonely", "embarrassed"}


def _mind(c):
    from systems.states import mind
    return mind(c)


def _felt(c, other, what):
    v = _rel(c, other).get(what) or 0
    return max(0.0, min(1.0, float(v) / 100.0)) if isinstance(v, (int, float)) else 0.0


# Continuous, roughly-0-1 stats a check can weight -- each fn takes
# (self_char, other_char_or_None, world_or_None) so relationship-scoped
# characteristics (familiarity, standing hostility, ...) work the same
# way as purely-self ones (stress, fitness, ...).
CHARACTERISTIC_FNS = {
    "stress":       lambda c, other, world: c.get("stress", 0) / 100.0,
    "fitness":      lambda c, other, world: c.get("fitness_stats", {}).get("fitness_level", 0.3),
    "familiarity":  lambda c, other, world: _rel(c, other).get("familiarity", 0) / 100.0,
    "trust":        lambda c, other, world: _rel(c, other).get("trust", 0) / 100.0,
    "friendship":   lambda c, other, world: _felt(c, other, "friendship"),
    "hostility":    lambda c, other, world: _felt(c, other, "hostility"),
    "attraction":   lambda c, other, world: _felt(c, other, "attraction"),
    "fear":         lambda c, other, world: _felt(c, other, "fear"),
    "upset":        lambda c, other, world: float(_mind(c) in UPSET),
    "angry":        lambda c, other, world: float(_mind(c) in ("furious", "irritable")),
    "good_mood":    lambda c, other, world: float(_mind(c) in ("cheerful", "playful", "content", "romantic", "energized")),
    "jealousy":     lambda c, other, world: _rel(c, other).get("jealousy", 0) / 100.0,
}


def _characteristic_value(name, char, other, world):
    # "ability:<id>" is resolved dynamically against whatever
    # ability_templates the current definitions actually declare
    # (systems/abilities.py) rather than needing a hardcoded entry per
    # ability here -- a new ability template is usable in a
    # CHECK_DEFINITIONS weighting immediately, no code change.
    if name.startswith("ability:") and world is not None:
        from systems.abilities import ability_characteristic_value
        return ability_characteristic_value(char, name.split(":", 1)[1], world)
    fn = CHARACTERISTIC_FNS.get(name)
    return fn(char, other, world) if fn else 0.0


def _weighted_sum(char, other, world, characteristics):
    total = 0.0
    for name, weight in (characteristics or {}).items():
        total += _characteristic_value(name, char, other, world) * weight
    return total


def _trait_sum(char, trait_bonuses):
    traits = _traits(char)
    return sum(bonus for tag, bonus in (trait_bonuses or {}).items() if tag in traits)


# What is said lands or doesn't by who the two are to each other, the mood they are in and their nature -- no dice (the user, 2026-12-29).
# Force stays partly luck.
WORDS = {"make_argument", "guilt_trip", "compliment", "flirt", "joke", "threaten"}
EVEN = 0.5

# One entry per checkable action -- see module docstring for the shape.
# Weights/bonuses deliberately modest (~0.1-0.3) so no single stat or
# trait dominates the roll; threshold sets the action's own baseline
# difficulty before any modifiers.
#
# Sign convention (easy to get backwards -- confirmed live, fixed once
# already): defender_difficulty feeds `resisted = defender_roll >=
# defender_difficulty` with defender_roll ~ Uniform(0,1). LOWER
# difficulty means a wider range of rolls clear it, so P(resisted) is
# HIGHER -- good for the defender. That means any characteristic/trait
# that HELPS the defender resist (confident, stubborn, resilient, fit,
# suspicious of manipulation, ...) must be a NEGATIVE contribution, and
# anything that makes them MORE vulnerable (nervous, trusting the
# manipulator, familiar with the guilt-tripper, ...) must be POSITIVE.
CHECK_DEFINITIONS = {
    # ---- influence / impress (formerly nervosity.py's solo checks) ----
    "make_argument": {
        "threshold": 0.35,
        "actor_characteristics":    {"stress": -0.35},
        "actor_trait_bonuses":      {"confident": 0.15, "charismatic": 0.15, "manipulative": 0.10, "nervous": -0.20},
        "defender_characteristics": {"trust": 0.40, "hostility": -0.50, "angry": -0.20},
        "defender_trait_bonuses":  {"stubborn": -0.20, "confident": -0.15, "suspicious": -0.10},
    },
    "guilt_trip": {
        "threshold": 0.55,
        "actor_characteristics":    {"stress": -0.30},
        "actor_trait_bonuses":      {"manipulative": 0.25, "charismatic": 0.10, "nervous": -0.15},
        "defender_characteristics": {"friendship": 0.40, "familiarity": 0.10, "hostility": -0.50, "angry": -0.20},
        "defender_trait_bonuses":  {"confident": -0.20, "stubborn": -0.15, "forgiving": -0.10, "suspicious": -0.15},
    },
    "compliment": {
        "threshold": 0.25,
        "actor_characteristics":    {"stress": -0.25},
        "actor_trait_bonuses":      {"confident": 0.15, "charismatic": 0.20, "nervous": -0.20},
        "defender_characteristics": {"friendship": 0.20, "hostility": -0.60, "angry": -0.20, "good_mood": 0.10},
        "defender_trait_bonuses":  {"suspicious": -0.20, "confident": -0.10},
    },
    "flirt": {
        "threshold": 0.55,
        "actor_characteristics":    {"stress": -0.30},
        "actor_trait_bonuses":      {"confident": 0.20, "charismatic": 0.20, "nervous": -0.25},
        "defender_characteristics": {"attraction": 0.60, "hostility": -0.60, "upset": -0.20, "good_mood": 0.10},
        "defender_trait_bonuses":  {"suspicious": -0.15},
    },
    "joke": {
        "threshold": 0.2,
        "actor_characteristics":    {"stress": -0.20},
        "actor_trait_bonuses":      {"confident": 0.10, "charismatic": 0.15, "nervous": -0.15},
        "defender_characteristics": {"friendship": 0.20, "hostility": -0.60, "upset": -0.35, "good_mood": 0.15},
        "defender_trait_bonuses":  {},
    },

    # ---- force / infringing on another sim's freedom ----
    "punch":       {"threshold": 0.45, "actor_characteristics": {"fitness": 0.30}, "actor_trait_bonuses": {"aggressive": 0.15},
                     "defender_characteristics": {"fitness": -0.30}, "defender_trait_bonuses": {"resilient": -0.15, "nervous": 0.15}},
    "kick":        {"threshold": 0.45, "actor_characteristics": {"fitness": 0.30}, "actor_trait_bonuses": {"aggressive": 0.15},
                     "defender_characteristics": {"fitness": -0.30}, "defender_trait_bonuses": {"resilient": -0.15, "nervous": 0.15}},
    "shove":       {"threshold": 0.35, "actor_characteristics": {"fitness": 0.25}, "actor_trait_bonuses": {"aggressive": 0.15},
                     "defender_characteristics": {"fitness": -0.25}, "defender_trait_bonuses": {"resilient": -0.10}},
    "grab_offensive": {"threshold": 0.40, "actor_characteristics": {"fitness": 0.25}, "actor_trait_bonuses": {"aggressive": 0.15},
                     "defender_characteristics": {"fitness": -0.25}, "defender_trait_bonuses": {"resilient": -0.10}},
    "hold":        {"threshold": 0.45, "actor_characteristics": {"fitness": 0.30}, "actor_trait_bonuses": {"aggressive": 0.15},
                     "defender_characteristics": {"fitness": -0.30}, "defender_trait_bonuses": {"resilient": -0.15}},
    "wrestle":     {"threshold": 0.45, "actor_characteristics": {"fitness": 0.30}, "actor_trait_bonuses": {"aggressive": 0.10},
                     "defender_characteristics": {"fitness": -0.30}, "defender_trait_bonuses": {"resilient": -0.15}},
    "threaten": {
        "threshold": 0.4,
        "actor_characteristics":    {"stress": -0.15, "fitness": 0.15},
        "actor_trait_bonuses":      {"aggressive": 0.20, "manipulative": 0.10},
        "defender_characteristics": {"fear": 0.40, "angry": -0.20},
        "defender_trait_bonuses":  {"confident": -0.20, "resilient": -0.15, "nervous": 0.25},
    },

    # practice_juggling/cook_meal used to live here as solo ability-
    # trained checks -- both migrated onto systems/skill_checks.py's real
    # d100 roll-under-difficulty engine (a genuine skill check, not an
    # opposed/solo interpersonal one). "ability:<id>" stays a real,
    # resolvable characteristic below for any FUTURE force/influence/
    # manipulation check that wants to weight in a skill.
}


def resolve_check(action_type, actor, defender=None, world=None,
                   extra_actor_mod=0.0, extra_defender_mod=0.0):
    """Runs the check described in the module docstring. Returns
    {"success", "opposed", "actor_margin", "defender_difficulty"} --
    defender_difficulty is None for a solo check. `success` means "the
    actor's action lands"/"the actor's check passes"; for an opposed
    check that's the inverse of the defender resisting.

    extra_actor_mod/extra_defender_mod: one-off situational adjustments
    a caller can pass (e.g. a held weapon, a surprise bonus) without
    needing a whole new CHECK_DEFINITIONS entry for that combination."""
    cfg = CHECK_DEFINITIONS.get(action_type)
    if not cfg:
        return None

    words = action_type in WORDS
    actor_score = (
        (EVEN if words else random.random())
        + _weighted_sum(actor, defender, world, cfg.get("actor_characteristics"))
        + _trait_sum(actor, cfg.get("actor_trait_bonuses"))
        + extra_actor_mod
    )
    actor_margin = actor_score - cfg.get("threshold", 0.5)

    is_opposed = defender is not None and (
        cfg.get("defender_characteristics") is not None or cfg.get("defender_trait_bonuses") is not None
    )
    if not is_opposed:
        return {"success": actor_margin >= 0, "opposed": False, "actor_margin": actor_margin, "defender_difficulty": None}

    defender_difficulty = (
        actor_margin
        + _weighted_sum(defender, actor, world, cfg.get("defender_characteristics"))
        + _trait_sum(defender, cfg.get("defender_trait_bonuses"))
        + extra_defender_mod
    )
    if words:
        return {"success": defender_difficulty >= 0, "opposed": True, "actor_margin": actor_margin,
                "defender_difficulty": defender_difficulty, "resisted": defender_difficulty < 0}
    defender_difficulty = max(DIFFICULTY_FLOOR, min(DIFFICULTY_CEIL, defender_difficulty))

    defender_roll = random.random()
    resisted = defender_roll >= defender_difficulty
    return {
        "success": not resisted,
        "opposed": True,
        "actor_margin": actor_margin,
        "defender_difficulty": defender_difficulty,
        "resisted": resisted,
    }
