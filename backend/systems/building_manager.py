from core.definitions import (
    load_definitions
)

from systems.buildings import (
    instantiate_floorplan
)

from systems.templates import (

    get_floorplan_template,

    resolve_floorplan
)

from systems.navigation import (

    cache_floorplan
)

from systems.transforms import (
    local_to_world
)


# =========================================================
# PRIME THE NAVIGATION CACHE
# =========================================================

def prime_nav_cache(world, force=False):
    """Make every building of `world` resolvable by systems/navigation.py (NAV_CACHE is process-local and keyed
    by building id). build_world_geometry() above does it when a world is generated; a world that is merely
    loaded must do it too, however it was loaded -- otherwise room lookups (household event room labels, ...)
    return None until something happens to touch the building. force=True re-caches buildings already there."""
    from systems.navigation import NAV_CACHE
    for building in world.get("buildings", []):
        if building["id"] in NAV_CACHE and not force:
            continue
        floorplan = get_floorplan_template(world, building)
        if floorplan:
            cache_floorplan(building["id"], floorplan)
    _tile_buildings(world)


def _tile_buildings(world):
    """A world saved before runtime tiles carried their building_id (systems/buildings.py): fill it in from the rooms
    (room ids are "<building>:<room>"), and failing that from the nearest building origin."""
    tiles = world.get("runtime_tiles") or []
    if not tiles or all(t.get("building_id") for t in tiles):
        return
    by_xy = {}
    for r in world.get("runtime_rooms") or []:
        bid = r.get("building_id") or str(r.get("id") or "").split(":")[0]
        for t in r.get("tiles") or []:
            by_xy[(t.get("x"), t.get("y"))] = bid
    origins = [(b["id"], b.get("x", 0), b.get("y", 0)) for b in world.get("buildings") or []]
    for t in tiles:
        if t.get("building_id"):
            continue
        bid = by_xy.get((t.get("x"), t.get("y")))
        if not bid and origins:
            bid = min(origins, key=lambda o: abs(o[1] - t["x"]) + abs(o[2] - t["y"]))[0]
        t["building_id"] = bid


# =========================================================
# SPAWN BUILDING PROPS FROM FLOORPLAN
# =========================================================
# floorplan_templates[...]["prop_spawns"] (authored via the World Editor's
# floorplan tool -- frontend/src/floorplan.js) is real, per-floorplan
# furniture-placement data (id/template/x/y/rotation, local to the
# floorplan) that nothing in the runtime pipeline ever consumed --
# confirmed via a full-backend grep turning up zero readers before this.
# instantiate_floorplan() above only ever projected tiles/rooms/doors/
# windows, never props. This is the missing consumer: real world["props"]
# entries, in the same shape api/props.py::_create_prop_dict() already
# produces for a manually-placed prop, projected through the same
# local_to_world() every other floorplan element already uses.

def spawn_building_props(world, building, floorplan):
    """Idempotent per building -- stamps building["_props_spawned"] once
    real props exist for it, so calling this again on every
    build_world_geometry() pass (every world load) never duplicates
    furniture. A building created before this fix (or one whose
    floorplan has no prop_spawns at all) is a safe no-op."""
    if building.get("_props_spawned"):
        return

    prop_spawns = floorplan.get("prop_spawns")
    if not prop_spawns:
        return

    import copy
    import uuid

    prop_templates = world.get("definitions", {}).get("prop_templates", {})
    props = world.setdefault("props", [])

    for spawn in prop_spawns:
        template_id = spawn.get("template")
        template = prop_templates.get(template_id)
        if not template:
            continue
        wx, wy = local_to_world(building, spawn.get("x", 0), spawn.get("y", 0))
        props.append({
            "id":           f"prop_{uuid.uuid4().hex[:8]}",
            "template":     template_id,
            "x":            wx,
            "y":            wy,
            "rotation":     spawn.get("rotation", 0),
            "building_id":  building["id"],
            "household_id": building.get("owner_household_id"),
            "anchors":      copy.deepcopy(template.get("anchors", [])),
            "footprint":    template.get("footprint"),
            "category":     template.get("category"),
            "storage":      copy.deepcopy(template.get("storage")),
            "catalog":      template.get("catalog"),
            "extra_tags":   [],
        })

    building["_props_spawned"] = True


