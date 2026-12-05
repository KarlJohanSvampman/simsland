"""
Turn a character's own words for a deal ("my bike for fifty bucks", "I'll take you to dinner if you tell me what Daniel
is hiding") into structured trade terms (systems/trades.py), against what each side actually has and can offer.

One strict-JSON call; the result is checked against the same lists before it is used.
"""

import json

from llm.llm_client import call_llm_safe


def _lines(rows, fmt):
    return "\n".join(fmt(r) for r in rows) or "  (none)"


def _prompt(req):
    me, other = req["giver"], req["taker"]
    return f"""{me["name"]} is proposing a deal to {other["name"]}, in their own words:
  "{req["text"]}"

Turn it into terms. Use ONLY the ids listed below.

What {me["name"]} has: ${me["cash"]:.0f} in cash, and these things:
{_lines(me["items"], lambda i: f'  {i["id"]}: {i["name"]}')}
What {other["name"]} has: ${other["cash"]:.0f} in cash, and these things:
{_lines(other["items"], lambda i: f'  {i["id"]}: {i["name"]}')}
Treats -- one of them pays for both to go and do this together, at a set time:
{_lines(req["treats"], lambda t: f'  {t["id"]}: {t["label"]} (${t["price"]:g} each)')}
People they could tell each other about:
{_lines(req["people"], lambda p: f'  {p["id"]}: {p["name"]}')}

Kinds of thing either side can put in:
  {{"kind": "money", "amount": 50}}
  {{"kind": "item", "item_id": "<id from that side's things>"}}
  {{"kind": "treat", "treat_id": "<id from treats>"}}              -- that side pays, both go together
  {{"kind": "favor", "what": "help you paint the fence", "minutes": 60}}   -- done together at a set time
  {{"kind": "info", "about_id": "<person id or null>", "topic": "what they're hiding"}}

Return STRICT JSON only:
{{"give": [what {me["name"]} gives], "get": [what {me["name"]} wants from {other["name"]}],
  "when": {{"day": "today|tomorrow|monday|...|sunday", "time": "19:00"}} or null,
  "summary": "the deal in a short phrase"}}
If it isn't a deal at all, return {{"give": [], "get": [], "when": null, "summary": ""}}."""


async def generate_trade_terms(req):
    messages = [{"role": "system", "content": "Return STRICT JSON only."},
                {"role": "user", "content": _prompt(req)}]
    out = await call_llm_safe(messages, session={"history": []}, char_id=req["giver"].get("id"))
    if isinstance(out, dict) and not out.get("error"):
        return out
    if isinstance(out, str):
        try:
            return json.loads(out[out.index("{"): out.rindex("}") + 1])
        except (ValueError, json.JSONDecodeError):
            return None
    return None
