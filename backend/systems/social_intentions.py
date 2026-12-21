import random

from brain.relationships import (
    ensure_relationship
)

from social.relationship_score import (
    relationship_score
)


# =========================================================
# UPDATE SOCIAL INTENTIONS
# =========================================================

def update_social_intentions(

    c,

    world
):

    relationships = c.get(
        "relationships",
        {}
    )

    if not relationships:
        return

    _retire_inquiries(c, world)
    before = [i for i in c.get("active_intentions") or [] if i.get("type") in URGE_TYPES and i.get("target_id")]
    for i in before:                        # rebuilt from scratch below, then cut back to the strongest few
        c["active_intentions"].remove(i)

    for other_id in relationships:

        other = world[
            "characters"
        ].get(
            other_id
        )

        if not other:
            continue
        from systems.child_adult_contact import allowed as _contact_allowed
        if not _contact_allowed(c, other, world):
            continue

        # Workplace NPCs (systems/workplace_npc.py) are real relationship
        # entries (a boss/colleague) but are never physically present --
        # no x/y, never walkable -- so generating visit/flirt/seek_comfort/
        # gossip/apologize intentions toward one is a wasted, unreachable
        # target, not a real social option.
        if other.get("is_workplace_npc"):
            continue

        generate_social_intentions(

            c,

            other,

            world
        )

    _keep_strongest_urges(c)


# Pairwise urges (one per kind per person: contact, visit, flirt, comfort, avoid, apologize, gossip, compliments) were
# all added to active_intentions -- live (2026-12-08) Rebecca had ~60 of them (eight "gossip"), most at priority 60-100,
# which pushed real goals like cleaning (45) off the 20-intention list over and over ("crowded out": 123 a day) and
# were never done themselves. Conversations already carry these as conversation intentions
# (systems/conversation_motivation.py); here only the strongest few stay, one per kind, at a priority that leaves
# room for chores and obligations.
URGE_TYPES = {"contact_person", "visit_person", "flirt", "compliment_looks", "compliment_character", "seek_comfort",
              "avoid_person", "apologize", "gossip", "ask_about_pattern"}
URGE_SLOTS = 3
URGE_MAX_PRIORITY = 55


def _keep_strongest_urges(c):
    ints = c.get("active_intentions") or []
    urges = sorted((i for i in ints if i.get("type") in URGE_TYPES and i.get("target_id")),
                   key=lambda i: -(i.get("priority") or 0))
    keep, kinds = [], set()
    for i in urges:
        if i["type"] in kinds or len(keep) >= URGE_SLOTS:
            continue
        kinds.add(i["type"])
        i["priority"] = min(URGE_MAX_PRIORITY, int(i.get("priority") or 0))
        i["source"] = "social_urge"
        keep.append(i)
    drop = {id(i) for i in urges} - {id(i) for i in keep}
    c["active_intentions"] = [i for i in ints if id(i) not in drop]


# =========================================================
# GENERATE
# =========================================================

