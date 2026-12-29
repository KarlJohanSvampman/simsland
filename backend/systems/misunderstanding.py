"""
systems/misunderstanding.py -- mishearing, misunderstanding and the misconceptions they leave behind.

The user (2026-12-10): "a score [of] how intuitive a sim is to understand when talking, this should decide if people
misunderstand or mishear the more, although number of conversations between two characters in the past should mean
it gets better ... generate misconceptions when we deem it so that a sim would misunderstand something ... their tags
decide how they mishear: will they just say what? will they be patient and have manners or increasingly frustrated and
impatient, do they have prejudice and will they therefore insert something in place of what was [said], put words in
the other's mouth that are assuming something about their character, will they hear something that could be construed
as embarrassing leading to more misconception."

When a conversation is written (llm/talk_script.py::build_request), plan() decides whether one of the two gets
something wrong, and how:

CHANCE that L gets S wrong = (1 - S's intelligibility, systems/voice.py) x 0.6
                          + what L can't hear right now x 0.3 (in person / on the phone: their activity and the room's
                            noise, systems/attention.py)
                          + 0.06 per vocabulary tier S is above L
                          + 0.05 on the phone,
                          / (1 + past conversations between them / 6)  -- people get used to each other
                          capped at 0.6. Texts and emails: misunderstood, never misheard.
KIND   mishear (in person / phone, when L's hearing or S's clarity is the problem) or misunderstand (the meaning).
STYLE  from L's traits and their view of S (first match):
         prejudice     -- a firm unfavourable principle toward people like S (systems/mentality.py), or judgmental /
                          paranoid / prejudiced: fills the gap with an assumption about S and puts words in S's mouth
         embarrassing  -- insecure / anxious / self-conscious (or a flirtatious talk): hears it as something
                          embarrassing, which breeds a further misconception
         goes_along    -- shy / conformist / people-pleasing: doesn't let on, answers what they thought was said
         frustrated    -- impatient / irritable / short-tempered: asks again, shorter each time; it sours things
         patient       -- patient / polite / kind / compassionate: asks politely, checks, clears it up
         asks_again    -- everyone else: "What?" / "Huh?" and it gets repeated
The writer is told where it goes wrong and how it plays out, and ends with "MISCONCEPTION: <what L still wrongly
believes>" (or none). record() keeps an uncleared one: a memory for L ("I could swear Patrick said..."), on
L's misconceptions list, and -- when it was prejudice or embarrassment -- a small grievance.
"""

import random
from systems.build_up import builds

MAX_CHANCE = 0.6
PREJUDICED = {"judgmental", "paranoid", "prejudiced", "bigoted", "xenophobic", "narrow_minded"}
EMBARRASSABLE = {"insecure", "anxious", "self_conscious", "sensitive", "awkward", "shy"}
GOES_ALONG = {"shy", "conformist", "people_pleaser", "agreeable", "timid", "submissive"}
IMPATIENT = {"impatient", "irritable", "short_tempered", "hot_tempered", "grumpy", "aggressive"}
PATIENT = {"patient", "polite", "kind", "compassionate", "easygoing", "gentle", "tactful"}


def _first(c):
    return str(c.get("first_name") or c.get("name") or "they").split(" ")[0]


def _traits(c):
    return {str(t).lower() for t in (c.get("traits") or [])}


def familiarity(a, b):
    """How many conversations they've had (the archive's log on each of them)."""
    n = sum(1 for e in a.get("conversation_log") or [] if b.get("id") in (e.get("participants") or []))
    return n


def hearing_loss(listener, world, medium):
    if medium not in ("in_person", "call"):
        return 0.0
    try:
        from systems.attention import adjust
        got, _ = adjust(listener, world, 0.8)
        return max(0.0, 1 - got / 0.8)
    except Exception:                                     # noqa: BLE001
        return 0.0


def chance(speaker, listener, world, medium="in_person"):
    from systems import voice as V
    sv, lv = V.ensure(speaker, world), V.ensure(listener, world)
    intel = sv.get("intelligibility")
    if intel is None:
        intel = V.intelligibility(speaker, world)
    p = (1 - intel) * 0.6 + hearing_loss(listener, world, medium) * 0.3
    gap = V.VOCAB_TIER.get(sv.get("vocabulary"), 2) - V.VOCAB_TIER.get(lv.get("vocabulary"), 2)
    p += 0.06 * max(0, gap)
    if medium == "call":
        p += 0.05
    p /= 1 + familiarity(listener, speaker) / 6.0
    return round(min(MAX_CHANCE, max(0.0, p)), 3)


