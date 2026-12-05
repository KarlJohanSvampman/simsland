"""
systems/trades.py -- characters trading possessions, money, treats, favors and information with each other.

ACTION propose_trade | someone | the deal in your own words. The words are turned into terms (llm/trade_terms.py)
against what each side really has: what the proposer GIVES and what they want to GET, each a mix of

  money     handed over when they agree
  item      a thing one of them carries, handed over when they agree
  treat     one pays for both to go and do something together -- a service or product at a place in town
            (systems/venues.py) or an outing off the map (dinner at a restaurant, a film, coffee, drinks)
  favor     one does something for the other, together -- "help you paint the fence"
  info      one tells the other what they know about someone (or something) -- their own memories of it

The other side sees the offer (context_builder.py::_build_proposal_context) and answers with ACTION respond_trade:
accept, decline, or their own counter in words -- a counter is a new offer the other way round (up to MAX_ROUNDS).

When they agree, money, things and information change hands at once. A treat or a favor becomes an appointment in BOTH
calendars (systems/dated_plans.py, activity "trade_appointment") -- at the time they named, or the first time both are
free. When it comes round (systems/scheduling.py's block start): for a treat, the one paying pays for both and both
go -- walking into the place in town (no charge at the door), or off the map together for the outing; for a favor,
the one doing it is told to go and do it, with the other. While it runs, the sweep notes whether they were together;
when it's over, a favor done counts as a favor returned (systems/favors.py) and is remembered, one not done is a
broken promise -- trust drops and the other has a grievance.
"""

import random

from core import scheduler as _scheduler

OWNER = "trades"
SWEEP_S = 30
MAX_ROUNDS = 4
TOGETHER_TILES = 6
DEFAULT_FAVOR_MIN = 60
SLOT_DAYS = 4
DAY_START, DAY_END = 9 * 60, 22 * 60
PRICE_BOTH = 2                       # a treat is for both of them

# Outings off the map someone can treat another to: (id, label, price each, minutes, off-grid reason, min age)
OUTINGS = [
    ("dinner", "dinner at a restaurant", 40, 90, "outing", 0),
    ("lunch", "lunch at a diner", 18, 60, "cafe", 0),
    ("coffee", "coffee and cake at a cafe", 8, 45, "cafe", 0),
    ("movie", "a film at the movie theater", 15, 150, "leisure", 0),
    ("drinks", "drinks at a bar", 25, 90, "outing", 21),
    ("club", "a night out at a club", 30, 180, "outing", 21),
    ("spa", "a spa afternoon", 120, 150, "leisure", 18),
]


# ── what there is to trade ────────────────────────────────────────────────────────────────────────────────────────────

def _age(c):
    return c.get("age") if isinstance(c.get("age"), (int, float)) else 30


def treat_options(world, a, b):
    """Treats both a and b are old enough for: [{id, label, price, minutes, reason|venue_id+what}]."""
    out = []
    for oid, label, price, minutes, reason, min_age in OUTINGS:
        if _age(a) >= min_age and _age(b) >= min_age:
            out.append({"id": f"out:{oid}", "label": label, "price": price, "minutes": minutes, "reason": reason})
    try:
        from systems import venues as V
        for v in V.venues(world).values():
            s = V.spec(world, v)
            if v.get("kind") == "mobile" or (v.get("kind") == "lot" and not v.get("tenant")):
                continue
            if not (V.allowed(a, s) and V.allowed(b, s)):
                continue
            for kind, entry, label, price in V.offerings(world, v):
                if price <= 0 or not (V.allowed(a, s, entry) and V.allowed(b, s, entry)):
                    continue
                key = entry.get("id") or entry.get("item_template")
                out.append({"id": f"venue:{v['id']}:{key}", "label": f"{label} at {v['name']}", "price": price,
                            "minutes": entry.get("duration_minutes") or s.get("avg_visit_minutes") or 15,
                            "venue_id": v["id"], "what": label})
    except Exception as exc:                              # noqa: BLE001
        print(f"[trades] venue treats: {exc!r}")
    return out


def _items(c):
    return [{"id": i["id"], "name": i.get("name") or str(i.get("template_id", "thing")).replace("_", " ")}
            for i in (c.get("inventory") or []) if isinstance(i, dict) and i.get("id")
            and i.get("object_type") not in ("wallet", "bank_card", "credit_card")]


def _cash(c):
    from systems.personal_items import wallet_cash
    try:
        return float(wallet_cash(c) or 0)
    except Exception:                                     # noqa: BLE001
        return 0.0


