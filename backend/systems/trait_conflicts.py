"""
systems/trait_conflicts.py -- traits (and beliefs) that can't sit together (the user, 2026-12-15: "prevent and fix
(retroactively) contradictory character traits -- conformist and non-conformist as well as fascism and non-conformism
... these should never be, because they cancel out or cause weird behavior").

  OPPOSITES            pairs of traits that contradict each other (conformist / nonconformist, honest / dishonest, calm /
                       hot_tempered, ...)
  BELIEF_CLASHES       a trait against belief tags (belief_templates[...].tags): a nonconformist doesn't hold an
                       authoritarian / hierarchical ideology (fascism), a conformist doesn't hold an anti-establishment
                       one, an egalitarian doesn't hold a hierarchical one

  conflicts(c, trait, defs)      the traits / beliefs c holds that clash with `trait`
  pick_ok(existing, trait)       for generation: may `trait` join these traits?
  admit(c, trait, world, field)  a trait being learned: it replaces what it contradicts (people change); returns True
  belief_ok(c, belief_id, defs)  may c take on this belief?
  clean(c, world)                the retroactive fix: keeps the first-held of each contradicting pair (innate
                                 c["traits"] before learned personality_traits, earlier before later) and drops the
                                 other; a belief that clashes with a trait goes (the trait is who they are) -- every
                                 removal on the trait log with why (systems/personality_profile.py)
"""

_PAIRS = [
    ("conformist", "nonconformist"), ("conforming", "nonconformist"),
    ("honest", "dishonest"), ("honest", "deceitful"), ("honest", "deceptive"), ("honest", "manipulative"),
    ("trustworthy", "dishonest"), ("trustworthy", "deceitful"), ("trustworthy", "deceptive"),
    ("calm", "hot_tempered"), ("calm", "short_tempered"), ("calm", "aggressive"), ("patient", "impatient"),
    ("patient", "short_tempered"),
    ("organized", "disorganized"), ("diligent", "lazy"), ("disciplined", "lazy"), ("disciplined", "low_self_control"),
    ("responsible", "irresponsible"), ("reliable", "irresponsible"), ("high_self_control", "low_self_control"),
    ("optimistic", "pessimistic"), ("optimistic", "defeatist"), ("confident", "low_self_esteem"),
    ("courageous", "cowardly"), ("decisive", "indecisive"), ("forgiving", "vindictive"), ("forgiving", "spiteful"),
    ("polite", "rude"), ("polite", "obnoxious"), ("tactful", "rude"), ("diplomatic", "rude"),
    ("empathetic", "cruel"), ("compassionate", "cruel"), ("selfless", "selfish"), ("generous", "greedy"),
    ("generous", "selfish"), ("frugal", "materialistic"), ("humble", "arrogant"), ("humble", "egotistical"),
    ("humble", "vain"), ("high_libido", "low_libido"), ("high_libido", "asexual_tendency"),
    ("sexually_confident", "sexually_insecure"), ("sexually_brazen", "sexually_shy"),
    ("sexually_brazen", "sexually_repressed"), ("open_minded", "judgmental"), ("open_minded", "fanatical"),
    ("open_minded", "fundamentalist"), ("rational", "fanatical"), ("egalitarian", "sexist"),
    ("egalitarian", "homophobic"), ("egalitarian", "power_gatekeeper"), ("naive", "cynical"),
    ("gullible", "suspicious"), ("gullible", "cynical"), ("adaptable", "stubborn"), ("trustworthy", "manipulative"),
    ("cooperative", "obnoxious"), ("respectful", "rude"), ("thoughtful", "inconsiderate"), ("careless", "observant"),
]
OPPOSITES = {}
for _a, _b in _PAIRS:
    OPPOSITES.setdefault(_a, set()).add(_b)
    OPPOSITES.setdefault(_b, set()).add(_a)

BELIEF_CLASHES = {
    "nonconformist": {"authoritarian", "hierarchical"},
    "conformist": {"anti_establishment"},
    "conforming": {"anti_establishment"},
    "egalitarian": {"hierarchical", "elitist"},
    "open_minded": {"authoritarian"},
}

TRAIT_FIELDS = ("traits", "personality_traits")


def _all_traits(c):
    out = []
    for f in TRAIT_FIELDS:
        for t in c.get(f) or []:
            out.append((f, str(t).lower()))
    return out


def _belief_tags(defs, belief_id):
    t = ((defs or {}).get("belief_templates") or {}).get(belief_id) or {}
    return {str(x).lower() for x in t.get("tags") or []}


def pick_ok(existing, trait):
    return not (OPPOSITES.get(str(trait).lower(), set()) & {str(t).lower() for t in existing or []})


def belief_ok(c, belief_id, defs):
    tags = _belief_tags(defs, belief_id)
    return not any(BELIEF_CLASHES.get(t, set()) & tags for _, t in _all_traits(c))


def conflicts(c, trait, defs=None):
    trait = str(trait).lower()
    traits = [(f, t) for f, t in _all_traits(c) if t in OPPOSITES.get(trait, set())]
    beliefs = [b for b in c.get("held_beliefs") or [] if BELIEF_CLASHES.get(trait, set()) & _belief_tags(defs, b)]
    return traits, beliefs


