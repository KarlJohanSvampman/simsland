"""
systems/topic_lists.py -- what each of them likes to talk about, and with whom.

The user (2026-12-28): "a list of preferred categories of topics for conversation that is personal ... max 10 ... the element at the
top is the one the character will choose if initiating unless there is a need to discuss something relating to needs, make it a Map
actually with names of characters" -- "whenever a topic has been discussed send it to the bottom ... set the timestamp per category,
increment a count anytime you finish a conversation on this category, and another count if they avoid/reject" -- "if another char
initiates conversation that touches on any of these subjects, lift it to the top again, if conversation on this topic is overheard
also" -- "a daily check that will replace whatever is at the bottom with a randomly selected new one from a pool" -- "an hourly check
that ... insert the oldest as second element, the next-oldest as third".

    c["topic_lists"][other id] = {"name", "topics": [{"id", "last", "since", "talks", "rejects"}]}      first = keenest on it
    c["excluded_topics"]       = {"romance/sex": why, "beliefs": why}       never on a list: taboo, or simply of no interest
    traits add to both         : trait_templates[...].liked_topics / excluded_topics

definitions.json: conversation_categories (each with its topics) and conversation_rules (the numbers).

A conversation about something on their list:
  * just discussed with A: at the bottom of the list for A, and -- somebody else having brought it up -- at the top of the lists for
    everyone else, so it travels. Overheard: at the top of all of them.
  * turned down: at the bottom of the list of the one who tried.

How one starts (systems/conversation_acts.py -> systems/action_router.py -> systems/talk_scripts.py):
    plan(c, other)             the first on c's list there is something to say on now, with its topics and the facts of c's life
    needed(p)                  something that needs dealing with goes before the list, and isn't turned down for lack of interest
    settle(...)                what the opener turned out to be about: what the AI said it picked, else the AI reads it
    stance(listener, ...)      how far down the listener's list it is: how much they want to talk about it; not on it -> they politely
                               don't, and may suggest something from their own list
"""

import random
import re

OWNER = "topic_lists"
LISTS_KEPT = 40
DEFAULTS = {"list_size": 10, "eager_until": 4, "suggest_chance": 50, "common_interest_standing": 1, "need_strength": 0.5, "news_strength": 0.8, "news_lift_chance": 50,
            "never_interesting": 2, "liked_weight": 4, "belief_shared": 5, "belief_lost": -8, "belief_won_over": 10}
TURNED_DOWN_REST_S = 900                                  # turned down on a topic: they leave that person alone a while


def _section(world, name):
    from systems.meters import section
    return section(world, name)


def rules(world=None):
    return {**DEFAULTS, **{k: v for k, v in _section(world, "conversation_rules").items() if isinstance(v, (int, float))}}


def categories(world=None):
    return _section(world, "conversation_categories")


def name(world, cat, sub=None):
    t = categories(world).get(cat) or {}
    s = (t.get("topics") or {}).get(sub) or {}
    return str(t.get("name") or cat) + (f": {s.get('name', sub)}" if sub else "")


def able(c):
    return bool(c) and c.get("alive") is not False and not c.get("is_workplace_npc") and (c.get("age") or 0) >= 5


def known(world, tid):
    cat, _, sub = str(tid or "").partition("/")
    t = categories(world).get(cat)
    return bool(t) and (not sub or sub in (t.get("topics") or {}))


# ── what is never on a list ───────────────────────────────────────────────────────────────────────────────────────────

def _traits(c):
    return list(dict.fromkeys([*(c.get("traits") or []), *(c.get("personality_traits") or [])]))


def _from_traits(c, world, key):
    T, out = _section(world, "trait_templates"), {}
    for t in _traits(c):
        for tid in (T.get(t) or {}).get(key) or []:
            if known(world, tid):
                out.setdefault(tid, t)
    return out


