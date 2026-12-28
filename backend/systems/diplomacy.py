"""
systems/diplomacy.py -- the country and the others: visitors, threats, closed-off areas, protests, war.

The user (2026-12-28): "diplomatic policy (can affect tourism, terrorist threats and no-go zones, protests that disrupt traffic and things,
and of course war which will mean an economic upswing but also people dying abroad and the media focused on it, and people becoming emotional
over it, especially veterans and people who have friends or family in the military)".

    world["diplomacy"] = {"tension": {country: 0-100}, "no_go": {"what", "until"} | None, "protest": {...} | None}
    c["military"] = {"status": "veteran"}      c["military_ties"] = [{"name", "relation", "close", "status": serving|deployed|killed}]
                                               soldiers aren't characters: they are somebody's brother or friend, far away

    tension / tourism / threat(world)          from policy_rules and what the policies in effect add
    day(world)                                 once a day: tension wanders, a threat or a protest may come, war takes its toll
    closed(world, reason)                      why a trip can't go there now       delay_minutes(world, reason)   on the road
    at_war(world)                              the policy, or None
"""

import random

DAY = 86400
RULES = {"threat_base": 5, "alerts_a_year_at_100": 26, "attack_percent": 12, "no_go_days": [1, 3], "protests_a_year_at_100": 60, "protest_over": 45,
         "protest_hours": 3, "protest_delay_minutes": 30, "veteran_percent": 7, "relative_serving_percent": 14, "deployed_percent": 50,
         "killed_percent_a_month": 2, "countries": {}}
CENTRE = ("leisure", "cafe", "gym", "event", "watch", "date", "bar", "protest")          # trips into town for fun; the shops outside stay open
OWNER = "protest"
FIRST = {"brother": ("Daniel", "Marcus", "Ryan", "Luis", "Adam"), "sister": ("Megan", "Dana", "Rosa", "Kim", "Elena"),
         "cousin": ("Tyler", "Jesse", "Andre", "Nina", "Carla"), "old friend": ("Chris", "Sam", "Robbie", "Tess", "Omar")}


def rules(world=None):
    from systems.policies import rules as r
    return {**RULES, **r(world)}


def state(world):
    d = world.setdefault("diplomacy", {})
    t = d.setdefault("tension", {})
    for k, v in rules(world)["countries"].items():
        t.setdefault(k, float(v.get("tension") or 0))
    return d


def _level(world, kind):
    from systems.policies import total
    return total(world, kind)


def tension(world, country):
    from systems.policies import effects
    more = sum(float(e.get("points") or 0) for p, e in effects(world, "tension") if p.get("country") in (None, country))
    return max(0.0, min(100.0, state(world)["tension"].get(country, 0.0) + more))


def most_tense(world):
    c = list(rules(world)["countries"])
    return max(c, key=lambda k: tension(world, k)) if c else None


def tourism(world):
    """100 is usual."""
    from systems.policies import total
    n = 100 + total(world, "tourism", "percent") - (15 if (state(world).get("no_go") or {}).get("attack") else 0)
    return max(5.0, min(250.0, n))


def threat(world):
    top = most_tense(world)
    return max(0.0, min(100.0, float(rules(world)["threat_base"]) + _level(world, "threat") + (tension(world, top) / 5 if top else 0)))


def at_war(world):
    from systems.policies import effects
    got = effects(world, "war")
    return got[0][0] if got else None


# ── who has served, and who has somebody who does ───────────────────────────

def ties(c, world):
    """Made once, from who they are."""
    if "military_ties" in c:
        return c["military_ties"]
    r, rng, age = rules(world), random.Random(f"{c.get('id')}:military"), c.get("age") or 0
    out = []
    if age >= 24 and rng.uniform(0, 100) < float(r["veteran_percent"]):
        c["military"] = {"status": "veteran", "until_age": rng.randint(22, max(22, min(45, int(age) - 1)))}
    if age >= 13 and rng.uniform(0, 100) < float(r["relative_serving_percent"]) * (2 if (c.get("military") or {}).get("status") == "veteran" else 1):
        rel = rng.choice([k for k in FIRST if age >= 16 or k != "old friend"])
        out.append({"name": rng.choice(FIRST[rel]), "relation": rel, "close": rel in ("brother", "sister"), "status": "serving"})
    c["military_ties"] = out
    return out


