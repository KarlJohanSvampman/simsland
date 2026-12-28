"""
systems/promises.py -- what the government in office has promised, and how it is getting on with it.

The user (2026-12-28): "have the senate and government that are in office, when they are elected, generate a couple of areas in society ...
they promise to address and what they hope to achieve, for the duration of their term do a monthly check to randomize a value added to a
progress bar for each one, going from 0 to 100 ... if they reach 100 ... a majority would consider this a success, if not then a failure, this is
what the party will use in their campaigning ... in the last month, and their opponents against them ... randomize number of points in total per
month so it will have to be split among all promises ... based on what % of all votes the party gained, where closer to 50/50 means 1, and for
each 10% above that add 1 more promise".

    world["office"] = {"party", "since", "share", "seats": {party: n}, "checked", "promises": [{"area", "title", "hope", "progress", "log"}]}
    world["past_offices"]                      the earlier ones, with "kept" on each promise

    take_office(world, party, votes)           after an election (systems/politics.py); the AI words the promises (llm/promise_writer.py)
    day(world)                                 the monthly points; during the campaign what the parties make of it
    leave_office(world)                        the term is over: kept or broken
    campaigned(c, world, item)                 somebody reads or hears it: a little more, or less, convinced of that party's inclination
"""

import random

DAY, MONTH, OWNER = 86400, 30 * 86400, "promises"
SEATS = 21
RULES = {"promise_points_a_month": [5, 45], "campaign_points": 1.5}


def rules(world):
    from systems.politics_personal import rules as r
    from systems.meters import section
    return {**RULES, **r(world), **{k: v for k, v in section(world, "politics_rules").items() if k in RULES}}


def office(world):
    return world.get("office")