def excluded(c, world):
    """{topic or category: why}: their own, and what their traits add."""
    own = c.get("excluded_topics")
    if own is None:                                       # a couple of things that never interested them
        rng, liked = random.Random(f"{c.get('id')}:never"), set(_from_traits(c, world, "liked_topics"))
        pool = [f"{k}/{s}" for k, t in categories(world).items() for s in t.get("topics") or {} if k not in liked and f"{k}/{s}" not in liked]
        n = min(len(pool), int(rules(world)["never_interesting"]))
        own = c["excluded_topics"] = {x: "never interested them" for x in rng.sample(pool, n)}
    return {**{k: f"{str(t).replace('_', ' ')}" for k, t in _from_traits(c, world, "excluded_topics").items()}, **own}


def exclude(c, world, tid, why="set by hand"):
    if known(world, tid):
        excluded(c, world)
        c["excluded_topics"][tid] = why
        tidy(c, world)


def include(c, world, tid):
    excluded(c, world)
    c["excluded_topics"].pop(tid, None)


# ── what these two could talk about ───────────────────────────────────────────────────────────────────────────────────

def _fits(c, other, world, t):
    a, b = c.get("age") or 0, other.get("age") or 0
    if min(a, b) < (t.get("min_age") or 0):
        return False
    how = t.get("together")
    if how == "household" and (not c.get("household_id") or c.get("household_id") != other.get("household_id")):
        return False
    if how in ("peers", "grown_ups_not_family") and (a >= 18) != (b >= 18):
        return False
    if how == "grown_ups_not_family":
        from systems.belief_bias import kin_of
        if min(a, b) < 18 or kin_of(c, other) not in (None, "spouse"):
            return False
    return True


def topics_for(c, other, world, cat):
    """The topics of a category these two could take up: old enough, close enough, not ruled out by c."""
    t, no = categories(world).get(cat) or {}, excluded(c, world)
    if not t or cat in no or not _fits(c, other, world, t):
        return []
    from systems.conversation_topics import closeness_level
    level = closeness_level(c, other)
    return [s for s, x in (t.get("topics") or {}).items() if f"{cat}/{s}" not in no and _fits(c, other, world, x)
            and max(t.get("closeness") or 0, x.get("closeness") or 0) <= level]


def _possible(c, other, world):
    """May it be on the list at all? (closeness comes and goes: it only counts when the topic is taken up)"""
    no = excluded(c, world)
    return [k for k, t in categories(world).items() if k not in no and _fits(c, other, world, t)
            and any(f"{k}/{s}" not in no and _fits(c, other, world, x) for s, x in (t.get("topics") or {}).items())]


def _new(cat, tick):
    return {"id": cat, "last": None, "since": tick, "talks": 0, "rejects": 0}


def _weight(c, world):
    liked, w = {x.split("/")[0] for x in _from_traits(c, world, "liked_topics")}, rules(world)["liked_weight"]
    from systems.politics_personal import of as politics
    if politics(c, world).get("areas"):                   # follows some of it closely
        liked.add("politics")
    return lambda k: w if k in liked else 1


def of(c, other, world, rng=random):
    """c's list for other, made the first time it is asked for."""
    if not able(c) or not other or other is c:
        return []
    lists = c.setdefault("topic_lists", {})
    L = lists.get(other["id"])
    if L is None:
        tick, weight = world.get("tick", 0), _weight(c, world)
        order = sorted(_possible(c, other, world), key=lambda k: -(rng.random() ** (1 / weight(k))))
        L = lists[other["id"]] = {"name": other.get("name"), "topics": [_new(k, tick) for k in order[:int(rules(world)["list_size"])]]}
        c.setdefault("_topic_traits", _traits(c))
        if len(lists) > LISTS_KEPT:                       # those they haven't talked to the longest go
            at = lambda i: max([x.get("last") or 0 for x in lists[i]["topics"]] or [0])
            for i in sorted((i for i in lists if i != other["id"]), key=at)[:len(lists) - LISTS_KEPT]:
                del lists[i]
    return L["topics"]


