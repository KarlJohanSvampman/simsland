"""
systems/belief_bias.py -- what someone believes decides how things strike them, prejudice included.

The user (2026-12-28): "for each belief I want to specify impressions along with either a wildcard for all characters, or household
members, spouse, children, parent but also the possibility to specify a character trait (either of mind or appearance) or any
property such as sexual orientation, skin color, level of obesity, even gender and finally any number of tags that will cause these
impressions ... so beliefs then determine what things will cause certain impressions more likely for certain characters".

    definitions.json belief_templates[belief]["impressions"] = [rule, ...], each:
        impressions  {impression id: how much likelier, 1-100 (negative: that much less likely)}
        about        who it holds for: "everyone" (or left out), or any of household, spouse, children, parents, siblings, family,
                     friends, strangers
        has          {property: value, or a list of which any will do}; every property named must fit. PROPS below, or anything
                     else on the character ("job.title", {"min": 60} for a number). "same" / "different": compared to their own
        tags         any of these must be involved: a conversation's tags (llm/conversation_tags.py is told which ones matter to
                     someone), or a seen activity's id, category and own "tags"
    Everything a rule names must fit; for either-or, write two rules.

What doesn't show (HIDDEN: orientation, gender identity, beliefs) counts only once they know the person. It is put to the AI that
picks the impressions (systems/impressions.py): a leaning, not a dice roll and not a verdict.
"""

HIDDEN = {"sexual_orientation", "gender_identity", "belief", "religion"}
PRIVATE_TRAITS = {"giant_penis", "micro_penis", "hyperactive_libido", "asexual", "incontinent"}
KNOWN_FROM = 40                       # familiarity
FATNESS = ((0.15, "underweight"), (0.30, "slim"), (0.50, "average"), (0.70, "overweight"), (9, "obese"))
CHILD, PARENT, SIBLING = {"child", "step_child", "adoptive_child", "ward"}, {"parent", "step_parent", "adoptive_parent", "guardian"}, {"sibling", "half_sibling", "step_sibling"}
MOST_TAGS = 60


def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _list(v):
    return [] if v is None else list(v) if isinstance(v, (list, tuple, set)) else [v]


def _norm(v):
    return " ".join(str(v).lower().replace("_", " ").replace("-", " ").split())


def _templates(world):
    from systems.meters import section
    return section(world, "belief_templates")


def rules(c, world):
    """[(belief id, name, rule)] of what they believe."""
    t = _templates(world)
    return [(b, (t.get(b) or {}).get("name") or b, r) for b in c.get("held_beliefs") or []
            for r in (t.get(b) or {}).get("impressions") or [] if isinstance(r, dict) and r.get("impressions")]


# ── who they are ──────────────────────────────────────────────────────────────────────────────────────────────────────

def kin_of(c, other):
    """What `other` is to c. (c["relationships"][x]["kinship"] says what c is to x.)"""
    from systems.family import INVERSE
    k = ((c.get("relationships") or {}).get(other.get("id")) or {}).get("kinship")
    return INVERSE.get(k, k) if k else None


def _partner(c, other):
    rel = (c.get("relationships") or {}).get(other["id"]) or {}
    return other["id"] in (c.get("partner_id"), c.get("spouse_id")) or rel.get("kinship") == "spouse" or \
        bool({"spouse", "partner"} & set(rel.get("labels") or []))


def is_who(c, other, who):
    who, kin, rel = _norm(who), kin_of(c, other), (c.get("relationships") or {}).get(other["id"]) or {}
    if who in ("everyone", "all", "*", "any", "anyone"):
        return True
    if who in ("household", "household members"):
        return bool(c.get("household_id")) and c.get("household_id") == other.get("household_id")
    if who in ("spouse", "partner"):
        return _partner(c, other)
    if who in ("children", "child"):
        return kin in CHILD
    if who in ("parents", "parent"):
        return kin in PARENT
    if who in ("siblings", "sibling"):
        return kin in SIBLING
    if who == "family":
        return bool(kin) or _partner(c, other)
    if who in ("friends", "friend"):
        return _n(rel.get("friendship")) >= 40
    if who in ("strangers", "stranger"):
        return not kin and _n(rel.get("familiarity")) < 15 and c.get("household_id") != other.get("household_id")
    return False


def knows(c, other):
    """Well enough to know what doesn't show."""
    return is_who(c, other, "household") or is_who(c, other, "family") or \
        _n(((c.get("relationships") or {}).get(other["id"]) or {}).get("familiarity")) >= KNOWN_FROM


def skin_tone(c, world):
    """Theirs; made up the first time it is asked for: a blood relative's if there is one, else by their id."""
    if c.get("skin_tone"):
        return c["skin_tone"]
    from systems.meters import section
    tones = _list(section(world, "skin_tones")) or ["very fair", "fair", "olive", "tan", "brown", "dark"]
    looks, chars = set(c.get("physical_traits") or []), (world or {}).get("characters") or {}
    if looks & {"albinism", "extremely_pale"}:
        tone = tones[0]
    elif "very_dark_complexion" in looks:
        tone = tones[-1]
    else:
        kin = sorted(o for o, r in (c.get("relationships") or {}).items() if (r or {}).get("kinship") in ("parent", "child", "sibling"))
        tone = next((chars[o]["skin_tone"] for o in kin if (chars.get(o) or {}).get("skin_tone")), None)
        if tone is None:
            import zlib
            tone = tones[zlib.crc32(str(c.get("id")).encode()) % len(tones)]
    c["skin_tone"] = tone
    return tone