def how_many(share):
    """share: percent of all votes. Half or less: 1, and one more for each ten above."""
    return 1 + max(0, int((share - 50 + 1e-9) // 10))


def seats(votes):
    """By their votes, the largest remainders last."""
    n = sum(votes.values())
    if not n:
        return {}
    exact = {k: SEATS * v / n for k, v in votes.items()}
    out = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: out[k] - exact[k])[:SEATS - sum(out.values())]:
        out[k] += 1
    return {k: v for k, v in out.items() if v}


def _names(world, party):
    from systems.politics import parties
    p = parties(world).get(party) or {}
    return p.get("name") or party, p.get("inclination")


def _area(world, k):
    from systems.politics_personal import areas
    return areas(world).get(k) or {}


def take_office(world, party, votes, rng=random):
    from systems.politics import agenda_of
    from systems.policies import templates
    from systems.politics_personal import areas
    share = 100.0 * votes.get(party, 0) / max(1, sum(votes.values()))
    T = templates(world)
    mine = [T[a].get("area") for a in agenda_of(world, party) if a in T]
    pool, picked = list(areas(world)), []
    for _ in range(min(how_many(share), len(pool))):
        k = rng.choices(pool, weights=[4 if a in mine else 1 for a in pool], k=1)[0]
        pool.remove(k)
        picked.append(k)
    name, inc = _names(world, party)
    o = world["office"] = {"party": party, "since": world.get("tick", 0), "share": round(share, 1), "seats": seats(votes), "checked": world.get("tick", 0),
                           "promises": [{"area": k, "title": _area(world, k).get("goal") or f"Do more about {str(_area(world, k).get('name') or k).lower()}",
                                         "hope": "", "progress": 0.0, "log": []} for k in picked]}
    from core import scheduler
    scheduler.schedule_in(world, OWNER, "words", 5, {"tries": 0})
    return o


def _words(world, entry):
    """The AI puts them in the party's words; then they are made public. Without an answer they stand as they are."""
    from core import scheduler
    from systems import bg_llm
    from llm.promise_writer import write
    o, tries = office(world), (entry.get("payload") or {}).get("tries", 0)
    if not o or o.get("told"):
        return
    key = f"promises:{o['since']}"
    ready, got = bg_llm.take(key)
    if not ready and tries < 40:
        if not bg_llm.is_pending(key):
            from systems.politics_personal import inclinations
            name, inc = _names(world, o["party"])
            bg_llm.submit(key, write, {"party": name, "stands_for": (inclinations(world).get(inc) or {}).get("description") or "",
                                       "areas": {p["area"]: _area(world, p["area"]).get("description") or "" for p in o["promises"]}})
        scheduler.schedule_in(world, OWNER, "words", 15, {"tries": tries + 1})
        return
    for p in o["promises"]:
        w = (got or {}).get(p["area"]) or {}
        p["title"], p["hope"] = w.get("title") or p["title"], w.get("hope") or p["hope"]
    o["told"] = True
    name, _ = _names(world, o["party"])
    from systems.policies import news
    news(world, f"The new government's promise{'s' if len(o['promises']) > 1 else ''}: {'; '.join(p['title'] for p in o['promises'])}",
         " ".join(f"{p['title']}: {p['hope']}" for p in o["promises"] if p["hope"]) or f"The {name} says what it wants to get done before the next election.",
         ["politics", "election", *(t for p in o["promises"] for t in _area(world, p["area"]).get("tags") or [])], intensity=0.7, about="promises")


def _split(total, n, rng):
    w = [rng.random() + 0.05 for _ in range(n)]
    return [total * x / sum(w) for x in w]


def month(world, rng=random):
    """So many points for the whole month, whatever they promised, split at random over what isn't done yet."""
    o = office(world)
    left = [p for p in o["promises"] if p["progress"] < 100]
    if not left:
        return 0.0
    lo, hi = rules(world)["promise_points_a_month"]
    total = rng.uniform(float(lo), float(hi))
    for p, n in zip(left, _split(total, len(left), rng)):
        p["progress"] = round(min(100.0, p["progress"] + n), 1)
        p["log"] = p["log"][-11:] + [{"tick": world.get("tick", 0), "by": round(n, 1)}]
        if p["progress"] >= 100:
            _kept(world, o, p)
    return round(total, 1)


def _kept(world, o, p):
    p["kept_at"] = world.get("tick", 0)
    from systems.policies import news
    name, inc = _names(world, o["party"])
    news(world, f"Promise kept: {p['title']}", f"Most people think the {name} has done what it said.", ["politics", *(_area(world, p["area"]).get("tags") or [])], "positive", 0.7,
         about="campaign", campaign={"inclination": inc, "way": 1, "area": p["area"]})


def day(world, rng=random):
    o = office(world)
    if not o:
        return
    now = world.get("tick", 0)
    while now - o["checked"] >= MONTH:
        o["checked"] += MONTH
        month(world, rng)
    if (world.get("election") or {}).get("campaign_active"):
        _campaign(world, rng)


def _campaign(world, rng):
    """One of them a day: the party in office on what it has done, or one of the others on what it hasn't."""
    from systems.policies import news
    o, now = office(world), world.get("tick", 0)
    name, inc = _names(world, o["party"])
    others = [k for k in (world.get("election") or {}).get("candidates") or [] if k != o["party"]]
    p = rng.choice(o["promises"]) if o["promises"] else None
    if not p:
        return None
    done = p["progress"] >= 100
    own = done if rng.random() < 0.8 or not others else not done             # they mostly speak of what suits them
    if own or not others:
        way, head = 1, f"The {name}: \"{p['title']}\" -- {'we kept that promise' if done else 'we are well on the way'}"
        text = "The party in office asks for another term."
        if not done:
            way = 0.5
    else:
        who, _ = _names(world, rng.choice(others))
        way, head = (-0.3, f"The {who}: \"{p['title']}\" took far too long") if done else (-1, f"The {who}: the government promised \"{p['title']}\" and hasn't done it")
        text = f"With the election coming up, the {who} goes after the government's promises."
    return news(world, head, text, ["politics", "election", *(_area(world, p["area"]).get("tags") or [])], intensity=0.6, about="campaign",
                campaign={"inclination": inc, "way": way, "area": p["area"]}, day=now)


def leave_office(world):
    """At the election: what they'd have to show for it."""
    o = office(world)
    if not o:
        return None
    from systems.policies import news
    name, _ = _names(world, o["party"])
    for p in o["promises"]:
        p["kept"] = p["progress"] >= 100
    o["until"] = world.get("tick", 0)
    kept = sum(p["kept"] for p in o["promises"])
    if o["promises"]:
        news(world, f"The {name} kept {kept} of {len(o['promises'])} promises", "; ".join(f"{p['title']}: {'kept' if p['kept'] else 'not kept'}" for p in o["promises"]) + ".",
             ["politics", "election"], "positive" if kept == len(o["promises"]) else "negative" if not kept else "mixed", 0.6, about="term")
    world["past_offices"] = (world.get("past_offices") or [])[-9:] + [o]
    world["office"] = None
    return o


def campaigned(c, world, item):
    k = (item or {}).get("campaign")
    if not k:
        return 0
    from systems.politics_personal import able, move
    if not able(c, world):
        return 0
    return move(c, world, k["inclination"], float(rules(world)["campaign_points"]) * float(k["way"]), f"in the campaign: {item.get('headline')}", k.get("area"))


def line(world):
    """For those who write and have conversations about politics."""
    o = office(world)
    if not o or not o["promises"]:
        return None
    name, _ = _names(world, o["party"])
    far = lambda n: "kept" if n >= 100 else "nearly there" if n >= 75 else "about halfway" if n >= 40 else "not much has come of it yet"   # noqa: E731
    return f"The {name} is in office and promised: " + "; ".join(f"{p['title']} ({far(p['progress'])})" for p in o["promises"]) + "."


from core import scheduler as _scheduler                      # noqa: E402

_scheduler.register(OWNER, _words)
