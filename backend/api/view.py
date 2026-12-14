from fastapi import APIRouter

from db import load_world, reads_world

from core.definitions import (
    load_definitions
)

from brain.perception import (
    visual_range,
    hearing_range
)

router = APIRouter()

# How long (in ticks) a resolved responder stays visible on the map after
# arrival before disappearing -- long enough to register as "the ambulance
# is here", short enough not to leave a permanent parked vehicle behind.
RESPONDER_FADE_TICKS = 30


# =========================================================
# VIEW TEST
# =========================================================

def in_view(
    x,
    y,
    cx,
    cy,
    radius
):

    return (

        abs(x - cx) <= radius
        and
        abs(y - cy) <= radius
    )


# =========================================================
# VIEW API
# =========================================================

@router.get("/view")
def get_view(

    sim_id: str,

    cx: int,

    cy: int,

    zoom: int = 2,

    light_except=False
):
    """light_except: False -- every character whole (the REST view); otherwise every character but that one (the one
    the page has selected; None: nobody) is sent light (core/client_view.py::HEAVY_KEYS) -- the websocket snapshot."""

    # =====================================
    # LOAD WORLD
    # =====================================

    world = load_world(sim_id)

    # =====================================
    # LOAD DEFINITIONS
    # =====================================

    definitions = load_definitions(
        sim_id
    )

    # =====================================
    # VIEW RADIUS
    # =====================================

    # Kept in sync with main.py::_view_radius() -- the ~25-30% buffer over
    # the strict "what's visible" figure gives pan/zoom drift slack before
    # it falls outside the loaded window (see that function's comment).
    # Doubled from {55,32,20,12} -- see main.py::_view_radius()'s comment
    # for why (a real building ~25 tiles from origin never loaded at the
    # old default-zoom radius).
    radius = {

        0: 110,
        1: 64,
        2: 40,
        3: 24

    }.get(zoom, 40)

    # =====================================
    # CHARACTERS
    # =====================================

    # Keyed by character id (not a list) to match the shape of the
    # WebSocket delta payload (_build_delta in main.py) — the frontend
    # merges snapshot and delta characters into the same dict, and if this
    # were a list, Object.entries() would key characters by array index
    # ("0", "1", ...) instead of their real id, creating a second,
    # never-cleaned-up model for the same character once a delta arrived.
    from core.client_view import client_character    # conversation_log as summaries (core/client_view.py)
    characters = {

        cid: client_character(c, light=(light_except is not False and cid != light_except))

        for cid, c in world.get(
            "characters",
            {}
        ).items()

        # Workplace NPCs (systems/workplace_npc.py) are a deliberately bare,
        # narrative-only shape with no position at all. c["x"] on one raised
        # KeyError inside every client's snapshot, so nobody got a map: the
        # WebSocket opened and then sent nothing, ever.
        if not c.get("is_workplace_npc")
        and c.get("x") is not None and c.get("y") is not None
        and in_view(

            c["x"],
            c["y"],

            cx,
            cy,

            radius
        )
    }

    # =====================================
    # PROPS
    # =====================================

    props = [

        {

            **p,

            "rotation": p.get(
                "rotation",
                0
            )
        }

        for p in world.get(
            "props",
            []
        )

        if in_view(

            p["x"],
            p["y"],

            cx,
            cy,

            radius
        )
    ]

    # =====================================
    # PLACED ITEMS (dropped/delivered items)
    # =====================================
    # Dict keyed by id, same reasoning as characters above -- merges
    # cleanly with delta payloads without an array-index collision.

    placed_items = {

        iid: item

        for iid, item in world.get(
            "placed_items",
            {}
        ).items()

        if in_view(

            item.get("x", 0),
            item.get("y", 0),

            cx,
            cy,

            radius
        )
    }

    # =====================================
    # WORLD OBJECTS (service-worker-spawned props, e.g. mail bundles)
    # =====================================

    world_objects = [

        o

        for o in world.get(
            "world_objects",
            []
        )

        if in_view(

            o.get("x", 0),
            o.get("y", 0),

            cx,
            cy,

            radius
        )
    ]

    # =====================================
    # RUNTIME TILES (floorplan interiors)
    # =====================================

    tiles = [

        t

        for t in world.get(
            "runtime_tiles",
            []
        )

        if in_view(

            t["x"],
            t["y"],

            cx,
            cy,

            radius
        )
    ]

    # =====================================
    # OUTDOOR WORLD TILES (grass/road/sidewalk)
    # =====================================
    # These were never sent to the live game client at all — only
    # floorplan-interior tiles were, via runtime_tiles above — so outdoor
    # ground never rendered. Walk just the viewport range through
    # world_tile_lookup (O(radius^2), not the full 300x300 grid) rather
    # than scanning world["world_tiles"] (90k entries) on every request.
    # Skip anything a building's floorplan already covers, so outdoor
    # grass/road doesn't render on top of interior floors.
    building_footprint = {
        (t["x"], t["y"])
        for t in world.get("runtime_tiles", [])
    }

    tile_lookup = world.get("world_tile_lookup") or {}
    if not tile_lookup:
        # A gateway builds the page's snapshot from its replica world in place (main.py::_in_place), and the replica
        # holds no static map data -- that lives in the process-local static cache (core/replication.py::_install).
        # Without this the page got no grass, roads or sidewalks at all (live 2026-12-13).
        import db as _db
        tile_lookup = (_db._static_world_cache.get(sim_id) or {}).get("world_tile_lookup") or {}
    for wx in range(cx - radius, cx + radius + 1):
        for wy in range(cy - radius, cy + radius + 1):
            if (wx, wy) in building_footprint:
                continue
            t = tile_lookup.get(f"{wx},{wy}")
            if t:
                tiles.append(t)

    # =====================================
    # RUNTIME ROOMS
    # =====================================

    rooms = [

        r

        for r in world.get(
            "runtime_rooms",
            []
        )

        if any(

            in_view(

                tile["x"],
                tile["y"],

                cx,
                cy,

                radius
            )

            for tile in r.get(
                "tiles",
                []
            )
        )
    ]

    # =====================================
    # RUNTIME DOORS
    # =====================================

    doors = [

        d

        for d in world.get(
            "runtime_doors",
            []
        )

        if in_view(

            d["x"],
            d["y"],

            cx,
            cy,

            radius
        )
    ]

    # =====================================
    # RUNTIME WINDOWS
    # =====================================

    windows = [

        w

        for w in world.get(
            "runtime_windows",
            []
        )

        if in_view(

            w["x"],
            w["y"],

            cx,
            cy,

            radius
        )
    ]

    # =====================================
    # BUILDINGS
    # =====================================

    buildings = [

        b

        for b in world.get(
            "buildings",
            []
        )

        if in_view(

            b["x"],
            b["y"],

            cx,
            cy,

            radius * 2
        )
    ]

    # =====================================
    # RESPONDERS (police/medical/fire en route or just arrived)
    # =====================================
    # Live bug report: an ambulance could be dispatched and even resolve
    # (send the patient to hospital) with nothing ever appearing on the
    # map -- world["responders"] was never sent to the frontend at all.
    # Shown while approaching, and briefly after arrival (RESPONDER_FADE_
    # TICKS) so the vehicle is visible at the scene before disappearing,
    # matching main.py::_build_delta's identical filter for live updates.
    responders = [
        r for r in world.get("responders", [])
        if (
            r.get("status") == "en_route"
            or (world.get("tick", 0) - r.get("arrival_tick", 0)) <= RESPONDER_FADE_TICKS
        )
        and in_view(
            r.get("location", {}).get("x", 0),
            r.get("location", {}).get("y", 0),
            cx, cy, radius,
        )
    ]

    # =====================================
    # RESPONSE
    # =====================================

    return {

        "center": {

            "x": cx,
            "y": cy
        },

        "zoom": zoom,

        # runtime geometry
        "tiles": tiles,

        "rooms": rooms,

        "doors": doors,

        "windows": windows,

        "buildings": buildings,

        # entities
        "characters": characters,

        # Non-spatial company records (boss_id, career_ladder,
        # contract_templates) -- small, bounded by real company count,
        # not viewport-filtered like everything else above. The Work
        # tab (main.js::renderWorkTab) reads boss_id/career_ladder off
        # this for a hired character's employment_contract.company_id.
        "companies": world.get("companies", {}),

        "props": props,

        "placed_items": placed_items,

        "world_objects": world_objects,

        "responders": responders,

        # semantic defs
        "definitions": definitions,

        # current world tick -- frontend needs this for off-grid/travel
        # "back in Nm" countdowns (see main.js::renderCharacterInspector).
        "tick": world.get("tick", 0)
    }


