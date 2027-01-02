"""
llm/talk_script.py -- one model call writes the whole conversation (the user, 2026-11-28: "I want the AI to generate the
whole conversations once initiated, with both people's state of mind and interests, and their standing and reputation,
and relationship -- this way we should get coherent conversations").

    build_request(world, a, b, medium, opener, ack, engagement)   plain data, on the tick thread
    write(req)                                                     blocking, on a bg_llm worker: [{"speaker", "line"}]

The request carries everything the writer needs about both people -- who they are, how they are right now and why,
what they care about, how they talk, what they are to each other (both ways), their standing and reputation, history
between them, what they agreed, what's unresolved, what they've talked about lately -- plus why the conversation was
started (the initiator's conversation act, systems/conversation_acts.py) and the lines already said (the opener, and
the other person's first answer). The writer continues from there to a natural end. systems/talk_scripts.py plays it
back, line by line, through each person's speech queue (systems/speech_queue.py).
"""

from systems.states import mind
import re

from llm.llm_client import call_llm_safe
from llm.llm_gate import run_llm_call, PRIORITY_BACKGROUND
from systems.build_up import builds, pick

MIN_LINES = 1           # fewer new lines than this and the answer is not used
MAX_LINES = 16

_MEDIUM = {
    "in_person": "face to face",
    "call": "a phone call",
    "text": "text messages (SMS / a messaging app)",
    "email": "emails",
}
_STYLE = {
    "in_person": "Spoken lines: natural, the way people really talk, interruptions and short answers are fine.",
    "call": "A phone call: spoken lines, phone manners (no one can see the other). It ends with a goodbye / hanging up.",
    "text": ("Text messages: short, informal, the way people really text -- a few words to a couple of sentences each. "
             "Someone can send two or three in a row. No stage directions."),
    "email": "Emails: a few sentences each, a greeting and a sign-off where it fits. Usually 2-4 emails in total.",
}


# ── what the writer is told about each person ────────────────────────────────────────────────────────────────────────

def _n(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _first(c):
    return (c.get("name") or "someone").split(" ")[0]


def _band(v, words):
    """-100..100 (or 0..100) -> a word."""
    for floor, w in words:
        if v >= floor:
            return w
    return words[-1][1]


_FEEL = [(60, "very high"), (25, "high"), (-25, "middling"), (-60, "low"), (-999, "very low")]
_STANDING = [(60, "they think the world of them"), (25, "they think well of them"), (-20, "neutral"),
             (-50, "they think poorly of them"), (-999, "they can't stand them")]


_INTERNAL_TRAIT = re.compile(r"^(cognition|exercise|diet|sleep)_|_(balanced|consistent)$")


def _traits(c):
    """Personality traits as words -- not the internal tags ("cognition_logical", "exercise_consistent")."""
    found = list(dict.fromkeys([*(c.get("traits") or []), *(c.get("personality_traits") or [])]))
    return [t for t in found if not _INTERNAL_TRAIT.search(str(t))][:8]


def _doing(c, world):
    act = c.get("activity") or {}
    t = act.get("type")
    if not t:
        return "nothing in particular"
    try:
        from systems.screen_activity import current
        s = current(c)
        if s:
            return f"{t.replace('_', ' ')} ({s.get('what')})"
    except Exception:                                     # noqa: BLE001
        pass
    return t.replace("_", " ")


def _job(c):
    j = c.get("job")
    if isinstance(j, dict) and (j.get("title") or j.get("name")):
        return str(j.get("title") or j.get("name"))
    if c.get("retired"):
        return "retired"
    if c.get("age_group") in ("child", "teen"):
        return "at school" if c.get("school_id") else None
    return "out of work" if c.get("employed") is False else None


def _needs(c):
    """Pressing bodily needs (c["body"], 0-100, high = urgent)."""
    out = []
    body = c.get("body") or {}
    for k, label, at in (("hunger", "hungry", 70), ("fatigue", "tired", 75), ("bladder", "needs the bathroom", 75),
                         ("pain", "in pain", 50)):
        v = body.get(k)
        if isinstance(v, (int, float)) and v >= at:
            out.append(label)
    return out


def _mood(c, world):
    from systems.states import why as state_why
    feel = mind(c)
    why = state_why(c)
    stress = _n(c.get("stress"))
    out = feel + (f" -- {why}" if why else "")
    if stress >= 60:
        out += "; stressed"
    return out


GOOD_FEELINGS = {"content", "cheerful", "playful", "romantic", "energized", "neutral"}
FUNNY = {"funny", "witty", "humorous", "playful", "charismatic", "cheerful", "goofy", "silly", "extroverted", "outgoing",
         "class_clown", "sarcastic", "cynical", "dry_humor"}


def _humour(c, rng=None):
    """In a good mood: now and then, a joke or two -- in their own style (the user, 2026-12-15: "make the sims tell more
    jokes occasionally when they are in a good mood"). '' when not this time."""
    import random as _random
    rng = rng or _random
    mood = c.get("mood") or {}
    feel = mind(c)
    good = mood.get("polarity") == "positive" or feel in GOOD_FEELINGS
    if not good or _n(c.get("stress")) >= 50 or mood.get("polarity") == "negative":
        return ""
    traits = {str(t).lower() for t in list(c.get("traits") or []) + list(c.get("personality_traits") or [])}
    chance = 0.45 + 0.15 * len(traits & FUNNY)
    if not builds(c, "jokes", min(0.9, chance)):
        return ""
    try:
        age = float(c.get("age") or 30)
    except (TypeError, ValueError):
        age = 30.0
    style = ("silly, kid's jokes" if age < 13 else "teasing, a bit cheeky" if age < 20 else
             "dry wit" if traits & {"cynical", "sarcastic", "dry_humor"} else
             "dad jokes" if age >= 45 else "light teasing and quips")
    return f"In a good mood -- likely to crack a joke or two ({style})"


def _reputation(c):
    rep = c.get("reputation") or {}
    bits = []
    if isinstance(rep, dict):
        g = rep.get("global") if rep.get("global") is not None else rep.get("community")
        if g is not None:
            g = _n(g)
            bits.append("well thought of around town" if g >= 0.65 else "poorly thought of around town" if g <= 0.35
                        else "an ordinary reputation")
        if _n(rep.get("notoriety")) >= 0.4:
            bits.append("has a certain notoriety")
    return ", ".join(bits) or None


def _third(text):
    """'your attention' -> 'their attention': the character's own prompt lines are written to them."""
    t = re.sub(r"\byou're\b", "they're", str(text or ""), flags=re.I)
    t = re.sub(r"\byours\b", "theirs", t, flags=re.I)
    t = re.sub(r"\byour\b", "their", t, flags=re.I)
    t = re.sub(r"\byourself\b", "themselves", t, flags=re.I)
    return re.sub(r"\byou\b", "they", t, flags=re.I)


def _short(text, n=130):
    t = str(text or "").strip()
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0].rstrip(",;:-(")
    return cut + "..."


