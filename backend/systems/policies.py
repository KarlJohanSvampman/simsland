"""
systems/policies.py -- the policies in effect, and what they do.

The user (2026-12-28): "add the concept of current political policies in effect of various types ... subsidies ... deductions ... tariffs
... crackdowns ... taxes ... diplomatic policy ... I want to be able to edit the templates for policies" -- "each policy will have
approval ratings, one for each political inclination, so we can tell how it's viewed by people based on this".

definitions.json policy_templates (docs/policies.md), policy_rules. What the parties and the town do about them: systems/politics.py.
Taxes: systems/taxes.py. Visitors, threats, protests and war: systems/diplomacy.py.

    world["policies"] = [{"id", "since", "effect_at", "until", "by", "country"}]        passed; works from effect_at

    enact(world, id, by)         passed: news, what it conflicts with is gone      end(world, id, why)
    effects(world, kind)         [(policy, effect)] of those that work now
    view(c, world, id)           -100..100: the approval of what they lean to, weighed by how sure they are, and what's in it for them
    town(world, id)              the same over all who can vote
    price_factor / cost_factor / crime_factor     what shops, bills and crime (systems/market.py, economy.py, crime.py ...) ask for
    day(world)                   once a day: what has run out, the town's numbers move toward what the policies make of them
    heard(c, world, item)        somebody reads the news about one: how they feel about it
"""

DAY = 86400
RULES = {"stakes_points": 20, "stat_change_days": 60}
INDEX_START = {"average_salary_index": 1.0, "cost_of_living_index": 1.0, "health_cost_index": 1.0, "crime_solve_rate": 0.5, "education_quality": 0.7}


def _section(world, name):
    from systems.meters import section
    return section(world, name)


def rules(world=None):
    return {**RULES, **_section(world, "policy_rules")}


def templates(world=None):
    return {k: t for k, t in _section(world, "policy_templates").items() if isinstance(t, dict)}


def in_office(world):
    """Those that have been passed and still stand, whether they work yet or not."""
    if "policies" not in world:
        world["policies"] = [{"id": k, "since": world.get("tick", 0), "effect_at": world.get("tick", 0), "until": None, "by": None}
                             for k, t in templates(world).items() if t.get("in_effect_from_start")]
    known = templates(world)
    return [p for p in world["policies"] if p.get("id") in known]


def working(world):
    now = world.get("tick", 0)
    return [p for p in in_office(world) if p["effect_at"] <= now and not (p.get("until") and p["until"] <= now)]


def effects(world, kind):
    t = templates(world)
    return [(p, e) for p in working(world) for e in t[p["id"]].get("effects") or [] if isinstance(e, dict) and e.get("kind") == kind]


def total(world, kind, key="points"):
    return sum(float(e.get(key) or 0) for _, e in effects(world, kind))


def title(world, p):
    """p: a policy in office, a bill, or an id."""
    pid, country = (p, None) if isinstance(p, str) else (p.get("id") if "since" in p else p.get("policy_id"), p.get("country"))
    name = str((templates(world).get(pid) or {}).get("name") or str(pid).replace("_", " ").capitalize())
    return name.replace("{country}", country_name(world, country))


def country_name(world, country):
    return str(((rules(world).get("countries") or {}).get(country) or {}).get("name") or "another country")


# ── who it is for ───────────────────────────────────────────────────────

def _household(c, world):
    return (world.get("households") or {}).get((c or {}).get("household_id")) or {}


def _living(world, ids):
    chars = world.get("characters") or {}
    return [chars[i] for i in ids or [] if i in chars and chars[i].get("alive") is not False]


def children_of(c, world):
    """Their children under 18 at home."""
    from systems.child_care import _find_parents_for_child
    if (c.get("age") or 0) < 16:
        return []
    return [k for k in _living(world, _household(c, world).get("members")) if (k.get("age") or 99) < 18 and k is not c
            and any(p.get("id") == c.get("id") for p in _find_parents_for_child(k, world))]


def income(c):
    from systems.loans import annual_income
    return annual_income(c) if c.get("employed") else 0.0


def household_income(h, world):
    return sum(income(m) for m in _living(world, h.get("members")))


