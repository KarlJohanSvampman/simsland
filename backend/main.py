"""
main.py — FastAPI entry point

Key changes vs. original:
  - Per-client viewport: WS clients send {"type":"viewport","cx":X,"cy":Y,"zoom":Z}
    messages; each connection gets a snapshot filtered to their own view.
  - Delta broadcasting: only changed characters/props are sent each tick;
    clients receive a full snapshot on first connect, then patches.
  - World is loaded once at startup and kept in the Redis cache; load_world()
    in the tick loop hits the cache almost exclusively.
  - Every character's LLM decision runs in-process, inside tick()'s own
    agent pool (sim_loop.py) — there used to also be a separate `sim-worker`
    container re-running the same decisions a second time via a Redis
    queue, unsynchronized with this process's world-mutation lock; it was
    removed (redundant LLM cost, and a second silent data-loss path).
"""

import asyncio, contextlib, os, json, traceback, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from core.cache import set_world_cache
from db import load_world, save_world, init_db, update_world_tick, world_lock, _world_lock, _STATIC_WORLD_KEYS
from sim_loop import tick, collect_dirty
from api.view import get_view, in_view, RESPONDER_FADE_TICKS
# core.definitions (not api.editor's own separate, uncached duplicate of
# the same name) — this is the one with the process-local cache that
# api/editor.py's save_definitions() actually invalidates on edit, so the
# tick loop and every API route agree on the same fresh-vs-stale state.
from core.definitions import load_definitions
from api.editor import save_definitions
from systems.economy import household_economy
from systems.schema_defaults import ensure_world_defaults, ensure_world_defaults_if_due
from api.assets  import router as assets_router
from api.editor  import router as editor_router
from api.props   import router as props_router
from api.meshbank  import router as meshbank_router
from api.clothing_fitter import router as clothing_fitter_router
from api.animbank  import router as animbank_router
from api.view      import router as view_router
from api.debug     import router as debug_router
from api.household import router as household_router
from api.admin     import router as admin_router
from api.behaviour import router as behaviour_router
from api.conversation_admin import router as conversation_admin_router
from api.social_sandbox import router as social_sandbox_router
from api.events    import router as events_router
from api.overview  import router as overview_router
from api.finances  import router as finances_router
from api.persona   import router as persona_router
from api.debug_panels import router as debug_panels_router
from api.debug_draw import router as debug_draw_router
from api.watch_values import router as watch_values_router
from api.llm_debug import router as llm_debug_router
from api.prompt_templates import router as prompt_templates_router
from api.memory_trace import router as memory_trace_router
from api.conversation_trace import router as conversation_trace_router
from api.ws_debug import router as ws_debug_router
from api.social import router as social_router
from api.dialogue_feedback import router as dialogue_feedback_router
from api.personal_rules import router as personal_rules_router
from api.mind_review import router as mind_review_router
from api.directors_cut import router as directors_cut_router
from api.cpl import router as cpl_router
from api.dependents import router as dependents_router
from api.director  import router as director_router
from api.middleware_bridge import router as middleware_bridge_router

from core.commands import command, core_only

