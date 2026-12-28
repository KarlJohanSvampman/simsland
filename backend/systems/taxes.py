"""
systems/taxes.py -- income tax by income and group, company tax, sales tax, and the return that is due on 15 April.

definitions.json tax_rules: the rates without any policy. Policies (systems/policies.py) add to them: income_tax, company_tax, sales_tax,
deduction, payment, late_tax.

    monthly(c, world)        what an employed character owes for the month (systems/government_debt.py takes it)
    c["tax_year"] = {"year", "income", "paid"}, c["tax_last"]: last year's, waiting for the return
    declare(c, world)        the return: deductions off last year's income, what was paid too much comes back
    late(c, world)           not sent in on time: no deductions, and a charge
    day(c, world)            once a day in the last week before the deadline: they sit down and do it, if nothing more important is on
"""

import random

OWNER = "tax_return"
RULES = {"income_brackets": [{"up_to": None, "percent": 8.5}], "groups": [], "company_percent": 21, "company_profit_percent": 4, "sales_percent": 0,
         "no_sales_tax": [], "vehicle_a_year": {}, "school_bus_a_week": 0, "late_percent": 5, "late_least": 50}


def rules(world=None):
    from systems.meters import section
    return {**RULES, **section(world, "tax_rules")}


def points_for(c, world):
    from systems.policies import effects, fits
    r = sum(float(g.get("points") or 0) for g in rules(world)["groups"] if fits(c, world, g.get("who")))
    return r + sum(float(e.get("points") or 0) for _, e in effects(world, "income_tax") if fits(c, world, e.get("who")))


def on_income(world, income, points=0.0):
    """A year's tax: each part of the income at its bracket's percent, points more or less on all brackets that pay anything."""
    tax, floor = 0.0, 0.0
    for b in rules(world)["income_brackets"]:
        top = b.get("up_to")
        part = max(0.0, (income if top is None else min(income, top)) - floor)
        pct = float(b.get("percent") or 0)
        tax += part * max(0.0, pct + points if pct else 0.0) / 100
        if top is None or income <= top:
            break
        floor = top
    return tax


def rate_of(c, world):
    """Percent of their income, all in all."""
    from systems.policies import income
    i = income(c)
    return round(100 * on_income(world, i, points_for(c, world)) / i, 1) if i else 0.0


def deductions(c, world):
    """[(policy title, amount)] they can take off their income."""
    from systems.policies import children_of, effects, fits, title
    return [(title(world, p), float(e.get("amount") or 0) + float(e.get("per_child") or 0) * len(children_of(c, world)))
            for p, e in effects(world, "deduction") if fits(c, world, e.get("who"))]


def monthly(c, world):
    from systems.policies import income
    i = income(c)
    owed = round(on_income(world, i, points_for(c, world)) / 12, 2)
    cal = world.get("calendar") or {}
    year = (cal.get("year") or 0) - (1 if cal.get("month") == 1 else 0)             # taken on the first, for the month before
    y = c.get("tax_year")
    if not y or y.get("year") != year:
        if y and y.get("income"):
            c["tax_last"] = y
        y = c["tax_year"] = {"year": year, "income": 0.0, "paid": 0.0}
    y["income"], y["paid"] = round(y["income"] + i / 12, 2), round(y["paid"] + owed, 2)
    return owed


def _last_year(c, world):
    """What the return is about: the year before this one."""
    year = ((world.get("calendar") or {}).get("year") or 0) - 1
    return next((y for y in (c.get("tax_last"), c.get("tax_year")) if y and y.get("year") == year), None)


def declare(c, world):
    """{"income", "off": [...], "back"}"""
    from systems.expectations import satisfy_expectation
    satisfy_expectation(c, "file_taxes", world)
    y = _last_year(c, world)
    if y and y.get("declared"):
        return None
    off, back = deductions(c, world), 0.0
    if y:
        pts = points_for(c, world)
        back = round(min(y["paid"], max(0.0, on_income(world, y["income"], pts) - on_income(world, max(0.0, y["income"] - sum(a for _, a in off)), pts))), 2)
        y["declared"] = world.get("tick", 0)
    if back:
        _to(c, world, back)
        g = world.setdefault("government", {})
        g["treasury"] = round((g.get("treasury") or 0) - back, 2)
    from brain.memory import store_memory
    what = f" with a deduction for {' and '.join(t.lower().replace('deduction for ', '') for t, _ in off)}" if off and back else ""
    store_memory(c, f"I sent in my tax return{what}." + (f" I get ${back:,.0f} back." if back else " Nothing to get back this year."), importance=0.45, tags=["money", "tax"],
                 tick=world.get("tick", 0), source="internal")
    if back:
        from systems.meters import felt
        felt(c, world, "good_news", 0.4, f"${back:,.0f} back on the taxes")
    done = c["tax_return"] = {"tick": world.get("tick", 0), "year": (y or {}).get("year"), "income": (y or {}).get("income", 0), "off": [list(x) for x in off], "back": back}
    return done


