"""
systems/opening_line.py -- whoever starts a conversation doesn't start it by putting it off.

Live 2026-12-29: "Julian, can I ask you something? I've been trying to cook dinner, but I keep getting distracted thinking about our issues.
Can we please talk about this later when I'm not trying to focus on cooking?" -- said by Amara, who had just gone up to him, as if he had
been the one who came to her.

    tidy(text)              the line without the sentences that put it off; None when nothing else was in it
    starting(world, a, b)   nothing has been said between them in a conversation that is still going
"""

import re

_THIS = r"(?:this|that|it|these things|those things|our (?:issues?|problems?|situation))"
_LATER = (r"(?:later|another (?:time|day)|some other time|not (?:right )?now|when (?:i'?m|i am|we'?re|things are|i'?ve|i have)\b[^.!?]*"
          r"(?:not|less|done|finished|calmer|free|more time)|after i'?m (?:done|finished))")
_PUTS_OFF = [re.compile(p, re.I) for p in (
    rf"\b(?:talk|chat|speak|discuss|deal with|go into|get into|do|have|continue|save|leave|finish)\b[^.!?]*\b{_THIS}\b[^.!?]*\b{_LATER}",
    rf"\b(?:talk|chat|speak|discuss|deal with|go into|get into|have this conversation)\b[^.!?]*\blater,? when (?:i'?m|i am) (?:not|less|done)",
    rf"\b(?:can'?t|cannot|don'?t (?:want|have (?:the )?(?:time|energy))|not (?:ready|able))\b[^.!?]*\b(?:talk|discuss|deal|do|go into|get into|for)\b"
    rf"[^.!?]*\b{_THIS}\b[^.!?]*\b(?:right now|now|at the moment|tonight|today)\b",
    r"^\W*(?:(?:please|\w+),? )?(?:not (?:right )?now|can (?:it|this|that) wait|(?:can|could) (?:we|you) (?:please )?(?:do this later|not do this now))\b[^.!?]*[.!?]*$",
)]
_SENTENCE = re.compile(r"[^.!?]+(?:[.!?]+[\"')]*|$)\s*")
_ASIDE = re.compile(r"^\W*(?:(?:hey|hi|hello|oh|look|listen|um|so|sorry|please|okay|ok)\b|can i (?:ask|tell) you something|can we talk|we need to talk"
                    r"|got a (?:minute|second|sec)|do you have a (?:minute|second|moment)|\w+(?=\W*$)|\w+(?=,))\W*", re.I)


def _says_something(text):
    """More than a name, a greeting or "can I ask you something?"."""
    rest = str(text or "")
    while True:
        cut = _ASIDE.sub("", rest, count=1)
        if cut == rest:
            return len(rest.split()) >= 3
        rest = cut


def tidy(text):
    text = str(text or "").strip()
    parts = _SENTENCE.findall(text.replace("\u2019", "'"))
    keep = [p for p in parts if not any(r.search(p.strip()) for r in _PUTS_OFF)]
    if len(keep) == len(parts):
        return text
    rest = "".join(keep).strip()
    return rest if _says_something(rest) else None


# Live 2027-01-01, Elena to Theo, who stood in front of her: "Theo! Where are you? You're supposed to be here by now!" -- and the whole
# conversation was about Theo being there.
_WHERE_ARE_YOU = re.compile(r"\bwhere (?:the \w+ )?(?:are|were|have) you\b(?!\s+(?:go|head|tak|think|plan|from|on|at|with|put|all (?:day|night|morning)))(?:\s+(?:been|now|at))*\W*$"
                            r"|\b(?:you(?:'re| are| were)? (?:supposed|meant) to be|you should(?: be|'ve been| have been)) here\b(?:\W+(?:by now|now|already))?\W*$"
                            r"|\bare you (?:here|home|there)\b\W*$|^\W*(?:come|get) (?:over )?here\b(?: (?:now|right now|please))?\W*$", re.I)
_JUST_A_NAME = re.compile(r"^\W*(?:(?:hey|hi|hello|oh)\W+)?[\w'-]+\W*$", re.I)


def in_front(c, other_id):
    return any(p.get("id") == other_id for p in (c.get("perception") or {}).get("visible_people") or [])


def they_are_here(text):
    """What is left to say to someone who is in front of them, without asking where they are. None when that was all of it."""
    parts = _SENTENCE.findall(str(text or "").replace("\u2019", "'"))
    keep = [p for p in parts if not _WHERE_ARE_YOU.search(p.strip())]
    if len(keep) == len(parts):
        return text
    return "".join(keep).strip() if any(not _JUST_A_NAME.match(p) for p in keep) else None


def starting(world, a_id, b_id, medium="in_person"):
    for conv in (world.get("conversations") or {}).values():
        if conv.get("active") and set(conv.get("participants") or []) >= {a_id, b_id} and conv.get("history") \
                and (conv.get("medium") or "in_person") == medium:
            return False
    return True
