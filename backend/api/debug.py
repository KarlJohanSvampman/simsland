"""
api/debug.py

Stateless developer debug endpoints. Never touch the live simulation.

GET  /debug          → serve debug.html
POST /debug/build-context      → run context builder on dummy entities
POST /debug/llm-test           → build context + call LLM
POST /debug/generate-schedule  → run schedule generator
POST /debug/plan-activity      → show activity phases for intention + props
GET  /debug/ollama_status      → is the Ollama server up and answering (the view page's status light)
"""

from systems.states import mind
import json
import time
import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from pathlib import Path


from core.commands import core_only

router = APIRouter(prefix="/debug", tags=["debug"])

# ─── Defaults ─────────────────────────────────────────────────────────────────

_WORLD_SKELETON: Dict[str, Any] = {
    "tick": 100,
    "calendar": {
        "weekday": "monday", "hour": 9, "minute": 0,
        "timestamp": 0,
    },
    "characters": {},
    "households": {},
    "homes": {},
    "vacant_homes": [],
    "events": [],
    "props": {},
    "buildings": {},
    "rooms": {},
    "conversations": {},
    "conflicts": {},
    "social_contracts": {},
    "news_feed": [],
    "environment": {"cost_of_living_index": 1.0, "tax_rate": 0.2},
    "market": {},
    "mail": {},
    "mailboxes": {},
    "services": {},
    "businesses": {},
}

_CHAR_SKELETON: Dict[str, Any] = {
    "id": "debug_char",
    "name": "Debug Sim",
    "age": 28,
    "traits": [],
    "occupation": "none",
    "hourly_wage": 15.0,
    "emotion": "neutral",
    "energy": 80,
    "stress": 20,
    "wealth": 500.0,
    "body": {"hunger": 20, "hydration": 80, "bladder": 10, "bowels": 5,
             "fatigue": 20, "sleep_debt": 0, "hygiene": 85, "odor": 5,
             "mouth_hygiene": 90, "recent_intake": 30,
             "stomach_discomfort": 0, "sickness": 0},
    "lt_needs": {},
    "relationships": {},
    "beliefs": {},
    "memories": [],
    "grievances": [],
    "social_contract_ids": [],
    "cold_shoulder_towards": [],
    "_confrontation_emitted": [],
    "recent_behavior_tags": [],
    "active_intentions": [],
    "persistent_desires": [],
    "phone_notifications": [],
    "narratives": [],
    "self_model": {},
    "social_models": {},
    "schedule": {},
    "active_schedule_block": None,
    "current_intention": None,
    "household_id": None,
    "building_id": None,
    "room_id": None,
    "perception": {"visible_props": [], "visible_people": []},
    "attention": {"salience": {}},
    "activity_queue": [],
    "suspended_hobby_sessions": [],
}


def _build_world(patch: dict) -> dict:
    world = {**_WORLD_SKELETON, "calendar": {**_WORLD_SKELETON["calendar"]}}
    world["calendar"]["timestamp"] = time.time()
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(world.get(k), dict):
            world[k] = {**world[k], **v}
        else:
            world[k] = v
    return world


def _build_char(patch: dict) -> dict:
    c = {**_CHAR_SKELETON}
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(c.get(k), dict):
            c[k] = {**c[k], **v}
        else:
            c[k] = v
    return c


# ─── Request models ────────────────────────────────────────────────────────────

class CharWorldReq(BaseModel):
    character: Dict[str, Any] = {}
    world: Dict[str, Any] = {}


class ResolveTargetReq(BaseModel):
    character: Dict[str, Any] = {}
    world: Dict[str, Any] = {}
    action_type: str
    description: str


class LLMTestReq(BaseModel):
    character: Dict[str, Any] = {}
    world: Dict[str, Any] = {}
    system_prompt_override: Optional[str] = None
    use_cache: bool = False
    # Route through llm/llm_gate.py's shared OLLAMA_MAX_CONCURRENCY semaphore
    # so debug calls compete fairly with the live sim's own think() calls
    # instead of sneaking in an extra unaccounted-for concurrent request.
    use_gate: bool = True