def _people(world):
    return [c for c in (world.get("characters") or {}).values() if c.get("alive") is not False and not c.get("is_workplace_npc")]


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _remember(c, world, text, importance=0.6):
    from brain.memory import store_memory
    store_memory(c, text, importance=importance, tags=["war", "military"], tick=world.get("tick", 0), source="internal")


def _worry(c, world, t, country):
    from systems.worry_cases import register_worry
    label = f"my {t['relation']} {t['name']}, away in the war"
    register_worry(c, {"kind": "event", "ref": f"soldier_{t['name'].lower()}", "label": label}, 8 if t["close"] else 6, "war", f"{t['name']} has been sent to {country}", world,
                   tags=["war", "family"], summary=f"My {t['relation']} {t['name']} has been sent to {country}")


def policy_begins(world, p, t):
    from systems import policies as P
    kinds = {e.get("kind") for e in t.get("effects") or []}
    if "peace" in kinds:
        d = state(world)
        for k in ([p["country"]] if p.get("country") else list(d["tension"])):
            d["tension"][k] = min(d["tension"].get(k, 0), 25.0)
    if "war" in kinds:
        where, r = P.country_name(world, p.get("country")), rules(world)
        for c in _people(world):
            for s in ties(c, world):
                if s["status"] == "serving" and random.uniform(0, 100) < float(r["deployed_percent"]):
                    s["status"] = "deployed"
                    _remember(c, world, f"My {s['relation']} {s['name']} is being sent to the war in {where}.", 0.85)
                    _worry(c, world, s, where)


def policy_ends(world, p, t):
    if not any(e.get("kind") == "war" for e in t.get("effects") or []):
        return
    from systems import policies as P
    where = P.country_name(world, p.get("country"))
    if p.get("country"):
        state(world)["tension"][p["country"]] = 40.0
    P.news(world, f"The war with {where} is over", "The soldiers are coming home.", ["war", "peace", "military"], "positive", 0.95, about="peace")
    from systems.meters import felt
    from systems.worry_cases import case_id_for, close_case
    for c in _people(world):
        for s in c.get("military_ties") or []:
            if s["status"] == "deployed":
                s["status"] = "serving"
                _remember(c, world, f"{s['name']} is coming home from the war.", 0.85)
                felt(c, world, "good_news", 1.0, f"{s['name']} is coming home")
                try:
                    close_case(c, case_id_for({"kind": "event", "ref": f"soldier_{s['name'].lower()}"}), world, reason="home again")
                except Exception as exc:                  # noqa: BLE001
                    print(f"[diplomacy] {exc!r}")


# ── each day ───────────────────────────────────────────────────────────

def day(world, rng=random):
    d, now = state(world), world.get("tick", 0)
    for c in _people(world):
        ties(c, world)
    for k, v in rules(world)["countries"].items():          # wanders, and settles to what is usual between them
        usual = float(v.get("tension") or 0)
        d["tension"][k] = round(max(0.0, min(100.0, d["tension"][k] + rng.gauss(0, 1.5) + (usual - d["tension"][k]) * 0.01)), 2)
    for k in ("no_go", "protest"):
        if d.get(k) and d[k]["until"] <= now:
            d[k] = None
    r = rules(world)
    if not d.get("no_go") and rng.random() < threat(world) / 100 * float(r["alerts_a_year_at_100"]) / 365:
        _alert(world, rng, attack=threat(world) >= 30 and rng.uniform(0, 100) < float(r["attack_percent"]))
    if not d.get("protest"):
        _maybe_protest(world, rng)
    if at_war(world):
        _war_day(world, rng)


