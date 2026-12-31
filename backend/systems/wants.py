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

# The shopping list (the user, 2026-12-31: "lets add a shopping list to each character so they can put things on it and get it all at once
# later"). c["wants"] was a hidden list of six, two bought a trip, and what they went without never got on it: Viktor looked for a
# toothbrush 127 times. Now what is missing goes on the list (systems/item_fetch.py), they stop looking for it, and a trip or an online
# order takes everything on it they can pay for -- a grown-up's trip the children's lists too. What sends them out: due().
MAX_WANTS = 20
MAX_BUYS_PER_TRIP = 20
WAIT_S = 2 * 3600              # something needed every day: more may join the list first
WAIT_OTHER_S = 3 * 86400       # the rest can wait ...
ENOUGH = 4                     # ... or until there is this much to get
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


def add_want(c, world, what, why="", source="self", essential=False, max_price=None, item=None):
    what = " ".join(str(what or "").split())[:60]
    if not what:
        return None
    for w in wants(c):
        if w["what"].lower() == what.lower():
            w["tick"] = world.get("tick", 0)
            return w
    w = {"what": what, "why": str(why or "")[:120], "source": source, "essential": bool(essential),
         "max_price": max_price, "tick": world.get("tick", 0), "since": world.get("tick", 0)}
    if item:
        w["item"] = item                                  # exactly this one from the shops, no choosing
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


def listed(c, item):
    """It's on their shopping list: no use looking for it."""
    return any(w.get("item") == item for w in c.get("wants") or [])


def got(c, items):
    """They have it now: off the list."""
    items = set(items or [])
    before = len(c.get("wants") or [])
    if before:
        c["wants"] = [w for w in c["wants"] if w.get("item") not in items]
    return before - len(c.get("wants") or [])


def _children(c, world):
    from systems.purchases import minor
    chars = world.get("characters") or {}
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    return [chars[m] for m in hh.get("members") or [] if m in chars and m != c.get("id") and minor(chars[m])]


def due(c, world):
    """Is there reason to go to the shops for the list: something needed every day that has been on it a while, enough things, or something
    that has waited for days -- and the money for it."""
    from systems.purchases import minor
    if minor(c):
        return False
    tick, only_essential = world.get("tick", 0), essentials_only(c, world)
    todo = [w for x in [c] + _children(c, world) for w in x.get("wants") or [] if w.get("essential") or not only_essential]
    age = lambda w: tick - (w.get("since") or w.get("tick") or 0)        # noqa: E731
    if not (any(w.get("essential") and age(w) >= WAIT_S for w in todo) or len(todo) >= ENOUGH or any(age(w) >= WAIT_OTHER_S for w in todo)):
        return False
    money = spendable(c, world)
    return any(e.get("current_price", 0) <= money for w in todo for e in matches(world, w)[:1])


def _words(s):
    return set(re.findall(r"[a-z]+", str(s or "").lower())) - _STOP


def matches(world, want):
    """Catalog entries whose name or category share words with the want, best first."""
    catalog = (world.get("market") or {}).get("catalog") or {}
    if want.get("item") in catalog:
        return [{"id": want["item"], **catalog[want["item"]]}]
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
    """Everything on their list they can afford (what is needed first), and on the children's. Returns [(name, price)] bought."""
    from systems.procurement import purchase_from_catalog
    refresh(c, world)
    only_essential = essentials_only(c, world)
    bought = []
    todo = [(c, w) for w in wants(c)] + ([(k, w) for k in _children(c, world) for w in wants(k)] if method == "in_person" else [])
    for whose, w in sorted(todo, key=lambda x: not x[1].get("essential")):
        if w not in wants(whose):
            continue                                      # got with something else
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
            whose["wants"] = [x for x in wants(whose) if x is not w]
            if method == "in_person" and w.get("item"):
                _bring_home(c, whose, household, world, entry["id"])
            whose.setdefault("_bought_for", {})[w.get("source") or "self"] = world.get("tick", 0)
    return bought


def _bring_home(c, whose, household, world, item_id):
    """A thing for the house, or for a child, is put where such things are kept: whoever it's for finds it there."""
    from systems.item_fetch import HOUSEHOLD_THINGS
    shared = item_id in HOUSEHOLD_THINGS
    if whose is c and not shared:
        return
    it = next((i for i in reversed(c.get("inventory") or []) if i.get("template_id") == item_id), None)
    if it is None:
        return
    from systems.home_stock import COMMON, PERSONAL, keep_loose, put_away
    rooms = next((x[-1] for x in COMMON + PERSONAL if x[0] == item_id), ("bedroom", "living_room"))
    it["owner_id"], it["household_id"] = (None if shared else whose["id"]), household.get("id")
    if shared:
        it["shared"] = True
        for m in household.get("members") or []:
            got((world.get("characters") or {}).get(m) or {}, [item_id])
    c["inventory"] = [i for i in c["inventory"] if i is not it]
    if not put_away(world, household, it, rooms) and not keep_loose(world, household, it, rooms):
        c["inventory"].append(it)


def view(c, world):
    """For the Purchases tab."""
    return [{"what": w["what"], "why": w.get("why"), "needed": bool(w.get("essential")), "since": w.get("since") or w.get("tick")}
            for w in c.get("wants") or []]


def prompt_line(c, world):
    ws = refresh(c, world)
    if not ws:
        return None
    from systems.purchases import minor
    how = ("A grown-up at home gets it when they go shopping." if minor(c) else
           "You get it all on your next trip to the shops, or order it: computer_order_item | shopping list.")
    without = [w["what"] for w in ws if w.get("item")]
    return (f"On your shopping list: {', '.join(w['what'] for w in ws)}. {how}"
            + (f" You don't have {' or '.join(without)} until then: no use looking for it." if without else ""))
