"""
systems/character_summary.py -- a character described the way a book would: who they are, in a few short paragraphs.

compile_text(c, world) puts it together from what the simulation knows: name, age, work, the description of each of
their traits (definitions["trait_templates"], or the director's own words for a trait of their own making,
c["trait_notes"]), how they talk, what they're insecure about, what their confidence rests on, what they love doing.

    c["character_summary"] = {"text", "traits": [the traits it was written from], "tick"}

Only once the director saves one is it part of what the character is told about themselves (prompt_lines, in
brain/context_builder.py's identity section). When their traits change afterwards it's marked out of date.
"""

import re

TEXT_MAX = 2500
NOTE_MAX = 300
# never about a child or a teenager -- systems/personality_profile.py keeps the traits themselves off them
SEXUAL_TRAITS = {
    "high_libido", "low_libido", "promiscuous", "flirtatious", "sexually_confident", "sexually_insecure", "demisexual",
    "sex_negative", "sexually_repressed", "sexual_shame", "sexually_shy", "asexual_tendency", "sexually_brazen",
    "infatuation_prone",
}
# fine as a trait, but its description is written about adults: only the name is used for the young
ADULT_DESCRIPTIONS = {"daydreamer", "power_gatekeeper", "authority_abuser", "career_ambitious", "controlling_partner",
                      "domestic_abuser", "emotionally_controlling", "financial_dominator", "emasculator", "codependent"}
# descriptions that go on from "She is ..."
_IS = {"deeply", "quick", "driven", "naturally", "unlikely", "pulled", "slow", "excessively", "comfortable", "anxious",
       "prone", "susceptible", "vulnerable", "frequently", "strongly", "indifferent"}


def is_minor(c):
    return c.get("age") is not None and c["age"] < 18


def _pronouns(c):
    s = str(c.get("gender_identity") or c.get("gender") or c.get("sex") or "").lower()
    if s in ("female", "woman", "girl", "f", "trans_woman", "cis_woman"):
        return "She", "her", "herself"
    if s in ("male", "man", "boy", "m", "trans_man", "cis_man"):
        return "He", "his", "himself"
    return None, "their", "themselves"


def trait_name(t, defs):
    d = (defs.get("trait_templates") or {}).get(t) or {}
    return d.get("name") or str(t).replace("_", " ")


def describe(c, world, t):
    """What a trait means, for this character ("" when nothing says)."""
    own = (c.get("trait_notes") or {}).get(t)
    if own:
        return own
    if is_minor(c) and t in ADULT_DESCRIPTIONS:
        return ""
    return (((world.get("definitions") or {}).get("trait_templates") or {}).get(t) or {}).get("description") or ""


def _sentence(c, desc, name):
    """"Stays committed to friends" -> "She stays committed to friends." """
    sub, poss, refl = _pronouns(c)
    sub = sub or c.get("first_name") or str(c.get("name") or "They").split(" ")[0]
    d = desc.strip().rstrip(".")
    d = re.sub(r"\bitself\b", refl, d)
    d = re.sub(r"\bits approach\b", f"{poss} approach", d)
    d = re.sub(r"\bown (abilities|limitations|needs?|actions|appearance)\b", rf"{poss} own \1", d)
    first = d.split(" ")[0]
    low = first.lower().strip(",;")
    rest = first.lower() + d[len(first):]
    if low == "cannot" or (low.endswith("s") and not low.endswith("ss") and low not in _IS):
        return f"{sub} {rest}."
    if low in ("rarely", "freely", "accurately", "actively", "consistently", "systematically"):
        return f"{sub} {rest}."
    if low == "frequently":
        nxt = (d.split(" ") + [""])[1]
        return f"{sub} {rest}." if nxt.endswith("s") else f"{sub} is {rest}."
    if low == "naturally":
        nxt = (d.split(" ") + [""])[1]
        return f"{sub} {rest}." if nxt.endswith("s") else f"{sub} has a {rest}."
    if low == "deeply" or low in _IS:
        return f"{sub} is {rest}."
    return f"{name[:1].upper()}{name[1:]}: {rest}."


