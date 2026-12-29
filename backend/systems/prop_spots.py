"""
systems/prop_spots.py -- people stand at things, not in them (the user, 2026-12-29: "they still stand inside of props ... can we do something
for when there is not [an anchor]?").

A prop can say where it is used from (an anchor with dx / dy); hardly any does, and then the spot was the middle of the prop. Here the spot
is worked out instead: the free floor tile next to it, in front if possible, never through a wall.

    standing_spot(world, prop, anchor, c)   (x, y) to walk to
    sweep(world)                            whoever still stands in something -- got up from a chair, came another way -- steps out of it

Some things are used from inside or on top (a chair, a bed, the shower, a treadmill: IN_IT), and some take no floor (a lamp on the ceiling, a
socket, a mat: _FLAT). With no free tile next to it (a bathroom packed full) they stand where they did before.
"""

from core import scheduler as _scheduler
from systems.transforms import transform_footprint, world_to_local

OWNER = "prop_spots"
SWEEP_EVERY = 3

IN_IT = {"sit", "sit_down_seat", "use_seat", "lie", "lie_down", "sleep", "nap", "bathe", "shower", "take_shower", "take_bath", "use_toilet",
         "use_hot_tub", "do_yoga", "jump_trampoline", "run_treadmill", "cycle", "row", "do_pull_ups", "lift_weights", "play_drums",
         "play_piano", "drive_car_to", "garden"}
_FLAT = {"power_outlet", "wall_socket", "alarm_system", "bath_mat", "curtains", "blinds", "light_switch", "window_a", "towel_rail", "wall_clock",
         "corkboard", "range_hood", "yoga_area", "yoga_mat_area", "music_room", "garden", "pergola", "shower_screen", "bedside_lamp",
         "desk_lamp", "table_lamp", "wall_sconce", "projector", "pull_up_bar", "under_bed_storage", "bus_stop_a", "television",
         "baby_carriage_a", "lawnmower_a"}
_STEPS = [(0, 1), (1, 0), (-1, 0), (0, -1),             # the front (at rotation 0) first, round the corner last
          (1, 1), (-1, 1), (1, -1), (-1, -1)]
_COST = (0, 1, 1, 2, 5, 5, 6, 6)


def _template(world, prop):
    return ((world.get("definitions") or {}).get("prop_templates") or {}).get(prop.get("template")) or {}


def solid(world, prop):
    """It stands on the floor and takes the tile."""
    if prop.get("x") is None or prop.get("y") is None or prop.get("hidden") or prop.get("carried_by") or prop.get("template") in _FLAT:
        return False
    t = _template(world, prop)
    return not (t.get("ceiling_mounted") or t.get("wall_mounted") or t.get("vehicle") or "vehicle" in (t.get("tags") or []))


def tiles_of(world, prop):
    fp = prop.get("footprint") or _template(world, prop).get("footprint") or [{"dx": 0, "dy": 0}]
    return [(int(round(x)), int(round(y))) for x, y in transform_footprint(prop["x"], prop["y"], fp, prop.get("rotation") or 0)]


def solid_tiles(world):
    """{(x, y): prop} for everything that takes floor."""
    out = {}
    for p in world.get("props") or []:
        if isinstance(p, dict) and solid(world, p):
            for t in tiles_of(world, p):
                out.setdefault(t, p)
    return out


def _floorplan(world, building_id):
    b = next((x for x in world.get("buildings") or [] if isinstance(x, dict) and x.get("id") == building_id), None)
    if not b:
        return None, None
    try:
        from systems.templates import resolve_floorplan
        return b, resolve_floorplan(world, b)
    except Exception:                                     # noqa: BLE001
        return b, None


def _open(world, building_id, frm, to, plan):
    """One step from tile to tile: floor on both, no wall between."""
    from systems.building_grid import edge, is_inside
    if frm[0] != to[0] and frm[1] != to[1]:               # round a corner: by way of either tile
        return any(_open(world, building_id, frm, via, plan) and _open(world, building_id, via, to, plan)
                   for via in ((frm[0], to[1]), (to[0], frm[1])))
    b, fp = plan
    if building_id and fp and not is_inside(fp, *world_to_local(b, *frm)):
        building_id = None                                # belongs to the house, stands in the yard (a mailbox)
    if building_id and fp:
        la, lb = tuple(world_to_local(b, *frm)), tuple(world_to_local(b, *to))
        return is_inside(fp, *lb) and edge(fp.get("tiles") or {}, la, lb) is None
    if building_id:
        return True
    from systems.navigation import _blocked_outdoors, spatial_key
    lookup = world.get("world_tile_lookup") or {}
    t = lookup.get(spatial_key(*to))
    if isinstance(t, dict) and not t.get("walkable", True):
        return False
    return not _blocked_outdoors(world, frm, to)