def _top_intention(c):
    for i in sorted(c.get("active_intentions") or [], key=lambda i: -_n(i.get("priority"))):
        r = str(i.get("reason") or i.get("type") or "").replace("_", " ").strip()
        if r:
            return _short(_third(r))
    return None


def person(c, world, other):
    """A few lines about c for the writer."""
    lines = []
    age = c.get("age")
    who = f"{c.get('name')}" + (f", {age}" if age is not None else "") + (f" ({c.get('age_group')})" if c.get("age_group") else "")
    job = _job(c)
    lines.append(who + (f", {job}" if job else ""))
    t = _traits(c)
    if t:
        lines.append("Personality: " + ", ".join(str(x).replace("_", " ") for x in t))
    from systems.personality_profile import mood_traits_now
    from systems.states import means
    for_now = mood_traits_now(c)                          # what the state they're in lends them (systems/states.py)
    if for_now:
        lines.append("Just now also: " + ", ".join(means(x, world) for x in for_now))
    try:                                                  # what the director wrote about them, approved or changed
        from systems.conversation_review import for_the_writer
        lines.extend(for_the_writer(c))
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_script] director's notes: {exc!r}")
    lines.append("Right now: " + _doing(c, world) + "; feeling " + _mood(c, world)
                 + (f"; {', '.join(_needs(c))}" if _needs(c) else ""))
    from systems.demeanour import looks
    from systems.self_pity import for_the_writer as pity
    how, sorry = looks(c), pity(c)
    if how:
        lines.append("To look at (seen face to face, not by text or phone): " + how)
    if sorry:
        lines.append(sorry)
    fun = _humour(c)
    if fun:
        lines.append(fun)
    hobbies = [h.replace("_", " ") for h in (c.get("hobbies") or [])][:5]
    if hobbies:
        lines.append("Into: " + ", ".join(hobbies))
    rep = _reputation(c)
    if rep:
        lines.append("Reputation: " + rep)
    want = _top_intention(c)
    if want:
        lines.append("On their mind: " + want)
    try:
        from systems.voice import describe
        v = describe(c, world).replace("How you talk:", "How they talk:")
        v = re.sub(r"\bYour\b", "Their", v)
        v = re.sub(r"\byou're\b", "they're", re.sub(r"\byour\b", "their", re.sub(r"\byou\b", "they", v)))
        lines.append(v)
        from systems.voice import recent_lines
        said = recent_lines(c, 4)
        if said:
            lines.append("Said lately (not to be reused word for word): " + " / ".join(f'"{s}"' for s in said))
    except Exception:                                     # noqa: BLE001
        pass
    prof = ((world.get("definitions") or {}).get("developmental_profile_registry") or {}).get(c.get("age_group"))
    if prof and prof.get("description"):
        lines.append("A " + str(c.get("age_group")) + ": talks and thinks like one -- not like a small adult.")
    try:                                                  # talking to their own parent: "Mom", never "Rebecca"
        from systems.family_address import parents
        term = next((t for pid, t, kind in parents(c, world) if pid == other.get("id") and t and not kind), None)
        if term:
            lines.append(f"{_first(other)} is their {'mom' if term == 'Mom' else 'dad'}: calls them '{term}', never by first name.")
        elif kin(world, c, other) == "grandchild":
            g = {"female": "Grandma", "male": "Grandpa"}.get(other.get("sex"))
            if g:
                lines.append(f"{_first(other)} is their {g.lower()}: calls them '{g}'.")
        if is_parent_of(world, c, other):                 # and the other way round (live 2026-12-31: Marcus called his son "Dad")
            lines.append(f"{_first(c)} is {_first(other)}'s parent, {_first(other)} is the child: {_first(c)} calls them '{_first(other)}', "
                         f"never 'Dad' or 'Mom'.")
    except Exception:                                     # noqa: BLE001
        pass
    return lines


def is_parent_of(world, c, other):
    """Is c the parent of other?"""
    from systems.family_address import parents
    return any(pid == c.get("id") for pid, _t, _k in parents(other, world)) or kin(world, c, other) in ("parent", "step_parent", "adoptive_parent")