def position(c, other, world, cat, sub=None):
    """1 = what they'd most like to talk about with other; None = not on their list, or ruled out."""
    if sub and f"{cat}/{sub}" in excluded(c, world):
        return None
    return next((n for n, x in enumerate(of(c, other, world), 1) if x["id"] == cat), None)


# ── moving them ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _entry(topics, cat):
    return next((x for x in topics if x["id"] == cat), None)


def _to(topics, cat, top):
    x = _entry(topics, cat)
    if x:
        topics.remove(x)
        topics.insert(0 if top else len(topics), x)
    return x


def lift(c, cat, besides=None):
    """It's on their mind now: to the top of their lists, but for the one they've just talked about it with."""
    for oid, L in (c.get("topic_lists") or {}).items():
        if oid != besides:
            _to(L["topics"], cat, True)


def talked(c, other, world, cat, brought_up_by_other=False):
    x = _to(of(c, other, world), cat, False)
    if x:
        x["last"], x["talks"] = world.get("tick", 0), x["talks"] + 1
    if brought_up_by_other:
        lift(c, cat, besides=other["id"])


def turned_down(c, listener, world, cat):
    """c wanted to talk about it, listener didn't."""
    if cat == "politics":
        (c.get("_take_up") or {}).pop(listener["id"], None)
    x = _to(of(c, listener, world), cat, False)
    if x:
        x["rejects"], x["tried"] = x["rejects"] + 1, world.get("tick", 0)
    y = _entry(of(listener, c, world), cat)
    if y:                                                 # they'd have liked to, another time
        y["rejects"] += 1
    c.setdefault("_topic_no", {})[listener["id"]] = world.get("tick", 0)


def left_alone(c, other_id, world):
    t = (c.get("_topic_no") or {}).get(other_id)
    return t is not None and world.get("tick", 0) - t < TURNED_DOWN_REST_S


def overheard(c, world, conv):
    cat = ((conv or {}).get("talk") or {}).get("category")
    if cat and able(c) and c["id"] not in (conv.get("participants") or []):
        lift(c, cat)


def tidy(c, world):
    """What they have ruled out, or can't talk about with that person (any more), goes."""
    chars = world.get("characters") or {}
    for oid, L in list((c.get("topic_lists") or {}).items()):
        if oid not in chars or chars[oid].get("alive") is False:
            del c["topic_lists"][oid]
            continue
        can = set(_possible(c, chars[oid], world))
        L["topics"][:] = [x for x in L["topics"] if x["id"] in can]


def news(c, world, rng=random):
    """They've read the news: it is what they want to talk about now, or it isn't."""
    if rng.random() * 100 < rules(world)["news_lift_chance"]:
        lift(c, "media")


def hour(c, world):
    """The one at the top stays; the rest by how long ago it was: the longest second, and so on down."""
    if not able(c):
        return
    for o in list((world.get("characters") or {}).values()):   # one for everybody they live with, before they've said a word
        if o is not c and c.get("household_id") and o.get("household_id") == c["household_id"] and able(o):
            of(c, o, world)
    excluded(c, world)
    from systems.politics_personal import of as politics
    politics(c, world)
    for L in (c.get("topic_lists") or {}).values():
        L["topics"][1:] = sorted(L["topics"][1:], key=lambda x: max(x.get("last") or 0, x.get("tried") or 0, x.get("since") or 0))


def day(c, world, rng=random):
    """The one at the bottom makes way for a new one from the pool; what a trait they've picked up makes them like comes in too."""
    if not able(c):
        return
    tidy(c, world)
    size, tick, weight = int(rules(world)["list_size"]), world.get("tick", 0), _weight(c, world)
    T, had = _section(world, "trait_templates"), set(c.get("_topic_traits") or [])
    fresh = [x.split("/")[0] for t in _traits(c) if t not in had for x in (T.get(t) or {}).get("liked_topics") or []]
    c["_topic_traits"] = _traits(c)
    chars = world.get("characters") or {}
    for oid, L in (c.get("topic_lists") or {}).items():
        topics, can = L["topics"], _possible(c, chars[oid], world)
        L["name"] = chars[oid].get("name")
        pool = [k for k in can if not _entry(topics, k)]
        if pool and len(topics) >= size:
            topics.pop()
        while pool and len(topics) < size:
            new = next((k for k in fresh if k in pool), None)
            k = new or rng.choices(pool, weights=[weight(k) for k in pool])[0]
            pool.remove(k)
            topics.insert(min(1, len(topics)) if new else len(topics), _new(k, tick))