def body_shape(c):
    fat = (c.get("body_composition") or {}).get("body_fat_level")
    if fat is None:
        t = set(c.get("physical_traits") or [])
        return "obese" if "obese" in t else "overweight" if t & {"fat", "chubby"} else "underweight" if "underweight" in t else \
            "slim" if t & {"slim", "skinny", "thin"} else "average"
    return next(name for below, name in FATNESS if _n(fat) < below)


def _traits(c, known):
    from systems.states import now
    looks = set(c.get("physical_traits") or [])
    return sorted(set(now(c)) | (looks if known else looks - PRIVATE_TRAITS))


def value(c, key, world, known=True):
    """What they are, for one property (a list when it can be several), or None when it can't be told."""
    key = {"skin": "skin_tone", "skin_color": "skin_tone", "gender": "sex", "weight": "obesity", "body_shape": "obesity",
           "traits": "trait", "beliefs": "belief", "orientation": "sexual_orientation"}.get(key, key)
    if key in HIDDEN and not known:
        return None
    if key == "skin_tone":
        return skin_tone(c, world)
    if key == "obesity":
        return body_shape(c)
    if key == "trait":
        return _traits(c, known)
    if key == "belief":
        return list(c.get("held_beliefs") or [])
    if key == "religion":
        t = _templates(world)
        return [b for b in c.get("held_beliefs") or [] if (t.get(b) or {}).get("category") == "religion"]
    v = c
    for part in str(key).split("."):
        v = v.get(part) if isinstance(v, dict) else None
    return v


def _fits(c, other, key, want, world):
    got = value(other, key, world, knows(c, other))
    if got is None:
        return False
    if isinstance(want, dict):
        return isinstance(got, (int, float)) and _n(want.get("min", got)) <= got <= _n(want.get("max", got))
    have = {_norm(x) for x in _list(got)}
    for w in _list(want):
        w = _norm(w)
        if w in ("same", "different"):
            mine = {_norm(x) for x in _list(value(c, key, world))}
            if have and mine and bool(have & mine) == (w == "same"):
                return True
        elif w in have:
            return True
    return False


def _involved(wanted, tags):
    """A tag fits when all its words are in one of theirs: "marriage" in "same-sex marriage"."""
    have = [set(_norm(t).split()) for t in tags or [] if t]
    return any(w and any(w <= h for h in have) for w in (set(_norm(t).split()) for t in wanted))


def fits(rule, c, other, world, tags=()):
    """other: None for something with nobody in particular in it (a trip): only what holds for everyone, by its tags."""
    if other is None:
        return not rule.get("has") and bool(_list(rule.get("tags"))) and _involved(_list(rule["tags"]), tags) and \
            (not _list(rule.get("about")) or any(_norm(w) in ("everyone", "all", "*", "any", "anyone") for w in _list(rule["about"])))
    about = _list(rule.get("about"))
    if about and not any(is_who(c, other, w) for w in about):
        return False
    if not all(_fits(c, other, k, want, world) for k, want in (rule.get("has") or {}).items()):
        return False
    return not _list(rule.get("tags")) or _involved(_list(rule["tags"]), tags)


def leanings(c, other, world, tags=(), allowed=None):
    """[{"belief", "name", "impressions": {id: -100..100}}] of what they believe that bears on this."""
    from systems.conviction import weight                 # how firmly they believe it: from nothing to double
    out = {}
    for b, name, r in rules(c, world):
        try:
            if not fits(r, c, other, world, tags):
                continue
        except Exception as exc:                          # noqa: BLE001 -- one badly written rule doesn't stop the rest
            print(f"[belief_bias] {b}: {exc!r}")
            continue
        o = out.setdefault(b, {"belief": b, "name": name, "impressions": {}})
        for i, pct in r["impressions"].items():
            if _n(pct) and (allowed is None or i in allowed):
                o["impressions"][i] = max(-100, min(100, o["impressions"].get(i, 0) + _n(pct) * weight(c, b, world)))
    return [o for o in out.values() if o["impressions"]]


def _strength(pct):
    return "very likely" if pct >= 70 else "likely" if pct >= 35 else "a little likelier" if pct > 0 else \
        "a little less likely" if pct > -35 else "unlikely"


def lines(found):
    """For the question to the AI."""
    return [f"{o['name']}: " + ", ".join(f"{i} ({_strength(p)})" for i, p in sorted(o["impressions"].items(), key=lambda kv: -kv[1]))
            for o in found]


def matters(c, other, world, tags):
    """Does something they believe make this worth noticing? (Only rules that name tags: the rest colour what is judged anyway.)"""
    return any(_list(r.get("tags")) and fits(r, c, other, world, tags) for _, _, r in rules(c, world))


def tags_that_matter(world):
    """Every tag a belief someone here holds goes by: the reader of conversations is told to use them where they apply."""
    out = {}
    for c in (world.get("characters") or {}).values():
        if c.get("alive") is not False:
            for _, _, r in rules(c, world):
                out.update(dict.fromkeys(_norm(t) for t in _list(r.get("tags"))))
    return list(out)[:MOST_TAGS]