def _alert(world, rng, attack=False):
    from systems import policies as P
    lo, hi = rules(world)["no_go_days"]
    days = rng.randint(int(lo), int(hi)) + (4 if attack else 0)
    state(world)["no_go"] = {"what": "the town centre", "attack": attack, "since": world.get("tick", 0), "until": world.get("tick", 0) + days * DAY}
    if attack:
        P.news(world, "Attack in the town centre", f"Several people are hurt. The centre is closed off for {days} days.", ["terror", "security", "safety", "crime"], "negative", 1.0, about="attack")
    else:
        P.news(world, "Threat against the town centre", f"The police have closed off the centre and ask everybody to stay away for {days} day{'s' if days > 1 else ''}.",
               ["terror", "security", "safety"], "negative", 0.8, about="threat")


def _maybe_protest(world, rng):
    from systems import policies as P
    r, worst = rules(world), None
    for p in P.in_office(world):
        n = -P.town(world, p["id"])
        if n > 15 and (worst is None or n > worst[0]):
            worst = (n, p)
    unrest = max(0.0, _level(world, "unrest")) + (worst[0] if worst else 0)
    if rng.random() >= min(100.0, unrest) / 100 * float(r["protests_a_year_at_100"]) / 365:
        return None
    war = at_war(world)
    return protest(world, (war if war and rng.random() < 0.7 else worst[1] if worst else war), rng)


def protest(world, p, rng=random):
    """In town the same afternoon: those who feel strongly go, if they have nothing to do."""
    if not p:
        return None
    from core import scheduler, spread
    from systems import policies as P
    start = spread.some_day(world, (0, 0), (13, 17), rng)
    until = start + int(float(rules(world)["protest_hours"]) * 3600)
    got = state(world)["protest"] = {"against": P.title(world, p), "policy": p["id"], "start": start, "until": until, "went": []}
    P.news(world, f"Protest today against: {got['against']}", "Traffic in and around the centre will be slow this afternoon.", ["protest", *((P.templates(world)[p["id"]].get("tags")) or [])],
           "mixed", 0.7, about="protest")
    for c in _people(world):
        if (c.get("age") or 0) >= 16 and P.view(c, world, p["id"]) <= -float(rules(world)["protest_over"]):
            scheduler.schedule_in(world, f"{OWNER}:{c['id']}", "go", max(60, start + rng.randint(-1200, 2400) - world.get("tick", 0)), {"until": until})
    return got


def _go(world, entry):
    c, d = (world.get("characters") or {}).get(entry["owner"].split(":", 1)[1]), state(world).get("protest")
    if not c or not d or world.get("tick", 0) >= d["until"] - 1800:
        return
    from systems.hobby_time import _free
    if not _free(c, world):
        return
    from systems.offgrid import send_offgrid
    if send_offgrid(c, world, "protest", (d["until"] - world.get("tick", 0)) / 60):
        d["went"].append(c["id"])
        c["_protest"] = d["against"]
        _remember_protest(c, world, d["against"])


def _remember_protest(c, world, what):
    from brain.memory import store_memory
    store_memory(c, f"I went into town to protest against \"{what}\".", importance=0.6, tags=["politics", "protest"], tick=world.get("tick", 0), source="internal")


# ── war ───────────────────────────────────────────────────────────────

WAR_NEWS = (("Heavy fighting in {where}", "Our soldiers have come under fire. {n} have been killed.", "negative"),
            ("{n} soldiers killed in {where}", "Their families have been told.", "negative"),
            ("Advance in {where}", "The army says it has taken ground. {n} soldiers were killed.", "mixed"),
            ("Factories run day and night for the war", "There is work for everybody who wants it.", "mixed"),
            ("Quiet day at the front in {where}", "Both sides are bringing in more soldiers.", "neutral"))