class LLMSendReq(BaseModel):
    char_id: str
    system_prompt: str
    user_prompt: str
    use_cache: bool = False


class ScheduleReq(BaseModel):
    character: Dict[str, Any] = {}
    household: Optional[Dict[str, Any]] = None
    world: Dict[str, Any] = {}


class ActivityPlanReq(BaseModel):
    intention_type: str = "relax"
    character: Dict[str, Any] = {}
    props: Dict[str, Any] = {}
    world: Dict[str, Any] = {}


# ─── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/architecture")
@core_only
def architecture_page():
    path = Path(__file__).parent.parent / "frontend" / "architecture.html"
    if path.exists():
        return FileResponse(path)
    return JSONResponse({"error": "architecture.html not found"}, status_code=404)


@router.get("/events")
@core_only
def events_stats_ep():
    from core.event_bus import stats
    return stats()


@router.get("")
@router.get("/")
@core_only
def debug_page():
    path = Path(__file__).parent.parent / "frontend" / "debug.html"
    if path.exists():
        return FileResponse(path)
    return JSONResponse({"error": "debug.html not found"}, status_code=404)


@router.post("/build-context")
@core_only
def build_context_ep(req: CharWorldReq):
    from brain.context_builder import build_context
    from systems.schema_defaults import ensure_world_defaults

    world = _build_world(req.world)
    c = _build_char(req.character)
    ensure_world_defaults(world)
    world["characters"][c["id"]] = c

    errors: Dict[str, str] = {}
    context: Dict[str, Any] = {}
    try:
        context = build_context(c, world)
    except Exception as e:
        errors["build_context"] = f"{type(e).__name__}: {e}"
        _partial_context(c, world, context, errors)

    return {"context": context, "errors": errors}


@router.post("/resolve-target")
@core_only
def resolve_target_ep(req: ResolveTargetReq):
    """Deterministic, LLM-free — the verification + threshold-tuning tool
    for brain/action_resolver.py."""
    from brain.action_resolver import resolve_target
    from brain.context_builder import build_available_actions
    from systems.schema_defaults import ensure_world_defaults

    world = _build_world(req.world)
    c = _build_char(req.character)
    ensure_world_defaults(world)
    world["characters"][c["id"]] = c

    available_actions = build_available_actions(c, world)
    result = resolve_target(c, world, req.action_type, req.description, available_actions)
    return {"result": result, "available_actions": available_actions}


def _partial_context(c, world, out, errors):
    from brain.context_builder import (
        build_relationship_context, build_grievance_context,
        build_conflict_context, build_social_context,
        build_available_actions, build_intentions,
        build_memory_context, build_body_context,
    )
    sections = [
        ("identity",          lambda: {"name": c.get("name"), "traits": c.get("traits")}),
        ("internal_state",    lambda: {"emotion": mind(c), "energy": c.get("energy")}),
        ("relationships",     lambda: build_relationship_context(c, world)),
        ("grievances",        lambda: build_grievance_context(c, world)),
        ("active_conflict",   lambda: build_conflict_context(c, world)),
        ("social",            lambda: build_social_context(c, world)),
        ("available_actions", lambda: build_available_actions(c, world)),
        ("active_intentions", lambda: build_intentions(c)),
        ("memories",          lambda: build_memory_context(c)),
        ("body_state",        lambda: build_body_context(c)),
    ]
    for name, fn in sections:
        if name not in out:
            try:
                out[name] = fn()
            except Exception as e:
                errors[name] = f"{type(e).__name__}: {e}"


