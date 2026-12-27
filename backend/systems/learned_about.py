"""
systems/learned_about.py -- finding something out about another character makes you think about what it means.

learned_about(c, world, subject_id, fact, source, believe) is called wherever a character comes to know something about
someone else: a trace on a phone or computer they examined (who used it last, and for what), something they were told
(social/rumours.py). It:

  1. remembers it ("I found out that ..."),
  2. asks the AI, off the tick (systems/reflection.py's bg_llm jobs, kind "learned"): given this, if it's true, how do
     I feel -- does it change things with X? (llm/learned_reflection.py),
  3. and when the answer is back, applies it: the relationship moves (scaled by how far they believe it), the thought
     is remembered and put in their mind for their next turn, and a want it raised becomes an intention.

The same thing about the same person is only thought over once (DEDUP_TICKS).
"""

from systems.states import mind
from llm.learned_reflection import MAX_SHIFT

DEDUP_TICKS = 6 * 3600
SEEN_KEPT = 40
FIELDS = ("friendship", "trust", "respect", "attraction")


def _seen_key(subject_id, fact):
    return f"{subject_id}|{' '.join(str(fact).lower().split())[:120]}"


def learned_about(c, world, subject_id, fact, source, believe=1.0):
    """c has just come to know `fact` about subject_id (how: `source`, e.g. "I saw it on Rachel's phone"). Returns True
    if it was taken in (new), False if already known or not about someone else."""
    chars = world.get("characters") or {}
    subject = chars.get(subject_id)
    if not subject or subject_id == c.get("id") or not str(fact or "").strip():
        return False
    tick = world.get("tick", 0)
    seen = c.setdefault("_learned_seen", {})
    key = _seen_key(subject_id, fact)
    if tick - seen.get(key, -10 ** 9) < DEDUP_TICKS:
        return False
    seen[key] = tick
    if len(seen) > SEEN_KEPT:
        for k in sorted(seen, key=seen.get)[:-SEEN_KEPT]:
            seen.pop(k, None)

    from brain.memory import store_memory
    store_memory(c, f"I found out something about {subject.get('name', 'them')}: {fact} ({source}).", importance=0.45,
                 tags=["learned_about", "observation"], people=[subject_id], tick=tick, source="internal")

    from systems.reflection import queue_job
    queue_job(c, world, "learned", subject_id, {
        "person": {"id": c.get("id"), "name": c.get("name"), "traits": list(c.get("traits") or []),
                   "emotion": mind(c)},
        "subject": _subject(c, subject),
        "fact": str(fact)[:300], "source": str(source)[:120], "believe": max(0.0, min(1.0, float(believe or 0))),
    }, target_id=subject_id)
    return True


def _subject(c, subject):
    rel = (c.get("relationships") or {}).get(subject["id"]) or {}
    model = (c.get("social_models") or {}).get(subject["id"]) or {}
    return {"id": subject["id"], "name": subject.get("name"),
            "role": rel.get("kinship") or rel.get("label") or rel.get("type"),
            "relationship": {k: rel[k] for k in ("friendship", "trust", "respect", "attraction", "familiarity")
                             if isinstance(rel.get(k), (int, float))},
            "impression": model.get("summary")}


def write_learned(req):
    """Blocking; on a bg_llm worker, with plain data only."""
    from llm.learned_reflection import generate_learned_reflection
    from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND
    out = run_llm_call(generate_learned_reflection(req), priority=PRIORITY_BACKGROUND)
    return out if isinstance(out, dict) and not out.get("error") else None


def _num(v):
    try:
        return max(-MAX_SHIFT, min(MAX_SHIFT, float(v)))
    except (TypeError, ValueError):
        return 0.0


def apply_learned(c, world, req, data):
    """The answer is back: move the relationship, remember the thought, and act on a want."""
    if not isinstance(data, dict):
        return None
    subject_id = (req.get("subject") or {}).get("id")
    subject = (world.get("characters") or {}).get(subject_id)
    if not subject:
        return None
    name = subject.get("name", "them")
    believe = req.get("believe", 1.0)
    tick = world.get("tick", 0)
    applied = {}
    if data.get("changes_things", True):
        from brain.relationships import ensure_relationship
        rel = ensure_relationship(c, subject_id)
        for f in FIELDS:
            d = round(_num(data.get(f)) * believe, 2)
            if d:
                rel[f] = round(max(-100, min(100, (rel.get(f, 0) or 0) + d)), 2)
                applied[f] = d
    thought = str(data.get("thought") or "").strip()
    feeling = str(data.get("feeling") or "").strip()
    if thought:
        from brain.memory import store_memory
        store_memory(c, thought, importance=0.5 if applied else 0.35, tags=["learned_about", "reflection"],
                     people=[subject_id], tick=tick, source="internal")
        cog = c.setdefault("cognition", {})
        cog.setdefault("staged_knowledge", []).append(
            f"You've been thinking about what you found out about {name}: {thought}" + (f" ({feeling})" if feeling else ""))
    want = str(data.get("want") or "").strip()
    if want and applied:
        from brain.intentions import add_intention
        add_intention(c, {"type": "react_to_news", "target_id": subject_id, "category": "social", "priority": 45,
                          "reason": f"After what you found out about {name}: {want}", "source": "learned_about"})
    if applied:
        try:
            from social import standing
            score = sum(applied.values())
            standing.change(c, subject_id, world, "learned", delta=round(score / 2, 2),
                            cause=f"found out: {req.get('fact', '')[:80]}")
        except Exception:
            pass
    rec = {"tick": tick, "about": subject_id, "fact": req.get("fact"), "source": req.get("source"),
           "feeling": feeling, "thought": thought, "changes": applied}
    c.setdefault("learned_log", []).append(rec)
    del c["learned_log"][:-20]
    return rec
