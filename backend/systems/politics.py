"""
systems/politics.py -- parties, elections, and which policies are decided.

Policies themselves (policy_templates in definitions.json: what they do, who likes them): systems/policies.py. A bill is put forward at
most one at a time: usually by the party in power, otherwise by one of the others, the ones their inclination approves of most; or it is about
doing away with one they can't stand. Every grown-up votes by what they think of it (policies.view); more for than against decides.
"""

import random

from brain.opinions import compute_political_lean, nudge_opinion

DAY = 86400


# ── bills ───────────────────────────────────────────────────────────────

def _possible(world, pid, t):
    """None, or the country it is about (or True): some only make sense when things are tense."""
    from systems import diplomacy as D
    needs = (t.get("needs") or {}).get("tension_over")
    if "{country}" not in str(t.get("name")) + str(t.get("description")):
        return True if needs is None or (D.most_tense(world) and D.tension(world, D.most_tense(world)) > needs) else None
    war = D.at_war(world)
    if war and pid == "peace_treaty":
        return war.get("country") or True
    k = D.most_tense(world)
    return k if k and D.tension(world, k) > (needs or 0) else None


def _proposer(world, rng):
    from systems.policies import rules
    P = parties(world)
    power = (world.get("election") or {}).get("result")
    if power in P and rng.uniform(0, 100) < float(rules(world).get("party_in_power_percent", 60)):
        return power
    F = world.get("factions") or {}
    n = {k: len((F.get(k) or {}).get("members") or []) for k in P}
    return rng.choices(list(n), weights=[x or .1 for x in n.values()], k=1)[0] if n else None


def _bill(world, party, rng):
    """(what, policy id, country) they'd put forward."""
    from systems import policies as Po
    inc = (parties(world).get(party) or {}).get("inclination")
    office = Po.in_office(world)
    hated = sorted((Po.approval(world, p["id"]).get(inc, 0), p["id"]) for p in office)
    if hated and hated[0][0] <= -25 and rng.uniform(0, 100) < float(Po.rules(world).get("repeal_percent", 35)):
        p = next(x for x in office if x["id"] == hated[0][1])
        return "repeal", p["id"], p.get("country")
    from systems.promises import office as in_power
    promised = {x["area"] for x in (in_power(world) or {}).get("promises") or []} if (in_power(world) or {}).get("party") == party else set()
    have, agenda = {p["id"] for p in office}, (parties(world).get(party) or {}).get("agenda") or []
    can = {}
    for pid, t in Po.templates(world).items():
        likes = Po.approval(world, pid).get(inc, 0)
        where = None if pid in have or likes < 10 else _possible(world, pid, t)
        if where:
            can[pid] = (likes * (2 if pid in agenda or t.get("area") in promised else 1) * float(t.get("chance_percent", 100)) / 100, where if isinstance(where, str) else None)
    if not can:
        return None
    pid = rng.choices(list(can), weights=[w for w, _ in can.values()], k=1)[0]
    return "enact", pid, can[pid][1]


def schedule_upcoming_legislation(world, rng=random):
    """Weekly: there is always one bill to be voted on."""
    bills = world.setdefault("legislation", [])
    if any(b.get("status") == "pending" for b in bills):
        return None
    from systems import policies as Po
    party = _proposer(world, rng)
    got = _bill(world, party, rng) if party else None
    if not got:
        return None
    what, pid, country = got
    lo, hi = Po.rules(world).get("vote_after_days") or [14, 28]
    now = world.get("tick", 0)
    bill = {"id": f"bill_{now}_{pid}", "policy_id": pid, "what": what, "country": country, "by": party, "proposed_tick": now, "vote_tick": now + rng.randint(int(lo), int(hi)) * DAY,
            "status": "pending", "votes_for": 0, "votes_against": 0}
    bill["title"] = ("Do away with: " if what == "repeal" else "") + Po.title(world, bill)
    world["legislation"] = (bills + [bill])[-50:]
    t = Po.templates(world)[pid]
    Po.news(world, f"The {parties(world)[party]['name']} proposes: {bill['title']}",
            str(t.get("description") or "").replace("{country}", Po.country_name(world, country)) + f" The vote is in {round((bill['vote_tick'] - now) / DAY)} days.", t.get("tags"),
            intensity=0.6, policy=pid if what == "enact" else None, about="proposed")
    return bill


