"""
systems/home_stock.py -- a home has its things, kept where they belong (the user, 2026-12-15: "a roster of items per
household and where they are kept while in storage and whom it belongs to ... common usage such as a vacuum cleaner").

The storage furniture was all there (systems/containers.py: 58 kinds with slots and what they take) but live, 52 of the
54 pieces in the three houses were empty: no mop, no vacuum cleaner, no toothbrush, none of the things a hobby needs.

stock(world, household) -- once per household (household["_home_stocked"]):
  COMMON (item["shared"] = True, household_id set): cleaning things, kitchenware, towels and toiletries, first aid,
    tools, a couple of books and games, an umbrella -- in the room and furniture they belong in (cleaning in a cabinet or
    the shed, kitchenware in the kitchen, toiletries in the bathroom cabinet, ...)
  PERSONAL (owner_id): each person's toothbrush and comb (bathroom), the things their hobbies need (hobby_templates
    required_items -- in their bedroom, or the shed for sports / outdoor gear), and a child's toys (their bedroom)
put_away(world, household, item, rooms) -- into the best free storage: the preferred rooms first, furniture that takes
  that kind of thing over furniture that takes anything; None when nothing has room.
"""

import random

STOCK_VERSION = 1

COMMON = [
    # template,            how many, room kinds (in order)
    ("vacuum_cleaner",      1, ("hallway", "corridor", "utility", "laundry", "garage", "storage", "living_room")),
    ("mop",                 1, ("utility", "laundry", "bathroom", "kitchen", "garage", "storage")),
    ("bucket",              1, ("utility", "laundry", "bathroom", "kitchen", "garage", "storage")),
    ("broom",               1, ("kitchen", "utility", "hallway", "storage")),
    ("dustpan",             1, ("kitchen", "utility", "hallway", "storage")),
    ("cleaning_spray",      1, ("kitchen", "bathroom", "utility")),
    ("sponge",              2, ("kitchen",)),
    ("dish_soap",           1, ("kitchen",)),
    ("laundry_detergent",   1, ("laundry", "utility", "bathroom", "kitchen")),
    ("trash_bag",           1, ("kitchen",)),
    ("toilet_brush",        1, ("bathroom", "restroom")),
    ("plunger",             1, ("bathroom", "restroom")),
    ("pot",                 2, ("kitchen",)),
    ("pan",                 1, ("kitchen",)),
    ("cutting_board",       1, ("kitchen",)),
    ("knife",               1, ("kitchen",)),
    ("spatula",             1, ("kitchen",)),
    ("wooden_spoon",        1, ("kitchen",)),
    ("colander",            1, ("kitchen",)),
    ("kettle",              1, ("kitchen",)),
    ("oven_mitt",           1, ("kitchen",)),
    ("can_opener",          1, ("kitchen",)),
    ("toilet_paper_roll",   3, ("bathroom", "restroom")),
    ("hand_towel",          1, ("bathroom", "restroom")),
    ("soap_bar",            1, ("bathroom", "restroom")),
    ("shampoo",             1, ("bathroom", "restroom")),
    ("conditioner",         1, ("bathroom", "restroom")),
    ("body_wash",           1, ("bathroom", "restroom")),
    ("toothpaste",          1, ("bathroom", "restroom")),
    ("first_aid_kit",       1, ("bathroom", "restroom", "kitchen")),
    ("pain_medication",     1, ("bathroom", "restroom", "kitchen")),
    ("thermometer",         1, ("bathroom", "restroom")),
    ("bandages",            1, ("bathroom", "restroom")),
    ("blanket",             1, ("living_room", "bedroom")),
    ("toolbox",             1, ("garage", "storage", "utility", "hallway", "kitchen")),
    ("hammer",              1, ("garage", "storage", "utility", "kitchen")),
    ("screwdriver_set",     1, ("garage", "storage", "utility", "kitchen")),
    ("measuring_tape",      1, ("garage", "storage", "utility", "kitchen")),
    ("flashlight",          1, ("kitchen", "hallway", "utility")),
    ("umbrella",            1, ("hallway", "corridor", "entrance", "living_room")),
    ("book",                3, ("living_room", "bedroom")),
    ("board_game",          2, ("living_room",)),
    ("duster",              1, ("utility", "hallway", "kitchen", "storage")),
    ("paper_towels",        1, ("kitchen",)),
    ("pen",                 2, ("living_room", "kitchen", "office", "study")),
    ("pencil",              2, ("living_room", "kitchen", "office", "study")),
    ("notebook",            1, ("living_room", "kitchen", "office", "study")),
    ("printer_paper",       1, ("office", "study", "living_room")),
    ("playing_cards",       1, ("living_room",)),
    ("watering_can",        1, ("garden", "garage", "utility", "kitchen")),
]
PER_PERSON_COMMON = [("bath_towel", ("bathroom", "restroom"))]          # one each, still common use
PERSONAL = [("toothbrush", ("bathroom", "restroom")), ("hair_comb", ("bathroom", "restroom", "bedroom"))]
def _grooming(m, rng):
    """A razor for those who'd shave, a makeup kit for those who'd wear it (item_fetch.NEEDS: shave, apply_makeup --
    without them both always failed as "missing")."""
    try:
        age = float(m.get("age") or 30)
    except (TypeError, ValueError):
        age = 30.0
    sex = str(m.get("sex") or m.get("gender") or "").lower()
    female = sex.startswith("f") or sex == "woman"
    out = []
    if age >= 15 and rng.random() < (0.5 if female else 0.95):
        out.append(("razor", ("bathroom", "restroom")))
    if age >= 13 and rng.random() < (0.7 if female else 0.08):
        out.append(("makeup_kit", ("bathroom", "restroom", "bedroom")))
    return out