# ── starting a conversation ───────────────────────────────────────────────────────────────────────────────────────────

NEED_INTENTIONS = {"ask_for_help": None, "seek_reassurance": "personal_issues", "resolve_tension": "personal_issues",
                   "make_amends": "personal_issues", "seek_counsel": "seek_input"}
NEED_ACTS = {"request", "discipline", "rage", "comfort", "flirt"}


def needed(p, world):
    """Something that needs dealing with, or big news, comes before the list. p: what conversation_acts.pick worked out."""
    strong = float(p.get("intention_strength") or 0)
    return p.get("act") in NEED_ACTS or (p.get("intention") in NEED_INTENTIONS and strong >= rules(world)["need_strength"]) \
        or (p.get("intention") == "share_excitement" and strong >= rules(world)["news_strength"])


def _options(c, other, world, cat):
    from systems.topic_facts import facts
    T, out = (categories(world).get(cat) or {}).get("topics") or {}, []
    for s in topics_for(c, other, world, cat):
        t = T[s]
        got = facts(t.get("facts"), c, other, world)
        if cat == "politics":
            from systems.politics_personal import news_on
            got = news_on(c, world, s)
        if got or not t.get("needs_facts"):
            out.append({"id": s, "name": t.get("name", s), "description": t.get("description", ""), "act": t.get("act"), "facts": got})
    if cat == "politics":                                 # what they follow first, then what they've read about
        from systems.politics_personal import of as politics
        follows = politics(c, world).get("areas") or []
        random.shuffle(out)
        out.sort(key=lambda o: (o["id"] not in follows, not o["facts"]))
    return out


def plan(c, other, world, only=None):
    """What c would bring up with other: the first on the list there is something to say on. A political point other made in passing
    (systems/politics_personal.py::made_a_point) goes before the list."""
    from systems.politics_personal import take_up
    t = None if only else take_up(c, (other or {}).get("id"), world)
    if t:
        opts = [o for o in _options(c, other, world, "politics") if o["id"] == t["area"]]
        if opts:
            said = f"{str(other.get('name')).split(' ')[0]} was making a point about it" + (f": {t['point']}" if t.get("point") else "")
            return {"category": "politics", "position": 0, "options": [dict(opts[0], facts=[said] + opts[0]["facts"])], "take_up": True}
    for n, x in enumerate(of(c, other, world), 1):
        if only and x["id"] != only:
            continue
        opts = _options(c, other, world, x["id"])
        if opts:
            return {"category": x["id"], "position": n, "options": opts}
    return None


def prompt_line(p, who, world):
    opts = "; ".join(f"{o['id']} ({o['description'].rstrip('.')}" + (f" -- {' / '.join(o['facts'])}" if o["facts"] else "") + ")"
                     for o in p["options"][:5])
    lead = ""
    if p.get("take_up"):
        lead = f"You want to take up the political point {who} made, and argue it. "
    return lead + (f"What you'd like to talk about with {who}: {name(world, p['category']).lower()}. Pick one of these and make up what exactly you "
            f"want to say about it: {opts}. Begin with that, and put \"{p['category']}/\" and the one you picked in speech.topic. "
            f"(Something that has to be dealt with right now goes first.)")


def _read(world, text):
    """'gossip/snoop', 'snoop', 'Gossip' -> (category, topic or None)."""
    t = re.sub(r"[^a-z/_]+", "_", str(text or "").lower()).strip("_")
    cat, _, sub = t.partition("/")
    cat, sub, C = cat.strip("_"), sub.strip("_"), categories(world)
    if cat in C:
        return cat, sub if sub in (C[cat].get("topics") or {}) else None
    hits = [(k, t) for k, x in C.items() if t in (x.get("topics") or {})]
    return hits[0] if len(hits) == 1 else (None, None)