def resolve_legislation_votes(world):
    """Every few minutes: the bills whose day has come."""
    from systems import policies as Po
    bills = world.get("legislation") or []
    if any(b.get("policy_id") not in Po.templates(world) for b in bills):      # from before the templates, or taken out of them
        bills = world["legislation"] = [b for b in bills if b.get("policy_id") in Po.templates(world)]
    for b in bills:
        if b.get("status") != "pending" or world.get("tick", 0) < b.get("vote_tick", 0):
            continue
        repeal, least = b.get("what") == "repeal", float(Po.rules(world).get("abstain_under", 5))
        views = [Po.view(c, world, b["policy_id"]) * (-1 if repeal else 1) for c in Po.voters(world)]
        b["votes_for"], b["votes_against"] = sum(v >= least for v in views), sum(v <= -least for v in views)
        b["abstained"] = len(views) - b["votes_for"] - b["votes_against"]
        passed = b["votes_for"] > b["votes_against"]
        b["status"] = "passed" if passed else "failed"
        if passed and repeal:
            Po.end(world, b["policy_id"], f"Voted away, {b['votes_for']} to {b['votes_against']}")
        elif passed:
            Po.enact(world, b["policy_id"], b.get("by"), b.get("country"))
        else:
            Po.news(world, f"Voted down: {b.get('title') or Po.title(world, b)}", f"{b['votes_against']} against, {b['votes_for']} for.",
                    Po.templates(world)[b["policy_id"]].get("tags"), intensity=0.5, about="failed")


def _job_policies(world, entry=None):
    """Once a day."""
    from systems import diplomacy, policies, promises
    policies.day(world)
    promises.day(world)
    diplomacy.day(world)


# ── parties ──────────────────────────────────────────────────────────────

def parties(world):
    from systems.meters import section
    return section(world, "political_party_templates")


def party_of(c, world):
    """The party of the inclination they are surest of (systems/politics_personal.py). The user (2026-12-28): "fix the voting based on
    inclinations". An inclination without a party on the list: the next one they lean to that has one."""
    from systems.politics_personal import of
    by = {p.get("inclination"): pid for pid, p in parties(world).items() if p.get("inclination")}
    conviction = {k: v for k, v in of(c, world)["conviction"].items() if k in by}
    return by[max(conviction, key=conviction.get)] if conviction else None


def build_factions(world):
    """Everybody (from 5) with the party of their inclination: world["factions"], c["faction_id"]. Other factions -- gangs
    (systems/faction_ai.py) -- stay as they are."""
    P = parties(world)
    groups = {pid: [] for pid in P}
    for c in world["characters"].values():
        compute_political_lean(c)
        pid = party_of(c, world) if c.get("alive") is not False and (c.get("age") or 0) >= 5 else None
        c["faction_id"] = pid
        if pid:
            groups[pid].append(c["id"])
    world["factions"] = {
        **{k: f for k, f in (world.get("factions") or {}).items() if "founded_tick" in f},
        **{pid: {"id": pid, "name": p["name"], "members": groups[pid], "inclination": p.get("inclination"), "resources": 1000,
                 "agenda": agenda_of(world, pid)}
           for pid, p in P.items()}}


def agenda_of(world, party):
    """What they stand for: their own list, else what their inclination approves of most."""
    from systems import policies as Po
    p, T = parties(world).get(party) or {}, Po.templates(world)
    own = [a for a in p.get("agenda") or [] if a in T]
    return own or sorted(T, key=lambda k: -Po.approval(world, k).get(p.get("inclination"), 0))[:3]


def _repair_elections(world, e, rules):
    """Until 2026-12-28 there was an election every 500 seconds, each with a new policy: taxes, health care and schools were at nothing
    and the rest at its limit. What the policies pushed to a limit goes back to where it began; the next election is in a week."""
    e.update(v=2, next_tick=world["tick"] + 7 * DAY, campaign_active=False, active=False, candidates=[])
    e["campaign_start_tick"] = world["tick"]
    env = world.get("environment") or {}
    start = {"health_quality": 0.7, "education_quality": 0.7, "crime_solve_rate": 0.5, "budget_deficit": 0.0, "tax_rate": (env.get("income_tax_rate") or 8.5) / 100}
    for k, v in start.items():
        if k in env and (env[k] <= 0 or env[k] >= 2):
            env[k] = v
    world["pending_effects"] = []


def _vote(world, P, rng=random):
    """{party: votes}: every grown-up with an ID votes for the party of their inclination."""
    from systems.personal_items import has_valid_id           # a forged one gets them in too: that is what it is for
    votes = {pid: 0 for pid in P}
    for c in world["characters"].values():
        if (c.get("age") or 0) >= 18 and c.get("alive") is not False and c.get("faction_id") in votes and has_valid_id(c):
            votes[c["faction_id"]] += 1
    top = max(votes.values(), default=0)
    return votes, rng.choice([p for p, n in votes.items() if n == top]) if top else None


