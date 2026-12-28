"""
systems/insurance_market.py -- insurers as companies with their own terms; claims; shopping around; sales calls (the user,
2026-12-15: "file for insurance which should give them a % back based on what insurance deal and company, with a certain
probability they don't pay at all or only half of what was agreed (these percentages should be stated under the company
profile if they are listed as an insurance company)"; "have people call to want to sell this if they are willing to change
provider"; "something they can find online ... list all companies and their offers and let them choose").

Premiums were already real: a household's insurance subscription (systems/subscriptions.py, weekly_cost) goes on its
weekly bill with rent and food (systems/economy.py).

Company terms -- definitions company_templates[<insurer>]["insurance_terms"] (the company profile), defaults below:
    claim_pay_pct   share of the loss the policy pays (up to the policy's payout_max, less the deductible)
    deny_pct        chance a claim is turned down outright
    half_pct        chance they pay only half of what was agreed
    deductible      dollars off every paid claim
    sales_per_week  how often they cold-call a household that isn't theirs

  offers(world, category)             every insurer's policies in a category, with premium, cover and terms
  claim(world, c, loss, what, ref)    file a claim on the household's home policy; returns the claim record
  sales_day                           once a day: whom an insurer calls, some time in office hours -- a household with someone else's policy -- they
                                      switch if it's a better deal for them (price, cover, how their claims went)
"""

import random
import uuid

from core import scheduler

DEFAULT_TERMS = {"claim_pay_pct": 0.8, "deny_pct": 0.1, "half_pct": 0.15, "deductible": 50, "sales_per_week": 0.5}
OWNER = "insurance_sales"
DECIDE_AT = 8 * 3600                  # who gets a sales call today is decided once, on weekdays
OFFICE_HOURS = (9 * 3600, 17 * 3600)  # ... and it comes at a random time in these
CLAIMS_KEPT = 50


def _defs(world):
    return world.get("definitions") or {}


def terms(world, company_id):
    t = dict(DEFAULT_TERMS)
    t.update(((_defs(world).get("company_templates") or {}).get(company_id) or {}).get("insurance_terms") or {})
    return t


def company_name(world, company_id):
    return ((_defs(world).get("company_templates") or {}).get(company_id) or {}).get("name") or \
        str(company_id or "the insurer").replace("_", " ").title()


def offers(world, category="insurance_home"):
    out = []
    for sid, st in (_defs(world).get("service_templates") or {}).items():
        if st.get("category") != category:
            continue
        cid = st.get("provider_company_id")
        out.append({"service_id": sid, "name": st.get("name") or sid, "company_id": cid,
                    "company": company_name(world, cid), "weekly_cost": st.get("weekly_cost", 0),
                    "payout_max": st.get("payout_max"), "terms": terms(world, cid)})
    return sorted(out, key=lambda o: o["weekly_cost"])


def describe_offers(world, category="insurance_home", current=None):
    kind = category.replace("insurance_", "").replace("_", " ")
    lines = []
    for o in offers(world, category):
        t = o["terms"]
        mine = " (your current policy)" if current and o["service_id"] == current else ""
        lines.append(f"- {o['name']} from {o['company']}{mine}: ${o['weekly_cost']}/week, covers up to "
                     f"${o['payout_max']:,}, pays {round(t['claim_pay_pct'] * 100)}% of a loss less a ${t['deductible']} "
                     f"deductible; turns down {round(t['deny_pct'] * 100)}% of claims and pays half on "
                     f"{round(t['half_pct'] * 100)}% (service_id {o['service_id']})")
    return f"{kind.capitalize()} insurance on offer:\n" + "\n".join(lines) if lines else f"No {kind} insurance on offer."


