"""
systems/online_shopping.py -- looking something up online, products and services alike (the user, 2026-12-15: "something
they can find online if they choose to use computer or phone to find a service or product and choose 'insurance' ...
list all companies and their offers and let them choose ... I want them to be able to shop for both products and services
(subscriptions)").

  shop(world, c, search)  on their phone or a computer: what the market (systems/market.py's catalog) has matching the
                          search -- products with their price, services with their weekly cost and who provides them;
                          for insurance every insurer's policies with their terms (systems/insurance_market.py) and
                          which one the household has now. The list comes back to them as what they found, with how to
                          buy (computer_order_item) or sign up (subscribe_service, which switches a household policy).
"""

MAX_SHOWN = 12


def _money(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "?"
    return f"${v:,.0f}" if v >= 100 else f"${v:,.2f}"


def find(world, search):
    words = [w for w in str(search or "").lower().replace("_", " ").split() if len(w) > 2]
    cat = (world.get("market") or {}).get("catalog") or {}
    hits = []
    for tid, e in cat.items():
        hay = " ".join(str(x) for x in (tid, e.get("name"), e.get("category"), e.get("description"),
                                         e.get("provider_company_id"))).lower().replace("_", " ")
        if not words or all(w.rstrip("s") in hay for w in words):
            hits.append((tid, e))
    hits.sort(key=lambda h: (h[1].get("type") != "service", float(h[1].get("current_price") or 0)))
    return hits


def shop(world, c, search):
    """What they found (text), and the hits."""
    from systems.subscriptions import household_subscription
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    s = str(search or "").lower()
    lines = []
    if "insur" in s:
        from systems.insurance_market import describe_offers
        for cat in ("insurance_home", "insurance_life", "insurance_vehicle"):
            if cat.split("_")[1] in s or s.strip() in ("insurance", "insurances"):
                cur = household_subscription(hh, cat) if cat != "insurance_vehicle" else None
                lines.append(describe_offers(world, cat, (cur or {}).get("service_id")))
        text = "\n".join(lines) + "\nTo sign up or switch: subscribe_service with the service_id."
        return text, []
    hits = find(world, search)[:MAX_SHOWN]
    for tid, e in hits:
        if e.get("type") == "service":
            from systems.insurance_market import company_name
            per = f"{_money(e['weekly_cost'])}/week" if e.get("weekly_cost") is not None else \
                f"{_money(e.get('cost_per_gb'))}/GB" if e.get("cost_per_gb") is not None else _money(e.get("current_price"))
            cur = household_subscription(hh, e.get("category")) or {}
            mine = " (you have this)" if cur.get("service_id") == tid else ""
            lines.append(f"- service: {e.get('name')} from {company_name(world, e.get('provider_company_id'))}, {per}"
                         f"{mine} -- subscribe_service {tid}")
        else:
            lines.append(f"- {e.get('name') or tid}: {_money(e.get('current_price'))} -- computer_order_item {tid}")
    text = (f"Online, for \"{search}\":\n" + "\n".join(lines)) if lines else f"Nothing online for \"{search}\"."
    return text, hits