def fits(c, world, who):
    """All that is named must be so. Nothing named: everybody."""
    who = who or {}
    h, age = _household(c, world), c.get("age") or 0
    kids = children_of(c, world) if {"min_children", "max_children", "single_parent"} & set(who) else []
    size = len(_living(world, h.get("members")))
    parents = lambda: sum(1 for m in _living(world, h.get("members")) if (m.get("age") or 0) >= 18 and children_of(m, world))   # noqa: E731
    checks = {"min_children": lambda v: len(kids) >= v, "max_children": lambda v: len(kids) <= v,
              "min_household": lambda v: size >= v, "max_household": lambda v: size <= v,
              "single_parent": lambda v: bool(kids and parents() == 1) == bool(v),
              "income_below": lambda v: income(c) < v, "income_above": lambda v: income(c) > v,
              "household_income_below": lambda v: household_income(h, world) < v, "household_income_above": lambda v: household_income(h, world) > v,
              "age_from": lambda v: age >= v, "age_to": lambda v: age <= v, "employed": lambda v: bool(c.get("employed")) == bool(v),
              "veteran": lambda v: is_veteran(c) == bool(v), "industries": lambda v: industry_of(c, world) in v}
    return all(checks[k](v) for k, v in who.items() if k in checks and v is not None)


def is_veteran(c):
    return (c.get("military") or {}).get("status") == "veteran"


def industry_of(c, world):
    t = (_section(world, "job_templates").get(c.get("job_template_id") or "") or {}) if c.get("employed") else {}
    return str(t.get("industry") or "").lower()


def _household_fits(h, world, who):
    return not who or any(fits(c, world, who) for c in _living(world, h.get("members")) if (c.get("age") or 0) >= 18)


# ── what things cost ─────────────────────────────────────────────────

def imported(world, entry):
    if entry.get("imported") is not None:
        return bool(entry["imported"])
    return entry.get("category") in (rules(world).get("imported_categories") or [])


def price_factor(world, entry, tid=None):
    """What the policies and the sales tax make of a shop price. entry: {"category", ...}."""
    pct, cat = 0.0, entry.get("category")
    for _, e in effects(world, "price"):
        if (cat in (e.get("categories") or []) or (tid and tid in (e.get("items") or []))) and (not e.get("imported_only") or imported(world, entry)):
            pct += float(e.get("percent") or 0)
    from systems.taxes import sales_percent
    return max(0.1, (1 + pct / 100)) * (1 + sales_percent(world, cat) / 100)


def cost_factor(world, what, household=None):
    """what: rent, electricity, water, gasoline, internet, food, medical, school_bus, vehicle_tax, vehicle_tax_electric, illegal_drugs"""
    pct = sum(float(e.get("percent") or 0) for _, e in effects(world, "cost")
              if what in (e.get("of") or []) and (household is None or _household_fits(household, world, e.get("who"))))
    return max(0.0, 1 + pct / 100)


def crime_factor(world, of):
    """How likely crime tempts somebody, against usual. of: "any" (all of it), "drugs", "corruption",
    "desperate" (those who are hooked or broke)."""
    f = 1.0
    for _, e in effects(world, "crime"):
        if of in (e.get("of") or []):
            f *= max(0.0, 1 + float(e.get("recruit_percent") or 0) / 100)
    return f


# ── coming and going ────────────────────────────────────────────────────

def news(world, headline, summary, tags, sentiment="mixed", intensity=0.7, **more):
    tick = world.get("tick", 0)
    item = {"id": f"news_policy_{tick}_{len(world.setdefault('news', []))}_{abs(hash(headline)) % 9999}", "type": "policy", "headline": headline, "summary": summary,
            "sentiment": sentiment, "intensity": intensity, "tags": list(tags or []), "tick": tick, **more}
    world["news"].append(item)
    return item


