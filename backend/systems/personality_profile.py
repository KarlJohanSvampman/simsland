"""
systems/personality_profile.py -- the parts of a character's personality a director sets by hand, and the record of how it changes.

    c["traits"]              personality tags (the existing list -- many systems add and remove them)
    c["personality_traits"]  personality tags picked up later (from peers, values, conditioning) -- read together
                             with c["traits"] everywhere
    c["trait_log"]           every change to either list: [{tick, when, list, added, removed, why}], newest last
    c["mood_traits"]         {mood_id: [tags]} -- traits that show only while the character is in that mood
                             (mood ids: the states of systems/states.py)
    c["speech_quirks"]       [tags] -- how they talk ("says 'like' a lot", "never swears", "trails off")
    c["insecurities"]        [tags] -- what they are insecure about ("their weight", "being smart enough")
    c["confidence_sources"]  [tags] -- what their self-confidence rests on ("their looks", "being a good parent")

All optional. A character template carries the same fields and a new character starts with its template's.

The log: systems that change traits on purpose say why (note_trait_change); anything else that changes the list is
still caught by track(), which compares it with what was last seen, every tick, per character (cheap: two short lists).
"""

LOG_KEPT = 300
TRAIT_LISTS = ("traits", "personality_traits")
TAG_FIELDS = ("speech_quirks", "insecurities", "confidence_sources")


def _when(world):
    cal = (world or {}).get("calendar") or {}
    if not cal:
        return None
    return f"{cal.get('weekday', '')} {cal.get('year', 0):04d}-{cal.get('month', 0):02d}-{cal.get('day', 0):02d} " \
           f"{cal.get('hour', 0):02d}:{cal.get('minute', 0):02d}".strip()


def _clean(tags):
    out = []
    for t in tags or []:
        t = str(t).strip()
        if t and t not in out:
            out.append(t)
    return out


def note_trait_change(c, world, added=(), removed=(), why="", field="traits"):
    """Record a change to c[field] (traits or personality_traits) that has just been made -- call it right after."""
    added, removed = _clean(added), _clean(removed)
    if not added and not removed:
        return
    log = c.setdefault("trait_log", [])
    log.append({"tick": (world or {}).get("tick", 0), "when": _when(world), "list": field, "added": added,
                "removed": removed, "why": why or "changed"})
    del log[:-LOG_KEPT]
    c.setdefault("_traits_seen", {})[field] = list(c.get(field) or [])


def keep_age_fitting(c, world):
    """No sexual traits on anyone under 18, wherever they came from. Live 2026-12-27: the traits picked up from the
    adults around them (systems/peer_influence.py) had made a 6- and a 9-year-old "sexually insecure"."""
    from systems.character_summary import SEXUAL_TRAITS, is_minor
    if not is_minor(c):
        return
    for f in TRAIT_LISTS:
        bad = [t for t in c.get(f) or [] if t in SEXUAL_TRAITS]
        if bad:
            c[f] = [t for t in c[f] if t not in SEXUAL_TRAITS]
            why = "not for someone under 18"
            if any(e.get("why") == why and set(bad) <= set(e.get("removed") or []) for e in c.get("trait_log") or []):
                c.setdefault("_traits_seen", {})[f] = list(c[f])          # said once
            else:
                note_trait_change(c, world, removed=bad, why=why, field=f)
    mt = c.get("mood_traits")
    if isinstance(mt, dict):
        for m, v in mt.items():
            if any(t in SEXUAL_TRAITS for t in v or []):
                mt[m] = [t for t in v if t not in SEXUAL_TRAITS]


def track(c, world):
    """Catch any change to the trait lists made without note_trait_change (called every tick per character)."""
    from systems.states import retire
    retire(c, world)
    keep_age_fitting(c, world)
    seen = c.get("_traits_seen")
    if not isinstance(seen, dict):                     # first look at this character: what they start with is no change
        c["_traits_seen"] = {f: list(c.get(f) or []) for f in TRAIT_LISTS}
        return
    for f in TRAIT_LISTS:
        now, was = list(c.get(f) or []), seen.get(f)
        if was is None:
            seen[f] = now
            continue
        if now == was:
            continue
        added = [t for t in now if t not in was]
        removed = [t for t in was if t not in now]
        if added or removed:
            note_trait_change(c, world, added, removed, why="changed (the cause wasn't recorded)", field=f)
        else:
            seen[f] = now                              # only the order changed


def set_traits(c, world, traits, why):
    """Replace c["traits"] and log the difference."""
    old = list(c.get("traits") or [])
    new = _clean(traits)
    c["traits"] = new
    note_trait_change(c, world, [t for t in new if t not in old], [t for t in old if t not in new], why)


def mood_traits_now(c):
    """The traits their states lend them right now (systems/states.py), with what the director wrote for the one that
    shows."""
    mood = (c.get("mood") or {}).get("id")
    own = _clean((c.get("mood_traits") or {}).get(mood)) if mood else []
    return own + [t for t in c.get("dynamic_traits") or [] if t not in own]


def effective_traits(c):
    """Their traits as they are right now: both lists plus those their current mood brings out."""
    out = _clean(list(c.get("traits") or []) + list(c.get("personality_traits") or []))
    for t in mood_traits_now(c):
        if t not in out:
            out.append(t)
    return out


def prompt_lines(c):
    """What the model is told about these (brain/context_builder.py, the identity section)."""
    lines = []
    mt = mood_traits_now(c)
    if mt:
        from systems.states import means
        name = (c.get("mood") or {}).get("name") or (c.get("mood") or {}).get("id")
        lines.append(f"In this {str(name).lower()} mood it shows that you are also: {', '.join(means(t) for t in mt)}.")
    q = _clean(c.get("speech_quirks"))
    if q:
        lines.append(f"Quirks in the way you talk (let them show in what you say): {', '.join(q)}.")
    ins = _clean(c.get("insecurities"))
    if ins:
        lines.append(f"You are insecure about: {', '.join(ins)} -- touch on these and it stings.")
    conf = _clean(c.get("confidence_sources"))
    if conf:
        lines.append(f"Your self-confidence rests on: {', '.join(conf)}.")
    return lines


