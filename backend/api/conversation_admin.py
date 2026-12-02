"""
/admin/conversations -- the conversation registries, for the admin page frontend/conversations.html: topics,
intentions, moves and opener patterns (simulations/<sim>/conversation_topics.json, conversation_intentions.json,
conversation_patterns.json), plus a live look at what characters want and what's open between them.

    GET    /admin/conversations                  everything, the catalogues the editor picks from, the checker's problems
    PUT    /admin/conversations/{kind}/{id}      create or replace one object (?rename_from=<old id> renames it, and
                                                 every reference to it); refused if it would leave an error on it
    DELETE /admin/conversations/{kind}/{id}      remove one object (refused while something still refers to it)
    POST   /admin/conversations/check            check a draft {topics, intentions, moves, patterns} without saving
    GET    /admin/conversations/live             every character's intentions, threads and recent conversation plans
    POST   /admin/conversations/try              {a, b}: what a talk between them would be about right now -- each
                                                 one's intention, the topic candidates, the opener seeds, moves, depth,
                                                 what they keep back, what may come to mind (on a copy of the world)

The registries are re-read by every process when the file changes (systems/conversation_registry.py), so a save takes
effect at the next conversation without a restart.
"""

import copy
import json
import os
import re

from fastapi import APIRouter, HTTPException

from core.definitions import BASE

router = APIRouter(prefix="/admin/conversations", tags=["conversations"])

KINDS = ("topics", "intentions", "moves", "patterns")
FILES = {"topics": ("conversation_topics.json", "topics"),
         "intentions": ("conversation_intentions.json", "intentions"),
         "moves": ("conversation_intentions.json", "moves"),
         "patterns": ("conversation_patterns.json", "patterns")}
WHEN_KEYS = {
    "has_subject": "the topic has a subject", "has_event": "an upcoming event", "has_recall": "a recent memory to recall",
    "has_recall_long": "an older memory", "has_recall_shared": "a memory they share", "has_hobby": "a hobby to bring up",
    "has_thread": "a thread they're coming back to", "thread_state": "the thread is in one of these states",
    "listener_has": "the listener has this field", "listener_age_max": "the listener is younger than",
    "speaker_age_min": "the speaker is at least", "speaker_age_max": "the speaker is younger than",
    "partner": "they're partners",
}
VARIABLES = ("name", "first", "address", "time_of_day", "weekday", "weather", "place", "subject", "event", "when",
             "hobby", "job", "school", "recall", "recall_long", "recall_shared", "last_talk", "thread")
THREAD_STATES = ("introduced", "ongoing", "awaiting_response", "developing", "resolved", "abandoned")
_VAR = re.compile(r"\{([a-z_]+)\}")
_ID = re.compile(r"^[a-z0-9_.-]{2,60}$")


# ── files ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _path(sim_id, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sim_id or ""):
        raise HTTPException(400, "bad sim id")
    return BASE / sim_id / name


def _read(sim_id, name):
    try:
        with open(_path(sim_id, name), encoding="utf-8") as f:
            return json.load(f) or {}
    except OSError:
        return {}


def _write(sim_id, name, data):
    p = _path(sim_id, name)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, p)


def load(sim_id="default"):
    t = _read(sim_id, "conversation_topics.json")
    i = _read(sim_id, "conversation_intentions.json")
    p = _read(sim_id, "conversation_patterns.json")
    return {"topics": t.get("topics") or {}, "intentions": i.get("intentions") or {}, "moves": i.get("moves") or {},
            "patterns": p.get("patterns") or [],
            "docs": {"topics": t.get("_doc"), "intentions": i.get("_doc"), "patterns": p.get("_doc")}}


def save(data, sim_id="default"):
    t = _read(sim_id, "conversation_topics.json")
    i = _read(sim_id, "conversation_intentions.json")
    p = _read(sim_id, "conversation_patterns.json")
    t["topics"], i["intentions"], i["moves"], p["patterns"] = data["topics"], data["intentions"], data["moves"], data["patterns"]
    _write(sim_id, "conversation_topics.json", t)
    _write(sim_id, "conversation_intentions.json", i)
    _write(sim_id, "conversation_patterns.json", p)


# ── checking ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _acts():
    from systems.conversation_acts import ACTS
    return ACTS


def _act_of(type_name):
    from systems.conversation_registry import act_of
    return act_of(type_name)


def _resolvers():
    from systems.conversation_topics import RESOLVERS
    return sorted(RESOLVERS)


