"""
systems/peer_influence.py — trait absorption from prolonged positive exposure

Deliberately separate from conditioning.py rather than merged into it —
"authority conditions you via discipline events" and "peers/trusted people
influence you via prolonged exposure" are distinct trigger mechanisms even
though they share a threshold-promotion shape. Reuses conditioning.py's
threshold constants for consistency, keyed by (source_person_id, trait)
instead of (stimulus, response_type).
"""

TRAIT_CONVERSION_THRESHOLD = 0.70
MIN_REINFORCEMENTS         = 15
STRENGTH_GAIN_POSITIVE     = 0.06

# Hard caps on personality/physical traits. Physical is enforced only at
# generation today (character_gen.py's _random_physical_traits) -- no
# runtime physical-trait-learning path exists yet, so MAX_PHYSICAL_TRAITS
# just documents the ceiling for whenever one does. Personality applies to
# the UNION of innate (c["traits"]) + learned (c["personality_traits"]),
# excluding the mandatory cognition-core trait (see schema_defaults.py's
# COGNITION_CORE_TRAITS) which sits outside the cap entirely. Beliefs
# share this same cap rather than getting a separate pool -- the original
# ask didn't call for two tunable caps.
MAX_PERSONALITY_TRAITS = 10
MAX_PHYSICAL_TRAITS    = 5


def _cap_count(observer):
    from systems.schema_defaults import COGNITION_CORE_TRAITS
    all_traits = set(observer.get("traits", []) + observer.get("personality_traits", []))
    return len([t for t in all_traits if t not in COGNITION_CORE_TRAITS])


def _make_room_for_trait(observer, new_trait_id, world):
    """If `observer` is at MAX_PERSONALITY_TRAITS, evict one LEARNED trait
    (never innate c["traits"], never the cognition-core trait) to make
    room for `new_trait_id`. Prefers a trait flagged incompatible (0%
    cognitive_modifiers) with the new one; otherwise the oldest learned
    trait by acquisition tick. Returns False (refuses to promote) only if
    at cap with nothing evictable, i.e. every held trait is innate."""
    if _cap_count(observer) < MAX_PERSONALITY_TRAITS:
        return True

    learned = observer.get("personality_traits", [])
    if not learned:
        return False

    try:
        from core.definitions import load_definitions
        trait_templates = load_definitions(world.get("sim_id", "default")).get("trait_templates", {})
    except Exception:
        trait_templates = {}

    new_tmpl = trait_templates.get(new_trait_id, {})
    incompatible = {m.get("trait") for m in new_tmpl.get("cognitive_modifiers", []) if m.get("modifier") == 0}
    victim = next((t for t in learned if t in incompatible), None)

    if victim is None:
        by_tick = {e["trait"]: e.get("acquired_tick", 0)
                   for e in observer.get("absorbed_traits", []) if not e.get("removed")}
        victim = min(learned, key=lambda t: by_tick.get(t, 0))

    learned.remove(victim)
    from systems.personality_profile import note_trait_change
    note_trait_change(observer, world, removed=[victim], field="personality_traits",
                      why=f"pushed out by {str(new_trait_id).replace('_', ' ')} (room for only so many)")
    observer.setdefault("absorbed_traits", []).append({
        "trait": victim, "source": "cap_eviction",
        "acquired_tick": world.get("tick", 0), "removed": True,
        "replaced_by": new_trait_id,
    })
    return True


