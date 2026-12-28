"""
llm/politics_reader.py -- the political arguments made in a conversation (systems/politics_personal.py). Plain data in, plain data out.
"""

import re

from llm.llm_gate import PRIORITY_BACKGROUND
from llm.topic_reader import _ask

MOST = 8


def arguments(d):
    """{"arguments": [{"by", "area", "inclination", "way", "point", "taken"}], "better": "a" | "b" | None}; None: no answer."""
    a, b = d["a"], d["b"]
    listed = lambda x: "\n".join(f"{k}: {v}" for k, v in x.items())
    about = f"It was meant to be about: {d['category']}" + (f" / {d['topic']}" if d.get("topic") else "") + ".\n" if d.get("category") else ""
    raw = _ask("You read conversations and note the political arguments in them, neutrally: what was said, not what you think of it. Only the lines asked for.",
               f"Political inclinations:\n{listed(d['inclinations'])}\n\nAreas:\n{listed(d['areas'])}\n\nThe conversation:\n{d['text']}\n\n{about}"
               f"For each political argument that was really made, at most {MOST}, one line like this:\n"
               f"ARGUMENT: {a} or {b} | area | inclination it speaks for or against | for or against | the point in a few words | how the other took it: "
               "agrees, disagrees or neither\n"
               f"Then one last line, on how well they argued, not whom you agree with:\nBETTER: {a}, {b} or neither\n"
               "With no political argument in it, only: NONE", tokens=420, priority=PRIORITY_BACKGROUND)
    return parse(raw, d) if raw else None


def parse(raw, d):
    side = lambda t: "a" if str(t).strip(" *").lower().startswith(d["a"].lower()) else "b" if str(t).strip(" *").lower().startswith(d["b"].lower()) else None
    key = lambda t, known: next((k for k in known if k == re.sub(r"[^a-z]+", "_", str(t).lower()).strip("_")), None) or next(
        (k for k in sorted(known, key=len, reverse=True) if k.replace("_", " ") in re.sub(r"[^a-z]+", " ", str(t).lower())), None)
    out = []
    for m in re.finditer(r"ARGUMENT\W*:\s*(.+)", raw, re.I):
        f = [x.strip() for x in m.group(1).split("|")]
        if len(f) < 5:
            continue
        by, inc, way = side(f[0]), key(f[2], d["inclinations"]), "against" if "against" in f[3].lower() else "for" if "for" in f[3].lower() else None
        if not by or not inc or not way:
            continue
        took = f[5].lower() if len(f) > 5 else ""
        out.append({"by": by, "area": key(f[1], d["areas"]), "inclination": inc, "way": way, "point": f[4].strip('" ')[:90],
                    "taken": "disagrees" if "disagree" in took else "agrees" if "agree" in took else None})
    m = re.search(r"BETTER\W*:\s*([^\n]+)", raw, re.I)
    if not out and not re.search(r"\bNONE\b", raw):
        return None
    return {"arguments": out[:MOST], "better": side(m.group(1)) if m else None}
