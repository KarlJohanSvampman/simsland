from systems.states import mind
import math
import random
import systems.perception.descriptions

# =========================================================
# DISTANCE
# =========================================================

def manhattan(a, b):

    return (
        abs(a["x"] - b["x"])
        +
        abs(a["y"] - b["y"])
    )


# =========================================================
# SENSE TRAITS
# =========================================================
# Plain dict constant, mirroring this file's own _ANCHOR_TAGS and
# reactions.py's REACTION_PRIORITIES — not a new JSON registry.
# definitions.json's trait_templates key exists but is currently empty and
# is for personality traits (c["traits"]), a different purpose from
# sense-related physical traits (c["physical_traits"]).

# (Sight is no longer a trait multiplier: poor_eyesight / keen_eyesight now set a character's Vision level, see systems/vision.py.)
SENSE_TRAIT_MODIFIERS = {
    "poor_hearing":   {"hearing": 0.6},
    "keen_hearing":   {"hearing": 1.3},
}


def _sense_modifier(c, sense):
    """Multiply together every physical_traits modifier for the given
    sense ("vision" or "hearing"). Characters with no matching trait get
    the neutral 1.0 multiplier."""

    modifier = 1.0

    for trait in c.get("physical_traits", []):

        modifier *= SENSE_TRAIT_MODIFIERS.get(trait, {}).get(sense, 1.0)

    return modifier


# =========================================================
# NIGHT
# =========================================================
# Same day/night bucketing _build_room_summary() already uses for its
# time-of-day label, so "night" means the same thing everywhere in the
# narrative.

def _is_night(world):

    hour = world.get("calendar", {}).get("hour", 12)

    return hour < 6 or hour >= 21


# =========================================================
# VISUAL RANGE
# =========================================================

def visual_range(c, world):
    """Tiles at which this character can still tell who someone is: their Vision level's recognition distance
    (systems/vision.py), shortened indoors and at night."""
    from systems.vision import recognize_tiles
    return recognize_tiles(c, world)


def detection_range(c, world):
    """Tiles at which they can still make out that somebody is there (twice the recognition range by default), with
    less detail the further it is."""
    from systems.vision import detect_tiles
    return detect_tiles(c, world)


# =========================================================
# HEARING RANGE
# =========================================================

def hearing_range(c):

    return 10 * _sense_modifier(c, "hearing")


# =========================================================
# VOLUME TIERS
# =========================================================
# Fixed vocabulary, each mapped to a base detection radius in tiles --
# "these levels also reflect a radius around the source," per the design
# ask. This REPLACES hearing_range() as the primary distance gate in
# perceive_audio() below (hearing_range() is kept for any other existing
# caller, unchanged); a sound's own volume now decides how far it carries,
# scaled by the listener's own hearing acuity, same as before.
VOLUME_TIERS = {
    "low":     3,   # whisper
    "medium":  6,   # default speaking volume
    "high":    12,  # yell
    "loud":    20,  # a window breaking
    "intense": 35,  # gunshot / explosion / car crash
}

DEFAULT_VOLUME = "medium"

# Per the user's explicit ask: while asleep, a character is only
# perceptive to sound at all above this tier -- ordinary speech ("medium")
# and a whisper ("low") simply never reach a sleeper, only a yell or
# louder actually gets through. See perceive_audio()'s is_asleep gate.
SLEEP_HEARING_MIN_VOLUME = "high"


def volume_range(c, volume=DEFAULT_VOLUME):
    """Max tiles this character could possibly hear a sound of this
    volume at, before muffling (see sound_modifier)."""
    base = VOLUME_TIERS.get(volume, VOLUME_TIERS[DEFAULT_VOLUME])
    return base * _sense_modifier(c, "hearing")


# =========================================================
# SOUND MODIFIER
# =========================================================
# Louder sounds punch through walls/rooms better -- _VOLUME_MUFFLE_RELIEF
# blends the base building/room penalty toward 1.0 (no muffling) as
# volume rises. volume="medium" (the default) reproduces the exact
# pre-existing behavior, so every call site that doesn't pass volume is
# unaffected.
_VOLUME_MUFFLE_RELIEF = {
    "low":     0.0,
    "medium":  0.0,
    "high":    0.5,
    "loud":    1.0,
    "intense": 1.0,
}


def sound_modifier(

    c,

    other,

    volume=DEFAULT_VOLUME
):

    if c.get(
        "building_id"
    ) != other.get(
        "building_id"
    ):

        base = 0.5

    elif c.get(
        "room_id"
    ) != other.get(
        "room_id"
    ):

        base = 0.7

    else:

        base = 1.0

    relief = _VOLUME_MUFFLE_RELIEF.get(volume, 0.0)
    return base + (1.0 - base) * relief


# =========================================================
# TRANSIENT AMBIENT SOUNDS
# =========================================================
# world["ambient_sounds"] -- one-off events (a window breaking, a smoke
# alarm going off) as opposed to props.active_sound's persistent-source
# model. Short-lived by design (a few ticks), pruned by
# cleanup_ambient_sounds() rather than accumulating forever.

AMBIENT_SOUND_DURATION_TICKS = 3


def emit_ambient_sound(world, x, y, sound, volume=DEFAULT_VOLUME, duration=AMBIENT_SOUND_DURATION_TICKS, consider=None,
                       alarm=None, identify=None):
    """consider: worth thinking about if heard (systems/attention.py::consider); default: loud or louder.
    alarm / identify (0-1): how alarming, how easy to tell what it is -- default from attention.SOUND_TRAITS."""
    tick = world.get("tick", 0)
    entry = {"x": x, "y": y, "sound": sound, "volume": volume,
             "tick": tick, "expires_at_tick": tick + duration,
             "consider": (volume in ("loud", "intense")) if consider is None else bool(consider)}
    if alarm is not None:
        entry["alarm"] = alarm
    if identify is not None:
        entry["identify"] = identify
    world.setdefault("ambient_sounds", []).append(entry)
    from core import active_loops
    active_loops.add(world, "ambient_sounds", "sounds")
    from brain import agent_wake
    agent_wake.wake_near(world, x, y, reason="ambient_sound")


def cleanup_ambient_sounds(world):
    tick = world.get("tick", 0)
    sounds = world.get("ambient_sounds")
    if not sounds:
        return
    world["ambient_sounds"] = [e for e in sounds if e.get("expires_at_tick", 0) >= tick]


