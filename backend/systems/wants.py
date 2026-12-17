"""
systems/wants.py -- what a character actually wants to buy, so a shopping trip buys THAT and nothing else.

Before: every shopping trip also picked something off the whole catalog with c["money"] as the budget -- Patrick, $35 in
his wallet and a $287 weekly house bill, came home with a $147 wetsuit he had no use for. Now a trip buys groceries,
and then at most a couple of things off the character's own want list, only if the money is really there.

  c["wants"]   [{what, why, source, essential, max_price, tick}] -- from
               - their intentions: cold -> warmer clothes; keeping up appearances -> clothes or toiletries; a craving
                 (systems/addictions.py) -> that substance;
               - themselves: ACTION want_to_buy | - | what (and why) -- a sim deciding they need something.
  buying       buy_wants(c, household, world): each want is matched to catalog entries by its words; the price has to
               fit what they can spend: wallet cash + bank, this month's household spending allowance left
               (systems/household_budget.py), and the want's own ceiling. A household behind on its bills, or one
               that agreed to be "tight", buys only essentials.
"""

import re

MAX_WANTS = 6
MAX_BUYS_PER_TRIP = 2
WANT_TTL_S = 14 * 86400
BOUGHT_FOR_S = 7 * 86400       # a want from an intention or craving isn't raised again this soon after buying for it
INTENTION_WANTS = {
    # intention type: (what, essential)
    "seek_warmer_clothes": ("warm jacket", True),
    "keep_up_with:appearance": ("clothes", False),
}
_STOP = {"a", "an", "the", "some", "new", "for", "my", "of", "to", "and", "pair", "set", "few", "i", "need", "want"}


def wants(c):
    return c.setdefault("wants", [])


def add_want(c, world, what, why="", source="self", essential=False, max_price=None):
    what = " ".join(str(what or "").split())[:60]
    if not what:
        return None
    for w in wants(c):
        if w["what"].lower() == what.lower():
            w["tick"] = world.get("tick", 0)
            return w
    w = {"what": what, "why": str(why or "")[:120], "source": source, "essential": bool(essential),
         "max_price": max_price, "tick": world.get("tick", 0)}
    wants(c).append(w)
    del c["wants"][:-MAX_WANTS]
    return w


def want_action(c, world, words):
    """ACTION want_to_buy: 'a new phone charger, mine broke'."""
    text = str(words or "").strip()
    if not text:
        return None
    parts = re.split(r"\s*(?:,| -- | because | since )\s*", text, maxsplit=1)
    what, why = parts[0], (parts[1] if len(parts) > 1 else "")
    if not is_a_thing(world, what):
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"\"{what[:60]}\" isn't something you can buy in a shop -- want_to_buy is for things.")
        return None
    w = add_want(c, world, what, why, source="self")
    if w:
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"You'll pick up {w['what']} next time you're out shopping.")
    return w


# Live (2026-12-08): Rebecca's wants held "need to get Anthony to help with dinner" -- a task given to want_to_buy.
_TASK = re.compile(r"^(?:i\s+)?(?:need|want|have|got|ought|should|must|to|get\s+\w+\s+to|make\s+\w+|ask|tell|talk|help|"
                   r"remind|go|call|visit|find\s+out|figure|clean|fix\s+things|spend|be\b)", re.I)


def is_a_thing(world, what):
    """Is this something to buy (rather than something to do)? A match in the shops' catalog says yes; otherwise it
    mustn't read as a task or name anyone."""
    what = str(what or "").strip()
    if not what:
        return False
    if matches(world, {"what": what}):
        return True
    if _TASK.match(what):
        return False
    names = set()
    for o in (world.get("characters") or {}).values():
        names |= {str(n).lower() for n in (o.get("first_name"), o.get("name")) if n}
    low = re.split(r"\s+for\s+", what.lower(), maxsplit=1)[0]        # "flowers for Anthony" is a thing
    return not any(n and re.search(rf"\b{re.escape(n)}\b", low) for n in names)


