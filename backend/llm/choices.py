"""
llm/choices.py -- the larger decisions someone is weighing up (systems/pending_choices.py). Plain data in, plain data out.
"""

import re

from llm.topic_reader import _ask
from llm.llm_gate import PRIORITY_BACKGROUND

_KINDS = "job, study, home, purchase, travel, family, relationship, health, project, lifestyle"


def _field(raw, name):
    m = re.search(rf"^\W*{name}\W*:\s*(.+)$", raw or "", re.I | re.M)
    return m.group(1).strip().strip('*"').strip() if m else ""


def idea(req):
    """{"what", "kind", "why"} or None."""
    no = "; ".join(req.get("not") or [])
    raw = _ask("You know people well. You come up with one realistic, larger decision this person could be weighing up in their life right now. "
               "Nothing criminal or harmful, and no small errands. Three lines only.",
               f"{req['about']}.\n" + (f"Not one of these: {no}.\n" if no else "") + "\nWHAT: the decision in 3 to 9 words, starting with a verb "
               f"(\"look for a new job\")\nKIND: one of {_KINDS}\nWHY: why, in a few words", tokens=80, priority=PRIORITY_BACKGROUND)
    what = _field(raw, "WHAT").rstrip(".?")
    if len(what) < 6:
        return None
    kind = _field(raw, "KIND").lower()
    return {"what": what[:1].lower() + what[1:90], "kind": next((k for k in _KINDS.split(", ") if k in kind), "lifestyle"), "why": _field(raw, "WHY")[:140]}


def pros_and_cons(req):
    """{"pros": [...], "cons": [...]} or None."""
    raw = _ask("You help someone weigh up a decision, from what you know of their life. Two lines only.",
               f"{req['about']}.\n{req['name']} is thinking about this: {req['what']}.\n\nPROS: two or three short ones for this person, separated by ;\n"
               "CONS: two or three short ones, separated by ;", tokens=140, priority=PRIORITY_BACKGROUND)
    split = lambda t: [x.strip(" .-")[:90] for x in t.split(";") if x.strip(" .-")][:3]
    pros, cons = split(_field(raw, "PROS")), split(_field(raw, "CONS"))
    return {"pros": pros, "cons": cons} if pros and cons else None