# =========================================================
# BUILD WORLD GEOMETRY
# =========================================================

def build_world_geometry(

    sim_id,

    world
):

    # =====================================
    # DEFINITIONS
    # =====================================

    definitions = load_definitions(
        sim_id
    )

    # inject into world
    world["definitions"] = definitions

    # =====================================
    # RUNTIME COLLECTIONS
    # =====================================

    world_tiles = []

    world_rooms = []

    world_doors = []

    world_windows = []

    world_buildings = []

    # =====================================
    # BUILDINGS
    # =====================================

    for building in world.get(
        "buildings",
        []
    ):

        # =====================================
        # RESOLVE BUILDING TEMPLATE
        # =====================================

        floorplan = get_floorplan_template(

            world,

            building
        )

        if not floorplan:

            print(
                "Missing floorplan template:",
                building.get("template")
            )

            continue

        # Real furniture from the floorplan's authored prop_spawns --
        # see spawn_building_props()'s own docstring for why this wasn't
        # happening at all before. Idempotent, so this is safe to call
        # unconditionally on every geometry rebuild.
        spawn_building_props(world, building, floorplan)

        # =====================================
        # RESOLVED BUILDING
        # =====================================

        resolved_building = resolve_floorplan(

            world,

            building
        )

        # =====================================
        # INSTANTIATE FLOORPLAN
        # =====================================

        runtime = instantiate_floorplan(

            resolved_building,

            floorplan
        )

        # navigation.py's NAV_CACHE is keyed by whatever id gets passed to
        # cache_floorplan() -- core/definitions.py and api/editor.py both
        # only ever cache it under the floorplan TEMPLATE id (e.g.
        # "small_house"), but systems/room_assignment.py::assign_prop_room()
        # looks it up via get_room_at_position() using the BUILDING
        # INSTANCE id (e.g. "house_1"). Those never matched, so every
        # prop/character in every real building got room_id=None
        # regardless of whether the floorplan actually had rooms defined.
        # Caching it again here, once per real building instance, fixes
        # room resolution without touching the template-id cache the
        # editor/definitions-preview paths still rely on.
        cache_floorplan(
            building["id"],
            floorplan
        )

        # =====================================
        # BUILDING METADATA
        # =====================================

        runtime["building"] = {

            "id": building["id"],

            "template": building.get(
                "template"
            ),

            "x": building["x"],

            "y": building["y"],

            "rotation": building.get(
                "rotation",
                0
            ),

            "zone": building.get(
                "zone"
            ),

            "address": building.get(
                "address"
            ),

            "owner_household_id":
                building.get(
                    "owner_household_id"
                )
        }

        world_buildings.append(
            runtime["building"]
        )

        # =====================================
        # RUNTIME GEOMETRY
        # =====================================

        world_tiles.extend(
            runtime.get(
                "tiles",
                []
            )
        )

        world_rooms.extend(
            runtime.get(
                "rooms",
                []
            )
        )

        world_doors.extend(
            runtime.get(
                "doors",
                []
            )
        )

        world_windows.extend(
            runtime.get(
                "windows",
                []
            )
        )

    # =====================================
    # STORE RUNTIME DATA
    # =====================================

    world["runtime_tiles"] = (
        world_tiles
    )

    world["runtime_rooms"] = (
        world_rooms
    )

    world["runtime_doors"] = (
        world_doors
    )

    world["runtime_windows"] = (
        world_windows
    )

    world["runtime_buildings"] = (
        world_buildings
    )
    # Every home has a TV: the living room, and the bedroom in about half of them (systems/home_tv.py) -- once per
    # building, after its own furniture is in.
    try:
        from systems.home_tv import ensure_home_tvs
        ensure_home_tvs(world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[home_tv] {exc!r}")
