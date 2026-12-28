"""
systems/litter.py -- mess you can see: the wrapper, the empty can, the plate left on the table, as real items on the map.

The user, 2026-12-15: "I still see a lot of arguments about cleaning or else someone leaving a mess ... when are they
leaving stuff around? ... if they leave a mess there should be items on the ground, whether something they dropped or
else trash, what is it that tells a character that things are left lying around? I want those things to be visible and
trash to be generated as a new item and visible".

Before: "mess" was only a number per room (systems/chores.py: every activity costs some cleanliness). When a room fell
below someone's threshold they either cleaned it or blamed a RANDOM housemate ("left_mess" grievance -> a fight) --
nothing anyone had actually left, nothing on the map.

Now:
  LEAVING IT -- finishing something to eat, drink or smoke (body.py::on_consume_complete) leaves what's left of it: a
    plated meal its plate, takeout the box, chips or a candy bar the wrapper, a soda the can, a beer the bottle, coffee
    the cup, a cigarette the butt, fruit the peel. Tidy people put it away (the plate in the sink, the rest in the bin)
    -- nothing is left; others leave it where they were: on the table next to them, else on the floor. A new item in
    world["placed_items"] (litter: kind, left_by, zone), drawn as a small placeholder (frontend _FALLBACK_ITEM_LOOK).
    Each piece lying in a room makes it LITTER_COST dirtier (chores.get_room_cleanliness).
  SEEING IT -- what tells someone things are lying around is seeing them: litter in the room they're in (same zone) is
    noticed (c["seen_litter"]). Then, now and then:
      their own: they pick it up (tidier people sooner);
      a housemate's: a nag-leaning person holds it against whoever left it (grievance "left_mess", naming the thing --
        and only them, not a random housemate); anyone else just picks it up;
      a child doesn't blame anyone, and only clears up their own.
    Picking up: walk to it, take it -- a plate goes in the sink (it's still a dirty dish: chores' dirty_dishes), the rest
    in the bin (gone).
  CLEANING a room (floors / surfaces: chores.mark_zone_cleaned) clears every piece in it; washing up
    (chores.clear_dirty_dishes) the plates.

No litter in sight, just a dirty room (dust, floors): nobody's to blame -- they clean it or not (chores.py).
"""

import random

from core import scheduler as _scheduler
from systems.build_up import builds

OWNER = "litter"
SWEEP_S = 30
LITTER_COST = 6.0              # cleanliness per piece lying in a zone
REACT_CHANCE = 0.25            # per sweep, someone with litter in view and free to deal with it
TIDY_GIVE_UP_S = 5 * 60
REACH = 1.6
MAX_LITTER = 300               # world-wide: the oldest go (the town's cleaners) past this

KINDS = {
    #  kind           name                 put away to
    "dirty_plate":  ("dirty plate",       "sink"),
    "takeout_box":  ("empty takeout box", "bin"),
    "wrapper":      ("snack wrapper",     "bin"),
    "can":          ("empty can",         "bin"),
    "bottle":       ("empty bottle",      "bin"),
    "cup":          ("dirty cup",         "sink"),
    "butt":         ("cigarette butt",    "bin"),
    "peel":         ("fruit peel",        "bin"),
    # left over from doing things (on_activity_finished below): "away" = theirs, to be put back where it belongs
    "food_packaging": ("food packaging",  "bin"),
    "dirty_pan":    ("dirty pan",         "sink"),
    "newspaper":    ("old newspaper",     "bin"),
    "paper_scraps": ("paper scraps",      "bin"),
    "toy":          ("toy",               "away"),
    "board_game":   ("board game",        "away"),
    "book":         ("book",              "away"),
    "magazine":     ("magazine",          "away"),
    "school_papers": ("school papers",    "away"),
    "drawing_supplies": ("drawing supplies", "away"),
    "clothes":      ("pile of clothes",   "away"),
}