@router.post("/llm-test")
@core_only
async def llm_test_ep(req: LLMTestReq):
    from brain.context_builder import build_context
    from brain.llm_brain import build_system_prompt, build_prompt, validate_response
    from llm.llm_client import call_llm
    from llm.llm_gate import run_llm_call_async
    from systems.schema_defaults import ensure_world_defaults

    world = _build_world(req.world)
    c = _build_char(req.character)
    ensure_world_defaults(world)
    world["characters"][c["id"]] = c

    ctx_errors: Dict[str, str] = {}
    context: Dict[str, Any] = {}
    try:
        context = build_context(c, world)
    except Exception as e:
        ctx_errors["build_context"] = f"{type(e).__name__}: {e}"
        _partial_context(c, world, context, ctx_errors)

    # Use the real prompt-assembly path (brain/llm_brain.py::build_prompt/
    # build_system_prompt) — this used to be a bare json.dumps(context)
    # here, then later a stale reference to the old static SYSTEM_PROMPT
    # constant, both of which meant this debug tool never actually
    # exercised the same prompt shape the live sim sends via think().
    system_prompt = req.system_prompt_override or build_system_prompt(
        context.get("available_actions", {})
    )
    try:
        user_prompt = build_prompt(context)
    except Exception as e:
        ctx_errors["build_prompt"] = f"{type(e).__name__}: {e}"
        user_prompt = json.dumps(context, indent=2, default=str)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user",   "content": user_prompt},
    ]

    t0 = time.time()
    raw_response: Any = None
    parse_error: Optional[str] = None
    parsed: Optional[Dict] = None
    valid = False

    try:
        call_coro = call_llm(messages, use_cache=req.use_cache, timeout=180.0)
        if req.use_gate:
            call_coro = run_llm_call_async(call_coro)
        raw_response = await asyncio.wait_for(call_coro, timeout=200)
        if isinstance(raw_response, dict):
            parsed = raw_response
        elif isinstance(raw_response, str):
            try:
                parsed = json.loads(raw_response)
            except Exception as pe:
                parse_error = str(pe)
        if parsed:
            valid = validate_response(parsed)
    except Exception as e:
        parse_error = f"{type(e).__name__}: {e}"

    elapsed = round(time.time() - t0, 2)

    return {
        "context":        context,
        "context_errors": ctx_errors,
        "system_prompt":  system_prompt,
        "user_prompt":    user_prompt,
        "raw_response":   raw_response,
        "parsed_action":  parsed,
        "parse_error":    parse_error,
        "valid":          valid,
        "elapsed_s":      elapsed,
    }


@router.post("/generate-schedule")
@core_only
def generate_schedule_ep(req: ScheduleReq):
    from systems.scheduling import generate_week_schedule
    from systems.schema_defaults import ensure_world_defaults

    world = _build_world(req.world)
    c = _build_char(req.character)
    ensure_world_defaults(world)

    if req.household:
        hid = req.household.get("id", "debug_household")
        req.household["id"] = hid
        req.household.setdefault("members", [c["id"]])
        req.household.setdefault("weekly_expenses", 950)
        world["households"][hid] = req.household
        c["household_id"] = hid

    world["characters"][c["id"]] = c

    errors: Dict[str, str] = {}
    schedule: Dict[str, Any] = {}
    try:
        schedule = generate_week_schedule(c, world)
    except Exception as e:
        errors["generate"] = f"{type(e).__name__}: {e}"

    return {"schedule": schedule, "character": c, "errors": errors}


@router.post("/plan-activity")
@core_only
def plan_activity_ep(req: ActivityPlanReq):
    from systems.activities import INTERACTION_ANIMATIONS
    from systems.schema_defaults import ensure_world_defaults

    world = _build_world(req.world)
    world["props"].update(req.props)
    c = _build_char(req.character)
    ensure_world_defaults(world)
    world["characters"][c["id"]] = c

    c["perception"]["visible_props"] = [
        {
            "id":           pid,
            "template":     p.get("template", pid),
            "tags":         p.get("tags", []),
            "interactions": p.get("interactions", []),
            "distance":     p.get("distance", 2.0),
        }
        for pid, p in req.props.items()
    ]

    errors: Dict[str, str] = {}

    prop_phases: List[Dict] = []
    for prop_id, prop in req.props.items():
        for interaction in prop.get("interactions", []):
            phases = INTERACTION_ANIMATIONS.get(interaction)
            if phases:
                prop_phases.append({
                    "prop_id":     prop_id,
                    "prop_tags":   prop.get("tags", []),
                    "interaction": interaction,
                    "phases": {
                        phase: (anim if isinstance(anim, list) else [anim])
                        for phase, anim in phases.items()
                    },
                })

    all_interactions = {
        interaction: {
            phase: (anim if isinstance(anim, list) else [anim])
            for phase, anim in phases.items()
        }
        for interaction, phases in INTERACTION_ANIMATIONS.items()
    }

    return {
        "intention_type":   req.intention_type,
        "prop_phases":      prop_phases,
        "all_interactions": all_interactions,
        "errors":           errors,
    }