def enact(world, pid, by=None, country=None):
    t = templates(world).get(pid)
    if not t or any(p["id"] == pid for p in in_office(world)):
        return None
    for other in [p for p in in_office(world) if p["id"] in (t.get("conflicts") or []) or pid in (templates(world)[p["id"]].get("conflicts") or [])]:
        end(world, other["id"], f"it doesn't go together with {title(world, {'since': 0, 'id': pid, 'country': country}).lower()}", quiet=True)
    now = world.get("tick", 0)
    p = {"id": pid, "since": now, "effect_at": now + int(t.get("takes_effect_ticks") or 0), "until": None, "by": by, "country": country}
    if t.get("duration_ticks"):
        p["until"] = p["effect_at"] + int(t["duration_ticks"])
    world["policies"].append(p)
    days = round((p["effect_at"] - now) / DAY)
    liked = town(world, pid)
    news(world, f"Decided: {title(world, p)}", str(t.get("description") or "").replace("{country}", country_name(world, country))
         + (f" It applies in {days} days." if days else " It applies from today."), t.get("tags"),
         "positive" if liked > 20 else "negative" if liked < -20 else "mixed", 0.75, policy=pid, about="decided")
    if p["effect_at"] <= now:
        _begins(world, p)
    return p


def end(world, pid, why=None, quiet=False):
    p = next((x for x in in_office(world) if x["id"] == pid), None)
    if not p:
        return None
    world["policies"].remove(p)
    from systems import diplomacy
    diplomacy.policy_ends(world, p, templates(world)[pid])
    if not quiet:
        news(world, f"No longer applies: {title(world, p)}", (why or "It has been voted down").rstrip(".") + ".", templates(world)[pid].get("tags"), policy=pid, about="ended")
    return p


def _begins(world, p):
    p["begun"] = True
    from systems import diplomacy
    diplomacy.policy_begins(world, p, templates(world)[p["id"]])


def day(world):
    now = world.get("tick", 0)
    for p in list(in_office(world)):
        if p.get("until") and p["until"] <= now:
            end(world, p["id"], "It was decided for a limited time")
        elif not p.get("begun") and p["effect_at"] <= now:
            _begins(world, p)
            if p["effect_at"] > p["since"]:
                t = templates(world)[p["id"]]
                news(world, f"From today: {title(world, p)}", str(t.get("description") or "").replace("{country}", country_name(world, p.get("country"))), t.get("tags"),
                     policy=p["id"], about="applies")
    _stats(world)
    _industries(world)


def _stats(world):
    """The town's numbers go toward what the policies make of them, a little a day, and back when a policy ends."""
    want, done = {}, world.setdefault("_policy_stats", {})
    for _, e in effects(world, "stat"):
        want[e.get("stat")] = want.get(e.get("stat"), 0.0) + float(e.get("change") or 0)
    env, cfg = world.setdefault("environment", {}), _section(world, "community_stats_config")
    for k in {*want, *done} - {None}:
        goal, (at, size) = want.get(k, 0.0), done.get(k) or (0.0, 0.0)
        size = max(size, abs(goal), abs(at))
        step = size / max(1, float(rules(world)["stat_change_days"]))
        move = max(-step, min(step, goal - at))
        if not move:
            if not goal:
                done.pop(k, None)
            continue
        c = cfg.get(k) or {}
        lo, hi = c.get("min", 0), c.get("max", 2)
        env[k] = round(max(lo, min(hi, float(env.get(k, c.get("value", INDEX_START.get(k, 0)))) + move)), 5)
        done[k] = [round(at + move, 6), size]


def industry_percent(world, industry):
    """What policies, company tax and visitors do to a line of business."""
    from systems.diplomacy import tourism
    from systems.taxes import company_percent, rules as tax_rules
    pct = sum(float(e.get("percent") or 0) for _, e in effects(world, "industry") if industry in (e.get("industries") or []))
    pct -= company_percent(world, industry) - float(tax_rules(world)["company_percent"])
    if industry in ("food_and_drink", "entertainment", "retail"):
        pct += (tourism(world) - 100) * (0.1 if industry == "retail" else 0.3)
    return pct


def _industries(world):
    """What a company is worth follows (systems/stock_market.py goes back to base_price)."""
    for s in (world.get("stocks") or {}).values():
        f, was = round(1 + industry_percent(world, s.get("sector")) / 100, 4), s.get("policy_factor", 1.0)
        if f != was and f > 0 and was > 0:
            s["base_price"] = round((s.get("base_price") or 0) * f / was, 2)
            s["price"] = round((s.get("price") or 0) * (1 + (f / was - 1) / 2), 2)
            s["policy_factor"] = f


