"""
systems/investigations.py -- the police look into a reported theft (the user, 2026-12-15: "then they should have to wait
for the police investigation to either come up with the stolen item and a suspect or else to finish the investigation,
once finished they can use this to file for insurance").

A theft reported by phone or at the station (systems/missing_items.py) opens an investigation on the incident:
    inc["investigation"] = {"status": "open", "opened", "due", "outcome", "closed", "suspect_id", "recovered"}
It runs MIN_DAYS..MAX_DAYS. When it's due:
  solved  -- who really has it is found (likelier with a named suspect who's right, with witnesses who saw it, with the
             thing still on them): the item goes back to its owner, the thief is named on the report and charged, and
             everyone involved remembers it
  closed  -- no result: the report is closed, and the owner claims on their home insurance for its value
             (systems/insurance_market.py) -- which may pay in full, half, or not at all
The owner's case (Emergencies tab) follows the outcome.
"""

import random

from core import scheduler

OWNER = "investigations"
AT = 11 * 3600                    # once a day
MIN_DAYS, MAX_DAYS = 1, 3
BASE_SOLVE = 0.2
NAMED_RIGHT = 0.4
PER_WITNESS = 0.15


def open_investigation(world, inc, rng=random):
    tick = world.get("tick", 0)
    inc["investigation"] = {"status": "open", "opened": tick,
                            "due": tick + int(rng.uniform(MIN_DAYS, MAX_DAYS) * 86400),
                            "outcome": None, "closed": None, "suspect_id": inc.get("offender_id"), "recovered": False}
    return inc["investigation"]


def _holder(world, item_id, owner_id):
    for c in (world.get("characters") or {}).values():
        for it in c.get("inventory") or []:
            if it.get("id") == item_id and c.get("id") != owner_id:
                return c, it
    return None, None


def _witnesses(world, item_name, owner_id, thief_id):
    n = 0
    for c in (world.get("characters") or {}).values():
        for m in c.get("memories") or []:
            if "witness" in (m.get("tags") or []) and item_name in (m.get("text") or "") \
                    and thief_id in (m.get("people") or []) and owner_id in (m.get("people") or []):
                n += 1
                break
    return n


def _report(world, inc):
    try:
        from systems.police_report import report_for
        return report_for(world, inc)
    except Exception:                                     # noqa: BLE001
        return None


def _case(world, inc):
    owner = (world.get("characters") or {}).get(inc.get("victim_id")) or {}
    return owner, (owner.get("missing_items") or {}).get(inc.get("item_id"))


def conclude(world, inc, rng=random):
    inv = inc.get("investigation") or {}
    owner, case = _case(world, inc)
    thief, item = _holder(world, inc.get("item_id"), owner.get("id"))
    p = BASE_SOLVE
    if thief:
        if inv.get("suspect_id") == thief["id"]:
            p += NAMED_RIGHT
        p += PER_WITNESS * _witnesses(world, inc.get("item_name") or "", owner.get("id"), thief["id"])
    else:
        p *= 0.25                                         # nothing to find
    tick = world.get("tick", 0)
    rep = _report(world, inc)
    from brain.memory import store_memory
    if thief and rng.random() < min(0.9, p):
        thief["inventory"].remove(item)
        item.pop("stolen_from", None)
        from systems.personal_items import add_item
        if owner:
            add_item(owner, item)
        inc["offender_id"] = thief["id"]
        if thief["id"] not in inc.setdefault("participants", []):
            inc["participants"].append(thief["id"])
        inv.update(status="solved", outcome=f"{inc.get('item_name')} recovered from {thief.get('name')}, who was charged",
                   closed=tick, suspect_id=thief["id"], recovered=True)
        if rep:
            rep["outcome"] = "solved"
            rep["offender_id"] = thief["id"]
            rep.setdefault("findings", []).append(f"The {inc.get('item_name')} was found with {thief.get('name')}.")
        store_memory(thief, f"The police found {owner.get('name')}'s {inc.get('item_name')} on me. I've been charged "
                            f"with theft.", importance=0.8, tags=["police", "theft", "charged"], people=[owner.get("id")],
                     tick=tick, source="internal")
        try:
            from systems.reputation import apply_reputation_event
            apply_reputation_event(thief, "robbery", world, magnitude_override=-0.06)
        except Exception:                                 # noqa: BLE001
            pass
        if owner:
            store_memory(owner, f"The police got my {inc.get('item_name')} back -- {thief.get('name')} had it.",
                         importance=0.7, tags=["police", "theft"], people=[thief["id"]], tick=tick, source="told")
            from brain.relationships import ensure_relationship
            r = ensure_relationship(owner, thief["id"])
            r["trust"] = max(-100, (r.get("trust") or 0) - 30)
            r["resentment"] = min(100, (r.get("resentment") or 0) + 30)
        if case:
            from systems.missing_items import close
            close(owner, world, case, f"the police found it -- {thief.get('name')} had it; it's back")
        return "solved"
    inv.update(status="closed", outcome="closed without result -- no leads", closed=tick)
    if rep:
        rep["outcome"] = "closed"
        rep.setdefault("findings", []).append("Investigation closed: no leads.")
    if owner:
        store_memory(owner, f"The police closed the case on my {inc.get('item_name')} -- no leads.", importance=0.5,
                     tags=["police", "theft"], tick=tick, source="told")
        from systems.insurance_market import claim
        rec = claim(world, owner, inc.get("item_value") or 0, f"the stolen {inc.get('item_name')}", ref=inc["id"])
        inv["claim_id"] = rec["id"]
        inv["claim"] = {k: rec.get(k) for k in ("outcome", "paid", "agreed", "company")}
        if case:
            case["claim"] = inv["claim"]
            from systems.missing_items import close
            close(owner, world, case, "police closed the case -- insurance claim: "
                  + {"paid": f"paid ${rec['paid']:.0f}", "half": f"paid half, ${rec['paid']:.0f}",
                     "denied": "turned down", "no_policy": "no policy",
                     "below_deductible": "under the deductible"}[rec["outcome"]])
    return "closed"


def sweep(world, entry=None):
    tick = world.get("tick", 0)
    for inc in world.get("incidents") or []:
        inv = inc.get("investigation")
        if inc.get("type") == "theft" and inv and inv.get("status") == "open" and tick >= inv.get("due", 0):
            try:
                conclude(world, inc)
            except Exception as exc:                      # noqa: BLE001
                print(f"[investigations] {inc.get('id')}: {exc!r}")
                inv["status"] = "closed"


scheduler.register_daily(OWNER, sweep, at=AT)
