"""
llm/topic_reader.py -- what an opener is about, and who argued better (systems/topic_lists.py). Plain data in, plain data out.
"""

import re

from llm.llm_client import call_llm_safe
from llm.llm_gate import PRIORITY_BACKGROUND, gate_failed, run_llm_call


def _ask(system, user, who=None, tokens=40, **gate):
    try:
        raw = run_llm_call(call_llm_safe([{"role": "system", "content": system}, {"role": "user", "content": user}], char_id=who,
                                         max_tokens=tokens, use_cache=False), **gate)
        return raw if isinstance(raw, str) and not gate_failed(raw) else None
    except Exception:                                     # noqa: BLE001
        return None


def read(line, cats, meant=None, who=None):
    """(category, topic or None) of the first line of a conversation; (None, None): a practical matter, or no answer.
    cats: {category: (description, [topics])}. meant: the category they had in mind, what a bare "Hi!" leads up to."""
    listed = "\n".join(f"{k}: {d} Topics: {', '.join(t)}" for k, (d, t) in cats.items())
    raw = _ask("You sort the first line of a conversation. Answer with one category/topic from the list, or none. Nothing else.",
               f"The list:\n{listed}\nhello: only a greeting, no subject yet\nnone: something practical that has to be dealt with now (a meal is ready, "
               f"wake up, a favor, an emergency)\n\nThe line: \"{str(line)[:300]}\"\n\nWhich one?", who)
    if not raw:
        return None, None
    t = raw.strip().lower()
    if t.startswith("hello"):
        return (meant, None) if meant in cats else (None, None)
    if t.startswith("none"):
        return None, None
    for k in sorted(cats, key=len, reverse=True):
        if re.search(rf"\b{re.escape(k)}\b", t):
            return k, next((s for s in cats[k][1] if re.search(rf"\b{re.escape(s)}\b", t)), None)
    return None, None


def better_arguments(d):
    """{"winner": "a" | "b" | None, "why"}; None when there was no answer."""
    a, b = str(d["a"]).split(" ")[0], str(d["b"]).split(" ")[0]
    raw = _ask("You judge a discussion fairly: who made the better arguments, not whom you agree with. Two lines only.",
               f"{a} tried to win {b} over to this: {d['belief']}.\n\n{str(d['text'])[:3500]}\n\nWho made the better arguments?\n"
               f"WINNER: {a} | {b} | neither\nWHY: one short sentence", tokens=70, priority=PRIORITY_BACKGROUND)
    m = re.search(r"WINNER\s*:\s*\**\s*([^\n*]+)", raw or "", re.I)
    if not m:
        return None
    w = m.group(1).strip().lower()
    why = re.search(r"WHY\s*:\s*(.+)", raw, re.I)
    return {"winner": "a" if w.startswith(a.lower()) else "b" if w.startswith(b.lower()) else None, "why": why.group(1).strip() if why else ""}