def _turned(step, rotation):
    from systems.transforms import rotate_local_tile
    return rotate_local_tile(step[0], step[1], rotation or 0)


def beside(world, tiles, origin, building_id, rotation=0, c=None, taken=None):
    """The best free tile next to these tiles, or None: beside `origin` first, in front, then the nearest to c."""
    from systems.personal_space import _tile_taken
    taken = solid_tiles(world) if taken is None else taken
    plan = _floorplan(world, building_id)
    best, best_score = None, None
    for frm in tiles:
        for i, step in enumerate(_STEPS):
            dx, dy = _turned(step, rotation)
            to = (frm[0] + dx, frm[1] + dy)
            if to in tiles or to in taken:
                continue
            score = (0 if frm == origin else 3) + _COST[i]
            if c is not None and c.get("x") is not None:
                score += 0.1 * (abs(c["x"] - to[0]) + abs(c["y"] - to[1]))
            if best_score is not None and score >= best_score:
                continue
            if not _open(world, building_id, frm, to, plan) or _tile_taken(world, *to, but=((c or {}).get("id"),)):
                continue
            best, best_score = to, score
    return best


def standing_spot(world, prop, anchor=None, c=None):
    from systems.anchors import get_world_anchor_position
    anchor = anchor or {}
    at = get_world_anchor_position(prop, anchor)
    if world is None or anchor.get("dx") or anchor.get("dy") or anchor.get("interaction") in IN_IT \
            or str(anchor.get("name") or "").startswith("anchor_sit"):
        return at
    taken = solid_tiles(world)
    here = (int(round(at[0])), int(round(at[1])))
    if here not in taken:                                 # a light switch, a mat: there is floor there
        return at
    tiles = tiles_of(world, prop) if solid(world, prop) else [here]
    return beside(world, tiles, here, prop.get("building_id"), prop.get("rotation"), c, taken) or at


def _use(c):
    """What they are doing at a prop, as an anchor would name it."""
    act = c.get("activity") or {}
    if act.get("interaction"):
        return act["interaction"]
    from systems.activities import ACTIVITIES
    return (ACTIVITIES.get(act.get("type")) or {}).get("interaction") or act.get("type")


def _leave_alone(c):
    from systems.personal_space import SETTLED_POSTURES, _here
    if not _here(c) or c.get("travel_hidden") or c.get("is_moving") or c.get("route") or (c.get("posture") or "") in SETTLED_POSTURES:
        return True
    if c.get("held_by") or c.get("carried_by") or c.get("pushing_prop_id") or c.get("seat_prop_id") or c.get("vehicle_id") \
            or c.get("active_intercourse_session_id") or c.get("age_group") == "baby":
        return True
    act = c.get("activity") or {}
    return act.get("type") in ("sleep", "nap") or act.get("phase") == "walking" or (_use(c) in IN_IT and bool(act.get("target_id")))


def sweep(world, entry=None):
    taken = None
    for c in (world.get("characters") or {}).values():
        if _leave_alone(c):
            continue
        taken = solid_tiles(world) if taken is None else taken
        here = (int(round(c["x"])), int(round(c["y"])))
        prop = taken.get(here)
        if prop is None or (prop.get("building_id") or None) != (c.get("building_id") or None):
            continue
        to = beside(world, tiles_of(world, prop), here, prop.get("building_id"), prop.get("rotation"), c, taken)
        if to:
            _step_out(c, world, to)


def _step_out(c, world, to):
    """Walked when they are free; somebody in the middle of something is moved the one tile without breaking it off."""
    from systems.personal_space import free_to_step
    if free_to_step(c, world):
        from systems.movement import start_moving
        from systems.navigation import plan_character_route
        if plan_character_route(world, c, *to):
            c["animation_state"] = "walk"
            start_moving(c, world)
            return
    c["x"], c["y"] = to
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[c["id"]])
    except Exception:                                     # noqa: BLE001
        pass


_scheduler.register_recurring(OWNER, sweep, SWEEP_EVERY, offset=2)
