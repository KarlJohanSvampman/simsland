"""
systems/emergencies_view.py -- the inspector's Emergencies tab (the user, 2026-12-15: "log any ongoing cases under a new
tab called Emergencies where all 911 calls should be logged as well as all police reports").

  cases    open first: their missing things (systems/missing_items.py -- where it's at: searching, asking around,
           reported, the investigation and any insurance claim) and incidents they're part of (a theft under
           investigation, a fight, a fire, ...) with where each stands
  calls    911 calls (world["calls"], systems/emergency.py): who called, what they said, which service, what came of it,
           the transcript's conversation id (systems/emergency_calls.py)
  reports  police reports (world["police_reports"], systems/police_report.py): case number, officer, summary, findings,
           statements, outcome
everyone=True: the same for the whole sim.
"""


def _involves(inc, cid):
    return cid in (inc.get("participants") or []) or cid in (inc.get("victim_id"), inc.get("offender_id"),
                                                               inc.get("caller_id")) or cid in (inc.get("witness_ids") or [])


def _report_involves(r, cid):
    return cid in (r.get("caller_id"), r.get("offender_id"), r.get("victim_id")) or \
        any(i.get("person_id") == cid for i in r.get("interrogations") or [])


def _inc_status(world, inc):
    inv = inc.get("investigation") or {}
    if inv:
        return {"open": "under investigation", "solved": "solved", "closed": "closed -- no result"}.get(inv.get("status"),
                                                                                                    inv.get("status"))
    rep = next((r for r in world.get("police_reports") or [] if r.get("id") == inc.get("police_report_id")), None)
    if rep:
        return f"police report: {rep.get('outcome') or 'pending'}"
    if inc.get("extinguished"):
        return "put out"
    if inc.get("reported"):
        return "reported"
    if inc.get("unreported_final"):
        return "never reported"
    return "not reported yet"


def view(c, world, everyone=False):
    chars = world.get("characters") or {}
    name = lambda i: (chars.get(i) or {}).get("name") or (i or "")                      # noqa: E731
    cid = c.get("id")
    cases = []
    people = list(chars.values()) if everyone else [c]
    for p in people:
        for k in (p.get("missing_items") or {}).values():
            inc = next((i for i in world.get("incidents") or [] if i.get("id") == k.get("incident_id")), None) or {}
            inv = inc.get("investigation") or {}
            cases.append({"kind": "missing_item", "id": k["item_id"], "owner": name(p.get("id")), "title":
                          f"Missing: {k.get('name')}", "tick": k.get("since"), "stage": k.get("stage"),
                          "open": k.get("stage") not in ("found", "closed"), "value": k.get("value"),
                          "suspect": name(k.get("suspect_id")) if k.get("suspect_id") else None,
                          "how_reported": k.get("how"), "investigation": inv.get("status"),
                          "investigation_due": inv.get("due"), "outcome": inv.get("outcome") or k.get("closed_reason"),
                          "claim": k.get("claim") or inv.get("claim"), "log": k.get("log") or []})
    seen = {k.get("incident_id") for p in people for k in (p.get("missing_items") or {}).values()}
    for inc in world.get("incidents") or []:
        if inc.get("id") in seen or (not everyone and not _involves(inc, cid)):
            continue
        status = _inc_status(world, inc)
        cases.append({"kind": "incident", "id": inc["id"], "title": str(inc.get("type", "incident")).replace("_", " ").capitalize(),
                      "tick": inc.get("tick"), "stage": status,
                      "open": status in ("under investigation", "reported", "not reported yet", "police report: pending"),
                      "people": [name(x) for x in inc.get("participants") or []],
                      "offender": name(inc.get("offender_id")) if inc.get("offender_id") else None,
                      "victim": name(inc.get("victim_id")) if inc.get("victim_id") else None})
    cases.sort(key=lambda x: (not x["open"], -(x.get("tick") or 0)))
    incs = {i["id"]: i for i in world.get("incidents") or []}
    calls = []
    for call in reversed(world.get("calls") or []):
        inc = incs.get(call.get("incident_id")) or {}
        if not everyone and call.get("caller") != cid and not _involves(inc, cid):
            continue
        calls.append({"id": call["id"], "tick": call.get("tick"), "caller": name(call.get("caller")),
                      "service": call.get("type"), "said": call.get("report"), "status": call.get("status"),
                      "incident": str(inc.get("type", "")).replace("_", " ") or None,
                      "conversation_id": call.get("conversation_id")})
    reports = [dict(r, caller_name=name(r.get("caller_id")), offender_name=name(r.get("offender_id")),
                    victim_name=name(r.get("victim_id")))
               for r in reversed(world.get("police_reports") or []) if everyone or _report_involves(r, cid)]
    return {"tick": world.get("tick", 0), "cases": cases[:80], "calls": calls[:80], "reports": reports[:60]}