TOYS = ("toy_car", "doll", "building_blocks", "stuffed_animal", "toy_ball")
SHED_CATEGORIES = {"sports_equipment", "outdoor_gear", "tools"}
# storage that isn't where things are kept (the roster still shows what's in them)
NOT_FOR_KEEPING = {"laundry_basket", "laundry_hamper", "trash_can", "washing_machine", "dryer", "dishwasher", "fridge_a",
                   "wine_fridge", "mailbox", "planter_box", "garden", "weights", "gaming_setup", "music_room",
                   "baby_carriage_a", "outdoor_table"}


def _room_kind(room_runtime_id):
    return str(room_runtime_id or "").split(":")[-1].rstrip("_0123456789").lower()


def home_buildings(household):
    return {b for b in [household.get("home_id"), *(household.get("building_ids") or [])] if b}


def storage_in_home(world, household):
    """[(prop, room_runtime_id)] -- every storage piece in the household's home(s), made container-shaped."""
    from systems.containers import ensure_prop_storage
    from systems.privacy import prop_room
    homes = home_buildings(household)
    props = world.get("props") or []
    out = []
    for p in (props.values() if isinstance(props, dict) else props):
        if p.get("building_id") in homes and ensure_prop_storage(p, world) is not None:
            out.append((p, prop_room(world, p) or p.get("room_id")))
    return out


def stamp_prop_rooms(world):
    """Write each home prop's room on it (the core, once): the gateway replica can't work it out (no navigation data),
    so the Household tab showed the house's own cupboards in no room (live 2026-12-16)."""
    from systems.privacy import prop_room
    homes = set()
    for hh in (world.get("households") or {}).values():
        homes |= home_buildings(hh)
    changed = []
    for p in world.get("props") or []:
        if p.get("building_id") in homes and not p.get("room_id"):
            r = prop_room(world, p)
            if r:
                p["room_id"] = r
                changed.append(p["id"])
    if changed:
        try:
            from sim_loop import _mark_dirty
            _mark_dirty(world, prop_ids=changed)
        except Exception:                                 # noqa: BLE001
            pass
    return len(changed)


ONLY_TEMPLATES = {"towel_rail": {"bath_towel", "hand_towel", "towel", "beach_towel"}}   # a toothbrush isn't hung there
ONLY = {"toy_box": {"toys", "games", "books_media"}}      # general storage meant for one kind of thing


def _accepts(prop, category):
    if prop.get("template") in ONLY and category not in ONLY[prop["template"]]:
        return 0
    acc = prop.get("accepted_categories")
    if not acc or "*" in acc:
        return 1                                          # takes anything
    return 2 if category in acc else 0


