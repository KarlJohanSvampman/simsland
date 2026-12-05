"""
systems/household_budget.py -- the household's monthly budget, agreed by its adults.

household["budget"]: income in and fixed costs out (read from what's real: job pay, the weekly bills, loan payments),
a monthly savings amount set aside first, a spending tier for everything else, money into stocks, kids' allowances,
and this month's actuals. It changes only when a formal suggestion about it passes (systems/formal_suggestions.py);
until then each household runs on a provisional one (savings 5% of income, "comfortable"), marked not agreed.

Savings are a JOINT household account (at the first adult's bank): on the 1st of each month each adult puts in their
share of the agreed amount in proportion to their income. The balance is divided into buckets -- an emergency buffer
and one per funded long-term plan (systems/life_plans.py); a plan's saved amount is its bucket.

Spending tiers -- tight / careful / comfortable / generous -- are in each adult's prompt, and every checkout
(personal_items.py::pay_from_wallet) counts against this month's discretionary allowance: past it, the spender is
told, and the month's overspend shows to the household.
"""

import random

from core import scheduler as _scheduler

OWNER = "household_budget"
WEEKS_PER_MONTH = 4.345
PROVISIONAL_SAVING = 0.05
EMERGENCY = "emergency"

TIERS = {
    # name: (share of discretionary money people are comfortable spending, what it means, in the prompt)
    "tight": (0.6, "every dollar counts: cheapest groceries, no takeout, treats need a reason, no impulse buys"),
    "careful": (0.85, "saving for something: mid-range goods, one treat a week, big buys talked over first"),
    "comfortable": (1.0, "a normal margin"),
    "generous": (1.3, "money to spare: better quality, more outings, a luxury now and then"),
}
TIER_ORDER = ("tight", "careful", "comfortable", "generous")


# ── who and how much ─────────────────────────────────────────────────────────────────────────────────────────────────

def household_of(world, c):
    return (world.get("households") or {}).get(c.get("household_id"))


def members(world, h):
    chars = world.get("characters") or {}
    return [chars[m] for m in h.get("members") or [] if m in chars]


def _age(c):
    return c.get("age") if isinstance(c.get("age"), (int, float)) else 30


def adults(world, h):
    return [c for c in members(world, h) if _age(c) >= 18 and c.get("alive", True) is not False]


def teens(world, h):
    return [c for c in members(world, h) if 13 <= _age(c) < 18]


def monthly_income(c):
    from systems.loans import annual_income
    try:
        return round(annual_income(c) / 12, 2)
    except Exception:                                     # noqa: BLE001
        return 0.0


def income_monthly(world, h):
    return round(sum(monthly_income(c) for c in adults(world, h)), 2)


def fixed_monthly(world, h):
    """Fixed costs a month, from the last weekly bill when there is one, else estimated the same way economy.py does."""
    bills = [b for b in h.get("bills_due") or [] if b.get("type") == "weekly" and b.get("breakdown")]
    out = {}
    if bills:
        bd = bills[-1]["breakdown"]
        for k, v in bd.items():
            if isinstance(v, (int, float)):
                out[k] = round(v * WEEKS_PER_MONTH, 2)
    else:
        from systems.housing import get_household_home, weekly_home_expenses
        home = get_household_home(h, world)
        col = (world.get("environment") or {}).get("cost_of_living_index", 1.0)
        out["housing"] = round((weekly_home_expenses(home) if home else 150) * col * WEEKS_PER_MONTH, 2)
        out["food"] = round(80 * max(1, len(h.get("members") or [])) * col * WEEKS_PER_MONTH, 2)
        loans = sum(l.get("monthly_payment", 0) for l in (h.get("loans") or {}).values() if l.get("balance", 0) > 0)
        if loans:
            out["loans"] = round(loans, 2)
    return out


def discretionary_monthly(world, h, b=None):
    b = b or budget(world, h)
    left = b["income_monthly"] - sum(b["fixed_monthly"].values()) - b["savings"]["monthly"] - b["investing"]["monthly"]
    return round(max(0.0, left), 2)


