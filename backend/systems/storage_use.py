"""
systems/storage_use.py -- drawers, cabinets and cupboards that actually hold things and give them up.

The user, 2026-12-15: "what exactly does interact action do when target is utensil drawer?" -- nothing: "interact" with
a storage prop played a 10 s ("grab item") or 15 s ("open storage") animation and that was it, and the model's own word
("spoon") was taken as an interaction no code knew -- a 60 s animation of nothing. And every drawer and cabinet in the
Carters' house was empty.

  STOCKED -- a household's kitchen storage starts with the everyday things in it, once (stock): the utensil drawer
    forks, table knives, spoons, teaspoons; a kitchen cabinet plates, bowls, mugs, glasses. prop["_stocked"].
  OPEN (interaction "open_storage") -- they see what's in it: "In the kitchen utensil drawer: 4 Forks, 4 Spoons...".
  GRAB (interaction "grab_item", activity["wanted"] = what they're after: "spoon") -- one of it out into their hand
    (held_stack); without a wanted thing, the first thing in there. Not there: they're told what IS there.
  The model's own word -- "interact | the kitchen utensil drawer | spoon" -- becomes grab_item with wanted "spoon"
    (systems/action_router.py::_route_interact, fit_interaction).
"""

import copy
import re

STOCK = {
    "kitchen_utensil_drawer": [("fork", 4), ("knife_table", 4), ("spoon", 4)],
    "kitchen_cabinet":        [("plate_ceramic", 4), ("bowl_ceramic", 4), ("mug_ceramic", 3), ("glass_water", 4)],
}
_STOP = {"a", "an", "the", "some", "my", "of", "grab", "get", "take", "item", "out", "from"}


def _household_home(world, prop):
    bid = prop.get("building_id")
    for hh in (world.get("households") or {}).values():
        if bid and (bid == hh.get("home_id") or bid in (hh.get("building_ids") or [])):
            return True
    return False


def stock(world, prop):
    """The everyday things in a home's kitchen storage, once. Returns True if it was stocked now."""
    if prop.get("_stocked") or prop.get("template") not in STOCK or not _household_home(world, prop):
        return False
    from systems.containers import ensure_prop_storage, add_to_container
    from systems.personal_items import make_item_stack
    box = ensure_prop_storage(prop, world)
    if box is None:
        return False
    for tid, n in STOCK[prop["template"]]:
        try:
            add_to_container(box, make_item_stack(tid, n, world=world))
        except Exception:                                # noqa: BLE001 -- a template missing from this world
            pass
    prop["_stocked"] = True
    return True


def _words(s):
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", str(s or "").lower())} - _STOP


def _label(prop):
    return str(prop.get("template") or "storage").replace("_", " ")


def contents_line(prop):
    items = prop.get("items") or []
    if not items:
        return f"The {_label(prop)} is empty."
    bits = [f"{i.get('quantity', 1)} {i.get('name') or i.get('template_id')}" + ("s" if i.get("quantity", 1) > 1 else "")
            for i in items]
    return f"In the {_label(prop)}: {', '.join(bits)}."


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def open_storage(c, world, prop):
    from systems.containers import ensure_prop_storage
    from systems.prop_locks import may_open
    if not may_open(c, world, prop):                      # locked (systems/prop_locks.py)
        return None
    stock(world, prop)
    if ensure_prop_storage(prop, world) is None:
        return None
    line = contents_line(prop)
    _tell(c, line)
    return line


def find(prop, wanted):
    """The entry in prop's contents that `wanted` names ("spoon", "a mug"), or None."""
    want = _words(wanted)
    if not want:
        return None
    best, score = None, 0
    for i in prop.get("items") or []:
        have = _words(i.get("name")) | _words(str(i.get("template_id") or "").replace("_", " "))
        s = len(want & have)
        if s > score:
            best, score = i, s
    return best


def grab(c, world, prop, wanted=None):
    """One of `wanted` (or the first thing) out of prop into their hand. Returns the item, or None."""
    from systems.containers import ensure_prop_storage, remove_from_container
    from systems.prop_locks import may_open
    if not may_open(c, world, prop):                      # locked (systems/prop_locks.py)
        return None
    stock(world, prop)
    if ensure_prop_storage(prop, world) is None:
        return None
    entry = find(prop, wanted) if wanted else ((prop.get("items") or [None])[0])
    if entry is None:
        what = wanted or "anything"
        _tell(c, f"There's no {what} in the {_label(prop)}. " + contents_line(prop))
        return None
    got = remove_from_container(prop, entry["id"], 1)
    if not got.get("success"):
        return None
    item = copy.deepcopy(got["item"])
    if got.get("reason") == "partial":                   # the rest stays in the drawer under the old id
        item["id"] = f"{entry['id']}_{world.get('tick', 0)}_{len(c.get('held_stack') or [])}"
    item["quantity"] = 1
    item["location"] = "held"
    from systems.hands import take_into_hands                # the pile, a pocket or a hand -- if there's room
    if not take_into_hands(c, item):
        from systems.containers import add_to_container
        add_to_container(prop, item)
        return None
    _tell(c, f"You took a {item.get('name') or item.get('template_id')} from the {_label(prop)}.")
    return item


# interactions any prop can be the target of, whatever its template lists (handled elsewhere)
GENERIC = {"eat", "drink", "sit", "sit_down", "lie_down", "examine", "search", "clean", "trash", "destroy", "carry",
           "collect", "toggle_light", "toggle_room_lights", "use", "repair", "fix"}


def fit_interaction(world, prop, interaction, action=None):
    """(interaction, wanted): the model's interaction made one this prop really offers. A storage prop: anything else
    named ("spoon", "get a mug") is grab_item with that as what's wanted; otherwise its first own interaction."""
    tpl = ((world.get("definitions") or {}).get("prop_templates") or {}).get(prop.get("template")) or {}
    offered = [a.get("interaction") for a in tpl.get("anchors") or [] if a.get("interaction")]
    wanted = (action or {}).get("item") or (action or {}).get("what") or (action or {}).get("detail")
    if not interaction or interaction in offered or interaction in GENERIC or not offered:
        return interaction, (wanted if interaction == "grab_item" else None)
    if tpl.get("storage"):
        pick = "grab_item" if "grab_item" in offered else ("open_storage" if "open_storage" in offered else offered[0])
        return pick, (wanted or interaction.replace("_", " "))
    return offered[0], None


def on_interact_done(c, world, act):
    """systems/activities.py::complete_activity, an "interact" with a storage prop."""
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, act.get("target_id"))
    if not prop:
        return None
    if act.get("interaction") == "open_storage":
        return open_storage(c, world, prop)
    if act.get("interaction") == "grab_item":
        return grab(c, world, prop, act.get("wanted"))
    return None