def put_away(world, household, item, rooms=(), storage=None):
    """Into the best storage with room for it. Returns the prop, or None."""
    from systems.containers import can_fit, add_to_container
    cat = item.get("category") or (((world.get("definitions") or {}).get("item_templates") or {})
                                   .get(item.get("template_id")) or {}).get("category")
    storage = storage if storage is not None else storage_in_home(world, household)
    # where it belongs first: if the house has one of its rooms, only storage there will do (else it's kept loose in
    # that room -- a toilet brush stands in the restroom, not in a kitchen cupboard)
    kinds_here = {_room_kind(r) for _, r in storage if r}
    try:
        from systems.room_targets import _building_and_rooms
        _b, _rms = _building_and_rooms(world, household.get("home_id"))
        kinds_here |= {str(r.get("type") or r.get("id") or "").lower() for r in _rms or []}
    except Exception:                                     # noqa: BLE001
        pass
    strict = any(r and (":" in r or any(r in k for k in kinds_here)) for r in rooms)
    best, best_key = None, None
    for prop, room in storage:
        if prop.get("template") in NOT_FOR_KEEPING:
            continue
        if prop.get("template") in ONLY_TEMPLATES and item.get("template_id") not in ONLY_TEMPLATES[prop["template"]]:
            continue
        acc = _accepts(prop, cat)
        if not acc or not can_fit(prop, item):
            continue
        kind = _room_kind(room)
        rank = next((i for i, r in enumerate(rooms) if r == room or (r and r in kind)), len(rooms) + 1)
        if strict and rank > len(rooms):
            continue
        key = (rank, -acc, len(prop.get("items") or []))
        if best_key is None or key < best_key:
            best, best_key = prop, key
    if best is None:
        return None
    add_to_container(best, item)
    return best


def keep_loose(world, household, item, rooms):
    """No furniture has room (or it's too big -- a vacuum cleaner): it's kept standing in the room it belongs in, as
    things are. item["kept_here"] -- not mess, nobody left it out (systems/agreements.py, unguarded.py skip it)."""
    from systems.room_targets import _building_and_rooms, _world_point
    building, rms = _building_and_rooms(world, household.get("home_id"))
    if not building or not rms:
        return False
    def kind(r):
        return str(r.get("type") or r.get("id") or "").lower()
    room = next((r for want in rooms for r in rms if want and (want.split(":")[-1] == r.get("id") or want in kind(r))),
                None) or rms[0]
    x, y = _world_point(building, room)
    item.update(location="placed", x=x, y=y, building_id=household.get("home_id"),
                room_id=f"{household.get('home_id')}:{room.get('id')}", kept_here=True)
    world.setdefault("placed_items", {})[item["id"]] = item
    return True


def _make(world, template_id, **fields):
    from systems.personal_items import make_item
    try:
        item = make_item(template_id, world=world)
    except Exception:                                     # noqa: BLE001
        return None
    item.update(fields)
    item["location"] = "stored"
    item["home_stock"] = True                 # so a stocked home can be recognised by its things (_stock_present)
    return item


def _stock_present(world, household):
    """Is any of what stock() put in the home still there? (The flag alone lied: live 2026-12-16, a process that never
    saves its props stocked its copy, saved the household's flag, and the simulation kept its own empty props.)"""
    homes = set(household.get("building_ids") or []) | ({household["home_id"]} if household.get("home_id") else set())
    n = 0
    for p in world.get("props") or []:
        if p.get("building_id") not in homes:
            continue
        if p.get("added_by") == "home_stock":
            return True
        n += sum(1 for i in p.get("items") or [] if i.get("home_stock") or i.get("added_by") == "home_stock")
    n += sum(1 for i in (world.get("placed_items") or {}).values()
             if (i.get("home_stock") or i.get("kept_here")) and i.get("building_id") in homes)
    # a stray stocked thing isn't a stocked home (live 2026-12-16: one leftover made every home "stocked" and empty)
    return n >= PRESENT_AT
PRESENT_AT = 10


def _has(c, template_id):
    return any(i.get("template_id") == template_id for i in (c.get("inventory") or []))


FURNITURE = [
    # (template, room kinds, when) -- the starter house has kitchen storage, a bookshelf and a towel rail, and nowhere
    # for toiletries, cleaning things or tools
    ("bathroom_cabinet", ("bathroom", "restroom"), "none_of_kind"),
    ("cabinet", ("laundry", "utility", "storage", "corridor", "hallway"), "none_of_kind"),
    ("bookshelf", ("living_room", "lounge"), "none_of_kind"),
    ("storage_box", ("living_room", "corridor", "hallway", "laundry"), "little_storage"),
]
LITTLE_STORAGE_SLOTS = 40          # general-purpose slots below which a home gets a cabinet