def _war_day(world, rng):
    """Every day there is something in the news about it; now and then it is somebody they know."""
    from systems import policies as P
    p = at_war(world)
    where, n = P.country_name(world, p.get("country")), rng.randint(2, 30)
    head, text, how = rng.choice(WAR_NEWS)
    P.news(world, head.format(where=where, n=n), text.format(where=where, n=n), ["war", "military", "foreign"], how, 0.9, about="war")
    chance = float(rules(world)["killed_percent_a_month"]) / 100 / 30
    for c in _people(world):
        for t in c.get("military_ties") or []:
            if t["status"] != "deployed":
                continue
            if rng.random() < chance:
                killed(c, world, t, where)
            elif rng.random() < 1 / 7:                    # it doesn't pass while they are there
                _worry(c, world, t, where)


def killed(c, world, t, where):
    t["status"] = "killed"
    from systems.meters import happened
    happened(c, world, ["death_close" if t["close"] else "death_friend"], f"{t['name']} was killed in the war")
    _remember(c, world, f"My {t['relation']} {t['name']} has been killed in the war in {where}.", 1.0)
    from brain.cognition_scheduler import wake_character
    wake_character(c, world, "bad_news", {"line": f"You've just been told: your {t['relation']} {t['name']} has been killed in the war in {where}."})
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    for m in h.get("members") or []:
        o = (world.get("characters") or {}).get(m)
        if o and o is not c:
            _tell(o, f"{str(c.get('name')).split(' ')[0]}'s {t['relation']} {t['name']} has been killed in the war.")


def heard(c, world, item):
    """The war or an attack in the news: worst for those who have been there, and those who have somebody there."""
    about = (item or {}).get("about")
    if about not in ("war", "attack", "threat") or (c.get("age") or 0) < 8:
        return
    from systems.meters import felt
    if about != "war":
        felt(c, world, "threat_news", 1.0 if about == "attack" else 0.4, f"in the news: {item.get('headline')}")
        return
    if item.get("sentiment") == "positive":
        return
    mine = [t for t in ties(c, world) if t["status"] == "deployed"]
    vet = (c.get("military") or {}).get("status") == "veteran"
    share = 1.0 if mine else 0.7 if vet else 0.15
    felt(c, world, "war_news", share, f"in the news: {item.get('headline')}")
    if mine:
        _remember(c, world, f"I saw in the news: {item.get('headline')}. All I could think of was {mine[0]['name']}.", 0.6)
    elif vet:
        _remember(c, world, f"I saw in the news: {item.get('headline')}. It brought back my own time as a soldier.", 0.55)


def prompt_line(c, world):
    out = []
    if (c.get("military") or {}).get("status") == "veteran":
        out.append("You served in the military and left it years ago.")
    where = None
    if at_war(world):
        from systems.policies import country_name
        where = country_name(world, at_war(world).get("country"))
        out.append(f"The country is at war with {where}.")
    for t in c.get("military_ties") or []:
        out.append({"serving": f"Your {t['relation']} {t['name']} is in the military.", "deployed": f"Your {t['relation']} {t['name']} is a soldier in the war in {where or 'another country'}.",
                    "killed": f"Your {t['relation']} {t['name']} was killed as a soldier."}.get(t["status"], ""))
    d = state(world).get("no_go") if "diplomacy" in world else None
    if d and d["until"] > world.get("tick", 0):
        out.append("The town centre is closed off after a threat.")
    return " ".join(x for x in out if x) or None


# ── on the road ──────────────────────────────────────────────────────────

def _base(reason):
    return str(reason or "").split(":")[0]


def closed(world, reason):
    d = (world.get("diplomacy") or {}).get("no_go")
    if d and d["until"] > world.get("tick", 0) and _base(reason) in CENTRE:
        return "The police have closed off the town centre. You can't go there now."
    return None


def delay_minutes(world, reason):
    """One way, on top of the usual."""
    d, now = (world.get("diplomacy") or {}).get("protest"), world.get("tick", 0)
    return int(rules(world)["protest_delay_minutes"]) if d and d["start"] <= now < d["until"] and _base(reason) not in ("protest", "hospital", "jail") else 0


from core import scheduler as _scheduler                      # noqa: E402

_scheduler.register(OWNER, _go)