def _label(world, a_id, b_id):
    """What a is to b, said anywhere: a's own relationship entry, the family record, or b's entry turned round."""
    chars = world.get("characters") or {}
    a, b = chars.get(a_id) or {}, chars.get(b_id) or {}
    lab = ((a.get("relationships") or {}).get(b_id) or {}).get("kinship")
    fams = list((world.get("families") or {}).values())
    for f in fams:
        lab = lab or (f.get("relations") or {}).get(f"{a_id}:{b_id}")
    if lab:
        return lab
    other = ((b.get("relationships") or {}).get(a_id) or {}).get("kinship")
    for f in fams:
        other = other or (f.get("relations") or {}).get(f"{b_id}:{a_id}")
    if other:
        try:
            from systems.family import INVERSE
            return INVERSE.get(other, other)
        except Exception:                                 # noqa: BLE001
            return None
    return None


def kin(world, a, b):
    """What a is to b in the family, worked out through a parent when nobody wrote it down (live 2026-11-28: Pamela,
    15, called her grandfather "Dad" -- nothing said how they were related)."""
    lab = _label(world, a.get("id"), b.get("id"))
    if lab:
        return lab
    for mid in (world.get("characters") or {}):
        if mid in (a.get("id"), b.get("id")):
            continue
        x, y = _label(world, a.get("id"), mid), _label(world, mid, b.get("id"))
        if x == "parent" and y == "parent":
            return "grandparent"
        if x == "child" and y == "child":
            return "grandchild"
        if x == "child" and y == "parent":
            return "sibling"
    return None


def _feelings(c, other, world=None):
    rel = (c.get("relationships") or {}).get(other.get("id")) or {}
    bits = []
    kin_ = kin(world, c, other) if world is not None else None
    k = kin_ or rel.get("kinship")
    labels = [str(l).replace("_", " ") for l in rel.get("labels") or [] if l != k]
    if k:
        bits.append(f"{_first(c)} is {_first(other)}'s {str(k).replace('_', ' ')}"
                    if k not in ("spouse",) else f"married to {_first(other)}")
    if not k and c.get("household_id") and c.get("household_id") != other.get("household_id"):
        # Live 2026-12-10: Alexander, 6, and Margaret, the neighbour, were written planning tonight's dinner and
        # tidying "this room" like a mother and son -- nothing said they weren't family.
        bits.append(f"not family -- they don't live together")
    if labels:
        bits.append(", ".join(labels))
    fr, tr, rs = _n(rel.get("friendship")), _n(rel.get("trust")), _n(rel.get("respect"))
    bits.append(f"friendship {_band(fr, _FEEL)}, trust {_band(tr, _FEEL)}, respect {_band(rs, _FEEL)}")
    att = max(_n(rel.get("attraction")), _n(rel.get("romantic_interest")))
    if att >= 30:
        bits.append("attracted to them")
    host = _n(rel.get("hostility")) + _n(rel.get("resentment"))
    if host >= 30:
        bits.append("resentful" if host < 70 else "openly hostile")
    st = rel.get("standing")
    if isinstance(st, dict) and st.get("score") is not None:
        bits.append(_band(_n(st.get("score")), _STANDING))
    return f"{_first(c)} about {_first(other)}: " + "; ".join(bits)


CONFLICT_INTENTIONS = {"resolve_tension", "make_amends", "ask_for_help", "vent"}
CONFLICT_TOPICS = ("household.", "people.between_us")
TONE_ONLY_GRUDGE = 15


def _about_conflict(plans):
    """Is this conversation about what's wrong between them, or the chores? (its intentions, its topic)"""
    if not plans:
        return True                                       # no plan: as before
    if any((plans.get(k) or {}).get("intention") in CONFLICT_INTENTIONS for k in ("a_plan", "b_plan")):
        return True
    tid = str((plans.get("topic") or {}).get("id") or "")
    return tid.startswith(CONFLICT_TOPICS)


def _talked_lately(a, b, world, n=4):
    """Subjects of their last conversations (the archive's reading of them) -- most recent first."""
    out = []
    pair = {a.get("id"), b.get("id")}
    for e in sorted((world.get("conversation_archive") or {}).values(),
                    key=lambda e: -(e.get("ended_tick") or 0) if isinstance(e, dict) else 0):
        if not isinstance(e, dict) or set(e.get("participants") or []) != pair:
            continue
        subj = (e.get("tags") or {}).get("subject") or e.get("subject")
        if subj and subj.lower() not in (x.lower() for x in out):
            out.append(subj)
        if len(out) >= n:
            break
    return out


def _history(a, b, world, plans=None):
    """What's between them. Grudges, the open issue and their agreements only when the conversation is about them
    (2026-12-04: they were in every brief, and 32 of 40 tense conversations were about chores -- friendly ones drifted
    there too, "Violin Lessons and Household Responsibilities"); otherwise a heavy grudge only colours the mood."""
    out = []
    conflict = _about_conflict(plans)
    try:
        from systems.conversation_acts import _grievance, _open_issue, _common, _opinion_clash
        for x, y in ((a, b), (b, a)):
            w, what = _grievance(x, y.get("id"), world)
            if conflict and w >= 5 and what:
                out.append(f"{_first(x)} holds a grudge against {_first(y)} about {what}")
            elif w >= TONE_ONLY_GRUDGE:
                out.append(f"{_first(x)} is still a bit sore with {_first(y)} -- it may colour the mood, but it isn't "
                           f"what this conversation is about")
        heat, issue = _open_issue(a, b.get("id"), world) if conflict else (0, None)
        if issue:
            out.append(f"Unresolved between them: {issue}")
        common = _common(a, b)
        if common:
            out.append("In common: " + ", ".join(common))
        clash = _opinion_clash(a, b)
        if clash:
            out.append(f"They see {clash} differently")
    except Exception:                                     # noqa: BLE001
        pass
    recent = []
    try:
        from systems.catch_up import recent_topics
        recent = list(recent_topics(a, b.get("id")))
    except Exception:                                     # noqa: BLE001
        pass
    for s in _talked_lately(a, b, world):
        if s.lower() not in (x.lower() for x in recent):
            recent.append(s)
    if recent:
        out.append("Already talked about lately -- don't go over it again unless something new has happened: "
                   + "; ".join(recent[:6]))
    if not conflict:
        return out
    agreed = []
    for ag in a.get("agreements") or []:
        if b.get("id") in (ag.get("with") or []) and ag.get("status") != "lapsed":
            who = _first(a) if ag.get("mine") else _first(b)
            agreed.append(f"{who}: {ag.get('obligation')} ({ag.get('status')})")
    if agreed:
        out.append("What they've agreed: " + "; ".join(agreed[:4]))
    return out