def _join(xs):
    xs = [str(x) for x in xs]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def traits_of(c):
    out = []
    for t in list(c.get("traits") or []) + list(c.get("personality_traits") or []):
        if t not in out and not (is_minor(c) and t in SEXUAL_TRAITS):
            out.append(t)
    return out


def compile_text(c, world):
    defs = world.get("definitions") or {}
    tt = defs.get("trait_templates") or {}
    sub, poss, _ = _pronouns(c)
    first = c.get("first_name") or str(c.get("name") or "They").split(" ")[0]
    he = sub or first
    job = c.get("occupation")
    intro = f"{c.get('name') or first} is {c['age']}" if c.get("age") is not None else f"{c.get('name') or first}"
    if job and job != "none":
        intro += f" and works as {'an' if str(job)[:1].lower() in 'aeiou' else 'a'} {str(job).replace('_', ' ')}"
    school = (defs.get("school_templates") or {}).get(c.get("current_school") or "")
    if school and is_minor(c):
        intro += f" and goes to {school.get('name', 'school')}"
    if intro == (c.get("name") or first):
        intro += " lives here"
    paras, good, bad, bare = [[intro + "."], [], [], []], [], [], []
    for t in traits_of(c):
        d = describe(c, world, t)
        if not d:
            bare.append(trait_name(t, defs).lower())
            continue
        s = _sentence(c, d, trait_name(t, defs))
        pol = (tt.get(t) or {}).get("polarity")
        if (tt.get(t) or {}).get("is_cognition_core"):
            paras[0].append(s)
        else:
            (bad if pol == "negative" else good).append(s)
    paras[1] = good
    paras[2] = bad
    if bare:
        paras[1].append(f"{he} is also known for being {_join(bare)}.")
    last = paras[3]
    if c.get("speech_quirks"):
        last.append(f"You notice it in the way {he.lower() if sub else he} talks: {_join(c['speech_quirks'])}.")
    if c.get("insecurities"):
        last.append(f"{he} is insecure about {_join(c['insecurities'])}.")
    if c.get("confidence_sources"):
        last.append(f"{poss.capitalize()} confidence rests on {_join(c['confidence_sources'])}.")
    hob = [str((h.get("name") or h.get("id")) if isinstance(h, dict) else h).replace("_", " ").lower() for h in (c.get("hobbies") or [])[:4]]
    if hob:
        last.append(f"In {poss} free time {he.lower() if sub else he} likes {_join(hob)}.")
    return "\n\n".join(" ".join(p) for p in paras if p)


def save(c, world, text):
    text = str(text or "").strip()[:TEXT_MAX]
    if not text:
        c.pop("character_summary", None)
        return None
    c["character_summary"] = {"text": text, "traits": traits_of(c), "tick": world.get("tick", 0)}
    return c["character_summary"]


def read(c, world):
    s = c.get("character_summary") or {}
    now, was = traits_of(c), s.get("traits") or []
    return {"text": s.get("text") or "", "saved": bool(s), "compiled": compile_text(c, world),
            "added": [t for t in now if t not in was] if s else [], "removed": [t for t in was if t not in now] if s else []}


def prompt_lines(c):
    t = (c.get("character_summary") or {}).get("text")
    return [f"How someone who knows you well would describe you (be this person):\n{t}"] if t else []


PROSE_SYSTEM = ("You write character descriptions for a novel. From the facts given, write who this person is in one to "
                "three short paragraphs, at most 150 words, third person, present tense. Show how the traits fit together "
                "and pull against each other; plain words, no list, no headings, no invented events or people. Reply "
                "with the description only.")


def prose_messages(c, world):
    system = PROSE_SYSTEM + (" This is a child or teenager: nothing romantic or sexual." if is_minor(c) else "")
    return [{"role": "system", "content": system}, {"role": "user", "content": compile_text(c, world)}]