def check(data):
    """[{level: error|warning, where: "<kind>:<id>", text}]"""
    out = []
    acts = set(_acts())
    resolvers = set(_resolvers())
    topics, intents, moves, pats = data.get("topics") or {}, data.get("intentions") or {}, data.get("moves") or {}, \
        data.get("patterns") or []

    def bad(where, text, level="error"):
        out.append({"level": level, "where": where, "text": text})

    for tid, t in topics.items():
        w = f"topics:{tid}"
        if not isinstance(t, dict):
            bad(w, "not an object"); continue
        if not _ID.match(tid):
            bad(w, "the id should be lower case letters, digits, dots, dashes or underscores")
        if not t.get("label"):
            bad(w, "no label")
        if not t.get("category"):
            bad(w, "no category")
        types = t.get("types") or {}
        if not types:
            bad(w, "no conversation types: nothing will ever pick it")
        for k, v in types.items():
            if _act_of(k) not in acts:
                bad(w, f"type '{k}' is not a conversation act")
            if not isinstance(v, (int, float)) or v <= 0:
                bad(w, f"type '{k}' needs a positive weight")
        subj = t.get("subject")
        if subj and subj not in resolvers and not t.get("pool"):
            bad(w, f"no resolver '{subj}' and no pool: it only gets a subject from memories tagged with it", "warning")
        if not isinstance(t.get("sensitivity", 0), int) or not 0 <= t.get("sensitivity", 0) <= 3:
            bad(w, "sensitivity is 0 (anyone) to 3 (only the closest)")
        if (t.get("cooldown_hours") or 0) < 0:
            bad(w, "cooldown can't be negative")
        if not all(isinstance(k, str) for k in t.get("keywords") or []):
            bad(w, "keywords are words")
        for key in (t.get("drawn_to") or {}):
            if key not in ("hobbies", "traits", "jobs", "interests"):
                bad(w, f"drawn_to.{key}: only hobbies, traits, jobs or interests", "warning")
    for iid, it in intents.items():
        w = f"intentions:{iid}"
        if not isinstance(it, dict):
            bad(w, "not an object"); continue
        if not _ID.match(iid):
            bad(w, "the id should be lower case letters, digits, dots, dashes or underscores")
        if not it.get("wants"):
            bad(w, "no 'wants' (what the character wants from the conversation, shown in prompts)")
        if not it.get("acts"):
            bad(w, "no acts: it can't steer the conversation")
        for a in it.get("acts") or {}:
            if a not in acts:
                bad(w, f"act '{a}' doesn't exist")
        for m in it.get("moves") or []:
            if m not in moves:
                bad(w, f"move '{m}' doesn't exist")
        for t in it.get("topics") or []:
            if t not in topics:
                bad(w, f"topic '{t}' doesn't exist")
        if it.get("depth") not in (1, 2, 3):
            bad(w, "depth is 1 (surface), 2 (personal) or 3 (meaningful)")
        if not (it.get("half_life_hours") or 0) > 0:
            bad(w, "half-life must be more than 0 hours")
        if not any(p.get("intention") == iid for p in pats):
            bad(w, "no opener patterns: its conversations open without seeds", "warning")
    for mid, m in moves.items():
        if not isinstance(m, str) or not m.strip():
            bad(f"moves:{mid}", "a move needs a description (the script writer sees it)")
        if not re.fullmatch(r"[a-z_]{2,30}", mid):
            bad(f"moves:{mid}", "move ids are lower case words with underscores")
    seen = set()
    for p in pats:
        pid = p.get("id") or "?"
        w = f"patterns:{pid}"
        if pid in seen:
            bad(w, "the id is used twice")
        seen.add(pid)
        if not _ID.match(pid):
            bad(w, "the id should be lower case letters, digits, dots, dashes or underscores")
        if p.get("intention") not in intents:
            bad(w, f"intention '{p.get('intention')}' doesn't exist")
        if p.get("act") not in acts:
            bad(w, f"act '{p.get('act')}' doesn't exist")
        elif p.get("intention") in intents and p["act"] not in (intents[p["intention"]].get("acts") or {}):
            bad(w, f"act '{p['act']}' isn't one of {p['intention']}'s acts: it's used only when no pattern with the "
                   f"act that was picked fits", "warning")
        for t in p.get("topics") or []:
            if t != "*" and t not in topics:
                bad(w, f"topic '{t}' doesn't exist")
        ex = [e for e in p.get("examples") or [] if isinstance(e, str) and e.strip()]
        if not ex:
            bad(w, "no example lines")
        for e in ex:
            for v in _VAR.findall(e):
                if v not in VARIABLES:
                    bad(w, f"unknown variable {{{v}}} in \"{e[:40]}\"")
        for k, v in (p.get("when") or {}).items():
            if k not in WHEN_KEYS:
                bad(w, f"unknown condition '{k}'")
            if k == "thread_state" and (not isinstance(v, list) or any(s not in THREAD_STATES for s in v)):
                bad(w, f"thread_state: a list of {', '.join(THREAD_STATES)}")
    return out


