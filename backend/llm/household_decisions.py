"""
The AI calls behind household plans, budgets and votes (systems/formal_suggestions.py, systems/life_plans.py):

  structure_suggestion  a sim's words -> a problem statement and 2-4 alternatives (when the game has no standard ones)
  classify_plan         a sim's words -> which kind of long-term plan, a title, and its details
  cast_vote             one voter's choice among the alternatives, with one line why (runs on a bg_llm worker)
  advisor_note          the financial advisor's short written advice on a plan or the budget

Strict JSON in each case; plain data in, plain data out.
"""

import json

from llm.llm_client import call_llm_safe


def _json(out):
    if isinstance(out, dict) and not out.get("error"):
        return out
    if isinstance(out, str):
        try:
            return json.loads(out[out.index("{"): out.rindex("}") + 1])
        except (ValueError, json.JSONDecodeError):
            return None
    return None


async def _ask(prompt, char_id=None, system="Return STRICT JSON only."):
    out = await call_llm_safe([{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                              session={"history": []}, char_id=char_id)
    return _json(out)


async def structure_suggestion(req):
    p = f"""{req["name"]} wants to put this to their household ({", ".join(req["voters"])}) for a vote:
  "{req["text"]}"
Household money: about ${req.get("income", 0):.0f} a month coming in, ${req.get("savings", 0):.0f} saved.

Write it as a short problem statement and 2-4 concrete alternatives to vote on (one of them may be to leave things as
they are). Return STRICT JSON only:
{{"statement": "one or two sentences", "alternatives": ["...", "..."]}}"""
    return await _ask(p, req.get("id"))


async def classify_plan(req):
    kinds = ", ".join(req["kinds"])
    p = f"""{req["name"]} has an idea for their household, in their own words:
  "{req["text"]}"
Which kind of long-term plan is it? Kinds: {kinds}.
Return STRICT JSON only:
{{"kind": "one of the kinds", "title": "a short name for it", "destination_or_item": "where to, or what, if said",
  "nights": 0, "quality": "budget|standard|luxury", "for_whom": "a name, if it's for one person (e.g. a child's college)"}}"""
    return await _ask(p, req.get("id"))


async def _vote(req):
    alts = "\n".join(f'  {a["id"]}: {a["label"]}' for a in req["alternatives"])
    others = "\n".join(f"  {o}" for o in req.get("heard") or []) or "  (no one else has said anything yet)"
    p = f"""You are {req["name"]}. Traits: {", ".join(req.get("traits") or []) or "-"}. Mood: {req.get("emotion") or "-"}.
Your household is deciding: {req["statement"]}
Money: ${req.get("income", 0):.0f} a month in, ${req.get("savings", 0):.0f} saved{req.get("money_note", "")}.
What the others said:
{others}
The choices:
{alts}

Which do you vote for? Decide as yourself -- your traits, worries and what you want. Return STRICT JSON only:
{{"choice": "<id>", "why": "one short first-person line"}}"""
    return await _ask(p, req.get("id"))


def cast_vote(req):
    """Blocking; on a bg_llm worker."""
    from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND
    out = run_llm_call(_vote(req), priority=PRIORITY_BACKGROUND)
    return out if isinstance(out, dict) and not out.get("error") else None


async def advisor_note(req):
    p = f"""You are a financial advisor at the local accounting firm, advising the {req["family"]} household.
Their numbers: income ${req["income"]:.0f}/month, fixed costs ${req["fixed"]:.0f}/month, saving ${req["saving"]:.0f}/month,
${req["savings"]:.0f} saved, loans {req["loans"]}, stocks worth ${req["stocks"]:.0f}.
They ask about: {req["about"]}
{req.get("plan_line", "")}

Give short, plain, practical advice (3-4 sentences): what they can afford, how long saving would take (a long-term
plan is saved for, never borrowed for), whether selling stock makes sense, and one thing to cut back on if needed. Return STRICT JSON only:
{{"advice": "...", "recommended_monthly_saving": 0}}"""
    return await _ask(p)