def settle(c, listener, world, speech, utterance):
    """What c's opener is about: {"category", "topic", "subject"}; None when it isn't one of these (a practical matter, or no telling):
    then nobody's list has a say in it. A need: "need": True."""
    if not able(c) or not able(listener):
        return None
    p = (c.get("_conv_acts") or {}).get(listener["id"]) or {}
    act = speech.get("conv_act") or p.get("act")
    subject = str(speech.get("subject") or "").strip()[:90] or None
    if act == p.get("act") and p.get("need"):
        cat = NEED_INTENTIONS.get(p.get("intention"))
        return {"category": cat, "topic": None, "subject": subject, "need": True} if cat else None
    cat, sub = _read(world, speech.get("topic"))
    if not cat:
        from llm.topic_reader import read
        cat, sub = read(utterance, {k: (t.get("description"), list(t.get("topics") or {})) for k, t in categories(world).items()},
                        p.get("talk"), c["id"])
        if not cat:
            return None
    if sub is None:
        opts = topics_for(c, listener, world, cat)
        sub = opts[0] if len(opts) == 1 else None
    return _with_belief(c, listener, world, {"category": cat, "topic": sub, "subject": subject})


def _with_belief(c, other, world, talk):
    if talk["category"] == "beliefs":
        from systems.topic_facts import belief
        b, shared = belief(c, other, world)
        if b:
            talk.update(belief=b, shared=shared, topic="share" if shared else "convince", by=c["id"])
    return talk


def for_call(a, b, world):
    """A call or message with nothing said yet: what a has on their mind. The one who writes it picks the topic (llm/talk_script.py)."""
    if not able(a) or not able(b):
        return None
    p = (a.get("_conv_acts") or {}).get(b["id"]) or {}
    if p.get("need"):
        return None
    got = plan(a, b, world)
    if not got:
        return None
    talk = _with_belief(a, b, world, {"category": got["category"], "topic": None, "subject": None})
    st = stance(b, a, world, talk)
    if st["position"]:
        return dict(talk, common=True)
    alt = st.get("instead")
    if alt and position(a, b, world, alt):
        turned_down(a, b, world, talk["category"])
        return _with_belief(b, a, world, {"category": alt, "topic": None, "subject": None, "common": True, "instead_of": talk["category"], "raised_by": b["id"]})
    return dict(talk, declined=True)


def stance(listener, c, world, talk, rng=random):
    """{"position": 1.. or None, "engagement", "instead": a category of their own they suggest, or None}."""
    pos = position(listener, c, world, talk["category"], talk.get("topic"))
    if pos:
        return {"position": pos, "engagement": "engage_fully" if pos <= rules(world)["eager_until"] else "engage_briefly", "instead": None}
    mine = plan(listener, c, world) if rng.random() * 100 < rules(world)["suggest_chance"] else None
    if mine and mine["category"] == talk["category"]:
        mine = None
    return {"position": None, "engagement": "decline_uninterested", "instead": mine["category"] if mine else None}


def said_to_listener(world, talk, st, who):
    """What the listener's AI is told (systems/conversation_interest.py); it finds the words."""
    about = name(world, talk["category"], talk.get("topic")).lower()
    if st["position"]:
        return f"This is about {about}, " + ("one of your favorite things to talk about." if st["engagement"] == "engage_fully" else
                                             "which you don't mind talking about for a bit.")
    out = f"This is about {about}, which doesn't interest you. Politely tell {who} so"
    if st.get("instead"):
        out += f", and suggest talking about this instead: {name(world, st['instead']).lower()} ({(categories(world)[st['instead']].get('description') or '').rstrip('.')})"
    return out + "."


def polite_no(world, talk, st):
    about = name(world, talk["category"]).lower()
    return (f"Sorry, {about} isn't really my thing. Can we talk about {name(world, st['instead']).lower()} instead?" if st.get("instead") else
            f"Sorry, {about} isn't really my thing.")