def _make_room_for_belief(observer, new_belief_id, world):
    """Belief-side mirror of _make_room_for_trait() -- shares the same
    MAX_PERSONALITY_TRAITS ceiling and observer["held_beliefs"] instead.
    No belief-to-belief incompatibility list exists (only trait_modifiers,
    checked against held traits, not other beliefs), so cap-eviction
    always picks the oldest held belief. Any EXCLUSIVE_BELIEF_CATEGORIES
    category (religion, ideology) is the exception: adopting a NEW belief
    in one of those categories evicts whichever belief of that SAME
    category was already held -- a real "conversion" -- independent of
    whether the cap is even full."""
    from systems.schema_defaults import EXCLUSIVE_BELIEF_CATEGORIES

    all_beliefs = observer.get("held_beliefs", [])

    belief_templates = (world.get("definitions") or {}).get("belief_templates", {})
    new_category = belief_templates.get(new_belief_id, {}).get("category")
    if new_category in EXCLUSIVE_BELIEF_CATEGORIES:
        existing_same_category = next(
            (b for b in all_beliefs if belief_templates.get(b, {}).get("category") == new_category),
            None,
        )
        if existing_same_category and existing_same_category != new_belief_id:
            all_beliefs.remove(existing_same_category)
            observer.setdefault("absorbed_beliefs", []).append({
                "belief": existing_same_category, "source": f"{new_category}_conversion",
                "acquired_tick": world.get("tick", 0), "removed": True,
                "replaced_by": new_belief_id,
            })

    if len(all_beliefs) < MAX_PERSONALITY_TRAITS:
        return True
    if not all_beliefs:
        return False

    by_tick = {e["belief"]: e.get("acquired_tick", 0)
               for e in observer.get("absorbed_beliefs", []) if not e.get("removed")}
    victim = min(all_beliefs, key=lambda b: by_tick.get(b, 0))

    all_beliefs.remove(victim)
    observer.setdefault("absorbed_beliefs", []).append({
        "belief": victim, "source": "cap_eviction",
        "acquired_tick": world.get("tick", 0), "removed": True,
        "replaced_by": new_belief_id,
    })
    return True


def record_positive_exposure(observer, source, trait, world, strength_gain=STRENGTH_GAIN_POSITIVE):
    """Grow (or create) an influence_profile entry for observer absorbing
    `trait` from `source`. Past threshold, promotes it to a permanent
    personality trait -- see _promote_absorbed_trait()."""
    profile = observer.setdefault("influence_profile", [])
    entry = next(
        (e for e in profile if e["source_person_id"] == source["id"] and e["trait"] == trait),
        None,
    )
    if entry is None:
        entry = {
            "source_person_id": source["id"],
            "trait":            trait,
            "strength":         0.0,
            "exposure_count":   0,
            "last_tick":        world.get("tick", 0),
        }
        profile.append(entry)

    entry["strength"]       = min(1.0, entry["strength"] + strength_gain)
    entry["exposure_count"] += 1
    entry["last_tick"]      = world.get("tick", 0)

    if (not entry.get("trait_converted")
            and entry["strength"] >= TRAIT_CONVERSION_THRESHOLD
            and entry["exposure_count"] >= MIN_REINFORCEMENTS):
        _promote_absorbed_trait(observer, entry, world)

    return entry


def _select_ready_candidate(observer, world, entry, profile_key, id_key, converted_key, template_lookup, finalize):
    """resolve_cognitive_adoption()'s loop evaluates every candidate
    trait/belief from every relationship independently -- nothing ever
    weighed simultaneously-ready candidates against each other, so two+
    could cross threshold and promote in the very same cycle with no
    "choice" involved at all. This is that missing choice: when more
    than one candidate in `profile_key` is past threshold and not yet
    converted, systems/choice.py decides which ONE actually gets adopted
    this cycle.

    Choosing a candidate OTHER than `entry` used to just defer `entry`
    and return False, trusting the winner's own independent future
    trigger to promote it later -- but that re-runs this same comparison
    from scratch with no memory of the earlier decision, so the choice
    could ping-pong between ready candidates indefinitely without either
    one ever committing. Instead, the winner is finalized right here via
    `finalize(observer, winning_entry, world)` (the caller's own
    cap/budget-gated promotion mechanics, bypassing this gate so there's
    no re-entrant re-choice) so a choice among ready candidates always
    results in someone being promoted this cycle. Returns True if
    `entry` itself is the one that should proceed to promotion right now
    (the caller then finalizes `entry` itself); False otherwise."""
    ready = [
        e for e in observer.get(profile_key, [])
        if not e.get(converted_key)
        and e["strength"] >= TRAIT_CONVERSION_THRESHOLD
        and e["exposure_count"] >= MIN_REINFORCEMENTS
    ]
    if len(ready) <= 1:
        return True

    options = [
        {"id": e[id_key], "label": template_lookup.get(e[id_key], {}).get("name", e[id_key]), "tags": []}
        for e in ready
    ]
    from systems.choice import choose
    picked = choose(observer, world, f"which {id_key} to take on", options)
    if not picked:
        return True

    from systems.validation import queue_choice_for_validation
    queue_choice_for_validation(observer, world, f"personal_{id_key}_change", picked["label"])

    if picked["id"] == entry[id_key]:
        return True

    winner = next((e for e in ready if e[id_key] == picked["id"]), None)
    if winner is not None:
        finalize(observer, winner, world)
    return False


