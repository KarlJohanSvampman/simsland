"""
api/persona.py -- a live character's persona, for the inspector's Persona tab (and later, director mode).

    GET  /api/characters/{id}/persona   traits, speech quirks, insecurities, confidence sources, the per-mood trait
                                        table (with every mood there is), and the trait change log
    POST /api/characters/{id}/persona/prose   the summary compiled from their traits, written out by the model (not saved)
    POST /api/characters/{id}/topics    what they never talk about by choice (systems/topic_lists.py)
    POST /api/characters/{id}/persona   change any of those; a change to the traits by hand is logged as such

See systems/personality_profile.py.
"""

from fastapi import APIRouter

from core.commands import command
from db import load_world, save_world, world_lock, reads_world

router = APIRouter()


@router.get("/characters/{char_id}/persona")
@reads_world
def get_persona(char_id: str, sim_id: str = "default"):
    world = load_world(sim_id)
    c = (world.get("characters") or {}).get(char_id)
    if not c:
        return {"ok": False, "error": "character not found"}
    from systems.personality_profile import read
    return {"ok": True, **read(c, world)}


@router.post("/characters/{char_id}/persona")
@command("persona.update", entities=lambda a: [("characters", a["char_id"])])
def update_persona(char_id: str, payload: dict, sim_id: str = "default"):
    from systems.personality_profile import update
    with world_lock():
        world = load_world(sim_id)
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            return {"ok": False, "error": "character not found"}
        out = update(c, world, payload or {}, why=(payload or {}).get("why") or "set by hand")
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[char_id])
        save_world(sim_id, world)
    return {"ok": True, **out}


@router.post("/characters/{char_id}/topics")
@command("topics.update", entities=lambda a: [("characters", a["char_id"])])
def update_topics(char_id: str, payload: dict, sim_id: str = "default"):
    """What they never talk about by choice (systems/topic_lists.py): {"exclude": "romance/sex"} or {"include": ...}."""
    from systems import topic_lists as TL
    with world_lock():
        world = load_world(sim_id)
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            return {"ok": False, "error": "character not found"}
        if payload.get("exclude"):
            TL.exclude(c, world, payload["exclude"])
        if payload.get("include"):
            TL.include(c, world, payload["include"])
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids=[char_id])
        save_world(sim_id, world)
        return {"ok": True, "excluded_topics": c.get("excluded_topics")}


@router.post("/characters/{char_id}/persona/prose")
@reads_world
def write_prose(char_id: str, sim_id: str = "default"):
    """Changes nothing: the text goes back to the editor, for the director to change and save."""
    from systems.character_summary import prose_messages
    from llm.llm_client import call_llm_safe
    from llm.llm_gate import run_llm_call, PRIORITY_NORMAL
    c = (load_world(sim_id).get("characters") or {}).get(char_id)
    if not c:
        return {"ok": False, "error": "character not found"}
    out = run_llm_call(call_llm_safe(prose_messages(c, load_world(sim_id)), char_id=char_id), priority=PRIORITY_NORMAL)
    text = out.get("text") if isinstance(out, dict) and not out.get("error") else out if isinstance(out, str) else None
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "error": "the model didn't answer -- try again"}
    return {"ok": True, "text": text.strip().strip('"')}