app = FastAPI(title="Simsland")
app.add_middleware(
    CORSMiddleware,
    # localhost:5174 is the local `npm run dev` viewer (.claude/launch.json's
    # "viewer-dev" config) -- used for testing pages like operator_view.html
    # against this backend directly, without the nginx-built frontend
    # container. Plain WebSocket connections (main.js's ws://.../ws) aren't
    # subject to CORS, but director.py's fetch() calls from operator_view.js
    # are, so this needs to be here for the Director Panel to work in dev.
    allow_origins=["http://localhost:3000", "http://localhost:5174"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/resources", StaticFiles(directory="/resources"), name="resources")

app.include_router(view_router)
app.include_router(assets_router, prefix="/api")
app.include_router(props_router,  prefix="/api")
app.include_router(meshbank_router, prefix="/api")
app.include_router(clothing_fitter_router, prefix="/api")
app.include_router(animbank_router,  prefix="/api")
app.include_router(editor_router,   prefix="/api/editor")
app.include_router(debug_router)
app.include_router(household_router, prefix="/api")
app.include_router(admin_router)
app.include_router(behaviour_router)
app.include_router(conversation_admin_router)
app.include_router(social_sandbox_router)
app.include_router(events_router, prefix="/api")
app.include_router(overview_router, prefix="/api")
app.include_router(finances_router, prefix="/api")
app.include_router(persona_router, prefix="/api")
app.include_router(debug_panels_router)
app.include_router(debug_draw_router)
app.include_router(watch_values_router)
app.include_router(llm_debug_router)
app.include_router(prompt_templates_router)
app.include_router(memory_trace_router)
app.include_router(conversation_trace_router)
app.include_router(ws_debug_router)
app.include_router(social_router)
app.include_router(dialogue_feedback_router)
app.include_router(personal_rules_router)
app.include_router(mind_review_router)
app.include_router(directors_cut_router)
app.include_router(cpl_router)
app.include_router(dependents_router, prefix="/api")
app.include_router(director_router)
app.include_router(middleware_bridge_router)

frontend_dir = Path(__file__).parent / "frontend"
if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")

SIM_ID = "default"

# =========================================================
# ROLES (core/commands.py, core/replication.py)
#   all   one process does everything (development, the test suites)
#   core  the simulation: the tick, the command consumer, the replica publisher. Its HTTP server
#         serves only the routes marked @core_only -- the ones that read state that exists nowhere
#         but in this process -- plus /healthz.
#   api   the gateway: every public route, the websocket, a read replica of the world. A @core_only
#         route is forwarded to the core over HTTP (below); everything else is served here.
# =========================================================
from core import commands as _commands

CORE_URL = os.getenv("CORE_URL", "http://backend:8000")

@app.get("/healthz")
def healthz():
    from core import replication, world_state
    if _commands.ROLE == "api":
        feed = replication.current_feed
        if feed is None or not feed.ready.is_set():
            from fastapi import HTTPException
            raise HTTPException(status_code=503, detail="the world replica has not synced yet")
        return {"ok": True, "role": "api", "tick": feed.stats.get("last_tick"), "resyncs": feed.stats["resyncs"]}
    entry = world_state._residents.get(SIM_ID)
    return {"ok": True, "role": _commands.ROLE, "tick": entry.world.get("tick") if entry else None}


_HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
               "proxy-authenticate", "content-length", "content-encoding", "host"}
_core_client = None
_core_only_routes = None


def _core_only_route(scope):
    """The @core_only route (if any) this request would be handled by."""
    global _core_only_routes
    from starlette.routing import Match
    if _core_only_routes is None:
        _core_only_routes = [r for r in app.router.routes if getattr(getattr(r, "endpoint", None), "__core_only__", False)]
    for route in _core_only_routes:
        if route.matches(scope)[0] == Match.FULL:
            return route
    return None


if _commands.ROLE == "api":
    @app.middleware("http")
    async def forward_core_only(request, call_next):
        """A route that needs the core's in-process state is answered by the core itself: this process
        relays the request over HTTP (method, path, query, body) and returns the core's response."""
        if _core_only_route(request.scope) is None:
            return await call_next(request)
        global _core_client
        import httpx
        if _core_client is None:
            _core_client = httpx.AsyncClient(timeout=300.0)
        url = CORE_URL + request.url.path + (("?" + request.url.query) if request.url.query else "")
        headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP}
        try:
            upstream = await _core_client.request(request.method, url, content=await request.body(), headers=headers)
        except httpx.HTTPError as exc:
            return Response(content=json.dumps({"detail": f"the simulation core did not answer: {exc!r}"}),
                            status_code=503, media_type="application/json")
        out = {k: v for k, v in upstream.headers.items()
               if k.lower() not in _HOP_BY_HOP and not k.lower().startswith("access-control-")}
        return Response(content=upstream.content, status_code=upstream.status_code, headers=out)

# Too many reads waiting: turn new ones away at once rather than queue them. Live 2026-12-14 two open pages polled
# faster than the gateway answered, and the queue grew until every request -- the status lights' too -- waited 3-5
# minutes; one slow moment should stay a slow moment. Only GETs (a change someone asked for is never dropped), and
# not /resources (models and textures load once). The page retries a poll on its next round anyway.
MAX_READS_IN_FLIGHT = int(os.environ.get("MAX_READS_IN_FLIGHT", "24"))
_reads_in_flight = 0


@app.middleware("http")
async def shed_excess_reads(request, call_next):
    global _reads_in_flight
    if request.method != "GET" or request.url.path.startswith("/resources") or request.url.path == "/healthz":
        return await call_next(request)
    if _reads_in_flight >= MAX_READS_IN_FLIGHT:
        return Response(content=json.dumps({"detail": "busy: too many requests waiting, try again shortly"}),
                        status_code=503, media_type="application/json", headers={"Retry-After": "2"})
    _reads_in_flight += 1
    try:
        return await call_next(request)
    finally:
        _reads_in_flight -= 1


# =========================================================
# CLIENT REGISTRY
# Each entry: {"ws": WebSocket, "cx": int, "cy": int,
#              "zoom": int, "needs_full": bool}
# =========================================================

_clients: list[dict] = []
_client_seq = 0


def _view_radius(zoom: int) -> int:
    # ~25-30% wider than the strict "what's visible at this zoom" figure --
    # slack so ordinary pan/zoom drift stays inside the already-loaded
    # window instead of immediately falling outside it (see the WS
    # handler's movement-threshold check above, which relies on this
    # margin existing). Kept in sync with api/view.py's copy of this table.
    # Tier 0 covers camera.zoom values below the old tier-1 floor -- with
    # no minZoom on OrbitControls a user could scroll out indefinitely while
    # the loaded window stayed capped at radius 32, leaving everything past
    # that ring unloaded (a black void) instead of streaming more in.
    #
    # Doubled from the original {55,32,20,12} table -- confirmed live that
    # a second, real building placed ~25 tiles from map origin never loaded
    # in the game viewer (visible in the Floorplan/World Editor, which
    # isn't viewport-gated) because the default zoom tier's radius was too
    # small to reach it even at the default camera center. Loading a wider
    # area by default is worth the larger per-connect payload for a
    # single-player-scale sim.
    return {0: 110, 1: 64, 2: 40, 3: 24}.get(zoom, 40)


def _untracked(fn):
    """A read-only view of the world built for a client: reading it touches nothing (core/world_view.py)."""
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        from core import world_view
        with world_view.untracked():
            return fn(*a, **k)
    return run