def _free_wall_tile(world, building, floorplan, room, footprint=None):
    """A tile against a wall, clear of furniture and not beside a doorway -- for a new piece of furniture."""
    from systems.home_tv import _wall_edges, _local, STEP
    from systems.building_grid import edge
    grid = floorplan.get("tiles") or {}
    tiles = {(int(t["x"]), int(t["y"])) for t in room.get("tiles") or []}
    taken = set()
    props = world.get("props") or []
    for p in (props.values() if isinstance(props, dict) else props):
        if p.get("building_id") != building["id"] or p.get("wall_side"):
            continue
        lt = _local(p, building)
        taken.add(lt)
        for f in p.get("footprint") or []:
            taken.add((lt[0] + int(f.get("dx", 0)), lt[1] + int(f.get("dy", 0))))
    def by_door(t):
        for dx, dy in STEP.values():
            n = (t[0] + dx, t[1] + dy)
            if n not in tiles and grid and edge(grid, t, n) == "door":
                return True
        return False
    for t, _side in _wall_edges(room, floorplan):
        cells = [(t[0] + int(f.get("dx", 0)), t[1] + int(f.get("dy", 0))) for f in (footprint or [{"dx": 0, "dy": 0}])]
        if all(x in tiles and x not in taken and not by_door(x) for x in cells):
            return t
    return None


def add_furniture(world, household, template, room_kinds):
    """A storage piece put in the home: the first matching room with a free wall tile. Returns the prop or None."""
    import uuid
    from systems.templates import get_floorplan_template
    from systems.transforms import local_to_world
    tmpl = ((world.get("definitions") or {}).get("prop_templates") or {}).get(template)
    building = next((b for b in world.get("buildings") or [] if b.get("id") == household.get("home_id")), None)
    if not tmpl or not building:
        return None
    floorplan = get_floorplan_template(world, building) or {}
    rooms = floorplan.get("rooms") or []
    def kind(r):
        return (r.get("type") or str(r.get("id") or "").rsplit("_", 1)[0]).lower()
    for want in room_kinds:
        for room in rooms:
            if not (want == f"{building['id']}:{room.get('id')}" or want == room.get("id") or want in kind(room)):
                continue
            t = _free_wall_tile(world, building, floorplan, room, tmpl.get("footprint"))
            if not t:
                continue
            wx, wy = local_to_world(building, t[0], t[1])
            prop = {"id": f"prop_{uuid.uuid4().hex[:8]}", "template": template, "x": wx, "y": wy, "rotation": 0,
                    "building_id": building["id"], "household_id": household.get("id"),
                    "room_id": f"{building['id']}:{room['id']}", "anchors": [dict(a) for a in tmpl.get("anchors") or []],
                    "footprint": tmpl.get("footprint"), "category": tmpl.get("category"),
                    "storage": __import__("copy").deepcopy(tmpl.get("storage")),
                    "catalog": tmpl.get("catalog"), "extra_tags": [], "added_by": "home_stock"}
            world.setdefault("props", []).append(prop)
            return prop
    return None


def _furnish(world, household, members):
    """The storage a home needs for its things: a toy box in a child's room, a bookshelf in the living room, a cabinet
    when there's little room for general things."""
    added = []
    storage = storage_in_home(world, household)
    have = {(p.get("template"), _room_kind(r)) for p, r in storage}
    for m in members:
        if float(m.get("age") or 30) < 13 and m.get("bedroom_id"):
            bedroom = f"{household.get('home_id')}:{m['bedroom_id']}"
            if not any(p.get("template") == "toy_box" and r == bedroom for p, r in storage):
                p = add_furniture(world, household, "toy_box", (bedroom,))
                if p:
                    added.append(p)
    for tid, rooms, when in FURNITURE:
        if when == "none_of_kind" and any(t == tid for t, _ in have):
            continue
        if when == "little_storage":
            free = sum(int(p.get("capacity") or 0) for p, _ in storage if not p.get("accepted_categories")
                       or "*" in (p.get("accepted_categories") or []))
            if free >= LITTLE_STORAGE_SLOTS:
                continue
        p = add_furniture(world, household, tid, rooms)
        if p:
            added.append(p)
    if added:
        print(f"[home_stock] {household.get('name')}: added " + ", ".join(f"{p['template']} ({p['room_id']})" for p in added))
    return added


def _keys_and_clothes(world, household, members):
    """Everyone 12 and up carries a house key; whoever owns a car, its key. Everyone's closet is filled."""
    from systems.personal_items import add_item
    cars = []
    try:
        from systems.vehicles import household_vehicles
        cars = household_vehicles(world, household.get("id")) or []
    except Exception:                                     # noqa: BLE001
        pass
    adults = [m for m in members if float(m.get("age") or 0) >= 18]
    for m in members:
        if float(m.get("age") or 0) >= 12 and not _has(m, "house_key"):
            k = _make(world, "house_key", owner_id=m["id"], household_id=household.get("id"),
                      opens=household.get("home_id"))
            if k:
                k["location"] = "pocket"
                add_item(m, k)
        try:
            from systems.wardrobe import ensure_closet
            ensure_closet(world, m)
        except Exception:                                 # noqa: BLE001
            pass
    for car in cars:
        owner = next((m for m in members if m.get("id") == car.get("owner_id")), None) or (adults[0] if adults else None)
        if owner and not any(i.get("template_id") == "car_key" and i.get("opens") == car.get("id")
                             for m in members for i in m.get("inventory") or []):
            k = _make(world, "car_key", owner_id=owner["id"], household_id=household.get("id"), opens=car.get("id"))
            if k:
                k["location"] = "pocket"
                add_item(owner, k)