def _to(c, world, amount):
    h = (world.get("households") or {}).get(c.get("household_id"))
    if h is not None:
        h["wealth"] = round((h.get("wealth") or 0) + amount, 2)
    else:
        from systems.personal_items import add_cash
        add_cash(c, amount)


def late(c, world):
    from systems.policies import total
    y, r = _last_year(c, world), rules(world)
    if not y or y.get("declared"):
        return 0.0
    y["declared"] = world.get("tick", 0)
    fee = round(max(float(r["late_least"]), y["paid"] * float(r["late_percent"]) / 100) * (1 + total(world, "late_tax", "percent") / 100), 2)
    c["government_debt"] = round((c.get("government_debt") or 0) + fee, 2)
    from brain.memory import store_memory
    store_memory(c, f"I didn't send in my tax return in time: ${fee:,.0f} extra to pay, and no deductions.", importance=0.6, tags=["money", "tax"], tick=world.get("tick", 0),
                 source="internal")
    return fee


# ── companies, shops, cars, buses ────────────────────────────────────────

def company_percent(world, industry=None):
    from systems.policies import effects
    more = sum(float(e.get("points") or 0) for _, e in effects(world, "company_tax") if not e.get("industries") or industry in e["industries"])
    return max(0.0, float(rules(world)["company_percent"]) + more)


def companies_month(world):
    """What the companies pay in a month: so much of what they are worth is a year's profit."""
    profit = float(rules(world)["company_profit_percent"]) / 100 / 12
    return round(sum((s.get("price") or 0) * (s.get("num_shares") or 0) * profit * company_percent(world, s.get("sector")) / 100 for s in (world.get("stocks") or {}).values()), 2)


def sales_percent(world, category=None):
    from systems.policies import effects
    r = rules(world)
    base = 0.0 if category in (r["no_sales_tax"] or []) else float(r["sales_percent"])
    return max(0.0, base + sum(float(e.get("points") or 0) for _, e in effects(world, "sales_tax") if not e.get("categories") or category in e["categories"]))


def vehicles_week(world, household):
    from systems.policies import cost_factor
    from systems.vehicles import household_vehicles
    kinds, out = rules(world)["vehicle_a_year"], 0.0
    from systems.meters import section
    for p in household_vehicles(world, household.get("id")):
        v = (section(world, "prop_templates").get(p.get("template")) or {}).get("vehicle") or {}
        out += float(kinds.get(v.get("vehicle_class")) or 0) / 52 * cost_factor(world, "vehicle_tax_electric" if v.get("fuel") == "electric" else "vehicle_tax", household)
    return round(out, 2)


def school_bus_week(world, household):
    from systems.policies import _living, cost_factor
    kids = [c for c in _living(world, household.get("members")) if (c.get("age") or 99) < 18 and c.get("current_school")]
    return round(len(kids) * float(rules(world)["school_bus_a_week"]) * cost_factor(world, "school_bus", household), 2)


def payments(c, world):
    """What policies pay out to them each month."""
    from systems.policies import effects, fits, title
    got = [(title(world, p), float(e.get("monthly") or 0)) for p, e in effects(world, "payment") if fits(c, world, e.get("who"))]
    n = round(sum(a for _, a in got), 2)
    if n:
        _to(c, world, n)
    return n


# ── doing it ────────────────────────────────────────────────────────────

def due(c, world):
    nd = (c.get("expectations") or {}).get("file_taxes") or {}
    now = world.get("tick", 0)
    return bool(nd) and not nd.get("satisfied_this_period") and nd.get("status") != "missed" and (nd.get("window_start_tick") or now + 1) <= now < (nd.get("window_end_tick") or 0)


def day(c, world):
    if (c.get("age") or 0) < 16 or c.get("alive") is False or not due(c, world) or (c.get("activity") or {}).get("type") == "file_taxes":
        return
    from systems.hobby_time import _free
    if _free(c, world):
        from systems import action_router as AR
        was, c["activity"] = c.get("activity"), None
        AR._route_computer(c, world, {"type": "file_taxes"}, "file_taxes")
        if (c.get("activity") or {}).get("type") == "file_taxes":
            return
        c["activity"] = c.get("activity") or was
    from core import scheduler
    if ((world.get("calendar") or {}).get("hour") or 0) < 21:
        scheduler.schedule_in(world, f"{OWNER}:{c['id']}", "today", random.randint(1200, 2400))


def finished(data, world):
    if (data or {}).get("activity_type") == "file_taxes":
        c = (world.get("characters") or {}).get(data.get("character_id"))
        if c:
            declare(c, world)


from core import scheduler as _scheduler, spread as _spread   # noqa: E402
from core.event_bus import subscribe as _subscribe            # noqa: E402

_scheduler.register_daily(OWNER, _spread.daily(OWNER, day, hours=(15, 20)), at=0)
_subscribe("activity_finished", finished)
