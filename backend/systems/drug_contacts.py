"""
systems/drug_contacts.py -- where someone gets drugs besides Rico in the park (the user, 2026-12-15: "there should be
some darknet activities possible even, there they can order drugs also, apart from the dealers in the park or I guess
there could be contacts off-grid ... people that develop addictions ought to also find such contacts").

Three sources:
  Rico (venues.py's drug_dealer in Central Park, evenings): buying from him gets you his number.
  Off-map dealers (world["offmap_dealers"], made once): people who sell but never walk the map. You come to know one
    "through a friend of a friend" -- the more hooked you are, the sooner (hourly roll from addictions.py, by severity).
  The darknet market (systems/darknet.py): ensure_darknet_vendors() keeps a few standing drug listings from off-map
    vendors, so the market isn't empty when no character happens to deal. Delivered by mail, 12-48 h.

c["drug_contacts"] = [{"id", "name", "how", "tick"}]. Calling one (action call_dealer, by phone): pick what, pay cash,
and they hand it over within the hour (a delivery straight into the buyer's pocket).

A craving for something illegal shows in the context (_sec_drug_sources) with what they know of: their contacts, Rico,
the darknet -- or that they don't know anyone, and how they could find someone.
"""

import random
import uuid
from systems.build_up import builds, taste

ILLEGAL = {"cocaine": "bag_of_cocaine", "amphetamines": "amphetamine_pills", "ketamine": "ketamine_vial",
           "cannabis": "weed"}
MENU = [("weed", 20), ("cannabis_joint", 10), ("amphetamine_pills", 30), ("bag_of_cocaine", 80), ("ketamine_vial", 60),
        ("heroin", 90)]
FIRST = ["Marco", "Dee", "Sammy", "Kris", "Jonas", "Lena", "Viktor", "Tasha", "Benny", "Rae"]
NICK = ["Ghost", "Doc", "Slim", "Candy", "Fixer", "Lucky", "Junior", "Smiles"]
HOW = ["a friend of a friend gave you a number", "someone at a party wrote a number on your hand",
       "a guy at work said to text this number", "you got talking to someone outside the liquor store",
       "an old classmate still knows people"]
DARKNET_VENDORS = ["GreenLeafExpress", "NordicPharmacy", "WhiteRabbitSupply", "BlueDreamDirect"]
MIN_DARKNET_DRUG_LISTINGS = 4
HANDOVER_MINUTES = (20, 75)


def _rng(rng):
    return rng or random


def dealers(world, rng=None):
    """The off-map dealers, made once."""
    d = world.get("offmap_dealers")
    if d:
        return d
    r = _rng(rng)
    d = []
    for i in range(4):
        menu = r.sample(MENU, r.randint(2, 4))
        d.append({"id": f"dealer_off_{i}", "name": f"{r.choice(FIRST)} \"{r.choice(NICK)}\"",
                  "menu": [{"item_template": t, "price": round(p * r.uniform(0.8, 1.3))} for t, p in menu]})
    world["offmap_dealers"] = d
    return d


def _rico(world):
    try:
        from systems import venues as V
        for v in V.venues(world).values():
            if v.get("template") == "drug_dealer":
                s = V.spec(world, v)
                return {"id": f"venue:{v['id']}", "name": v.get("name") or "Rico",
                        "menu": [{"item_template": p.get("item_template"), "price": p.get("price")}
                                 for p in s.get("products") or []], "venue_id": v["id"]}
    except Exception:                                     # noqa: BLE001
        pass
    return None


def find(world, contact_id):
    if str(contact_id).startswith("venue:"):
        r = _rico(world)
        return r if r and r["id"] == contact_id else None
    return next((d for d in dealers(world) if d["id"] == contact_id), None)


def known(c):
    return c.get("drug_contacts") or []


def knows(c, contact_id):
    return any(k.get("id") == contact_id for k in known(c))


def learn(c, world, contact, how):
    """They now have this dealer's number."""
    if not contact or knows(c, contact["id"]):
        return False
    c.setdefault("drug_contacts", []).append({"id": contact["id"], "name": contact["name"], "how": how,
                                              "tick": world.get("tick", 0)})
    try:
        from brain.memory import store_memory
        store_memory(c, f"I have a number for {contact['name']}, who sells -- {how}.", importance=0.5,
                     tags=["drugs", "contact", "secret"], tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"You got a number for {contact['name']}, who sells -- {how}. You can call them (call_dealer).")
    return True


def on_bought_from_seller(c, world, v):
    """venues.py: bought from Rico -- 'here, call me next time'."""
    r = _rico(world)
    if r and r.get("venue_id") == v.get("id"):
        learn(c, world, r, "he gave you his number: 'call me next time'")


def _illegal_cravings(c, world):
    """[(key, severity)] of illegal habits."""
    out = []
    for key in ILLEGAL:
        e = (c.get("addictions") or {}).get(key)
        if e and (e.get("usages") or 0) > 0:
            out.append((key, int(e.get("severity") or 0)))
    return out


def maybe_find_contact(c, world, rng=None):
    """coping.py, when they have run out and need more: someone with an illegal habit and no way to get it asks around. The worse
    the craving, the sooner they find somebody."""
    habits = _illegal_cravings(c, world)
    if not habits or c.get("age", 30) < 13:
        return None
    off = [d for d in dealers(world) if not knows(c, d["id"])]
    if not off:
        return None
    worst = max(s for _, s in habits)
    have = len([k for k in known(c) if not str(k.get("id")).startswith("venue:")])
    p = {0: 0.05, 1: 0.25, 2: 0.45, 3: 0.6}.get(worst, 0.2) / (1 + have * 2)
    if not builds(c, "asks_around", p):
        return None
    d = taste(c, "dealer", off)
    learn(c, world, d, taste(c, "how", HOW))
    return d


