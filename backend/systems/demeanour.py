"""
systems/demeanour.py -- what a mood looks like from the outside: face, posture, voice.

The user (2026-12-27): "not sure if we even feed the mood into facial expressions or body language as it is, and if so
if it shows for other characters, when they are described to them". It was one word ("appears withdrawn"); now those
who can see someone get what there is to see, and so does whoever writes the dialogue.

    looks(c) -> "shoulders slumped, eyes down, sighing a lot" or "" (nothing to notice, or asleep)
"""

BY_MOOD = {                                               # the mood they're in (definitions mood_templates)
    "romantic": "soft eyes, a small smile",
    "playful": "a grin, can't stand still",
    "embarrassed": "flushed, looking anywhere but at people",
    "restless": "pacing, tapping, can't settle",
    "grieving": "red eyes, a blank stare, moving slowly",
    "depressed": "a flat face, moving slowly, not looking after themselves",
}
BY_EMOTION = {
    "furious": "jaw clenched, glaring, moving hard and fast",
    "angry": "frowning, tense shoulders, a sharp voice",
    "annoyed": "a tight mouth, short answers",
    "irritable": "frowning, huffing at small things",
    "anxious": "fidgeting, eyes darting, shallow breaths",
    "fearful": "tense, wide-eyed, keeping close to the wall",
    "sad": "eyes down, a quiet voice, no smile",
    "lonely": "looking up when someone passes, then away again",
    "cheerful": "smiling, a light step",
}
HIDES_IT = {"secretive", "high_self_control"}


def looks(c):
    if (c.get("activity") or {}).get("type") == "sleep" or c.get("alive") is False:
        return ""
    from systems.self_pity import shows
    pity = shows(c)
    mood = (c.get("mood") or {}).get("id") if isinstance(c.get("mood"), dict) else None
    face = BY_MOOD.get(mood) or BY_EMOTION.get(str(c.get("emotion") or "").lower()) or ""
    traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
    if face and traits & HIDES_IT:
        face = "keeping a straight face, though not quite managing it"
    return "; ".join(x for x in (face, pity) if x)
