"""
systems/hands.py -- what a character can carry at once (the user, 2026-12-17: larger things that don't fit in a
pocket -- a vacuum cleaner -- are carried in the hands, and hands are limited; the stack too has to respect size).

Item "size" (item_templates, 1-4; "small"/"medium"/"large" on a few): 1 a small thing, 2 a pot / a pair of shoes /
a towel, 3 a mop / a guitar / a bag of groceries, 4 a vacuum cleaner / a bicycle / a laptop.

  pocket   only small things (size 1) and phones (stored with size 3, but they go in a pocket).
  hands    two. Small things (size 1) don't count -- a toothbrush and toothpaste, a knife and a spoon, are carried
           along with whatever else. Size 2-3 takes a hand; size 4 takes both. At most one bulky thing (size 3+).
           A prop being carried (furniture), or a baby held, takes both.
  stack    things carried as a pile (plates, towels, folded laundry): at most STACK_SLOTS of size; nothing of
           size 4; nothing marked "not_stackable". A small pile (2 slots or less) takes one hand, a bigger one both.
"""

POCKET_CATEGORIES = {"smartphone", "phone", "medicine", "accessory", "keys", "wallet", "cigarettes"}
WORD_SIZES = {"tiny": 1, "small": 1, "medium": 2, "large": 3, "huge": 4}
HANDS = 2
BULKY = 3                 # size at/above which only one can be carried
BOTH_HANDS = 4            # size at/above which it takes both hands
STACK_SLOTS = 8
SMALL_STACK = 2           # a pile this size or smaller is carried in one hand


def size_of(item):
    """The item's size, 1-4."""
    if not isinstance(item, dict):
        return 1
    s = item.get("size")
    if isinstance(s, str):
        s = WORD_SIZES.get(s.lower(), 1)
    try:
        s = int(s) if s is not None else 1
    except (TypeError, ValueError):
        s = 1
    if str(item.get("category") or "").lower() in POCKET_CATEGORIES:
        s = min(s, 1)
    return max(1, min(4, s))


def pocketable(item):
    return size_of(item) <= 1


def hands_for(item):
    s = size_of(item)
    return 0 if s <= 1 else (2 if s >= BOTH_HANDS else 1)


def stack_slots(c):
    return sum(size_of(i) * max(1, int(i.get("quantity") or 1)) for i in c.get("held_stack") or [])


def _stack_hands(slots):
    return 0 if slots <= 0 else (1 if slots <= SMALL_STACK else 2)


def held(c):
    """Things in their hands (not the stack)."""
    return [i for i in c.get("inventory") or [] if i.get("location") == "held"]


def hands_used(c, exclude_ids=()):
    if c.get("carrying") or ((c.get("activity") or {}).get("type") == "hold_baby"):
        return HANDS
    n = sum(hands_for(i) for i in held(c) if i.get("id") not in exclude_ids)
    return n + _stack_hands(stack_slots(c))


def _bulky_held(c, exclude_ids=()):
    return [i for i in held(c) + list(c.get("held_stack") or [])
            if size_of(i) >= BULKY and i.get("id") not in exclude_ids]


def can_hold(c, item):
    """Room in their hands for it (as a held thing, not on the stack)?"""
    need = hands_for(item)
    if need == 0:
        return not (c.get("carrying") or (c.get("activity") or {}).get("type") == "hold_baby")
    if hands_used(c, exclude_ids=(item.get("id"),)) + need > HANDS:
        return False
    return not (size_of(item) >= BULKY and _bulky_held(c, exclude_ids=(item.get("id"),)))


def stackable(item):
    return item.get("stack_position") != "not_stackable" and size_of(item) < BOTH_HANDS


def can_stack(c, item):
    """Can it go on the pile they're carrying?"""
    if not stackable(item):
        return False
    slots = stack_slots(c) + size_of(item) * max(1, int(item.get("quantity") or 1))
    if slots > STACK_SLOTS:
        return False
    if c.get("carrying") or (c.get("activity") or {}).get("type") == "hold_baby":
        return False
    other = sum(hands_for(i) for i in held(c))
    if other + _stack_hands(slots) > HANDS:
        return False
    return not (size_of(item) >= BULKY and _bulky_held(c))


def where(c, item):
    """Where a thing they take goes: "pocket", "held", or None (no room)."""
    if pocketable(item):
        return "pocket"
    return "held" if can_hold(c, item) else None


def full_note(c, item):
    """What they're told when they can't take it."""
    busy = [i.get("name") or str(i.get("template_id") or "something").replace("_", " ")
            for i in held(c) if hands_for(i)]
    if c.get("held_stack"):
        busy.append(f"a pile of {len(c['held_stack'])} things")
    if c.get("carrying"):
        busy.append("what you're carrying")
    what = item.get("name") or str(item.get("template_id") or "it").replace("_", " ")
    return (f"You can't take the {what}: your hands are full ({', '.join(busy) or 'busy'}). "
            f"Put something down first.")


def tell_full(c, item):
    note = full_note(c, item)
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(note)
    return note


def make_room(c, world, item, keep=()):
    """Free their hands for `item` by putting down what they're holding that isn't in `keep` (ids) -- right where they
    are. True if it fits afterwards."""
    if can_hold(c, item):
        return True
    from systems.personal_items import drop_item
    for other in sorted(held(c), key=hands_for, reverse=True):
        if other.get("id") in keep or not hands_for(other):
            continue
        if pocketable(other):
            other["location"] = "pocket"
        else:
            drop_item(c, other["id"], world)
        if can_hold(c, item):
            return True
    if c.get("held_stack") and not any(i.get("id") in keep for i in c["held_stack"]):
        try:
            from systems.action_router import _route_put_down_stack
            _route_put_down_stack(c, world, {})
        except Exception:                                 # noqa: BLE001
            pass
    return can_hold(c, item)


def context_line(c):
    """For their turn: what's in their hands, when anything is."""
    things = [i.get("name") or str(i.get("template_id")).replace("_", " ") for i in held(c) if hands_for(i)]
    if c.get("held_stack"):
        things.append(f"a pile of {len(c['held_stack'])} things ({stack_slots(c)}/{STACK_SLOTS})")
    if not things:
        return None
    free = HANDS - hands_used(c)
    return (f"In your hands: {', '.join(things)}"
            + (" -- both hands are full; put something down before picking anything else up." if free <= 0 else "."))


def take_into_hands(c, item):
    """A thing taken out of storage, with nothing said about where: onto the pile in their hand if it stacks and
    there's room (as before), else a pocket or a hand. False (and they're told) when there's no room at all."""
    from systems.item_stack import add_to_held_stack
    if can_stack(c, item):
        add_to_held_stack(c, item)
        return True
    loc = where(c, item)
    if loc is None:
        tell_full(c, item)
        return False
    item["location"] = loc
    from systems.personal_items import add_item
    add_item(c, item)
    return True