# what doing something can leave lying around (the user, 2026-12-15: "any activity requiring items or based on using
# things like cooking ought to both reduce cleanliness and possibly also leave items around, and/or a trash item"):
# words in the activity type -> [(kind, chance)]. The chance is for an ordinary person; messier people leave more,
# tidier people less (leave_chance). Cleanliness itself already drops per activity (systems/chores.py, mess_costs.json).
ACTIVITY_LEFTOVERS = [
    (("cook", "prepare_food", "bake", "make_sandwich", "make_breakfast"), [("food_packaging", 0.6), ("dirty_pan", 0.45)]),
    (("homework", "study"), [("school_papers", 0.45)]),
    (("board_game", "monopoly", "pictionary", "puzzle", "play_cards", "card_game"), [("board_game", 0.5)]),
    (("play_with_toys", "play_toys", "play_pretend", "play_with_friend", "play_with_sibling", "playtime"), [("toy", 0.55)]),
    (("read_newspaper",), [("newspaper", 0.5)]),
    (("read_magazine",), [("magazine", 0.4)]),
    (("read_book", "read"), [("book", 0.3)]),
    (("draw", "paint", "craft", "color"), [("drawing_supplies", 0.4), ("paper_scraps", 0.3)]),
    (("fold_laundry", "dry_laundry", "change_clothes", "get_dressed", "undress"), [("clothes", 0.25)]),
]
AWAY_KINDS = {k for k, (_n, where) in KINDS.items() if where == "away"}

MESSY = {"messy", "lazy", "slob", "careless", "disorganized", "chaotic", "absent_minded", "low_self_control",
         "rebellious", "impulsive"}
TIDY = {"organized", "neat", "tidy", "clean_freak", "conscientious", "disciplined", "responsible", "perfectionist",
        "orderly", "meticulous"}


def _traits(c):
    return {str(t).lower().replace(" ", "_") for t in list(c.get("traits") or []) + list(c.get("personality_traits") or [])}


def leave_chance(c):
    """How likely they leave it lying rather than putting it away."""
    t = _traits(c)
    p = 0.35
    if t & MESSY:
        p = 0.7
    if t & TIDY:
        p = 0.08
    age = c.get("age") if isinstance(c.get("age"), (int, float)) else 30
    if age < 13:
        p = max(p, 0.6)
    elif age < 18:
        p = max(p, 0.5)
    return p


def kind_for(item_tmpl):
    """What's left over after eating / drinking / smoking this, or None."""
    if str(item_tmpl.get("resource_type") or "").upper() == "MEAL":
        return "dirty_plate"                             # a serving of the household's cooked meal
    tid = str(item_tmpl.get("template_id") or item_tmpl.get("template") or item_tmpl.get("id") or "").lower()
    name = str(item_tmpl.get("name") or "").lower()
    s = f"{tid} {name}"
    if tid.startswith("takeout_") or "takeout" in s:
        return "takeout_box"
    if item_tmpl.get("dish_name") or "plate_of" in s or "bowl_of" in s:
        return "dirty_plate"
    if "cigarette" in s or "joint" in s:
        return "butt"
    if "can_of" in s or " can" in s:
        return "can"
    if "bottle" in s:
        return "bottle"
    if "cup_of" in s or "coffee" in s or "tea" in s.split():
        return "cup"
    if any(w in s for w in ("chips", "candy", "snack", "_bar", "cookie", "crisps", "chocolate")):
        return "wrapper"
    if any(w in s for w in ("banana", "orange", "apple")):
        return "peel"
    return None


def _zone(c):
    return c.get("room_id") or c.get("building_id")


def _near_surface(c, world):
    try:
        from systems.phone import _find_nearest_surface
        return _find_nearest_surface(c, world, 2.5)
    except Exception:                                    # noqa: BLE001
        return None


def place(world, c, kind, what=None, x=None, y=None):
    """A new piece of litter where c is (on the table next to them, else the floor). Returns the item."""
    tick = world.get("tick", 0)
    name, _ = KINDS[kind]
    surface = _near_surface(c, world) if x is None else None
    if surface:
        x, y = surface.get("x"), surface.get("y")
    elif x is None:
        x, y = c.get("x", 0), c.get("y", 0)
    items = world.setdefault("placed_items", {})
    iid = f"litter_{tick}_{c.get('id', 'x')[-6:]}_{len(items)}"
    item = {"id": iid, "template_id": f"litter_{kind}", "name": name + (f" ({what})" if what else ""),
            "object_type": f"litter_{kind}", "location": "placed", "x": x, "y": y,
            "building_id": c.get("building_id"), "room_id": c.get("room_id"), "zone": _zone(c),
            "litter": kind, "left_by": c.get("id"), "placed_by": c.get("id"), "placed_at_tick": tick}
    if surface:
        item["on_prop"] = surface.get("id")
    items[iid] = item
    _dirty(world, iid)
    _trim(world)
    return item