@_untracked
def _in_place():
    """On a gateway the replica world only changes on the event-loop thread (replica_loop: pump, then broadcast), so a
    broadcast or a websocket message handled there can read it in place. load_world() otherwise renders and parses a
    full copy -- live 2026-11-28 that took 2-4 s, on the event loop, for every client that needed a snapshot: pages
    reconnecting every 8 s each queued another, the gateway stopped answering anything, and the map never loaded."""
    from core import world_state
    return world_state.hold() if world_state.REPLICA_MODE else contextlib.nullcontext()


def _build_full_snapshot(world, definitions, cx, cy, zoom, selected_id=None):
    """Full world slice for a given viewport — sent on first connect. Everyone but the selected character light."""
    radius = _view_radius(zoom)
    with _in_place():
        return get_view(sim_id=SIM_ID, cx=cx, cy=cy, zoom=zoom, light_except=selected_id)


def _character_patches(world: dict, visible_chars: dict, selected_id, sent: dict) -> dict:
    """Turn the visible dirty characters into what THIS client still needs.

    A character the client has never been sent goes whole. After that only the top-level keys
    whose value changed since what this client last got are sent -- for the character the client
    has selected the rarely-changing "cold" keys are re-checked every tick too, so the Inspector
    never lags, as {"__patch__": True, <key>: value, ...,
    "__deleted__": [keys]}; a character with nothing new is skipped entirely. A whole character
    is ~90 KB; a patch is usually a few hundred bytes. See core/entity_versions.py.
    """
    from core import entity_versions as ev
    tick = world.get("tick", 0)
    out = {}
    for cid, c in visible_chars.items():
        have = sent.get(cid)
        digests = ev.char_digests(c, tick, fresh_cold=(cid == selected_id))
        from core.client_view import HEAVY_KEYS
        light = cid != selected_id                    # inspector-only fields: for the selected character only
        if have is None:
            # conversation_log goes as summaries: the full transcript is fetched when its modal opens (core/client_view.py)
            from core.client_view import client_character
            out[cid] = client_character(c, _NOT_SENT_CHAR_KEYS, light=light)
            sent[cid] = {k: d for k, d in digests.items() if not (light and k in HEAVY_KEYS)}
            continue
        changed = [k for k, d in digests.items() if have.get(k) != d and k not in _NOT_SENT_CHAR_KEYS
                   and not (light and k in HEAVY_KEYS)]
        deleted = [k for k in have if k not in digests]
        if not changed and not deleted:
            continue
        patch = {"__patch__": True}
        from core.client_view import client_value
        for k in changed:
            patch[k] = client_value(k, c[k])
        if deleted:
            patch["__deleted__"] = deleted
        out[cid] = patch
        sent[cid] = digests
    return out


@_untracked
def _build_delta(world: dict, dirty: dict, cx: int, cy: int, zoom: int,
                 selected_id: str | None = None, sent: dict | None = None) -> dict | None:
    """
    Filter the dirty entities to only what falls within this client's viewport.
    Returns None if nothing in the delta is visible to this client.

    Confirmed live bug (player report: a followed character's position and
    Inspector state going stale -- "in totally different positions" --
    until a manual page refresh): the viewport filter below is exactly
    right for the 3D scene (no reason to update meshes nobody can see), but
    it silently starved whoever the CLIENT has selected in the Inspector
    too, the moment that character walked outside whatever area the camera
    happened to be centered on -- nothing ever marked it stale, their last
    known state just froze in place, unrelated to whether the character
    was actually still doing anything. `selected_id` (set via the client's
    own {"type":"select",...} WS message -- main.py's ws_endpoint) is
    force-included below regardless of camera position, same as if they
    were always in view.
    """
    radius = _view_radius(zoom)

    visible_chars = {
        cid: c for cid, c in dirty["chars"].items()
        if not c.get("is_workplace_npc")      # no position; would otherwise sit at the origin
        and in_view(c.get("x", 0), c.get("y", 0), cx, cy, radius)
    }
    if selected_id and selected_id in dirty["chars"] and selected_id not in visible_chars:
        visible_chars[selected_id] = dirty["chars"][selected_id]
    if sent is not None:
        visible_chars = _character_patches(world, visible_chars, selected_id, sent)
    visible_props = {
        pid: p for pid, p in dirty["props"].items()
        if in_view(p.get("x", 0), p.get("y", 0), cx, cy, radius)
    }
    visible_placed_items = {
        iid: i for iid, i in dirty["placed_items"].items()
        if i is None or in_view(i.get("x", 0), i.get("y", 0), cx, cy, radius)          # None: it's gone
    }
    visible_world_objects = {
        oid: o for oid, o in dirty["world_objects"].items()
        if in_view(o.get("x", 0), o.get("y", 0), cx, cy, radius)
    }

    # Responders (police/medical/fire) aren't dirty-tracked like the entity
    # types above -- there are only ever a handful active at once, so this
    # recomputes the current visible set fresh every tick from world state
    # directly (see api/view.py::get_view()'s identical filter for the
    # initial-connect snapshot) rather than wiring a new producer-side
    # dirty-marking call into every emergency.py call site that creates or
    # resolves one. Sent as the full current list, not a sparse delta, so
    # the frontend can just replace its tracked set wholesale each time.
    visible_responders = [
        r for r in world.get("responders", [])
        if (
            r.get("status") == "en_route"
            or (world.get("tick", 0) - r.get("arrival_tick", 0)) <= RESPONDER_FADE_TICKS
        )
        and in_view(r.get("location", {}).get("x", 0), r.get("location", {}).get("y", 0), cx, cy, radius)
    ]

    if (not visible_chars and not visible_props and not visible_placed_items
            and not visible_world_objects and not visible_responders):
        return None

    return {
        "type":          "delta",
        "characters":    visible_chars,
        "props":         visible_props,
        "placed_items":  visible_placed_items,
        "world_objects": visible_world_objects,
        "responders":    visible_responders,
        # current world tick -- see api/view.py::get_view()'s matching
        # field, both feed main.js's _worldState.tick.
        "tick":       world.get("tick", 0),
    }


