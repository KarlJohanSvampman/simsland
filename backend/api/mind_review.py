"""
/admin/mind -- the director's verdicts on what is in a character's mind (systems/mind_review.py), for the inspector's
Review tab (frontend/src/reviewTab.js):

    GET  /admin/mind/bugs                 every "broken logic" verdict, everyone's, with why and the code it came from
    GET  /admin/mind/export               every verdict in full (options, ranking, why): for learning from later
    GET  /admin/mind/{id}                 their intentions, conversation intentions and memories, each with why it's
                                          there; past verdicts; what is being kept away
    GET  /admin/mind/{id}/conversations   their conversations, the latest first: every line, and why it was started
    POST /admin/mind/{id}/line            {conv_id, tick, speaker, utterance, better?, comment?}: a line replaced, or (without
                                          "better") taken out; teaches whoever said it (systems/conversation_review.py)
    POST /admin/mind/{id}/conversation    {conv_id, comment, reason?, teach_all?, never?}: it never happened; comment is required
    GET  /admin/mind/{id}/options         ?kind=&key=   what there was to choose from
    POST /admin/mind/{id}/review          {kind, key, verdict, reason?, comment?, better?, ranking?, scope?, tag?, also_existing?,
                                           teach_all?, when?, circumstances?, condition?, ways?}
    POST /admin/mind/{id}/undo/{review}
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.commands import command
from db import load_world, save_world, world_lock

router = APIRouter(prefix="/admin/mind", tags=["mind-review"])

# a note can hand work to the background LLM (systems/bg_work.py), which arms its duty's timer
_BG_WORK = [("key", "_bg_work"), ("key", "timers"), ("key", "_timer_seq"), ("key", "mind_shared")]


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
    teach_all: bool = False
    when: str = "circumstances"
    circumstances: list[str] = []
    condition: str = ""
    ways: list[str] = []


class LineIn(BaseModel):
    conv_id: str
    tick: int | None = None
    speaker: str
    utterance: str
    better: str = ""
    comment: str = ""


class ConversationIn(BaseModel):
    conv_id: str
    comment: str
    reason: str | None = None
    teach_all: bool = True
    never: bool = False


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


@router.get("/{char_id}/conversations")
def get_conversations(char_id: str, limit: int = 20, sim_id: str = "default"):
    from systems.conversation_review import view as conversations
    world = load_world(sim_id)
    return {"conversations": conversations(_char(world, char_id), world, max(1, min(90, limit)))}


def _judge(sim_id, char_id, fn):
    """fn(world) gives the verdict; everyone it touched is saved."""
    from systems.mind_review import view
    from sim_loop import _mark_dirty
    with world_lock():
        world = load_world(sim_id)
        c = _char(world, char_id)
        try:
            r = fn(world)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except LookupError as e:
            raise HTTPException(404, str(e))
        _mark_dirty(world, char_ids=list({char_id, *(r.get("participants") or [])}))
        _save(sim_id, world, char_id)
        return {"review": r["id"], **view(c, world)}


@router.post("/{char_id}/line")
@command("mind_review.line", entities="world")             # the archive, and everyone who was in it
def change_line(char_id: str, body: LineIn, sim_id: str = "default"):
    from systems.conversation_review import change_line as change
    return _judge(sim_id, char_id, lambda w: change(w, **body.model_dump()))


@router.post("/{char_id}/conversation")
@command("mind_review.conversation", entities="world")
def drop_conversation(char_id: str, body: ConversationIn, sim_id: str = "default"):
    from systems.conversation_review import invalidate
    return _judge(sim_id, char_id, lambda w: invalidate(w, **body.model_dump()))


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
@command("mind_review.undo", entities="world")             # a conversation comes back for everyone who was in it
def undo_review(char_id: str, review_id: str, sim_id: str = "default"):
    from systems.mind_review import owner_of, undo, view
    from sim_loop import _mark_dirty
    with world_lock():
        world = load_world(sim_id)
        c = _char(world, char_id)
        r = undo(owner_of(world, review_id) or c, world, review_id)
        if r is None:
            raise HTTPException(404, "no such verdict, or it was already undone")
        _mark_dirty(world, char_ids=list({char_id, (owner_of(world, review_id) or c)["id"], *(r.get("participants") or [])}))
        _save(sim_id, world, char_id)
        return view(c, world)