def _dirty(world, iid):
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, placed_item_ids={iid})
    except Exception:                                    # noqa: BLE001
        pass


def _trim(world):
    items = world.get("placed_items") or {}
    lit = sorted((i for i in items.values() if i.get("litter")), key=lambda i: i.get("placed_at_tick", 0))
    for i in lit[:max(0, len(lit) - MAX_LITTER)]:
        remove(world, i["id"])


def remove(world, iid):
    item = (world.get("placed_items") or {}).pop(iid, None)
    if item is not None:
        _dirty(world, iid)
    return item


def on_consumed(c, world, item_tmpl, rng=random):
    """body.py::on_consume_complete: what's left of it -- put away, or left lying."""
    if world is None or c.get("off_grid") or c.get("is_workplace_npc") or c.get("is_service_worker"):
        return None
    kind = kind_for(item_tmpl)
    if not kind or not builds(c, "leaves_lying", leave_chance(c)):
        return None
    what = item_tmpl.get("dish_name") if kind == "dirty_plate" else None
    item = place(world, c, kind, what)
    if kind == "dirty_plate":                            # the household's own record of that plate (chores.py)
        hh = (world.get("households") or {}).get(c.get("household_id")) or {}
        mine = [d for d in hh.get("dirty_items") or [] if d.get("left_by") == c.get("id") and not d.get("placed_id")]
        if mine:
            mine[-1]["placed_id"] = item["id"]
    return item


def leftovers_for(activity_type):
    t = str(activity_type or "").lower()
    for words, kinds in ACTIVITY_LEFTOVERS:
        if any(w in t for w in words):
            return kinds
    return []


def on_activity_finished(data, world, rng=random):
    """Something done -- it may have left things out: packaging and a pan after cooking, the board game, a toy, school
    papers, a book, a pile of clothes. A child's toys and a person's books are theirs (owner_id) -- what "put away his
    toys" can really mean (systems/agreements.py::things_lying_around)."""
    c = ((world or {}).get("characters") or {}).get((data or {}).get("character_id"))
    if not c or c.get("off_grid") or c.get("is_workplace_npc") or c.get("is_service_worker") or not c.get("building_id"):
        return []
    kinds = leftovers_for((data or {}).get("activity_type"))
    if not kinds:
        return []
    scale = leave_chance(c) / 0.5
    out = []
    for kind, p in kinds:
        if kind == "toy" and float(c.get("age") or 30) >= 13:
            continue
        if builds(c, f"leaves:{kind}", min(0.95, p * scale)):
            item = place(world, c, kind)
            if kind in AWAY_KINDS:
                item["owner_id"] = c.get("id")
            out.append(item)
    return out


def in_zone(world, zone):
    if not zone:
        return []
    return [i for i in (world.get("placed_items") or {}).values() if i.get("litter") and i.get("zone") == zone]


def cleanliness_penalty(world, zone):
    return LITTER_COST * len(in_zone(world, zone))


def clear_zone(world, zone):
    """A room was cleaned: everything lying in it is picked up."""
    for i in in_zone(world, zone):
        remove(world, i["id"])


def clear_plates(world, household):
    """Washing up: the household's left plates go too."""
    for d in (household or {}).get("dirty_items") or []:
        if d.get("placed_id"):
            remove(world, d["placed_id"])
    for i in list((world.get("placed_items") or {}).values()):
        if i.get("litter") in ("dirty_plate", "cup") and i.get("building_id") in ((household or {}).get("building_ids") or []):
            remove(world, i["id"])


# ── seeing it, and doing something about it ───────────────────────────────────────────────────────────────────────

def who_to_blame(world, c, zone):
    """The housemate who left something lying in this zone (and isn't in charge of c), or None: only someone who
    actually left something is blamed for it."""
    chars = world.get("characters") or {}
    try:
        from systems.family_roles import in_charge_of
    except Exception:                                    # noqa: BLE001
        in_charge_of = None
    for i in in_zone(world, zone):
        o = chars.get(i.get("left_by"))
        if not o or o is c or o.get("household_id") != c.get("household_id"):
            continue
        if in_charge_of and in_charge_of(world, o, c):
            continue
        return o
    return None