def stock(world, household, rng=None):
    """Fill the home with its things, once. Returns how many items were put away."""
    if household.get("_home_stocked", 0) >= STOCK_VERSION:
        if _stock_present(world, household):
            return 0
        print(f"[home_stock] {household.get('name')}: marked stocked but nothing of it is in the home -- stocking again")
    rng = rng or random.Random(f"home_stock:{household.get('id')}")
    chars = world.get("characters") or {}
    members = [chars[m] for m in household.get("members") or [] if m in chars]
    _keys_and_clothes(world, household, members)
    _furnish(world, household, members)
    storage = storage_in_home(world, household)
    if not storage:
        return 0
    hid = household.get("id")
    n = 0
    no_room, loose = [], []

    def put(item, rooms):
        nonlocal n
        if not item:
            return
        if put_away(world, household, item, rooms, storage):
            n += 1
        elif keep_loose(world, household, item, rooms):
            n += 1
            loose.append(item.get("template_id"))
        else:
            no_room.append(item.get("template_id"))

    for m in members:
        bedroom = f"{household.get('home_id')}:{m['bedroom_id']}" if m.get("bedroom_id") and household.get("home_id") else None
        mine = tuple(r for r in (bedroom,) if r)
        for tid, rooms in PER_PERSON_COMMON:
            put(_make(world, tid, shared=True, household_id=hid), rooms)
        for tid, rooms in PERSONAL + _grooming(m, rng):
            if not _has(m, tid):
                put(_make(world, tid, owner_id=m["id"], household_id=hid), rooms + mine)
        hobbies = (world.get("definitions") or {}).get("hobby_templates") or {}
        for h in m.get("hobbies") or []:
            hid_ = h if isinstance(h, str) else (h or {}).get("id")
            for tid in (hobbies.get(hid_) or {}).get("required_items") or []:
                if _has(m, tid):
                    continue
                item = _make(world, tid, owner_id=m["id"], household_id=hid)
                if not item:
                    continue
                shed = item.get("category") in SHED_CATEGORIES
                put(item, (("garage", "garden", "storage") + mine) if shed else (mine + ("living_room",)))
        if float(m.get("age") or 30) < 13:
            for tid in rng.sample(TOYS, 3):
                put(_make(world, tid, owner_id=m["id"], household_id=hid), mine + ("living_room",))
    for tid, count, rooms in COMMON:
        for _ in range(count):
            put(_make(world, tid, shared=True, household_id=hid), rooms)
    # tell the replica (the inspector, the Household tab): the home's props, what's kept loose, who got keys
    try:
        from sim_loop import _mark_dirty
        homes = set(household.get("building_ids") or []) | {household.get("home_id")}
        _mark_dirty(world, char_ids=[m["id"] for m in members],
                    prop_ids=[p["id"] for p in world.get("props") or [] if p.get("building_id") in homes],
                    placed_item_ids=[k for k, i in (world.get("placed_items") or {}).items()
                                     if i.get("home_stock") and i.get("building_id") in homes])
    except Exception:                                     # noqa: BLE001
        pass
    household["_home_stocked"] = STOCK_VERSION
    household["_home_stock_no_room"] = no_room
    if n or no_room:
        print(f"[home_stock] {household.get('name') or hid}: {n} things put away at home"
              + (f"; kept loose (no room in the furniture): {', '.join(loose)}" if loose else "")
              + (f"; nowhere for: {', '.join(no_room)}" if no_room else ""))
    return n


def stock_all(world):
    for hh in (world.get("households") or {}).values():
        try:
            if stock(world, hh):
                _touched(hh)
        except Exception as exc:                          # noqa: BLE001
            print(f"[home_stock] {hh.get('id')}: {exc!r}")


def _touched(household):
    """Changes made while loading aren't noted as touched: say so, or the next flush may not write them."""
    try:
        from core import world_view as WV
        WV.touch("households", household.get("id"))
        for m in household.get("members") or []:
            WV.touch("characters", m)
    except Exception:                                     # noqa: BLE001
        pass