def _ages(a, b, world):
    """What their ages mean, when one of them is a child or a teenager (systems/age_rules.py)."""
    from systems.age_rules import expectations_between
    out = expectations_between(a, b)
    try:
        from systems.family_address import parents
        for kid, par in ((a, b), (b, a)):
            if any(pid == par.get("id") for pid, _, _ in parents(kid, world)):
                out.append(f"{_first(par)} is {_first(kid)}'s parent, and speaks of themselves as \"I\" and \"me\"")
    except Exception:                                     # noqa: BLE001
        pass
    return out


def _act(c, other, world, replying_to=None):
    """What c is going for with other (systems/conversation_acts.py) -- answering `replying_to`: the best of the ways
    to answer that act."""
    try:
        from systems.conversation_acts import pick, score, RESPONSES, LABEL, HOW
        if replying_to in RESPONSES:
            scored = score(c, other, world, replying_to)
            options = {a: v for a, v in scored.items() if a in RESPONSES[replying_to]}
            if options:
                act = max(options, key=lambda a: options[a][0])
                _sc, topic, why = options[act]
                about = f" about {topic}" if topic and topic != "what they just said" else ""
                return act, f"{LABEL[act]}{about} -- {why}. {HOW[act]}"
            return None, None
        p = pick(c, other, world)
        if p:
            about = f" about {p['topic']}" if p.get("topic") else ""
            return p["act"], f"{p['label']}{about} -- {p['why']}. {p['how']}"
    except Exception:                                     # noqa: BLE001
        pass
    return None, None


def _misunderstanding(world, a, b, medium, intention):
    try:
        from systems.misunderstanding import plan
        return plan(world, a, b, medium, intention)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_script] misunderstanding: {exc!r}")
        return None


def _authority(speaker, listener, world):
    try:
        from systems.voice import authority_effect
        return authority_effect(speaker, listener, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_script] authority: {exc!r}")
        return None


def _make_believe(a, b):
    """A grown-up and a young child: the child's stories are stories (systems/family_address.py)."""
    try:
        from systems.family_address import make_believe_line
        return [x for x in (make_believe_line(a, b), make_believe_line(b, a)) if x]
    except Exception:                                     # noqa: BLE001
        return []


_COMMON = {"about", "with", "that", "this", "what", "they", "them", "their", "your", "you", "from", "have", "been", "were",
           "something", "really", "just", "talk", "want", "wanted", "still", "need", "going", "doing", "both", "plate",
           "checking", "news", "today", "work", "make", "time", "like", "good", "agreed", "said", "told", "think", "thinking", "know"}


def _topic_fits(topic, opener, names=()):
    """Is this label about what was actually said? The label comes from what the opener's speaker had on their mind (or
    a debate they were itching for), not from the line. Live 2026-12-26: "I'm impressed by your gardening" was handed to
    the writer as being about "Baked Fish and Vegetables (plate)", and the talk turned to cooking."""
    skip = _COMMON | {w for n in names for w in str(n or "").lower().split()}      # their own names say nothing
    words = lambda s: {w[:5] for w in re.findall(r"[a-z]{4,}", str(s or "").lower()) if w not in skip}
    return bool(words(topic) & words(opener))


_SURE_OF = {"school": "at school", "work": "at work"}


def _now(world, a, b):
    """The time, and who of the household is out: they don't put children to bed who are at school (live 2026-12-31, at half past two in the
    afternoon: "I'm going to go get the kids ready for bed, it's getting late")."""
    cal = world.get("calendar") or {}
    if cal.get("hour") is None:
        return None
    h = int(cal["hour"])
    part = "night" if h < 5 or h >= 23 else "early morning" if h < 8 else "morning" if h < 12 else "afternoon" if h < 18 else "evening"
    out = f"It is {cal.get('weekday') or 'today'}, {h:02d}:{int(cal.get('minute') or 0):02d}, {part}."
    if a.get("household_id") and a.get("household_id") == b.get("household_id"):
        chars = world.get("characters") or {}
        members = ((world.get("households") or {}).get(a["household_id"]) or {}).get("members") or []
        away = [f"{_first(chars[m])} ({_SURE_OF.get(chars[m].get('off_grid_reason'), 'out')})" for m in members
                if m in chars and m not in (a["id"], b["id"]) and chars[m].get("off_grid")]
        if away:
            out += f" Not home now: {', '.join(away)}."
    return out