# ── what they think of it ───────────────────────────────────────────────

def approval(world, pid):
    return {k: float(v) for k, v in ((templates(world).get(pid) or {}).get("approval") or {}).items()}


def stake(c, world, pid):
    """What's in it for them: above 0 when it's to their good. (points, why)"""
    n, why = 0.0, None
    for e in (templates(world).get(pid) or {}).get("effects") or []:
        kind = e.get("kind")
        if kind in ("deduction", "payment") and e.get("who") and fits(c, world, e["who"]):
            n, why = n + 1, "you'd get something out of it"
        elif kind == "income_tax" and c.get("employed") and fits(c, world, e.get("who")):
            up = float(e.get("points") or 0) > 0
            n, why = n + (-1 if up else 1), "you'd pay more" if up else "you'd pay less"
        elif kind == "cost" and "school_bus" in (e.get("of") or []) and children_of(c, world):
            n, why = n + 1, "your children ride that bus"
        elif kind == "war" and (is_veteran(c) or any(t.get("status") in ("serving", "deployed") for t in c.get("military_ties") or [])):
            n, why = n - (2 if not is_veteran(c) else 1), "you know what war does" if is_veteran(c) else "somebody close to you would have to go"
    return max(-2.0, min(2.0, n)) * float(rules(world)["stakes_points"]), why


def view(c, world, pid):
    from systems.politics_personal import active, of
    rate, conv = approval(world, pid), of(c, world)["conviction"]
    weights = {k: max(0.0, conv.get(k, 0)) for k in rate}
    if sum(weights.values()) <= 0:
        weights = {active(c, world): 1.0}
    base = sum(rate.get(k, 0) * w for k, w in weights.items()) / sum(weights.values())
    return round(max(-100.0, min(100.0, base + stake(c, world, pid)[0])), 1)


def voters(world):
    return [c for c in (world.get("characters") or {}).values() if (c.get("age") or 0) >= 18 and c.get("alive") is not False and not c.get("is_workplace_npc")]


def town(world, pid):
    v = [view(c, world, pid) for c in voters(world)]
    return round(sum(v) / len(v), 1) if v else 0.0


def in_words(v):
    return "strongly for" if v >= 60 else "for" if v >= 20 else "strongly against" if v <= -60 else "against" if v <= -20 else "in two minds about"


def strongest(c, world, n=2, least=35):
    """[(view, policy)] of those in office they feel most about."""
    got = sorted(((view(c, world, p["id"]), p) for p in in_office(world)), key=lambda x: -abs(x[0]))
    return [x for x in got if abs(x[0]) >= least][:n]


def prompt_line(c, world):
    got = strongest(c, world)
    return "Of what applies in the country now, you are " + " and ".join(f"{in_words(v)} \"{title(world, p)}\"" for v, p in got) + "." if got else None


def heard(c, world, item):
    """The news about a policy (news_habit.saw). War and soldiers: systems/diplomacy.py."""
    from systems import diplomacy
    diplomacy.heard(c, world, item)
    from systems.promises import campaigned
    campaigned(c, world, item)
    pid = (item or {}).get("policy")
    if not pid or pid not in templates(world) or (c.get("age") or 0) < 13:
        return
    v = view(c, world, pid) * (-1 if item.get("about") == "ended" else 1)
    if abs(v) < 20:
        return
    from brain.memory import store_memory
    from systems.meters import felt
    felt(c, world, "good_news" if v > 0 else "let_down", min(1.0, abs(v) / 100) * 0.5, f"in the news: {item.get('headline')}")
    why = stake(c, world, pid)[1]
    store_memory(c, f"I saw in the news: {item.get('headline')}. " + ("That's good" if v > 0 else "I don't like it") + (f" -- {why}." if why else "."),
                 importance=0.3 + abs(v) / 300, tags=["politics", "news"], tick=world.get("tick", 0), source="news")