# ─── LLM Prompt Log endpoints ─────────────────────────────────────────────────

@router.get("/prompt-log/{char_id}")
@core_only
def get_prompt_log_ep(char_id: str):
    """Return stored LLM prompt/response history for a character (newest first)."""
    from llm.llm_client import get_prompt_log
    return {"char_id": char_id, "entries": get_prompt_log(char_id)}


@router.delete("/prompt-log/{char_id}")
@core_only
def clear_prompt_log_ep(char_id: str):
    from llm.llm_client import clear_prompt_log
    clear_prompt_log(char_id)
    return {"ok": True}


@router.post("/prompt-send")
@core_only
async def prompt_send_ep(req: LLMSendReq):
    """
    Send a custom system+user prompt to the LLM on behalf of a character.
    Stores the result in that character's prompt log and returns the raw response.
    """
    from llm.llm_client import call_llm, log_prompt_entry
    from brain.llm_brain import validate_response

    messages = [
        {"role": "system", "content": req.system_prompt},
        {"role": "user",   "content": req.user_prompt},
    ]

    t0 = time.time()
    raw_response: Any = None
    parse_error: Optional[str] = None
    parsed: Optional[Dict] = None
    valid = False

    try:
        raw_response = await asyncio.wait_for(
            call_llm(messages, use_cache=req.use_cache, char_id=req.char_id),
            timeout=90,
        )
        if isinstance(raw_response, str):
            try:
                parsed = json.loads(raw_response)
            except Exception as pe:
                parse_error = str(pe)
        elif isinstance(raw_response, dict):
            parsed = raw_response
        if parsed:
            valid = validate_response(parsed)
    except Exception as e:
        parse_error = f"{type(e).__name__}: {e}"

    elapsed = round(time.time() - t0, 3)

    # Patch elapsed into the log entry that call_llm stored
    from llm.llm_client import _PROMPT_LOG
    log = _PROMPT_LOG.get(req.char_id)
    if log:
        log[0]["elapsed_s"] = elapsed

    return {
        "char_id":       req.char_id,
        "raw_response":  raw_response,
        "parsed_action": parsed,
        "parse_error":   parse_error,
        "valid":         valid,
        "elapsed_s":     elapsed,
    }


# ─── Ollama status (the view page's status light) ─────────────────────────────

_ollama_status_cache: Dict[str, Any] = {"at": 0.0, "value": None, "refreshing": False}
_OLLAMA_STATUS_TTL = 15.0      # seconds; every open page polls (every 10 s), the model services are asked at most this often
_ollama_status_lock = __import__("threading").Lock()


def _check_ollama_status():
    """Ask every model service now (llm/provider.py) -- all profiles at once -- and keep the answer."""
    from llm import provider
    names = provider.profile_names()
    if len(names) > 1:
        # several model profiles: the light shows the default one, coloured by the worst of them, and lists them all
        allst = provider.status_all()
        default = provider.default_name()
        out = dict(next((p for p in allst["profiles"] if p.get("profile") == default), allst["profiles"][0]))
        for k in ("characters", "max_concurrency"):
            out.pop(k, None)
        out["profiles"] = allst["profiles"]
        rank = {"up": 0, "degraded": 1, "down": 2}
        worst = max(allst["profiles"], key=lambda s: rank.get(s.get("state"), 2))
        if rank.get(worst.get("state"), 2) > rank.get(out.get("state"), 2):
            out["state"] = worst["state"]
            out["error"] = f"profile {worst['profile']!r}: {worst.get('error') or worst.get('state')}"
        out["provider_label"] = " + ".join(dict.fromkeys(s["provider_label"] for s in allst["profiles"]))
    else:
        out = provider.status()
    _ollama_status_cache.update(at=time.monotonic(), value=out)
    return out