def build_request(world, a, b, medium, opener=None, ack=None, engagement=None, place=None, opener_act=None,
                  opener_topic=None, talk=None):
    """Plain data (JSON-safe) for write(): it runs on a worker and must not touch the world.

    With an opener (what a actually said to start it, from their own AI): THAT sets what the conversation is about and
    what a is going for. Live (2026-12-10): Patrick opened with a complaint about Anthony and the garden; the writer was
    separately told he was going for a flirt, that it was "about" his homework routine with Alexander (his top
    intention), and the third line was about a French book -- the opener was answered with "What's going on?" and then
    dropped."""
    if opener:
        act = opener_act if opener_act in ACTS else guess_act(opener)
        a_aim = None
    else:
        act, a_aim = _act(a, b, world)
    _b_act, b_aim = _act(b, a, world, replying_to=act)
    brief = engagement == "engage_briefly"
    lo, hi = {"in_person": (5, 12), "call": (6, 14), "text": (4, 12), "email": (2, 4)}.get(medium, (5, 12))
    if brief:
        hi = max(lo, hi // 2)
    plans = _plans(world, a, b, medium)
    a_lines = person(a, world, b)
    if opener:
        # the opener is what's on their mind; their other agenda waits until it's dealt with
        a_lines = [x for x in a_lines if not x.startswith("On their mind:")]
        label = opener_topic if _topic_fits(opener_topic, opener, (a.get("name"), b.get("name"))) else None
        plans["topic"] = dict(plans.get("topic") or {}, subject=label or f"what {_first(a)} opened with",
                              opener=True)
        if plans.get("a_plan"):
            plans["a_plan"] = dict(plans["a_plan"], later=True)
    listed = _listed(world, a, b, talk, plans)
    return {
        "a_id": a["id"], "a_name": a.get("name") or a["id"], "b_id": b["id"], "b_name": b.get("name") or b["id"],
        "now": _now(world, a, b), "medium": medium, "place": place, "opener": opener, "ack": ack, "brief": brief,
        "a": a_lines, "b": person(b, world, a),
        "between": [_feelings(a, b, world), _feelings(b, a, world)] + _ages(a, b, world) + _history(a, b, world, plans),
        "a_aim": a_aim, "b_aim": b_aim, "act": act, "lines": [lo, hi],
        "make_believe": _make_believe(a, b),
        "lessons": _lessons(a, world),
        "authority": [x for x in (_authority(a, b, world), _authority(b, a, world)) if x],
        "misunderstanding": _misunderstanding(world, a, b, medium, (plans.get("a_plan") or {}).get("intention")),
        "roles": _roles(world, a, b),
        "parent": "a" if is_parent_of(world, a, b) else "b" if is_parent_of(world, b, a) else None,
        "listed": listed,
        **plans,
    }


def _listed(world, a, b, talk, plans):
    """The conversation is about something on one's list of what they like to talk about (systems/topic_lists.py): that is its topic,
    and what else they might want with each other stays out of it."""
    try:
        from systems.topic_lists import brief, name
        lines = brief(a, b, world, talk)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_script] topic list: {exc!r}")
        return []
    if lines:
        for k in ("a_plan", "b_plan"):
            if plans.get(k):
                plans[k] = {x: v for x, v in plans[k].items() if x not in ("wants", "reason", "subject", "later")}
        if not (plans.get("topic") or {}).get("opener") or talk.get("instead_of"):
            plans["topic"] = {"id": None, "label": None, "subject": talk.get("subject") or name(world, talk["category"], talk.get("topic")).lower()}
    return lines


def _lessons(a, world):
    """What the director has taught everyone, and the one who starts it, about conversations (systems/mind_review.py)."""
    from systems.mind_review import lessons_for
    return [x["text"] for x in lessons_for(a, world)]


def _roles(world, a, b):
    """Who's in charge, when one is a child or teen and the other a grown-up in charge of them
    (systems/family_roles.py): kids act like kids, the parent is the boss."""
    try:
        from systems.family_roles import role_line
        return role_line(world, a, b)
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_script] roles: {exc!r}")
        return None


def _plans(world, a, b, medium="in_person"):
    """Why each of them is in this conversation, the moves they lean toward, what they keep back and what they might
    be reminded of, what it's about, where their threads got to and how deep it goes
    (systems/conversation_motivation.py, conversation_moves.py, conversation_topics.py, conversation_threads.py,
    conversation_disclosure.py, conversation_associations.py) -- plain data."""
    try:
        from systems.conversation_motivation import for_partner
        from systems.conversation_moves import move_plan, target_depth
        from systems import conversation_registry as REG
        out = {}
        entry = ((a.get("_conv_acts") or {}).get(b.get("id")) or {})
        topic_id, subject = entry.get("topic_id"), entry.get("subject")
        for key, me, other in (("a", a, b), ("b", b, a)):
            want = for_partner(me, other, world)
            spec = REG.intentions().get(want.get("intention")) or {}
            plan = move_plan(me, other, world, want.get("intention"))
            out[f"{key}_plan"] = {"intention": want.get("intention"), "wants": spec.get("wants"),
                                  "reason": want.get("reason"), "subject": want.get("subject"),
                                  "default": bool(want.get("default")), "moves": plan["moves"],
                                  "avoid": plan.get("avoid") or []}
        if not topic_id:
            from systems.conversation_topics import pick
            hit = pick(a, b, world, intention=out["a_plan"]["intention"], prefer=None)
            if hit:
                topic_id, subject = hit.get("topic"), hit.get("subject")
        out["topic"] = {"id": topic_id, "label": (REG.topics().get(topic_id) or {}).get("label"), "subject": subject}
        out["depth"] = target_depth(a, b, world, out["a_plan"]["intention"], topic_id, medium=medium)
        out["moves_list"] = list(REG.moves().keys())
        _keep_back_and_reminders(world, a, b, out, topic_id, subject)
        try:
            from systems.conversation_threads import brief as _threads_brief
            out["threads"] = _threads_brief(world, a, b)
        except Exception as exc:                          # noqa: BLE001
            print(f"[talk_script] threads: {exc!r}")
        return out
    except Exception as exc:                              # noqa: BLE001
        print(f"[talk_script] plans: {exc!r}")
        return {}