def _finalize_trait_promotion(observer, entry, world):
    """The actual cap/budget-gated promotion mechanics for an
    influence_profile entry, factored out of _promote_absorbed_trait() so
    _select_ready_candidate() can finalize a WINNING candidate directly
    (bypassing the gate, no re-entrant re-choice) when it isn't the entry
    that triggered the check. Either gate failing defers promotion (NOT
    marked converted) so it's retried on the next qualifying exposure."""
    trait = entry["trait"]
    if trait in observer.get("personality_traits", []) or trait in observer.get("traits", []):
        entry["trait_converted"] = True
        return

    if not _make_room_for_trait(observer, trait, world):
        return

    from systems.trait_budget import try_consume_learn_slot
    if not try_consume_learn_slot(observer):
        return

    from systems.trait_conflicts import admit
    admit(observer, trait, world)                         # what it contradicts goes: they've changed
    traits = observer.setdefault("personality_traits", [])
    traits.append(trait)
    from systems.personality_profile import note_trait_change
    note_trait_change(observer, world, added=[trait], field="personality_traits",
                      why=f"picked it up from {((world.get('characters') or {}).get(entry.get('source_person_id')) or {}).get('name') or 'someone they spend time with'}")
    observer.setdefault("absorbed_traits", []).append({
        "trait":             trait,
        "source":            "peer_influence",
        "source_person_id":  entry["source_person_id"],
        "acquired_tick":     world.get("tick", 0),
        "exposure_count":    entry["exposure_count"],
    })
    entry["trait_converted"] = True


def _promote_absorbed_trait(observer, entry, world):
    """Promote an accumulated influence_profile entry to a permanent trait --
    mirrors conditioning.py::_convert_to_trait()'s shape. Gated by cap
    room (MAX_PERSONALITY_TRAITS, evicting if needed -- see
    _make_room_for_trait()) and by the character's annual trait-learning
    budget (systems/trait_budget.py). Either gate failing defers
    promotion (NOT marked converted) so it's retried on the next
    qualifying exposure."""
    trait = entry["trait"]
    if trait in observer.get("personality_traits", []) or trait in observer.get("traits", []):
        entry["trait_converted"] = True
        return

    trait_templates = world.get("definitions", {}).get("trait_templates", {})
    if not _select_ready_candidate(observer, world, entry, "influence_profile", "trait",
                                    "trait_converted", trait_templates, _finalize_trait_promotion):
        return

    _finalize_trait_promotion(observer, entry, world)


# =========================================================
# VALUE-DRIVEN TRAIT ACQUISITION (children/teens only)
# =========================================================
# Distinct from record_positive_exposure() above, which imitates a
# specific trusted PERSON's traits -- this is "children partly become
# what they're around" via the daily value-influence pressure itself
# (systems/influence.py::resolve_value_influence's per-category
# reinforce/oppose signal), not any one source person. Reuses this
# module's exact threshold-promotion shape/constants, keyed by trait
# instead of (source_person_id, trait).

VALUE_CATEGORY_TRAIT_HINTS = {
    ("family",     True):  "family_oriented",
    ("family",     False): "independent",
    ("friends",    True):  "loyal",
    ("friends",    False): "self_reliant",
    ("work",       True):  "conscientious",
    ("work",       False): "free_spirited",
    ("leisure",    True):  "disciplined",
    ("leisure",    False): "carefree",
    ("education",  True):  "studious",
    ("education",  False): "unconventional",
    ("romance",    True):  "traditional_romantic",
    ("romance",    False): "free_spirited",
    ("children",   True):  "nurturing",
    ("children",   False): "independent",
    ("religion",   True):  "devout",
    ("religion",   False): "skeptical",
    ("politics",   True):  "civic_minded",
    ("politics",   False): "independent_minded",
    ("community",  True):  "community_minded",
    ("community",  False): "self_reliant",
    # Solidarity's conform/non-conform axis is selective (in-group,
    # order-minded) vs. universal (open, not selective about who
    # deserves it) -- not generosity vs. individualism, which actively
    # contradicted the refined meaning (non-conform solidarity is still
    # solidarity, just unbounded). Reuses real trait_templates entries
    # already mapped from other categories -- see this dict's
    # ("work", False)/("romance", False) both already sharing
    # "free_spirited", so cross-category reuse is an established pattern.
    ("solidarity", True):  "loyal",
    ("solidarity", False): "open_minded",
    ("traditions", True):  "traditional",
    ("traditions", False): "unconventional",
}

