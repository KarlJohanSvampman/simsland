from fastapi import APIRouter, Body, HTTPException, Request
from pathlib import Path
import json
import uuid
import asyncio

from db import load_world, save_world, refresh_static_world_cache, _STATIC_WORLD_KEYS, world_lock
from core.definitions import load_definitions as _load_defs_core, invalidate_definitions_cache

from systems.navigation import cache_floorplan
from systems.character_gen import generate_character

from core.commands import command

router = APIRouter()

@router.get("/world")
def get_world(sim_id: str):
    return load_world(sim_id)

@router.post("/world")
@command("editor.save", entities="world")
def save(sim_id: str, data: dict):
    # Minimum-clearance check (systems/prop_placement.py) -- this editor
    # edits a client-side buffer and posts the whole world back in one
    # shot rather than calling api/props.py's per-prop create/move
    # endpoints, so that's where check_placement() lives; this is its
    # bulk equivalent. Rejects the WHOLE save on any violation (matches
    # the same "force a minimum distance" intent) rather than silently
    # dropping the offending props -- the editor keeps the user's
    # unsaved edits in worldState either way.
    from systems.prop_placement import check_all_placements
    defs = _load_defs_core(sim_id)
    violations = check_all_placements(defs, data.get("props", []))
    if violations:
        return {"status": "error", "error": "placement", "violations": violations}

    # world_tiles and its derived nav structures (world_tile_lookup,
    # outdoor_navigation, road_graph, etc.) are deliberately excluded from
    # the persisted world blob everywhere else (see main.py::loop()) so that
    # load_world() always rebuilds them from the process-local static cache
    # instead of serving a snapshot straight from Redis/Postgres. The editor
    # posts the full merged world dict back (it round-trips whatever
    # loadWorld() gave it), which would otherwise smuggle stale derived nav
    # data into persistence and get served ahead of the freshly-rebuilt
    # cache below. Strip them before persisting; keep the human-edited
    # world_tiles only to refresh the process-local cache.
    world_tiles = data.get("world_tiles")
    persisted = {k: v for k, v in data.items() if k not in _STATIC_WORLD_KEYS}
    with world_lock():
        save_world(sim_id, persisted)
    refresh_static_world_cache(sim_id, world_tiles)
    return {"status": "ok"}


BASE = Path("/data/simulations")

def defs_path(sim_id):
    return BASE / sim_id / "definitions.json"


# =====================================
# LOAD DEFINITIONS
# =====================================

@router.get("/definitions")
def load_definitions(sim_id: str):
    path = defs_path(sim_id)
    if not path.exists():
        return {
            "prop_templates":         {},
            "item_templates":         {},
            "character_templates":    {},
            "trait_templates":        {},
            "conversation_categories": {},
            "political_inclinations": {},
            "political_areas":        {},
            "policy_templates":       {},
            "need_templates":         {},
            "mood_templates":         {},
            "meter_templates":        {},
            "impression_templates":   {},
            "event_templates":        {},
            "expectation_templates":  {},
            "expectation_outcomes":   {},
            "state_templates":        {},
            "activity_templates":     {},
            "interaction_templates":  {},
            "recipe_templates":       {},
            "service_templates":      {},
            "job_templates":          {},
            "company_templates":      {},
            "vehicle_templates":      {},
            "floorplan_templates":    {},
            "tile_templates":         {},
            "wall_segment_templates": {},
            "material_templates":     {},
        }
    with open(path, "r") as f:
        defs = json.load(f)
    floorplans = defs.get("floorplan_templates", {})
    for fp_id, fp in floorplans.items():
        if "id" not in fp:
            fp["id"] = fp_id
        try:
            cache_floorplan(fp_id, fp)
        except Exception as e:
            print(f"Failed to cache floorplan {fp_id}:", e)
    return defs


# =====================================
# SAVE DEFINITIONS
# =====================================

