from systems.states import mind
import random

from llm.cognition_jobs import (
    queue_social_reflection
)

from llm.llm_gate import (
    run_llm_call,
    PRIORITY_BACKGROUND
)

from systems.social_models import (
    add_social_observation
)


# =========================================================
# ENSURE REFLECTIONS
# =========================================================

def ensure_reflections(c):

    c.setdefault(
        "pending_reflections",
        []
    )


# =========================================================
# SCHEDULE REFLECTION
# =========================================================

def schedule_reflection(

    c,

    reflection
):

    ensure_reflections(c)

    c[
        "pending_reflections"
    ].append(reflection)


# =========================================================
# PROCESS REFLECTIONS
# =========================================================

def process_reflections(

    c,

    world
):

    ensure_reflections(c)

    now = world["tick"]
    _collect_jobs(c, world)

    remaining = []

    for r in c[
        "pending_reflections"
    ]:

        if r[
            "scheduled_tick"
        ] > now:

            remaining.append(r)
            continue

        handle_reflection(

            c,

            world,

            r
        )

    c[
        "pending_reflections"
    ] = remaining

    if remaining:                       # the next one is handled when it is due (brain/agent_wake.py)
        from brain import agent_wake
        from core.clock import now_ts
        from core.tick_schedule import TICK_RATE_SECONDS
        agent_wake.wake_at(c, world, now_ts(world) + (min(r["scheduled_tick"] for r in remaining) - now) * TICK_RATE_SECONDS,
                           "reflection")
    if c.get("_reflection_jobs"):       # an answer being written: look again in a little while
        from brain import agent_wake
        from core.clock import now_ts
        agent_wake.wake_at(c, world, now_ts(world) + JOB_RECHECK_S, "reflection")


# =========================================================
# THE MODEL CALL, OFF THE TICK (live 2026-11-28: each reflection held the tick for ~3 s -- run_llm_call() on the tick
# gives up after 3 s, and a reflection takes 20+ s on the local model, so it stalled the whole simulation and then came
# to nothing). Now the request goes to systems/bg_llm with plain data, and the answer is applied when it's back.
# =========================================================

JOB_RECHECK_S = 20
JOB_MAX_AGE_TICKS = 2 * 3600


def _submit(job):
    from systems import bg_llm
    if job["kind"] == "learned":
        from systems.learned_about import write_learned as fn
    else:
        fn = write_social_reflection if job["kind"] == "social" else write_opinion
    bg_llm.submit(job["key"], fn, job["req"])


def _collect_jobs(c, world):
    jobs = c.get("_reflection_jobs") or []
    if not jobs:
        return
    from systems import bg_llm
    keep = []
    for job in jobs:
        if world.get("tick", 0) - job.get("tick", 0) > JOB_MAX_AGE_TICKS:
            continue
        _submit(job)                    # no-op while running; sent again after a restart
        ready, data = bg_llm.take(job["key"])
        if not ready:
            keep.append(job)
            continue
        try:
            if job["kind"] == "learned":
                from systems.learned_about import apply_learned
                apply_learned(c, world, job["req"], data)
            elif job["kind"] == "social":
                from llm.cognition_jobs import apply_social_interpretation
                apply_social_interpretation(c, job["target_id"], data, job.get("tick"))
            else:
                _apply_opinion(c, world, job["req"]["topic"], data)
        except Exception as exc:        # noqa: BLE001
            print(f"[reflection] applying {job['kind']}: {exc!r}")
    if keep:
        c["_reflection_jobs"] = keep
    else:
        c.pop("_reflection_jobs", None)


def _queue(c, world, kind, key_part, req, target_id=None):
    tick = world.get("tick", 0)
    job = {"key": f"refl:{c['id']}:{kind}:{key_part}:{tick}", "kind": kind, "req": req, "tick": tick,
           "target_id": target_id}
    c.setdefault("_reflection_jobs", []).append(job)
    del c["_reflection_jobs"][:-8]
    _submit(job)


def queue_job(c, world, kind, key_part, req, target_id=None):
    """Queue a model call for c from outside this module, and make sure c looks for the answer (brain/agent_wake.py)."""
    _queue(c, world, kind, key_part, req, target_id=target_id)
    from brain import agent_wake
    from core.clock import now_ts
    agent_wake.wake_at(c, world, now_ts(world) + JOB_RECHECK_S, "reflection")


def _person(c):
    return {"id": c.get("id"), "name": c.get("name"), "traits": list(c.get("traits") or []), "emotion": mind(c),
            "values": c.get("values")}


def write_social_reflection(req):
    """Blocking; on a bg_llm worker, with plain data only."""
    from llm.social_interpretation import generate_social_interpretation
    observer = dict(req["observer"], llm_session={"history": []})
    out = run_llm_call(generate_social_interpretation(observer, req["target"], req["context"]),
                       priority=PRIORITY_BACKGROUND)
    return out if isinstance(out, dict) and not out.get("error") else None