# =========================================================
# MAIN LOOP
# =========================================================

# Dedicated executor for tick() — kept separate from asyncio's shared
# default executor (which anyio/Starlette may also draw from for sync
# route handlers) so a long-running tick can never starve HTTP requests
# of a worker thread.
_tick_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tick")

_resynced_clock_this_process = False


def _maybe_resync_clock_to_real_time(world):
    """Per the user's explicit ask: at 1x speed, the in-game clock is
    conceptually supposed to track real time -- but sim_time
    (sim_loop.py::advance_calendar()) only ever increments by a fixed
    TICK_RATE_SECONDS per tick, never resyncing to actual wall-clock time.
    Any time this process was stopped, restarted, or simply ticking
    slower than real-time (routine during active development), that gap
    silently accumulates forever -- confirmed live: the in-game clock had
    fallen 17 real days behind. Snap sim_time back to now, once, on this
    process's first tick, so a 1x-speed game's clock actually reads "now"
    again after a restart instead of resuming wherever it last left off.
    Only at 1x -- a deliberately sped-up (or slowed) simulation has
    already chosen to diverge from real time on purpose."""
    global _resynced_clock_this_process
    if _resynced_clock_this_process:
        from core.real_clock import keep_up
        if keep_up(world):
            _wake_sleepers_after_clock_jump(world)
        return
    _resynced_clock_this_process = True
    if max(1, min(50, world.get("time_scale", 1))) == 1:
        before = world.get("sim_time", time.time())
        # real time, plus the offset POST /admin/set_clock keeps (a sim set to daytime at night stays in daytime)
        # -- a clock that is a little ahead doesn't step back: it is slowed down instead (core/real_clock.py)
        real = time.time() + float(world.get("clock_offset_s") or 0.0)
        world["sim_time"] = before if 0 < before - real < CLOCK_JUMP_WAKES_SLEEPERS_AFTER else real
        if world["sim_time"] - before > CLOCK_JUMP_WAKES_SLEEPERS_AFTER:
            _wake_sleepers_after_clock_jump(world)


from core.real_clock import JUMP as CLOCK_JUMP_WAKES_SLEEPERS_AFTER   # seconds the clock may jump before mid-sleep characters are woken


def _wake_sleepers_after_clock_jump(world):
    """A sleep activity runs for a number of ticks, not until a time of day, so when the resync jumps the
    clock hours ahead (a restart after the sim fell behind real time) everyone mid-sleep kept sleeping
    through the afternoon. Wake those whose schedule, at the new time, does not say sleep."""
    from datetime import datetime
    from systems.occupancy import interrupt_activity
    from systems.scheduling import get_current_activity
    now = datetime.fromtimestamp(world["sim_time"])
    at_new_time = {"calendar": {"weekday": now.strftime("%A"), "hour": now.hour, "minute": now.minute}}
    for c in world.get("characters", {}).values():
        if (c.get("activity") or {}).get("type") != "sleep":
            continue
        if get_current_activity(c, at_new_time) == "sleep":
            continue
        interrupt_activity(c, world, reason="the clock moved on to the day while they slept")


def _tick_world(world, sim_id):
    """One step. With SIM_PARTITIONS > 1 this process is one partition of several: it steps what it owns and trades
    patches and frames with the others (core/partitions.py, docs/step5b_plan.md)."""
    from core import partitions as _parts
    if _parts.SERVER_N > 1:
        _parts.server_node(world, sim_id).tick(tick)
    else:
        tick(world)


