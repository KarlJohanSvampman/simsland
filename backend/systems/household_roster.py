"""
systems/household_roster.py -- everything a household has, where it is and whose it is (the user, 2026-12-15: "the roster
of household items, along with which room they are kept in, optionally what storage container if they're not in a pile
or just individually on the floor or on a surface, also who owns them but also if they are for common usage such as a
vacuum cleaner").

roster(world, household) -> {"rows": [...], "rooms": [...], "counts": {...}}; each row:
    {"item_id", "name", "template_id", "category", "quantity", "value",
     "room": "kitchen" | None, "where": "storage" | "surface" | "floor" | "pile" | "carried" | "held" | "worn" | "closet"
                                    | "pantry",
     "container": "kitchen cabinet" | "coffee table" | "Anthony's backpack" | ..., "owner_id", "owner": "Anthony Carter",
     "common": True for things for everyone's use (a vacuum cleaner), "litter": kind | None}

Sources: the storage furniture in their home(s) (and containers inside it -- a toolbox in the shed), things put down in
the home (on a table, a counter -- on_prop -- or the floor; litter too), each member's pockets, hands and what they're
wearing (and inside a backpack), their closet (kept in the wardrobe in their bedroom), the household's piles
(organize_items), and the pantry (food, by the stack).
"""


def _label(world, room_runtime_id):
    if not room_runtime_id:
        return None
    try:
        from systems.house_search import _room_label
        return _room_label(world, room_runtime_id)
    except Exception:                                     # noqa: BLE001
        return str(room_runtime_id).split(":")[-1].rstrip("_0123456789").replace("_", " ")


def _tname(world, template_id):
    return ((((world.get("definitions") or {}).get("prop_templates") or {}).get(template_id) or {}).get("name")
            or str(template_id or "").replace("_", " "))


def _value(world, item):
    try:
        from systems.unguarded import value
        return value(item, world)
    except Exception:                                     # noqa: BLE001
        return None


def roster(world, household):
    from systems.home_stock import storage_in_home, home_buildings
    from systems.privacy import prop_room
    chars = world.get("characters") or {}
    homes = home_buildings(household)
    members = [chars[m] for m in household.get("members") or [] if m in chars]
    hid = household.get("id")
    rows = []

    def owner_of(item, default=None):
        oid = item.get("owner_id")
        if oid and oid in chars:
            return oid, chars[oid].get("name"), False
        if item.get("shared") or (not oid and item.get("household_id") == hid):
            return None, None, True
        if default:
            return default, (chars.get(default) or {}).get("name"), False
        by = item.get("left_by") or item.get("placed_by")
        if by in chars:
            return by, chars[by].get("name"), False
        return None, None, True                           # in the home, nobody's in particular: the household's

    def add(item, room, where, container, default_owner=None, quantity=None):
        oid, oname, common = owner_of(item, default_owner)
        rows.append({"item_id": item.get("id"), "name": item.get("name") or str(item.get("template_id") or "").replace("_", " "),
                     "template_id": item.get("template_id"), "category": item.get("category"),
                     "quantity": quantity if quantity is not None else item.get("quantity", 1),
                     "value": _value(world, item), "room": room, "where": where, "container": container,
                     "owner_id": oid, "owner": oname, "common": common, "litter": item.get("litter")})

    # storage furniture, and containers inside it
    for prop, room in storage_in_home(world, household):
        rl, pname = _label(world, room), _tname(world, prop.get("template"))
        for it in prop.get("items") or []:
            add(it, rl, "storage", pname)
            for inner in it.get("items") or []:
                if isinstance(inner, dict):
                    add(inner, rl, "storage", f"{it.get('name') or 'container'} ({pname})")
    # put down in the home: on a surface, or on the floor
    props = world.get("props") or []
    by_id = {p.get("id"): p for p in (props.values() if isinstance(props, dict) else props)}
    for it in (world.get("placed_items") or {}).values():
        if not isinstance(it, dict) or it.get("building_id") not in homes or it.get("fixture"):
            continue
        if str(it.get("object_type") or "").startswith("door"):
            continue
        from systems.room_assignment import room_at
        rl = _label(world, it.get("room_id") or room_at(world, it.get("x", 0), it.get("y", 0)))
        surf = by_id.get(it.get("on_prop"))
        if it.get("kept_here"):                           # where it's kept, loose (systems/home_stock.py::keep_loose)
            add(it, rl, "kept", "kept here (no cupboard)")
        else:
            add(it, rl, "surface" if surf else "floor", f"on the {_tname(world, surf.get('template'))}" if surf else "on the floor")
    # on the people: pockets, hands, worn (and what's in a backpack), and their closet
    for m in members:
        here = _label(world, prop_room(world, m)) if m.get("building_id") in homes else "out" if m.get("off_grid") else None
        first = str(m.get("first_name") or m.get("name") or "").split(" ")[0]
        for it in m.get("inventory") or []:
            loc = it.get("location") or "pocket"
            where = "held" if loc == "held" else "worn" if loc == "worn" else "carried"
            add(it, here, where, f"{first}'s {'hands' if where == 'held' else 'pocket' if where == 'carried' else 'outfit'}",
                default_owner=m["id"])
            for inner in it.get("items") or []:
                if isinstance(inner, dict):
                    add(inner, here, "carried", f"{first}'s {it.get('name') or 'bag'}", default_owner=m["id"])
        for it in m.get("held_stack") or []:
            add(it, here, "held", f"{first}'s hands", default_owner=m["id"])
        for it in (m.get("worn") or {}).values() if isinstance(m.get("worn"), dict) else []:
            if isinstance(it, dict):
                add(it, here, "worn", f"worn by {first}", default_owner=m["id"])
        bedroom = _label(world, f"{household.get('home_id')}:{m['bedroom_id']}") if m.get("bedroom_id") else None
        for it in m.get("closet") or []:
            if isinstance(it, dict):
                add(it, bedroom, "closet", f"{first}'s wardrobe" + (" (dirty)" if it.get("dirty") else ""),
                    default_owner=m["id"])
    # the household's piles (organize_items) and the pantry
    stored = household.get("stored_items") or {}
    for pid, pile in (household.get("document_piles") or {}).items():
        for iid in pile.get("item_ids") or []:
            if iid in stored:
                add(stored[iid], _label(world, pile.get("room_id")), "pile", f"pile: {pile.get('tag') or pid}")
    for r in ((household.get("storage") or {}).get("resources") or []):
        if (r.get("quantity") or 0) > 0:
            add({"name": str(r.get("template_id") or r.get("resource_type") or "food").replace("_", " "),
                 "template_id": r.get("template_id"), "category": "food", "shared": True},
                "kitchen", "pantry", "pantry / fridge", quantity=r.get("quantity"))
    rooms = sorted({r["room"] or "?" for r in rows})
    counts = {"items": len(rows), "common": sum(1 for r in rows if r["common"]),
              "by_owner": {}}
    for r in rows:
        if r["owner"]:
            counts["by_owner"][r["owner"]] = counts["by_owner"].get(r["owner"], 0) + 1
    return {"household": household.get("name") or hid, "rows": rows, "rooms": rooms, "counts": counts}