def _keep_back_and_reminders(world, a, b, out, topic_id, subject):
    from systems.conversation_disclosure import plan as keep_back
    from systems.conversation_associations import reminded_of
    for key, me, other in (("a", a, b), ("b", b, a)):
        plan = out[f"{key}_plan"]
        try:
            kb = keep_back(me, other, world, out.get("depth") or 1)
            plan["wont_mention"] = kb["wont_mention"]
            plan["cover"] = kb["cover"]
            plan["might_confide"] = kb["might_confide"]
            if kb["might_confide"] and "disclose" not in plan["moves"]:
                plan["moves"] = (plan["moves"][:3] + ["disclose"])
        except Exception as exc:                          # noqa: BLE001
            print(f"[talk_script] disclosure: {exc!r}")
        try:
            r = reminded_of(me, other, world, topic_id, subject)
            if r:
                plan["reminded_of"] = r
                if r["move"] not in plan["moves"]:
                    plan["moves"] = plan["moves"][:3] + [r["move"]]
        except Exception as exc:                          # noqa: BLE001
            print(f"[talk_script] associations: {exc!r}")


def _prompt(req):
    a, b = req["a_name"], req["b_name"]
    af, bf = a.split(" ")[0], b.split(" ")[0]
    said = []
    if req.get("opener"):
        said.append(f"{a}: {req['opener']}")
    if req.get("ack"):
        said.append(f"{b}: {req['ack']}")
    lo, hi = req["lines"]
    where = f" ({req['place']})" if req.get("place") and req["medium"] == "in_person" else ""
    parts = [
        f"A conversation between {a} and {b}, {_MEDIUM.get(req['medium'], 'face to face')}{where}. {af} started it.",
        *([req["now"]] if req.get("now") else []),
        "",
        f"{a}:", *["  " + x for x in req["a"]],
        "",
        f"{b}:", *["  " + x for x in req["b"]],
        "",
        "Between them:", *["  " + x for x in req["between"]],
        *([f"Who's in charge: {req['roles']}"] if req.get("roles") else []),
        "",
    ]
    if req.get("a_aim"):
        parts.append(f"What {af} is going for: {req['a_aim']}")
    if req.get("b_aim"):
        parts.append(f"How {bf} is inclined to respond: {req['b_aim']}")
    for key, name in (("a", af), ("b", bf)):
        plan = req.get(f"{key}_plan") or {}
        if plan.get("wants") and not plan.get("default"):
            why = f" ({plan['reason']})" if plan.get("reason") else ""
            about = f" -- about {plan['subject']}" if plan.get("subject") else ""
            agenda = "" if key == "a" else " (their own agenda: they may steer toward it)"
            if plan.get("later"):
                agenda = " later, only once what they opened with has been dealt with, if at all"
            parts.append(f"What else {name} wants from this{agenda}: {plan['wants']}{why}{about}." if plan.get("later")
                         else f"What {name} wants from this{agenda}: {plan['wants']}{why}{about}.")
        if plan.get("moves"):
            line = f"{name} leans toward: {', '.join(plan['moves'])}"
            if plan.get("avoid"):
                line += f"; less likely to {', '.join(plan['avoid'])}"
            parts.append(line + ".")
        wm = plan.get("wont_mention")
        if wm:
            wm = [wm] if isinstance(wm, str) else wm
            parts.append(f"What {name} keeps to themselves (never says it, steers away if it comes close): "
                         + "; ".join(wm) + ".")
        if plan.get("cover"):
            parts.append(f"If it comes up, {name} sticks to their story: " + "; ".join(plan["cover"]) + ".")
        if plan.get("might_confide"):
            parts.append(f"If it gets personal enough, {name} might open up about {plan['might_confide']} -- "
                         f"hesitantly, and only if it feels safe.")
        r = plan.get("reminded_of")
        if r:
            if r.get("move") == "redirect" and r.get("person"):
                parts.append(f"Something in it may remind {name} of {r['person']} ({r['text']}) -- they might bring "
                             f"them up (\"that reminds me...\") if there's an opening.")
            else:
                parts.append(f"Something in it may remind {name} of {r['text']} -- they might relate it, if it fits.")
    topic = req.get("topic") or {}
    if topic.get("opener") and req.get("opener"):
        parts.append(f"What it's about: what {af} opened with -- \"{req['opener']}\""
                     + (f" ({topic['subject']})" if topic.get("subject") and not str(topic["subject"]).startswith("what ") else "")
                     + f". {af} raised it, so {af} follows it up: the next lines are about THAT -- "
                     f"what {af} means by it, how {bf} takes it. Other subjects come up only once it's been dealt with "
                      f"or dropped, and never as a sudden change of subject.")
        if "?" in str(req.get("opener")):
            parts.append("The next line must answer the question in that opener directly and explicitly before "
                         "adding any related detail. Do not answer a different question or merely mention a related "
                         "activity; say yes/no/what happened and then elaborate.")
    elif topic.get("subject") or topic.get("label"):
        parts.append(f"What it's about: {topic.get('subject') or topic.get('label')}"
                     + (f" ({topic['label']})" if topic.get("label") and topic.get("subject") else "") + ".")
    parts += req.get("listed") or []
    if req.get("threads"):
        parts.append("Where things they've talked about before stand: " + "; ".join(req["threads"]) + ".")
    if req.get("depth"):
        from systems.conversation_moves import DEPTH_WORDS
        parts.append(f"How deep it goes: {DEPTH_WORDS.get(req['depth'], '')} -- it can shift, lighter or deeper, "
                     f"as it goes.")
    if req.get("was_looking"):
        parts.append(f"{bf} was just looking for {af}, and is glad to have found them.")
    if req.get("brief"):
        parts.append(f"{bf} only has a minute -- it stays short.")
    for line in req.get("make_believe") or []:
        parts.append(line)
    for line in req.get("authority") or []:
        parts.append(line)
    if req.get("misunderstanding"):
        parts.append(req["misunderstanding"]["brief"])
    if req.get("lessons"):
        parts += ["", "Keep to these (they come from conversations that went wrong before):", *["- " + x for x in req["lessons"]]]
    parts += ["", _STYLE.get(req["medium"], _STYLE["in_person"]), ""]
    if said:
        parts += ["Already said:", *said, ""]
        parts.append(f"Write ALL the rest of it -- at least {lo} more lines, up to {hi}, both of them speaking -- until it ends naturally (a goodbye, a decision, "
                     f"someone leaving, or it trailing off). Carry on from exactly where it is: the next line answers the "
                     f"last thing said, and it's between these two only -- don't repeat what's already said.")
        if req.get("opener") and not req.get("ack"):
            parts.append(f"The first of these lines is {bf}'s: their answer to what {af} said, in their own words. Then {af} answers that, and so on: "
                         f"never stop after one line.")
    else:
        parts.append(f"Write the whole conversation from {af}'s first line: about {lo} to {hi} lines, until it ends "
                     f"naturally.")
    parts += [
        f"Keep their voices clearly apart: {af} and {bf} must never sound alike -- each line in its speaker's own "
        "vocabulary, length, style, swearing and overused words as described above. Avoid stock lines nobody really "
        "says unless one of them truly talks like that: name the actual thing instead."
        "",
        "Make it coherent and specific to these two people: each speaks in their own voice, from how they feel right now "
        "and what they are to each other; they talk about the actual thing, answer what was said, and the conversation "
        "goes somewhere -- no one restates or confirms the same point twice. If they agree on something concrete "
        "(who does what, when), say it plainly once.",
        "Every line must make sense as a reply to the line just before it: nobody answers something that wasn't said, "
        "and nobody knows what they haven't been told.",
        "What isn't written above didn't happen: no made-up appointments, promises or \"you said you'd...\".",
        *([f"{af} and {bf} are right in front of each other, and both know it: it is never about where somebody is, or about them being "
           "there."] if req["medium"] == "in_person" else []),
        "It doesn't go in circles: nobody repeats a line of their own, or hands the other's words back as an answer.",
        f"Within {hi} lines it has to come to an end: the last line closes it (a decision, a goodbye, someone getting "
        "back to what they were doing). Never stop on a question or in the middle of a subject.",
        "",
        "Reply with one line per turn in exactly this form, and nothing else. In the brackets: what the line does (one "
        f"of: {', '.join(ACTS)}), a |, and the move it makes (one of: {', '.join(req.get('moves_list') or MOVES)}) -- "
        "pick each line's move from what that person leans toward when it fits, whatever reads most natural:",
        f"{a} [act|move]: what they say",
        f"{b} [act|move]: what they say",
    ]
    return "\n".join(parts)


