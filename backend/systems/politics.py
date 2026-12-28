import random
from brain.opinions import compute_political_lean, nudge_opinion
POLICIES={
 "lower_taxes":{"primary":[("tax_rate",-0.04)],"secondary":[("health_quality",-0.02),("education_quality",-0.02)],"delayed":[{"key":"budget_deficit","delta":0.05,"delay":30*86400}],"tags":["taxes","economy"]},
 "increase_policing":{"primary":[("crime_solve_rate",0.08)],"secondary":[("social_tension",0.05)],"delayed":[{"key":"crime_rate","delta":-0.03,"delay":30*86400}],"tags":["crime","police"]},
 "support_welfare":{"primary":[("cost_of_living_index",-0.05)],"secondary":[("tax_rate",0.03)],"delayed":[{"key":"budget_deficit","delta":0.04,"delay":30*86400}],"tags":["welfare","economy"]},
 "improve_healthcare":{"primary":[("health_quality",0.08)],"secondary":[("tax_rate",0.02),("health_cost_index",0.03)],"delayed":[],"tags":["healthcare"]},
 # New for the legislation system below -- kept on the SAME 0-2-range
 # environment keys as the 4 above (apply_policy()'s clamp() is hardcoded
 # to [0,2], not per-key-aware, so a 0-100-scale key like traffic_
 # congestion_pct or high_school_graduation would get destroyed by it;
 # feeding Phase C's budget categories with a *safe* key instead).
 "housing_investment":{"primary":[("cost_of_living_index",-0.03)],"secondary":[("tax_rate",0.02)],"delayed":[{"key":"budget_deficit","delta":0.03,"delay":30*86400}],"tags":["housing","economy"]},
 "anti_corruption_reform":{"primary":[("crime_solve_rate",0.05)],"secondary":[("social_tension",-0.03)],"delayed":[],"tags":["corruption","governance"]},
}

# =========================================================
# LEGISLATION -- scheduled upcoming bills, additive to the election
# cycle above (left otherwise untouched). A policy no longer only ever
# arrives as an election winner's automatic prize -- it can also be
# proposed and voted on independently, with a real future vote date.
# =========================================================

LEGISLATION_POOL = list(POLICIES.keys())

# Vote happens roughly 1-2 sim-weeks after a bill is proposed.
_TICKS_PER_DAY = 86400
LEGISLATION_LEAD_TICKS = (7 * _TICKS_PER_DAY, 14 * _TICKS_PER_DAY)
MIN_PENDING_BILLS = 1


def schedule_upcoming_legislation(world):
    """Weekly cadence (see sim_loop.py). Keeps world["legislation"]
    stocked with at least one pending bill at all times."""
    legislation = world.setdefault("legislation", [])
    pending = [b for b in legislation if b["status"] == "pending"]
    if len(pending) >= MIN_PENDING_BILLS:
        return

    policy_id = random.choice(LEGISLATION_POOL)
    lead = random.randint(*LEGISLATION_LEAD_TICKS)
    legislation.append({
        "id":            f"bill_{world['tick']}_{policy_id}",
        "title":         policy_id.replace("_", " ").title(),
        "policy_id":     policy_id,
        "proposed_tick": world["tick"],
        "vote_tick":     world["tick"] + lead,
        "status":        "pending",
        "votes_for":     0,
        "votes_against": 0,
    })
    world["legislation"] = legislation[-50:]  # bounded history


def _character_leans_for(faction, bill):
    """Reuses build_factions()'s existing alignment computation --
    a character votes for a bill if it's on their own faction's agenda,
    or if the bill's tags overlap with what their faction already stands
    for. No new belief axis."""
    if bill["policy_id"] in faction.get("agenda", []):
        return True
    bill_tags = set(POLICIES.get(bill["policy_id"], {}).get("tags", []))
    faction_tags = set()
    for pol in faction.get("agenda", []):
        faction_tags |= set(POLICIES.get(pol, {}).get("tags", []))
    return bool(bill_tags & faction_tags)


def resolve_legislation_votes(world):
    """Checked on the same cadence as check_election (see sim_loop.py).
    Once a bill's vote_tick passes, tallies one alignment-weighted vote
    per adult character and applies apply_policy() on passage."""
    pending = [b for b in world.get("legislation", []) if b["status"] == "pending"]
    due = [b for b in pending if world["tick"] >= b["vote_tick"]]
    if not due:
        return

    build_factions(world)
    factions = world.get("factions", {})
    adults = [c for c in world["characters"].values() if (c.get("age") or 0) >= 18 and c.get("alive") is not False]

    for bill in due:
        votes_for = votes_against = 0
        for c in adults:
            faction = factions.get(c.get("faction_id"), {})
            if _character_leans_for(faction, bill):
                votes_for += 1
            else:
                votes_against += 1

        bill["votes_for"] = votes_for
        bill["votes_against"] = votes_against
        if votes_for > votes_against:
            bill["status"] = "passed"
            apply_policy(world, bill["policy_id"])
        else:
            bill["status"] = "failed"
def clamp(v): return max(0,min(2,v))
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
    ensure_party_policies(world)
    groups = {pid: [] for pid in P}
    for c in world["characters"].values():
        compute_political_lean(c)
        pid = party_of(c, world) if c.get("alive") is not False and (c.get("age") or 0) >= 5 else None
        c["faction_id"] = pid
        if pid:
            groups[pid].append(c["id"])
    written = world.get("political_parties") or {}
    world["factions"] = {
        **{k: f for k, f in (world.get("factions") or {}).items() if "founded_tick" in f},
        **{pid: {"id": pid, "name": p["name"], "members": groups[pid], "inclination": p.get("inclination"), "resources": 1000,
                 # their own agenda, and what the AI has written for them (llm/party_policy.py)
                 "agenda": list(p.get("agenda", [])) + list((written.get(pid) or {}).get("generated_policies", {}).values())}
           for pid, p in P.items()}}