# =========================================================
# PERCEPTION RANGE (debug overlay UI — vision/hearing rings)
# =========================================================
# visual_range()/hearing_range() (brain/perception.py) are pure functions,
# never persisted onto the character dict -- computed fresh here against
# the real live world, not replicated in JS, to avoid a two-language
# drift bug between the Python formula and a client-side copy.

_NAMES_CACHE = {}
NAMES_CACHE_S = 60


def _prop_label(p):
    return p.get("name") or p.get("label") or str(p.get("template") or p.get("type") or "").replace("_", " ") or None


@router.get("/view/names")
def get_names(sim_id: str = "default"):
    """id -> display name for every character (workplace contacts and people out of view included, which the client
    never receives) and every prop / placed item -- so the inspector shows names, not ids (the user, 2026-12-11)."""
    import time as _time
    hit = _NAMES_CACHE.get(sim_id)
    if hit and _time.time() - hit[0] < NAMES_CACHE_S:
        return hit[1]                                     # many browsers, one world read
    from db import read_world                             # a few fields: no copy of the whole world
    with read_world(sim_id) as world:
        chars = {cid: c.get("name") for cid, c in (world.get("characters") or {}).items() if c.get("name")}
        props = {}
        for p in world.get("props") or []:
            if p.get("id") and _prop_label(p):
                props[p["id"]] = _prop_label(p)
        for iid, i in (world.get("placed_items") or {}).items():
            if _prop_label(i):
                props[iid] = _prop_label(i)
        buildings = {b["id"]: b.get("address") or b.get("name") for b in world.get("buildings") or []
                     if b.get("id") and (b.get("address") or b.get("name"))}
    out = {"characters": chars, "props": props, "buildings": buildings}
    _NAMES_CACHE[sim_id] = (_time.time(), out)
    return out