def _free(c):
    if c.get("off_grid") or c.get("is_moving") or c.get("alive") is False:
        return False
    a = c.get("activity")
    return not a or a.get("filler") or a.get("type") in ("wait", "idle", "watch_tv", "watch_movie", "browse_phone", "phone_check")


def notice(c, world):
    """Litter in the room they're in: noticed. Returns the pieces seen."""
    zone = _zone(c)
    seen = in_zone(world, zone)
    if seen:
        log = c.setdefault("seen_litter", {})
        for i in seen:
            log[i["id"]] = world.get("tick", 0)
        if len(log) > 40:
            for k in sorted(log, key=log.get)[:-40]:
                log.pop(k, None)
    return seen


def react(c, world, rng=random):
    """Seen something lying around: pick it up, or hold it against whoever left it."""
    seen = notice(c, world)
    if not seen or not _free(c) or c.get("_tidying") or (c.get("activity") or {}).get("type") == "sleep":
        return None
    if not builds(c, "minds_the_mess", REACT_CHANCE):
        return None
    from systems.family_roles import is_child
    child = is_child(c)
    own = [i for i in seen if i.get("left_by") == c.get("id")]
    if own and builds(c, "tidies_own", 1.0 - leave_chance(c) * 0.7):
        return tidy(c, world, own[0])
    if child:
        return None
    others = [i for i in seen if i.get("left_by") != c.get("id") and not (c.get("id") in (i.get("complained_by") or []))]
    if not others:
        return None
    item = others[0]
    from systems.chores import _wants_to_nag
    culprit = (world.get("characters") or {}).get(item.get("left_by"))
    blame = who_to_blame(world, c, _zone(c))
    if blame is not None and culprit is blame and _wants_to_nag(c):
        from systems.grievances import add_grievance
        add_grievance(c, culprit["id"], "left_mess", world,
                      details={"zone_key": _zone(c), "item": item.get("name"), "item_id": item["id"]})
        item.setdefault("complained_by", []).append(c["id"])
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"{culprit.get('first_name') or culprit.get('name')} left their {item.get('name')} lying around again.")
        return ("blame", culprit["id"])
    return tidy(c, world, item)


def tidy(c, world, item):
    """Go over and pick it up."""
    c["_tidying"] = {"item": item["id"], "since": world.get("tick", 0)}
    if _close(c, item):
        return _pick_up(c, world, item)
    from systems.navigation import plan_character_route
    c["move_target"] = {"x": item["x"], "y": item["y"], "target_id": item["id"], "target_type": "litter"}
    if plan_character_route(world, c, item["x"], item["y"]):
        from systems.movement import start_moving
        c["animation_state"] = "walk"
        start_moving(c, world)
    return ("tidy", item["id"])


def _close(c, item):
    return abs(c.get("x", 0) - item.get("x", 0)) + abs(c.get("y", 0) - item.get("y", 0)) <= REACH * 1.5


def _pick_up(c, world, item):
    c.pop("_tidying", None)
    remove(world, item["id"])
    where = KINDS.get(item.get("litter"), ("", "bin"))[1]
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "chore", f"Picked up the {item.get('name')} and put it "
                                            + ("away." if where == "away" else f"in the {where}."))
    except Exception:                                    # noqa: BLE001
        pass
    return ("picked_up", item["id"])


def step_tidying(c, world):
    t = c.get("_tidying")
    if not t:
        return
    item = (world.get("placed_items") or {}).get(t["item"])
    if not item:                                         # someone else got it
        c.pop("_tidying", None)
        return
    if _close(c, item):
        _pick_up(c, world, item)
    elif not c.get("is_moving") or world.get("tick", 0) - t["since"] > TIDY_GIVE_UP_S:
        if world.get("tick", 0) - t["since"] > TIDY_GIVE_UP_S:
            c.pop("_tidying", None)


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("off_grid") or c.get("is_workplace_npc") or c.get("is_service_worker") or c.get("alive") is False:
            continue
        try:
            if c.get("_tidying"):
                step_tidying(c, world)
            else:
                react(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[litter] {c.get('id')}: {exc!r}")


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, 7)


from core.event_bus import subscribe as _subscribe   # noqa: E402
_subscribe("activity_finished", on_activity_finished)