def common_interest(a, b, world, cat):
    """They both like talking about it: they think a little more of each other, once a day for each category."""
    from core.clock import DAY
    from social.standing import change
    seen, now = a.setdefault("_common_ground", {}), world.get("tick", 0)
    key = f"{b['id']}:{cat}"
    if now - seen.get(key, -DAY) < DAY:
        return
    seen[key] = now
    for k in [k for k, t in seen.items() if now - t > 2 * DAY]:
        del seen[k]
    b.setdefault("_common_ground", {})[f"{a['id']}:{cat}"] = now
    for x, y in ((a, b), (b, a)):
        change(x, y["id"], world, delta=rules(world)["common_interest_standing"], cause=f"we both like talking about {name(world, cat).lower()}")


def brief(a, b, world, talk):
    """What the writer of the conversation is told about its topic."""
    if not talk or not talk.get("category"):
        return []
    from systems.topic_facts import facts
    af, bf, cat = str(a.get("name")).split(" ")[0], str(b.get("name")).split(" ")[0], talk["category"]
    if talk.get("need"):
        return []
    who, other = (b, a) if talk.get("raised_by") == b["id"] else (a, b)
    wf = bf if who is b else af
    out = []
    if talk.get("instead_of"):
        out.append(f"{bf} isn't interested in {name(world, talk['instead_of']).lower()} and says so politely, and suggests something else; {af} is happy "
                   f"to. From there on it is about {name(world, cat).lower()}, and what {af} came with is dropped.")
    t = (categories(world).get(cat) or {}).get("topics", {}).get(talk.get("topic"))
    if t:
        got = facts(t.get("facts"), who, other, world)
        out.append(f"The topic: {name(world, cat, talk['topic'])}. {t.get('description')}" + (f" What {wf} has to go on: {'; '.join(got)}." if got else ""))
    else:
        opts = _options(who, other, world, cat)
        if opts:
            out.append(f"The topic: {name(world, cat).lower()}. Pick one of these and make up what exactly {wf} wants to talk about: " + "; ".join(
                f"{o['id']} ({o['description'].rstrip('.')}" + (f" -- {' / '.join(o['facts'])}" if o["facts"] else "") + ")" for o in opts[:5])
                + ". Before the first line, write one line: TOPIC: the one you picked | the subject in a few words")
    if talk.get("declined"):
        out.append(f"{bf} isn't interested in this and says so politely after a line or two; {af} takes it well, and it ends soon after.")
    if cat == "politics" and not talk.get("declined"):
        from systems.politics_personal import brief as politics
        out += politics(a, b, world)
    if cat == "beliefs" and talk.get("belief") and not talk.get("declined"):
        w = (_section(world, "belief_templates").get(talk["belief"]) or {}).get("name") or talk["belief"]
        out.append(f"{af} and {bf} both believe this ({w}): they talk about what it means to them and strengthen each other in it." if talk.get("shared") else
                   f"{wf} believes this ({w}), the other doesn't. {wf} tries to win them over with real arguments; the other answers with theirs, from what "
                   f"they believe themselves. Nobody has to give in.")
    return out


# ── when it's over ────────────────────────────────────────────────────────────────────────────────────────────────────

def picked(world, conv, text):
    """The writer said which topic it took: 'snoop | what Sofia is up to'."""
    talk = conv.get("talk")
    if not talk or not text:
        return
    what, _, subject = str(text).partition("|")
    cat, sub = _read(world, f"{talk['category']}/{what.split('/')[-1].strip()}")
    if sub:
        talk["topic"] = talk.get("topic") or sub
    if subject.strip():
        talk["subject"] = subject.strip()[:90]


