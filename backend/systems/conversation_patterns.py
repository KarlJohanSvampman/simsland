"""
systems/conversation_patterns.py -- opener patterns: seeds for the first line, filled from the world and memory.

A pattern (simulations/<sim>/conversation_patterns.json) serves an intention with an act, fits some topics, has
conditions and tones, and a few example lines with variables. It is never said word for word: the character's prompt
and the script writer get the filled examples as seeds and write the line in the character's own voice.

    pick(c, other, world, intention, act, topic_hit)  -> {"pattern", "tones", "seeds": [str], "intention", "act"} | None

Variables: {name} {first} {address} {time_of_day} {weekday} {weather} {place} {subject} {event} {when} {hobby} {job}
{school} {recall} {recall_long} {recall_shared} {last_talk} {thread} (a thread they're coming back to;
conditions has_thread, thread_state). An example with one that can't be filled is dropped; a
pattern with none left is skipped. {recall}: by the pattern's keywords when it has them, else by the topic's tag
(memories are tagged with topics when written -- systems/conversation_topics.py::tag_text).
"""

import random
import re

from systems import conversation_registry as REG
from systems import conversation_topics as CT

_VAR = re.compile(r"\{([a-z_]+)\}")


def _first(c):
    return str((c or {}).get("name") or "").split(" ")[0] or None


def _address(c, other, world):
    """How c addresses other: Mom / Dad from a child, else their first name."""
    try:
        from systems.family_address import parents
        for pid, term, _kind in parents(c, world):
            if pid == other.get("id") and term:
                return term
    except Exception:                                     # noqa: BLE001
        pass
    return _first(other)


def _time_of_day(world):
    h = int((world.get("calendar") or {}).get("hour") or 12)
    return "this morning" if h < 12 else "this afternoon" if h < 17 else "this evening" if h < 22 else "tonight"


def variables(c, other, world, topic_hit=None, pattern=None):
    """Every variable that can be filled for this pair now (missing ones are simply absent)."""
    hit = topic_hit or {}
    v = {"name": other.get("name"), "first": _first(other), "address": _address(c, other, world),
         "time_of_day": _time_of_day(world),
         "weekday": str((world.get("calendar") or {}).get("weekday") or "").capitalize() or None}
    w = world.get("weather") or {}
    if w:
        v["weather"] = hit.get("weather") or CT._weather_word(w)
    try:
        from systems.talk_scripts import _place
        v["place"] = _place(world, c)
    except Exception:                                     # noqa: BLE001
        pass
    for k in ("subject", "event", "when", "hobby"):
        if hit.get(k):
            v[k] = hit[k]
    if hit.get("thread_id"):                              # a thread they're coming back to (conversation_threads.py)
        v["thread"] = hit.get("subject")
        v["thread_state"] = hit.get("thread_state")
    if "hobby" not in v:
        shared = sorted(set(c.get("hobbies") or []) & set(other.get("hobbies") or [])) or sorted(c.get("hobbies") or [])
        if shared:
            v["hobby"] = shared[0].replace("_", " ")
    job = other.get("job") or c.get("job")
    if isinstance(job, dict) and job.get("title"):
        v["job"] = str(job["title"]).lower()
    if other.get("current_school"):
        v["school"] = "school"
    keywords = (pattern or {}).get("keywords")
    topic = hit.get("topic")
    v["recall"] = CT.recall(c, world, keywords=keywords, topic=topic if not keywords else None, scope="short",
                            with_id=None if keywords or topic else other.get("id"))
    v["recall_long"] = CT.recall(c, world, keywords=keywords, topic=topic if not keywords else None, scope="long")
    v["recall_shared"] = CT.recall(c, world, with_id=other.get("id"), scope="long") or \
        CT.recall(c, world, with_id=other.get("id"), scope="short")
    try:
        from systems.catch_up import recent_topics
        last = recent_topics(c, other.get("id"), n=1)
        if last:
            v["last_talk"] = last[0]
    except Exception:                                     # noqa: BLE001
        pass
    return {k: x for k, x in v.items() if x}


def _fill(line, v):
    names = _VAR.findall(line)
    if any(n not in v for n in names):
        return None
    out = _VAR.sub(lambda m: str(v[m.group(1)]), line)
    return out[:1].upper() + out[1:]


def _ok(p, c, other, v, topic_id):
    when = p.get("when") or {}
    tops = p.get("topics") or ["*"]
    if "*" not in tops and topic_id not in tops:
        return False
    for key, var in (("has_subject", "subject"), ("has_event", "event"), ("has_recall", "recall"),
                     ("has_recall_long", "recall_long"), ("has_recall_shared", "recall_shared"), ("has_hobby", "hobby")):
        if when.get(key) and var not in v:
            return False
    if when.get("has_thread") and "thread" not in v:
        return False
    if when.get("thread_state") and v.get("thread_state") not in when["thread_state"]:
        return False
    if when.get("listener_has") and not other.get(when["listener_has"]):
        return False
    age_o, age_c = other.get("age") or 30, c.get("age") or 30
    if when.get("listener_age_max") and age_o >= when["listener_age_max"]:
        return False
    if when.get("speaker_age_min") and age_c < when["speaker_age_min"]:
        return False
    if when.get("speaker_age_max") and age_c >= when["speaker_age_max"]:
        return False
    if when.get("partner"):
        rel = (c.get("relationships") or {}).get(other.get("id")) or {}
        if not (rel.get("kinship") == "spouse" or c.get("partner_id") == other.get("id")):
            return False
    return True


def pick(c, other, world, intention, act=None, topic_hit=None, rng=None):
    """The opener pattern for this intention (and act, and topic), with its examples filled. None if nothing fits."""
    topic_id = (topic_hit or {}).get("topic")
    rng = rng or random.Random(f"{c.get('id')}:{other.get('id')}:{intention}:{int(world.get('tick', 0)) // 600}")
    pool = [p for p in REG.patterns() if p.get("intention") == intention]
    rng.shuffle(pool)
    # the act and the exact topic first, then the intention's patterns that fit at all
    threaded = bool((topic_hit or {}).get("thread_id"))
    pool.sort(key=lambda p: (0 if threaded and (p.get("when") or {}).get("has_thread") else 1,
                             0 if act and p.get("act") == act else 1,
                             0 if topic_id in (p.get("topics") or []) else 1))
    for p in pool:
        v = variables(c, other, world, topic_hit, p)
        if not _ok(p, c, other, v, topic_id):
            continue
        seeds = [s for s in (_fill(x, v) for x in p.get("examples") or []) if s]
        if seeds:
            return {"pattern": p["id"], "intention": intention, "act": p.get("act"), "tones": p.get("tones") or [],
                    "seeds": seeds[:3]}
    return None