def check_election(world):
    """Every few minutes: a campaign of `campaign_days`, a vote every `election_every_days` (definitions.json politics_rules)."""
    from systems.politics_personal import rules as _rules
    e, tick = world["election"], world["tick"]
    r = {"election_every_days": 182, "campaign_days": 30, **_rules(world)}
    if e.get("v") != 2:
        _repair_elections(world, e, r)
    e["days_until_election"] = max(0, -(-(e["next_tick"] - tick) // DAY))
    from systems import policies as Po
    P, T = parties(world), Po.templates(world)
    if tick >= e["campaign_start_tick"] and tick < e["next_tick"]:
        if not e["campaign_active"]:
            build_factions(world)
            e.update(campaign_active=True, candidates=[p for p in P if world["factions"][p]["members"]], _campaigned=None)
        if e.get("_campaigned") is None or tick - e["_campaigned"] >= DAY:        # once a day, not every time this is looked at
            e["_campaigned"] = tick
            for fid in e["candidates"]:
                f = (world.get("factions") or {}).get(fid) or {}
                for c in filter(None, (world["characters"].get(i) for i in f.get("members") or [])):
                    for topic in {t for a in f.get("agenda") or [] for t in (T.get(a) or {}).get("tags", [])}:
                        nudge_opinion(c, topic, "positive", .2, tick)
    if tick < e["next_tick"]:
        return
    build_factions(world)
    votes, winner = _vote(world, P)
    from systems import promises
    promises.leave_office(world)
    e.update(votes=votes, campaign_active=False, next_tick=tick + int(r["election_every_days"]) * DAY)
    e["campaign_start_tick"] = e["next_tick"] - int(r["campaign_days"]) * DAY
    e["days_until_election"] = int(r["election_every_days"])
    if not winner:
        return
    e["result"], e["held_tick"] = winner, tick
    counted = ", ".join(f"{P[p]['name']} {n}" for p, n in sorted(votes.items(), key=lambda x: -x[1]) if n)
    world.setdefault("news", []).append({"id": f"news_election_{tick}", "type": "election", "headline": f"{P[winner]['name']} wins the election",
                                         "summary": f"The votes: {counted}.", "sentiment": "mixed", "intensity": 0.8, "tags": ["election", "politics"], "tick": tick})
    promises.take_office(world, winner, votes)
    office = {p["id"] for p in Po.in_office(world)}
    for pol in [a for a in agenda_of(world, winner) if a not in office][:1]:       # what they went to the voters with
        Po.enact(world, pol, winner)


def choose_political_topic(a, b, world):
    """Weights mentality_compiler.POLITICAL_TOPICS by the higher of the
    two participants' party's topic_awareness for each topic, then
    weighted-picks one -- a debate leans toward whatever either party
    actually campaigns hardest on. Falls back to a uniform random topic
    if neither participant has a resolved party/topic_awareness yet."""
    import random
    from llm.mentality_compiler import POLITICAL_TOPICS

    P = parties(world)
    a_aware = P.get(a.get("faction_id"), {}).get("topic_awareness", {})
    b_aware = P.get(b.get("faction_id"), {}).get("topic_awareness", {})

    weights = [max(a_aware.get(t, 0), b_aware.get(t, 0)) for t in POLITICAL_TOPICS]
    if sum(weights) <= 0:
        return random.choice(POLITICAL_TOPICS)
    return random.choices(POLITICAL_TOPICS, weights=weights, k=1)[0]


def tick_environment_opinion_drift(world):
    """Monthly re-nudge (sim_loop.py's _is_month_start_midnight block) --
    keeps opinions drifting with real, current conditions over time, not
    just the one-time generation seed compile_political_views() applies.
    Reuses nudge_opinion() (brain/opinions.py, shipped in the earlier
    beliefs->opinions round) and llm/mentality_compiler.py's own
    environment-stat gates/topic-nudge table directly -- no new
    mechanism, just a new, small, real periodic caller of both."""
    from llm.mentality_compiler import active_environment_topic_nudges

    active_nudges = active_environment_topic_nudges(world)
    if not active_nudges:
        return

    tick = world.get("tick", 0)
    for c in world.get("characters", {}).values():
        if c.get("is_workplace_npc"):
            continue
        for topic, delta in active_nudges:
            # A small monthly drift, not a big jump -- a fraction of the
            # one-time generation-seed nudge magnitude.
            nudge_opinion(
                c, topic, "positive" if delta > 0 else "negative", abs(delta) / 6.0, tick,
                reasoning="Real local conditions.",
            )
