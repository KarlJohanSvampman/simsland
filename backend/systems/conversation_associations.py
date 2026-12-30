"""
systems/conversation_associations.py -- "Oh, that reminds me..." (design doc, "Spontaneous associations").

Hearing something can remind someone of something else: "I went to the beach yesterday." -- "Oh, that reminds me,
have you heard from Peter?" Memories, people, places and events are linked by what they share: the topic tags
memories get when written (systems/conversation_topics.py::tag_text), their tags and their words. When the
conversation's topic or subject touches one of a participant's linked memories, they may be reminded of it -- a
`relate` move (a similar experience of their own) or, when the memory is about someone the other also knows, a
`redirect` toward that person.

    reminded_of(c, other, world, topic_id, subject) -> {"text", "person", "move"} | None
"""

import re

from systems import conversation_registry as REG

STRONG = 0.8                     # how close the link must be for it to come to mind
LOOK_BACK = 160
_STOP = {"the", "and", "with", "about", "that", "this", "have", "been", "from", "their", "they", "them", "what",
         "when", "your", "some", "more", "just", "talked", "today", "yesterday"}


# the game's own notes on how an activity went ("timed out after <1 min of ? planned -- stuck in the walking phase"): nobody remembers that
_NOTE = re.compile(r"timed out after|stuck in the \w+ phase|min of \S+ planned|no_target|\bprop_[0-9a-f]{6}", re.I)


def _words(text):
    return {w for w in re.findall(r"[a-z]{4,}", str(text or "").lower()) if w not in _STOP}


def _clause(text, n=100):
    t = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".")
    t = t[:1].lower() + t[1:] if t[:2] != "I " else t
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def reminded_of(c, other, world, topic_id=None, subject=None, rng=None):
    topic = REG.topics().get(topic_id) or {}
    category = (topic_id or "").split(".")[0]
    hooks = _words(subject) | {w for k in topic.get("keywords") or [] for w in _words(k)}
    chars = world.get("characters") or {}
    other_knows = set((other.get("relationships") or {}).keys())
    best, best_score = None, 0.0
    now = int(world.get("tick", 0) or 0)
    for m in (c.get("memories") or [])[-LOOK_BACK:]:
        if not isinstance(m, dict) or m.get("conv_id"):
            continue                                      # not what they said to each other
        text = m.get("text") or m.get("content")
        if not text or _NOTE.search(str(text)):
            continue
        mw = _words(text)
        if subject and len(mw & _words(subject)) >= max(2, len(_words(subject)) - 1):
            continue                                      # that's the subject itself, not something it brings to mind
        tops = m.get("topics") or []
        score = 0.0
        if topic_id and topic_id in tops:
            score += 1.0
        elif category and any(str(t).startswith(category + ".") for t in tops):
            score += 0.6
        overlap = len(hooks & (mw | {str(t).lower() for t in m.get("tags") or []}))
        score += 0.5 * min(3, overlap)
        if score <= 0:
            continue
        people = [p for p in m.get("people") or [] if p in chars and p not in (c.get("id"), other.get("id"))]
        mutual = [p for p in people if p in other_knows]
        if mutual:
            score += 0.5
        age_days = max(0.0, (now - int(m.get("tick") or 0)) / 86400)
        score *= (0.5 + float(m.get("importance") or 0.4)) / (1 + age_days / 10)
        if score > best_score:
            best_score = score
            best = (m, mutual[0] if mutual else None)
    if not best or best_score < STRONG:
        return None
    m, person = best
    return {"text": _clause(m.get("text") or m.get("content")),
            "person": (chars.get(person) or {}).get("name") if person else None,
            "move": "redirect" if person else "relate"}
