# =========================================================
# CONVERSATION ANALYSIS
# =========================================================

import random

from systems.social_models import (
    add_social_observation
)

from systems.social_models import (
    ensure_social_model
)

from systems.social_models import (
    apply_reflection_result
)

from systems.social import (
    modify_relationship
)

from brain.memory import (
    store_memory
)

from brain.opinions import (
    nudge_opinion,
)

from systems.build_up import builds

CUED_RECALL_CHANCE = 0.15
_STOPWORDS = {
    "the", "a", "an", "is", "was", "were", "to", "of", "in", "on", "for",
    "and", "or", "but", "it", "this", "that", "i", "you", "he", "she",
    "they", "we", "with", "at", "as", "be", "have", "had", "do", "did",
    "not", "so", "if", "just", "really", "very", "your", "my", "me",
}


def _maybe_cue_recall(listener, utterance, world):
    """Small chance per heard message: pick one real word, query the
    listener's own memory with it (brain/memory.py::recall(), unchanged
    -- a real tag/text-similarity/recency/importance scorer, nothing
    new to build), and surface a "reminded of X" moment if it hits.
    Doesn't force an immediate reaction -- being reminded of something
    doesn't always mean saying it out loud right away."""
    words = [w.strip(".,!?;:\"'").lower() for w in (utterance or "").split()]
    words = [w for w in words if len(w) > 3 and w not in _STOPWORDS]
    if not words or not builds(listener, "reminded", CUED_RECALL_CHANCE):
        return

    word = random.choice(words)
    try:
        from brain.memory import recall
        hits = recall(listener, [word], limit=3, world=world)
    except Exception:
        hits = []
    if not hits:
        return

    top = hits[0]
    listener.setdefault("pending_reflections", []).append({
        "type":           "remembered",
        "memory_id":      top.get("id"),
        "cue_word":       word,
        "reason":         f"Something reminded them of: {top.get('text', '')[:80]}",
        "scheduled_tick": world.get("tick", 0) + random.randint(5, 30),
    })


# =========================================================
# ANALYZE MESSAGE
# =========================================================

def analyze_message(

    world,

    conv,

    speaker,

    listener,

    utterance,

    speech_act
):

    result = {

        "observations": [],

        "emotional_effects": {},

        "relationship_effects": {},

        "self_image_effects": [],

        "conversation_effects": {}
    }

    # =====================================================
    # SPEECH ACT ANALYSIS
    # =====================================================

    apply_speech_act_analysis(

        result,

        speaker,

        listener,

        utterance,

        speech_act,

        world
    )

    # =====================================================
    # TONE ANALYSIS
    # =====================================================

    apply_tone_analysis(

        result,

        conv,

        speech_act
    )

    # =====================================================
    # STORE OBSERVATIONS
    # =====================================================

    for obs in result[
        "observations"
    ]:

        add_social_observation(

            listener,

            speaker["id"],

            obs["text"],

            obs.get(
                "weight",
                0.3
            )
        )

    # =====================================================
    # APPLY RELATIONSHIP EFFECTS
    # =====================================================

    apply_relationship_effects(

        speaker,

        listener,

        result
    )

    # =====================================================
    # APPLY CONVERSATION EFFECTS
    # =====================================================

    apply_conversation_effects(

        conv,

        result
    )

    # =====================================================
    # MEMORY
    # =====================================================

    store_conversation_memory(

        listener,

        speaker,

        result,

        world
    )

    # =====================================================
    # CUED RECALL -- a word just heard occasionally triggers a real
    # memory query (brain/memory.py::recall(), already a working tag/
    # text-similarity search), surfacing a "reminded of X" moment.
    # =====================================================

    if world is not None:
        _maybe_cue_recall(listener, utterance, world)

        # =====================================================
        # HEARSAY -- unlike the probabilistic cue above, a substantive
        # utterance naming someone the listener already knows always
        # commits a real memory about that person (systems/
        # social_memory.py::maybe_record_mentions()).
        # =====================================================
        try:
            from systems.social_memory import maybe_record_mentions
            maybe_record_mentions(listener, speaker, utterance, world)
        except Exception:
            pass

    return result