async def _generate(req):
    take = f" (take {req['attempt'] + 1})" if req.get("attempt") else ""     # a retry isn't the same prompt (no cached answer)
    messages = [
        {"role": "system", "content": "You write realistic, coherent conversations between two characters in a life "
                                      "simulation, true to who they are and how they feel. Reply only with the lines, "
                                      "one per turn, as 'Name [act|move]: line'." + take},
        {"role": "user", "content": _prompt(req)},
    ]
    result = await call_llm_safe(messages, char_id=None, max_tokens=70 * req["lines"][1] + 200)
    if isinstance(result, dict) and result.get("error"):
        return None
    text = result.get("text", "") if isinstance(result, dict) else result
    return text if isinstance(text, str) and text.strip() else None


ACTS = ["smalltalk", "question", "answer", "request", "suggest", "agree", "refuse", "compliment", "thank", "apology",
        "comfort", "supportive", "flirt", "joke", "argue", "accuse", "challenge", "insult", "dismissive", "goodbye"]
MOVES = ["acknowledge", "follow_up", "empathize", "relate", "challenge", "elaborate", "redirect", "joke", "advise",
         "disclose", "withdraw", "escalate"]
_LINE = re.compile(r"^[\s>*_#\-\d.)]*([^:\[\n]{1,40}?)[\s*_]*(?:\[\s*([a-z_ |/,]{2,40})\s*\])?[\s*_]*:\s*(.+)$", re.I)
_GUESS = [(re.compile(r"\b(sorry|apologi[sz]e|my bad)\b", re.I), "apology"),
          (re.compile(r"\b(thanks|thank you|appreciate it)\b", re.I), "thank"),
          (re.compile(r"\b(bye|see you|talk later|good ?night|gotta go)\b", re.I), "goodbye"),
          (re.compile(r"\?\s*$"), "question")]


def guess_act(line):
    """A line's act when the model didn't say."""
    for pat, act in _GUESS:
        if pat.search(line or ""):
            return act
    return "smalltalk"
# The labels belong in the brackets after the name; the model also puts them after the line -- "... my notes. Smalltalk | acknowledge",
# "... the living room [complain, challenge]." -- and they were spoken (live 2026-12-31).
_TAIL = re.compile(r"[\s\"*_]*(?:\[\s*([a-z_ ]{3,20}(?:\s*[|/,]\s*[a-z_ ]{3,20})*)\s*\]|\(\s*([a-z_ ]{3,20}\s*\|\s*[a-z_ ]{3,20})\s*\)"
                   r"|(?<![a-z'])([a-z_]{3,20}\s*\|\s*[a-z_]{3,20}))[\s.\"*_]*$", re.I)


def _split_tail(line):
    """(the line without labels at its end, those labels)"""
    m = _TAIL.search(line)
    if not m:
        return line, ""
    tags = m.group(1) or m.group(2) or m.group(3)
    known = {x.strip().lower().replace(" ", "_") for x in re.split(r"[|/,]", tags)}
    if m.group(1) and not known & {*ACTS, *MOVES, "act", "move"}:
        return line, ""                                   # something else in brackets
    return line[:m.start()].rstrip(), tags