def _people(world, a, b):
    chars = world.get("characters") or {}
    ids = (set((a.get("relationships") or {})) | set((b.get("relationships") or {}))) - {a["id"], b["id"]}
    return [{"id": i, "name": chars[i].get("name")} for i in sorted(ids) if i in chars][:20]


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


# ── words -> terms ────────────────────────────────────────────────────────────────────────────────────────────────────

def terms_from_words(giver, taker, world, text):
    """The deal in giver's words, as checked terms -- or None if it can't be made into one."""
    treats = treat_options(world, giver, taker)
    req = {"giver": {"id": giver["id"], "name": giver.get("name"), "cash": _cash(giver), "items": _items(giver)},
           "taker": {"id": taker["id"], "name": taker.get("name"), "cash": _cash(taker), "items": _items(taker)},
           "treats": treats, "people": _people(world, giver, taker), "text": str(text)[:400]}
    from llm.trade_terms import generate_trade_terms
    from llm.llm_gate import run_llm_call
    raw = run_llm_call(generate_trade_terms(req))
    return check_terms(world, giver, taker, raw, treats)


def _entry(world, e, side, treats):
    """One term, checked and filled in (owner side: the one who gives it). None if it doesn't hold up."""
    if not isinstance(e, dict):
        return None
    kind = e.get("kind")
    if kind == "money":
        try:
            amount = round(float(e.get("amount")), 2)
        except (TypeError, ValueError):
            return None
        return {"kind": "money", "amount": amount} if amount > 0 else None
    if kind == "item":
        from systems.personal_items import get_item_by_id
        it = get_item_by_id(side, e.get("item_id"))
        if not it:
            return None
        return {"kind": "item", "item_id": it["id"], "name": it.get("name") or str(it.get("template_id"))}
    if kind == "treat":
        t = next((t for t in treats if t["id"] == e.get("treat_id")), None)
        return {"kind": "treat", **t, "treat_id": t["id"]} if t else None
    if kind == "favor":
        what = str(e.get("what") or "").strip()
        if not what:
            return None
        try:
            minutes = int(e.get("minutes") or DEFAULT_FAVOR_MIN)
        except (TypeError, ValueError):
            minutes = DEFAULT_FAVOR_MIN
        return {"kind": "favor", "what": what[:120], "minutes": max(15, min(240, minutes))}
    if kind == "info":
        about = e.get("about_id")
        about = about if about in (world.get("characters") or {}) else None
        topic = str(e.get("topic") or "").strip()[:120]
        if not about and not topic:
            return None
        return {"kind": "info", "about_id": about, "topic": topic}
    return None


def check_terms(world, giver, taker, raw, treats=None):
    if not isinstance(raw, dict):
        return None
    treats = treats if treats is not None else treat_options(world, giver, taker)
    give = [x for x in (_entry(world, e, giver, treats) for e in raw.get("give") or []) if x]
    get = [x for x in (_entry(world, e, taker, treats) for e in raw.get("get") or []) if x]
    if not give and not get:
        return None
    return {"give": give, "get": get, "when": raw.get("when") if isinstance(raw.get("when"), dict) else None,
            "summary": str(raw.get("summary") or "").strip()[:160]}


def describe(world, entries, viewer=None):
    """'$50, the bike, dinner at a restaurant (paying for both), what they know about Daniel'"""
    chars = world.get("characters") or {}
    out = []
    for e in entries:
        k = e["kind"]
        if k == "money":
            out.append(f"${e['amount']:g}")
        elif k == "item":
            out.append(f"the {e['name']}")
        elif k == "treat":
            out.append(f"{e['label']} together (paying for both)")
        elif k == "favor":
            out.append(f"a favor: {e['what']}")
        elif k == "info":
            who = (chars.get(e.get("about_id")) or {}).get("name")
            out.append(f"what they know about {who}" + (f" ({e['topic']})" if e.get("topic") else "") if who
                       else f"what they know about {e['topic']}")
    return ", ".join(out) or "nothing"


def needs_appointment(terms):
    return any(e["kind"] in ("treat", "favor") for e in terms["give"] + terms["get"])


# ── proposing and answering ───────────────────────────────────────────────────────────────────────────────────────────