# =========================================================
# SPEECH ACT ANALYSIS
# =========================================================

def apply_speech_act_analysis(

    result,

    speaker,

    listener,

    utterance,

    speech_act,

    world=None
):

    name = speaker["name"]

    # Trait-weighted reaction, surfaced at the top of the listener's own
    # next narrative + a real reactive wake -- see systems/
    # target_reactions.py. One shared hook here rather than duplicating
    # a call in every branch below; harmless no-op for any speech_act
    # not in REACTION_WEIGHTS (smalltalk, question, ...).
    if world is not None:
        try:
            from systems.target_reactions import flag_provocation
            flag_provocation(listener, world, speaker, speech_act)
        except Exception:
            pass

    # =====================================================
    # COMPLIMENT
    # =====================================================

    if speech_act == "compliment":

        # Opposed check (systems/contested_checks.py) -- a stressed or
        # unprepared compliment can come out awkward, and a suspicious/
        # confident listener can shrug it off even when well-delivered.
        from systems.contested_checks import resolve_check
        check = resolve_check("compliment", speaker, listener, world)
        landed = check["success"] if check else True

        if landed:
            result[
                "observations"
            ].append({

                "text":
                    f"{name} seemed supportive and validating.",

                "weight":
                    0.5
            })

            result[
                "relationship_effects"
            ] = {

                "trust": 5,

                "friendship": 4,

                "comfort": 4
            }
        else:
            result[
                "observations"
            ].append({

                "text":
                    f"{name}'s compliment came out awkward and didn't quite land.",

                "weight":
                    0.3
            })

    # =====================================================
    # FLIRT
    # =====================================================

    elif speech_act == "flirt":

        from systems.contested_checks import resolve_check
        check = resolve_check("flirt", speaker, listener, world)
        landed = check["success"] if check else True

        if landed:
            result[
                "observations"
            ].append({

                "text":
                    f"{name} seemed flirtatious.",

                "weight":
                    0.7
            })

            result[
                "relationship_effects"
            ] = {

                "attraction": 8,

                "friendship": 2
            }

            result[
                "conversation_effects"
            ] = {

                "emotional_charge": 0.25
            }
        else:
            result[
                "observations"
            ].append({

                "text":
                    f"{name} tried to flirt but came across nervous and fumbling.",

                "weight":
                    0.4
            })

            result[
                "relationship_effects"
            ] = {

                "attraction": -1
            }

    # =====================================================
    # JOKE
    # =====================================================

    elif speech_act == "joke":

        from systems.contested_checks import resolve_check
        check = resolve_check("joke", speaker, listener, world)
        landed = check["success"] if check else True

        if landed:
            result[
                "observations"
            ].append({

                "text":
                    f"{name} made a genuinely funny joke.",

                "weight":
                    0.4
            })

            result[
                "relationship_effects"
            ] = {

                "friendship": 3,

                "comfort": 3
            }
        else:
            result[
                "observations"
            ].append({

                "text":
                    f"{name}'s joke fell flat.",

                "weight":
                    0.2
            })

    # =====================================================
    # GUILT TRIP
    # =====================================================

    elif speech_act == "guilt_trip":

        from systems.contested_checks import resolve_check
        check = resolve_check("guilt_trip", speaker, listener, world)
        landed = check["success"] if check else True

        if landed:
            result[
                "observations"
            ].append({

                "text":
                    f"{name} made {listener.get('name', 'them')} feel guilty about it.",

                "weight":
                    0.6
            })

            # A landed guilt trip is a real felt-guilt cost on the
            # listener, not just an observation -- applied directly as
            # stress rather than through result["emotional_effects"],
            # which nothing in this module ever actually applies (a
            # pre-existing gap, confirmed via analyze_message()'s body --
            # only relationship_effects/conversation_effects get a real
            # apply_*() pass).
            from systems.meters import happened
            happened(listener, world, "made_to_feel_guilty")
        else:
            # A guilt trip that doesn't land reads as manipulative rather
            # than sympathetic -- a real relationship cost, not a no-op.
            result[
                "observations"
            ].append({

                "text":
                    f"{name} tried to guilt-trip {listener.get('name', 'them')}, but it just seemed manipulative.",

                "weight":
                    0.5
            })

            result[
                "relationship_effects"
            ] = {

                "trust": -3,

                "friendship": -2
            }

    # =====================================================
    # INSULT
    # =====================================================

    elif speech_act == "insult":

        result[
            "observations"
        ].append({

            "text":
                f"{name} came across as hostile and disrespectful.",

            "weight":
                0.9
        })

        result[
            "relationship_effects"
        ] = {

            "trust": -8,

            "friendship": -10,

            "hostility": 10
        }

        result[
            "conversation_effects"
        ] = {

            "tension": 0.3,

            "awkwardness": 0.2
        }

    # =====================================================
    # ACCUSE -- confirmed real gap: brain/llm_brain.py's own prompt tells
    # the model "an insult or accuse raises tension and can damage trust,"
    # and brain/conversations.py's apply_conversation_dynamics already
    # raises tension for it, but this function -- the one that actually
    # applies stored relationship/observation consequences -- had no
    # branch for "accuse" at all, so being accused carried literally no
    # lasting effect on how the listener regards the accuser despite the
    # documented behavior. Smaller than insult's own effect (an accusation
    # is a claim, not a demeaning attack -- see conversation.accusation's
    # own real reply options, which already let the listener push back or
    # explain rather than just react to raw hostility).
    # =====================================================

    elif speech_act == "accuse":

        result[
            "observations"
        ].append({

            "text":
                f"{name} accused you of something.",

            "weight":
                0.7
        })

        result[
            "relationship_effects"
        ] = {

            "trust": -5,

            "resentment": 6
        }

        result[
            "conversation_effects"
        ] = {

            "tension": 0.3,

            "awkwardness": 0.15
        }

    # =====================================================
    # CHALLENGE -- same confirmed-gap reasoning as ACCUSE above. Used as a
    # real reply speech_act by both conversation.insult's challenge_them
    # and conversation.accusation's get_defensive options, but had no
    # consequence branch of its own -- picking either option previously
    # had the exact same (zero) relationship effect as ignoring the
    # provocation outright.
    # =====================================================

    elif speech_act == "challenge":

        result[
            "observations"
        ].append({

            "text":
                f"{name} pushed back hard.",

            "weight":
                0.5
        })

        result[
            "relationship_effects"
        ] = {

            "trust": -2,

            "hostility": 4
        }

        result[
            "conversation_effects"
        ] = {

            "tension": 0.25
        }

    # =====================================================
    # VULNERABILITY
    # =====================================================

    elif speech_act in [

        "vulnerable",

        "confession"
    ]:

        result[
            "observations"
        ].append({

            "text":
                f"{name} seemed emotionally vulnerable.",

            "weight":
                0.8
        })

        result[
            "relationship_effects"
        ] = {

            "trust": 7,

            "friendship": 5
        }

        result[
            "conversation_effects"
        ] = {

            "emotional_charge": 0.35
        }

    # =====================================================
    # DEFENSIVE
    # =====================================================

    elif speech_act == "defensive":

        result[
            "observations"
        ].append({

            "text":
                f"{name} seemed insecure or defensive.",

            "weight":
                0.5
        })

    # =====================================================
    # DISMISSIVE
    # =====================================================

    elif speech_act == "dismissive":

        result[
            "observations"
        ].append({

            "text":
                f"{name} seemed dismissive and emotionally distant.",

            "weight":
                0.7
        })

        result[
            "relationship_effects"
        ] = {

            "trust": -5,

            "friendship": -4
        }

        result[
            "conversation_effects"
        ] = {

            "awkwardness": 0.25,

            "tension": 0.15
        }

    # =====================================================
    # COMFORT
    # =====================================================

    elif speech_act in [

        "comfort",

        "supportive"
    ]:

        result[
            "observations"
        ].append({

            "text":
                f"{name} seemed emotionally supportive.",

            "weight":
                0.7
        })

        result[
            "relationship_effects"
        ] = {

            "trust": 10,

            "friendship": 6
        }

        result[
            "emotional_effects"
        ] = {

            "comfort": 0.4
        }

    # =====================================================
    # BRAGGING
    # =====================================================

    elif speech_act == "brag":

        result[
            "observations"
        ].append({

            "text":
                f"{name} seemed attention-seeking.",

            "weight":
                0.4
        })

    # =====================================================
    # GOSSIP
    # =====================================================

    elif speech_act == "gossip":

        result[
            "observations"
        ].append({

            "text":
                f"{name} was gossiping about other people.",

            "weight":
                0.6
        })

        # Curiosity-scaled secret transfer (see systems/secrets.py's
        # dormant reveal_secret) -- a curious teller is more willing to
        # share what they've heard, a curious listener is more likely
        # to actually get it out of them. Only ever relays a secret the
        # speaker genuinely already knows; never fabricates one.
        if world is not None:

            speaker_curiosity = speaker.get("curiosity", 50) / 100.0
            listener_curiosity = listener.get("curiosity", 50) / 100.0

            candidates = []
            for keeper in world.get("characters", {}).values():
                for secret in keeper.get("secrets", []):
                    known_by = secret.get("known_by", [])
                    speaker_knows = speaker["id"] == keeper["id"] or speaker["id"] in known_by
                    listener_knows = listener["id"] == keeper["id"] or listener["id"] in known_by
                    if not speaker_knows or listener_knows:
                        continue
                    if listener["id"] in secret.get("subject_ids", []):
                        continue
                    candidates.append(secret)

            if candidates:
                juiciest = max(candidates, key=lambda s: s.get("severity", 0))
                chance = 0.15 + 0.35 * speaker_curiosity + 0.25 * listener_curiosity
                if builds(speaker, f"lets_slip:{juiciest.get('id')}", chance):
                    from systems.secrets import reveal_secret
                    reveal_secret(juiciest, listener["id"], world, method="told")

                    result[
                        "observations"
                    ].append({

                        "text":
                            f"{name} let slip something you didn't know before.",

                        "weight":
                            0.5
                    })

        # Real opinion-of-a-third-party transfer, alongside the secret
        # transfer above -- same "pick something the speaker genuinely
        # already holds, don't try to parse the free-text utterance" shape
        # as the secret-reveal block. Belief/opinion spec sections 18-20
        # are explicit that a belief about a person is NOT the same thing
        # as a relationship score ("do not make love=0.87 the primary
        # representation") -- so this updates the listener's real
        # "person:<id>" opinion (brain/opinions.py, the SAME attitude
        # engine systems/media.py::get_source_trust uses for outlets) as
        # the one and only place this fact lives. It deliberately does
        # NOT also nudge relationships[target]["trust"/"respect"] --
        # those stay reserved for DIRECT interaction (compliments,
        # insults, ...) via apply_relationship_effects above; writing
        # hearsay into both would be exactly the parallel-state problem
        # this is trying to avoid. Anything that should weigh hearsay
        # (contract/proposal acceptance, per spec section 90) should read
        # get_current_opinion(c, f"person:{id}") directly -- a later,
        # separate migration, not grafted on here.
        #
        # nudge_opinion/shift_opinion's own resistance math (confidence-
        # gated) already gives diminishing returns to repeated exposure
        # (spec section 66), AND -- since source_id is passed below --
        # automatically discounts a repeat from the SAME speaker (spec
        # sections 37-38, invariant #10; see brain/opinions.py::
        # shift_opinion's own note). That's still a partial, not full,
        # fix: it doesn't trace a claim across multiple DIFFERENT people
        # back to one shared origin (real InformationLineage tracking) --
        # flagged as still-missing, not silently pretended away.
        if world is not None:
            chars = world.get("characters", {})
            candidates = [
                (oid, rel) for oid, rel in speaker.get("relationships", {}).items()
                if oid not in (speaker["id"], listener["id"]) and oid in chars
                and abs(rel.get("trust", 0)) + abs(rel.get("respect", 0)) >= 15
            ]
            if candidates:
                target_id, srel = max(
                    candidates,
                    key=lambda kv: abs(kv[1].get("trust", 0)) + abs(kv[1].get("respect", 0)),
                )
                target = chars[target_id]
                listener_trust_in_speaker = listener.get(
                    "relationships", {}
                ).get(speaker["id"], {}).get("trust", 0)
                credence = max(0.1, min(1.0, 0.4 + listener_trust_in_speaker / 200.0))

                topic = f"person:{target_id}"
                magnitude = (abs(srel.get("trust", 0)) + abs(srel.get("respect", 0))) / 200.0
                sentiment = "positive" if srel.get("trust", 0) + srel.get("respect", 0) >= 0 else "negative"
                intensity = min(0.6, magnitude * credence)

                if intensity > 0.03:
                    nudge_opinion(
                        listener, topic, sentiment, intensity, world.get("tick", 0),
                        reasoning=f"heard from {name} about {target.get('name', target_id)}",
                        source_id=speaker["id"],
                    )

                    result[
                        "observations"
                    ].append({

                        "text":
                            f"{name} told you what they really think of "
                            f"{target.get('name', 'someone')}.",

                        "weight":
                            0.3
                    })

        # Chain spread (systems/stories.py) -- the listener re-evaluates
        # what was just said from THEIR OWN perspective (own relationship
        # to whoever it's about, own interest weighting), NOT an
        # inherited copy of the teller's value -- a story that thrilled
        # the teller might land flat here, and vice versa.
        if world is not None:
            try:
                from systems.stories import evaluate_story_worthiness
                rel = listener.get("relationships", {}).get(speaker.get("id"), {})
                trust_factor = max(0.3, rel.get("trust", 0) / 100.0)
                fake_mem = {
                    "text": utterance, "importance": 0.6 * trust_factor,
                    "tags": [], "people": [speaker.get("id")],
                    "tick": world.get("tick", 0), "id": None, "kind": "story_heard",
                }
                evaluate_story_worthiness(listener, fake_mem)
            except Exception:
                pass

    # =====================================================
    # QUESTION -- curious characters lean personal/prying (family,
    # background, "where are you from"); see systems/curiosity.py and
    # the matching narrative nudge in context_builder.py's
    # _build_curiosity_context. Bias via a mild social nuance rather
    # than parsing the literal utterance for topic -- the LLM decides
    # what to actually ask, this just reflects the tone landing.
    # =====================================================

    elif speech_act == "question":

        result[
            "observations"
        ].append({

            "text":
                f"{name} asked you something.",

            "weight":
                0.2
        })

        if speaker.get("curiosity", 50) >= 70:

            result[
                "observations"
            ].append({

                "text":
                    f"{name} seemed genuinely curious about your life -- "
                    "a bit personal, but not unkind.",

                "weight":
                    0.3
            })

            result[
                "relationship_effects"
            ] = {

                "friendship": 1
            }

    # =====================================================
    # AWKWARD
    # =====================================================

    elif speech_act == "awkward_silence":

        result[
            "observations"
        ].append({

            "text":
                "The interaction became awkward.",

            "weight":
                0.4
        })

        result[
            "conversation_effects"
        ] = {

            "awkwardness": 0.3
        }

    # =====================================================
    # URGENT REPORT — secondhand witness alert. Relays the speaker's own
    # witnessed_offenses (systems/excuses.py::
    # check_witnessed_hostility_for_observer, systems/hostile_actions.py's
    # recent_hostile_acts tagging) onto the listener, who was never
    # actually near the scene. Because witnessed_offenses already drives
    # confront/call_911 availability and the narrative witnessed-offense
    # line (context_builder.py), this is the entire secondhand mechanism
    # — no separate belief/pursuit system needed. Only relays a real
    # witnessed tag; there's no fabrication path.
    # =====================================================

    elif speech_act == "urgent_report":

        speaker_witnessed = speaker.get("witnessed_offenses", {})
        if speaker_witnessed and world is not None:
            offender_id, _tick = max(speaker_witnessed.items(), key=lambda kv: kv[1])
            listener.setdefault("witnessed_offenses", {})[offender_id] = world.get("tick", 0)

            result[
                "observations"
            ].append({

                "text":
                    f"{name} warned about something dangerous.",

                "weight":
                    0.7
            })

            result[
                "emotional_effects"
            ] = {

                "fear": 0.2
            }