def finished(world, conv, participants, lines):
    """systems/conversation_archive.py: a conversation both of them spoke in has ended."""
    talk, chars = conv.get("talk"), world.get("characters") or {}
    if not talk or talk.get("done") or len(participants) != 2 or not talk.get("category"):
        return
    talk["done"] = True
    a = chars.get(lines[0].get("speaker")) or chars.get(participants[0])
    b = next((chars[p] for p in participants if p in chars and chars[p] is not a), None)
    if not able(a) or not able(b):
        return
    if talk.get("declined"):
        turned_down(a, b, world, talk["category"])
        return
    if talk.get("raised_by") == b["id"]:
        a, b = b, a
    talked(a, b, world, talk["category"])
    talked(b, a, world, talk["category"], brought_up_by_other=True)
    if talk.get("belief"):
        _beliefs(world, conv, a, b, lines, talk)
    if talk["category"] == "politics":
        from systems.politics_personal import finished as politics
        politics(world, conv, a, b, lines, talk)


def _beliefs(world, conv, a, b, lines, talk):
    from systems.conviction import move
    r = rules(world)
    if talk.get("shared"):
        for x, y in ((a, b), (b, a)):
            move(x, world, talk["belief"], r["belief_shared"], f"talked about it with {str(y.get('name')).split(' ')[0]}, who believes it too", y["id"])
        return
    if len(lines) < 4:
        return
    from core import scheduler
    text = "\n".join(f"{str((world['characters'].get(l.get('speaker')) or {}).get('name')).split(' ')[0]}: {l.get('utterance')}" for l in lines[-30:])
    scheduler.schedule_in(world, f"{OWNER}:{conv['id']}", "debate", 5, {"a": a["id"], "b": b["id"], "belief": talk["belief"], "text": text, "tries": 0})


def _debate(world, entry):
    """Who made the better arguments? The AI says; the loser is less sure of what they believe."""
    from core import scheduler
    from systems import bg_llm
    from llm.topic_reader import better_arguments
    d, chars = dict(entry.get("payload") or {}), world.get("characters") or {}
    a, b = chars.get(d.get("a")), chars.get(d.get("b"))
    if not a or not b or d["tries"] >= 60:
        return
    key, T = f"debate:{entry['owner']}", _section(world, "belief_templates")
    ready, got = bg_llm.take(key)
    if not ready or not got:
        if not bg_llm.is_pending(key):
            bg_llm.submit(key, better_arguments, {"a": a.get("name"), "b": b.get("name"), "text": d["text"],
                                                  "belief": (T.get(d["belief"]) or {}).get("name") or d["belief"]})
        scheduler.schedule_in(world, entry["owner"], "debate", 10, dict(d, tries=d["tries"] + 1))
        return
    lose(world, a, b, d["belief"], got)


def lose(world, a, b, belief, got):
    """a argued for the belief, b against it."""
    from systems.conviction import move, of as conviction
    r, T, why = rules(world), _section(world, "belief_templates"), str(got.get("why") or "")[:80]
    f = lambda x: str(x.get("name")).split(" ")[0]
    if got.get("winner") == "b":
        move(a, world, belief, r["belief_lost"], f"{f(b)} had the better arguments" + (f": {why}" if why else ""), b["id"])
    elif got.get("winner") == "a":
        cat = (T.get(belief) or {}).get("category")
        held = b.get("held_beliefs") or []
        same = [x for x in held if (T.get(x) or {}).get("category") == cat] or held
        if same:                                          # what they argued from: their own belief of that kind, else the firmest
            move(b, world, max(same, key=lambda x: conviction(b, x, world)), r["belief_lost"], f"{f(a)} had the better arguments for something else", a["id"])
        move(b, world, belief, r["belief_won_over"], f"{f(a)} had the better arguments" + (f": {why}" if why else ""), a["id"])


# ── the clock ─────────────────────────────────────────────────────────────────────────────────────────────────────────

from core import scheduler as _scheduler, spread as _spread   # noqa: E402

_scheduler.register(OWNER, _debate)
_scheduler.register_daily(OWNER + "_daily", _spread.daily(OWNER + "_daily", day), at=0)
_scheduler.register_hourly(OWNER + "_hourly", _spread.hourly(OWNER + "_hourly", hour), at=0)