def write_opinion(req):
    """Blocking; on a bg_llm worker, with plain data only."""
    from llm.opinion_formation import generate_opinion
    out = run_llm_call(generate_opinion(req["person"], req["topic"], req["context"], {}, {"history": []}),
                       priority=PRIORITY_BACKGROUND)
    return out if isinstance(out, dict) and not out.get("error") else None


def _apply_opinion(c, world, topic, result):
    from brain.opinions import update_opinion, get_current_opinion
    if not result or get_current_opinion(c, topic) is not None:
        return
    update_opinion(
        c, topic,
        result.get("stance", 0), result.get("confidence", 0.3),
        result.get("reasoning", ""), result.get("relevant_values", []),
        world.get("tick", 0),
    )

# =========================================================
# HANDLE REFLECTION
# =========================================================

def handle_reflection(

    c,

    world,

    reflection
):

    # "type" already existed on scheduled reflection dicts (set by every
    # caller, e.g. action_router.py::apply_speech's "conversation" kind)
    # but was never actually branched on until form_opinion -- default
    # preserves the original always-social-reflection behavior exactly.
    if reflection.get("type") == "form_opinion":
        _handle_opinion_reflection(c, world, reflection)
        return

    target_id = reflection.get(
        "target_id"
    )

    if not target_id:
        return

    target = world[
        "characters"
    ].get(
        target_id
    )

    if not target:
        return

    observations = reflection.get(
        "observations",
        []
    )

    # =====================================================
    # EMOTIONAL FILTERING
    # =====================================================

    emotion = c.get(
        "emotion"
    )

    if emotion == "angry":

        observations.append({

            "text":
                "Something about them feels irritating.",

            "emotional_weight":
                0.6
        })

    elif emotion == "lonely":

        observations.append({

            "text":
                "I wish they cared more about me.",

            "emotional_weight":
                0.5
        })

    elif emotion == "insecure":

        observations.append({

            "text":
                "I feel judged around them.",

            "emotional_weight":
                0.7
        })

    # =====================================================
    # STORE OBSERVATIONS
    # =====================================================

    for o in observations:

        add_social_observation(

            c,

            target_id,

            o["text"],

            o.get(
                "emotional_weight",
                0
            )
        )

    # =====================================================
    # QUEUE LLM REFLECTION
    # =====================================================

    # process_reflections() runs synchronously inside a ThreadPoolExecutor
    # worker thread (sim_loop.py's _agent_pool via _run_agent) with no
    # running event loop, so asyncio.create_task() here would raise
    # RuntimeError every time a reflection is actually due, silently
    # killing that character's whole tick (caught and logged one level up
    # in sim_loop.py's tick(), but the character's decision for that tick
    # never happens). run_llm_call() submits the coroutine to
    # llm_gate.py's dedicated event-loop thread and blocks here until it
    # resolves, which also keeps the resulting social-model mutation
    # on the same thread/timing as the rest of this character's tick,
    # avoiding a race with other characters' worker threads.
    _queue(c, world, "social", target_id, {
        "observer": _person(c), "target": _person(target),
        "context": {"observations": [{"text": o.get("text"), "emotional_weight": o.get("emotional_weight", 0)}
                                     for o in observations if isinstance(o, dict)], "tick": world["tick"]},
    }, target_id=target_id)

# =========================================================
# HANDLE OPINION REFLECTION (systems/action_router.py::apply_speech's
# form_opinion scheduling, see above) -- forms a fresh opinion via
# llm/opinion_formation.py::generate_opinion(), applied onto
# brain/opinions.py's per-topic store. Same run_llm_call() bridging
# rationale as handle_reflection() above: this also runs inside a
# ThreadPoolExecutor worker with no running event loop.
# =========================================================

def _handle_opinion_reflection(c, world, reflection):
    topic = reflection.get("topic")
    if not topic:
        return

    from brain.opinions import update_opinion, get_current_opinion
    from llm.opinion_formation import generate_opinion

    if get_current_opinion(c, topic) is not None:
        return  # formed in the meantime (e.g. duplicate scheduling) -- skip

    context = {"reason": reflection.get("reason", ""), "prior_stance": None}
    _queue(c, world, "opinion", str(topic)[:40], {"person": _person(c), "topic": topic, "context": context})


from brain.memory import (
    biased_recall,

    rewrite_memory_salience
)

# =========================================================
# REVISIT MEMORIES
# =========================================================

def revisit_related_memories(

    c,

    target_id
):

    memories = biased_recall(

        c,

        limit=20
    )

    for m in memories:

        people = m.get(
            "people",
            []
        )

        if target_id not in people:
            continue

        emotion = c.get(
            "emotion"
        )

        if emotion in [

            "angry",

            "resentful"
        ]:

            rewrite_memory_salience(

                c,

                m,

                0.15
            )

        elif emotion in [

            "romantic",

            "nostalgic"
        ]:

            rewrite_memory_salience(

                c,

                m,

                0.10
            )