def _usage(data):
    pats = data["patterns"]
    return {
        "patterns_per_intention": {i: sum(1 for p in pats if p.get("intention") == i) for i in data["intentions"]},
        "patterns_per_topic": {t: sum(1 for p in pats if t in (p.get("topics") or [])) for t in data["topics"]},
        "intentions_per_topic": {t: [i for i, it in data["intentions"].items() if t in (it.get("topics") or [])]
                                 for t in data["topics"]},
        "intentions_per_move": {m: [i for i, it in data["intentions"].items() if m in (it.get("moves") or [])]
                                for m in data["moves"]},
    }


def _catalogue():
    from systems import conversation_acts as A
    from systems.conversation_moves import DEPTH_WORDS
    return {"acts": [{"id": a, "label": A.LABEL.get(a, a)} for a in A.ACTS],
            "type_aliases": {"suggestion": "suggest", "critique": "criticism"},
            "resolvers": _resolvers(), "when_keys": WHEN_KEYS, "variables": list(VARIABLES),
            "thread_states": list(THREAD_STATES), "depth_words": {str(k): v for k, v in DEPTH_WORDS.items()}}


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("")
def get_all(sim_id: str = "default"):
    data = load(sim_id)
    docs = data.pop("docs")
    return {"data": data, "docs": docs, "catalogue": _catalogue(), "problems": check(data), "usage": _usage(data)}


@router.post("/check")
def check_draft(payload: dict):
    return {"problems": check(payload)}


def _rename(data, kind, old, new):
    """Every reference to old -> new."""
    if kind == "topics":
        for it in data["intentions"].values():
            it["topics"] = [new if t == old else t for t in it.get("topics") or []]
        for p in data["patterns"]:
            p["topics"] = [new if t == old else t for t in p.get("topics") or []]
    elif kind == "intentions":
        for p in data["patterns"]:
            if p.get("intention") == old:
                p["intention"] = new
    elif kind == "moves":
        for it in data["intentions"].values():
            it["moves"] = [new if m == old else m for m in it.get("moves") or []]


def _put(data, kind, oid, obj):
    if kind == "patterns":
        obj = {**obj, "id": oid}
        i = next((n for n, p in enumerate(data["patterns"]) if p.get("id") == oid), None)
        if i is None:
            data["patterns"].append(obj)
        else:
            data["patterns"][i] = obj
    elif kind == "moves":
        data["moves"][oid] = obj.get("description") if isinstance(obj, dict) else obj
    else:
        data[kind][oid] = {k: v for k, v in obj.items() if k != "id"}


def _remove(data, kind, oid):
    if kind == "patterns":
        data["patterns"] = [p for p in data["patterns"] if p.get("id") != oid]
    else:
        data[kind].pop(oid, None)


def _exists(data, kind, oid):
    return any(p.get("id") == oid for p in data["patterns"]) if kind == "patterns" else oid in data[kind]


@router.put("/{kind}/{oid}")
def put_object(kind: str, oid: str, obj: dict, sim_id: str = "default", rename_from: str = None):
    if kind not in KINDS:
        raise HTTPException(404, f"no such kind: {kind}")
    data = load(sim_id)
    data.pop("docs")
    created = not _exists(data, kind, oid)
    if rename_from and rename_from != oid:
        if not _exists(data, kind, rename_from):
            raise HTTPException(404, f"nothing to rename: {kind}:{rename_from}")
        if not created:
            raise HTTPException(409, {"text": f"{oid} already exists", "problems": []})
        if kind == "patterns":                            # keep its place in the list
            for p in data["patterns"]:
                if p.get("id") == rename_from:
                    p["id"] = oid
        else:
            data[kind] = {(oid if k == rename_from else k): v for k, v in data[kind].items()}
        _rename(data, kind, rename_from, oid)
        created = False
    _put(data, kind, oid, obj)
    problems = check(data)
    mine = [p for p in problems if p["level"] == "error" and p["where"] == f"{kind}:{oid}"]
    if mine:
        raise HTTPException(409, {"text": "fix these first", "problems": mine})
    save(data, sim_id)
    return {"saved": oid, "created": created, "problems": problems, "usage": _usage(data)}