def _drop(c, world, field, trait, why):
    lst = c.get(field) or []
    if trait in lst:
        lst.remove(trait)
        try:
            from systems.personality_profile import note_trait_change
            note_trait_change(c, world, removed=[trait], field=field, why=why)
        except Exception:                                 # noqa: BLE001
            pass


def _drop_belief(c, world, belief, why):
    if belief in (c.get("held_beliefs") or []):
        c["held_beliefs"].remove(belief)
        c["_mentality_pending"] = True                    # principles / opinions recompiled (systems/mentality.py)
        c.setdefault("belief_log", []).append({"tick": (world or {}).get("tick", 0), "removed": belief, "why": why})
        del c["belief_log"][:-30]


def admit(c, trait, world, field="personality_traits"):
    """A trait being learned: what it contradicts goes (they've changed). Call before appending it."""
    defs = (world or {}).get("definitions") or {}
    traits, beliefs = conflicts(c, trait, defs)
    for f, t in traits:
        _drop(c, world, f, t, f"replaced by {trait.replace('_', ' ')} -- the two contradict each other")
    for b in beliefs:
        _drop_belief(c, world, b, f"doesn't fit with being {trait.replace('_', ' ')}")
    return True


EXCLUSIVE_GROUPS = [
    {"cognition_logical", "cognition_balanced", "cognition_selfaware"},          # exactly one cognition core
    {"exercise_overdoer", "exercise_consistent", "exercise_social_only"},        # at most one exercise style
]
# traits that go with a belief's tags: a learned trait that clashes with a belief they're otherwise built for goes,
# not the belief (Anthony: controlling, aggressive, disciplined, judgmental -- and a fascist; the "nonconformist" he
# picked up later is what doesn't fit)
BELIEF_AFFINITY = {
    "authoritarian": {"controlling", "judgmental", "aggressive", "disciplined", "power_gatekeeper", "authority_abuser",
                      "conformist", "conforming", "ruthless", "fanatical", "extremist"},
    "hierarchical": {"controlling", "power_gatekeeper", "arrogant", "entitled", "authority_abuser", "conformist"},
    "anti_establishment": {"nonconformist", "independent", "cynical", "distrustful", "reckless"},
    "elitist": {"arrogant", "egotistical", "entitled", "vain"},
}
AFFINITY_TO_KEEP_BELIEF = 2


def _wins(a, b):
    """Of two held traits (field, trait, index) that contradict: which stays? Innate beats learned; between learned
    ones the newer (later) wins -- they've changed; between innate ones the first."""
    (fa, _, ia), (fb, _, ib) = a, b
    if fa != fb:
        return a if fa == "traits" else b
    if fa == "traits":
        return a if ia < ib else b
    return a if ia > ib else b


def clean(c, world):
    """The retroactive fix. Returns what was removed: [("trait"|"belief", name, because_of)]."""
    defs = (world or {}).get("definitions") or {}
    removed = []

    def held():
        return [(f, t, i) for i, (f, t) in enumerate(_all_traits(c))]

    # one of a kind: cognition core, exercise style -- the innate first one stays
    for group in EXCLUSIVE_GROUPS:
        mine = [h for h in held() if h[1] in group]
        if len(mine) > 1:
            keep = min(mine, key=lambda h: (h[0] != "traits", h[2]))
            for h in mine:
                if h is not keep and h[1] != keep[1]:
                    _drop(c, world, h[0], h[1], f"only one of these -- they have {keep[1].replace('_', ' ')}")
                    removed.append(("trait", h[1], keep[1]))
                elif h is not keep:
                    _drop(c, world, h[0], h[1], "held twice")
    # a trait against a belief: the belief goes, unless it's a learned trait and they're otherwise built for the belief
    for b in list(c.get("held_beliefs") or []):
        tags = _belief_tags(defs, b)
        for f, t, _ in held():
            if not (BELIEF_CLASHES.get(t, set()) & tags):
                continue
            support = {x for _, x, _ in held()} & set().union(*(BELIEF_AFFINITY.get(tag, set()) for tag in tags))
            if f == "personality_traits" and len(support) >= AFFINITY_TO_KEEP_BELIEF:
                _drop(c, world, f, t, f"didn't fit with their {b.replace('_', ' ')} views and the rest of who they are")
                removed.append(("trait", t, b))
            else:
                _drop_belief(c, world, b, f"doesn't fit with being {t.replace('_', ' ')}")
                removed.append(("belief", b, t))
                break
    # contradicting pairs
    changed = True
    while changed:
        changed = False
        h = held()
        for i, x in enumerate(h):
            for y in h[i + 1:]:
                if y[1] in OPPOSITES.get(x[1], set()):
                    keep = _wins(x, y)
                    lose = y if keep is x else x
                    _drop(c, world, lose[0], lose[1], f"contradicted {keep[1].replace('_', ' ')}")
                    removed.append(("trait", lose[1], keep[1]))
                    changed = True
                    break
            if changed:
                break
    return removed


def clean_world(world):
    """Every character (a loaded world). Returns {char_id: removed} for those that changed."""
    out = {}
    for c in (world.get("characters") or {}).values():
        if isinstance(c, dict) and not c.get("is_workplace_npc"):
            r = clean(c, world)
            if r:
                out[c.get("id")] = r
    if out:
        print(f"[trait_conflicts] fixed contradicting traits/beliefs on {len(out)} characters: {out}")
    return out