def generate_social_intentions(

    c,

    other,

    world
):

    rel = ensure_relationship(

        c,

        other["id"]
    )

    emotion = c.get(
        "emotion",
        "neutral"
    )

    # (A relationship_score(c, other) call used to sit here whose result was never read -- it
    # was a fifth of this function's cost on every pair, every tick.)

    # =====================================================
    # SOCIAL NEEDS
    # =====================================================

    # Loneliness = frustration of the socialize lt_need (0-1)
    loneliness = c.get("lt_needs", {}).get("socialize", {}).get("frustration", 0.0)

    from systems.body import body_energy
    energy = body_energy(c)

    # =====================================================
    # BASIC VALUES
    # =====================================================

    friendship = rel[
        "friendship"
    ]

    trust = rel[
        "trust"
    ]

    attraction = rel[
        "attraction"
    ]

    hostility = rel[
        "hostility"
    ]

    comfort = rel[
        "comfort"
    ]

    resentment = rel[
        "resentment"
    ]

    familiarity = rel[
        "familiarity"
    ]

    romantic_interest = rel[
        "romantic_interest"
    ]

    dependency = rel[
        "dependency"
    ]

    # =====================================================
    # SOCIAL CONTACT
    # =====================================================

    contact_score = (

        loneliness * 0.6

        +

        friendship * 0.25

        +

        comfort * 0.20

        +

        familiarity * 0.10
    )

    if emotion in [

        "sad",

        "lonely",

        "insecure"
    ]:

        contact_score += 10

    if energy < 0.2:

        contact_score *= 0.5

    if hostility > 40:

        contact_score *= 0.2

    if contact_score > 20:

        add_social_intention(

            c,

            {

                "type":
                    "contact_person",

                "target_id":
                    other["id"],

                "priority":
                    int(contact_score),

                "reason":
                    "social_connection"
            }
        )

    # =====================================================
    # VISIT
    # =====================================================

    visit_score = (

        friendship * 0.20

        +

        comfort * 0.30

        +

        attraction * 0.10
    )

    if rel["state"] in [

        "close_friend",

        "romantic_interest"
    ]:

        visit_score += 10

    if visit_score > 30:

        add_social_intention(

            c,

            {

                "type":
                    "visit_person",

                "target_id":
                    other["id"],

                "priority":
                    int(visit_score),

                "reason":
                    "desire_proximity"
            }
        )

    # =====================================================
    # FLIRT
    # =====================================================

    # Confirmed live bug (player report): flirt/compliment_looks are both
    # scored purely off attraction/ideal-physical-match with no age check
    # at all -- unlike systems/lt_needs.py's romance/intimacy budget,
    # which already has a child gate (distribute_lt_needs()), this
    # per-relationship pairwise path had none, so a child could still end
    # up with a real flirt/compliment_looks intention toward (or a child
    # target could be on the receiving end of one from) another
    # character. Gates BOTH directions -- neither party being a child --
    # rather than just c, since an adult targeting a child is the worse
    # failure mode. compliment_character (personality, not looks) is
    # unaffected; praising someone's traits isn't romance-coded.
    romance_allowed = (
        c.get("age_group") != "child"
        and other.get("age_group") != "child"
    )

    flirt_score = (

        attraction * 0.5

        +

        romantic_interest * 0.4

        +

        chemistry_modifier(rel)
    ) if romance_allowed else 0

    if trust < 0:

        flirt_score *= 0.4

    if hostility > 20:

        flirt_score *= 0.2

    # Sociopaths (systems/sociopathy.py) are disproportionately drawn to
    # pursue vulnerable people -- reuses domestic_control.py's own
    # _vulnerability_score() (low support network/confidence/codependent)
    # rather than a second scoring model; today that score only shapes
    # how an EXISTING partner gets controlled, not who gets targeted.
    from systems.sociopathy import is_sociopath
    if is_sociopath(c):
        from systems.domestic_control import _vulnerability_score
        vuln = _vulnerability_score(c, other, world.get("characters", {}))
        flirt_score *= (1.0 + vuln)

    if flirt_score > 35:

        add_social_intention(

            c,

            {

                "type":
                    "flirt",

                "target_id":
                    other["id"],

                "priority":
                    int(flirt_score),

                "reason":
                    "romantic_interest"
            }
        )

    # =====================================================
    # COMPLIMENT (looks vs. character) — see attraction.py
    # ::compute_ideal_match(). Mirrors flirt_score's shape/thresholds;
    # whichever half of the ideal-partner match is strong gets its own
    # intention so the LLM knows what to actually praise.
    # =====================================================

    from systems.attraction import compute_ideal_match
    ideal_match = compute_ideal_match(c, other)

    compliment_looks_score = (ideal_match["physical"] * 60 + familiarity * 0.2) if romance_allowed else 0
    compliment_character_score = ideal_match["trait"] * 60 + friendship * 0.2

    if hostility > 20:
        compliment_looks_score *= 0.2
        compliment_character_score *= 0.2

    if compliment_looks_score > 45:
        add_social_intention(c, {
            "type":      "compliment_looks",
            "target_id": other["id"],
            "priority":  int(compliment_looks_score),
            "reason":    "ideal_physical_match",
        })

    if compliment_character_score > 45:
        add_social_intention(c, {
            "type":      "compliment_character",
            "target_id": other["id"],
            "priority":  int(compliment_character_score),
            "reason":    "ideal_personality_match",
        })

    # =====================================================
    # ASK ABOUT PATTERN (systems/behavior_patterns.py) -- scales with
    # the highest-count unanswered pattern c has noticed on this
    # person; a recurring, never-explained pattern presses harder.
    # =====================================================

    from systems.behavior_patterns import highest_unanswered_pattern
    pattern = highest_unanswered_pattern(c, other["id"])
    if pattern:
        ask_pattern_score = min(100, pattern["count"] * 12)
        if hostility > 20:
            ask_pattern_score *= 0.3
        if ask_pattern_score > 30:
            add_social_intention(c, {
                "type":      "ask_about_pattern",
                "target_id": other["id"],
                "priority":  int(ask_pattern_score),
                "reason":    f"noticed_pattern:{pattern['activity']}",
                "pattern_id": pattern["id"],
            })

    # =====================================================
    # SEEK COMFORT
    # =====================================================

    comfort_score = (

        trust * 0.3

        +

        comfort * 0.5
    )

    if emotion in [

        "sad",

        "anxious",

        "depressed"
    ]:

        comfort_score += 20

    if comfort_score > 30:

        add_social_intention(

            c,

            {

                "type":
                    "seek_comfort",

                "target_id":
                    other["id"],

                "priority":
                    int(comfort_score),

                "reason":
                    "emotional_support"
            }
        )

    # =====================================================
    # AVOIDANCE
    # =====================================================

    avoid_score = (

        hostility * 0.5

        +

        resentment * 0.4
    )

    if avoid_score > 35:

        add_social_intention(

            c,

            {

                "type":
                    "avoid_person",

                "target_id":
                    other["id"],

                "priority":
                    int(avoid_score),

                "reason":
                    "negative_relationship"
            }
        )

    # =====================================================
    # APOLOGY
    # =====================================================

    apology_score = (

        friendship * 0.2

        +

        trust * 0.2

        +

        resentment * 0.2
    )

    if emotion in [

        "guilty",

        "ashamed"
    ]:

        apology_score += 20

    if apology_score > 25:

        add_social_intention(

            c,

            {

                "type":
                    "apologize",

                "target_id":
                    other["id"],

                "priority":
                    int(apology_score),

                "reason":
                    "relationship_repair"
            }
        )

    # =====================================================
    # GOSSIP
    # =====================================================

    gossip_score = (

        friendship * 0.15

        +

        familiarity * 0.10
    )

    if emotion in [

        "excited",

        "dramatic"
    ]:

        gossip_score += 10

    if gossip_score > 18:

        add_social_intention(

            c,

            {

                "type":
                    "gossip",

                "target_id":
                    other["id"],

                "priority":
                    int(gossip_score),

                "reason":
                    "social_bonding"
            }
        )