_TO_A_PARENT = re.compile(r"^(?:(?:hey|hi|hello|look|listen|sorry|no|yeah|yes|okay|ok|well|but|and|so|oh)[\s,]+)*(?:dad|daddy|mom|mum|mommy)\s*[,!?.]"
                          r"|,\s*(?:dad|daddy|mom|mum|mommy)\s*[.!?]*$|,\s*(?:dad|daddy|mom|mum|mommy)\s*,", re.I)


def mixed_up(req, lines):
    """The number of the first line where the parent calls their own child "Dad" or "Mom": the model has taken them for each other."""
    who = req.get("parent")
    return next((n for n, x in enumerate(lines) if who and x["speaker"] == who and _TO_A_PARENT.search(x["line"])), None)


def _words(line):
    return set(re.findall(r"[a-z']{2,}", str(line or "").lower().replace("\u2019", "'")))


def goes_round(req, lines):
    """The number of the first line that says what has been said already (live 2027-01-01: "You're supposed to be here by now!" -- "You said
    I was supposed to be here by now."). Short lines may come again."""
    before = [_words(x) for x in (req.get("opener"), req.get("ack")) if x]
    for n, x in enumerate(lines):
        mine = _words(x["line"])
        if len(mine) >= 5 and any(len(b) >= 5 and len(mine & b) >= 0.75 * len(mine) for b in before):
            return n
        before.append(mine)
    return None


_STAGE = re.compile(r"^\s*[\(\[\*][^)\]*]*[\)\]\*]\s*")


def parse(req, text):
    """'Name [act]: line' -> [{"speaker": "a" | "b", "line": str, "act": str}]. First names and full names both count; a line naming
    neither is skipped; stage directions in brackets are dropped; a reply cut off mid-way keeps what came before."""
    if not isinstance(text, str):
        return []
    names = {}
    for key, full in (("a", req["a_name"]), ("b", req["b_name"])):
        names[full.lower()] = key
        names[full.split(" ")[0].lower()] = key
    out = []
    misconception = topic_pick = None
    for raw in text.strip().split("\n"):
        mc = re.match(r"\s*\**\s*MISCONCEPTION\s*\**\s*:\s*(.*)$", raw, re.I)
        if mc:
            misconception = mc.group(1).strip()
            continue
        tp = re.match(r"\s*\**\s*TOPIC\s*\**\s*:\s*(.*)$", raw, re.I)
        if tp and not out:
            topic_pick = tp.group(1).strip(" *")
            continue
        m = _LINE.match(raw.strip())
        if not m:
            continue
        who = names.get(m.group(1).strip().strip("*_\"'").lower())
        from systems.text_clean import without_labels
        said_as = m.group(3).strip()
        plain = without_labels(said_as, req["a_name"] if who == "a" else req["b_name"])
        body, tail = _split_tail(plain)
        if plain != said_as:                              # labels in front of the line count like those in the brackets
            tail += "|" + said_as[:len(said_as) - len(plain)].rstrip(" :")
        line = _STAGE.sub("", body.strip().strip("*_")).strip().strip('"').strip()
        tags = [x.strip().lower().replace(" ", "_") for x in re.split(r"[|/,]", f"{m.group(2) or ''}|{tail}") if x.strip()]
        act = next((x for x in tags if x in ACTS), None)
        move = next((x for x in tags if x in MOVES), None)
        if who and line and len(line) > 1:
            item = {"speaker": who, "line": line[:400], "act": act or guess_act(line)}
            if move:
                item["move"] = move
            out.append(item)
    # the lines already said, if the model wrote them again
    said = [x for x in (req.get("opener"), req.get("ack")) if x]
    while out and said and any(_same(out[0]["line"], s) for s in said):
        out.pop(0)
    # The one who opened going on for a line first stays in: what comes next answers THAT (live 2026-12-31: Nora's "...play some games
    # before dinner" was cut, and Marcus answered her walk with "What games were you thinking of playing?")
    out = out[:MAX_LINES]
    if out and topic_pick:
        out[0]["topic_pick"] = topic_pick
    if out and misconception is not None and req.get("misunderstanding"):
        out[-1]["misconception"] = misconception          # systems/talk_scripts.py::_collect hands it on
    return out


def _same(a, b):
    norm = lambda s: re.sub(r"[^a-z ]", "", str(s or "").lower()).strip()
    return norm(a) == norm(b)


def _drop_hanging(lines):
    """A script that stops on a question leaves it unanswered for good (live 2026-12-26: a third of finished talks):
    the question goes, as long as a conversation is left."""
    while len(lines) > 2 and str(lines[-1].get("line") or "").rstrip(" \"'*").endswith("?"):
        last = lines.pop()
        if last.get("misconception") is not None:
            lines[-1].setdefault("misconception", last["misconception"])
    return lines


def write(req):
    """Blocking; runs on a bg_llm worker. [{"speaker": "a"|"b", "line", "act"}] -- None when the model gave nothing usable.
    A one-line answer (live: the model often stopped after one) is only taken on the last try."""
    from llm.llm_gate import gate_failed
    from llm.llm_gate import PRIORITY_TALK
    spoken = req.get("medium") in ("in_person", "call")
    text = run_llm_call(_generate(req), priority=PRIORITY_TALK if spoken else PRIORITY_BACKGROUND)
    if not text or gate_failed(text):
        return None
    lines = parse(req, text)
    wrong = min((n for n in (mixed_up(req, lines), goes_round(req, lines)) if n is not None), default=None)
    if wrong is not None:
        if req.get("attempt", 0) < 2:
            return None                                   # written again
        lines = lines[:wrong]
    lines = _drop_hanging(lines)
    if len(lines) < 2 and req.get("attempt", 0) < 2:
        return None
    return lines if len(lines) >= MIN_LINES else None