CHILD_TRAIT_ACQUISITION_AGE_GROUPS = ("child", "teen")


def record_value_trait_exposure(observer, category, conform, world, strength_gain=STRENGTH_GAIN_POSITIVE):
    """Grow (or create) a value_trait_profile entry for `observer` being
    shaped toward the trait mapped from (category, conform) by
    VALUE_CATEGORY_TRAIT_HINTS. Callers should only invoke this for
    child/teen characters -- see systems/influence.py's
    resolve_value_influence, which only calls this branch for
    age_group in CHILD_TRAIT_ACQUISITION_AGE_GROUPS. No-ops if the
    (category, conform) pair has no mapped trait."""
    trait = VALUE_CATEGORY_TRAIT_HINTS.get((category, conform))
    if not trait:
        return None

    profile = observer.setdefault("value_trait_profile", [])
    entry = next((e for e in profile if e["trait"] == trait), None)
    if entry is None:
        entry = {
            "trait":           trait,
            "strength":        0.0,
            "exposure_count":  0,
            "last_tick":       world.get("tick", 0),
        }
        profile.append(entry)

    entry["strength"]       = min(1.0, entry["strength"] + strength_gain)
    entry["exposure_count"] += 1
    entry["last_tick"]      = world.get("tick", 0)

    if (not entry.get("trait_converted")
            and entry["strength"] >= TRAIT_CONVERSION_THRESHOLD
            and entry["exposure_count"] >= MIN_REINFORCEMENTS):
        _promote_value_trait(observer, entry, world)

    return entry


def _promote_value_trait(observer, entry, world):
    """Promote an accumulated value_trait_profile entry to a permanent
    trait -- mirrors _promote_absorbed_trait()'s shape, logged with
    source "value_influence" instead of a single source_person_id since
    this is driven by aggregate daily exposure, not one person. Shares the
    same cap-eviction and annual budget gates as _promote_absorbed_trait()."""
    trait = entry["trait"]
    if trait in observer.get("personality_traits", []) or trait in observer.get("traits", []):
        entry["trait_converted"] = True
        return

    if not _make_room_for_trait(observer, trait, world):
        return

    from systems.trait_budget import try_consume_learn_slot
    if not try_consume_learn_slot(observer):
        return

    from systems.trait_conflicts import admit
    admit(observer, trait, world)                         # what it contradicts goes: they've changed
    traits = observer.setdefault("personality_traits", [])
    if trait not in traits:
        traits.append(trait)
        from systems.personality_profile import note_trait_change
        note_trait_change(observer, world, added=[trait], field="personality_traits",
                          why="took it on from the values of people around them")
        observer.setdefault("absorbed_traits", []).append({
            "trait":            trait,
            "source":           "value_influence",
            "acquired_tick":    world.get("tick", 0),
            "exposure_count":   entry["exposure_count"],
        })
    entry["trait_converted"] = True


# =========================================================
# COGNITIVE ADOPTION ENGINE (contact-hours + cognition-chance driven)
# =========================================================
# The general-purpose successor to record_positive_exposure() above for
# BOTH traits and beliefs: instead of raw exposure_ticks (proximity-only,
# decayed every 30 ticks by systems/influence.py::resolve_exposure_influence),
# this is driven by real hours logged with a contact (rel["hours_since_
# adoption_eval"], accumulated by systems/contact_designation.py's
# accumulate_hours -- same underlying proximity sweep, different
# non-decaying counter) weighted by that contact's designation tier's
# cognitive_bonus_per_hour, and gated per-trait/per-belief by
# trait_chance.py::compute_learn_chance() (learn_chance for the
# character's cognition type, cognitive_modifiers/trait_modifiers against
# what they already hold, and conditions).
#
# Reciprocal similarity cross-influence per the original design: shared
# BELIEFS make a character more open to a contact's TRAITS (traits are
# "the how", easier to absorb once you already see the world the same
# way); shared TRAITS make a character more open to a contact's BELIEFS
# (you already relate to how they operate, so their worldview carries
# more weight). Both are plain Jaccard overlap, deliberately not reusing
# brain/beliefs.py's belief_alignment() (that stays scoped to the
# political-axis system).