def apply_policy(world, policy):
    p=POLICIES.get(policy); env=world["environment"]
    if not p: return
    for key,delta in p.get("primary",[])+p.get("secondary",[]): env[key]=clamp(env.get(key,0)+delta)
    for eff in p.get("delayed",[]): world.setdefault("pending_effects",[]).append({**eff,"apply_tick":world["tick"]+eff["delay"],"policy":policy})
    world.setdefault("recent_policies",[]).append(policy); world["recent_policies"]=world["recent_policies"][-8:]
    world.setdefault("news",[]).append({"id":f"news_policy_{world['tick']}","type":"policy","headline":f"Policy enacted: {policy}","summary":"New policy may have tradeoffs.","sentiment":"mixed","intensity":0.7,"tags":p.get("tags",[]),"tick":world["tick"]})
def process_pending_effects(world):
    for eff in list(world.get("pending_effects",[])):
        if world["tick"]>=eff["apply_tick"]:
            world["environment"][eff["key"]]=clamp(world["environment"].get(eff["key"],0)+eff["delta"])
            world["pending_effects"].remove(eff)
            world["news"].append({"id":f"news_effect_{world['tick']}","type":"policy_effect","headline":f"Consequences of {eff.get('policy')} emerging","summary":f"{eff['key']} changed.","sentiment":"negative","intensity":0.6,"tags":["policy"],"tick":world["tick"]})
DAY = 86400


def _repair_elections(world, e, rules):
    """Until 2026-12-28 there was an election every 500 seconds, each with a new policy: taxes, health care and schools were at nothing
    and the rest at its limit. What the policies pushed to a limit goes back to where it began; the next election is in a week."""
    e.update(v=2, next_tick=world["tick"] + int(rules["campaign_days"]) * DAY, campaign_active=False, active=False, candidates=[])
    e["campaign_start_tick"] = world["tick"]
    env = world.get("environment") or {}
    start = {"health_quality": 0.7, "education_quality": 0.7, "crime_solve_rate": 0.5, "budget_deficit": 0.0, "tax_rate": (env.get("income_tax_rate") or 8.5) / 100}
    for k, v in start.items():
        if k in env and (env[k] <= 0 or env[k] >= 2):
            env[k] = v
    world["pending_effects"] = [x for x in world.get("pending_effects") or [] if not x.get("policy")]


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
    r = {"election_every_days": 182, "campaign_days": 7, **_rules(world)}
    if e.get("v") != 2:
        _repair_elections(world, e, r)
    e["days_until_election"] = max(0, -(-(e["next_tick"] - tick) // DAY))
    P = parties(world)
    if tick >= e["campaign_start_tick"] and tick < e["next_tick"]:
        if not e["campaign_active"]:
            build_factions(world)
            e.update(campaign_active=True, candidates=[p for p in P if world["factions"][p]["members"]], _campaigned=None)
        if e.get("_campaigned") is None or tick - e["_campaigned"] >= DAY:        # once a day, not every time this is looked at
            e["_campaigned"] = tick
            for fid in e["candidates"]:
                f = (world.get("factions") or {}).get(fid) or {}
                for c in filter(None, (world["characters"].get(i) for i in f.get("members") or [])):
                    for topic in {t for a in f.get("agenda") or [] for t in POLICIES.get(a, {}).get("tags", [])}:
                        nudge_opinion(c, topic, "positive", .2, tick)
    if tick < e["next_tick"]:
        return
    build_factions(world)
    votes, winner = _vote(world, P)
    e.update(votes=votes, campaign_active=False, next_tick=tick + int(r["election_every_days"]) * DAY)
    e["campaign_start_tick"] = e["next_tick"] - int(r["campaign_days"]) * DAY
    e["days_until_election"] = int(r["election_every_days"])
    if not winner:
        return
    e["result"], e["held_tick"] = winner, tick
    counted = ", ".join(f"{P[p]['name']} {n}" for p, n in sorted(votes.items(), key=lambda x: -x[1]) if n)
    world.setdefault("news", []).append({"id": f"news_election_{tick}", "type": "election", "headline": f"{P[winner]['name']} wins the election",
                                         "summary": f"The votes: {counted}.", "sentiment": "mixed", "intensity": 0.8, "tags": ["election", "politics"], "tick": tick})
    for pol in world["factions"][winner].get("agenda", [])[:1]:
        apply_policy(world, pol)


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


_POLICY_GENERATION_THRESHOLD = 0.75


def ensure_party_policies(world):
    """Lazily generates a real, AI-authored policy (llm/party_policy.py)
    for any (party, topic) pair a party is highly aware of but hasn't
    authored a real POLICIES entry for yet. Called from build_factions()
    itself so it naturally piggybacks on however often that already
    runs -- a no-op after the first successful generation per pair, per
    party_policy.py's own world-level caching."""
    from llm.party_policy import generate_party_policy

    for pid, party in parties(world).items():
        for topic, weight in party.get("topic_awareness", {}).items():
            if weight >= _POLICY_GENERATION_THRESHOLD:
                generate_party_policy(world, pid, topic)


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