# ── claims ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def claim(world, c, loss, what, ref=None, category="insurance_home", rng=random):
    """A claim on the household's policy for `loss` dollars. Returns the claim record (also kept on the household and
    the character): {"id", "tick", "company", "loss", "agreed", "paid", "outcome": "paid" | "half" | "denied" | "no_policy"}."""
    from systems.subscriptions import household_subscription
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    sub = household_subscription(hh, category)
    rec = {"id": f"claim_{uuid.uuid4().hex[:6]}", "tick": world.get("tick", 0), "by": c["id"], "what": what,
           "ref": ref, "loss": round(float(loss or 0), 2), "category": category}
    if not sub:
        rec.update(outcome="no_policy", paid=0, agreed=0, company=None)
    else:
        t = terms(world, sub.get("provider_company_id"))
        cap = sub.get("payout_max") or 0
        agreed = max(0.0, min(cap, rec["loss"] * t["claim_pay_pct"]) - t["deductible"])
        r = rng.random()
        outcome = "denied" if r < t["deny_pct"] else "half" if r < t["deny_pct"] + t["half_pct"] else "paid"
        paid = 0.0 if outcome == "denied" else agreed / 2 if outcome == "half" else agreed
        if agreed <= 0:
            outcome, paid = "below_deductible", 0.0
        hh["wealth"] = round(hh.get("wealth", 0) + paid, 2)
        rec.update(outcome=outcome, agreed=round(agreed, 2), paid=round(paid, 2),
                   company=company_name(world, sub.get("provider_company_id")),
                   company_id=sub.get("provider_company_id"), policy=sub.get("service_id"))
    hh.setdefault("insurance_claims", []).append(rec)
    del hh["insurance_claims"][:-CLAIMS_KEPT]
    c.setdefault("insurance_claims", []).append(rec)
    del c["insurance_claims"][:-CLAIMS_KEPT]
    say = {"paid": f"paid out ${rec['paid']:.0f}", "half": f"paid only half: ${rec['paid']:.0f} of ${rec['agreed']:.0f}",
           "denied": "turned the claim down", "no_policy": "nothing -- no policy",
           "below_deductible": "nothing -- under the deductible"}[rec["outcome"]]
    try:
        from brain.memory import store_memory
        store_memory(c, f"Insurance claim for {what}" + (f" with {rec['company']}" if rec.get("company") else "")
                     + f": {say}.", importance=0.5 if rec["outcome"] in ("denied", "half") else 0.35,
                     tags=["insurance", "claim", rec["outcome"]], tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    if rec["outcome"] in ("denied", "half") and rec.get("company_id"):
        grudges = hh.setdefault("insurer_grudges", {})     # makes a switch likelier when someone calls
        grudges[rec["company_id"]] = grudges.get(rec["company_id"], 0) + (2 if rec["outcome"] == "denied" else 1)
    return rec


# ── sales calls ──────────────────────────────────────────────────────────────────────────────────────────────────────

FRUGAL = {"frugal", "practical", "rational"}
LOYAL = {"loyal", "conforming", "conformist", "indecisive", "passive"}
SKEPTIC = {"suspicious", "distrustful", "cynical", "paranoid"}


def would_switch(world, c, hh, current, offer, rng=random):
    """Is this offer better for them? Cheaper, more cover, a better claims record -- weighed by who they are, and how
    their claims went with the current insurer."""
    t = {str(x).lower() for x in c.get("traits") or []}
    cur_t = terms(world, current.get("provider_company_id"))
    new_t = offer["terms"]
    save = (current.get("weekly_cost", 0) - offer["weekly_cost"]) / max(1.0, current.get("weekly_cost", 1))
    cover = ((offer.get("payout_max") or 0) - (current.get("payout_max") or 0)) / max(1.0, current.get("payout_max") or 1)
    trust = (cur_t["deny_pct"] + cur_t["half_pct"]) - (new_t["deny_pct"] + new_t["half_pct"])
    grudge = (hh.get("insurer_grudges") or {}).get(current.get("provider_company_id"), 0)
    score = save * (2.0 if t & FRUGAL else 1.0) + 0.5 * cover + 1.5 * trust + 0.25 * grudge
    score -= 0.15 * len(t & LOYAL) + 0.1 * len(t & SKEPTIC)
    return score > 0.1 and rng.random() < min(0.9, 0.3 + score)


def _adult(world, hh):
    chars = world.get("characters") or {}
    ad = [chars[m] for m in hh.get("members") or [] if m in chars and float(chars[m].get("age") or 0) >= 18
          and chars[m].get("alive") is not False]
    return random.choice(ad) if ad else None


def sales_call(world, hh, offer, rng=random):
    """An insurer's salesperson rings an adult of the household. Returns what happened."""
    c = _adult(world, hh)
    if not c:
        return None
    from systems.subscriptions import household_subscription, subscribe_household
    current = household_subscription(hh, "insurance_home")
    if not current or current.get("service_id") == offer["service_id"]:
        return None
    from systems.personal_items import get_phone, phone_is_usable
    tick = world.get("tick", 0)
    from systems.inbox import record
    pitch = (f"{offer['company']} calling about home insurance: {offer['name']} at ${offer['weekly_cost']}/week "
             f"(you pay ${current.get('weekly_cost')}), cover up to ${offer['payout_max']:,}.")
    if not (get_phone(c) and phone_is_usable(c)) or (c.get("activity") or {}).get("type") == "sleep":
        record(world, c, "voicemail", "in", offer["company_id"], pitch + " Call us back.", other_name=offer["company"],
               note="sales call")
        return "voicemail"
    record(world, c, "call", "in", offer["company_id"], pitch, other_name=offer["company"], note="sales call")
    better = would_switch(world, c, hh, current, offer, rng)
    if better:
        from systems import pending_decisions as _pd       # "let me talk it over" -- or "no thanks" after all
        said = _pd.decide(world, c, {"type": "subscribe_service", "service_id": offer["service_id"]}, rng=rng,
                          label=f"switching our home insurance to {offer['company']} ({offer['name']})")
        if said != "go":
            hh.setdefault("insurance_log", []).append({"tick": tick, "by": c["id"], "company": offer["company"],
                                                      "outcome": "thinking it over" if said == "hold" else "declined",
                                                      "offer": offer["service_id"]})
            return "thinking it over" if said == "hold" else "declined"
    if better:
        old = company_name(world, current.get("provider_company_id"))
        subscribe_household(world, hh, offer["service_id"], by=c, how="sales call")
        what = f"switched our home insurance from {old} to {offer['company']} ({offer['name']}, ${offer['weekly_cost']}/week)"
        outcome = "switched"
    else:
        what = f"turned down {offer['company']}'s sales call about home insurance"
        outcome = "declined"
    try:
        from brain.memory import store_memory
        store_memory(c, f"I {what}.", importance=0.35, tags=["insurance", "sales_call"], tick=tick, source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    hh.setdefault("insurance_log", []).append({"tick": tick, "by": c["id"], "company": offer["company"],
                                              "outcome": outcome, "offer": offer["service_id"]})
    del hh["insurance_log"][:-30]
    return outcome


def sales_day(world, entry=None, rng=random):
    """Once a day: who gets a sales call, and when. The call itself is a timer of its own."""
    if entry and str(entry.get("key", "")).startswith("call:"):
        return _ring(world, entry.get("payload") or {}, rng)
    if str((world.get("calendar") or {}).get("weekday") or "").lower() in ("saturday", "sunday"):
        return
    from systems.subscriptions import household_subscription
    for hh in list((world.get("households") or {}).values()):
        current = household_subscription(hh, "insurance_home")
        if not current:
            continue
        for o in offers(world, "insurance_home"):
            if o["company_id"] == current.get("provider_company_id"):
                continue
            if rng.random() < o["terms"]["sales_per_week"] / 5:        # five weekdays
                at = rng.randint(*OFFICE_HOURS) - DECIDE_AT
                scheduler.schedule_in(world, OWNER, f"call:{hh.get('id')}", at, {"household": hh.get("id"), "service_id": o["service_id"]})
                break


def _ring(world, call, rng):
    hh = (world.get("households") or {}).get(call.get("household"))
    o = next((o for o in offers(world, "insurance_home") if o["service_id"] == call.get("service_id")), None)
    return sales_call(world, hh, o, rng) if hh and o else None


scheduler.register_daily(OWNER, sales_day, at=DECIDE_AT)
