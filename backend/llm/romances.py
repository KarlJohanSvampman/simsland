"""
llm/romances.py -- the model calls behind systems/romances.py. Pure: plain data in, cleaned data out (None when the
model couldn't answer), so each runs on a systems/bg_llm worker.

  backstory(req)  how a couple who start the sim together got there: when and where they met, their first date,
                  moving in, the engagement and wedding -- as dated milestones before the sim began.
"""

import json
import re

from llm.llm_client import call_llm_safe
from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND

KINDS = ("first_met", "first_date", "first_kiss", "together", "moved_in", "engaged", "married")


async def _backstory(req):
    a, b = req["a"], req["b"]
    kids = ", ".join(f"{n} ({age})" for n, age in req.get("children") or []) or "none"
    prompt = f"""{a['name']} ({a['age']}{', ' + a['job'] if a.get('job') else ''}) and {b['name']} ({b['age']}{', ' + b['job'] if b.get('job') else ''}) are a couple ({req['stage']}). Children: {kids}. Today is {req.get('today')}.

Write how they got here, briefly and plausibly for their ages and children (they met before the oldest child was born).
STRICT JSON:
{{"summary": <two or three sentences: how they met and got together>,
  "milestones": [<in order; only those that fit: {{"kind": <one of {', '.join(KINDS)}>, "when": <YYYY-MM or YYYY>, "text": <one short sentence>}}>]}}"""
    messages = [{"role": "system", "content": "You write short, believable life histories for characters in a life "
                                              "simulation. Return STRICT JSON only."},
                {"role": "user", "content": prompt}]
    res = await call_llm_safe(messages, session={"history": []}, char_id=None, max_tokens=500)
    if isinstance(res, dict) and res.get("error"):
        return None
    text = res.get("text", "") if isinstance(res, dict) else res
    if not isinstance(text, str) or "{" not in text:
        return None
    try:
        d = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except Exception:                                     # noqa: BLE001
        return None
    ms = []
    for m in d.get("milestones") or []:
        if not isinstance(m, dict) or m.get("kind") not in KINDS or not str(m.get("text") or "").strip():
            continue
        when = str(m.get("when") or "").strip()
        ms.append({"kind": m["kind"], "when": when if re.fullmatch(r"\d{4}(-\d{2})?", when) else None,
                   "text": str(m["text"]).strip()[:200]})
    summary = str(d.get("summary") or "").strip()[:400]
    if not summary and not ms:
        return None
    return {"summary": summary, "milestones": ms[:7]}


def backstory(req):
    r = run_llm_call(_backstory(req), priority=PRIORITY_BACKGROUND)
    return r if isinstance(r, dict) else None