def _run_tick_and_persist(sim_id: str) -> tuple[dict, dict]:
    """Runs the whole load->tick->persist span for one tick, held under
    _world_lock end to end. Bundled into one function (rather than the
    load/tick/cache/save calls each individually hopping to the executor,
    as before) so the lock — which must cover the entire span, since
    tick() reads/mutates world throughout its run, not just once — is
    acquired and released on this executor's background thread, never on
    the main event-loop thread (threading.Lock.acquire() is a blocking
    call; calling it directly inside async def loop() would freeze all
    HTTP/WebSocket handling while waiting on a lock some API route holds).

    Bonus: today only tick() itself ran via run_in_executor — load_world()
    and update_world_tick() ran inline on the event loop. Bundling
    everything here moves all of it off that thread too.
    """
    from core import world_state
    _t_wait = time.perf_counter()
    from core import entity_locks
    if entity_locks.ENABLED:
        return _run_tick_entity_locked(sim_id, _t_wait)
    with _world_lock, world_state.hold():
        _t_held = time.perf_counter()
        _tick_watch["thread"] = threading.get_ident()
        _tick_watch["started"] = _t_held
        _tick_watch["reported"] = 0.0
        # The live world stays in memory between ticks (core/world_state.py): no per-tick load,
        # JSON round trip or database write. The idempotent ensure_* passes still run each tick.
        world = world_state.resident(sim_id)
        ensure_world_defaults_if_due(world)
        # Loaded fresh every tick (cheap on a cache hit) rather than once at loop() startup --
        # definitions.json edits via the Definitions editor otherwise never reach a running
        # simulation until restart, even though save_definitions() already invalidates the
        # read cache correctly on its end.
        defs = load_definitions(sim_id)
        if world.get("definitions") is not defs:
            world["definitions"] = defs
        from systems.schema_defaults import ensure_prop_template_fields
        from systems.electrical import ensure_power_outlets
        from systems.vehicles import ensure_vehicle_fields
        from systems.market import init_market_catalog
        ensure_prop_template_fields(world, defs)
        ensure_power_outlets(world, defs)
        ensure_vehicle_fields(world, defs)
        init_market_catalog(world)

        _maybe_resync_clock_to_real_time(world)
        _t_ready = time.perf_counter()

        from core import tick_state
        from systems.directors_cut import is_stopped
        if not is_stopped(world):          # "STOP!" (Director Mode): time stands still until "Action!"
            tick_state.enter()
            try:
                _tick_world(world, sim_id)
            finally:
                tick_state.leave()
        _t_ticked = time.perf_counter()

        # Collect what changed this tick -- must happen before anything serialises the world,
        # since it pops world["_dirty"] (raw Python sets, not JSON-serialisable) out of the tree.
        dirty = collect_dirty(world)

        # Gateway replicas (core/replication.py): a no-op unless one is connected.
        from core import replication
        from core import partitions as _parts
        if _parts.is_core():                       # partition 0 holds everyone's entities: it feeds the gateways
            replication.publisher.publish(sim_id, world, dirty)

        _t_persist = time.perf_counter()
        # Durable persistence is write-behind: every PERSIST_EVERY_TICKS ticks the world is
        # serialised here (under the lock) and a background thread writes it to Postgres.
        world_state.after_tick(sim_id, world)
        _t_end = time.perf_counter()
        _tick_watch["started"] = None
        _tick_timing.update(tick=world.get("tick"), wait_s=_t_held - _t_wait, prepare_s=_t_ready - _t_held,
                            step_s=_t_ticked - _t_ready, publish_s=_t_persist - _t_ticked, persist_s=_t_end - _t_persist)
        if _t_end - _t_held > SLOW_TICK_LOG_SECONDS:
            print(f"[tick] tick {world['tick']} held the world lock {_t_end - _t_held:.1f}s "
                  f"(waited {_t_held - _t_wait:.1f}s for it; tick {_t_persist - _t_held:.1f}s, "
                  f"persist {_t_end - _t_persist:.1f}s)", flush=True)

    return world, dirty


def _prepare_world(world, sim_id):
    ensure_world_defaults_if_due(world)
    defs = load_definitions(sim_id)
    if world.get("definitions") is not defs:
        world["definitions"] = defs
    from systems.schema_defaults import ensure_prop_template_fields
    from systems.electrical import ensure_power_outlets
    from systems.vehicles import ensure_vehicle_fields
    from systems.market import init_market_catalog
    ensure_prop_template_fields(world, defs)
    ensure_power_outlets(world, defs)
    ensure_vehicle_fields(world, defs)
    init_market_catalog(world)
    _maybe_resync_clock_to_real_time(world)


def _run_tick_entity_locked(sim_id, t_wait):
    """ENTITY_LOCKS=on (core/entity_locks.py): the step runs with the world SHARED -- every entity it reaches is locked
    for the rest of the step, so a declared command on other entities runs meanwhile; then, with the world EXCLUSIVE,
    what changed is published to gateways and handed to the write-behind (both read the whole world)."""
    from core import world_state, entity_locks, tick_state, replication
    from systems.directors_cut import is_stopped
    with entity_locks.tick_unit():
        t_held = time.perf_counter()
        _tick_watch["thread"] = threading.get_ident()
        _tick_watch["started"] = t_held
        _tick_watch["reported"] = 0.0
        world = world_state.resident(sim_id)
        _prepare_world(world, sim_id)
        if not is_stopped(world):
            tick_state.enter()
            try:
                _tick_world(world, sim_id)
            finally:
                tick_state.leave()
    with _world_lock, world_state.hold():
        t_persist = time.perf_counter()
        dirty = collect_dirty(world)
        from core import partitions as _parts
        if _parts.is_core():                       # partition 0 holds everyone's entities: it feeds the gateways
            replication.publisher.publish(sim_id, world, dirty)
        world_state.after_tick(sim_id, world)
        t_end = time.perf_counter()
    _tick_watch["started"] = None
    _tick_timing.update(tick=world.get("tick"), wait_s=t_held - t_wait, prepare_s=0.0, step_s=t_persist - t_held,
                        publish_s=0.0, persist_s=t_end - t_persist)
    if t_end - t_held > SLOW_TICK_LOG_SECONDS:
        print(f"[tick] tick {world['tick']} took {t_end - t_held:.1f}s (waited {t_held - t_wait:.1f}s to start; "
              f"step {t_persist - t_held:.1f}s, publish+persist {t_end - t_persist:.1f}s)", flush=True)
    return world, dirty


SLOW_TICK_LOG_SECONDS = 2.0
_tick_watch = {"thread": None, "started": None, "reported": 0.0}