@router.get("/view/perception-range/{char_id}")
@reads_world
def get_perception_range(
    char_id: str,
    sim_id: str
):
    world = load_world(sim_id)

    c = world.get("characters", {}).get(char_id)

    if not c:
        return {"visual_range": None, "hearing_range": None}

    from brain.perception import detection_range
    from systems.vision import effective_level, natural_level
    return {
        "visual_range": visual_range(c, world),
        "detection_range": detection_range(c, world),
        "vision": natural_level(c),
        "vision_effective": effective_level(c),
        "hearing_range": hearing_range(c)
    }


@router.get("/view/relationship-impact")
@reads_world
def relationship_impact(a: str, b: str, sim_id: str = "default", limit: int = 40):
    """The impact ledger for one pair: derived scores/percentages plus the most recent
    entries (systems/relationship_ledger.py). `intent` entries are what the source
    meant, `perceived` entries what actually registered with the recipient."""
    from systems.relationship_ledger import get_ledger, summarize
    world = load_world(sim_id)
    led = get_ledger(world, a, b, create=False)
    if not led:
        return {"ids": sorted([a, b]), "summary": None, "entries": []}
    names = {cid: (world.get("characters", {}).get(cid) or {}).get("name") for cid in led["ids"]}
    return {
        "ids": led["ids"], "names": names, "summary": summarize(world, a, b),
        "entries": led["entries"][-max(1, min(limit, 400)):][::-1],
    }
