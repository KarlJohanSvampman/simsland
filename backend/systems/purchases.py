"""
systems/purchases.py -- everything a character bought, products and services (the user, 2026-12-15: "all bought products
and services also deserve its own tab 'Purchases'").

c["purchases"] = [{"id", "tick", "kind": "product" | "service", "what", "name", "price" | "weekly_cost", "provider",
                   "how": "online" | "in_person" | "sales_call" | ..., "status", "delivery_id"?}]

  log(world, c, ...)   one purchase (systems/procurement.py::purchase_from_catalog, systems/subscriptions.py)
  view(c, world)       the inspector's Purchases tab: what they bought (a delivery's status looked up live: on its way,
                       due when, delivered) and the household's services right now with their weekly cost
"""

import uuid

KEPT = 150


def log(world, c, kind, what, name, price=None, weekly_cost=None, provider=None, how=None, status=None, **extra):
    if not c:
        return None
    e = {"id": f"buy_{uuid.uuid4().hex[:6]}", "tick": world.get("tick", 0), "kind": kind, "what": what,
         "name": name or str(what).replace("_", " "), "price": price, "weekly_cost": weekly_cost,
         "provider": provider, "how": how, "status": status or ("subscribed" if kind == "service" else "bought")}
    e.update({k: v for k, v in extra.items() if v is not None})
    c.setdefault("purchases", []).append(e)
    del c["purchases"][:-KEPT]
    return e


def view(c, world):
    deliveries = {d.get("id"): d for d in world.get("deliveries") or []}
    now = world.get("tick", 0)
    rows = []
    for e in reversed(c.get("purchases") or []):
        r = dict(e)
        d = deliveries.get(e.get("delivery_id"))
        if d:
            r["status"] = "delivered" if d.get("status") == "delivered" else "on its way"
            if d.get("status") != "delivered":
                r["arrives_in_s"] = max(0, (d.get("arrival_tick") or now) - now)
        rows.append(r)
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    from systems.insurance_market import company_name
    subs = [{"service_id": s.get("service_id"), "category": s.get("category"), "weekly_cost": s.get("weekly_cost"),
             "provider": company_name(world, s.get("provider_company_id")), "started_tick": s.get("started_tick"),
             "payout_max": s.get("payout_max"),
             "name": (((world.get("definitions") or {}).get("service_templates") or {}).get(s.get("service_id")) or {}).get("name")
             or s.get("service_id")} for s in (hh.get("subscriptions") or {}).values()]
    return {"tick": now, "purchases": rows, "subscriptions": subs,
            "weekly_total": round(sum(s.get("weekly_cost") or 0 for s in subs), 2),
            "claims": list(reversed(hh.get("insurance_claims") or []))[:20]}