# Where each loop iteration's time went (GET /debug/loop_stats, frontend/ws_debug.html): waiting for the world lock,
# the ensure_* passes, the tick's own step, publishing to the gateways, persisting, broadcasting, sleeping.
import collections as _collections
_tick_timing = {}
_loop_stats = _collections.deque(maxlen=120)


def _tick_watchdog():
    """Logs the tick thread's stack whenever a tick has held the world lock longer than
    SLOW_TICK_LOG_SECONDS (once per 5s of that tick): the long holds are what turn API
    calls into "simulation busy" 503s, and a stack shows exactly what it is doing."""
    import sys
    while True:
        time.sleep(1.0)
        started, ident = _tick_watch.get("started"), _tick_watch.get("thread")
        if not started or not ident:
            continue
        held = time.perf_counter() - started
        if held < SLOW_TICK_LOG_SECONDS * 2 or held - _tick_watch.get("reported", 0.0) < 5.0:
            continue
        _tick_watch["reported"] = held
        frame = sys._current_frames().get(ident)
        if frame:
            stack = "".join(traceback.format_stack(frame)[-14:])
            print(f"[tick] still running after {held:.1f}s holding the world lock; tick thread is at:\n{stack}", flush=True)


# Keys of a character the client never uses -- server-side bookkeeping that would only add weight to every patch:
# what they've noticed (systems/spotted.py), where they last saw people, and the per-tick trackers.
_NOT_SENT_CHAR_KEYS = frozenset({"spotted", "last_seen", "_room_tile", "_door_checked", "_in_building", "_step", "_move_purpose",
                                 "_stuck_last_pos", "_daily_observations"})


HEALTH_EVERY_S = 5


def _feed_health(world):
    """How the feed is doing, carried on the websocket itself every HEALTH_EVERY_S (the WS light and ws_debug.html read
    it -- no polling of the gateway): how fast the sim is running, how fresh this gateway's copy of the world is, how
    long broadcasting takes, how many pages are connected."""
    import socket
    rows = list(_loop_stats)[-30:]
    out = {"gateway": socket.gethostname(), "clients": len(_clients), "tick": world.get("tick")}
    ticks = [(r["at"], r["tick"]) for r in rows if isinstance(r.get("tick"), (int, float))]
    if len(ticks) > 1 and ticks[-1][0] > ticks[0][0]:
        out["tps"] = round((ticks[-1][1] - ticks[0][1]) / (ticks[-1][0] - ticks[0][0]), 2)
    b = [r["broadcast_s"] for r in rows if isinstance(r.get("broadcast_s"), (int, float))]
    if b:
        out["broadcast_ms"] = {"avg": round(1000 * sum(b) / len(b)), "max": round(1000 * max(b))}
    try:
        from core import replication
        feed = replication.current_feed
        if feed is not None and feed.stats.get("last_frame_at"):
            out["replica_age_s"] = round(time.time() - feed.stats["last_frame_at"], 1)
    except Exception:                                    # noqa: BLE001
        pass
    return out


async def _broadcast(world, dirty):
    """Send each connected client its snapshot or delta for this tick.

    A client must never be left connected but forgotten: that is exactly "nothing updates until I refresh" (the
    socket stays open, so the page never reconnects, but nothing is sent to it any more). So:
      - building a client's update failing (a bug, bad data) is logged and that client gets a full snapshot next
        tick instead -- it stays subscribed;
      - sending failing (the client went away, or the socket is broken) closes the socket and drops the client, so a
        page that is still there reconnects (main.js does, after 2 s) and starts again from a snapshot."""
    dead = []
    health = None
    for client in _clients:
        ws   = client["ws"]
        cx   = client.get("cx", 0)
        cy   = client.get("cy", 0)
        zoom = client.get("zoom", 2)
        try:
            if client.get("needs_full"):
                payload = _build_full_snapshot(world, world.get("definitions"), cx, cy, zoom, client.get("selected_id"))
                payload["type"] = "snapshot"
                if client.get("has_defs"):
                    payload.pop("definitions", None)   # ~1 MB the page already has (it says so: "has_defs")
                # what this client now has of each character: the baseline later deltas
                # are patched against (core/entity_versions.py)
                from core import entity_versions as _ev
                sent = {
                    cid: _ev.char_digests(ch, world.get("tick", 0))
                    for cid, ch in (payload.get("characters") or {}).items()
                    if isinstance(ch, dict) and ch.get("id")
                }
            else:
                payload = _build_delta(world, dirty, cx, cy, zoom, client.get("selected_id"),
                                       sent=client.setdefault("sent", {}))
                sent = None
        except Exception:
            traceback.print_exc()
            client["needs_full"] = True          # try again from scratch next tick; keep the client
            continue
        if not payload:
            # nothing in view changed: still say the world is alive, so the page can tell a quiet world from a dead
            # connection (main.js reconnects after a few seconds of silence)
            payload = {"type": "heartbeat", "tick": world.get("tick", 0)}
        now = time.time()
        if now - client.get("health_at", 0) >= HEALTH_EVERY_S:
            payload["health"] = health if health is not None else (health := _feed_health(world))
            client["health_at"] = now
        try:
            text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
            await ws.send_text(text)
            client["msgs"] = client.get("msgs", 0) + 1
            client["bytes"] = client.get("bytes", 0) + len(text)
            client["last_type"] = payload.get("type") or "state"
            client["snapshots"] = client.get("snapshots", 0) + (payload.get("type") == "snapshot")
            client["last_sent_at"] = time.time()
            client["last_tick"] = payload.get("tick", world.get("tick"))
        except Exception as exc:
            print(f"[ws] dropping a client: sending failed ({exc!r})", flush=True)
            dead.append(client)
            continue
        if sent is not None:
            client["sent"] = sent
            client["needs_full"] = False

    for client in dead:
        if client in _clients:
            _clients.remove(client)
        try:
            await client["ws"].close()           # so the page notices and reconnects
        except Exception:
            pass


