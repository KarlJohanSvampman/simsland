"""
llm/projects.py -- the model calls behind systems/projects.py. Pure: plain data in, cleaned data out (None when the
model couldn't answer), so each runs on a systems/bg_llm worker.

  structure(req)  a new project from a sim's words: title, description, kind, class, goal, rhythm, who to ask
  plan(req)       the plan agreed while Planning: rhythm, goal and deadline, responsibilities, first tasks, agenda
  meeting(req)    a meeting held: what was said and decided, tasks, votes, how each member now sees it
"""

import json
import re

from llm.llm_client import call_llm_safe
from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND

KINDS = ("private", "school", "work")
CLASSES = ("on_demand", "recurring", "one_time_deadline")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

_SYSTEM = ("You keep the records of shared projects in a life simulation: a film two kids are making, a weekly game "
           "night, a garden, a band, a school assignment, a product at work. Be concrete and brief, keep to what the "
           "people said, invent nothing they didn't agree. Return STRICT JSON only.")


async def _ask(prompt, max_tokens=700):
    messages = [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": prompt}]
    result = await call_llm_safe(messages, session={"history": []}, char_id=None, max_tokens=max_tokens)
    if isinstance(result, dict) and result.get("error"):
        return None
    text = result.get("text", "") if isinstance(result, dict) else result
    if not isinstance(text, str) or "{" not in text:
        return None
    try:
        return json.loads(text[text.index("{"):text.rindex("}") + 1])
    except Exception:                                     # noqa: BLE001
        return None


def _run(coro):
    r = run_llm_call(coro, priority=PRIORITY_BACKGROUND)
    return r if isinstance(r, dict) else None


def _s(v, n):
    v = str(v or "").strip()
    return v[:n] if v and v.lower() not in ("null", "none", "n/a") else ""


def _date(v):
    v = _s(v, 10)
    return v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else None


def _hhmm(v):
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", _s(v, 5))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def clean_rhythm(r):
    """{"days": [0..6], "start": "HH:MM", "minutes": int} or None."""
    if not isinstance(r, dict):
        return None
    days = []
    for d in r.get("days") or []:
        d = str(d).strip().lower()
        for i, w in enumerate(WEEKDAYS):
            if d[:3] == w[:3] and i not in days:
                days.append(i)
    start = _hhmm(r.get("start"))
    if not days or not start:
        return None
    try:
        minutes = max(20, min(240, int(r.get("minutes") or 60)))
    except (TypeError, ValueError):
        minutes = 60
    return {"days": sorted(days), "start": start, "minutes": minutes}


def _names(v, n=6):
    return [_s(x, 60) for x in (v or []) if _s(x, 60)][:n]


# ── a new project from someone's words ──────────────────────────────────────────────────────────────────────────────

async def _structure(req):
    prompt = f"""{req['name']} ({req['age']}) wants to start something: "{req['words']}"
Today is {req['today']} ({req['weekday']}). People they know: {', '.join(req.get('known') or []) or '(nobody listed)'}.
{('They work at ' + req['employer'] + '.') if req.get('employer') else ''}

Describe it as a project. STRICT JSON:
{{"title": <2-6 words>, "description": <what they mean to do, one or two sentences>,
  "kind": <"private" (leisure, a hobby), "school" or "work">,
  "class": <"on_demand" (whenever they feel like it), "recurring" (a fixed rhythm) or "one_time_deadline" (done by a date)>,
  "goal": <what "done" means, if it has an end; else null>, "deadline": <YYYY-MM-DD if a date was given or implied, else null>,
  "rhythm": <for recurring: {{"days": [weekday names], "start": "HH:MM", "minutes": <length>}}, else null>,
  "ask": <names of people they said they'd like to do it with, [] if none>}}"""
    d = await _ask(prompt, 400)
    if not isinstance(d, dict) or not _s(d.get("title"), 60):
        return None
    k, c = str(d.get("kind") or "").lower(), str(d.get("class") or "").lower()
    return {"title": _s(d["title"], 60), "description": _s(d.get("description"), 300),
            "kind": k if k in KINDS else "private", "class": c if c in CLASSES else "on_demand",
            "goal": _s(d.get("goal"), 200), "deadline": _date(d.get("deadline")),
            "rhythm": clean_rhythm(d.get("rhythm")), "ask": _names(d.get("ask"))}


def structure(req):
    return _run(_structure(req))


# ── the plan ────────────────────────────────────────────────────────────────────────────────────────────────────────

async def _plan(req):
    prompt = f"""Project "{req['title']}" ({req['kind']}): {req['description']}
Leader: {req['leader']}. Members: {', '.join(req['members'])}. Today is {req['today']} ({req['weekday']}).
{('What the leader proposed: "' + req['words'] + '"') if req.get('words') else 'Nobody has written a plan yet: make a sensible one from what is known.'}
What has been said about it:
{chr(10).join('- ' + l for l in req.get('log') or []) or '(nothing yet)'}

The plan they agree. STRICT JSON:
{{"class": <"on_demand", "recurring" or "one_time_deadline">,
  "rhythm": <for recurring: {{"days": [weekday names], "start": "HH:MM", "minutes": <length>}}, else null>,
  "goal": <what "done" means, or null>, "deadline": <YYYY-MM-DD or null>,
  "shared": <responsibilities everyone has, 0-3 short lines>,
  "responsibilities": {{<member name>: [<what's theirs to do, 0-3 short lines>]}},
  "tasks": [<first things to do: {{"title": <a few words>, "assignee": <member name or null for anyone>}}>],
  "agenda": <for recurring: the standing items of each meeting, 1-3 short lines; else []>,
  "intention": <what the project means to do next, a few words>}}"""
    d = await _ask(prompt, 700)
    if not isinstance(d, dict):
        return None
    c = str(d.get("class") or "").lower()
    resp = {}
    for nm, lines in (d.get("responsibilities") or {}).items() if isinstance(d.get("responsibilities"), dict) else []:
        resp[_s(nm, 60)] = [_s(x, 120) for x in (lines or []) if _s(x, 120)][:3]
    tasks = [{"title": _s(t.get("title"), 100), "assignee": _s(t.get("assignee"), 60) or None}
             for t in d.get("tasks") or [] if isinstance(t, dict) and _s(t.get("title"), 100)][:6]
    return {"class": c if c in CLASSES else None, "rhythm": clean_rhythm(d.get("rhythm")),
            "goal": _s(d.get("goal"), 200), "deadline": _date(d.get("deadline")),
            "shared": [_s(x, 120) for x in d.get("shared") or [] if _s(x, 120)][:3],
            "responsibilities": resp, "tasks": tasks,
            "agenda": [_s(x, 120) for x in d.get("agenda") or [] if _s(x, 120)][:3],
            "intention": _s(d.get("intention"), 100)}


def plan(req):
    return _run(_plan(req))


# ── a meeting ───────────────────────────────────────────────────────────────────────────────────────────────────────

async def _meeting(req):
    prompt = f"""A meeting of the project "{req['title']}": {req['description']}
Run by {req['leader']}. There: {', '.join(req['present'])}. Not there: {', '.join(req['absent']) or 'nobody'}.
Goal: {req.get('goal') or '(none set)'}. What it means to do next: {req.get('intention') or '(not set)'}
Agenda:
{chr(10).join('- ' + a for a in req.get('agenda') or []) or '- how it is going and what to do next'}
Open tasks:
{chr(10).join('- ' + t for t in req.get('tasks') or []) or '(none)'}
Blockers:
{chr(10).join('- ' + b for b in req.get('blockers') or []) or '(none)'}
Votes to settle (id: what):
{chr(10).join('- ' + v for v in req.get('votes') or []) or '(none)'}
About the people there:
{chr(10).join('- ' + p for p in req.get('people') or [])}

What happened at it, as the people they are. STRICT JSON:
{{"summary": <two or three sentences: what was talked about and decided>,
  "decisions": [<short lines>],
  "tasks": [<new tasks: {{"title": <a few words>, "assignee": <a name there, or null>}}>],
  "done": [<titles of open tasks someone said are finished>],
  "votes": {{<vote id>: <"yes" or "no">}},
  "views": {{<name>: <what they now think of the project, one short line>}},
  "intention": <what the project means to do next, or null if unchanged>,
  "conclude": <true only if they agreed the project is over>}}"""
    d = await _ask(prompt, 800)
    if not isinstance(d, dict) or not _s(d.get("summary"), 400):
        return None
    votes = {str(k): ("yes" if str(v).lower().startswith("y") else "no") for k, v in (d.get("votes") or {}).items()} \
        if isinstance(d.get("votes"), dict) else {}
    views = {_s(k, 60): _s(v, 160) for k, v in (d.get("views") or {}).items() if _s(v, 160)} \
        if isinstance(d.get("views"), dict) else {}
    return {"summary": _s(d["summary"], 400), "decisions": [_s(x, 140) for x in d.get("decisions") or [] if _s(x, 140)][:5],
            "tasks": [{"title": _s(t.get("title"), 100), "assignee": _s(t.get("assignee"), 60) or None}
                      for t in d.get("tasks") or [] if isinstance(t, dict) and _s(t.get("title"), 100)][:5],
            "done": [_s(x, 100) for x in d.get("done") or [] if _s(x, 100)][:5],
            "votes": votes, "views": views, "intention": _s(d.get("intention"), 100),
            "conclude": bool(d.get("conclude"))}


def meeting(req):
    return _run(_meeting(req))
