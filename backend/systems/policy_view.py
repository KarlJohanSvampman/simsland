"""systems/policy_view.py -- the politics window: policies, bills, the government's promises, and how things are abroad (api/overview.py)."""


def overview(world):
    """What has been decided and what people think of it; the government's promises; how things are abroad."""
    from systems import diplomacy as D, policies as P
    from systems.politics import parties
    from systems.politics_personal import inclinations
    T = P.templates(world)
    # nothing is made here: this is a look at the world, not a change to it
    office = [p for p in world.get("policies") or [] if p.get("id") in T]
    seen = {**world, "policies": office}
    now, names = world.get("tick", 0), parties(world)
    rows = [{"title": P.title(seen, p), "type": T[p["id"]].get("type"), "description": str(T[p["id"]].get("description") or "").replace("{country}", P.country_name(world, p.get("country"))),
             "approval": P.approval(world, p["id"]), "town": P.town(seen, p["id"]), "effect_at": p["effect_at"], "until": p.get("until"), "working": p["effect_at"] <= now,
             "by": (names.get(p.get("by")) or {}).get("name")} for p in office]
    bills = {b["id"]: {"approval": P.approval(world, b["policy_id"]), "description": (T.get(b["policy_id"]) or {}).get("description", "").replace("{country}", P.country_name(world, b.get("country")))}
             for b in world.get("legislation") or [] if b.get("policy_id") in T}
    d = world.get("diplomacy") or {}
    abroad = {"tourism": round(D.tourism(seen)), "threat": round(D.threat(seen)), "countries": [{"name": P.country_name(world, k), "tension": round(D.tension(seen, k))} for k in d.get("tension") or {}],
              "war": P.title(seen, D.at_war(seen)) if D.at_war(seen) else None, "no_go": d.get("no_go"), "protest": d.get("protest")} if d else None
    offices = [{**o, "name": (names.get(o["party"]) or {}).get("name"), "seats": {(names.get(k) or {}).get("name") or k: v for k, v in (o.get("seats") or {}).items()}}
               for o in [*(world.get("past_offices") or []), *([world["office"]] if world.get("office") else [])]]
    return {"policies": rows, "bills": bills, "abroad": abroad, "office": offices[-1] if world.get("office") else None,
            "past_offices": list(reversed(offices[:-1] if world.get("office") else offices)),
            "inclinations": {k: {"name": v.get("name"), "color": v.get("color")} for k, v in inclinations(world).items()}}