def refresh(c, world):
    """Wants from what they're going through right now; old ones fade."""
    tick = world.get("tick", 0)
    c["wants"] = [w for w in wants(c) if tick - (w.get("tick") or 0) < WANT_TTL_S]
    recent = {s for s, t in (c.get("_bought_for") or {}).items() if tick - t < BOUGHT_FOR_S}
    for i in c.get("active_intentions") or []:
        t = i.get("type")
        if t in INTENTION_WANTS and f"intention:{t}" not in recent:
            what, essential = INTENTION_WANTS[t]
            add_want(c, world, what, i.get("reason") or "", source=f"intention:{t}", essential=essential)
    try:
        from systems.addictions import craving
        tmpls = (world.get("definitions") or {}).get("addiction_templates") or {}
        for key, a in (c.get("addictions") or {}).items():
            if (tmpls.get(key) or {}).get("behavioural"):
                continue                                  # gambling, porn: nothing to buy
            if craving(c, key, world) >= 0.5 and f"craving:{key}" not in recent:
                add_want(c, world, a.get("item") or key.replace("_", " "), "you're craving it",
                         source=f"craving:{key}", essential=True)
    except Exception:                                     # noqa: BLE001
        pass
    return wants(c)


def _words(s):
    return set(re.findall(r"[a-z]+", str(s or "").lower())) - _STOP


def matches(world, want):
    """Catalog entries whose name or category share words with the want, best first."""
    catalog = (world.get("market") or {}).get("catalog") or {}
    ww = _words(want["what"])
    if not ww:
        return []
    out = []
    for tid, e in catalog.items():
        name = _words(e.get("name")) | _words(tid.replace("_", " "))
        score = len(ww & name) * 2 + (1 if ww & _words(e.get("category")) else 0)
        if score:
            out.append((score, {"id": tid, **e}))
    out.sort(key=lambda x: (-x[0], x[1].get("current_price", 0)))
    return [e for _, e in out[:8]]


def spendable(c, world):
    """What c can really spend on things right now: cash + bank, capped by the household's spending left this month."""
    from systems.personal_items import wallet_cash
    cash = float(wallet_cash(c) or 0)
    try:
        from systems import household_budget as HB
        acct = HB.bank_account(c)
        if acct:
            from systems.banking import get_balance
            cash += float(get_balance(world, *acct) or 0)
        h = HB.household_of(world, c)
        if h:
            b = HB.budget(world, h)
            allowance = HB.discretionary_monthly(world, h, b) * HB.TIERS.get(b["spending_tier"], (1.0,))[0]
            cash = min(cash, max(0.0, allowance - b["actuals"]["spent"]))
    except Exception:                                     # noqa: BLE001
        pass
    return round(cash, 2)


def essentials_only(c, world):
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    unpaid = [b for b in h.get("bills_due") or [] if not b.get("paid")]
    try:
        from systems import household_budget as HB
        tight = HB.budget(world, h)["spending_tier"] == "tight" if h else False
    except Exception:                                     # noqa: BLE001
        tight = False
    return bool(unpaid) or tight


def buy_wants(c, household, world, method="in_person"):
    """On a shopping trip: buy what they want, if they can afford it. Returns [(name, price)] bought."""
    from systems.procurement import purchase_from_catalog
    refresh(c, world)
    only_essential = essentials_only(c, world)
    bought = []
    for w in list(wants(c)):
        if len(bought) >= MAX_BUYS_PER_TRIP:
            break
        if only_essential and not w.get("essential"):
            continue
        budget = spendable(c, world)
        if w.get("max_price"):
            budget = min(budget, float(w["max_price"]))
        cands = [e for e in matches(world, w) if e.get("current_price", 0) <= budget]
        if not cands:
            continue
        entry = cands[0]
        if len(cands) > 1:
            try:
                from systems.choice import choose
                opts = [{"id": e["id"], "label": f"{e.get('name')} (${e['current_price']:.0f})", "_entry": e}
                        for e in cands]
                picked = choose(c, world, "item", opts, occasion=w["what"])
                entry = (picked or {}).get("_entry") or entry
            except Exception:                             # noqa: BLE001
                pass
        if purchase_from_catalog(c, household, world, entry["id"], method=method):
            bought.append((entry.get("name", entry["id"]), entry["current_price"]))
            if w.get("for_id"):                          # clothes for someone else (systems/clothing_size.py)
                got = next((i for i in reversed(c.get("inventory") or []) if i.get("template_id") == entry["id"]), None)
                if got is not None:
                    got["for_id"] = w["for_id"]
                    got["fit_size"] = w.get("fit_size")
            c["wants"] = [x for x in wants(c) if x is not w]
            c.setdefault("_bought_for", {})[w.get("source") or "self"] = world.get("tick", 0)
    return bought


def prompt_line(c, world):
    ws = refresh(c, world)
    return f"Things you mean to buy: {', '.join(w['what'] for w in ws)}." if ws else None
