import json

from llm.llm_client import call_llm_safe


# Narrow-purpose LLM call, modeled on offgrid_narration.py's shape (own
# bespoke prompt, own session key, plain prose output) -- but resolved
# SYNCHRONOUSLY inside the route handler itself (see action_router.py::
# _route_examine), the same "no _scaffold(..., duration=N) wait at all"
# pattern _route_make_argument() already uses. examine used to be a flat
# 180-tick wait producing zero real content; this makes it resolve as
# fast as the LLM responds and actually teach the character something
# real, grounded in the target's own template facts.

async def generate_examine_description(c, entity_name, structured_facts, world, aims=None):
    """Returns a short (1-2 sentence) first-person observation, or None on any failure -- caller falls back to a
    deterministic, fact-grounded sentence in that case.

    Looked at in the light of what the character is after right now (aims), and of the signs of who used it and for
    what -- not an explanation of what the thing is or how it works: they know what a fridge is. Live (2026-12-04):
    characters examined an appliance and then explained to themselves what it does."""
    session = {"history": []}

    def _v(v):
        return "; ".join(map(str, v)) if isinstance(v, (list, tuple)) else v

    facts_line = "\n".join(f"  {k}: {_v(v)}" for k, v in structured_facts.items() if v not in (None, "", [])) \
        or "  (nothing further)"
    aims_line = "\n".join(f"  - {a}" for a in (aims or [])) or "  (nothing in particular)"

    prompt = f"""
You are {c.get("name", "someone")}, taking a closer look at: {_readable_name(entity_name)}
What you can see about it:
{facts_line}
What you're after right now:
{aims_line}

In one or two sentences, first person, say what you notice that MATTERS to you: whether this can help with what you're
after (and how), or what the signs on it tell you -- whose it is, who used it last and what they were doing. Do NOT
explain what the thing is or how it works in general; you already know that. If nothing about it matters to you right
now, say so briefly. Ground it in what you can see; don't invent things. Prose only, no quotation marks around it.
"""

    messages = [
        {
            "role": "system",
            "content": (
                "Write a short, first-person observation of what someone notices about a thing they're looking at "
                "closely, as it bears on what they want. Prose only."
            ),
        },
        {"role": "user", "content": prompt},
    ]

    result = await call_llm_safe(messages, session=session, char_id=c.get("id"))

    if isinstance(result, dict) and result.get("error"):
        return None
    if not isinstance(result, str) or not result.strip():
        return None
    return result.strip()


def _readable_name(entity_name):
    return str(entity_name).replace("_", " ").strip()


def fallback_examine_description(entity_name, structured_facts):
    """Deterministic, never-blank fallback -- built directly from
    whatever real facts are available, matching this codebase's
    universal no-blank-fallback rule."""
    category = structured_facts.get("category")
    description = structured_facts.get("description")
    edible = structured_facts.get("edible")
    name = _readable_name(entity_name)

    if category:
        article = "an" if category[:1].lower() in "aeiou" else "a"
        text = f"{name.capitalize()} -- {article} {category}."
    else:
        text = f"{name.capitalize()}."
    if description:
        text += f" {description}"
    if structured_facts.get("whose"):
        text += f" It's {structured_facts['whose']}." if structured_facts["whose"] == "yours" else f" It {structured_facts['whose']}."
    if structured_facts.get("inside"):
        text += f" Inside: {structured_facts['inside']}."
    for line in structured_facts.get("signs_of_use") or []:
        text += f" {line}."
    if edible is True:
        text += " Looks edible."
    elif edible is False:
        text += " Not edible."
    return text