MIN_TICK_GAP_SECONDS = 0.02


async def loop():
    from core.tick_schedule import TICK_RATE_SECONDS

    world = {}  # only used for time_scale below; overwritten each iteration
                # on success, stays {} (-> default 1x) if the very first
                # tick throws before ever assigning it.

    while True:
        _t_start = time.perf_counter()
        try:
            _tick_timing.clear()
            world, dirty = await asyncio.get_event_loop().run_in_executor(
                _tick_executor, _run_tick_and_persist, SIM_ID
            )
            _t_ran = time.perf_counter()
            await _broadcast(world, dirty)
            _loop_stats.append(dict(_tick_timing, at=time.time(), run_s=_t_ran - _t_start,
                                    broadcast_s=time.perf_counter() - _t_ran))
        except Exception:
            # This loop is a single long-lived background task that nothing
            # supervises or restarts — an unhandled exception here (e.g. the
            # psycopg2 "connection cannot be re-entered recursively" crash
            # this guards against, now also fixed at the source by db.py's
            # _conn_lock) used to kill the task outright, silently freezing
            # the whole simulation *and* every client's WebSocket feed
            # (broadcast happens from inside this same loop) until the
            # backend was restarted. Log and keep ticking instead.
            traceback.print_exc()

        # Server-side time-scale control (see api/admin.py) -- ticks fire
        # more often in real time as time_scale increases, which is what
        # actually speeds up everything counted in ticks (activity
        # durations, need decay, calendar). movement.py counter-scales its
        # own per-tick distance so walking speed on screen stays constant.
        time_scale = max(1, min(50, world.get("time_scale", 1)))
        # Only what's left of the tick period: sleeping the whole period AFTER the tick's own work made every tick
        # period + work long -- live (2026-11-25) ~1.3 s a tick at 1x, the sim falling ever further behind real time.
        # A short minimum still lets the event loop serve requests between back-to-back ticks.
        _left = TICK_RATE_SECONDS / time_scale - (time.perf_counter() - _t_start)
        if _loop_stats:
            _loop_stats[-1]["sleep_s"] = max(MIN_TICK_GAP_SECONDS, _left)
        await asyncio.sleep(max(MIN_TICK_GAP_SECONDS, _left))


# =========================================================
# STARTUP
# =========================================================

@app.on_event("shutdown")
def shutdown_persist():
    """The world lives in memory (core/world_state.py): write it out before the process exits.
    A gateway holds only a copy of the core's world and never writes it."""
    from core import commands
    if commands.ROLE == "api":
        return
    try:
        from core import replication
        replication.publisher.release()
    except Exception:
        pass
    try:
        from core import world_state
        world_state.persist_now(SIM_ID)
    except Exception as exc:
        print(f"[shutdown] could not persist the world: {exc!r}")


async def replica_loop(feed):
    """Gateway: whenever the core's frames have been applied to this process's copy of the world,
    send the connected clients what changed (the core's own loop() does the same after a tick)."""
    from core import replication, world_state
    loop = asyncio.get_event_loop()
    counter = -1
    resyncs = 0
    while True:
        counter = await loop.run_in_executor(None, feed.wait_for_update, counter, 1.0)
        try:
            feed.pump()                       # applied here, on the event-loop thread: nothing changes the world mid-broadcast
            if not feed.ready.is_set():
                continue
            if feed.stats["resyncs"] != resyncs:
                resyncs = feed.stats["resyncs"]
                for client in _clients:
                    client["needs_full"] = True
            world = world_state.replica_entry(SIM_ID).world
            dirty = replication.collect_dirty(world, feed.take_dirty())
            _t_b = time.perf_counter()
            await _broadcast(world, dirty)
            _loop_stats.append({"at": time.time(), "tick": world.get("tick"), "broadcast_s": time.perf_counter() - _t_b,
                                "clients": len(_clients), "chars_changed": len(dirty.get("chars") or {})})
        except Exception:
            traceback.print_exc()


@app.on_event("startup")
async def startup():
    from core.memory_guard import start as _start_memory_guard
    _start_memory_guard()
    init_db()
    from core import commands
    if commands.ROLE == "api":
        # A gateway: no tick, no world of its own. It follows the core's world over Redis
        # (core/replication.py) and sends every mutation back as a command (core/commands.py).
        from core import replication
        feed = replication.Feed(SIM_ID, manual=True).start()
        app.state.feed = feed
        asyncio.create_task(replica_loop(feed))
        return
    # Answer commands from gateway processes (core/commands.py). A no-op cost when none exist. With partitions, the core
    # (partition 0) answers them; a change to another partition's entity travels to it as a patch (core/partitions.py).
    from core import partitions as _parts
    if _parts.is_core():
        commands.serve()
    threading.Thread(target=_tick_watchdog, name="tick-watchdog", daemon=True).start()
    asyncio.create_task(loop())


