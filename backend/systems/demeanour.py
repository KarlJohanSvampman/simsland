"""
systems/demeanour.py -- what a mood looks like from the outside: face, posture, voice.

The user (2026-12-27): "not sure if we even feed the mood into facial expressions or body language as it is, and if so
if it shows for other characters, when they are described to them". It was one word ("appears withdrawn"); now those
who can see someone get what there is to see, and so does whoever writes the dialogue.

    looks(c) -> "shoulders slumped, eyes down, sighing a lot" or "" (nothing to notice, or asleep)
"""
from systems.states import mind

BY_STATE = {                                              # the state of mind they're in (systems/states.py)
    "furious": "jaw clenched, glaring, moving hard and fast",
    "irritable": "frowning, short answers, huffing at small things",
    "anxious": "fidgeting, eyes darting, shallow breaths",
    "sad": "eyes down, a quiet voice, no smile",
    "depressed": "a flat face, moving slowly, not looking after themselves",
    "grieving": "red eyes, a blank stare, moving slowly",
    "embarrassed": "flushed, looking anywhere but at people",
    "lonely": "looking up when someone passes, then away again",
    "restless": "pacing, tapping, can't settle",
    "cheerful": "smiling, a light step",
    "playful": "a grin, can't stand still",
    "romantic": "soft eyes, a small smile",
}
HIDES_IT = {"secretive", "high_self_control"}


def looks(c):
    if (c.get("activity") or {}).get("type") == "sleep" or c.get("alive") is False:
        return ""
    from systems.self_pity import shows
    pity = shows(c)
    face = BY_STATE.get(mind(c), "")
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    if face and traits & HIDES_IT:
        face = "keeping a straight face, though not quite managing it"
    return "; ".join(x for x in (face, pity) if x)
