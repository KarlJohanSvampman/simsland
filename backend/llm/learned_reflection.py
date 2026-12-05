"""
"I just found out something about X -- if it's true, what does it do to how I feel about them?"

One narrow, strict-JSON call per thing learned about another character (systems/learned_about.py): what they read on
someone's phone, what a trace on the computer showed, what someone told them. Plain data in, plain data out -- it runs
on a bg_llm worker, off the tick.
"""

import json

from llm.llm_client import call_llm_safe

MAX_SHIFT = 8


def _prompt(req):
    me, them = req["person"], req["subject"]
    rel = them.get("relationship") or {}
    rel_line = ", ".join(f"{k} {v:+.0f}" if isinstance(v, (int, float)) else f"{k} {v}" for k, v in rel.items()) or "no history"
    return f"""You are {me.get("name")}. Traits: {", ".join(me.get("traits") or []) or "-"}. Mood: {me.get("emotion") or "-"}.

Something new about {them.get("name")} ({them.get("role") or "someone you know"}):
  "{req["fact"]}"
How you learned it: {req["source"]}.
How sure you are it's true: {req.get("believe", 1.0):.0%}.

Where you stand with {them.get("name")} now: {rel_line}.
What you already think of them: {them.get("impression") or "(nothing in particular)"}

Assuming it is true (as far as you believe it), how does this make you feel about {them.get("name")}, and does it change
your relationship? Most things change little or nothing -- only move the numbers when it genuinely matters to you, in
your own way (your traits, what you already think of them). It may also mean nothing at all.

Return STRICT JSON only:
{{"feeling": "one or two words",
  "thought": "one short first-person sentence -- what you make of it",
  "changes_things": true or false,
  "friendship": 0, "trust": 0, "respect": 0, "attraction": 0,
  "want": "something you now want to do about it, in a few words, or empty"}}
Each number is a change from -{MAX_SHIFT} to +{MAX_SHIFT}; 0 when it doesn't change."""


async def generate_learned_reflection(req):
    messages = [{"role": "system", "content": "Return STRICT JSON only."},
                {"role": "user", "content": _prompt(req)}]
    out = await call_llm_safe(messages, session={"history": []}, char_id=(req.get("person") or {}).get("id"))
    if isinstance(out, dict) and not out.get("error"):
        return out
    if isinstance(out, str):
        try:
            s = out[out.index("{"): out.rindex("}") + 1]
            return json.loads(s)
        except (ValueError, json.JSONDecodeError):
            return None
    return None
