"""
systems/text_clean.py -- small text clean-ups shared by the speech and conversation-log paths.
"""

import re

_QUOTES = '"“”„«»'

# What a model writes on its SAY line when it means "nothing" -- said aloud, it came out as a character saying "None"
# (live, 2026-11-01: "Kathleen: None").
_PLACEHOLDERS = {"none", "n/a", "na", "null", "nil", "nothing", "-", "--", "...", "…", "(none)", "[none]", "<none>",
                 "no speech", "silence", "(silence)", "*silence*", "nothing to say", "(nothing)", "empty"}


_LABELS = re.compile(r"^\W{0,2}([a-z_]{3,20})\s*([|/])\s*([a-z_]{3,20})\W{0,2}?(?:\s*:\s*|\s+)(?=\S)", re.I)


def without_labels(text, name=None):
    """The line without what the model wrote in front of it: the speaker's own name (Elena: "Theo! ..."), and what the line does
    ("Escalate|challenge: You don't know?", "inquiry/choices I need to know ..."). Live 2027-01-01: all of it was spoken."""
    t = str(text or "").strip()
    first = str(name or "").split(" ")[0]
    if first:
        t = re.sub(rf"^\W{{0,3}}{re.escape(first)}(?:\s+[A-Z][\w'-]+)?\s*:\s*(?=\S)", "", t)
    m = _LABELS.match(t)
    if m:
        from llm.talk_script import ACTS, MOVES
        from systems.conversation_acts import LABEL
        if m.group(2) == "|" or m.group(1).lower() in {*ACTS, *MOVES, *LABEL} - {"answer", "question"}:
            t = t[m.end():]
    return t


def clean_utterance(text):
    """A spoken line without the quotation marks wrapped around it. The model often writes its SAY in quotes, a retried or
    repeated line comes back with another pair around the first (""How's the morning?"" ...), and the log then shows them all.
    Leading and trailing runs of quote marks are removed when what is between them holds no quote mark of its own; a line that
    quotes someone inside it ("Hi," she said, "bye.") is left alone."""
    t = (text or "").strip()
    if not t:
        return t
    start = 0
    while start < len(t) and t[start] in _QUOTES:
        start += 1
    end = len(t)
    while end > start and t[end - 1] in _QUOTES:
        end -= 1
    inner = t[start:end].strip()
    if any(q in inner for q in _QUOTES):
        return t
    if inner.lower().strip(" .!*_") in _PLACEHOLDERS or inner.lower() in _PLACEHOLDERS:
        return ""                                   # a placeholder for "no line" -- nothing is said
    return inner