@router.delete("/{kind}/{oid}")
def delete_object(kind: str, oid: str, sim_id: str = "default"):
    if kind not in KINDS:
        raise HTTPException(404, f"no such kind: {kind}")
    data = load(sim_id)
    data.pop("docs")
    if not _exists(data, kind, oid):
        raise HTTPException(404, f"no {kind[:-1]} '{oid}'")
    _remove(data, kind, oid)
    problems = check(data)
    dangling = [p for p in problems if p["level"] == "error" and f"'{oid}'" in p["text"]]
    if dangling:
        raise HTTPException(409, {"text": f"still in use: {len(dangling)} reference(s)", "problems": dangling})
    save(data, sim_id)
    return {"deleted": oid, "problems": problems, "usage": _usage(data)}


# ── live ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _world(sim_id):
    from db import load_world
    return load_world(sim_id)


@router.get("/live")
def live(sim_id: str = "default"):
    """What every character wants from whom, and the threads between them (a snapshot of the world)."""
    world = _world(sim_id)
    chars = world.get("characters") or {}
    names = {cid: c.get("name") or cid for cid, c in chars.items()}
    out = []
    for cid, c in chars.items():
        if c.get("dead") or c.get("is_dead"):
            continue
        ints = sorted(c.get("social_intentions") or [], key=lambda i: i.get("priority") or 99)
        depth = {oid: r.get("conv_depth") for oid, r in (c.get("relationships") or {}).items()
                 if isinstance(r, dict) and r.get("conv_depth")}
        out.append({"id": cid, "name": names[cid], "age": c.get("age"),
                    "intentions": [{**i, "target_name": names.get(i.get("target_id"))} for i in ints],
                    "depth": {names.get(o, o): d for o, d in depth.items()}})
    threads = []
    for key, ts in (world.get("threads") or {}).items():
        a, _, b = key.partition("|")
        for t in ts:
            threads.append({**t, "pair": [names.get(a, a), names.get(b, b)], "whose_name": names.get(t.get("whose"))})
    threads.sort(key=lambda t: -(t.get("updated_tick") or 0))
    convs = []
    for e in sorted((world.get("conversation_archive") or {}).values(), key=lambda e: -(e.get("end_tick") or
                                                                                         e.get("start_tick") or 0))[:40]:
        if not isinstance(e, dict) or not e.get("plan"):
            continue
        convs.append({"id": e.get("id"), "names": list((e.get("names") or {}).values()), "tick": e.get("end_tick"),
                      "plan": e["plan"], "consequences": e.get("consequences") or [],
                      "subject": (e.get("tags") or {}).get("subject"),
                      "depth_reached": (e.get("tags") or {}).get("depth_reached")})
    out.sort(key=lambda c: (-len(c["intentions"]), c["name"]))
    return {"tick": world.get("tick"), "characters": out, "threads": threads[:200], "conversations": convs}


@router.post("/try")
def try_pair(payload: dict, sim_id: str = "default"):
    """What a conversation from a to b would be about right now -- computed on a copy, nothing is changed."""
    world = copy.deepcopy(_world(sim_id))
    chars = world.get("characters") or {}
    a, b = chars.get(payload.get("a")), chars.get(payload.get("b"))
    if not a or not b or a is b:
        raise HTTPException(400, "pick two different characters")
    from systems import conversation_acts as A
    from systems import conversation_topics as CT
    from systems.conversation_motivation import for_partner, decay
    from llm.talk_script import _plans
    out = {"a": a.get("name"), "b": b.get("name")}
    for c in (a, b):
        try:
            decay(c, world)
        except Exception:                                 # noqa: BLE001
            pass
    want = for_partner(a, b, world)
    out["a_wants"] = want
    out["b_wants"] = for_partner(b, a, world)
    try:
        cands = sorted(CT.candidates(a, b, world, intention=want.get("intention")), key=lambda x: -x.get("weight", 0))[:8]
        out["topics"] = [{k: v for k, v in c.items() if k in ("topic", "label", "weight", "subject", "thread_id",
                                                              "thread_state", "source")} for c in cands]
    except Exception as exc:                              # noqa: BLE001
        out["topics"] = []
        out["topics_error"] = repr(exc)
    try:
        CT._PICK_CACHE.clear()
    except Exception:                                     # noqa: BLE001
        pass
    try:
        out["act"] = A.pick(a, b, world)
    except Exception as exc:                              # noqa: BLE001
        out["act_error"] = repr(exc)
    try:
        out["brief"] = _plans(world, a, b, payload.get("medium") or "in_person")
    except Exception as exc:                              # noqa: BLE001
        out["brief_error"] = repr(exc)
    return json.loads(json.dumps(out, default=str))