def style(listener, speaker, world, intention=None, rng=random):
    t = _traits(listener)
    stance = None
    try:
        from systems.mentality import principle_stance_toward
        stance = principle_stance_toward(listener, speaker, world)
    except Exception:                                     # noqa: BLE001
        pass
    firm_against = stance and stance.get("op") == ">" and stance.get("sentiment") == "unfavorable"
    if firm_against or (t & PREJUDICED and builds(listener, "prejudice", 0.6)):
        what = None
        if firm_against:
            what = f"what {stance.get('concept_label') or 'people like them'} are like" + (
                f" ({stance['adjective_label']})" if stance.get("adjective_label") else "")
        return "prejudice", what
    if t & EMBARRASSABLE and (intention in ("flirt",) or builds(listener, "embarrassed", 0.4)):
        return "embarrassing", None
    if t & GOES_ALONG:
        return "goes_along", None
    if t & IMPATIENT:
        return "frustrated", None
    if t & PATIENT:
        return "patient", None
    return "asks_again", None


HOW = {
    "asks_again": "{L} just says \"What?\" or \"Huh?\" and {S} has to say it again -- maybe more than once.",
    "patient": "{L} politely asks {S} to say it again, or checks what {S} meant, and it gets cleared up.",
    "frustrated": "{L} asks again, and gets shorter and more irritated each time they don't catch it; it sours the mood.",
    "prejudice": ("instead of asking, {L} fills the gap with an assumption about {S}{about} and puts words in {S}'s "
                  "mouth; {S} may or may not manage to correct it."),
    "embarrassing": ("{L} takes it as something embarrassing or suggestive and reacts to that, which leads to a further "
                     "misunderstanding before -- or without -- it being straightened out."),
    "goes_along": ("{L} doesn't let on: nods along and answers what they thought was said, so the conversation goes "
                   "slightly off course."),
}


def _over_their_head(speaker, listener, world):
    """The words themselves are the trouble, not hearing them."""
    from systems import voice as V
    tier = lambda c: V.VOCAB_TIER.get(V.ensure(c, world).get("vocabulary"), 2)                       # noqa: E731
    return tier(speaker) > tier(listener)


def plan(world, a, b, medium="in_person", intention=None, rng=random):
    """For a conversation between a (who started it) and b: None, or {"who": "a"|"b", "listener", "speaker", "kind",
    "style", "brief"} -- the instruction for the writer."""
    pa, pb = chance(a, b, world, medium), chance(b, a, world, medium)       # b gets a wrong / a gets b wrong
    # no dice (the user, 2026-12-29): it adds up over their talks, the harder they are for each other to follow
    b_wrong, a_wrong = builds(b, f"gets_wrong:{a.get('id')}", pa), builds(a, f"gets_wrong:{b.get('id')}", pb)
    if b_wrong and (pa >= pb or not a_wrong):
        listener, speaker, who = b, a, "b"
    elif a_wrong:
        listener, speaker, who = a, b, "a"
    else:
        return None
    sty, about = style(listener, speaker, world, intention, rng)
    heard = medium in ("in_person", "call") and (hearing_loss(listener, world, medium) >= 0.1 or not _over_their_head(speaker, listener, world))
    kind = "mishear" if heard else "misunderstand"
    L, S = _first(listener), _first(speaker)
    verb = "mishears" if kind == "mishear" else "misunderstands"
    how = HOW[sty].format(L=L, S=S, about=f" ({about})" if about else "")
    brief = (f"Somewhere in the first half, {L} {verb} something {S} says -- {how} Keep it natural, the way it really "
             f"happens. At the very end, after the last line, add one more line: \"MISCONCEPTION: <what {L} still "
             f"wrongly believes {S} said or meant>\" -- or \"MISCONCEPTION: none\" if it was cleared up.")
    return {"who": who, "listener": listener["id"], "speaker": speaker["id"], "kind": kind, "style": sty,
            "brief": brief}


def record(world, misunderstanding, text):
    """The written conversation came back with what's still believed (or "none")."""
    if not misunderstanding or not text:
        return None
    text = str(text).strip().strip('"').strip()
    if not text or text.lower().rstrip(".") in ("none", "nothing", "n/a", "cleared up"):
        return None
    chars = world.get("characters") or {}
    listener, speaker = chars.get(misunderstanding["listener"]), chars.get(misunderstanding["speaker"])
    if not listener or not speaker:
        return None
    tick = world.get("tick", 0)
    entry = {"about": speaker["id"], "belief": text[:200], "tick": tick, "kind": misunderstanding.get("kind"),
             "style": misunderstanding.get("style")}
    lst = listener.setdefault("misconceptions", [])
    lst.append(entry)
    del lst[:-20]
    try:
        from brain.memory import store_memory
        store_memory(listener, f"I could swear {speaker.get('name')}... {text[:180]}", importance=0.45,
                     tags=["misconception", misunderstanding.get("kind") or "misunderstanding"],
                     people=[speaker["id"]], tick=tick, source="conversation")
    except Exception:                                     # noqa: BLE001
        pass
    if misunderstanding.get("style") in ("prejudice", "embarrassing"):
        try:
            from systems.grievances import add_grievance
            add_grievance(listener, speaker["id"], "misunderstood_remark", world, severity=3,
                          details={"what": text[:120]})
        except Exception:                                 # noqa: BLE001
            pass
    return entry