# =========================================================
# TONE ANALYSIS
# =========================================================

def apply_tone_analysis(

    result,

    conv,

    speech_act
):

    tension = conv.get(
        "tension",
        0
    )

    awkwardness = conv.get(
        "awkwardness",
        0
    )

    emotional_charge = conv.get(
        "emotional_charge",
        0
    )

    if tension > 0.6:

        result[
            "observations"
        ].append({

            "text":
                "The conversation felt tense.",

            "weight":
                0.5
        })

    if awkwardness > 0.5:

        result[
            "observations"
        ].append({

            "text":
                "The interaction felt awkward.",

            "weight":
                0.4
        })

    if emotional_charge > 0.7:

        result[
            "observations"
        ].append({

            "text":
                "The conversation felt emotionally intense.",

            "weight":
                0.6
        })


# =========================================================
# APPLY RELATIONSHIP EFFECTS
# =========================================================

def apply_relationship_effects(

    speaker,

    listener,

    result
):

    effects = result.get(
        "relationship_effects",
        {}
    )

    for stat, amount in effects.items():

        modify_relationship(

            listener,

            speaker["id"],

            stat,

            amount
        )


# =========================================================
# APPLY CONVERSATION EFFECTS
# =========================================================

def apply_conversation_effects(

    conv,

    result
):

    effects = result.get(
        "conversation_effects",
        {}
    )

    for k, v in effects.items():

        conv[k] = max(

            0,

            min(

                1.0,

                conv.get(k, 0)
                + v
            )
        )