def propose_trade(c, world, target, text, round_no=0, terms=None):
    terms = terms or terms_from_words(c, target, world, text)
    if not terms:
        _tell(c, f"You couldn't put that to {target.get('name', 'them')} as a deal -- say plainly what you'd give and "
                 f"what you want for it.")
        return None
    from systems.proposals import propose
    summary = terms["summary"] or f"{describe(world, terms['give'])} for {describe(world, terms['get'])}"
    p = propose(c, [target], "trade", f"trade: {summary}", {"terms": terms, "text": str(text)[:400],
                                                             "round": round_no}, world)
    _tell(c, f"You offered {target.get('name', 'them')}: {describe(world, terms['give'])} -- for "
             f"{describe(world, terms['get'])}.")
    return p


def offer_note(world, p, viewer):
    chars = world.get("characters") or {}
    who = (chars.get(p.get("proposer_id")) or {}).get("name", "Someone")
    terms = (p.get("params") or {}).get("terms") or {}
    when = terms.get("when") or {}
    when_txt = f" ({when.get('day', '')} {when.get('time', '')})".rstrip() if when else ""
    sched = " -- an appointment you'd both keep" + when_txt if needs_appointment(terms) else ""
    return (f"{who} offers you a deal: they give {describe(world, terms.get('give') or [])}, and want "
            f"{describe(world, terms.get('get') or [])} from you{sched}. Answer with respond_trade: accept, decline, "
            f"or say what you'd want instead.")


def respond_trade(c, world, proposal_id, response):
    p = (world.get("proposals") or {}).get(proposal_id)
    if not p or p.get("kind") != "trade" or p.get("status") != "open":
        _tell(c, "There's no open offer like that.")
        return None
    from systems.proposals import respond
    words = str(response or "").strip()
    low = words.lower()
    if not low or low.startswith(("accept", "yes", "deal", "ok", "sure", "agree")):
        return respond(c, world, proposal_id, "accept")
    if low.startswith(("decline", "no", "refuse", "pass", "not interested")):
        return respond(c, world, proposal_id, "decline")
    # a counter: their own offer back
    proposer = (world.get("characters") or {}).get(p["proposer_id"])
    rnd = (p.get("params") or {}).get("round", 0) + 1
    p["countered"] = True
    respond(c, world, proposal_id, "decline")
    if not proposer or rnd >= MAX_ROUNDS:
        _tell(c, "You've gone back and forth enough -- no deal.")
        return None
    return propose_trade(c, world, proposer, words, round_no=rnd)


# ── when they agree ───────────────────────────────────────────────────────────────────────────────────────────────────

def _pay(payer, payee, world, amount):
    from systems.proposals import _pay_character
    return _pay_character(payer, payee, world, amount)


def _can_cover(c, entries):
    money = sum(e["amount"] for e in entries if e["kind"] == "money")
    return _cash(c) >= money or money == 0


def finalize(proposal, world):
    """proposals.py::_maybe_resolve, kind "trade": on accept, settle what changes hands now; book the rest."""
    taker_id = proposal["recipients"][0]
    if proposal["responses"].get(taker_id) != "accept":
        return None
    chars = world.get("characters") or {}
    giver, taker = chars.get(proposal["proposer_id"]), chars.get(taker_id)
    terms = (proposal.get("params") or {}).get("terms")
    if not giver or not taker or not terms:
        return None
    from systems.personal_items import get_item_by_id
    missing = [e for side, es in ((giver, terms["give"]), (taker, terms["get"])) for e in es
               if e["kind"] == "item" and not get_item_by_id(side, e["item_id"])]
    if missing or not _can_cover(giver, terms["give"]) or not _can_cover(taker, terms["get"]):
        for c in (giver, taker):
            _tell(c, "The deal fell through -- one of you couldn't hand over what was agreed.")
        proposal["trade_failed"] = True
        return None
    trade = {"id": f"tr_{proposal['id'][:8]}", "giver": giver["id"], "taker": taker["id"],
             "terms": terms, "tick": world.get("tick", 0), "appointments": []}
    for src, dst, entries in ((giver, taker, terms["give"]), (taker, giver, terms["get"])):
        for e in entries:
            if e["kind"] == "money":
                _pay(src, dst, world, e["amount"])
            elif e["kind"] == "item":
                _hand_over(src, dst, world, e["item_id"])
            elif e["kind"] == "info":
                e["shared"] = share_info(src, dst, world, e)
            else:
                appt = book(world, trade, src, dst, e)
                if appt:
                    trade["appointments"].append(appt)
                else:
                    for c in (src, dst):
                        _tell(c, f"You couldn't find a time you're both free for {_label(e)} -- it's still owed.")
    world.setdefault("trades", {})[trade["id"]] = trade
    _remember(world, giver, taker, terms)
    return trade