# =========================================================
# WEBSOCKET ENDPOINT
# Clients should send JSON messages to update their viewport:
#   {"type": "viewport", "cx": 12, "cy": 8, "zoom": 2}
# =========================================================

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    global _client_seq
    _client_seq += 1
    client = {"ws": ws, "cx": 0, "cy": 0, "zoom": 2, "needs_full": True, "selected_id": None,
              # for GET /debug/ws_status (frontend/ws_debug.html)
              "id": _client_seq, "connected_at": time.time(), "msgs": 0, "bytes": 0, "snapshots": 0,
              "last_type": None, "last_sent_at": None, "last_tick": None, "received": 0, "last_received_at": None}
    _clients.append(client)

    try:
        while True:
            raw = await ws.receive_text()
            client["received"] += 1
            client["last_received_at"] = time.time()
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            if msg.get("type") == "viewport":
                client["has_defs"] = bool(msg.get("has_defs"))      # a page that reconnects already has them
                new_cx   = int(msg.get("cx",   client["cx"]))
                new_cy   = int(msg.get("cy",   client["cy"]))
                new_zoom = int(msg.get("zoom", client["zoom"]))

                # A full resnapshot tears down and rebuilds every tile mesh
                # outside the new radius window in one synchronous swap (see
                # main.js::updateTiles()) -- visibly "popping" whatever was
                # just at the edge. Re-triggering that on *any* cx/cy change
                # at all (even a 1-tile drift) made this happen constantly
                # during normal pan/zoom. Only resync once the camera has
                # moved far enough that the old radius window would actually
                # be stale -- a real move still resyncs immediately, small
                # drift just keeps riding deltas against the still-valid
                # window instead.
                radius = _view_radius(client["zoom"])
                moved = (
                    abs(new_cx - client["cx"]) > radius // 3
                    or abs(new_cy - client["cy"]) > radius // 3
                    or new_zoom != client["zoom"]
                )
                if moved:
                    client["cx"]         = new_cx
                    client["cy"]         = new_cy
                    client["zoom"]       = new_zoom
                    client["needs_full"] = True

            elif msg.get("type") == "select":
                # See _build_delta()'s selected_id parameter: this is what
                # keeps the Inspector's character live once the camera has
                # moved on from wherever they physically are.
                selected_id = msg.get("character_id")
                client["selected_id"] = selected_id
                if selected_id:
                    with _in_place():                # see _in_place(): no copy of the world on the event loop
                        world = load_world(SIM_ID)
                        c = world.get("characters", {}).get(selected_id)
                        text = json.dumps({"type": "delta", "characters": {selected_id: c},
                                           "tick": world.get("tick", 0)}, default=str) if c else None
                    if text:
                        await ws.send_text(text)

    except WebSocketDisconnect:
        if client in _clients:
            _clients.remove(client)


# =========================================================
# REST ENDPOINTS
# =========================================================

@app.get("/")
def index():
    path = Path(__file__).parent / "frontend" / "index.html"
    return FileResponse(path) if path.exists() else {"ok": True, "message": "frontend not found"}


@app.get("/social_debug.html")
def social_debug_page():
    path = Path(__file__).parent / "frontend" / "social_debug.html"
    return FileResponse(path)


@app.get("/meshbank.html")
def meshbank_page():
    path = Path(__file__).parent / "frontend" / "meshbank.html"
    return FileResponse(path)


@app.get("/animbank.html")
def animbank_page():
    path = Path(__file__).parent / "frontend" / "animbank.html"
    return FileResponse(path)


@app.get("/admin.html")
def admin_page():
    path = Path(__file__).parent / "frontend" / "admin.html"
    return FileResponse(path)


@app.get("/api/state")
def state():
    # FastAPI's default jsonable_encoder() (used for any raw dict/list
    # return value) recursively type-checks every value in pure Python —
    # measured ~7.5s on this payload vs. ~1s for a plain json.dumps() of
    # the same data. World state is already JSON-safe (it round-trips
    # through Redis via json.dumps every tick), so encode it directly.
    return Response(
        content=json.dumps(load_world(SIM_ID)),
        media_type="application/json",
    )


@app.get("/api/household/{household_id}")
def household(household_id: str):
    world = load_world(SIM_ID)
    return household_economy(world, household_id) or {"error": "not found"}


@app.post("/api/config/environment")
@command("main.update_environment", entities=lambda a: [("key", "environment")])
def update_environment(payload: dict):
    with world_lock():
        world = load_world(SIM_ID)
        world.setdefault("environment", {}).update(payload)
        save_world(SIM_ID, world)
        return world["environment"]


@app.get("/api/llm/logs")
@core_only
def llm_logs():
    world = load_world(SIM_ID)
    return world.get("llm_logs", [])


@app.delete("/api/llm/logs")
@command("main.clear_llm_logs", entities=lambda a: [("key", "llm_logs")])
def clear_llm_logs():
    with world_lock():
        world = load_world(SIM_ID)
        world["llm_logs"] = []
        save_world(SIM_ID, world)
        return {"ok": True}


# The simulation core answers only the routes that need its in-process state (and /healthz).
# Done last, so it also covers the routes defined in this file after the routers were included.
if _commands.ROLE == "core":
    app.router.routes[:] = [r for r in app.router.routes
                            if getattr(getattr(r, "endpoint", None), "__core_only__", False)
                            or getattr(getattr(r, "endpoint", None), "__name__", "") == "healthz"]

