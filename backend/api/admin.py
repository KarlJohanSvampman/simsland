"""
api/admin.py

Server-side admin controls -- currently just time-scale (see main.py's
loop(), sim_loop.py::advance_calendar(), systems/movement.py) and read-only
inspection of live per-character cognition-scheduler state. Deliberately
its own small router (not folded into api/debug.py, which is explicitly
"never touch the live simulation") so it's easy to extend with more admin
controls later without growing an unrelated file.

GET  /admin/state              -> current time_scale + simulated calendar
POST /admin/time_scale          -> set time_scale (clamped 1-50)
POST /admin/movement_speed      -> set movement_speed_multiplier (clamped
                                    1-200) -- independent of time_scale,
                                    for visually speeding up how fast
                                    characters walk on screen without
                                    speeding up every other simulated
                                    system the way time_scale does (see
                                    systems/movement.py's own use of it)
GET  /admin/cognition           -> world-level cognition-scheduler histogram
GET  /admin/cognition/{char_id} -> one character's live cognition state
POST /admin/reset_characters    -> wipe all characters/households (keeps
                                    the hand-placed map/buildings/roads)
POST /admin/remove_character    -> remove one character (live experiment /
                                    population trimming) without touching
                                    anyone else -- unlike reset_characters
                                    this leaves world-level history logs
                                    alone, since _character_name() (api/
                                    events.py) already falls back to
                                    "someone" for a missing id and only a
                                    MINORITY of characters are gone here,
                                    not all of them
POST /admin/fix_malnutrition    -> one-off correction for characters caught
                                    by the pre-fix item_templates nutrition
                                    miscalibration bug (see systems/
                                    nutrition.py's fix commit) -- resets
                                    weight_kg to a healthy BMI and clears
                                    the malnutrition disease/traits
POST /admin/purge_garbage_intentions -> one-off cleanup for the pre-fix
                                    store_intention() bug (see brain/
                                    llm_brain.py's _match_intention_type
                                    fix commit) -- removes any
                                    active_intentions entry whose "type"
                                    is really a whole sentence, not a
                                    real intention type
POST /admin/clear_stale_anchor_occupancy -> one-off cleanup for prop
                                    anchors left permanently
                                    "occupied_by" a character that no
                                    longer exists (see reset_characters'
                                    matching fix) -- e.g. a sink nobody
                                    can ever drink from again
POST /admin/reset_character_state   -> reset body needs/schedule/conflicts/
                                    stuck activity for the given (or every
                                    real) character, without deleting
                                    them or touching relationships/memories
POST /admin/set_body_need           -> force one character's body need
                                    (hunger/hydration/bladder/energy/...)
                                    to a value, for live-testing reactive
                                    behavior without waiting for it to
                                    occur naturally
POST /admin/preview_mentality       -> given a list of held_beliefs ids,
                                    compile principles/mentality/opinions
                                    against a throwaway synthetic
                                    character -- a pure preview, nothing
                                    is read from or written back to any
                                    real character or the real
                                    principle_concepts registry (see
                                    systems/mentality.py, llm/
                                    mentality_compiler.py)
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from db import load_world, save_world, world_lock, reads_world

from core.commands import command, core_only

router = APIRouter(prefix="/admin", tags=["admin"])


def _pc(a, key="character_id"):
    return (a.get("payload") or {}).get(key)


def _listed_or_world(extra=()):
    """The listed characters (payload["character_ids"]), or -- with none listed -- the whole world."""
    def name(a):
        ids = (a.get("payload") or {}).get("character_ids")
        return [("characters", i) for i in ids] + list(extra) if ids else "world"
    return name

DEFAULT_SIM_ID = "default"


@router.get("/state")
def get_state(sim_id: str = DEFAULT_SIM_ID):
    from db import read_world                             # polled twice a cycle: no copy of the whole world
    with read_world(sim_id) as world:
        return {
            "time_scale": world.get("time_scale", 1),
            "calendar":   dict(world.get("calendar", {})),
        }


@router.get("/projects")
@reads_world
def get_projects(sim_id: str = DEFAULT_SIM_ID, all: bool = False, char_id: str = None):
    """Projects (systems/projects.py), newest first; concluded ones only with all=1; char_id= theirs (and their
    household's, which they can see)."""
    world = load_world(sim_id)
    ps = [p for p in (world.get("projects") or {}).values() if all or p.get("state") != "concluded"]
    if char_id:
        c = (world.get("characters") or {}).get(char_id) or {}
        hid = c.get("household_id")
        kin = {k for k, v in (world.get("characters") or {}).items() if hid and v.get("household_id") == hid}
        ps = [p for p in ps if char_id in (p.get("members") or {}) or (kin & set(p.get("members") or {}))]
    ps.sort(key=lambda p: -(p.get("created_tick") or 0))
    names = {k: v.get("name") for k, v in (world.get("characters") or {}).items()}
    return {"projects": [dict({k: v for k, v in p.items() if not k.startswith("_")},
                              member_names={m: names.get(m) for m in p.get("members") or {}}) for p in ps]}


@router.get("/romances")
@reads_world
def get_romances(sim_id: str = DEFAULT_SIM_ID, char_id: str = None):
    """Romances (systems/romances.py), live ones first; char_id= only theirs."""
    world = load_world(sim_id)
    rs = [r for r in (world.get("romances") or {}).values() if not char_id or char_id in r.get("partners", [])]
    live = ("exploratory", "dating", "committed", "engaged", "married", "separated")
    rs.sort(key=lambda r: (r.get("stage") not in live, -(r.get("created_tick") or 0)))
    return {"romances": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rs]}


@router.get("/police_reports")
def get_police_reports(limit: int = 20, sim_id: str = DEFAULT_SIM_ID):
    """The newest police reports first, each with the statements taken (systems/police_report.py)."""
    world = load_world(sim_id)
    return list(reversed((world.get("police_reports") or [])[-max(1, limit):]))


@router.get("/fights")
def get_fights(limit: int = 30, sim_id: str = DEFAULT_SIM_ID):
    """The newest fights first: who, what about, how it ended (systems/fights.py)."""
    world = load_world(sim_id)
    names = {cid: c.get("name") for cid, c in (world.get("characters") or {}).items()}
    out = []
    for f in reversed((world.get("fight_log") or [])[-max(1, limit):]):
        out.append(dict(f, party_names=[names.get(p, p) for p in f.get("parties", [])], aggressor_name=names.get(f.get("aggressor"))))
    return out