def _label(e):
    return e.get("label") if e["kind"] == "treat" else e.get("what")


def _hand_over(src, dst, world, item_id):
    from systems.personal_items import get_item_by_id, remove_item, add_item, record_item_history
    it = get_item_by_id(src, item_id)
    if not it:
        return False
    remove_item(src, item_id)
    it["owner_id"], it["location"] = dst["id"], "pocket"
    try:
        record_item_history(it, world, "traded", by=src["id"], from_owner=src["id"], to_owner=dst["id"])
    except Exception:                                     # noqa: BLE001
        pass
    add_item(dst, it)
    return True


def _remember(world, giver, taker, terms):
    try:
        from brain.memory import store_memory
        tick = world.get("tick", 0)
        g, t = describe(world, terms["give"]), describe(world, terms["get"])
        store_memory(giver, f"I made a deal with {taker.get('name')}: {g} for {t}.", importance=0.45,
                     tags=["trade"], people=[taker["id"]], tick=tick, source="internal")
        store_memory(taker, f"I made a deal with {giver.get('name')}: {t} for {g}.", importance=0.45,
                     tags=["trade"], people=[giver["id"]], tick=tick, source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def share_info(src, dst, world, e):
    """src tells dst what they know about the person (or topic): their own most telling memory of it, taken in as
    news about that person (systems/learned_about.py). Returns what was told, or None if they had nothing."""
    about, topic = e.get("about_id"), str(e.get("topic") or "").lower()
    words = [w for w in topic.split() if len(w) > 3]
    best, best_score = None, 0.0
    for m in src.get("memories") or []:
        if not isinstance(m, dict) or not m.get("text"):
            continue
        txt = str(m["text"]).lower()
        score = 0.0
        if about and about in (m.get("people") or []):
            score += 2
        score += sum(1 for w in words if w in txt)
        if not score:
            continue
        score += (m.get("importance") or 0) + (0.5 if set(m.get("tags") or []) & {"learned_about", "rumour", "secret"} else 0)
        if score > best_score:
            best, best_score = m, score
    chars = world.get("characters") or {}
    if not best:
        _tell(dst, f"{src.get('name')} had nothing much to tell you after all.")
        return None
    told = str(best["text"])
    if about:
        rel = (dst.get("relationships") or {}).get(src["id"]) or {}
        believe = max(0.4, min(0.95, 0.6 + (rel.get("trust", 0) or 0) / 200))
        try:
            from systems.learned_about import learned_about
            learned_about(dst, world, about, told, f"{src.get('name')} told me (part of a deal)", believe=believe)
        except Exception as exc:                          # noqa: BLE001
            print(f"[trades] info: {exc!r}")
    else:
        try:
            from brain.memory import store_memory
            store_memory(dst, f"{src.get('name')} told me: {told}", importance=0.45, tags=["trade", "told"],
                         people=[src["id"]], tick=world.get("tick", 0), source="internal")
        except Exception:                                 # noqa: BLE001
            pass
    who = (chars.get(about) or {}).get("name")
    _tell(dst, f"{src.get('name')} told you" + (f" about {who}" if who else "") + f": {told}")
    _tell(src, f"You told {dst.get('name')} what you know" + (f" about {who}" if who else "") + ".")
    return told


# ── appointments ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _date_for(world, day):
    from systems import dated_plans as DP
    from datetime import timedelta
    t = DP.today(world)
    d = str(day or "").lower().strip()
    if d in ("", "today", "tonight"):
        return t.isoformat()
    if d == "tomorrow":
        return (t + timedelta(days=1)).isoformat()
    if d in DP.WEEKDAYS:
        ahead = (DP.WEEKDAYS.index(d) - t.weekday()) % 7
        return (t + timedelta(days=ahead)).isoformat()
    return None


def _open_window(world, e):
    """(earliest, latest) minutes the treat's place is open, else the ordinary day."""
    if e["kind"] == "treat" and e.get("venue_id"):
        from systems import venues as V
        v = V.get(world, e["venue_id"])
        hours = (V.spec(world, v) or {}).get("opening_hours") if v else None
        if hours and hours.get("close", 24) > hours.get("open", 0):
            return max(DAY_START, hours["open"] * 60), min(DAY_END, hours["close"] * 60)
    if e["kind"] == "treat" and e.get("reason") == "outing":
        return 17 * 60, 23 * 60                           # dinners, drinks and nights out are in the evening
    return DAY_START, DAY_END


def find_time(world, a, b, minutes, e=None, when=None):
    """(date_key, start minutes) for both a and b: the time they named if both are free then, else the first time both
    are, in the next SLOT_DAYS days."""
    from systems import dated_plans as DP
    from datetime import timedelta
    lo, hi = _open_window(world, e or {"kind": "favor"})
    now = DP.now_minutes(world) + 60
    if when:
        date = _date_for(world, when.get("day"))
        start = DP.minutes_of(when.get("time"))
        if date and start is not None and (date > DP.today_key(world) or start >= now - 60):
            if DP.is_free(a, world, date, start, start + minutes) and DP.is_free(b, world, date, start, start + minutes):
                return date, start
    t = DP.today(world)
    for i in range(SLOT_DAYS):
        date = (t + timedelta(days=i)).isoformat()
        earliest = max(lo, now) if i == 0 else lo
        start = earliest
        while start is not None and start + minutes <= hi:
            start = DP.free_slot(a, world, date, start, hi, minutes)
            if start is None:
                break
            if DP.is_free(b, world, date, start, start + minutes):
                return date, start
            start += DP.STEP_MIN
    return None


def book(world, trade, payer, other, e):
    """A treat or a favor, booked in both calendars."""
    from systems import dated_plans as DP
    minutes = int(e.get("minutes") or DEFAULT_FAVOR_MIN)
    slot = find_time(world, payer, other, minutes, e, trade["terms"].get("when"))
    if not slot:
        return None
    date, start = slot
    appt = {"id": f"ap_{random.randrange(16 ** 8):08x}", "trade_id": trade["id"], "kind": e["kind"], "entry": e,
            "by": payer["id"], "for": other["id"], "date": date, "start": DP.hhmm(start),
            "end": DP.hhmm(start + minutes), "state": "booked", "together": False}
    for c, partner in ((payer, other), (other, payer)):
        if e["kind"] == "treat":
            label = (f"Treating {partner.get('name')} to {e['label']}" if c is payer
                     else f"{payer.get('name')} is treating you to {e['label']}")
        else:
            label = (f"Favor for {partner.get('name')}: {e['what']}" if c is payer
                     else f"{payer.get('name')} is doing you a favor: {e['what']}")
        DP.add(c, world, {"date": date, "start": appt["start"], "end": appt["end"], "activity": "trade_appointment",
                          "label": label, "source": "trade", "appointment_id": appt["id"], "with_id": partner["id"]})
        _tell(c, f"In your calendar: {label}, {date} at {appt['start']}.")
    world.setdefault("trade_appointments", {})[appt["id"]] = appt
    return appt


def on_appointment(c, world, block):
    """systems/scheduling.py: c's trade appointment block has started."""
    appt = (world.get("trade_appointments") or {}).get(block.get("appointment_id"))
    if not appt or appt["state"] in ("done", "broken"):
        return None
    chars = world.get("characters") or {}
    payer, other = chars.get(appt["by"]), chars.get(appt["for"])
    if not payer or not other:
        return None
    appt["state"] = "running"
    e = appt["entry"]
    partner = other if c is payer else payer
    if appt["kind"] == "favor":
        if c is payer:
            from brain.intentions import add_intention
            add_intention(c, {"type": "do_favor", "target_id": other["id"], "category": "social", "priority": 62,
                              "reason": f"You promised {other.get('name')} a favor, now ({appt['start']}-{appt['end']}): "
                                        f"{e['what']}. Go and do it with them.", "source": "trade"})
        else:
            _tell(c, f"{payer.get('name')} is supposed to be doing you a favor now: {e['what']}.")
        return appt
    # a treat: the one paying pays for both, once
    if not appt.get("paid"):
        price = float(e.get("price") or 0) * PRICE_BOTH
        from systems.personal_items import pay_from_wallet
        if price and not pay_from_wallet(payer, world, price):
            appt["state"] = "broken"
            appt["why"] = "couldn't pay"
            for x in (payer, other):
                _tell(x, f"The treat ({e['label']}) is off -- {payer.get('name')} couldn't pay for it.")
            return appt
        appt["paid"] = price
        if e.get("venue_id"):
            from systems import venues as V
            v = V.get(world, e["venue_id"])
            if v:
                v["takings"] = round((v.get("takings") or 0) + price, 2)
    _go(c, world, appt, partner)
    return appt


def _go(c, world, appt, partner):
    e = appt["entry"]
    if e.get("venue_id"):
        c["_treat_paid"] = {"venue": e["venue_id"], "what": e.get("what"), "appointment": appt["id"]}
        from systems.venues import route_visit
        if route_visit(c, world, {"type": "visit_place", "target": e["venue_id"], "what": e.get("what")}):
            appt.setdefault("went", []).append(c["id"])
    else:
        from systems.offgrid import send_offgrid
        if send_offgrid(c, world, e.get("reason") or "outing", int(e.get("minutes") or 60)):
            c["off_grid_with"] = partner["id"]
            appt.setdefault("went", []).append(c["id"])
    _tell(c, f"Off to {e['label']} with {partner.get('name')}.")


def _together(world, a, b):
    if a.get("conversation") and a.get("conversation") == b.get("conversation"):
        return True
    if a.get("off_grid") and b.get("off_grid") and (a.get("off_grid_with") == b["id"] or b.get("off_grid_with") == a["id"]):
        return True
    iv_a, iv_b = a.get("inside_venue") or {}, b.get("inside_venue") or {}
    if iv_a and iv_a.get("id") == iv_b.get("id"):
        return True
    if a.get("building_id") and a.get("building_id") == b.get("building_id"):
        return True
    if a.get("x") is None or b.get("x") is None:
        return False
    return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) <= TOGETHER_TILES