def _refresh_ollama_status():
    try:
        _check_ollama_status()
    except Exception as exc:                              # noqa: BLE001
        print(f"[debug] ollama status: {exc!r}")
    finally:
        _ollama_status_cache["refreshing"] = False


@router.get("/ollama_status")
@core_only
def ollama_status_ep():
    """Is the model service this simulation decides with up and answering (Ollama, or an OpenAI-compatible API:
    llm/provider.py -- the route keeps its old name)? Read by the status light in the
    top-right corner of the view page (frontend/src/ollamaStatus.js).

    Asks Ollama for its installed models (GET /api/tags -- cheap, loads no model) and the models it holds in
    memory (GET /api/ps), with a short timeout -- every profile at once. The last answer is returned straight away
    and, once it is older than _OLLAMA_STATUS_TTL, a fresh check starts in the background (only the very first call
    waits for one): live 2026-11-28 the check took 3-8 s through the gateway while Ollama itself answered in 0.1 s,
    and the light, giving up at 8 s, showed red for a server that was up. Core-only because OLLAMA_BASE_URL /
    OLLAMA_MODEL are set on the core (docker-compose.yml), not on the gateway.

    state: "up"       -- answered, and the configured model is installed
           "degraded" -- answered, but the configured model is not among its models
           "down"     -- did not answer (refused, timed out, or an HTTP error)"""
    cached = _ollama_status_cache["value"]
    if cached is None:
        return _check_ollama_status()
    if time.monotonic() - _ollama_status_cache["at"] >= _OLLAMA_STATUS_TTL:
        with _ollama_status_lock:
            if not _ollama_status_cache["refreshing"]:
                _ollama_status_cache["refreshing"] = True
                __import__("threading").Thread(target=_refresh_ollama_status, daemon=True,
                                               name="ollama-status").start()
    return dict(cached, age_s=round(time.monotonic() - _ollama_status_cache["at"], 1))


@router.get("/home_stock/{char_id}")
@core_only
def home_stock_in_core(char_id: str, sim_id: str = "default"):
    """What the CORE's world holds for this character's home (the gateway replica can lag behind it): furniture stocking
    added, what's stored in the home's props, what's kept loose, bedrooms. A check for systems/home_stock.py."""
    from db import read_world
    with read_world(sim_id) as world:
        c = (world.get("characters") or {}).get(char_id)
        if not c:
            return JSONResponse({"error": f"no character '{char_id}'"}, status_code=404)
        hh = (world.get("households") or {}).get(c.get("household_id")) or {}
        homes = set(hh.get("building_ids") or []) | ({hh["home_id"]} if hh.get("home_id") else set())
        props = [p for p in world.get("props") or [] if p.get("building_id") in homes]
        chars = world.get("characters") or {}
        return {
            "household": hh.get("name"), "stocked_flag": hh.get("_home_stocked"), "no_room": hh.get("_home_stock_no_room"),
            "added_furniture": [p.get("template") for p in props if p.get("added_by") == "home_stock"],
            "stored": {f"{p.get('template')}": len(p.get("items") or []) for p in props if p.get("items")},
            "stocked_items_in_storage": sum(1 for p in props for i in p.get("items") or [] if i.get("home_stock")),
            "kept_loose": sum(1 for i in (world.get("placed_items") or {}).values()
                              if i.get("kept_here") and i.get("building_id") in homes),
            "toothbrushes": [i.get("owner_id") for p in props for i in p.get("items") or []
                             if i.get("template_id") == "toothbrush"]
                            + [i.get("owner_id") for i in (world.get("placed_items") or {}).values()
                               if i.get("template_id") == "toothbrush" and i.get("building_id") in homes],
            "bedrooms": {chars[m].get("name"): chars[m].get("bedroom_id") for m in hh.get("members") or [] if m in chars},
            "tick": world.get("tick"),
        }
