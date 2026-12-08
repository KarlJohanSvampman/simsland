"""
social_odor.py — smell-based social pressure system.

When a character is near someone who smells strongly, they may generate
an intention to suggest that person shower, or move away from them.

Called from generate_social_intentions in a new pass.
"""

from systems.body import get_odor_label
from brain.intentions import add_intention

# Distance within which smell is perceived (grid units)
SMELL_RADIUS = 4

# Below this odor no social reaction
ODOR_NOTICE_THRESHOLD = 40   # "noticeably unpleasant"
ODOR_STRONG_THRESHOLD = 65   # "strongly unpleasant"

# Live (2026-12-08): suggest_hygiene was raised 88 times a day and done 13 -- toward anyone who came within four
# tiles, again and again, and it sat on the list (blocked: "no plan that could work") long after they'd gone. Now:
# only someone close enough to say it to (household, under the same roof, or a friend), once per person per COOLDOWN, and it goes when
# they've washed (done) or aren't around any more.
COOLDOWN_TICKS = 6 * 3600
CLOSE_FRIENDSHIP = 30
STALE_RADIUS = SMELL_RADIUS * 3


def _may_suggest(c, other_id, world):
    other = (world.get("characters") or {}).get(other_id) or {}
    if not other:
        return False
    close = ((other.get("household_id") and other.get("household_id") == c.get("household_id"))
             or (other.get("building_id") and other.get("building_id") == c.get("building_id")))   # under one roof
    rel = (c.get("relationships") or {}).get(other_id) or {}
    if not close and (rel.get("friendship", 0) or 0) < CLOSE_FRIENDSHIP:
        return False
    last = (c.get("_hygiene_suggested") or {}).get(other_id, -10 ** 9)
    if world.get("tick", 0) - last < COOLDOWN_TICKS:
        return False
    c.setdefault("_hygiene_suggested", {})[other_id] = world.get("tick", 0)
    return True


def settle_hygiene_intentions(c, world):
    """A suggest_hygiene whose target has washed is done; one whose target isn't around any more goes."""
    from brain.intention_history import mark
    chars = world.get("characters") or {}
    keep = []
    for i in c.get("active_intentions") or []:
        if i.get("type") != "suggest_hygiene":
            keep.append(i)
            continue
        other = chars.get(i.get("target_id")) or {}
        odor = (other.get("body") or {}).get("odor", 0) or 0
        far = (other.get("x") is None or c.get("x") is None or other.get("off_grid")
               or abs(other["x"] - c["x"]) + abs(other["y"] - c["y"]) > STALE_RADIUS)
        if odor < ODOR_NOTICE_THRESHOLD:
            mark(c, world, "suggest_hygiene", "done", "they've washed", target=i.get("target_id"))
        elif far:
            mark(c, world, "suggest_hygiene", "dropped", "they weren't around any more", target=i.get("target_id"))
        else:
            keep.append(i)
    c["active_intentions"] = keep


def generate_odor_social_intentions(c, world):
    """
    Scan nearby characters. If anyone smells strongly enough, generate
    a low-priority intention to address it (comment, suggest shower, move away).
    """
    settle_hygiene_intentions(c, world)
    perception = c.get("perception", {})
    visible    = perception.get("visible_people", [])

    for person_snapshot in visible:
        dist  = person_snapshot.get("distance", 999)
        if dist > SMELL_RADIUS:
            continue

        body_snap = person_snapshot.get("body", {})
        odor      = body_snap.get("odor", 0)

        if odor < ODOR_NOTICE_THRESHOLD:
            continue

        other_id   = person_snapshot.get("id")
        odor_label = get_odor_label(odor)

        if odor >= ODOR_STRONG_THRESHOLD and _may_suggest(c, other_id, world):
            # Strong smell: suggest shower or move away
            add_intention(c, {
                "type":       "suggest_hygiene",
                "category":   "social",
                "target_id":  other_id,
                "priority":   35,
                "reason":     f"nearby_character_smells_{odor_label.replace(' ', '_')}",
                "context":    {
                    "odor_label": odor_label,
                    "other_id":   other_id,
                    "other_name": person_snapshot.get("name"),
                },
            })
        else:
            # Mild smell: just note it internally (LLM context surfaces it)
            # No hard intention, let the LLM decide how to react
            pass


def apply_odor_social_pressure(smelly_c, world):
    """
    Called when a character has high odor. Push surrounding characters to
    generate a suggest_hygiene intention if they haven't recently.
    Runs from sim_loop on a slow cadence.
    """
    odor = smelly_c.get("body", {}).get("odor", 0)
    if odor < ODOR_NOTICE_THRESHOLD:
        return

    cid = smelly_c["id"]
    from brain.perception import walls_between
    if (smelly_c.get("activity") or {}).get("type") == "sleep" or smelly_c.get("off_grid"):
        return
    for other_c in world.get("characters", {}).values():
        if other_c["id"] == cid:
            continue
        # awake, on the map, and in the same space (not through a wall): asleep nobody notices or says anything
        if (other_c.get("activity") or {}).get("type") == "sleep" or other_c.get("off_grid") or other_c.get("x") is None:
            continue
        if walls_between(other_c, smelly_c, world):
            continue
        # Rough distance check
        dx = abs(other_c.get("x", 0) - smelly_c.get("x", 0))
        dy = abs(other_c.get("y", 0) - smelly_c.get("y", 0))
        if dx + dy > SMELL_RADIUS:
            continue
        if not _may_suggest(other_c, cid, world):
            continue
        add_intention(other_c, {
            "type":      "suggest_hygiene",
            "category":  "social",
            "target_id": cid,
            "priority":  30,
            "reason":    "nearby_character_smells",
            "context": {
                "odor_label": get_odor_label(odor),
                "other_id":   cid,
                "other_name": smelly_c.get("name"),
            },
        })


def odor_active(c, world):
    """Does this character smell enough to be noticed (core/flow.py PERCHAR `social_odor`)."""
    if c.get("is_workplace_npc"):
        return False
    return ((c.get("body") or {}).get("odor", 0) or 0) >= ODOR_NOTICE_THRESHOLD