def apply_template(c, template):
    """A new character from a template starts with its persona fields (character generation)."""
    for f in TAG_FIELDS:
        if template.get(f) and not c.get(f):
            c[f] = _clean(template[f])
    if template.get("mood_traits") and not c.get("mood_traits"):
        c["mood_traits"] = {m: _clean(v) for m, v in template["mood_traits"].items() if _clean(v)}


def read(c, world):
    """Everything the persona editor shows."""
    from systems.states import data
    moods = data(world).get("states") or {}
    return {
        "id": c.get("id"), "name": c.get("name"),
        "traits": list(c.get("traits") or []),
        "personality_traits": list(c.get("personality_traits") or []),
        **{f: _clean(c.get(f)) for f in TAG_FIELDS},
        "mood_traits": {m: _clean(v) for m, v in (c.get("mood_traits") or {}).items()},
        "current_mood": (c.get("mood") or {}).get("id"),
        "moods": [{"id": m, "name": t.get("name", m), "polarity": t.get("polarity"), "description": t.get("description")}
                  for m, t in moods.items()],
        "trait_log": list(c.get("trait_log") or []),
        "trait_notes": dict(c.get("trait_notes") or {}),
        "trait_info": _trait_info(c, world),
        "summary": _summary(c, world),
        "inspiration": _inspiration(c),
        "self_pity": _self_pity(c, world),
        "states": _states(c, world),
        "meters": _meters(c, world), "impressions": _impressions(c, world),
        **_skin(c, world),
        **_llm_profile_fields(c),
    }


def _trait_info(c, world):
    """Every trait there is, to pick from: {id: {name, polarity, description}} (none of the sexual ones for the young)."""
    from systems.character_summary import SEXUAL_TRAITS, is_minor
    young = is_minor(c)
    return {t: {"name": d.get("name", t), "polarity": d.get("polarity"), "description": d.get("description"),
                "kind": d.get("kind", "permanent")}
            for t, d in ((world.get("definitions") or {}).get("trait_templates") or {}).items()
            if not (young and t in SEXUAL_TRAITS)}


def _inspiration(c):
    from systems.inspiration import view
    return view(c)


def _meters(c, world):
    from systems.meters import view
    return view(c, world)


def _skin(c, world):
    from systems.belief_bias import skin_tone
    from systems.meters import section
    return {"skin_tone": skin_tone(c, world), "skin_tones": list(section(world, "skin_tones") or [])}


def _impressions(c, world):
    from systems.impressions import view
    return view(c, world)


def _states(c, world):
    from systems.states import view
    return view(c, world)


def _self_pity(c, world):
    from systems.self_pity import view
    out, now = view(c, world), world.get("tick", 0)
    for e in out["log"]:
        e["hours_ago"] = round(max(0, now - e.pop("tick")) / 3600, 1)
    if out["therapist"] is not None:
        out["therapist"] = round(max(0, out["therapist"] - now) / 86400, 1)
    return out


def _summary(c, world):
    from systems.character_summary import read as read_summary
    return read_summary(c, world)


def _llm_profile_fields(c):
    """Which model profile the character's calls go to (llm/provider.py), and what there is to pick from."""
    try:
        from llm import provider
        return {"llm_profile": c.get("llm_profile") or None, "llm_profile_in_use": provider.resolve_character(c),
                "llm_profiles": [{"name": n, "label": provider.label(n), "model": provider.model(n)}
                                 for n in provider.profile_names()],
                "llm_profile_default": provider.default_name()}
    except Exception:                                     # noqa: BLE001
        return {}


def update(c, world, payload, why="set by hand"):
    """Apply an edit from the persona editor. Only the fields present in `payload` change."""
    if "traits" in payload:
        set_traits(c, world, payload["traits"], why)
    if "personality_traits" in payload:                  # picked up from others: the director can take them out too
        old = list(c.get("personality_traits") or [])
        new = _clean(payload["personality_traits"])
        c["personality_traits"] = new
        note_trait_change(c, world, [t for t in new if t not in old], [t for t in old if t not in new], why,
                          field="personality_traits")
    if "trait_notes" in payload:                         # what a trait of the director's own making means
        have = set((c.get("traits") or []) + (c.get("personality_traits") or []))
        c["trait_notes"] = {str(t): str(v).strip()[:300] for t, v in (payload["trait_notes"] or {}).items()
                            if t in have and str(v or "").strip()}
    keep_age_fitting(c, world)
    if "inspiration_sources" in payload:
        from systems.inspiration import set_sources
        set_sources(c, payload["inspiration_sources"])
    if "summary" in payload:
        from systems.character_summary import save as save_summary
        save_summary(c, world, payload["summary"])
    for f in TAG_FIELDS:
        if f in payload:
            c[f] = _clean(payload[f])
    if payload.get("skin_tone"):
        c["skin_tone"] = str(payload["skin_tone"])[:40]
    if "mood_traits" in payload:
        c["mood_traits"] = {str(m): _clean(v) for m, v in (payload["mood_traits"] or {}).items() if _clean(v)}
    if "llm_profile" in payload:
        # their model: a profile name (llm/provider.py), or empty for "whatever the profiles file / default says"
        v = str(payload["llm_profile"] or "").strip()
        if v:
            c["llm_profile"] = v
        else:
            c.pop("llm_profile", None)
    return read(c, world)