def _month(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year', 0):04d}-{cal.get('month', 1):02d}"


def budget(world, h):
    """The household's budget -- a provisional one if they've never agreed one. Income and fixed costs are refreshed
    from what's real every time it's read."""
    b = h.get("budget")
    if not b:
        inc = income_monthly(world, h)
        b = h["budget"] = {"agreed": False, "agreed_tick": None, "agreed_by": [], "suggestion_id": None,
                           "savings": {"monthly": round(inc * PROVISIONAL_SAVING / 10) * 10,
                                       "buckets": {EMERGENCY: 1.0}},
                           "investing": {"monthly": 0, "style": "cautious"},
                           "spending_tier": "comfortable", "allowances": {},
                           "actuals": {"month": _month(world), "spent": 0.0, "saved": 0.0, "over_by": 0.0}}
    b["income_monthly"] = income_monthly(world, h)
    b["fixed_monthly"] = fixed_monthly(world, h)
    if b.get("actuals", {}).get("month") != _month(world):
        b["actuals"] = {"month": _month(world), "spent": 0.0, "saved": 0.0, "over_by": 0.0}
    return b


def tier_of(world, c):
    h = household_of(world, c)
    return budget(world, h)["spending_tier"] if h else "comfortable"


# ── the joint savings account ─────────────────────────────────────────────────────────────────────────────────────────

def _bank_card(c):
    from systems.personal_items import get_item
    wallet = get_item(c, "wallet") or {}
    for it in wallet.get("items") or []:
        if it.get("object_type") == "bank_card":
            return it
    return None


def bank_account(c):
    """(bank_key, account_number) of c's own account, or None."""
    from systems.banking import BANK_NAME_TO_KEY
    card = _bank_card(c)
    if not card:
        return None
    key = BANK_NAME_TO_KEY.get(card.get("bank"))
    return (key, card.get("account_number")) if key else None


def savings_account(world, h, create=True):
    acct = h.get("savings_account")
    if acct:
        return acct["bank"], acct["number"]
    if not create:
        return None
    for c in adults(world, h):
        mine = bank_account(c)
        if mine:
            from systems.banking import open_account
            number = open_account(world, mine[0], h.get("id"), 0.0)
            h["savings_account"] = {"bank": mine[0], "number": number}
            return mine[0], number
    return None


def savings_balance(world, h):
    acct = savings_account(world, h, create=False)
    if not acct:
        return 0.0
    from systems.banking import get_balance
    return float(get_balance(world, *acct) or 0.0)


def buckets(world, h):
    """{bucket: dollars}: the savings balance divided between the emergency buffer and funded plans."""
    held = h.setdefault("savings_buckets", {EMERGENCY: 0.0})
    total = savings_balance(world, h)
    s = sum(held.values())
    if s > total + 0.01:                                  # money left the account some other way: shrink evenly
        f = total / s if s else 0
        for k in held:
            held[k] = round(held[k] * f, 2)
    elif total > s + 0.01:
        held[EMERGENCY] = round(held.get(EMERGENCY, 0) + total - s, 2)
    return held


def deposit_to_bucket(world, h, bucket, amount):
    acct = savings_account(world, h)
    if not acct or amount <= 0:
        return False
    from systems.banking import deposit
    if not deposit(world, acct[0], acct[1], amount):
        return False
    b = buckets(world, h)
    b[EMERGENCY] = round(b.get(EMERGENCY, 0) - amount, 2)      # buckets() just put it in emergency; move it
    b[bucket] = round(b.get(bucket, 0) + amount, 2)
    return True


def spend_from_bucket(world, h, bucket, amount):
    """Take `amount` out of a bucket (emergency tops up a shortfall). Returns what was taken."""
    acct = savings_account(world, h, create=False)
    if not acct:
        return 0.0
    b = buckets(world, h)
    have = b.get(bucket, 0) + b.get(EMERGENCY, 0)
    take = round(min(amount, have, savings_balance(world, h)), 2)
    if take <= 0:
        return 0.0
    from systems.banking import withdraw
    if not withdraw(world, acct[0], acct[1], take):
        return 0.0
    from_bucket = min(b.get(bucket, 0), take)
    b[bucket] = round(b.get(bucket, 0) - from_bucket, 2)
    b[EMERGENCY] = round(b.get(EMERGENCY, 0) - (take - from_bucket), 2)
    if b.get(bucket) == 0 and bucket != EMERGENCY:
        b.pop(bucket, None)
    return take


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def monthly_transfer(world, h, rng=None):
    """The 1st of the month: each adult puts in their share of the agreed saving (by income), divided into buckets; the
    agreed amount goes into stocks; a short month is noticed."""
    b = budget(world, h)
    want = float(b["savings"]["monthly"] or 0)
    ads = adults(world, h)
    if not ads or (want <= 0 and not b["investing"]["monthly"]):
        return 0.0
    incomes = {c["id"]: monthly_income(c) for c in ads}
    total_inc = sum(incomes.values()) or len(ads)
    from systems.banking import withdraw, get_balance
    saved = 0.0
    if want > 0 and savings_account(world, h):
        for c in ads:
            share = round(want * (incomes[c["id"]] / total_inc if sum(incomes.values()) else 1 / len(ads)), 2)
            acct = bank_account(c)
            if not acct or share <= 0:
                continue
            got = min(share, float(get_balance(world, *acct) or 0))
            if got > 0 and withdraw(world, acct[0], acct[1], got):
                fracs = b["savings"].get("buckets") or {EMERGENCY: 1.0}
                tot = sum(fracs.values()) or 1
                for bucket, f in fracs.items():
                    deposit_to_bucket(world, h, bucket, round(got * f / tot, 2))
                saved += got
            if got < share:
                _tell(c, f"You couldn't put your full share into the household savings this month "
                         f"(${got:.0f} of ${share:.0f}).")
    b["actuals"]["saved"] = round(saved, 2)
    short = want - saved
    if short > 1:
        h.setdefault("budget_history", []).append({"month": _month(world), "short": round(short, 2)})
        del h["budget_history"][:-12]
        for c in ads:
            _tell(c, f"The household saved ${saved:.0f} this month instead of the ${want:.0f} you agreed.")
    inv = float(b["investing"]["monthly"] or 0)
    if inv > 0:
        _invest(world, ads, incomes, total_inc, inv, b["investing"].get("style", "cautious"), rng or random.Random())
    from systems import life_plans
    life_plans.check_funding(world, h)
    return saved


def _invest(world, ads, incomes, total_inc, amount, style, rng):
    from systems.banking import withdraw, get_balance
    from systems.investments import buy_stock
    stocks = list((world.get("stocks") or {}).keys())
    if not stocks:
        return
    for c in ads:
        share = round(amount * (incomes[c["id"]] / total_inc if sum(incomes.values()) else 1 / len(ads)), 2)
        acct = bank_account(c)
        if not acct or share <= 0 or float(get_balance(world, *acct) or 0) < share:
            continue
        if withdraw(world, acct[0], acct[1], share):
            c["money"] = round((c.get("money") or 0) + share, 2)
            picks = stocks if style != "cautious" else sorted(stocks)[: max(1, len(stocks) // 3)]
            buy_stock(c, world, rng.choice(picks), share)


def note_spend(c, world, amount):
    """Every checkout (personal_items.py::pay_from_wallet): counted against the month's discretionary allowance."""
    h = household_of(world, c) if world else None
    if not h or amount <= 0 or _age(c) < 18:
        return
    b = budget(world, h)
    a = b["actuals"]
    allowance = discretionary_monthly(world, h, b) * TIERS.get(b["spending_tier"], TIERS["comfortable"])[0]
    before = a["spent"]
    a["spent"] = round(before + amount, 2)
    over = max(0.0, a["spent"] - allowance)
    if over > 0 and before <= allowance:
        _tell(c, f"That puts the household over this month's spending (${allowance:.0f}, "
                 f"{b['spending_tier']}).")
    a["over_by"] = round(over, 2)


def allowances_weekly(world, h):
    """Kids' pocket money, weekly, from the adults' own accounts."""
    b = budget(world, h)
    from systems.personal_items import add_cash
    from systems.banking import withdraw, get_balance
    chars = world.get("characters") or {}
    ads = adults(world, h)
    for kid_id, amount in (b.get("allowances") or {}).items():
        kid = chars.get(kid_id)
        if not kid or amount <= 0:
            continue
        for c in ads:
            acct = bank_account(c)
            if acct and float(get_balance(world, *acct) or 0) >= amount and withdraw(world, acct[0], acct[1], amount):
                add_cash(kid, amount)
                _tell(kid, f"You got your pocket money: ${amount:g}.")
                break


# ── what a vote can change ────────────────────────────────────────────────────────────────────────────────────────────

def _round10(x):
    return int(round(x / 10.0)) * 10


def budget_alternatives(world, h):
    """Standard alternatives for a vote on the budget itself."""
    b = budget(world, h)
    inc = b["income_monthly"]
    cur = b["savings"]["monthly"]
    out = [{"id": "keep", "label": f"Keep things as they are (save ${cur:.0f}/month, {b['spending_tier']})",
            "effects": {}}]
    for share, tier in ((0.10, "careful"), (0.18, "tight")):
        amt = _round10(inc * share)
        if amt > cur:
            out.append({"id": f"save_{amt}", "label": f"Save ${amt}/month and be {tier} with money",
                        "effects": {"savings_monthly": amt, "tier": tier}})
    if inc and discretionary_monthly(world, h, b) > inc * 0.25:
        out.append({"id": "invest", "label": f"Put ${_round10(inc * 0.05)}/month into stocks as well",
                    "effects": {"investing_monthly": _round10(inc * 0.05)}})
    return out


def plan_alternatives(world, h, plan):
    """Ways to fund a plan: save at two speeds, a loan when they'd get one, selling stock when they hold some, not now."""
    b = budget(world, h)
    est = (plan.get("estimate") or {}).get("total") or 0
    have = buckets(world, h).get(plan["id"], 0)
    need = max(0.0, est - have)
    inc = b["income_monthly"] or 1
    out = []
    for share, tier in ((0.08, "careful"), (0.16, "tight")):
        monthly = max(50, _round10(inc * share))
        months = max(1, int(-(-need // monthly))) if need else 0
        out.append({"id": f"save_{monthly}", "label": f"Save ${monthly}/month, be {tier}, ready in {months} months",
                    "effects": {"savings_monthly": max(b["savings"]["monthly"], monthly), "tier": tier,
                                "plan_funding": {"plan_id": plan["id"], "monthly": monthly}}})
    from systems.loans import max_loan_amount, _monthly_payment, UNSECURED_ANNUAL_RATE, UNSECURED_TERM_MONTHS
    ads = adults(world, h)
    if need and ads and max_loan_amount(ads, "unsecured") >= need:
        pay = _monthly_payment(need, UNSECURED_ANNUAL_RATE, UNSECURED_TERM_MONTHS)
        interest = pay * UNSECURED_TERM_MONTHS - need
        out.append({"id": "loan", "label": f"Take a ${need:.0f} loan now (${pay:.0f}/month for "
                                           f"{UNSECURED_TERM_MONTHS} months, ${interest:.0f} interest)",
                    "effects": {"loan": {"amount": round(need, 2), "plan_id": plan["id"]}}})
    stock_value = sum(_portfolio_value(world, c) for c in ads)
    if need and stock_value >= need * 0.5:
        amt = round(min(need, stock_value), 2)
        out.append({"id": "stocks", "label": f"Sell ${amt:.0f} of stock for it",
                    "effects": {"sell_stock": {"amount": amt, "plan_id": plan["id"]}}})
    out.append({"id": "none", "label": "Not now", "effects": {"plan_stage": "idea"}})
    return out


def _portfolio_value(world, c):
    try:
        from systems.investments import portfolio_value
        return float(portfolio_value(c, world) or 0)
    except Exception:                                     # noqa: BLE001
        return 0.0


def apply_effects(world, h, effects, suggestion=None):
    """A winning alternative: the budget changes, a plan gets its funding, a loan is applied for, stock is sold."""
    if not effects:
        return []
    b = budget(world, h)
    done = []
    if "savings_monthly" in effects:
        b["savings"]["monthly"] = float(effects["savings_monthly"])
        done.append(f"save ${effects['savings_monthly']:.0f} a month")
    if effects.get("tier") in TIERS:
        b["spending_tier"] = effects["tier"]
        done.append(f"be {effects['tier']} with money")
    if "investing_monthly" in effects:
        b["investing"]["monthly"] = float(effects["investing_monthly"])
        done.append(f"put ${effects['investing_monthly']:.0f} a month into stocks")
    if "allowances" in effects:
        b["allowances"] = dict(effects["allowances"])
    pf = effects.get("plan_funding")
    if pf:
        fr = b["savings"].setdefault("buckets", {EMERGENCY: 1.0})
        monthly = max(1.0, b["savings"]["monthly"])
        fr[pf["plan_id"]] = round(min(1.0, pf["monthly"] / monthly), 3)
        rest = max(0.0, 1.0 - sum(v for k, v in fr.items() if k != EMERGENCY))
        fr[EMERGENCY] = round(rest, 3)
    loan = effects.get("loan")
    if loan:
        got = take_plan_loan(world, h, loan["amount"], loan.get("plan_id"))
        done.append(f"take a ${loan['amount']:.0f} loan" if got else "apply for a loan (refused)")
    sale = effects.get("sell_stock")
    if sale:
        got = sell_for_plan(world, h, sale["amount"], sale.get("plan_id"))
        done.append(f"sell ${got:.0f} of stock")
    if suggestion is not None and any(k in effects for k in ("savings_monthly", "tier", "investing_monthly")):
        b.update(agreed=True, agreed_tick=world.get("tick", 0), agreed_by=list(suggestion.get("voters") or []),
                 suggestion_id=suggestion.get("id"))
    return done


def take_plan_loan(world, h, amount, plan_id=None):
    ads = [c for c in adults(world, h) if bank_account(c)]
    if not ads:
        return None
    from systems.loans import take_loan
    bank, number = bank_account(ads[0])
    loan = take_loan(world, ads, bank, "unsecured", amount, bank, number)
    if not loan:
        return None
    loan["purpose"] = plan_id
    from systems.banking import withdraw
    if plan_id and withdraw(world, bank, number, amount):
        deposit_to_bucket(world, h, plan_id, amount)
    return loan


def sell_for_plan(world, h, amount, plan_id=None):
    from systems.investments import sell_stock
    raised = 0.0
    for c in adults(world, h):
        for ticker in list((c.get("portfolio") or {}).keys()):
            if raised >= amount:
                break
            got = float(sell_stock(c, world, ticker) or 0)
            if got > 0:
                c["money"] = round(max(0.0, (c.get("money") or 0) - got), 2)
                raised += got
    if raised and plan_id:
        deposit_to_bucket(world, h, plan_id, round(raised, 2))
    return round(raised, 2)


# ── the prompt ───────────────────────────────────────────────────────────────────────────────────────────────────────

def prompt_lines(c, world):
    h = household_of(world, c)
    if not h:
        return []
    b = budget(world, h)
    tier = b["spending_tier"]
    if _age(c) < 13:
        return []
    if _age(c) < 18:
        return [f"At home money is {tier} right now ({TIERS[tier][1]})."]
    agreed = "agreed" if b.get("agreed") else "not agreed yet -- nobody has suggested a budget"
    line = (f"Household budget ({agreed}): save ${b['savings']['monthly']:.0f} a month, spending {tier} "
            f"({TIERS[tier][1]}). Income about ${b['income_monthly']:.0f}/month, fixed costs about "
            f"${sum(b['fixed_monthly'].values()):.0f}, ${savings_balance(world, h):.0f} saved.")
    a = b["actuals"]
    if a.get("over_by"):
        line += f" This month you're ${a['over_by']:.0f} over the spending budget."
    return [line]


# ── the clock ────────────────────────────────────────────────────────────────────────────────────────────────────────

def daily(world, entry=None):
    cal = world.get("calendar") or {}
    for h in (world.get("households") or {}).values():
        try:
            budget(world, h)
            if cal.get("day") == 1:
                monthly_transfer(world, h)
            if str(cal.get("weekday", "")).lower() == "sunday":
                allowances_weekly(world, h)
        except Exception as exc:                          # noqa: BLE001
            print(f"[household_budget] {h.get('id')}: {exc!r}")


_scheduler.register_daily(OWNER, daily, at=5 * 60)