@router.post("/time_scale")
@command("admin.set_time_scale", entities=lambda a: [("key", "time_scale")])
def set_time_scale(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    value = max(1, min(50, int(payload.get("value", 1))))
    with world_lock():
        world = load_world(sim_id)
        world["time_scale"] = value
        save_world(sim_id, world)
    return {"time_scale": value}


@router.post("/set_clock")
@core_only           # served by the core itself (http://<host>:8002/admin/set_clock): it moves the core's own clock
def set_clock(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Move the simulation clock to a time of day (today, in the sim's own calendar): {"hour": 9, "minute": 0}.
    The difference from real time is kept as world["clock_offset_s"], so a restart at 1x (main.py resyncs the clock to
    real time) lands on real time plus that offset -- a sim set to daytime at 4 a.m. stays in daytime. {"reset": true}
    clears the offset: the clock finds its own way back to real time (core/real_clock.py), without ever stepping backwards."""
    import time as _time
    from datetime import datetime
    with world_lock():
        world = load_world(sim_id)
        if payload.get("reset"):
            world["clock_offset_s"] = 0.0
            save_world(sim_id, world)
            return {"ok": True, "sim_time": world.get("sim_time"), "clock_offset_s": 0.0}
        else:
            hour = max(0, min(23, int(payload.get("hour", 9))))
            minute = max(0, min(59, int(payload.get("minute", 0))))
            now = datetime.fromtimestamp(world.get("sim_time") or _time.time())
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
            world["clock_offset_s"] = target - _time.time()
        world["sim_time"] = target - 1.0          # the next tick advances it onto the target and rebuilds the calendar
        save_world(sim_id, world)
    return {"ok": True, "sim_time": target, "clock_offset_s": world["clock_offset_s"],
            "now": datetime.fromtimestamp(target).isoformat(timespec="minutes")}


@router.post("/clear_ai_blackout")
@core_only           # served by the core itself (http://<host>:8002/admin/clear_ai_blackout)
def clear_ai_blackout(payload: dict = None, sim_id: str = DEFAULT_SIM_ID):
    """End every "AI blackout" episode (systems/ai_blackout.py) -- for after the model service was down or out of
    credits, which the characters lived as a snowballing loss of their minds. Their mental-health crisis incidents
    are closed too. payload: optional {"character_ids": [...]}."""
    from systems import ai_blackout
    ids = (payload or {}).get("character_ids")
    cleared = []
    with world_lock():
        world = load_world(sim_id)
        incidents = {i.get("id"): i for i in (world.get("incidents") or []) if isinstance(i, dict)}
        for cid, c in (world.get("characters") or {}).items():
            if ids and cid not in ids:
                continue
            had = ai_blackout.in_episode(c) or c.get("_ai_blackout")
            if not had:
                continue
            inc = incidents.get((c.get("psychosis_state") or {}).get("incident_id"))
            if inc:
                inc["status"] = "resolved"
                inc["resolved"] = True
            if ai_blackout.in_episode(c):
                ai_blackout.end(c, world)
            c.pop("psychosis_state", None)
            c.pop("_ai_blackout", None)
            cleared.append(c.get("name") or cid)
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=list((world.get("characters") or {}).keys()))
        save_world(sim_id, world)
    return {"ok": True, "cleared": cleared}


@router.post("/restore_cold_keys")
@core_only
def restore_cold_keys(payload: dict, sim_id: str = DEFAULT_SIM_ID, dry_run: bool = True):
    """Put back characters' cold keys (core/entity_versions.py COLD_KEYS: memories, logs, relationships...) from a
    backup copy, where they are missing or were wiped and started over -- live 2026-11-23: a half-finished change to
    the hot/cold store (core/entity_store.py) was reloaded mid-edit and lost them for most characters. Never replaces
    a key that still holds its own data. payload: {"characters": {char_id: {key: value from the backup}}}.
    dry_run=true (the default) only reports what it would do."""
    import json as _json
    from core.entity_versions import COLD_KEYS

    def _k(x):
        return _json.dumps(x, sort_keys=True, default=str)

    report = {}
    with world_lock():
        world = load_world(sim_id)
        chars = world.get("characters") or {}
        for cid, backup in ((payload or {}).get("characters") or {}).items():
            c = chars.get(cid)
            if not isinstance(c, dict) or not isinstance(backup, dict):
                continue
            done = {}
            for k, old in backup.items():
                if k not in COLD_KEYS or old in (None, [], {}, ""):
                    continue
                cur = c.get(k)
                if cur is None or cur == [] or cur == {} or cur == "":
                    done[k] = "restored"
                    if not dry_run:
                        c[k] = old
                elif isinstance(cur, list) and isinstance(old, list) and len(cur) <= 2 and len(old) >= 5:
                    seen = {_k(x) for x in old}
                    merged = old + [x for x in cur if _k(x) not in seen]
                    merged = merged[-max(len(old), len(cur)):]
                    done[k] = f"merged ({len(cur)} new + backup {len(old)})"
                    if not dry_run:
                        c[k] = merged
                elif isinstance(cur, dict) and isinstance(old, dict) and len(cur) < len(old):
                    missing = [kk for kk in old if kk not in cur]
                    if missing:
                        done[k] = f"added {len(missing)} missing entries"
                        if not dry_run:
                            for kk in missing:
                                cur[kk] = old[kk]
            if done:
                report[c.get("name") or cid] = done
        if not dry_run and report:
            from sim_loop import _mark_dirty
            _mark_dirty(world, char_ids=[cid for cid, c in chars.items() if (c.get("name") or cid) in report])
            save_world(sim_id, world)
    return {"ok": True, "dry_run": dry_run, "restored": report}


@router.post("/movement_speed")
@command("admin.set_movement_speed", entities=lambda a: [("key", "movement_speed_multiplier")])
def set_movement_speed(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Per the user's explicit ask: a knob for how fast characters walk on
    screen that's independent of time_scale (see systems/movement.py's
    update_character_movement, the one consumer)."""
    value = max(1, min(200, int(payload.get("value", 1))))
    with world_lock():
        world = load_world(sim_id)
        world["movement_speed_multiplier"] = value
        save_world(sim_id, world)
    return {"movement_speed_multiplier": value}


# World-level state that exists only in relation to characters. After a full wipe it has
# nobody to belong to, so it's emptied (same container type, so hard-subscripting code
# like world["families"] keeps working) -- the same reasoning reset_characters already
# applies to events/incidents/calls.
_CHARACTER_KEYED_CONTAINERS = {
    "conversations": dict, "proposals": dict, "social_contracts": dict,
    "influence_graph": dict, "families": dict,
    "social_posts": list, "offmap": list, "shared_events": list,
    "court_cases": list, "director_log": list, "leaders": list,
    "relationship_ledgers": dict, "expressions": list,
}


# ... and what the running world still held of them on 2026-12-28 (40 places, 14 MB of old conversations): emptied, whatever
# kind of container each is. Lazily rebuilt by the systems they belong to.
_ALL_ABOUT_CHARACTERS = (
    "_bathroom_done", "_bathroom_used", "_bg_work", "_conv_health", "_conv_loops", "_conv_tag_queue", "_intent_check", "_known_char_ids",
    "_perchar_members", "_personal_space", "_return_mode_cache", "_spies", "_talk_recent", "_talk_stats", "active_sex_locations",
    "activity_clashes", "arguments", "conditional_demands", "confrontations", "conversation_archive", "conversation_reach_log",
    "cpl_dedupe", "cpl_requests", "darknet_listings", "deliveries", "emails", "fight_log", "formal_suggestions", "game_sessions", "grapples",
    "household_processes", "intercourse_sessions", "leisure_events", "leisure_groups", "marketplace_listings", "message_queue",
    "messages", "micro_request_queue", "notes", "pending_contract_proposals", "pending_effects", "pending_payouts",
    "pending_scripts", "pi_assignments", "police_reports", "projects", "romances", "room_passes", "scripted_conversations",
    "social_issues", "speech_queue", "surveillance_feeds", "talk_scripts", "threads", "trade_appointments", "trades", "used_condoms",
    "walkouts",
)


def _empty(world, key):
    """Emptied one by one, so the live world notes each as gone (core/world_view.py: its collections can't be made anew by type,
    and one that is simply replaced leaves the saved copies of its entities behind)."""
    box = world[key]
    if isinstance(box, dict):
        for k in list(dict.keys(box)):
            del box[k]
    else:
        del box[:]


def _backup_before_wipe(sim_id, world):
    """The whole world as it was, next to its definitions: simulations/<sim>/backups/. The name, or an error that stops the wipe."""
    import gzip
    import json
    import time as _time
    from core.definitions import BASE
    folder = BASE / sim_id / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"world_before_reset_{_time.strftime('%Y%m%d_%H%M%S')}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump({k: v for k, v in world.items() if k not in ("definitions", "_dirty")}, f, default=str)
    return path.name


def _scrub_leftovers_after_wipe(world, removed_ids=()):
    """Called by reset_characters once every character and household is gone.

    The original reset only dealt with characters, households, building owners, a
    few history logs and ANCHOR occupancy. Everything else that still pointed at
    the dead was left behind. Confirmed from a live world: every home still
    marked vacant=False (several pointing at households from earlier resets that
    no longer exist), so new residents couldn't be housed; props still
    occupied_by deleted characters at the PROP level (the old code only cleared
    anchors); carried props still hidden; bank accounts, faction rosters,
    company payrolls, local-team rosters, ~1,000 social posts, conversations,
    contracts and the family graph all referencing people who no longer exist.

    Structural data (props, buildings, homes, banks, factions, teams, companies)
    keeps its shape and only loses the references; history that only means
    something with its characters is emptied.
    """
    for key, kind in _CHARACTER_KEYED_CONTAINERS.items():
        if key in world:
            _empty(world, key) if isinstance(world[key], kind) else world.__setitem__(key, kind())
    for key in _ALL_ABOUT_CHARACTERS:
        if isinstance(world.get(key), (dict, list)):
            _empty(world, key)
    for key in [k for k in world if k.startswith("_") and k.endswith("_sessions")]:
        world[key] = {}      # per-character LLM session caches
    # character-owned timers ("body:<id>", ...); the recurring jobs have no ":" in their owner
    world["timers"] = [t for t in world.get("timers", []) if ":" not in t.get("owner", "") and t.get("key", "recurring") == "recurring"]

    for prop in world.get("props", []):
        for holder in [prop] + list(prop.get("anchors") or []):
            for field in ("occupied_by", "reserved_by"):
                if holder.get(field):
                    holder[field] = None
            if "queue" in holder:
                holder["queue"] = []
        if prop.get("carried_by"):
            prop.pop("carried_by", None)
            prop["visible"] = True           # picking a prop up hides it; nobody is left to put it down
        if prop.get("household_id"):
            prop["household_id"] = None

    for building in world.get("runtime_buildings", []):
        building["owner_household_id"] = None

    for home in (world.get("homes") or {}).values():
        if home.get("household_id") not in (world.get("households") or {}):
            home["household_id"] = None
            home["vacant"] = True

    for bank in (world.get("banks") or {}).values():
        bank["accounts"] = {}                # every account holder is gone

    for faction in (world.get("factions") or {}).values():
        if "members" in faction:
            faction["members"] = []

    for company in (world.get("companies") or {}).values():
        company["employee_ids"] = []
        company["boss_id"] = None

    placed = world.get("placed_items")
    if isinstance(placed, dict) and removed_ids:                          # litter and the like: by whom doesn't matter any more
        for item in placed.values():
            for k in [k for k, v in item.items() if isinstance(v, str) and v in removed_ids]:
                item[k] = None

    def _clear_rosters(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "roster" and isinstance(v, list):
                    node[k] = []
                else:
                    _clear_rosters(v)
    _clear_rosters(world.get("local_teams"))


@router.post("/reset_characters")
@command("admin.reset_characters", entities="world")
def reset_characters(sim_id: str = DEFAULT_SIM_ID):
    """Wipes all characters and households -- the map/buildings/roads/props
    are hand-placed via the World Editor and aren't code-regenerable, so
    this deliberately leaves them untouched, only unassigning each
    building's owner_household_id since the households that owned them no
    longer exist.

    Also drops any placed_items/world_objects owned by a character this
    wipes -- a live symptom of NOT doing this: phones a character dropped
    (systems/phone.py::maybe_set_phone_down) kept sitting on the ground
    forever after that character was gone, since nothing else ever
    resolves an orphaned owner_id. Furniture-like placed_items with no
    owner_id (newspapers set down mid-read, dishware, ...) are untouched --
    only entries actually tied to a character being deleted here.

    Also clears events/incidents/calls/responders/conflicts/social_projects
    -- every character is being removed here, so every entry in these
    world-level history logs is now unresolvable (a live symptom: the
    event timeline fell back to showing raw character ids once the
    characters they named were gone)."""
    with world_lock():
        world = load_world(sim_id)
        backup = _backup_before_wipe(sim_id, world)        # first: if it can't be written, nothing is wiped
        removed_ids = set(world["characters"].keys()) | set(world["households"].keys())
        _empty(world, "characters")
        _empty(world, "households")
        for building in world.get("buildings", []):
            building["owner_household_id"] = None

        placed_items = world.get("placed_items", {})
        if isinstance(placed_items, dict):
            for item_id in [k for k, v in placed_items.items() if v.get("owner_id") in removed_ids]:
                del placed_items[item_id]
        world_objects = world.get("world_objects", {})
        if isinstance(world_objects, dict):
            for obj_id in [k for k, v in world_objects.items() if v.get("owner_id") in removed_ids]:
                del world_objects[obj_id]

        # Live bug report: every character being wiped left several
        # world-level history logs full of entries that can now only ever
        # reference deleted characters -- confirmed live via the event
        # timeline, which fell back to showing raw ids ("char_9bf93fea &
        # char_93362e96") once api/events.py::_character_name() could no
        # longer look either one up. Since a reset removes EVERY character
        # (not a subset), every entry in these logs is orphaned, not just
        # some of them -- clearing them outright is simpler and more
        # correct than filtering, and matches this route's existing
        # placed_items/world_objects cleanup above in spirit.
        world["rumors"]      = {}          # rumors, introductions and the relationship ledgers all name the people being removed
        world["introductions"] = {}
        world["relationship_ledgers"] = {}
        world["events"]      = []
        world["incidents"]   = []
        world["calls"]       = []
        world["responders"]  = []
        world["conflicts"]   = {}
        world["social_projects"]      = {}
        world["project_participants"] = {}
        world["project_objectives"]   = {}
        world["project_tasks"]        = {}
        world["project_proposals"]    = {}

        # Confirmed live bug: every prop anchor (systems/occupancy.py)
        # reserved by a character this wipe removes stayed permanently
        # "occupied_by" that now-nonexistent id forever after -- nobody
        # new could ever use that anchor again (find_nearest_anchor()
        # finds it, but begin_interaction()'s occupancy check always
        # fails since the occupant never matches and never releases).
        # A household's only sink getting stuck this way silently broke
        # every future resident's ability to ever mechanically drink.
        for prop in world.get("props", []):
            for anchor in prop.get("anchors", []) or []:
                if anchor.get("occupied_by"):
                    anchor["occupied_by"] = None

        _scrub_leftovers_after_wipe(world, removed_ids)

        save_world(sim_id, world)

    # Live bug report: a connected client's local character cache is only
    # ever updated incrementally (main.py::_build_delta merges changed
    # characters in, it never expresses "this id was removed" -- there's
    # no such message in the delta protocol) -- so wiping every character
    # here left every already-open browser tab still holding the deleted
    # population in memory, rendering them as stale "ghost" models for a
    # few seconds any time something (e.g. clicking a character in the
    # list, which recenters the camera) happened to trigger a real full
    # resnapshot before the ghosts got cleared. Forcing needs_full here
    # means the very next broadcast tick sends every connected client a
    # complete, correct snapshot instead of waiting on an unrelated
    # viewport move to eventually do it.
    try:
        from main import _clients
        for client in _clients:
            client["needs_full"] = True
    except Exception:
        pass

    return {"ok": True, "backup": backup}


@router.post("/restore_backup")
@command("admin.restore_backup", entities="world")
def restore_backup(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Undo a reset: put back a world saved by reset_characters. payload: {"name": "world_before_reset_....json.gz"}"""
    import gzip
    import json
    from core.definitions import BASE
    name = str((payload or {}).get("name") or "")
    path = BASE / sim_id / "backups" / name
    if "/" in name or "\\" in name or not name.startswith("world_before_reset_") or not path.exists():
        return {"ok": False, "error": "no such backup"}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        old = json.load(f)
    with world_lock():
        world = load_world(sim_id)
        for k in [k for k in world if k not in old and k != "definitions"]:
            del world[k]
        world.update(old)
        save_world(sim_id, world)
    try:
        from main import _clients
        for client in _clients:
            client["needs_full"] = True
    except Exception:
        pass
    return {"ok": True}


@router.post("/settle_characters")
@command("admin.settle_characters", entities="world")
def settle_characters(payload: dict = None, sim_id: str = DEFAULT_SIM_ID):
    """Run the spawn-time settling (systems/spawn_setup.py: placement, a fresh schedule, the body clock for the time of day,
    bedtime) on characters already in the world. payload: {"character_ids": [...]} (default: everyone who is not a workplace
    NPC). Returns what was done for each."""
    ids = (payload or {}).get("character_ids")
    with world_lock():
        world = load_world(sim_id)
        from systems.spawn_setup import settle_new_character
        out = {}
        for cid, c in world.get("characters", {}).items():
            if (ids and cid not in ids) or c.get("is_workplace_npc"):
                continue
            out[cid] = settle_new_character(world, c)
        save_world(sim_id, world)
    return {"ok": True, "settled": out}


@router.post("/plan_week")
@command("admin.plan_week", entities="world")
def plan_week_now(payload: dict = None, sim_id: str = DEFAULT_SIM_ID):
    """The week's planning now, as the week boundary would do it (systems/leisure.py::replan_week_now): everyone gets at
    least `leisure_at_least` leisure activity (default 1; 0 = don't add any), a fresh week schedule, and this week's
    lessons, practices, matches and gigs planned -- with rides and spectators. No bills, pensions or reset counts.
    payload: {"leisure_at_least": 1, "character_ids": [...]} (default: everyone who is not a workplace NPC)."""
    payload = payload or {}
    with world_lock():
        world = load_world(sim_id)
        from systems.leisure import replan_week_now
        out = replan_week_now(world, at_least=int(payload.get("leisure_at_least", 1)), ids=payload.get("character_ids"))
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=list(out.keys()))
        save_world(sim_id, world)
    return {"ok": True, "characters": out}


@router.get("/vision")
def get_vision_settings(sim_id: str = DEFAULT_SIM_ID):
    """The vision settings in force (metres at which a face can still be told, per level; the detection multiplier; the length of a
    tile in metres) and the character counts per level -- systems/vision.py."""
    from systems.vision import settings, effective_level, natural_level, Vision
    world = load_world(sim_id)
    counts = {lvl: 0 for lvl in Vision.ALL}
    for c in world.get("characters", {}).values():
        if not c.get("is_workplace_npc"):
            counts[natural_level(c)] += 1
    return {"settings": settings(world), "levels": list(Vision.ALL), "characters_by_level": counts}


@router.post("/vision")
@command("admin.set_vision_settings", entities=lambda a: [("key", "settings")])
def set_vision_settings(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """payload: any of normal_m, exceptional_m, impaired_m, detect_factor, tile_meters."""
    from systems.vision import set_settings
    with world_lock():
        world = load_world(sim_id)
        try:
            now = set_settings(world, payload or {})
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        save_world(sim_id, world)
    return {"ok": True, "settings": now}


@router.post("/set_vision")
@command("admin.set_vision", entities=lambda a: [("characters", _pc(a))])
def set_vision(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Set one character's natural vision level (accidents, disease, tests): {"character_id", "vision": normal|exceptional|impaired|blind,
    "glasses": bool (optional)}."""
    from systems.vision import Vision
    cid, level = payload.get("character_id"), payload.get("vision")
    if level not in Vision.ALL:
        return JSONResponse({"error": f"vision must be one of {list(Vision.ALL)}"}, status_code=400)
    with world_lock():
        world = load_world(sim_id)
        c = world.get("characters", {}).get(cid)
        if not c:
            return JSONResponse({"error": f"no character {cid}"}, status_code=404)
        c["vision"] = level
        if "glasses" in payload:
            c["glasses"] = {"owned": bool(payload["glasses"])}
        save_world(sim_id, world)
    return {"ok": True, "character_id": cid, "vision": level}


@router.post("/clear_legal")
@command("admin.clear_legal", entities=_listed_or_world())
def clear_legal(payload: dict = None, sim_id: str = DEFAULT_SIM_ID):
    """Wipe legal records and the incident log (cleaning up after something that should never have happened, e.g. the
    off-grid assaults the old impulse system produced). payload: {"character_ids": [...]} (default: everyone)."""
    ids = (payload or {}).get("character_ids")
    with world_lock():
        world = load_world(sim_id)
        cleared = []
        chars = world.get("characters", {})
        for cid, c in ([(i, chars[i]) for i in ids if i in chars] if ids else chars.items()):
            legal = c.get("legal")
            if legal and (legal.get("record") or legal.get("status") not in (None, "free")):
                c["legal"] = {"status": "free", "record": [], "jail_until": None}
                cleared.append(cid)
        if not ids:
            world["incidents"] = []
        save_world(sim_id, world)
    return {"ok": True, "cleared": cleared}


@router.post("/recall_characters")
@command("admin.recall_characters", entities=_listed_or_world([("key", "offmap")]))
def recall_characters(payload: dict = None, sim_id: str = DEFAULT_SIM_ID):
    """Bring characters who are away (off-grid) home now: their return is due this tick and the normal return handling runs
    (story, fatigue, the trip home). payload: {"character_ids": [...], "reason": "temporary_separation"} -- both optional
    (default: everyone away; with a reason, only those away for it)."""
    payload = payload or {}
    ids, reason = payload.get("character_ids"), payload.get("reason")
    with world_lock():
        world = load_world(sim_id)
        recalled = []
        chars = world.get("characters", {})
        for cid, c in ([(i, chars[i]) for i in ids if i in chars] if ids else chars.items()):
            if not c.get("off_grid") or (reason and c.get("off_grid_reason") != reason):
                continue
            c["return_tick"] = world.get("tick", 0)
            for o in world.get("offmap", []):
                if o.get("character_id") == cid:
                    o["return_tick"] = c["return_tick"]
            recalled.append(cid)
        save_world(sim_id, world)
    return {"ok": True, "recalled": recalled}


@router.post("/add_building")
@command("admin.add_building", entities="world")                  # geometry and furniture
def add_building(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Place another building of an existing floorplan template (the World Editor's save rejects a whole world over
    furniture clearance in buildings that are already there, so this is the way to add a house without it).

    payload: {"template": floorplan template id (default "starter_house"), "x", "y", "address"?, "id"?, "rotation"?}
    The footprint (the template's width x height) must lie inside the world and not overlap another building. The geometry
    and the furniture of the template are built straight away."""
    template = payload.get("template", "starter_house")
    x, y = payload.get("x"), payload.get("y")
    if x is None or y is None:
        return JSONResponse({"error": "x and y required"}, status_code=400)
    with world_lock():
        world = load_world(sim_id)
        floorplan = (world.get("definitions", {}).get("floorplan_templates") or {}).get(template)
        if not floorplan:
            return JSONResponse({"error": f"no floorplan template '{template}'"}, status_code=404)
        width, height = floorplan.get("width", 20), floorplan.get("height", 20)
        if x < 0 or y < 0 or x + width > world.get("world_width", 100) or y + height > world.get("world_height", 100):
            return JSONResponse({"error": "the building would not fit inside the world"}, status_code=400)
        for other in world.get("buildings", []):
            ow, oh = ((world["definitions"]["floorplan_templates"].get(other.get("template")) or {}).get(k, 20) for k in ("width", "height"))
            if x < other["x"] + ow and other["x"] < x + width and y < other["y"] + oh and other["y"] < y + height:
                return JSONResponse({"error": f"overlaps {other['id']}"}, status_code=409)
        existing = {b["id"] for b in world.get("buildings", [])}
        n = 1
        while f"{template}_{n}" in existing:
            n += 1
        building = {"x": x, "y": y, "id": payload.get("id") or f"{template}_{n}", "address": payload.get("address"),
                    "rotation": payload.get("rotation", 0), "template": template, "owner_household_id": None}
        if building["id"] in existing:
            return JSONResponse({"error": f"building '{building['id']}' already exists"}, status_code=409)
        world["buildings"].append(building)
        from systems.building_manager import build_world_geometry
        build_world_geometry(sim_id, world)
        save_world(sim_id, world)
        props = sum(1 for pr in world.get("props", []) if pr.get("building_id") == building["id"])
    return {"ok": True, "building": building, "props": props}


@router.post("/remove_character")
@command("admin.remove_character", entities="world")
def remove_character(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Remove a single character -- everyone else keeps going. Applies the
    same orphan cleanup as reset_characters (placed_items/world_objects
    owner_id, anchor occupied_by) scoped to just this id, plus removes them
    from their household's members list. Also drops their in-process
    sim_loop dispatch bookkeeping (_pending_agent_ids/_since/_generation) so
    a currently in-flight decision for them doesn't try to write back into a
    world that no longer has them.

    payload: {"character_id"}"""
    char_id = payload.get("character_id")
    if not char_id:
        return JSONResponse({"error": "character_id required"}, status_code=400)

    with world_lock():
        world = load_world(sim_id)
        c = world.get("characters", {}).pop(char_id, None)
        if c is None:
            return JSONResponse({"error": f"no character {char_id}"}, status_code=404)

        household_id = c.get("household_id")
        household = world.get("households", {}).get(household_id)
        if household and char_id in household.get("members", []):
            household["members"].remove(char_id)

        placed_items = world.get("placed_items", {})
        if isinstance(placed_items, dict):
            for item_id in [k for k, v in placed_items.items() if v.get("owner_id") == char_id]:
                del placed_items[item_id]
        world_objects = world.get("world_objects", {})
        if isinstance(world_objects, dict):
            for obj_id in [k for k, v in world_objects.items() if v.get("owner_id") == char_id]:
                del world_objects[obj_id]

        for prop in world.get("props", []):
            for anchor in prop.get("anchors", []) or []:
                if anchor.get("occupied_by") == char_id:
                    anchor["occupied_by"] = None

        world["timers"] = [t for t in world.get("timers", []) if not t.get("owner", "").endswith(f":{char_id}")]

        save_world(sim_id, world)

    import sim_loop

    try:
        from main import _clients
        for client in _clients:
            client["needs_full"] = True
    except Exception:
        pass

    return {"ok": True, "removed": char_id, "name": c.get("name")}


@router.post("/fix_malnutrition")
@command("admin.fix_malnutrition", entities="world")
def fix_malnutrition(sim_id: str = DEFAULT_SIM_ID):
    """Item nutrition values were miscalibrated far below what
    nutrition.py's daily settlement AND body_composition.py's calorie-
    balance tick both need to keep weight stable (a few realistic meals a
    day summed to well under 1.0 "day's worth" / under
    BASELINE_DAILY_BURN), so every character was losing weight and body
    fat every single day regardless of how fed they felt -- confirmed
    live via characters pinned at nutrition.py's WEIGHT_MIN_KG floor with
    "malnutrition" while their actual hunger stat sat in the 30-40%
    range, nowhere near starving. The item data is fixed going forward;
    this is a one-off correction for characters already run down by the
    bug before that fix landed."""
    from systems.nutrition import compute_bmi, get_weight_band, _sync_weight_band_trait, _sync_weight_band_disease
    from systems.body_composition import BODY_FAT_DEFAULT, _sync_dynamic_trait

    fixed = []
    with world_lock():
        world = load_world(sim_id)
        for char_id, c in world.get("characters", {}).items():
            band = get_weight_band(compute_bmi(c))
            bc = c.get("body_composition")
            underweight = bc is not None and bc.get("body_fat_level", BODY_FAT_DEFAULT) <= 0.15
            if band not in ("thin", "skinny") and not underweight:
                continue

            height_cm = c.get("body_features", {}).get("height_cm", 170)
            height_m = max(0.5, height_cm / 100.0)
            c["weight_kg"] = round(22.0 * height_m ** 2, 1)
            c.get("body", {})["nutrients_today"] = 0.0
            new_band = get_weight_band(compute_bmi(c))
            _sync_weight_band_trait(c, new_band)
            _sync_weight_band_disease(c, new_band)

            if bc is not None:
                bc["body_fat_level"] = BODY_FAT_DEFAULT
                bc["calories_in_today"] = 0.0
                bc["calories_burned_today"] = 0.0
                _sync_dynamic_trait(c, "obese", False)
                _sync_dynamic_trait(c, "underweight", False)

            fixed.append(char_id)
        save_world(sim_id, world)

    return {"ok": True, "fixed_character_ids": fixed}


@router.post("/purge_garbage_intentions")
@command("admin.purge_garbage_intentions", entities="world")
def purge_garbage_intentions(sim_id: str = DEFAULT_SIM_ID):
    """store_intention() (brain/agent_loop.py) used to fall back to the
    LLM's raw, free-text "then" phrase as an intention's own "type" field
    whenever it didn't cleanly match a real activity -- every real
    intention type in this codebase is a plain identifier (snake_case,
    optionally "expectation:"-prefixed) with no spaces, so a type
    containing a space is unambiguously one of these leftover sentence
    entries. They never resolved to anything and, worse, could silently
    evict genuinely important intentions (drink, an expectation, ...)
    once the (now also fixed) list filled up. One-off live cleanup."""
    purged = {}
    with world_lock():
        world = load_world(sim_id)
        for char_id, c in world.get("characters", {}).items():
            intentions = c.get("active_intentions", [])
            kept = [i for i in intentions if " " not in str(i.get("type", ""))]
            if len(kept) != len(intentions):
                purged[char_id] = len(intentions) - len(kept)
                c["active_intentions"] = kept
        save_world(sim_id, world)

    return {"ok": True, "purged_counts": purged}


@router.post("/clear_stale_anchor_occupancy")
@command("admin.clear_stale_anchor_occupancy", entities="world")
def clear_stale_anchor_occupancy(sim_id: str = DEFAULT_SIM_ID):
    """One-off cleanup for anchors reserved by a character that no
    longer exists (e.g. from before a reset_characters call made before
    this route's own matching fix landed) -- see reset_characters'
    docstring for the full mechanism."""
    cleared = []
    with world_lock():
        world = load_world(sim_id)
        char_ids = set(world.get("characters", {}).keys())
        for prop in world.get("props", []):
            for anchor in prop.get("anchors", []) or []:
                occupant = anchor.get("occupied_by")
                if occupant and occupant not in char_ids:
                    anchor["occupied_by"] = None
                    cleared.append({"prop_id": prop.get("id"), "anchor": anchor.get("name"), "was": occupant})
        save_world(sim_id, world)

    return {"ok": True, "cleared": cleared}


@router.post("/release_stuck_anchor")
@command("admin.release_stuck_anchor", entities="world")        # a prop's anchor
def release_stuck_anchor(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """One-off correction for the pre-fix interrupt_activity() gap (see
    systems/occupancy.py) -- a character whose activity was interrupted
    (not naturally completed) kept their prop anchor "occupied_by"
    forever even after wandering off elsewhere, permanently blocking
    anyone else queued for it. Releases whatever c["occupying"] points
    to for one character and clears their (already-stale) activity."""
    char_id = payload.get("character_id")
    with world_lock():
        world = load_world(sim_id)
        c = world.get("characters", {}).get(char_id)
        if not c:
            return {"ok": False, "error": "character not found"}
        from systems.occupancy import interrupt_activity
        occupying_before = c.get("occupying")
        interrupt_activity(c, world)
        save_world(sim_id, world)
    return {"ok": True, "released": occupying_before}


@router.post("/clear_stuck_travel_state")
@command("admin.clear_stuck_travel_state", entities="world")
def clear_stuck_travel_state(sim_id: str = DEFAULT_SIM_ID):
    """Live-testing helper for a real, still-unfixed bug: a character can
    end up with off_grid=False (marked home) while travel_state is still
    one of TRAVEL_FROZEN_STATES (e.g. "waiting_for_bus"), which makes
    update_agent() return immediately every tick forever (see agent_loop.py's
    off_grid/travel_state guard) -- no body needs, no thinking, nothing.
    This just force-clears travel_state for anyone caught in that
    inconsistent combination; it does NOT fix the underlying transit.py
    gap that lets it happen (flagged separately)."""
    from systems.travel import TRAVEL_FROZEN_STATES
    cleared = []
    with world_lock():
        world = load_world(sim_id)
        for char_id, c in world.get("characters", {}).items():
            if not c.get("off_grid") and c.get("travel_state") in TRAVEL_FROZEN_STATES:
                cleared.append({"character_id": char_id, "was": c["travel_state"]})
                c["travel_state"] = None
        save_world(sim_id, world)
    return {"ok": True, "cleared": cleared}


@router.post("/set_body_need")
@command("admin.set_body_need", entities=lambda a: [("characters", _pc(a))])
def set_body_need(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Live-testing helper: force one character's body need to a value
    without waiting for it to occur naturally. payload: {"character_id",
    "need", "value"}."""
    char_id = payload.get("character_id")
    need = payload.get("need")
    value = payload.get("value")
    with world_lock():
        world = load_world(sim_id)
        c = world.get("characters", {}).get(char_id)
        if not c:
            return {"ok": False, "error": "character not found"}
        c.setdefault("body", {})[need] = value
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[char_id])
        save_world(sim_id, world)
    return {"ok": True, "character_id": char_id, "need": need, "value": value}


@router.post("/impact")
@command("admin.impact", entities=lambda a: [("characters", _pc(a, "source")), ("characters", _pc(a, "target")),
                                            ("key", "relationship_ledgers"), ("key", "_impact_seq")])
def impact_admin(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Live-testing helper for the relationship ledger and grudges (systems/relationship_ledger.py, grudges.py): make
    something registered between two characters without going through the perception ladder. payload: {"source",
    "target", "kind" (an impact kind, e.g. insult / humiliation / apology / kindness), "magnitude" (default: the kind's
    base), "text"}; or {"source", "target", "clear": true} to forget the pair's ledger and grudges."""
    from systems import impact_kinds, relationship_ledger as rl
    src_id, dst_id, kind = payload.get("source"), payload.get("target"), payload.get("kind", "insult")
    with world_lock():
        world = load_world(sim_id)
        chars = world.get("characters", {})
        if src_id not in chars or dst_id not in chars:
            return {"ok": False, "error": "character not found"}
        if payload.get("clear"):
            # forget the pair's ledger and any grudge between them (undo for testing)
            world.get("relationship_ledgers", {}).pop(rl.pair_key(src_id, dst_id), None)
            for me, other in ((src_id, dst_id), (dst_id, src_id)):
                chars[me].get("grudges", {}).pop(other, None)
                chars[me].get("_grudge_pressure", {}).pop(other, None)
                rel = (chars[me].get("relationships") or {}).get(other)
                if rel:
                    rel.pop("impact_balance", None)
                    rel.pop("impact_neg_ratio", None)
            chars[dst_id]["active_intentions"] = [i for i in chars[dst_id].get("active_intentions", []) if i.get("type") != "apologize_to"]
            chars[src_id]["active_intentions"] = [i for i in chars[src_id].get("active_intentions", []) if i.get("type") != "apologize_to"]
            save_world(sim_id, world)
            return {"ok": True, "cleared": True}
        specs = impact_kinds.kinds(world)
        if kind not in specs:
            return {"ok": False, "error": f"unknown kind {kind!r}", "kinds": sorted(specs)}
        value = float(payload.get("magnitude", specs[kind]["base"]))
        intent = rl.log_intent(world, src_id, dst_id, kind, value, 0.2, "admin", text=payload.get("text"))
        rl.register(world, intent, chars[dst_id], value, rl.CHECKS_TOTAL, [])
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[src_id, dst_id])
        save_world(sim_id, world)
        grudge = (chars[dst_id].get("grudges") or {}).get(src_id)
    return {"ok": True, "kind": kind, "value": value, "grudge": grudge}


@router.post("/register_worry")
@command("admin.register_worry", entities=lambda a: [("characters", _pc(a))])
def register_worry_admin(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Live-testing helper for the worry system (systems/worry_cases.py): give a character a worry, or push them
    into a breakdown. payload: {"character_id", "kind" (self/person/event/expectation/choice/conflict/area),
    "ref", "label", "severity", "note"} or {"character_id", "breakdown": true}, or {"character_id", "clear": true}
    to wipe their worries."""
    char_id = payload.get("character_id")
    with world_lock():
        world = load_world(sim_id)
        c = world.get("characters", {}).get(char_id)
        if not c:
            return {"ok": False, "error": "character not found"}
        from systems import worry_cases as wc
        out = {"ok": True, "character_id": char_id}
        if payload.get("clear"):
            for key in ("worry_cases", "focus_state", "_breakdown", "_focus_abort"):
                c.pop(key, None)
            c["active_intentions"] = [i for i in c.get("active_intentions", []) if i.get("type") != "relieve_worry"]
        elif payload.get("breakdown"):
            from systems.worry_breakdown import start_breakdown
            start_breakdown(c, world, "admin")
        else:
            label = payload.get("label") or payload.get("ref") or "something"
            case = wc.register_worry(
                c, {"kind": payload.get("kind", "self"), "ref": payload.get("ref") or label, "label": label},
                float(payload.get("severity", 5)), "admin", payload.get("note") or f"I can't stop thinking about {label}",
                world, tags=payload.get("tags") or [])
            out["case"] = case
        wc.update_focus(c, world)
        out["focus"] = c.get("focus_state")
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[char_id])
        save_world(sim_id, world)
    return out


@router.post("/reset_character_state")
@command("admin.reset_character_state", entities="world")      # anchors, conflicts
def reset_character_state(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Per the user's explicit ask: reset the SAME characters' state
    (accumulated fatigue/sleep_debt/other body needs, stuck activities,
    stale schedules, conflicts) without deleting them or touching their
    relationships/memories -- unlike reset_characters (full wipe) or any
    single-need set_body_need call. payload: optional {"character_ids":
    [...]}; defaults to every real (non-workplace-NPC) character.

    Clearing "schedule" specifically forces the very next thing each
    character does to be generating a fresh one -- sim_loop.py's own
    self-heal (any character missing a schedule gets one immediately,
    not just at the next Monday-midnight reset) already runs before
    anything else in the tick, so this doubles as "force them to plan
    their week first.\""""
    from systems.body import _BODY_DEFAULTS, ensure_body
    from systems.occupancy import interrupt_activity
    from brain.cognition_scheduler import wake_character

    with world_lock():
        world = load_world(sim_id)
        chars = world.get("characters", {})
        target_ids = payload.get("character_ids") or [
            cid for cid, c in chars.items() if not c.get("is_workplace_npc")
        ]
        reset = []
        for cid in target_ids:
            c = chars.get(cid)
            if not c:
                continue
            interrupt_activity(c, world)   # clears activity, releases any anchor, posture -> standing
            c["body"] = dict(_BODY_DEFAULTS)
            ensure_body(c)
            c.pop("schedule", None)
            c.pop("active_schedule_block", None)
            from sim_loop import ensure_schedule
            ensure_schedule(c, world)
            c["active_intentions"] = []
            c["is_moving"] = False
            c["move_target"] = None
            wake_character(c, world, "idle")
            reset.append(cid)

        # Conflicts are cross-character by nature (parties on both sides) --
        # clearing globally, same as reset_characters' own precedent, rather
        # than trying to filter to only conflicts touching the reset set.
        world["conflicts"] = {}

        from sim_loop import _mark_dirty   # see its own docstring -- every
        _mark_dirty(world, char_ids=reset) # out-of-band write needs this now

        save_world(sim_id, world)
    return {"ok": True, "reset": reset, "conflicts_cleared": True}


@router.post("/toggle_light")
@command("admin.toggle_light_admin", entities="world")          # props
def toggle_light_admin(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Live-testing helper: flip a lamp or wall switch's on/off state
    without waiting for a character to actually walk up and interact
    with it -- see systems/lighting.py. Auto-detects a switch (room-wide)
    vs a single lamp from the prop's own anchor interaction.
    payload: {"prop_id"}."""
    prop_id = payload.get("prop_id")
    from core.definitions import load_definitions
    import systems.lighting as lighting
    with world_lock():
        world = load_world(sim_id)
        defs = load_definitions(sim_id)
        props = world.get("props", [])
        prop = next((p for p in props if p.get("id") == prop_id), None) if isinstance(props, list) \
            else props.get(prop_id)
        if not prop:
            return {"ok": False, "error": f"no prop {prop_id}"}

        template = defs.get("prop_templates", {}).get(prop.get("template"), {})
        if lighting._is_switch_template(template):
            affected = lighting.toggle_room_lights(prop, world, defs)
        else:
            lighting.toggle_light(prop, defs, world)
            affected = []
        world.pop("_dirty", None)
        save_world(sim_id, world)
    return {"ok": True, "prop_id": prop_id, "on": (prop.get("state") or {}).get("on"), "affected": affected}


@router.post("/set_relationship")
@command("admin.set_relationship", entities=lambda a: [("characters", _pc(a, "from_id"))])
def set_relationship(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Live-fix helper: overwrite fields on one directed relationship edge
    (from_id's view of to_id). payload: {"from_id", "to_id", "fields": {...}}.
    Runs in-process under the world lock -- an out-of-process DB edit loses
    to the live tick loop's own save."""
    from brain.relationships import ensure_relationship
    with world_lock():
        world = load_world(sim_id)
        src = world["characters"].get(payload.get("from_id"))
        if not src or payload.get("to_id") not in world["characters"]:
            return {"ok": False, "error": "unknown character"}
        rel = ensure_relationship(src, payload["to_id"])
        rel.update(payload.get("fields") or {})
        save_world(sim_id, world)
    return {"ok": True, "edge": rel}


@router.post("/move_household")
@command("admin.move_household", entities="world")
def move_household(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Partitioned simulation (docs/step5b_plan.md): hand a household -- its members and its props -- to another
    partition, while everything runs. payload: {"household_id", "partition"}."""
    from core import partitions
    if partitions.SERVER_N <= 1:
        return JSONResponse({"error": "the simulation is not partitioned (SIM_PARTITIONS=1)"}, status_code=400)
    to = int(payload.get("partition", -1))
    if not 0 <= to < partitions.SERVER_N:
        return JSONResponse({"error": f"partition must be 0..{partitions.SERVER_N - 1}"}, status_code=400)
    with world_lock():
        world = load_world(sim_id)
        if payload.get("household_id") not in (world.get("households") or {}):
            return JSONResponse({"error": "no such household"}, status_code=404)
        started = partitions.server_node(world, sim_id).request_move(payload["household_id"], to)
    return {"ok": True, "moving": started}


@router.post("/dedupe_long_term_memory")
@command("admin.dedupe_long_term_memory",
         entities=lambda a: [("characters", _pc(a))] if _pc(a) else "world")
def dedupe_long_term_memory(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """Live-testing/cleanup helper: collapse a character's long_term_memory
    down to one entry per unique text, keeping the most recent (highest
    tick) occurrence of each. Confirmed live bug: systems/social_memory.py
    ::_is_violent_or_illegal() used to stay permanently True for a pair
    once any conflict between them ever reached a hostile fight_stage
    (nothing cleared it), which both bypassed the sighting cooldown AND
    forced aggregate=False (skips consolidation, preserved verbatim
    forever) -- already fixed going forward (see that function's own
    comment), but a save from before the fix can still be sitting on a
    huge backlog of near-duplicate "alarming" sightings with nothing to
    clean them up. payload: {"character_id"} (omit to dedupe everyone)."""
    char_id = payload.get("character_id")
    with world_lock():
        world = load_world(sim_id)
        chars = [world["characters"][char_id]] if char_id else list(world.get("characters", {}).values())
        results = {}
        for c in chars:
            ltm = c.get("long_term_memory", [])
            seen = {}
            for m in ltm:
                key = m.get("text")
                if key not in seen or m.get("tick", 0) > seen[key].get("tick", 0):
                    seen[key] = m
            deduped = sorted(seen.values(), key=lambda m: m.get("tick", 0))
            if len(deduped) != len(ltm):
                c["long_term_memory"] = deduped
                results[c["id"]] = {"before": len(ltm), "after": len(deduped)}
        save_world(sim_id, world)
    return {"ok": True, "results": results}


@router.get("/llm_gate_state")
@core_only
def get_llm_gate_state():
    """Live-debug introspection into llm_gate.py's in-process queue --
    _heap has no size cap at all, so a live read is the fastest way to
    confirm/deny it as the source of runaway memory growth."""
    import llm.llm_gate as gate
    return {
        "heap_size": len(gate._heap),
        "running": len(gate._running),
        "max_concurrency": sum(l["max_concurrency"] for l in gate.lanes_state().values()) or gate.OLLAMA_MAX_CONCURRENCY,
        "heap_priorities": [p for p, *_ in gate._heap],
        "lanes": gate.lanes_state(),            # one per model profile (llm/provider.py)
    }


@router.get("/pending_agents")
@core_only
def get_pending_agents(sim_id: str = DEFAULT_SIM_ID):
    """Characters whose decision is currently with the model (brain/cognition_actor.py):
    the request is recorded on the character, so this reads the persisted world."""
    import time
    world = load_world(sim_id)
    now_wall = time.time()
    out = {}
    for cid, c in world.get("characters", {}).items():
        p = (c.get("cognition") or {}).get("pending")
        if p:
            out[cid] = {"name": c.get("name"), "request": p.get("id"), "wake_reason": p.get("wake_reason"),
                        "waiting_seconds": round(now_wall - p.get("wall", now_wall), 1),
                        "ticks_ago": world.get("tick", 0) - p.get("tick", 0)}
    return {"pending": out, "request_timeout_seconds": __import__("brain.cognition_actor", fromlist=["x"]).REQUEST_TIMEOUT_SECONDS}


@router.get("/cognition")
@core_only
def get_cognition_histogram(sim_id: str = DEFAULT_SIM_ID):
    world = load_world(sim_id)
    tick = world.get("tick", 0)
    characters = world.get("characters", {})

    wake_reason_counts: dict = {}
    idle_streak_total = 0
    due_now = 0
    n = 0
    for c in characters.values():
        cog = c.get("cognition")
        if cog is None:
            continue
        n += 1
        reason = cog.get("wake_reason")
        if reason:
            wake_reason_counts[reason] = wake_reason_counts.get(reason, 0) + 1
        idle_streak_total += cog.get("idle_streak", 0)
        if tick >= cog.get("next_think_tick", 0):
            due_now += 1

    # Instantaneous snapshot above (what's pending right now) + Round 10's
    # rolling in-process counters below (what's actually been happening —
    # think()s/tick, wake-reason histogram of fired thinks, prompt size,
    # resolver accept/ambiguous/fail rates, describe/recall usage) — see
    # brain/cognition_scheduler.py's get_stats(). The rolling counters are
    # process-lifetime, not filtered by sim_id (this deployment only ever
    # runs one sim per process today).
    from brain.cognition_scheduler import get_stats
    return {
        "tick": tick,
        "character_count": n,
        "pending_wake_reasons": wake_reason_counts,
        "due_now": due_now,
        "mean_idle_streak": round(idle_streak_total / n, 2) if n else 0,
        "rolling": get_stats(),
    }


@router.get("/cognition/{char_id}")
@core_only
def get_cognition_for_char(char_id: str, sim_id: str = DEFAULT_SIM_ID):
    world = load_world(sim_id)
    c = world.get("characters", {}).get(char_id)
    if not c:
        return JSONResponse({"error": f"character '{char_id}' not found"}, status_code=404)
    return {
        "tick": world.get("tick", 0),
        "cognition": c.get("cognition", {}),
    }


@router.post("/preview_mentality")
@command("admin.preview_mentality", entities=lambda a: [])   # a throwaway character
def preview_mentality(payload: dict, sim_id: str = DEFAULT_SIM_ID):
    """held_beliefs: [belief_template_id, ...], plus optional
    society_categories: [id, ...] (max 3), traits: [trait_id, ...], and
    reasoning_lens: "philosophy"|"faith_superstition"|"pragmatism" --
    Phase H's manual-pick half (real characters auto-derive these three
    instead, see systems/mentality.py). Runs the real compile pipeline
    (systems/mentality.py's per-character step) against a throwaway
    synthetic character. Reads the real world only for its definitions
    (belief_templates/principle_concepts/society_categories); never
    touches world_lock() or persists anything, matching this endpoint's
    own "pure preview" contract."""
    held_beliefs = payload.get("held_beliefs") or []
    categories = (payload.get("society_categories") or [])[:3]
    traits = payload.get("traits") or []
    reasoning_lens = payload.get("reasoning_lens") or None
    real_world = load_world(sim_id)
    defs = real_world.get("definitions") or {}

    belief_templates = defs.get("belief_templates", {})
    unknown = [b for b in held_beliefs if b not in belief_templates]
    if unknown:
        return JSONResponse({"error": f"unknown belief ids: {unknown}"}, status_code=400)

    society_categories = defs.get("society_categories", {})
    unknown_categories = [cat for cat in categories if cat not in society_categories]
    if unknown_categories:
        return JSONResponse({"error": f"unknown society_categories: {unknown_categories}"}, status_code=400)

    if reasoning_lens is not None and reasoning_lens not in ("philosophy", "faith_superstition", "pragmatism"):
        return JSONResponse({"error": f"unknown reasoning_lens: {reasoning_lens}"}, status_code=400)

    throwaway_world = {
        "tick": real_world.get("tick", 0),
        "definitions": defs,
        # A local copy so any newly-minted concept from this preview
        # never leaks into the real registry.
        "principle_concepts": dict(defs.get("principle_concepts", {})),
    }
    synthetic_char = {
        "id": "preview_char",
        "name": "Preview Character",
        "held_beliefs": held_beliefs,
        "traits": traits,
        "values": {},
        "principles": [],
        "mentality": None,
        "opinions": {},
    }

    from systems.mentality import _compile_one
    _compile_one(
        synthetic_char, throwaway_world,
        categories=categories, traits=traits, reasoning_lens=reasoning_lens,
    )

    return {
        "held_beliefs": held_beliefs,
        "principles": synthetic_char["principles"],
        "mentality": synthetic_char["mentality"],
        "opinions": {
            topic: history[-1] for topic, history in synthetic_char.get("opinions", {}).items() if history
        },
        "concepts": throwaway_world["principle_concepts"],
        "adjectives": defs.get("adjectives_registry", {}),
    }


# ── Step 0 of the event-driven migration: see docs/distributed_architecture_plan.md ──

@router.get("/tick_profile")
@core_only
def tick_profile(top: int = 0, reset: bool = False):
    """Where the tick spends its time, per section (core/tick_profile.py): how often each
    section was reached, how often it actually did work (active_pct), and its cost."""
    from core import tick_profile as tp
    out = tp.report(top or None)
    if reset:
        tp.reset()
    return out


@router.get("/event_log")
@core_only
def event_log_recent(limit: int = 100, type: str | None = None, source: str = "ring"):
    """The newest events through the bus. source=ring (this process) or stream (Redis, survives restarts)."""
    from core import event_log
    limit = max(1, min(limit, 2000))
    if source == "stream":
        return {"source": "stream", "events": event_log.stream_range(limit, type)}
    return {"source": "ring", "events": event_log.recent(limit, type)}


@router.get("/event_log/export")
@core_only
def event_log_export(limit: int = 1000, type: str | None = None):
    """One JSON event per line, oldest first: the input for tools/replay_events.py."""
    from fastapi.responses import PlainTextResponse
    from core import event_log
    return PlainTextResponse(event_log.export_jsonl(max(1, min(limit, 20000)), type), media_type="application/x-ndjson")


@router.get("/event_log/handlers")
@core_only
def event_log_handlers(top: int = 40):
    """Per event type and handler: calls, errors, total/avg/max milliseconds."""
    from core import event_log, event_bus
    return {"handlers": event_log.handler_stats(top), "bus": event_bus.stats()}


@router.post("/relationships/recover")
@core_only
def relationships_recover(days: float = 3.0, dry_run: bool = True):
    """Heal every relationship by `days` of sim time at once (systems/relationship_recovery.py): hostility, resentment
    and fear fade, trust / friendship / respect / comfort return toward their resting level. dry_run (default) only
    shows before -> after."""
    from systems.relationship_recovery import repair_preview, repair
    with world_lock():
        world = load_world(DEFAULT_SIM_ID)
        rows = repair_preview(world, days)
        if dry_run:
            return {"dry_run": True, "days": days, "pairs": len(rows), "preview": rows}
        n = repair(world, days)
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=list((world.get("characters") or {}).keys()))
        save_world(DEFAULT_SIM_ID, world)
        return {"dry_run": False, "days": days, "changed": n}


@router.get("/conversation_health")
@core_only
def conversation_health():
    """Two people talking, or one talking at the other (systems/conversation_health.py): counts of finished two-person
    conversations by kind -- unanswered, one_sided, lopsided, short, balanced -- and the latest lopsided ones."""
    from systems.conversation_health import summary
    from systems.walkout import summary as walkouts
    with world_lock():
        world = load_world(DEFAULT_SIM_ID)
        return dict(summary(world), walkouts=walkouts(world))


@router.get("/world_state")
@core_only
def world_state_stats():
    """The in-memory world store (core/world_state.py): resident ticks/versions, how many
    snapshots were rendered for readers, and the write-behind persistence counters."""
    from core import world_state, entity_store
    return {**world_state.stats(), "entity_store": entity_store.stats()}

