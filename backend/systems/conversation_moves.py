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
    secrets = [s for s in (c.get("secrets") or []) if isinstance(s, (str, dict))]
    plan = {"intention": intention, "moves": moves, "avoid": avoid}
    if secrets:
        plan["wont_mention"] = "their secrets"
    return plan


def target_depth(a, b, world, intention=None, topic=None, rng=None):
    """1 surface, 2 personal, 3 meaningful -- from how close they are, the intention and the topic, how they feel,
    whether they're alone, and a small push either way (sometimes people keep it light; sometimes it turns personal)."""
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
