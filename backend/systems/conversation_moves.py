"""
systems/conversation_moves.py -- what each line does (a move), and how deep a conversation goes.

Moves (simulations/<sim>/conversation_intentions.json "moves"): acknowledge, follow_up, empathize, relate, challenge,
elaborate, redirect, joke, advise, disclose, withdraw, escalate. They are not dialogue templates: the sim gives each
participant a short shortlist (move_plan()) and the AI picks from it, whichever reads most natural, while writing the
conversation -- and labels each line with the move it made (llm/talk_script.py).

    move_plan(c, other, world, intention)   {"intention", "moves": [3-4], "avoid": [...]}
    target_depth(a, b, world, intention, topic) 1 surface | 2 personal | 3 meaningful
"""

import random

from systems import conversation_registry as REG

MOVES = ("acknowledge", "follow_up", "empathize", "relate", "challenge", "elaborate", "redirect", "joke", "advise",
         "disclose", "withdraw", "escalate")

_TRAIT_MOVES = {
    "joke": {"funny", "playful", "witty", "humorous", "cheerful", "goofy"},
    "empathize": {"empathetic", "compassionate", "supportive", "kind", "caring"},
    "advise": {"practical", "bossy", "controlling", "responsible", "rational"},
    "challenge": {"stubborn", "competitive", "opinionated", "argumentative", "judgmental", "blunt"},
    "disclose": {"open", "honest", "emotional", "sensitive", "romantic"},
    "follow_up": {"curious", "observant", "perceptive"},
    "withdraw": {"shy", "introverted", "reserved", "anxious", "aloof"},
    "escalate": {"hot_tempered", "aggressive", "dramatic", "impulsive"},
    "relate": {"sociable", "talkative", "friendly"},
}
_UPSET = {"sad", "anxious", "angry", "furious", "annoyed", "irritable", "fearful", "lonely", "melancholy"}


def _traits(c):
    return set(c.get("traits") or []) | set(c.get("personality_traits") or [])


def move_plan(c, other, world, intention=None, rng=None):
    """A shortlist of 3-4 moves c leans toward with other, and what they'd steer clear of."""
    spec = REG.intentions().get(intention) or {}
    score = {m: 0.0 for m in MOVES}
    for m in spec.get("moves") or []:
        if m in score:
            score[m] += 3.0
    t = _traits(c)
    for m, ts in _TRAIT_MOVES.items():
        if t & ts:
            score[m] += 1.5
    temp = float(c.get("emotional_temperature") or 0)
    if (other.get("emotion") or "") in _UPSET:
        score["empathize"] += 1.5
        score["joke"] -= 1.0
        score["challenge"] -= 1.0
    if temp >= 70:
        score["escalate"] += 1.5
        score["challenge"] += 1.0
    elif temp < 40:
        score["escalate"] -= 2.0
    rel = (c.get("relationships") or {}).get(other.get("id")) or {}
    warm = (float(rel.get("friendship") or 0) + float(rel.get("trust") or 0)) / 200.0
    if warm < 0.15:
        score["disclose"] -= 1.0
    if c.get("conversation_preoccupied") or (c.get("stress") or 0) >= 70:
        score["redirect"] += 1.0
    rng = rng or random.Random(f"{c.get('id')}:{other.get('id')}:{int(world.get('tick', 0)) // 600}")
    ranked = sorted(MOVES, key=lambda m: (-score[m] - rng.random() * 0.5, m))
    moves = [m for m in ranked if score[m] > 0][:4] or ranked[:3]
    avoid = [m for m in MOVES if score[m] < -0.5][:3]
    return {"intention": intention, "moves": moves, "avoid": avoid}       # what they keep back: conversation_disclosure.py


def depth_history(a, b_id):
    """How deep a and b have gone before (note_depth()): {"last", "max", "deep", "disclosed"}."""
    return ((a.get("relationships") or {}).get(b_id) or {}).get("conv_depth") or {}


def note_depth(a, b, reached, disclosed=0):
    """A conversation between them reached this depth (the reader's reading, llm/conversation_tags.py)."""
    for x, y in ((a, b), (b, a)):
        rel = (x.setdefault("relationships", {})).setdefault(y["id"], {})
        h = rel.setdefault("conv_depth", {"last": 1, "max": 1, "deep": 0, "disclosed": 0})
        h["last"] = int(reached)
        h["max"] = max(int(h.get("max") or 1), int(reached))
        if reached >= 3:
            h["deep"] = int(h.get("deep") or 0) + 1
        h["disclosed"] = int(h.get("disclosed") or 0) + int(disclosed)


def _company(a, b, world):
    """Anyone else within earshot of a face-to-face talk."""
    near = 0
    for p in ((a.get("perception") or {}).get("visible_people") or []):
        pid = p.get("id") if isinstance(p, dict) else p
        dist = p.get("distance", 0) if isinstance(p, dict) else 0
        if pid and pid != b.get("id") and (dist or 0) <= 6:
            near += 1
    return near


def target_depth(a, b, world, intention=None, topic=None, rng=None, medium="in_person"):
    """1 surface, 2 personal, 3 meaningful -- from how close they are, the intention and the topic, how they feel,
    how deep they've gone before (and what they've told each other), whether they're alone, their personalities, and a
    small push either way (sometimes people keep it light; sometimes it turns personal)."""
    spec = REG.intentions().get(intention) or {}
    base = int(spec.get("depth", 1))
    rel = (a.get("relationships") or {}).get(b.get("id")) or {}
    warm = (float(rel.get("friendship") or 0) + float(rel.get("trust") or 0)) / 200.0
    close = rel.get("kinship") or warm >= 0.5
    t = (REG.topics().get(topic) or {}) if topic else {}
    d = base + (1 if close and t.get("sensitivity", 0) >= 1 else 0) - (1 if warm < 0.1 and not rel.get("kinship") else 0)
    if (a.get("emotion") or "") in _UPSET or (b.get("emotion") or "") in _UPSET:
        d += 1 if close else 0
    if _traits(a) & {"shy", "reserved", "introverted", "aloof"}:
        d -= 1
    hist = depth_history(a, b.get("id"))
    if base >= 2 and (int(hist.get("deep") or 0) >= 1 or int(hist.get("disclosed") or 0) >= 2):
        d += 1                                            # they've been there before; it's easier the next time
    elif base >= 2 and hist and int(hist.get("max") or 1) == 1 and not close:
        d -= 1                                            # they only ever keep it light
    if medium == "in_person" and d >= 2 and _company(a, b, world) >= 1:
        d -= 1                                            # not with other people listening
    rng = rng or random.Random(f"{a.get('id')}:{b.get('id')}:{int(world.get('tick', 0)) // 600}:depth")
    r = rng.random()
    if r < 0.12:
        d -= 1                                            # they keep it light today
    elif r > 0.9:
        d += 1                                            # a casual chat turns personal
    return max(1, min(3, d))


DEPTH_WORDS = {1: "surface -- light, easy, nothing personal",
               2: "personal -- how they really are, what's on their mind",
               3: "meaningful -- what actually matters to them, said honestly"}