# =========================================================
# MEMORY STORAGE
# =========================================================

def store_conversation_memory(

    listener,

    speaker,

    result,

    world
):

    observations = result.get(
        "observations",
        []
    )

    if not observations:
        return

    strongest = max(

        observations,

        key=lambda x: x.get(
            "weight",
            0
        )
    )

    text = strongest["text"]

    store_memory(

        listener,

        text,

        tags=[

            "conversation",

            "social"
        ],

        people=[
            speaker["id"]
        ],

        emotional_impact=
            strongest.get(
                "weight",
                0.4
            ),

        source="conversation_analysis",

        tick=world["tick"]
    )


# =========================================================
# BUILD SOCIAL AFTEREFFECTS
# =========================================================

def build_social_aftereffects(

    result
):

    effects = []

    rel = result.get(
        "relationship_effects",
        {}
    )

    if rel.get(
        "hostility",
        0
    ) > 5:

        effects.append(
            "lingering_tension"
        )

    if rel.get(
        "trust",
        0
    ) > 5:

        effects.append(
            "increased_closeness"
        )

    if rel.get(
        "attraction",
        0
    ) > 5:

        effects.append(
            "romantic_interest"
        )

    return effects


# =========================================================
# SHOULD SCHEDULE REFLECTION
# =========================================================

def should_schedule_reflection(

    result
):

    rel = result.get(
        "relationship_effects",
        {}
    )

    total = sum(

        abs(v)

        for v in rel.values()
    )

    return total >= 8