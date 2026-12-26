"""
systems/conversation_goals.py

Each conversation participant privately forms their own goal for talking
to this specific other person -- genuine interest in the topic, hoping to
ask a favor, trying to make a good impression, staying cordial/tactical
with someone low-stakes (a coworker you might need later), or (family/
close friends only) just not being interested in this particular
conversation right now. Reuses systems/choice.py::choose() exactly like
every other in-character decision in this codebase (outfits, meals,
jobs) -- one LLM-backed pick from a relationship-appropriate, occasion-
filtered option pool, not a hardcoded rule.

conv["goals"][char_id] = {"type", "label"} -- assigned once, lazily, the
first time that character speaks in the conversation (see
action_router.py::apply_speech()). Deliberately per-participant, not a
single conv-level field: two people in the same conversation can (and
often should) want very different things from it.
"""

_FAVOR_TAGS = {"neutral", "acquaintance", "close", "romantic", "coworker"}

# How many consecutive off-goal turns a "not_interested" participant
# tolerates before disengaging without spending a real LLM turn on it --
# the plan's "early exit, same fast-path principle as Phase 5" clause.
DISENGAGE_STREAK = 3


def _has_favor_motive(c):
    """True if c has a real unresolved want on the books (see
    systems/persistent_desires.py, and systems/expectation_planner.py's
    hard-blocker fallback which also lands here) -- not just flavor,
    an actual open desire this conversation could plausibly resolve."""
    return bool(c.get("persistent_desires"))


def _best_story_for(c, world, other_id):
    """Highest-value live story (systems/stories.py) c hasn't already
    told other_id, where other_id shows up in that story's own predicted
    best_audience -- i.e. c specifically wants to tell THIS person, not
    just anyone. Returns the story id, or None. Lazily computes
    best_audience the first time a story is actually considered here
    (add_story() itself has no `world` to do it at creation time)."""
    from systems.stories import predict_best_audience
    best = None
    for story in c.get("notable_stories", []):
        if other_id in story.get("told_to", []):
            continue
        if not story.get("best_audience"):
            predict_best_audience(c, world, story)
        if other_id not in story.get("best_audience", []):
            continue
        if best is None or story["value"] > best["value"]:
            best = story
    return best["id"] if best else None


def _occasion_for(c, other, world):
    rel = c.get("relationships", {}).get(other["id"], {})
    if (rel.get("romantic_interest", 0) or rel.get("attraction", 0)) > 40:
        return "romantic"
    if rel.get("kinship") or rel.get("state") == "close_friend":
        return "close"
    if c.get("company_id") and c.get("company_id") == other.get("company_id"):
        return "coworker"
    if rel.get("state") == "acquaintance":
        return "acquaintance"
    return "neutral"