@router.post("/definitions")
@command("editor.save_definitions", entities="world")
def save_definitions(sim_id: str, data: dict):
    path = defs_path(sim_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to a temp file then atomically replace — writing the real
    # path in place left a window where a concurrent reader (main.py's
    # tick loop now reloads definitions every tick, not just once at
    # startup) could open the file mid-write and hit a torn/truncated
    # JSONDecodeError. os.replace() is atomic on both POSIX and Windows,
    # so a reader always sees either the fully-old or fully-new file.
    import os
    tmp_path = path.with_suffix(".json.tmp")
    with open(tmp_path, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp_path, path)
    floorplans = data.get("floorplan_templates", {})
    for fp_id, fp in floorplans.items():
        if "id" not in fp:
            fp["id"] = fp_id
        cache_floorplan(fp_id, fp)
    invalidate_definitions_cache(sim_id)
    return {"ok": True}


# =====================================
# SPAWN CHARACTER
# =====================================

def _spawn_character_locked(sim_id, template_id, x, y, body):
    """Runs on a background thread (see spawn_character below) — holds
    world_lock() for its whole load_world->mutate->save_world span, same
    as every other world-mutating route."""
    defs = load_definitions(sim_id)
    with world_lock():
        world = load_world(sim_id)

        if template_id:
            tmpl = defs.get("character_templates", {}).get(template_id)
            if not tmpl:
                raise HTTPException(status_code=404,
                                    detail=f"Character template '{template_id}' not found")
            cid  = f"char_{uuid.uuid4().hex[:8]}"
            name = tmpl.get("name") or template_id.replace("_", " ").title()
            overrides = {
                "id": cid, "x": x, "y": y, "template": template_id, "name": name,
            }
            if tmpl.get("sex"):      overrides["sex"] = tmpl["sex"]
            if tmpl.get("age"):      overrides["age"] = tmpl["age"]
            if tmpl.get("model"):    overrides["model"]  = tmpl["model"]
            if tmpl.get("body_features"):    overrides["body_features"]    = tmpl["body_features"]
            if tmpl.get("body_composition"): overrides["body_composition"] = tmpl["body_composition"]
            if tmpl.get("first_name"):  overrides["first_name"]  = tmpl["first_name"]
            if tmpl.get("family_name"): overrides["family_name"] = tmpl["family_name"]
            if tmpl.get("ssn"):          overrides["ssn"]         = tmpl["ssn"]
            if tmpl.get("traits"):   overrides["traits"] = tmpl["traits"]
            if tmpl.get("physical_traits"): overrides["physical_traits"] = tmpl["physical_traits"]
            # persona (systems/personality_profile.py): speech quirks, insecurities, confidence sources, mood traits
            for _f in ("speech_quirks", "insecurities", "confidence_sources", "mood_traits"):
                if tmpl.get(_f):
                    overrides[_f] = tmpl[_f]
            if tmpl.get("hobbies"):         overrides["hobbies"] = tmpl["hobbies"]
            if tmpl.get("worn"):               overrides["worn"] = tmpl["worn"]
            if tmpl.get("starting_inventory"): overrides["starting_inventory"] = tmpl["starting_inventory"]
            if tmpl.get("job"):            overrides["job"] = tmpl["job"]
            if tmpl.get("education"):      overrides["education"] = tmpl["education"]
            if tmpl.get("current_school"): overrides["current_school"] = tmpl["current_school"]
            if tmpl.get("work_history"):   overrides["work_history"] = tmpl["work_history"]
            if tmpl.get("legal"):          overrides["legal"] = tmpl["legal"]
            if tmpl.get("household_id"):   overrides["household_id"] = tmpl["household_id"]
            if tmpl.get("bio"):             overrides["bio"] = tmpl["bio"]
            if tmpl.get("instance"): overrides.update(tmpl["instance"])

            # Explicit request-body overrides win over the template's own
            # defaults -- confirmed gap (Spawn tab): this branch only ever
            # read template_id/x/y/sim_id from body, so there was no way
            # to name a character or place them in a specific household
            # when spawning from a template at all; the else branch below
            # (no template) already merged the whole body in.
            if body.get("name"):
                overrides["name"] = body["name"]
            if body.get("household_id"):
                overrides["household_id"] = body["household_id"]

            character = generate_character(defs, overrides, world=world)
        else:
            overrides = {k: v for k, v in body.items()
                         if k not in ("sim_id", "x", "y")}
            overrides["x"] = x
            overrides["y"] = y
            character = generate_character(defs, overrides, world=world)

        world.setdefault("characters", {})[character["id"]] = character

        # generate_character() only sets the character's own pointer --
        # the household record's members list needs a separate sync or
        # this character would be a dangling reference the household
        # itself doesn't know about. No-op if the referenced household
        # doesn't exist in this particular live world (e.g. a template
        # built against a different/stale world snapshot).
        if character.get("household_id"):
            household = world.get("households", {}).get(character["household_id"])
            if household:
                from systems.household_manager import add_member_to_household
                add_member_to_household(world, character, household)

        # They already know the people next door (systems/neighbours.py).
        from systems.neighbours import seed_neighbour_ties
        seed_neighbour_ties(world, character)

        # Placed in their building and room, a schedule, a body clock that fits the time of day, and bed if it is bedtime
        # (systems/spawn_setup.py).
        from systems.spawn_setup import settle_new_character
        settle_new_character(world, character)

        save_world(sim_id, world)
    return {"ok": True, "id": character["id"], "name": character.get("name")}


@router.post("/spawn_character")
@command("editor.spawn_character", entities="world")          # placement, household, belongings
def spawn_character(body: dict):
    """
    Spawn a character into the simulation.

    Body fields:
      sim_id    – which simulation (default: "default")
      template  – character_template key; if omitted a fully random character
                  is generated via generate_character()
      x, y      – world position
      overrides – dict of any other field overrides forwarded to generate_character
    """
    sim_id      = body.get("sim_id", "default")
    template_id = body.get("template")
    x           = body.get("x", 0)
    y           = body.get("y", 0)

    # A plain (sync) route: FastAPI runs it on its thread pool, so the blocking
    # world_lock() in the critical section never touches the event loop.
    return _spawn_character_locked(sim_id, template_id, x, y, body)


# =====================================
# GENERATE FAMILY TREE
# =====================================

def _generate_family_locked(sim_id, char_id, depth, replace):
    """Runs on a background thread (see generate_family below). Both
    possible outcomes (already-has-a-family early return, and the
    freshly-generated-family path) each call save_world() exactly once,
    but both must sit inside the *same* lock acquisition spanning from
    this function's own load_world() — holding world_lock() around the
    whole function body does that correctly regardless of which branch
    runs."""
    defs = load_definitions(sim_id)
    with world_lock():
        world = load_world(sim_id)

        char = world.get("characters", {}).get(char_id)
        if not char:
            raise HTTPException(status_code=404, detail=f"Character '{char_id}' not found")

        # Optionally remove existing family membership
        if replace and char.get("family_id"):
            old_fam_id = char["family_id"]
            old_fam = world.get("families", {}).get(old_fam_id, {})
            # Remove char from old family (orphan them, don't destroy others)
            old_fam.get("members", []).remove(char_id) if char_id in old_fam.get("members", []) else None
            # Remove directed edges from/to char
            world["families"][old_fam_id]["relations"] = {
                k: v for k, v in old_fam.get("relations", {}).items()
                if not k.startswith(f"{char_id}:") and not k.endswith(f":{char_id}")
            }
            char["family_id"]   = None
            char["family_role"] = None

        if char.get("family_id") and not replace:
            # Already has a family — just return the summary
            from systems.family import get_family_summary
            fam = world["families"][char["family_id"]]
            save_world(sim_id, world)
            return {"ok": True, "already_existed": True, "family": get_family_summary(fam, world)}

        from systems.family import generate_family_for_character, get_family_summary
        family = generate_family_for_character(char, world, defs, depth=depth)
        save_world(sim_id, world)

    return {
        "ok":     True,
        "family": get_family_summary(family, world),
    }


@router.post("/characters/{char_id}/generate_family")
@command("editor.generate_family", entities="world")
def generate_family(char_id: str, body: dict = Body(default=None)):
    """
    Procedurally generate a family tree for the given character and persist it.
    The character must already exist in the world.

    Optional body:
      sim_id  – simulation id (default: "default")
      depth   – 1 = immediate family (default), 2 = extended (grandparents, cousins)
      replace – if true, removes any existing family first (default: false)
    """
    body   = body or {}
    sim_id = body.get("sim_id", "default")
    depth  = int(body.get("depth", 1))
    replace= bool(body.get("replace", False))

    return _generate_family_locked(sim_id, char_id, depth, replace)


# =====================================
# GENERATE RELATIVE TEMPLATE (Character Creator only)
# =====================================

@router.post("/character_templates/{template_id}/generate_relative")
@command("editor.generate_relative", timeout=150, entities="world")
def generate_relative(template_id: str, body: dict = Body(default=None)):
    """
    Derive a new character_template for a relative of an existing template,
    using relative_gen's procedural trait/hobby/physical_trait inheritance
    plus an LLM-written bio consistent with those picks (falling back to a
    small templated bio on any LLM failure).

    Stays read-only on the backend -- returns the new template dict, the
    frontend's existing saveTemplate()/POST /api/editor/definitions flow
    persists it, same as every other Character Creator edit.

    Body: {sim_id, relation_type}
    """
    from systems.relative_gen import derive_relative, estimate_age_sex, _fallback_bio
    from llm.relative_narration import generate_relative_narration

    body = body or {}
    sim_id = body.get("sim_id", "default")
    relation_type = body.get("relation_type")
    if not relation_type:
        raise HTTPException(status_code=400, detail="relation_type is required")

    defs = load_definitions(sim_id)
    source = defs.get("character_templates", {}).get(template_id)
    if not source:
        raise HTTPException(status_code=404, detail=f"Character template '{template_id}' not found")

    derived = derive_relative(source, relation_type, defs)
    derived_age, derived_sex = estimate_age_sex(source.get("age", 25), source.get("sex", "male"), relation_type)

    # a command runs on a plain thread: the model call goes through the LLM gate like every other
    from llm.llm_gate import run_llm_call, PRIORITY_NORMAL
    bio = run_llm_call(
        generate_relative_narration(
            source, relation_type, derived["traits"], derived["hobbies"], derived_age, derived_sex,
        ),
        priority=PRIORITY_NORMAL,
    )
    if not bio:
        bio = _fallback_bio(source, relation_type, derived["traits"])

    new_id = f"{template_id}_{relation_type}"
    n = 1
    while new_id in defs.get("character_templates", {}):
        n += 1
        new_id = f"{template_id}_{relation_type}_{n}"

    source_name = source.get("name", template_id)
    new_template = {
        "name": f"{source_name}'s {relation_type.replace('_', ' ')}",
        "age": derived_age,
        "sex": derived_sex,
        "bio": bio,
        "traits": derived["traits"],
        "hobbies": derived["hobbies"],
        "physical_traits": derived["physical_traits"],
    }

    return {"ok": True, "template_id": new_id, "template": new_template}


# =====================================
# FAMILY GRAPH (Spawn tab)
# =====================================

# Same vocabulary as systems/family.py::INVERSE, but split into which
# direction is the "canonical" one to emit as a single edge -- family.py
# stores both directed halves (a:b and b:a) of every relation, but a
# graph UI only wants to draw one line per pair. Anything not listed
# here (symmetric relations: sibling/half_sibling/spouse/ex_spouse/
# cousin) is instead deduped by only emitting when a_id < b_id.
_DOWNWARD_RELATIONS = {"parent", "grandparent", "aunt_uncle", "step_parent", "adoptive_parent", "guardian"}


@router.get("/family_graph")
def get_family_graph(sim_id: str = "default"):
    """
    Every live character (id/name/sex/age/age_group/household_id/
    family_id) plus a deduped edge list {a, b, relation} describing
    systems/family.py's real relations graph -- the data the Spawn tab's
    family-tree panel renders as draggable boxes/lines. Read-only.
    """
    world = load_world(sim_id)
    chars = world.get("characters", {})

    characters = [
        {
            "id": cid,
            "name": c.get("name", cid),
            "sex": c.get("sex"),
            "age": c.get("age"),
            "age_group": c.get("age_group"),
            "household_id": c.get("household_id"),
            "family_id": c.get("family_id"),
            "template": c.get("template"),
        }
        for cid, c in chars.items()
        if c.get("alive", True)
    ]

    edges = []
    seen = set()
    for family in world.get("families", {}).values():
        for key, relation in family.get("relations", {}).items():
            a_id, b_id = key.split(":", 1)
            if a_id not in chars or b_id not in chars:
                continue
            pair = tuple(sorted((a_id, b_id)))
            if pair in seen:
                continue
            if relation in _DOWNWARD_RELATIONS:
                edges.append({"a": a_id, "b": b_id, "relation": relation})
                seen.add(pair)
            elif a_id < b_id:
                edges.append({"a": a_id, "b": b_id, "relation": relation})
                seen.add(pair)

    return {"ok": True, "characters": characters, "edges": edges}


def _find_or_create_family(world, char_id):
    c = world.get("characters", {}).get(char_id)
    fam_id = c.get("family_id") if c else None
    if fam_id and fam_id in world.get("families", {}):
        return world["families"][fam_id]
    from systems.family import _new_family
    family = _new_family(c.get("name", char_id).split()[0] if c else "Family")
    world.setdefault("families", {})[family["id"]] = family
    family["members"].append(char_id)
    if c:
        c["family_id"] = family["id"]
    return family


def _merge_families(world, keep, drop):
    """Folds drop's members/relations into keep, deletes drop. Used when
    setting a relation between two characters who already each belong to
    a DIFFERENT family -- rather than refuse, or silently leave one
    character's real kinship graph split across two disconnected family
    records, this makes them one family, the same way a real marriage
    joining two families would be represented."""
    if keep["id"] == drop["id"]:
        return keep
    chars = world.get("characters", {})
    for mid in drop.get("members", []):
        if mid not in keep["members"]:
            keep["members"].append(mid)
        if mid in chars:
            chars[mid]["family_id"] = keep["id"]
    keep.setdefault("relations", {}).update(drop.get("relations", {}))
    world.get("families", {}).pop(drop["id"], None)
    return keep


def _set_family_relation_locked(sim_id, a_id, b_id, relation_type):
    with world_lock():
        world = load_world(sim_id)
        chars = world.get("characters", {})
        a = chars.get(a_id)
        b = chars.get(b_id)
        if not a or not b:
            raise HTTPException(status_code=404, detail="Character not found")

        from systems.family import _set_relation, sync_kinship_to_relationships, INVERSE
        if relation_type not in INVERSE:
            raise HTTPException(status_code=400, detail=f"Unknown relation_type '{relation_type}'")

        fam_a = _find_or_create_family(world, a_id)
        fam_b = _find_or_create_family(world, b_id)
        family = _merge_families(world, fam_a, fam_b) if fam_a["id"] != fam_b["id"] else fam_a

        _set_relation(family, a_id, b_id, relation_type)
        a["family_role"] = a.get("family_role") or relation_type
        b["family_role"] = b.get("family_role") or INVERSE[relation_type]

        sync_kinship_to_relationships(family, world)
        save_world(sim_id, world)
        return {"ok": True, "family_id": family["id"]}


@router.post("/family_relation")
@command("editor.set_family_relation", entities="world")    # families merge; kinship synced across members
def set_family_relation(body: dict):
    """
    Create or overwrite the relation between two existing characters.
    Body: {sim_id, a_id, b_id, relation_type}
    relation_type is a_id's relation TO b_id (e.g. "parent" means a_id is
    b_id's parent) -- systems/family.py::INVERSE supplies the reverse
    label automatically.
    """
    sim_id = body.get("sim_id", "default")
    a_id = body.get("a_id")
    b_id = body.get("b_id")
    relation_type = body.get("relation_type")
    if not a_id or not b_id or not relation_type:
        raise HTTPException(status_code=400, detail="a_id, b_id and relation_type are required")
    if a_id == b_id:
        raise HTTPException(status_code=400, detail="a_id and b_id must differ")

    return _set_family_relation_locked(sim_id, a_id, b_id, relation_type)


def _remove_family_relation_locked(sim_id, a_id, b_id):
    with world_lock():
        world = load_world(sim_id)
        chars = world.get("characters", {})
        a = chars.get(a_id)
        b = chars.get(b_id)
        if not a or not b:
            raise HTTPException(status_code=404, detail="Character not found")

        fam_id = a.get("family_id")
        family = world.get("families", {}).get(fam_id) if fam_id else None
        removed = False
        if family:
            for key in (f"{a_id}:{b_id}", f"{b_id}:{a_id}"):
                if key in family.get("relations", {}):
                    del family["relations"][key]
                    removed = True

        # A cut relation leaves both characters as (unconnected) members
        # of the same family record -- harmless, same as any other
        # unrelated household member; not worth the complexity of
        # splitting them back into separate family objects.

        # Stale rel["kinship"]/"spouse" label cleanup -- sync_kinship_to_
        # relationships() only ever ADDS/updates, so a cut relation would
        # otherwise leave the live relationship dict claiming a kinship
        # that no longer exists in the authoritative family graph.
        rel_a = a.get("relationships", {}).get(b_id)
        rel_b = b.get("relationships", {}).get(a_id)
        for rel in (rel_a, rel_b):
            if not rel:
                continue
            was_spouse = rel.get("kinship") == "spouse"
            rel.pop("kinship", None)
            if was_spouse and "spouse" in rel.get("labels", []):
                rel["labels"].remove("spouse")

        save_world(sim_id, world)
        return {"ok": True, "removed": removed}


@router.post("/family_relation/remove")
@command("editor.remove_family_relation",
         entities=lambda a: [("characters", (a.get("body") or {}).get("a_id")),
                             ("characters", (a.get("body") or {}).get("b_id")), ("key", "families")])
def remove_family_relation(body: dict):
    """Body: {sim_id, a_id, b_id} -- cuts the relation between two
    existing characters (both directions), if any."""
    sim_id = body.get("sim_id", "default")
    a_id = body.get("a_id")
    b_id = body.get("b_id")
    if not a_id or not b_id:
        raise HTTPException(status_code=400, detail="a_id and b_id are required")

    return _remove_family_relation_locked(sim_id, a_id, b_id)