def call(c, world, contact_id, what=None, rng=None):
    """call_dealer: order from a contact; they hand it over within the hour. Returns {"ok", "line", ...}."""
    r = _rng(rng)
    entry = next((k for k in known(c) if k.get("id") == contact_id or
                  str(k.get("name") or "").lower().startswith(str(contact_id or "").lower().strip('"') or "\0")), None)
    if not entry:
        return {"ok": False, "line": "You don't have a number for anyone like that."}
    dealer = find(world, entry["id"])
    if not dealer:
        return {"ok": False, "line": f"{entry['name']}'s number doesn't work anymore."}
    menu = dealer.get("menu") or []
    want = str(what or "").lower()
    for street, real in (("coke", "cocaine"), ("blow", "cocaine"), ("speed", "amphetamine"), ("pills", "amphetamine"),
                         ("pot", "weed"), ("grass", "weed"), ("smoke", "weed"), ("special k", "ketamine"),
                         ("smack", "heroin")):
        if street in want:
            want = real
    pick = next((m for m in menu if want and (want in m["item_template"] or m["item_template"].split("_")[-1] in want)),
                None)
    if not pick:
        habit = next((ILLEGAL[k] for k, _ in sorted(_illegal_cravings(c, world), key=lambda kv: -kv[1])), None)
        pick = next((m for m in menu if m["item_template"] == habit), None) or (menu[0] if menu else None)
    if not pick:
        return {"ok": False, "line": f"{entry['name']} has nothing right now."}
    from systems.policies import cost_factor             # a crackdown makes them dearer
    pick = dict(pick, price=round(float(pick["price"] or 0) * cost_factor(world, "illegal_drugs")))
    from systems.personal_items import wallet_cash, spend_cash
    if wallet_cash(c) < float(pick["price"]) or spend_cash(c, float(pick["price"])) is False:     # cash only
        return {"ok": False, "line": f"{entry['name']} wants ${pick['price']} cash up front -- you don't have it."}
    hh = (world.get("households") or {}).get(c.get("household_id"))
    minutes = r.randint(*HANDOVER_MINUTES)
    name = str(pick["item_template"]).replace("_", " ")
    if hh:
        world.setdefault("deliveries", []).append({
            "id": f"dlv_{uuid.uuid4().hex[:10]}", "household_id": hh["id"], "type": "item",
            "catalog_id": pick["item_template"], "arrival_tick": world.get("tick", 0) + minutes * 60,
            "status": "in_transit", "buyer_id": c["id"], "price": pick["price"], "handover_by": dealer["name"]})
        try:
            from systems.duties import arm_delivery
            arm_delivery(world, world["deliveries"][-1])
        except Exception:                                 # noqa: BLE001
            pass
    try:
        from systems.purchases import log
        log(world, c, "product", pick["item_template"], name, price=float(pick["price"]), provider=dealer["name"],
            how="dealer")
    except Exception:                                     # noqa: BLE001
        pass
    return {"ok": True, "item": pick["item_template"], "price": pick["price"], "minutes": minutes,
            "line": f"{entry['name']} says {minutes} minutes -- meet outside, ${pick['price']} for the {name}."}


def ensure_darknet_vendors(world, rng=None):
    """Keep a few drug listings from off-map vendors on the darknet board."""
    r = _rng(rng)
    listings = world.setdefault("darknet_listings", [])
    drugs = [l for l in listings if l.get("category") == "drugs"]
    for _ in range(max(0, MIN_DARKNET_DRUG_LISTINGS - len(drugs))):
        tpl, price = r.choice(MENU)
        vendor = r.choice(DARKNET_VENDORS)
        listings.append({"id": f"dl_{uuid.uuid4().hex[:8]}", "seller_id": f"offmap:{vendor}", "category": "drugs",
                         "posted_tick": world.get("tick", 0), "item_template_id": tpl,
                         "price": round(price * r.uniform(1.1, 1.6), 2),
                         "title": f"{tpl.replace('_', ' ').title()} -- stealth shipping ({vendor})"})


def search_hint(c, world, rng=None):
    """computer_search_web for drugs: what turns up."""
    ensure_darknet_vendors(world, rng)
    return "forum threads saying the darknet market ships discreetly, and that the park has someone in the evenings"


def context_lines(c, world):
    """For the prompt: someone with an illegal habit, what they know of to get more."""
    habits = _illegal_cravings(c, world)
    if not habits and not known(c):
        return []
    lines = []
    if known(c):
        lines.append("People you can call for drugs (call_dealer, detail = what): "
                     + "; ".join(f"{k['name']} ({k.get('how')})" for k in known(c)[-4:]))
    if habits:
        worst = max(habits, key=lambda kv: kv[1])
        try:
            from systems.addictions import craving
            crave = craving(c, worst[0], world)
        except Exception:                                 # noqa: BLE001
            crave = None
        if not known(c):
            lines.append(f"You don't know anyone who sells {worst[0]}. Rico hangs around Central Park in the evenings; "
                         f"the darknet market (browse_darknet_market) ships by mail; or ask someone who uses.")
        if crave:
            lines.append(f"You're craving {worst[0]}.")
    return lines
