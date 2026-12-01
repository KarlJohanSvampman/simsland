"""
systems/home_tv.py -- every home has a TV (the user, 2026-12-01: "can we give each house a TV for either living room or
bedroom or both?").

The houses had a TV stand and nothing on it: TV watching found the stand, and porn on the TV (systems/privacy.py's home-
alone plan) had nothing to watch. Now, once per building, at world load (systems/building_manager.py):

  * a wall-mounted "television" in every living room of a home -- above the TV stand if there is one, else on the wall
    across from the sofa;
  * and in about half the homes (the same ones every time) one in the main bedroom too, on the wall across from the bed.

Wall-mounted: it takes no floor space (systems/prop_placement.py) and is drawn on the wall at mount height (the
template's "mount_height", frontend main.js). building["_tvs_added"] marks it done, so a TV moved or removed in the
editor stays that way.
"""

import uuid
import zlib

TEMPLATE = "television"
LIVING_KINDS = ("living_room", "lounge", "family_room")
BEDROOM_KINDS = ("bedroom", "master_bedroom")
STEP = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}


def _kind(room):
    return room.get("type") or str(room.get("id") or "").rsplit("_", 1)[0]


def _home_buildings(world):
    homes = {h.get("home_id") for h in (world.get("households") or {}).values() if h.get("home_id")}
    for b in world.get("buildings") or []:
        if b.get("owner_household_id"):
            homes.add(b["id"])
    return homes


def _wall_edges(room, floorplan):
    """(tile, side) for every edge of the room that's a wall (not a door, a window, or open to another room)."""
    from systems.building_grid import edge
    tiles = {(int(t["x"]), int(t["y"])) for t in room.get("tiles") or []}
    grid = floorplan.get("tiles") or {}
    out = []
    for (x, y) in sorted(tiles):
        for side, (dx, dy) in STEP.items():
            n = (x + dx, y + dy)
            if n in tiles:
                continue
            if (edge(grid, (x, y), n) if grid else "wall") == "wall":
                out.append(((x, y), side))
    return out


def _local(prop, building):
    from systems.transforms import world_to_local
    return tuple(world_to_local(building, int(prop["x"]), int(prop["y"])))


def _world_side(building, tile, side):
    """A local wall side, turned with the building."""
    from systems.transforms import local_to_world
    dx, dy = STEP[side]
    ax, ay = local_to_world(building, tile[0], tile[1])
    bx, by = local_to_world(building, tile[0] + dx, tile[1] + dy)
    turned = (int(round(bx - ax)), int(round(by - ay)))
    return next((s for s, v in STEP.items() if v == turned), side)


def _has_tv(world, building_id, room_key):
    from systems.privacy import prop_room
    from systems.props import get_prop_tags
    return any(p.get("building_id") == building_id and "tv" in set(get_prop_tags(world, p))
               and prop_room(world, p) == room_key for p in world.get("props") or [])


def _pick_spot(world, building, floorplan, room, look_from):
    """The wall edge for the TV: above the stand (an edge on one of its tiles) if there is one, else the wall edge
    farthest from what they'd watch it from (the sofa / the bed) -- across the room from it."""
    edges = _wall_edges(room, floorplan)
    if not edges:
        return None
    tiles = {(int(t["x"]), int(t["y"])) for t in room.get("tiles") or []}
    stand_tiles = set()
    for p in world.get("props") or []:
        if p.get("building_id") == building["id"] and p.get("template") == "tv_stand":
            lt = _local(p, building)
            if lt in tiles:
                stand_tiles.add(lt)
                for f in p.get("footprint") or []:
                    stand_tiles.add((lt[0] + int(f.get("dx", 0)), lt[1] + int(f.get("dy", 0))))
    on_stand = [e for e in edges if e[0] in stand_tiles]
    if on_stand:
        xs = sorted(stand_tiles)
        mid = xs[len(xs) // 2]
        return min(on_stand, key=lambda e: abs(e[0][0] - mid[0]) + abs(e[0][1] - mid[1]))
    if look_from:
        return max(edges, key=lambda e: (abs(e[0][0] - look_from[0]) + abs(e[0][1] - look_from[1]), e))
    return edges[len(edges) // 2]


def _looked_from(world, building, room, words):
    tiles = {(int(t["x"]), int(t["y"])) for t in room.get("tiles") or []}
    for p in world.get("props") or []:
        if p.get("building_id") != building["id"]:
            continue
        if any(w in (p.get("template") or "") for w in words):
            lt = _local(p, building)
            if lt in tiles:
                return lt
    return None


def _add(world, building, floorplan, room, spot):
    from systems.transforms import local_to_world
    tmpl = ((world.get("definitions") or {}).get("prop_templates") or {}).get(TEMPLATE) or {}
    (lx, ly), side = spot
    wx, wy = local_to_world(building, lx, ly)
    prop = {
        "id": f"prop_{uuid.uuid4().hex[:8]}", "template": TEMPLATE, "x": wx, "y": wy, "rotation": 0,
        "wall_side": _world_side(building, (lx, ly), side),
        "building_id": building["id"], "household_id": building.get("owner_household_id"),
        "room_id": f"{building['id']}:{room['id']}",
        "anchors": [dict(a) for a in tmpl.get("anchors") or []], "footprint": tmpl.get("footprint"),
        "category": tmpl.get("category"), "storage": None, "catalog": tmpl.get("catalog"), "extra_tags": [],
    }
    world.setdefault("props", []).append(prop)
    return prop


def wants_bedroom_tv(building_id):
    return zlib.crc32(str(building_id).encode()) % 2 == 0


def ensure_home_tvs(world):
    """Add the TVs to every home that hasn't had them added yet. Returns the props added."""
    prop_templates = (world.get("definitions") or {}).get("prop_templates") or {}
    if TEMPLATE not in prop_templates:
        return []
    from systems.templates import get_floorplan_template
    added = []
    homes = _home_buildings(world)
    for b in world.get("buildings") or []:
        if b.get("_tvs_added") or b.get("id") not in homes:
            continue
        floorplan = get_floorplan_template(world, b) or {}
        rooms = floorplan.get("rooms") or []
        if not rooms:
            continue
        living = [r for r in rooms if _kind(r) in LIVING_KINDS]
        bedrooms = sorted((r for r in rooms if _kind(r) in BEDROOM_KINDS),
                          key=lambda r: ("master_bedroom" not in (r.get("tags") or []), -len(r.get("tiles") or [])))
        targets = [(r, ("sofa", "armchair")) for r in living[:1]]
        if bedrooms and (wants_bedroom_tv(b["id"]) or not living):
            targets.append((bedrooms[0], ("bed",)))
        for room, words in targets:
            if _has_tv(world, b["id"], f"{b['id']}:{room['id']}"):
                continue
            spot = _pick_spot(world, b, floorplan, room, _looked_from(world, b, room, words))
            if spot:
                added.append(_add(world, b, floorplan, room, spot))
        b["_tvs_added"] = True
    if added:
        print(f"[home_tv] added {len(added)} TV(s): " + ", ".join(f"{p['room_id']}" for p in added))
    return added