def ambient_sounds_step(world, ids):
    """The "ambient_sounds" active loop: runs while a one-off sound is still playing, and drops out once none is."""
    cleanup_ambient_sounds(world)
    return [] if world.get("ambient_sounds") else ["sounds"]


def ensure_ambient_member(world):
    from core import active_loops
    if "ambient_sounds" in (world.get("_active_loops") or {}):
        return
    active_loops.rebuild(world, "ambient_sounds", ["sounds"] if world.get("ambient_sounds") else [])


from core import active_loops as _active_loops      # noqa: E402
_active_loops.register("ambient_sounds", ambient_sounds_step, order=40)


# =========================================================
# SOUND DIRECTION
# =========================================================
# 8-point compass bearing from a source position to the listener --
# only meaningful once a sound clears a localization threshold (very
# faint/distant sounds can be heard without being placeable), so callers
# gate this the same way heard_speaker's clarity>=0.3 threshold already
# works.
_COMPASS = ["E", "NE", "N", "NW", "W", "SW", "S", "SE"]


def sound_direction(listener, source):
    dx = source["x"] - listener["x"]
    dy = source["y"] - listener["y"]
    if dx == 0 and dy == 0:
        return None
    angle = math.degrees(math.atan2(dy, dx)) % 360
    index = int((angle + 22.5) // 45) % 8
    return _COMPASS[index]


# =========================================================
# LINE OF SIGHT
# =========================================================

# =========================================================
# WALLS
# =========================================================
# line_of_sight() used to know only about props and closed doors -- a building's walls (the "walls" on each floorplan
# tile's edges) did not stop anyone from seeing anyone, so two people in different rooms saw each other as "People
# here" and talked through the wall as if face to face (live, 2026-11-02: Robert in the kitchen, Carol eating in the
# dining room). A sightline is now walked tile by tile through each building it crosses; any edge with a wall, or a
# door that is closed, blocks it. A window does not.

_EDGE_SIDES = {(1, 0): ("east", "west"), (-1, 0): ("west", "east"), (0, 1): ("south", "north"), (0, -1): ("north", "south")}


def _grid_steps(x0, y0, x1, y1):
    """The tiles a straight line from (x0, y0) to (x1, y1) passes through, one 4-neighbour step at a time."""
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx, sy = (1 if x1 > x0 else -1), (1 if y1 > y0 else -1)
    x, y, err = x0, y0, dx - dy
    out = [(x, y)]
    for _ in range(dx + dy):
        if err > 0 or (err == 0 and dx > dy):
            x += sx
            err -= 2 * dy
        else:
            y += sy
            err += 2 * dx
        out.append((x, y))
    return out


def _edge_blocks(tiles, a, b, closed_doors):
    near, far = _EDGE_SIDES.get((b[0] - a[0], b[1] - a[1]), (None, None))
    if not near:
        return False
    for tile, side in ((a, near), (b, far)):
        wall = ((tiles.get(f"{tile[0]},{tile[1]}") or {}).get("walls") or {}).get(side)
        if not wall:
            continue
        kind = wall.get("type")
        if kind == "wall":
            return True
        if kind == "door" and (a in closed_doors or b in closed_doors):
            return True
    return False


def can_see(c, target, world):
    """Whether c has a line of sight to a target -- a character or a prop (anything with x/y)."""
    if not target or target.get("x") is None or target.get("y") is None:
        return False
    return line_of_sight(c, target, world)


def walls_between(a, b, world):
    """True if a wall (or a closed door) of any building stands between a and b."""
    return wall_hit(a, b, world) is not None


def wall_hit(a, b, world):
    """Where, in world tiles, the first wall (or closed door) between a and b is -- the middle of the blocking tile
    edge -- or None when nothing stands between them."""
    from systems.templates import resolve_floorplan
    from systems.transforms import world_to_local, local_to_world
    ax, ay = int(round(a["x"])), int(round(a["y"]))
    bx, by = int(round(b["x"])), int(round(b["y"]))
    if (ax, ay) == (bx, by):
        return None
    for bld in world.get("buildings", []):
        floorplan = resolve_floorplan(world, bld)
        tiles = (floorplan or {}).get("tiles") or {}
        if not tiles:
            continue
        la, lb = world_to_local(bld, ax, ay), world_to_local(bld, bx, by)
        w, h = floorplan.get("width") or 0, floorplan.get("height") or 0
        if w and h and (max(la[0], lb[0]) < 0 or min(la[0], lb[0]) >= w
                        or max(la[1], lb[1]) < 0 or min(la[1], lb[1]) >= h):
            continue                                     # the line doesn't cross this building's plot
        closed = {tuple(world_to_local(bld, d["x"], d["y"])) for d in bld.get("doors", []) if not d.get("is_open", True)}
        steps = _grid_steps(la[0], la[1], lb[0], lb[1])
        for here, nxt in zip(steps, steps[1:]):
            if _edge_blocks(tiles, here, nxt, closed):
                h, n = local_to_world(bld, *here), local_to_world(bld, *nxt)
                return ((h[0] + n[0]) / 2.0, (h[1] + n[1]) / 2.0)
    return None


def line_of_sight(a, b, world):
    return los_trace(a, b, world)["ok"]


# =========================================================
# LINE-OF-SIGHT CHECKS, RECORDED (for VR Debug Draw -- api/debug_draw.py)
# =========================================================
# Each look around (perceive) records the sight-line tests it really made: whom it tested, whether they were seen,
# where the line stopped (the wall edge / closed door / blocking prop) and how far. c["_los_checks"], replaced on the
# next look; only people within range are ever tested, so an empty list means nobody was in range.

LOS_CHECKS_KEPT = 16


def _record_los(c, world, other, trace, distance, purpose, believed=None):
    rec = c.get("_los_checks")
    tick = world.get("tick", 0)
    if not rec or rec.get("tick") != tick:
        rec = c["_los_checks"] = {"tick": tick, "checks": []}
    if len(rec["checks"]) >= LOS_CHECKS_KEPT:
        return
    hit = trace.get("hit")
    rec["checks"].append({
        "id": other.get("id"), "name": other.get("name"), "purpose": purpose, "ok": bool(trace["ok"]),
        "to": [round(other.get("x", 0), 2), round(other.get("y", 0), 2)],
        "hit": [round(hit[0], 2), round(hit[1], 2)] if hit else None, "by": trace.get("by"),
        "distance": round(distance, 2),
        "hit_distance": round(math.hypot(hit[0] - c.get("x", 0), hit[1] - c.get("y", 0)), 2) if hit else None,
        "believed": believed,
    })


def los_trace(a, b, world):
    """line_of_sight with the details: {"ok", "hit": (x, y) where it was blocked or None, "by": "wall" | "door" |
    "prop" | None}."""

    x0, y0 = a["x"], a["y"]
    x1, y1 = b["x"], b["y"]

    dx = abs(x1 - x0)
    dy = abs(y1 - y0)

    x, y = x0, y0

    n = int(dx + dy) + 1

    x_inc = 1 if x1 > x0 else -1
    y_inc = 1 if y1 > y0 else -1

    error = dx - dy

    dx *= 2
    dy *= 2

    blockers = set()
    door_tiles = set()

    # =====================================
    # PROP BLOCKERS
    # =====================================

    # Confirmed live bug: real placed props are saved as a bare
    # {id, template, x, y, rotation} instance (the actual World Editor
    # save path, editor-main.js::commitPlacement() -> POST /api/editor/
    # world, never merges template fields onto the instance) -- so
    # reading p.get("blocks_los") directly here was always None
    # regardless of the TEMPLATE's own flag. Resolve the template first
    # (systems/templates.py::resolve_prop(), the same {**template,
    # **instance} merge already used for buildings/characters/items).
    from systems.templates import resolve_prop

    for p in world.get(
        "props",
        []
    ):

        if resolve_prop(
            world, p
        ).get(
            "blocks_los"
        ):

            blockers.add(
                (
                    p["x"],
                    p["y"]
                )
            )

    # =====================================
    # CLOSED DOORS
    # =====================================

    for bld in world.get(
        "buildings",
        []
    ):

        for d in bld.get(
            "doors",
            []
        ):

            if not d.get(
                "is_open",
                True
            ):

                blockers.add(
                    (
                        d["x"],
                        d["y"]
                    )
                )
                door_tiles.add((d["x"], d["y"]))

    hit = wall_hit(a, b, world)
    if hit is not None:
        return {"ok": False, "hit": hit, "by": "wall"}

    for _ in range(n):

        if (x, y) in blockers:
            return {"ok": False, "hit": (x, y), "by": "door" if (x, y) in door_tiles else "prop"}

        if error > 0:

            x += x_inc
            error -= dy

        else:

            y += y_inc
            error += dx

    return {"ok": True, "hit": None, "by": None}


# =========================================================
# PERCEIVED EMOTION
# =========================================================

def perceived_emotion(observer, other):
    """Return a stable perceived emotion label for 'other' as seen by 'observer'.
    Uses a deterministic hash of the two character IDs so the reading doesn't
    flicker every tick, while still producing slightly varied descriptions."""

    actual = mind(other)

    guesses = {                                       # states of mind (systems/states.py)
        "furious":     ["furious", "seething", "enraged"],
        "irritable":   ["irritated", "impatient", "tense"],
        "anxious":     ["anxious", "uneasy", "on edge"],
        "sad":         ["withdrawn", "quiet", "low-energy"],
        "depressed":   ["withdrawn", "listless", "low-energy"],
        "grieving":    ["crushed", "far away", "quiet"],
        "embarrassed": ["embarrassed", "flustered"],
        "neutral":     ["relaxed", "comfortable", "neutral"],
    }

    pool = guesses.get(actual, [actual])

    # Stable index: hash of (observer_id, other_id, emotion) so it only
    # changes when the actual emotion changes, not every tick.
    key = f"{observer.get('id','')}:{other.get('id','')}:{actual}"
    idx = hash(key) % len(pool)
    return pool[idx]


# =========================================================
# PERCEIVED TOPIC (MISHEARING)
# =========================================================
# Same shape as perceived_emotion() above, applied to hearing instead of
# sight: below a clarity threshold there's a real, deterministic (not
# random-every-tick) chance of a genuine misunderstanding — a different,
# plausible-but-wrong topic guess, reported with the same confidence as
# hearing correctly. That confidence is the point: an unintended
# mishearing doesn't come with a hedge attached, or it wouldn't be a
# mishearing. Below a second, lower threshold, hearing_range() itself
# already gates the event out entirely — see perceive_audio()'s very-low-
# clarity branch for the "can't make out anything" case instead.

_MISHEARD_TOPIC_POOL = [
    "the weather", "money", "work", "someone's family",
    "weekend plans", "a rumor", "dinner plans",
]


def _perceived_topic(observer_id, speaker_id, real_topic, clarity):

    if not real_topic or clarity >= 0.6:
        return real_topic

    key = f"{observer_id}:{speaker_id}:{real_topic}"

    # Chance of mishearing rises the further clarity drops below 0.6 —
    # up to ~70% right at the edge of the mishearing band.
    mishear_chance = (0.6 - clarity) / 0.6 * 70

    if hash(key) % 100 >= mishear_chance:
        return real_topic

    pool = [t for t in _MISHEARD_TOPIC_POOL if t != real_topic]

    idx = hash(key + ":mishear") % len(pool)

    return pool[idx]


# =========================================================
# PERCEIVED ACTIVITY
# =========================================================

def _dnd(other):
    try:
        from systems.privacy import do_not_disturb
        return do_not_disturb(other)
    except Exception:                                     # noqa: BLE001
        return None


def perceived_activity(other):
    """Return a human-readable description of what 'other' is doing.
    Checks the interaction field first (new system), then the activity
    type (legacy), so both paths produce meaningful descriptions."""

    # Posture overlay — these postures are inherently visible and take
    # priority over whatever's in the activity dict (see
    # systems/health.py::apply_severity_consequences and
    # systems/grapple.py for how characters end up in them).
    # "incapacitated" covers both unconscious and dead (systems/health.py
    # merged them — the only real distinction is c["alive"], which an
    # observer can read directly, same as the character's own narrative
    # does), so it's handled separately from the flat lookup below.
    if other.get("posture") == "incapacitated":
        return "lying unconscious" if other.get("alive") is not False else "lying motionless — not breathing"

    posture_labels = {
        "leaning_wall":  "leaning against the wall",
        "crawling":      "crawling on the ground, badly hurt",
        "held_down":     "pinned to the ground",
        "holding_down":  "pinning someone to the ground",
    }
    posture_label = posture_labels.get(other.get("posture"))
    if posture_label:
        return posture_label

    activity = other.get("activity") or {}
    if not activity:
        return None

    # Prefer the specific interaction name (watch_tv, sit, cook, etc.)
    # over the generic activity type (interact, eat, sleep).
    key = (
        activity.get("interaction")
        or activity.get("type")
    )

    if not key:
        return None

    phase = activity.get("phase", "using")

    mapping = {
        # --- interactions (new system) ---
        "watch_tv":     "watching television",
        "watch_movie":  "watching a movie",
        "sit":             "sitting down",
        "sit_down_seat":   "sitting down",
        "lie_down":        "lying down",
        "lean_against_wall": "leaning against the wall",
        "sleep":        "sleeping",
        "nap":          "napping",
        "take_nap":     "napping",
        "cook":         "cooking",
        "eat":          "eating",
        "take_shower":  "taking a shower",
        "use_toilet":   "using the bathroom",
        "brush_teeth":  "brushing their teeth",
        "wash_hands":   "washing their hands",
        "use_computer": "using a computer",
        "read":         "reading",
        "work":         "working",
        "exercise":     "exercising",
        "clean":        "cleaning",
        "clean_floor":  "mopping the floor",
        "scrub":        "scrubbing",
        "wipe":         "wiping surfaces",
        "wash_dishes":  "washing dishes",
        "examine":      "examining something",
        "search":       "searching through something",
        "carry":        "carrying something",
        "socialize":    "talking with someone",
        "phone":        "on the phone",
        # --- legacy activity types ---
        "cook_food":    "cooking",
        "pay_bills":    "working on paperwork",
        "sort_mail":    "sorting through mail",
        "shop_online":  "shopping online",
        "argue":        "arguing",
        "wander":       "wandering around",
        "conversation": "having a conversation",
        "interact":     "doing something",
        "wait":         "waiting",
    }

    description = mapping.get(key)
    if not description and key != activity.get("type"):
        description = mapping.get(activity.get("type"))
    if not description:
        # the activity's own plain words (systems/doing.py) before the shrug: live (2026-11-23) a napping Daniel showed
        # up in Rachel's prompt as "currently doing something", so she kept trying to talk to him
        from systems.doing import VERBS
        description = VERBS.get(activity.get("type")) or VERBS.get(key)
        if description == "asleep":
            description = "sleeping"
    if not description:
        return "doing something"

    # Prefix walking phase so it reads naturally
    if phase == "walking":
        return f"walking somewhere to {description.replace('doing something', 'do something')}"

    return description


# =========================================================
# VISIBILITY SCORE
# =========================================================

def visibility_score(

    c,

    other,

    world
):

    from systems.vision import distance_tiles
    d = distance_tiles(c, other)

    rng = visual_range(c, world)
    base = max(0, 1 - (d / rng)) if rng > 0 else 0

    if spoken(other.get("current_speech")):

        base += 0.2

    if other.get(
        "emotion"
    ) in [

        "angry",
        "fear"
    ]:

        base += 0.15

    return min(
        1,
        base
    )


# =========================================================
# VISIBLE PEOPLE
# =========================================================

def perceive_people(

    c,

    world,

    max_people=8
):

    results = []

    vrange = visual_range(
        c,
        world
    )

    attention = c.get(
        "attention",
        {}
    )

    focus = attention.get(
        "focus"
    )

    fkey = None

    if focus:

        fkey = focus.get(
            "key"
        )

    for other in world.get(
        "characters",
        {}
    ).values():

        if other["id"] == c["id"]:
            continue

        if other.get(
            "off_grid"
        ) or other.get("inside_venue"):          # inside a business on the map (systems/venues.py): out of sight
            continue

        # Workplace NPCs (systems/workplace_npc.py) are real characters
        # but deliberately have no x/y at all -- never physically placed
        # or walked, only ever narrated off-grid/on the phone. Without
        # this guard, any real character whose perception loop reaches
        # one crashes here (manhattan() indexing a missing "x").
        if other.get(
            "is_workplace_npc"
        ):
            continue

        from systems.vision import distance_tiles
        d = distance_tiles(c, other)

        if d > vrange:
            continue

        trace = los_trace(c, other, world)
        if not trace["ok"]:
            _record_los(c, world, other, trace, d, "see")
            continue

        vis = visibility_score(

            c,

            other,

            world
        )

        # far off or hard to see: they may take them for someone else they know (systems/misrecognition.py)
        from systems.misrecognition import seen_as
        believed = seen_as(c, other, world, d, vrange, vis)
        _record_los(c, world, other, trace, d, "see",
                    believed=believed.get("name") if believed is not other else None)

        # =====================================
        # EXPOSURE TRACKING (systems/influence.py) — cumulative proximity,
        # distinct from trust/familiarity. Deliberately asymmetric: only
        # bumps the observer's own relationship entry, same as the rest of
        # this function's effects.
        # =====================================
        from brain.relationships import ensure_relationship
        exposure_rel = ensure_relationship(c, other["id"])
        exposure_rel["exposure_ticks"] = exposure_rel.get("exposure_ticks", 0) + 1

        # =====================================
        # ATTENTION REINFORCEMENT
        # =====================================

        if fkey == f"person:{other['id']}":

            vis += 0.25

        # =====================================
        # ROUTINE DEVIATION (systems/worries.py) — is what other is
        # doing right now unusual for THEM at this hour, per their own
        # tracked habits? Small per-firing bump; needs sustained
        # observation across many perception cycles to add up to
        # anything, same reasoning as secrets.py's decay-scale tuning.
        # =====================================
        try:
            from systems.habits import get_dominant_habit_for_hour
            from systems.worries import bump_suspicion
            hour = world.get("calendar", {}).get("hour", 0)
            dominant = get_dominant_habit_for_hour(other, hour)
            if dominant:
                dom_type, dom_strength = dominant
                cur_type = (other.get("activity") or {}).get("type")
                if cur_type and cur_type != dom_type:
                    cur_strength = other.get("habits", {}).get(f"{cur_type}@{hour}", 0)
                    if cur_strength < dom_strength * 0.2:
                        bump_suspicion(
                            c, other["id"], 0.005, "routine_deviation",
                            f"{other.get('name', other['id'])} was doing something unusual "
                            f"for this time of day",
                            world,
                        )
        except Exception:
            pass

        results.append({

            "id":
                other["id"],

            "name":
                believed.get(
                    "name"
                ),

            # who they took them for, when it's someone else (the name above is that person's)
            **({"mistaken_for": believed["id"]} if believed is not other else {}),

            "distance":
                d,

            "visibility":
                round(vis, 2),

            "appears":
                perceived_emotion(
                    c,
                    other
                ),

            "activity":
                perceived_activity(
                    other
                ),

            "speaking":
                bool(spoken(other.get("current_speech"))),

            # asleep / in the bathroom / on a work call (systems/privacy.py::do_not_disturb)
            "do_not_disturb":
                _dnd(other),
        })

    results.sort(

        key=lambda x: (

            x["visibility"]
            -
            x["distance"] * 0.05
        ),

        reverse=True
    )

    return results[:max_people]


# =========================================================
# AUDIBLE EVENTS
# =========================================================

def spoken(speech):
    """What is being said out loud. A text or an email shows above the sender too, but nobody hears it (live 2026-12-31)."""
    return speech if speech and speech.get("medium") not in ("text", "email") else None


def perceive_audio(

    c,

    world
):

    heard = []

    # Confirmed live bug (player report: two characters, both asleep,
    # each "saw" the other sleeping): a sleeping character is unconscious
    # -- they shouldn't register anything below a real wake-worthy
    # volume. Below SLEEP_HEARING_MIN_VOLUME, a sound just never reaches
    # `heard` at all while asleep -- it isn't muffled or misheard, it
    # simply doesn't happen for them, same as a real sleeper genuinely
    # not hearing a whispered conversation down the hall.
    is_asleep = (c.get("activity") or {}).get("type") == "sleep"
    sleep_min_tier = VOLUME_TIERS[SLEEP_HEARING_MIN_VOLUME]

    # =====================================
    # SPEECH
    # =====================================

    for other in world.get(
        "characters",
        {}
    ).values():

        if other["id"] == c["id"]:
            continue

        speech = spoken(other.get("current_speech"))

        if not speech:
            continue

        volume = speech.get("volume", DEFAULT_VOLUME)
        if is_asleep and VOLUME_TIERS.get(volume, VOLUME_TIERS[DEFAULT_VOLUME]) < sleep_min_tier:
            continue
        hrange = volume_range(c, volume)

        d = manhattan(
            c,
            other
        )

        modifier = sound_modifier(
            c,
            other,
            volume
        )

        effective = d / modifier

        if effective > hrange:
            continue

        # 1.0 = right next to the source, 0.0 = at the very edge of this
        # sound's volume-tiered range (see volume_range() -- bakes in
        # sense-trait/night multipliers same as before).
        clarity = max(0.0, 1 - (effective / hrange)) if hrange else 0.0
        # ... then what they're busy with and the noise in the room (systems/attention.py)
        from systems.attention import adjust as _attend, speech_alarm as _speech_alarm
        _alarm = _speech_alarm(speech)
        clarity, _dulled = _attend(c, world, clarity, volume, other["id"], _alarm)
        if clarity <= 0.05:
            continue
        if (speech.get("consider") or _alarm >= 0.5) and speech.get("utterance"):
            from systems.attention import consider as _consider
            _consider(c, world, f"speech:{other['id']}:{speech.get('tick')}",
                      f'You hear {other.get("name", "someone")} {"yell" if _alarm >= 0.5 else "say"}: "{speech["utterance"]}"',
                      clarity, _alarm)

        try:                                              # overheard: how they take it (systems/impressions.py)
            from systems.impressions import heard as _overheard
            _overheard(c, world, other, speech, clarity)
        except Exception as exc:                          # noqa: BLE001
            print(f"[perception] overheard: {exc!r}")

        real_topic = speech.get("topic")

        heard_topic = _perceived_topic(
            c["id"], other["id"], real_topic, clarity
        )

        # Below the mishearing band entirely, the character can't even
        # tell who's talking — distinct from mishearing *what* was said.
        # a voice only just made out may be taken for someone else's (systems/misrecognition.py)
        from systems.misrecognition import heard_as
        voice = heard_as(c, other, world, clarity) if clarity >= 0.3 else other
        heard_speaker = voice.get("name") if clarity >= 0.3 else None
        direction = sound_direction(c, other) if clarity >= 0.3 else None
        # Localizable enough to know who -> localizable enough to know
        # where, for systems/curiosity.py to path toward if it wants to
        # (a live id, not a snapshot x/y, since the speaker keeps moving).
        source_id = other["id"] if clarity >= 0.3 else None

        heard.append({

            "type":
                "speech",

            "speaker":
                heard_speaker,

            "source_id":
                source_id,

            # who really spoke, even when they couldn't tell -- only for VR Debug Draw (api/debug_draw.py)
            "debug_from":
                other["id"],

            **({"mistaken_for": voice["id"]} if voice is not other else {}),

            "topic":
                heard_topic,

            "tone":
                speech.get(
                    "speech_act"
                ),

            "volume":
                volume,

            "direction":
                direction,

            "distance":
                round(
                    effective,
                    2
                ),

            "clarity":
                round(clarity, 2),

            "alarm":
                _alarm,

            "to_me":
                speech.get("target") == c["id"],
        })

    # =====================================
    # AMBIENT SOUNDS
    # =====================================
    # Two sources: props.active_sound is a PERSISTENT source (e.g. a radio
    # or TV left on -- not currently populated by anything, but the field
    # stays live for that future use); world["ambient_sounds"] is
    # TRANSIENT one-off events (a window breaking, a smoke alarm) --
    # see emit_ambient_sound()/cleanup_ambient_sounds() below. Both go
    # through the same distance/volume/direction math.

    def _hear_ambient(x, y, sound, volume, source_id=None, alarm=None, identify=None):
        from systems.attention import adjust as _attend, sound_traits as _traits
        a0, i0 = _traits(sound, volume)
        alarm = a0 if alarm is None else alarm
        identify = i0 if identify is None else identify
        if is_asleep and VOLUME_TIERS.get(volume, VOLUME_TIERS[DEFAULT_VOLUME]) < sleep_min_tier and alarm < 0.8:
            return None
        hrange = volume_range(c, volume)
        d = abs(x - c["x"]) + abs(y - c["y"])
        if d > hrange:
            return None
        clarity = max(0.0, 1 - (d / hrange)) if hrange else 0.0
        clarity, _dulled = _attend(c, world, clarity, volume, source_id, alarm)
        if clarity <= 0.05:
            return None
        # hard to identify, or only faintly heard: a noise of some kind, from somewhere
        if identify * (0.5 + clarity) < 0.4:
            sound = "a loud noise" if VOLUME_TIERS.get(volume, 6) >= 12 else "a noise you can't make out"
            if identify < 0.4:
                clarity = min(clarity, 0.29)                  # can't place it either
        direction = sound_direction(c, {"x": x, "y": y}) if clarity >= 0.3 else None
        return {
            "type":     "ambient",
            "sound":    sound,
            "volume":   volume,
            "direction": direction,
            # Real source coordinates (unlike speech's source_id, ambient
            # sources have no persistent "id" to re-look-up later, so the
            # position is captured directly) -- systems/curiosity.py paths
            # toward this.
            "x":        x,
            "y":        y,
            "distance": d,
            "clarity":  round(clarity, 2),
            "alarm":    round(alarm, 2),
            "source_id": source_id,
        }

    for p in world.get(
        "props",
        []
    ):

        sound = p.get(
            "active_sound"
        )

        if not sound:
            continue

        event = _hear_ambient(p["x"], p["y"], sound, p.get("active_sound_volume", DEFAULT_VOLUME), p.get("id"))
        if event:
            heard.append(event)

    # what other people's activities sound like (systems/attention.py SOUNDS: a shower running, a vacuum cleaner)
    for o in world.get("characters", {}).values():
        snd = o.get("active_sound")
        if not snd or o is c or o.get("x") is None:
            continue
        event = _hear_ambient(o["x"], o["y"], snd.get("sound"), snd.get("volume", DEFAULT_VOLUME), o.get("id"),
                              snd.get("alarm"), snd.get("identify"))
        if event:
            heard.append(event)

    tick = world.get("tick", 0)
    for entry in world.get("ambient_sounds", []):
        if entry.get("expires_at_tick", 0) < tick:
            continue
        event = _hear_ambient(entry["x"], entry["y"], entry["sound"], entry.get("volume", DEFAULT_VOLUME), None,
                              entry.get("alarm"), entry.get("identify"))
        if event:
            heard.append(event)
            if entry.get("consider") or event.get("alarm", 0) >= 0.5:
                from systems.attention import consider as _consider
                where = f" ({event['direction']})" if event.get("direction") else ""
                _consider(c, world, f"sound:{entry.get('tick')}:{entry['sound']}",
                          f"You hear {event['sound'].replace('_', ' ')}{where}.", event.get("clarity", 0),
                          event.get("alarm", 0))

    # context_builder.py only renders audible_events[:4] into narrative
    # (a token-budget cap), so without a relevance sort a suspicious
    # character's target conversation can be truncated out under plain
    # insertion order even when attention.py is biased toward them —
    # sort clarity-first, with a bonus for a speaker this character has
    # an active worry about, so "watching closer" reliably survives the
    # cap (systems/worries.py).
    try:
        worries = c.get("worries", {})
        chars = world.get("characters", {})
        name_to_id = {p.get("name"): pid for pid, p in chars.items()}

        def _relevance(event):
            # Ambient events now carry a real clarity value too (see the
            # volume-tiered rewrite above) -- uniform lookup, 0.4 default
            # only for any event shape that somehow lacks the field.
            clarity = event.get("clarity", 0.4)
            speaker_id = name_to_id.get(event.get("speaker"))
            suspicion_bonus = 0.0
            if speaker_id and speaker_id in worries:
                suspicion_bonus = worries[speaker_id].get("suspicion_level", 0) * 0.5
            return clarity + suspicion_bonus

        heard.sort(key=_relevance, reverse=True)
    except Exception:
        pass

    try:                    # idle or talking: they turn toward the most noticeable thing heard (systems/attention.py)
        from systems.attention import attend as _turn_toward
        _turn_toward(c, world, heard)
    except Exception as exc:                              # noqa: BLE001
        print(f"[perception] attend: {exc!r}")

    return heard


# =========================================================
# PROP SEMANTIC TAGS
# =========================================================

# Maps anchor name prefixes to human-readable affordance tags
_ANCHOR_TAGS = {
    "anchor_sit":       "seatable",
    "anchor_sleep":     "sleepable",
    "anchor_cook":      "cookable",
    "anchor_eat":       "eatable",
    "anchor_watch":     "watchable",
    "anchor_use":       "usable",
    "anchor_work":      "workable",
    "anchor_shower":    "shower",
    "anchor_toilet":    "toilet",
    "anchor_open":      "openable",
    "anchor_read":      "readable",
    "anchor_exercise":  "exercise",
}


def build_prop_tags(prop, definitions):
    """
    Derive semantic tags for a prop from its template definition.
    Returns a list of plain-English tag strings the LLM can reason over.
    """
    tags = []
    template_id = prop.get("template")
    tpl = (
        definitions
        .get("prop_templates", {})
        .get(template_id, {})
    )

    # --- category ---
    category = tpl.get("category") or prop.get("category")
    if category:
        tags.append(category)

    # --- anchor-derived affordances ---
    interactions = []
    for anchor in tpl.get("anchors", []):
        aname = anchor.get("name", "")
        interaction = anchor.get("interaction")
        if interaction:
            interactions.append(interaction)
        for prefix, tag in _ANCHOR_TAGS.items():
            if aname.startswith(prefix):
                if tag not in tags:
                    tags.append(tag)
                break

    # --- storage ---
    storage = tpl.get("storage")
    if storage:
        accepted = storage.get("accepted_categories", [])
        if "food" in accepted or "drink" in accepted:
            tags.append("food_storage")
        else:
            tags.append("storage")

    # --- occupancy ---
    occupied_by = prop.get("occupied_by")
    if occupied_by:
        tags.append("occupied")
    else:
        tags.append("free")

    return tags, interactions


# =========================================================
# VISIBLE PROPS
# =========================================================

def perceive_props(

    c,

    world,

    max_props=12
):

    results = []

    from systems.exhaustion import attention_factor
    max_props = max(4, int(max_props * attention_factor(c, world)))      # worn out: fewer things noticed

    vrange = visual_range(
        c,
        world
    )

    definitions = world.get("definitions", {})

    for p in world.get(
        "props",
        []
    ):

        from systems.vision import distance_tiles
        d = distance_tiles(p, c)

        if d > vrange:
            continue

        # Behind a wall: not seen, so not on the list of things here (and not something to examine or use).
        if walls_between(c, p, world):
            continue

        tags, interactions = build_prop_tags(p, definitions)

        results.append({
            "id":           p["id"],
            "template":     p.get("template"),
            "distance":     round(d, 1),
            "tags":         tags,
            "interactions": interactions,
        })

    results.sort(
        key=lambda x: x["distance"]
    )

    return results[:max_props]


# =========================================================
# ENVIRONMENT
# =========================================================

def perceive_environment(

    c,

    world
):

    room = c.get(
        "room_id"
    )

    building = c.get(
        "building_id"
    )

    env = {

        "location":
            building,

        "room":
            room,

        "tick":
            world.get(
                "tick"
            ),

        "weather":
            world.get(
                "weather"
            ),

        "time_of_day":
            world.get(
                "time_of_day"
            )
    }

    nearby_props = 0

    clutter = 0

    for p in world.get(
        "props",
        []
    ):

        if p.get(
            "room_id"
        ) != room:
            continue

        nearby_props += 1

        if p.get(
            "is_trash"
        ):

            clutter += 1

    env["clutter"] = min(
        1,
        clutter / 10
    )

    env["crowded"] = (
        nearby_props > 25
    )

    # --- semantic room summary for LLM ---
    env["room_summary"] = _build_room_summary(
        c, world, env
    )

    return env


def _build_room_summary(c, world, env):
    """
    One-sentence natural language description of the immediate environment.
    Keeps the LLM oriented without forcing it to parse raw field names.
    """
    cal = world.get("calendar", {})
    hour = cal.get("hour", 12)
    if hour < 6:
        time_label = "in the middle of the night"
    elif hour < 12:
        time_label = "in the morning"
    elif hour < 17:
        time_label = "in the afternoon"
    elif hour < 21:
        time_label = "in the evening"
    else:
        time_label = "late at night"

    room = env.get("room") or "a room"
    location = env.get("location") or "somewhere"

    parts = [f"It is {time_label}."]
    parts.append(f"You are in {room} at {location}.")

    if env.get("clutter", 0) > 0.5:
        parts.append("The place is quite messy.")
    if env.get("crowded"):
        parts.append("It feels crowded.")

    # world["weather"] (systems/weather.py) is a dict, not a bare label --
    # this used to interpolate the dict itself (always falsy before
    # weather.py started setting it, so it silently never fired; would
    # have printed a raw dict repr the moment something finally did).
    weather_label = (env.get("weather") or {}).get("label")
    if weather_label and not env.get("location"):
        # Only worth mentioning when the character is actually outdoors --
        # env["location"] is the building id, None means outside (see
        # _build_environment's own building/room lookup above).
        parts.append(f"Outside it is {weather_label}.")

    return " ".join(parts)


# =========================================================
# SOCIAL SCENES
# =========================================================

def perceive_social_scenes(

    c,

    world
):

    scenes = []

    for conv in world.get(
        "conversations",
        {}
    ).values():

        if not conv.get(
            "active"
        ):
            continue

        participants = []

        visible = False

        for pid in conv.get(
            "participants",
            []
        ):

            p = world.get(
                "characters",
                {}
            ).get(pid)

            if not p:
                continue

            participants.append(
                p.get("name")
            )

            from systems.vision import distance_tiles
            d = distance_tiles(c, p)

            if d <= visual_range(
                c,
                world
            ):

                if line_of_sight(
                    c,
                    p,
                    world
                ):

                    visible = True

        if not visible:
            continue

        scenes.append({

            "type":
                "conversation",

            "topic":
                conv.get(
                    "topic"
                ),

            "tone":
                conv.get(
                    "tone"
                ),

            "participants":
                participants,

            "turn_owner":
                conv.get(
                    "turn_owner"
                ),

            "dominant":
                conv.get(
                    "dominant_speaker"
                ),

            "conflict":
                conv.get(
                    "conflict_level",
                    0
                ),

            "warmth":
                conv.get(
                    "warmth",
                    0
                )
        })

    return scenes


def select_focus(
    perception
):

    people = perception.get(
        "visible_people",
        []
    )

    if people:

        strongest = max(

            people,

            key=lambda p: p.get(
                "visibility",
                0
            )
        )

        return {

            "key":
                f"person:{strongest['id']}",

            "strength":
                strongest.get(
                    "visibility",
                    0.5
                )
        }

    scenes = perception.get(
        "social_scenes",
        []
    )

    if scenes:

        s = scenes[0]

        return {

            "key":
                f"scene:{s.get('topic','conversation')}",

            "strength":
                0.5
        }

    audio = perception.get(
        "audible_events",
        []
    )

    if audio:

        return {

            "key":
                "sound:ambient",

            "strength":
                0.3
        }

    return None


# =========================================================
# MAIN PERCEPTION
# =========================================================

_COMPASS = ("east", "south-east", "south", "south-west", "west", "north-west", "north", "north-east")


def _kind_of_person(other):
    age = other.get("age")
    if age is not None and age < 13:
        return "a child"
    if age is not None and age < 18:
        return "a teenager"
    sex = other.get("sex")
    return "a woman" if sex == "female" else ("a man" if sex == "male" else "a person")


def _coarse_doing(other):
    act = (other.get("activity") or {}).get("type")
    if other.get("is_moving") or act in ("roam", "jog", "walk"):
        return "moving about"
    if act in ("sit_down_seat", "relax", "watch_tv", "watch_movie", "read"):
        return "sitting"
    return "standing there"


def perceive_glimpsed(c, world, max_people=5):
    """People too far to recognise but near enough to make out at all (systems/vision.py). Never named: a nearer figure
    is a man, a woman, a child, and roughly what they are doing; a farther one is only a shape that looks like a person.
    The nearest first."""
    from systems.vision import distance_tiles, detail_tier, settings as vision_settings
    recognize, detect = visual_range(c, world), detection_range(c, world)
    if detect <= 0:
        return []
    meters = vision_settings(world)["tile_meters"]
    out = []
    for other in world.get("characters", {}).values():
        if other["id"] == c["id"] or other.get("off_grid") or other.get("is_workplace_npc") or other.get("inside_venue"):
            continue
        d = distance_tiles(c, other)
        tier = detail_tier(d, recognize, detect)
        if tier not in ("figure", "silhouette"):
            continue
        trace = los_trace(c, other, world)
        _record_los(c, world, other, trace, d, "glimpse")
        if not trace["ok"]:
            continue
        angle = math.atan2(other.get("y", 0) - c.get("y", 0), other.get("x", 0) - c.get("x", 0))
        direction = _COMPASS[int(round(angle / (math.pi / 4))) % 8]
        if tier == "figure":
            what = f"{_kind_of_person(other)}, {_coarse_doing(other)}"
        else:
            what = "a shape that looks like a person"
        out.append({"tier": tier, "distance_m": round(d * meters), "direction": direction, "what": what, "_d": d})
    out.sort(key=lambda e: e["_d"])
    for e in out:
        e.pop("_d")
    return out[:max_people]


def perceive(
    c,
    world
):

    # Confirmed live bug (player report: two characters, each asleep in
    # their own room, each "saw" the other one sleeping): visual
    # perception ran unconditionally regardless of the observer's own
    # activity -- a sleeping character has their eyes closed and cannot
    # see anything at all, full stop. No visible_people, no sighting/
    # observation logging that rides on it, while asleep. They can still
    # be reached by a loud-enough SOUND (see perceive_audio()'s own
    # is_asleep gate, SLEEP_HEARING_MIN_VOLUME) -- this only blocks sight.
    is_asleep = (c.get("activity") or {}).get("type") == "sleep"
    c["_los_checks"] = {"tick": world.get("tick", 0), "checks": []}      # this look's sight-line tests (_record_los)

    perception_people = [] if is_asleep else perceive_people(
        c,
        world
    )

    visible_people = []
    glimpsed = [] if is_asleep else perceive_glimpsed(c, world)

    for other in perception_people:

        target = (
            world["characters"]
            .get(other["id"])
        )

        if not target:
            continue

        enriched = dict(other)

        # a worn-out character picks up less of what they look at (systems/exhaustion.py)
        from systems.exhaustion import attention_factor
        enriched["description"] = (
            systems.perception.descriptions.build_visible_person_description(
                c,
                target,
                world.get(
                    "definitions",
                    {}
                )
            )
            if attention_factor(c, world) >= 0.75 else ""
        )

        # Include body snapshot so context_builder can surface odor/breath cues
        enriched["body"] = {
            "odor":          target.get("body", {}).get("odor", 0),
            "mouth_hygiene": target.get("body", {}).get("mouth_hygiene", 100),
        }

        visible_people.append(
            enriched
        )

        # systems/behavior_patterns.py -- log what c saw this person
        # doing, riding on perception's own visible_people computation
        # rather than a separate observation scan.
        try:
            from systems.behavior_patterns import log_observation
            log_observation(c, target, world)
        except Exception:
            pass
        try:                                              # and what impression that leaves (systems/impressions.py)
            from systems.impressions import saw
            saw(c, world, target)
        except Exception as exc:                          # noqa: BLE001
            print(f"[perception] impressions: {exc!r}")

        # systems/social_memory.py -- once per real day, the FIRST time c
        # actually sees this specific person, recall what's stored about
        # them and review any social-contract obligations between them.
        try:
            from systems.social_memory import maybe_review_on_sighting
            maybe_review_on_sighting(c, target, world)
        except Exception:
            pass

        # systems/social_memory.py -- per the user's explicit ask, a
        # separate faster-cadence (30 real minutes) sibling that CREATES
        # a fresh memory of where this person was, what they were doing,
        # and what mood they seemed in, rather than just recalling
        # existing memories once/day like the call above.
        try:
            from systems.social_memory import maybe_log_sighting_observation
            maybe_log_sighting_observation(c, target, world)
        except Exception:
            pass

    perception = {

        "visible_people":
            visible_people,

        "glimpsed":
            glimpsed,

        "social_scenes":
            perceive_social_scenes(
                c,
                world
            ),

        "audible_events":
            perceive_audio(
                c,
                world
            ),

        "visible_props":
            perceive_props(
                c,
                world
            ),

        "environment":
            perceive_environment(
                c,
                world
            ),

        # "news_feed" was the key read here previously, but nothing in
        # the codebase ever writes to it (media.py/crisis.py/politics.py
        # all append to world["news"] instead) -- so this always returned
        # empty, and no character's LLM context ever actually saw a news
        # item despite the architecture docs claiming otherwise.
        # Repointed to the real, populated key.
        "news":
            world.get(
                "news",
                []
            )[-5:],

        "events":
            world.get(
                "active_events",
                []
            )[-5:]
    }

    perception["focus"] = (
        select_focus(
            perception
        )
    )

    c["perception"] = perception

    # Notice some of what's in view, and where people are (systems/spotted.py).
    try:
        from systems.spotted import on_perceive
        on_perceive(c, world, perception.get("visible_props"), perception.get("visible_people"))
    except Exception as exc:                       # noqa: BLE001 -- noticing must never break perception
        print(f"[spotted] {c.get('id')}: {exc!r}")

    # Diff this tick's visible people against last tick's to fire
    # person_entered_view wakes (see brain/cognition_scheduler.py) for
    # newly-visible people only — not a poll every tick regardless of
    # change, and not every tick someone merely stays in view.
    current_visible_ids = {p["id"] for p in visible_people if p.get("id")}
    prev_visible_ids_list = c.get("_prev_visible_ids")

    if prev_visible_ids_list is not None:
        from core.event_bus import emit
        newly_visible = current_visible_ids - set(prev_visible_ids_list)
        for other_id in newly_visible:
            other_entry = next((p for p in visible_people if p["id"] == other_id), None)
            emit("person_entered_view", {
                "observer_id": c["id"],
                "subject_id": other_id,
                "subject_name": (other_entry or {}).get("name") or other_id,
            })
    # else: first-ever perception pass for this character — seed silently,
    # don't fire a wake for every person already in view on world load.

    # Stored as a list, not a set — the world is persisted as JSON
    # (core/cache.py::validate_json_safe), which rejects Python sets.
    c["_prev_visible_ids"] = list(current_visible_ids)

    return perception