def _jaccard(a, b):
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def record_positive_belief_exposure(observer, source, belief, world, strength_gain=STRENGTH_GAIN_POSITIVE):
    """Belief-side mirror of record_positive_exposure() -- grows a
    belief_influence_profile entry, promoting past threshold into
    held_beliefs. See _promote_absorbed_belief()."""
    profile = observer.setdefault("belief_influence_profile", [])
    entry = next(
        (e for e in profile if e["source_person_id"] == source["id"] and e["belief"] == belief),
        None,
    )
    if entry is None:
        entry = {
            "source_person_id": source["id"],
            "belief":           belief,
            "strength":         0.0,
            "exposure_count":   0,
            "last_tick":        world.get("tick", 0),
        }
        profile.append(entry)

    entry["strength"]       = min(1.0, entry["strength"] + strength_gain)
    entry["exposure_count"] += 1
    entry["last_tick"]      = world.get("tick", 0)

    if (not entry.get("belief_converted")
            and entry["strength"] >= TRAIT_CONVERSION_THRESHOLD
            and entry["exposure_count"] >= MIN_REINFORCEMENTS):
        _promote_absorbed_belief(observer, entry, world)

    return entry


def _finalize_belief_promotion(observer, entry, world):
    """Belief-side mirror of _finalize_trait_promotion() -- the actual
    cap/budget-gated promotion mechanics, factored out so
    _select_ready_candidate() can finalize a WINNING candidate directly
    when it isn't the entry that triggered the check."""
    belief = entry["belief"]
    if belief in observer.get("held_beliefs", []):
        entry["belief_converted"] = True
        return

    from systems.trait_conflicts import belief_ok           # a belief that clashes with who they are doesn't take
    if not belief_ok(observer, belief, (world or {}).get("definitions") or {}):
        entry["belief_converted"] = True
        return

    if not _make_room_for_belief(observer, belief, world):
        return

    from systems.trait_budget import try_consume_learn_slot
    if not try_consume_learn_slot(observer):
        return

    held = observer.setdefault("held_beliefs", [])
    if belief not in held:
        held.append(belief)
        observer.setdefault("absorbed_beliefs", []).append({
            "belief":            belief,
            "source":            "peer_influence",
            "source_person_id":  entry["source_person_id"],
            "acquired_tick":     world.get("tick", 0),
            "exposure_count":    entry["exposure_count"],
        })
        # A changed belief set means this character's principles/mentality/
        # opinions are stale -- flag for systems/mentality.py's sweep to
        # recompile them against the new held_beliefs.
        observer["_mentality_pending"] = True
    entry["belief_converted"] = True


def _promote_absorbed_belief(observer, entry, world):
    """Promote an accumulated belief_influence_profile entry to a
    permanent held belief -- mirrors _promote_absorbed_trait()'s shape,
    sharing the same cap-eviction pool (_make_room_for_belief) and annual
    trait+belief budget as trait promotion."""
    belief = entry["belief"]
    if belief in observer.get("held_beliefs", []):
        entry["belief_converted"] = True
        return

    belief_templates = world.get("definitions", {}).get("belief_templates", {})
    if not _select_ready_candidate(observer, world, entry, "belief_influence_profile", "belief",
                                    "belief_converted", belief_templates, _finalize_belief_promotion):
        return

    _finalize_belief_promotion(observer, entry, world)


# Real elapsed hours between this character's own adoption-eval passes --
# weekly for children/teens, monthly for adults/elderly (matches
# sim_loop.py's own cadence split). Used to turn raw contact hours into
# a real SHARE of the character's time, not an arbitrary absolute scale.
_ADOPTION_PERIOD_HOURS = {"child": 168, "teen": 168, "adult": 730, "elderly": 730}


