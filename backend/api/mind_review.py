"""
/admin/mind -- the director's verdicts on what is in a character's mind (systems/mind_review.py), for the inspector's
Review tab (frontend/src/reviewTab.js):

    GET  /admin/mind/bugs                 every "broken logic" verdict, everyone's, with why and the code it came from
    GET  /admin/mind/export               every verdict in full (options, ranking, why): for learning from later
    GET  /admin/mind/{id}                 their intentions, conversation intentions and memories, each with why it's
                                          there; past verdicts; what is being kept away
    GET  /admin/mind/{id}/options         ?kind=&key=   what there was to choose from
    POST /admin/mind/{id}/review          {kind, key, verdict, reason?, comment?, better?, ranking?, scope?, tag?, also_existing?}
    POST /admin/mind/{id}/undo/{review}
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.commands import command
from db import load_world, save_world, world_lock

router = APIRouter(prefix="/admin/mind", tags=["mind-review"])

# a note can hand work to the background LLM (systems/bg_work.py), which arms its duty's timer
_BG_WORK = [("key", "_bg_work"), ("key", "timers"), ("key", "_timer_seq")]


class ReviewIn(BaseModel):
    kind: str
    key: str
    verdict: str
    reason: str | None = None
    comment: str = ""
    better: str = ""
    ranking: list[str] = []
    scope: str = "similar"
    tag: str | None = None
    also_existing: bool = False


def _char(world, cid):
    c = (world.get("characters") or {}).get(cid)
    if not c:
        raise HTTPException(404, f"no character '{cid}'")
    return c


def _save(sim_id, world, cid):
    from sim_loop import _mark_dirty
    _mark_dirty(world, char_ids=[cid])
    save_world(sim_id, world)


@router.get("/bugs")
def bugs(sim_id: str = "default"):
    from systems.mind_review import bugs as all_bugs
    return {"bugs": all_bugs(load_world(sim_id))}


@router.get("/export")
def export(sim_id: str = "default"):
    return {"reviews": [dict(r, char_id=c.get("id"), name=c.get("name"), age=c.get("age"), traits=c.get("traits"))
                        for c in (load_world(sim_id).get("characters") or {}).values() for r in c.get("mind_reviews") or []]}


@router.get("/{char_id}")
def get_mind(char_id: str, memories: int = 60, debug: bool = False, sim_id: str = "default"):
    from systems.mind_review import view
    world = load_world(sim_id)
    return view(_char(world, char_id), world, memories=max(1, min(400, memories)), debug=debug)


@router.get("/{char_id}/options")
def get_options(char_id: str, kind: str, key: str, sim_id: str = "default"):
    from systems.mind_review import options_for
    world = load_world(sim_id)
    return {"options": options_for(_char(world, char_id), world, kind, key)}


@router.post("/{char_id}/review")
@command("mind_review.review", entities=lambda a: [("characters", a["char_id"])] + _BG_WORK)
def give_review(char_id: str, body: ReviewIn, sim_id: str = "default"):
    from systems.mind_review import review, view
    with world_lock():
        world = load_world(sim_id)
        c = _char(world, char_id)
        try:
            r = review(c, world, **body.model_dump())
        except ValueError as e:
            raise HTTPException(400, str(e))
        except LookupError as e:
            raise HTTPException(404, str(e))
        _save(sim_id, world, char_id)
        return {"review": r["id"], **view(c, world)}


@router.post("/{char_id}/undo/{review_id}")
@command("mind_review.undo", entities=lambda a: [("characters", a["char_id"])] + _BG_WORK)
def undo_review(char_id: str, review_id: str, sim_id: str = "default"):
    from systems.mind_review import undo, view
    with world_lock():
        world = load_world(sim_id)
        c = _char(world, char_id)
        if undo(c, world, review_id) is None:
            raise HTTPException(404, "no such verdict, or it was already undone")
        _save(sim_id, world, char_id)
        return view(c, world)