# =========================================================
# ADD
# =========================================================

def add_social_intention(

    c,

    intention
):

    c.setdefault(
        "active_intentions",
        []
    )

    # =====================================================
    # DEDUPLICATION
    # =====================================================

    for existing in c[
        "active_intentions"
    ]:

        if (

            existing.get("type")
            ==
            intention["type"]

            and

            existing.get("target_id")
            ==
            intention["target_id"]
        ):

            existing["priority"] = max(

                existing.get(
                    "priority",
                    0
                ),

                intention[
                    "priority"
                ]
            )

            return

    c[
        "active_intentions"
    ].append(
        intention
    )


# =========================================================
# CHEMISTRY
# =========================================================

def chemistry_modifier(rel):

    chemistry = rel.get(
        "chemistry",
        0
    )

    return chemistry * 0.25

def _retire_inquiries(c, world):
    """inquire_about_contract was an action intention until 2026-12-08 (now a conversation intention, see
    systems/social_memory.py); ones saved before then are turned into the conversation intention they should be."""
    old = [i for i in c.get("active_intentions") or [] if i.get("type") == "inquire_about_contract"]
    if not old:
        return
    from systems.conversation_motivation import raise_intention
    for i in old:
        c["active_intentions"].remove(i)
        if i.get("target_id"):
            raise_intention(c, world, "resolve_tension", i["target_id"], 0.4, str(i.get("reason") or "")[:160])