def resolve_cognitive_adoption(world, defs, characters):
    """Main entry point for the trait/belief adoption pass -- called from
    sim_loop.py at the age-appropriate cadence (weekly for children/teens,
    monthly for adults; see systems/tick_schedule.py / sim_loop.py). For
    each character in `characters`, rolls trait and belief adoption
    against every relationship's accumulated contact hours."""
    from systems.trait_chance import cognition_type_of, compute_learn_chance
    from systems.trait_budget import record_social_engagement

    trait_templates  = defs.get("trait_templates", {})
    belief_templates = defs.get("belief_templates", {})
    tiers            = defs.get("contact_designations", {})
    tier_order       = tiers.get("order", [])
    chars            = world.get("characters", {})

    for c in characters:
        cognition_key = cognition_type_of(c.get("traits", []))
        my_traits  = set(c.get("traits", []) + c.get("personality_traits", []))
        my_beliefs = set(c.get("held_beliefs", []))
        my_belief_tags = set()
        for b in my_beliefs:
            my_belief_tags.update(belief_templates.get(b, {}).get("tags", []))
        # A fundamentalist/extremist learner's OWN adoption skews toward
        # higher-intensity beliefs, same exponential shape character_gen.py
        # uses at generation time.
        is_extreme = any(t in ("fundamentalist", "extremist") for t in my_traits)
        period_hours = _ADOPTION_PERIOD_HOURS.get(c.get("age_group"), 730)

        for other_id, rel in list(c.get("relationships", {}).items()):
            hours = rel.get("hours_since_adoption_eval", 0.0)
            rel["hours_since_adoption_eval"] = 0.0  # consumed this cycle regardless of outcome
            if hours <= 0:
                continue

            other = chars.get(other_id)
            if not other:
                continue

            designation = rel.get("designation", "stranger")
            level = tier_order.index(designation) if designation in tier_order else 0
            record_social_engagement(c, hours, level)

            bonus = tiers.get(designation, {}).get("cognitive_bonus_per_hour", 0.0)
            # Share of this character's real time, not raw hours -- someone
            # who spends a small absolute number of hours but a LARGE
            # fraction of their actual social time with one person is
            # influenced accordingly, not diluted against an arbitrary
            # hour scale.
            time_share = min(1.0, hours / period_hours) if period_hours else 0.0
            weighted_exposure = time_share * bonus
            if weighted_exposure <= 0:
                continue

            other_traits_all = other.get("traits", []) + other.get("personality_traits", [])
            other_beliefs = set(other.get("held_beliefs", []))
            other_traits  = set(other_traits_all)
            # A fundamentalist/extremist SOURCE spreads their beliefs
            # faster to everyone around them -- they don't just end up
            # with more extreme beliefs themselves, they're a stronger
            # influencer.
            source_amp = 2.0 if any(t in ("fundamentalist", "extremist") for t in other_traits_all) else 1.0
            # A child copies the person they look up to far more than anyone else
            # (systems/standing.py picks the role model).
            from systems.standing import role_model_amplifier
            source_amp *= role_model_amplifier(c, other_id)

            # "More beliefs in common -> more influenced in traits"
            trait_sim_mult = 1.0 + _jaccard(my_beliefs, other_beliefs)
            for trait_id in other_traits - my_traits:
                tmpl = trait_templates.get(trait_id)
                if not tmpl or tmpl.get("is_cognition_core"):
                    continue
                chance = compute_learn_chance(
                    tmpl, c, cognition_key,
                    modifier_specs=[
                        ("cognitive_modifiers", "trait",  my_traits),
                        ("belief_modifiers",    "belief", my_beliefs),
                    ],
                )
                if chance <= 0:
                    continue
                gain = weighted_exposure * (chance / 100.0) * trait_sim_mult * STRENGTH_GAIN_POSITIVE * source_amp
                record_positive_exposure(c, other, trait_id, world, strength_gain=gain)

            # "More traits in common -> more influenced by beliefs"
            belief_sim_mult = 1.0 + _jaccard(my_traits, other_traits)
            for belief_id in other_beliefs - my_beliefs:
                tmpl = belief_templates.get(belief_id)
                if not tmpl:
                    continue
                chance = compute_learn_chance(
                    tmpl, c, cognition_key,
                    modifier_specs=[("trait_modifiers", "trait", my_traits)],
                )
                if chance <= 0:
                    continue
                intensity_mult = (1.0 + float(tmpl.get("intensity", 0.3))) ** 4 if is_extreme else 1.0
                # Coherence bonus -- a candidate belief sharing tags with
                # beliefs I already hold is more likely to stick, since it
                # fits my existing worldview rather than contradicting it.
                coherence_mult = 1.0 + 0.3 * len(my_belief_tags & set(tmpl.get("tags", [])))
                gain = (weighted_exposure * (chance / 100.0) * belief_sim_mult
                        * intensity_mult * coherence_mult * STRENGTH_GAIN_POSITIVE * source_amp)
                record_positive_belief_exposure(c, other, belief_id, world, strength_gain=gain)