def assign_conversation_goal(c, world, conv, other_id):
    """Lazily assigns and returns c's goal for this conversation with
    other_id. Idempotent -- a second call for the same pair just returns
    what was already decided, since a goal is set once per conversation,
    not re-rolled every turn."""
    goals = conv.setdefault("goals", {})
    if other_id in goals:
        return goals[other_id]

    other = world.get("characters", {}).get(other_id)
    if not other:
        return None

    occasion = _occasion_for(c, other, world)

    options = [
        {"id": "topic_interest", "tags": ["neutral", "close", "acquaintance", "coworker", "romantic"],
         "label": "genuinely interested in the subject"},
        {"id": "cordial_tactical", "tags": ["neutral", "acquaintance", "coworker"],
         "label": "keeping things pleasant and useful — might need them later"},
    ]
    if occasion == "romantic":
        options.append({"id": "impress", "tags": ["romantic"],
                         "label": "trying to make a good impression"})
    if _has_favor_motive(c):
        options.append({"id": "favor", "tags": list(_FAVOR_TAGS),
                         "label": "hoping to find an opening to ask them for something"})
    story_id = _best_story_for(c, world, other_id)
    if story_id:
        options.append({"id": "share_story", "tags": ["neutral", "acquaintance", "close", "coworker", "romantic"],
                         "label": "eager to tell them something they'll want to hear",
                         "story_id": story_id})
    if occasion == "close":
        options.append({"id": "not_interested", "tags": ["close"],
                         "label": "not really interested in this particular conversation right now"})
    # A political debate reads right for an acquaintance/coworker (someone
    # you're not intimate with, but who's a real enough presence to spar
    # with) -- a stranger doesn't warrant it, a spouse/close friend chat
    # isn't the venue for it. systems/politics.py::choose_political_topic()
    # picks which real issue, weighted by what each side's party actually
    # campaigns on.
    if occasion in ("acquaintance", "coworker"):
        options.append({"id": "political_debate", "tags": ["acquaintance", "coworker"],
                         "label": "itching to get into a political debate with them"})

    from systems.choice import choose
    # Name the other party: the prompt used to say only "a conversation goal",
    # with nothing saying who the conversation was with.
    picked = choose(c, world, "conversation goal", options, occasion=occasion,
                    context=f"You are in a conversation with {other.get('name', 'someone')}.")
    if picked:
        goal = {"type": picked["id"], "label": picked["label"]}
        if picked["id"] == "share_story":
            goal["story_id"] = picked.get("story_id")
        elif picked["id"] == "political_debate":
            from systems.politics import choose_political_topic
            topic = choose_political_topic(c, other, world)
            goal["topic"] = topic
            from systems.talk_scripts import enabled
            if not enabled(world):                 # written as a whole: it's about what was said, not a debate one of
                conv["topic"] = topic              # them was itching for (a talk about gardening was filed as "police")
    else:
        goal = {"type": "topic_interest", "label": "genuinely interested in the subject"}
    goals[other_id] = goal
    return goal


def _on_goal(goal, topic, conv):
    """No-LLM-call heuristic for whether THIS message trended toward
    the listener's own goal -- deliberately coarse (topic/goal-type
    matching only), since the point is a cheap streak signal, not real
    language understanding."""
    if goal["type"] == "not_interested":
        return False  # nothing to trend toward -- see check_goal_trending
    if goal["type"] == "topic_interest":
        return topic == conv.get("topic")
    if goal["type"] == "favor":
        return topic == "favor" or (topic or "").startswith("ask_")
    return True  # impress / cordial_tactical: any real engagement counts


def check_goal_trending(conv, listener, topic):
    """Call from action_router.py::apply_speech() after analyze_message().
    Tracks a per-listener off-goal streak on the conversation; once a
    "not_interested" participant's streak crosses DISENGAGE_STREAK, retires
    the conversation for them without spending a real LLM turn on it --
    same fast-path principle as social_projects.py's hard-conflict
    auto-decline. Returns the updated streak count (mainly for tests)."""
    goal = conv.get("goals", {}).get(listener["id"])
    if not goal:
        return 0

    # A purposeful phone call (see PHONE_SMALL_TALK_GOALS) expects a
    # real amount of small talk before "the point" -- every turn before
    # conv["small_talk_turns_required"] counts as on-goal regardless of
    # content, so a character isn't penalized (or pushed to blurt out
    # the real reason) before a natural amount of chit-chat has passed.
    required = conv.get("small_talk_turns_required")
    if required and conv.get("turn_count", 0) < required:
        return 0

    streak_map = conv.setdefault("_off_goal_streak", {})
    if _on_goal(goal, topic, conv):
        streak_map[listener["id"]] = 0
        return 0

    streak = streak_map.get(listener["id"], 0) + 1
    streak_map[listener["id"]] = streak

    # A scripted conversation (systems/talk_scripts.py) says its remaining lines and ends itself: switching it off here
    # dropped them after 5-6 lines (live 2026-12-26: most of the 715 in the archive with no end reason).
    if goal["type"] == "not_interested" and streak >= DISENGAGE_STREAK and not conv.get("scripted"):
        conv["active"] = False
        conv["end_reason"] = "lost_interest"

    return streak