def _end_minutes(appt):
    from systems import dated_plans as DP
    return DP.minutes_of(appt["end"])


def sweep(world, entry=None):
    from systems import dated_plans as DP
    appts = world.get("trade_appointments") or {}
    if not appts:
        return
    chars = world.get("characters") or {}
    today, now = DP.today_key(world), DP.now_minutes(world)
    for appt in list(appts.values()):
        if appt["state"] in ("done", "broken"):
            if appt["date"] < today:
                appts.pop(appt["id"], None)
            continue
        payer, other = chars.get(appt["by"]), chars.get(appt["for"])
        if not payer or not other:
            continue
        running = appt["date"] == today and DP.minutes_of(appt["start"]) <= now < _end_minutes(appt)
        if running and _together(world, payer, other):
            appt["together"] = True
        over = appt["date"] < today or (appt["date"] == today and now >= _end_minutes(appt))
        if over:
            close(world, appt, payer, other)


def close(world, appt, payer, other):
    """It's over: a favor done (they were together for it) or a treat both went to is a promise kept."""
    kept = appt["together"] or (appt["kind"] == "treat" and appt.get("paid") and len(appt.get("went") or []) >= 2)
    appt["state"] = "done" if kept else "broken"
    e = appt["entry"]
    label = _label(e)
    tick = world.get("tick", 0)
    try:
        from brain.memory import store_memory
        if kept:
            verb = "treated me to" if appt["kind"] == "treat" else "did me a favor:"
            store_memory(other, f"{payer.get('name')} {verb} {label}.", importance=0.45, tags=["trade", "kept"],
                         people=[payer["id"]], tick=tick, source="internal")
        else:
            store_memory(other, f"{payer.get('name')} never came through on {label}, like they promised.",
                         importance=0.55, tags=["trade", "broken_promise"], people=[payer["id"]], tick=tick,
                         source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    from brain.relationships import ensure_relationship
    rel = ensure_relationship(other, payer["id"])
    if kept:
        rel["trust"] = min(100, (rel.get("trust", 0) or 0) + 2)
        rel["friendship"] = min(100, (rel.get("friendship", 0) or 0) + (3 if appt["kind"] == "treat" else 2))
        if appt["kind"] == "favor":
            try:
                from systems.favors import _record_granted
                _record_granted(payer, other, world, f"favor: {label}")     # other owes payer one now
            except Exception:                             # noqa: BLE001
                pass
    else:
        rel["trust"] = max(-100, (rel.get("trust", 0) or 0) - 6)
        try:
            from systems.grievances import add_grievance
            add_grievance(other, payer["id"], "broke_promise", world, details=f"didn't keep their promise: {label}")
        except Exception:                                 # noqa: BLE001
            pass
    from brain.intentions import remove_intention
    remove_intention(payer, "do_favor")
    for c in (payer, other):
        c.pop("_treat_paid", None)
        c.pop("off_grid_with", None)
    return kept


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=7)
