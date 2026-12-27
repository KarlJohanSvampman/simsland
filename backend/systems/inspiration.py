"""
systems/inspiration.py -- how inspired someone is to make something, and what does it for them.

The user (2026-12-27): "characters can have different sources of inspiration" -- company, time alone, being out of the
house, nature, sexual release, or hardship: going without, conflict, heartbreak; drink and drugs boost it for a while.
(What they then make isn't touched by it, for now.)

    c["inspiration"] = {"sources": [one or two of SOURCES], "level": 0-100, "from": what lifted it last}

  sources   picked once, by their traits; set in the inspector's Persona tab.
  level     every 30 seconds (systems/lt_needs.py::lt_needs_tick) it moves toward HIGH while one of their sources is
            there and back toward LOW when none is; half the way takes about HALF_LIFE_S.
  what for  only the "creative" need: an inspired character wants to create more (priority), and is likelier to do it
            through a hobby of theirs (systems/hobby_time.py). The wish says it, so they know what would inspire them.

Release, going without, and drink and drugs count for adults only.
"""

import random

SOURCES = {
    "company": "being around people",
    "solitude": "time alone",
    "outside": "getting out of the house",
    "nature": "being out in nature",
    "release": "sexual release",
    "longing": "going without love or sex",
    "hardship": "hardship, conflict and heartbreak",
}
ADULT = {"release", "longing"}
LIKELIER = {
    "company": {"extrovert", "extroverted", "charismatic", "playful", "gossiper", "cheerful", "validation_seeking"},
    "solitude": {"introvert", "introverted", "observant", "perceptive", "focused", "rational"},
    "outside": {"adventurous", "restless", "thrill_seeker", "curious", "spontaneous"},
    "nature": {"nature_lover", "calm", "spiritual", "compassionate"},
    "release": {"high_libido", "sexually_confident", "promiscuous", "hedonistic", "flirtatious"},
    "longing": {"romantic", "sexually_repressed", "sexually_insecure", "lonely", "infatuation_prone"},
    "hardship": {"melancholic", "cynical", "pessimistic", "self_destructive", "sensitive", "dramatic", "anxious"},
}
LOW, HIGH = 20.0, 90.0
STEP_S = 30
HALF_LIFE_S = 40 * 60
INSPIRED, UNINSPIRED = 60, 35
AFTER_RELEASE_S = 3 * 3600
STRESSED = 60
UNMET = 0.6                     # frustration of romance / intimacy from which going without is felt
BOOST = 25                      # what drink or drugs add at most, while they last
MAX_SOURCES = 3


def _adult(c):
    return (c.get("age") or 0) >= 18


def allowed(c):
    return [s for s in SOURCES if s not in ADULT or _adult(c)]


def of(c):
    """Their inspiration, given one the first time it's asked for."""
    st = c.get("inspiration")
    if not isinstance(st, dict) or not isinstance(st.get("sources"), list):
        rng = random.Random(f"{c.get('id')}:inspiration")
        traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
        pool, picked = allowed(c), []
        for _ in range(2 if rng.random() < 0.5 else 1):
            w = [1 + 3 * len(traits & LIKELIER[s]) for s in pool]
            s = rng.choices(pool, weights=w)[0]
            picked.append(s)
            pool.remove(s)
        st = c["inspiration"] = {"sources": picked, "level": (LOW + HIGH) / 2, "from": None}
    return st


def set_sources(c, sources):
    ok = allowed(c)
    of(c)["sources"] = [s for s in dict.fromkeys(sources or []) if s in ok][:MAX_SOURCES]


def _present(c, world, source):
    """Is it there right now?"""
    from systems.circumstances import _here, _n, _place
    if source == "company":
        return bool(c.get("conversation")) or len(_here(c, world)) >= 1
    if source in ("solitude", "nature"):
        if c.get("off_grid"):
            trip = c.get("_hobby_trip") or {}
            return source == "nature" and "nature" in (trip.get("needs") or [])
        from brain.actionplans.resolvers import is_outdoors, nobody_in_view
        return is_outdoors(c, world) if source == "nature" else nobody_in_view(c, world)
    if source == "outside":
        return _place(c, world) == "out"
    if source == "release":
        last = (c.get("libido_state") or {}).get("last_release_tick")
        return last is not None and world.get("tick", 0) - last < AFTER_RELEASE_S
    if source == "longing":
        lt = c.get("lt_needs") or {}
        return max(_n((lt.get(k) or {}).get("frustration")) for k in ("romance", "intimacy")) >= UNMET
    if source == "hardship":
        mood = c.get("mood") if isinstance(c.get("mood"), dict) else {}
        return _n(c.get("stress")) >= STRESSED or mood.get("polarity") == "negative" or bool(c.get("grievances"))
    return False


def tick(c, world):
    """One STEP_S of it."""
    st = of(c)
    here = next((s for s in st["sources"] if (s not in ADULT or _adult(c)) and _present(c, world, s)), None)
    share = 1 - 0.5 ** (STEP_S / HALF_LIFE_S)
    st["level"] = round(st["level"] + ((HIGH if here else LOW) - st["level"]) * share, 2)
    if here:
        st["from"] = here


def level(c):
    """0-100, with what drink or drugs add for as long as they last (adults)."""
    st = of(c)
    extra = 0
    if _adult(c):
        i = c.get("intoxication_state") or {}
        extra = BOOST * min(1.0, float(i.get("alcohol_level") or 0) + float(i.get("drug_level") or 0))
    return min(100.0, st["level"] + extra)


def say(c):
    """For the wish for a creative outlet: " You feel inspired -- time alone does that." / what would help / ""."""
    st, lv = of(c), level(c)
    if lv >= INSPIRED:
        return " You feel inspired" + (f" -- {SOURCES[st['from']]} does that to you." if st.get("from") in SOURCES else ".")
    if lv <= UNINSPIRED and st["sources"]:
        return f" You're not very inspired; what usually does it is {' or '.join(SOURCES[s] for s in st['sources'])}."
    return ""


def view(c):
    st = of(c)
    return {"sources": list(st["sources"]), "level": round(level(c)), "all": {s: SOURCES[s] for s in allowed(c)}, "most": MAX_SOURCES}
