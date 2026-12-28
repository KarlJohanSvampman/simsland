"""
systems/life_plans.py -- a household's long-term plans: a vacation, camping, a business, a move, a renovation, an
extension, a vehicle, college.

household["life_plans"][id] goes through stages:

  idea -> researching -> estimated -> proposed -> funding -> ready -> underway -> done   (or dropped)

  raising     ACTION raise_life_plan | the household | the idea in words (llm/household_decisions.py::classify_plan
              picks the kind from definitions "life_plan_templates"); or now and then on its own (ideas()).
  research    ACTION research_life_plan | - | which plan: 30-60 minutes at a computer or on the phone (activity
              "plan_research"); each session prices more of the estimate's lines, narrower each time (confidence
              0.3 -> 0.9). The one doing it owns the plan; a session is also put in their calendar.
  advisor     ACTION book_advisor | - | a plan, or "the budget": the financial advisor (accounting firm), a fee, a
              30-minute call; a full estimate in one go and short written advice.
  estimated   the owner tells the others and is nudged to put it to a vote (systems/formal_suggestions.py) --
              alternatives: save at two speeds, selling stock, not now (household_budget.plan_alternatives) -- no loan.
  funding     its savings bucket (household_budget) fills monthly, or a stock sale fills it at once;
              check_funding() moves it to ready.
  ready       a date is booked in every participant's calendar (activity "life_plan_start"), and it's carried out:
              vacation / camping -> the household goes away together (off-grid, the nights planned);
              vehicle -> a vehicle (car, RV, trailer, motorcycle) at home; business -> an empty lot on Market Row
              becomes the household's business (venues.py) -- on top of the owner's job: takings in, rent out
              weekly; renovation / extension -> days of work, then the home's quality and value go up (an
              extension is recorded on the home); education -> the child is enrolled, the first year paid;
              move -> a free, furnished house (none: it waits, and they're told). This is the only way a family moves by choice (the user, 2026-12-28: a move "can only come
              from their long-term planning"; until then a job put any family in debt on record in any empty house).

Every plan is a long one: it starts PLAN_DAYS after the idea came up at the earliest, and only with its money saved (the
user, 2026-12-28: "not exactly meant to happen within at least 4 months ... only if they've managed to save enough").
"""

import random

from core import scheduler as _scheduler
from systems.build_up import builds

OWNER = "life_plans"
STAGES = ("idea", "researching", "estimated", "proposed", "funding", "ready", "underway", "done", "dropped")
ACTIVE = ("idea", "researching", "estimated", "proposed", "funding", "ready", "underway")
RESEARCH_MIN = 45
ADVISOR_MIN = 30
ADVISOR_FEE = 150
START_AT = "09:00"
READY_LEAD_DAYS = 5
PLAN_DAYS = 120                 # from the idea to its first day, at least: about four months
IDEA_CHANCE_PER_WEEK = 0.15


def _hb():
    from systems import household_budget
    return household_budget


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def templates(world):
    t = (world.get("definitions") or {}).get("life_plan_templates")
    if t is None:
        from core.definitions import load_definitions
        t = load_definitions(world.get("sim_id", "default")).get("life_plan_templates") or {}
    return {k: v for k, v in t.items() if not k.startswith("_") and isinstance(v, dict)}


def plans(h):
    return h.setdefault("life_plans", {})


def active(h):
    return [p for p in plans(h).values() if p["stage"] in ACTIVE]


_STOP = {"the", "a", "an", "we", "our", "us", "to", "for", "of", "and", "or", "should", "get", "go", "on", "in",
         "at", "it", "how", "do", "pay", "about", "new", "some", "want", "would", "could", "let's", "lets", "with"}


def matches(plan, text):
    import re
    t = str(text or "").lower()
    if not t:
        return False
    title = plan["title"].lower()
    mine = set(re.findall(r"[a-z']+", title)) - _STOP
    mine |= {plan["kind"], str(plan["details"].get("variant") or ""), str(plan.get("template") or "")} - {""}
    theirs = set(re.findall(r"[a-z']+", t)) - _STOP
    return title in t or t in title or bool(mine & theirs)


def find(world, h, text):
    cands = [p for p in active(h) if matches(p, text)]
    return cands[0] if cands else (active(h)[0] if len(active(h)) == 1 else None)


def set_stage(world, plan, stage, note=""):
    plan["stage"] = stage
    plan.setdefault("history", []).append({"tick": world.get("tick", 0), "stage": stage, "note": note})
    del plan["history"][:-20]


# ── raising a plan ───────────────────────────────────────────────────────────────────────────────────────────────────

def _classify(world, c, text):
    tpl = templates(world)
    low = str(text).lower()
    import re
    order = ("vehicle", "business", "extension", "renovation", "move", "education", "camping", "vacation")
    def _score(kws):
        hit = [k for k in kws if re.search(rf"\b{re.escape(k)}", low)]
        return sum(1 for k in hit if not any(k != o and k in o for o in hit))     # "trip" inside "road trip": once
    scores = {key: _score(t.get("keywords") or []) for key, t in tpl.items()}
    best = max(scores.values() or [0])
    by_kw = next((k for k in order if scores.get(k) == best), None) if best else None
    try:
        from llm.household_decisions import classify_plan
        from llm.llm_gate import run_llm_call
        out = run_llm_call(classify_plan({"id": c["id"], "name": c.get("name"), "text": str(text)[:300],
                                          "kinds": list(tpl)})) or {}
    except Exception:                                     # noqa: BLE001
        out = {}
    key = out.get("kind") if out.get("kind") in tpl else (by_kw or "vacation")
    return key, out


def raise_plan(c, world, text, key=None, details=None, title=None):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h:
        return None
    for p in active(h):
        if matches(p, text):
            _tell(c, f"That's already one of the household's plans: {p['title']} ({p['stage']}).")
            return p
    out = {}
    if key is None:
        key, out = _classify(world, c, text)
    tpl = templates(world).get(key) or {}
    kind = tpl.get("kind", key)
    chars = world.get("characters") or {}
    for_id = None
    if out.get("for_whom"):
        for_id = next((m for m in h.get("members") or [] if out["for_whom"].lower() in
                       str((chars.get(m) or {}).get("name", "")).lower()), None)
    det = {"template": key, "quality": out.get("quality") if out.get("quality") in ("budget", "standard", "luxury")
           else _default_quality(world, h), "people": list(h.get("members") or []),
           "nights": int(out.get("nights") or tpl.get("default_nights") or 0),
           "what": out.get("destination_or_item") or "", "for_id": for_id}
    if kind == "vehicle":
        low = (str(text) + " " + det["what"]).lower()
        det["variant"] = next((v for v in ("electric", "rv", "trailer", "motorcycle") if v in low or (v == "rv" and "motorhome" in low)),
                              _car_or_electric(c, world))
    det.update(details or {})
    plan = {"id": f"lp_{random.randrange(16 ** 6):06x}", "kind": kind, "template": key,
            "title": title or out.get("title") or str(text).strip()[:60] or tpl.get("name", key),
            "scope": "household", "raised_by": c["id"], "owner_id": c["id"], "stage": "idea",
            "details": det, "estimate": None, "research": {"done": 0, "needed": int(tpl.get("sessions") or 3)},
            "funding": {"monthly": 0, "loan_id": None}, "tick": world.get("tick", 0), "history": []}
    set_stage(world, plan, "idea", f"raised by {c.get('name')}")
    plans(h)[plan["id"]] = plan
    for a in hb.adults(world, h):
        if a is not c:
            _tell(a, f"{c.get('name')} has an idea for the household: {plan['title']}.")
    _tell(c, f"You've put {plan['title']} on the household's list of plans. Next: find out what it would cost "
             f"(research_life_plan) or ask the financial advisor (book_advisor).")
    from brain.intentions import add_intention
    add_intention(c, {"type": "research_plan", "category": "achievement", "priority": 40, "source": "life_plans",
                      "reason": f"Find out what {plan['title']} would cost (research it on a computer or your phone)."})
    _book_research(world, c, plan)
    try:
        from brain.memory import store_memory
        store_memory(c, f"I suggested {plan['title']} for the household.", importance=0.4, tags=["life_plan"],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    return plan


def _default_quality(world, h):
    tier = _hb().budget(world, h)["spending_tier"]
    return {"tight": "budget", "careful": "budget", "comfortable": "standard", "generous": "luxury"}[tier]


# ── research and the estimate ────────────────────────────────────────────────────────────────────────────────────────

def _device(c, world):
    from systems.personal_items import get_phone
    if get_phone(c):
        return "phone"
    try:
        from systems.traces import _computer_near
        if _computer_near(c, world):
            return "computer"
    except Exception:                                     # noqa: BLE001
        pass
    return None


def _book_research(world, c, plan):
    from systems import dated_plans as DP
    from datetime import timedelta
    t = DP.today(world)
    for i in range(3):
        date = (t + timedelta(days=i)).isoformat()
        lo = max(18 * 60, DP.now_minutes(world) + 30) if i == 0 else 18 * 60
        start = DP.free_slot(c, world, date, lo, 22 * 60, RESEARCH_MIN)
        if start is not None:
            DP.add(c, world, {"date": date, "start": DP.hhmm(start), "end": DP.hhmm(start + RESEARCH_MIN),
                              "activity": "plan_research", "label": f"Look into {plan['title']}",
                              "source": "life_plans", "plan_id": plan["id"]})
            return True
    return False


def start_research(c, world, text="", plan=None):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h:
        return False
    plan = plan or find(world, h, text)
    if not plan:
        if str(text).strip():
            plan = raise_plan(c, world, text)
        if not plan:
            _tell(c, "Which plan? The household has none yet -- raise one first (raise_life_plan).")
            return False
    if plan["stage"] not in ("idea", "researching", "estimated"):
        _tell(c, f"{plan['title']} is past researching ({plan['stage']}).")
        return False
    dev = _device(c, world)
    if not dev:
        _tell(c, "You need a computer or your phone to look into it.")
        return False
    plan["owner_id"] = c["id"]
    if plan["stage"] == "idea":
        set_stage(world, plan, "researching", f"{c.get('name')} is looking into it")
    from systems.action_router import _scaffold, _occupy
    from systems.substances import _ticks
    act = _scaffold(c, world, "plan_research", interaction="browse", duration=_ticks(RESEARCH_MIN))
    act.setdefault("state", {}).update(plan_id=plan["id"], device=dev)
    c["activity"] = _occupy(c, world, act)
    _tell(c, f"You sit down with your {dev} to look into {plan['title']}.")
    return True


def _car_or_electric(c, world):
    """An electric one, sooner when it is made cheaper and they are for that."""
    from systems.policies import cost_factor, view
    from systems.politics_personal import active as leans_to
    for_it = view(c, world, "electric_car_subsidy") + (15 if cost_factor(world, "vehicle_tax_electric") < 1 else 0) + (15 if leans_to(c, world) == "progressive" else 0)
    return "electric" if for_it >= 40 else "car"


def _price(line, quality, det):
    base = float(line.get(quality) or line.get("standard") or 0)
    per = line.get("per")
    people = max(1, len(det.get("people") or [1]))
    nights = max(1, int(det.get("nights") or 1))
    mult = {"people": people, "nights": nights, "people_nights": people * nights}.get(per, 1)
    return base * mult


def lines_for(world, plan):
    """[(what, amount)] for the plan, at its quality -- with a fixed jitter per plan, so research finds real-feeling
    numbers that don't change on every look."""
    tpl = templates(world).get(plan.get("template")) or {}
    det = plan["details"]
    q = det.get("quality", "standard")
    lines = list(tpl.get("cost_lines") or [])
    if plan["kind"] == "vehicle":
        var = (tpl.get("variants") or {}).get(det.get("variant", "car")) or {}
        if var.get("line"):
            lines = [var["line"]] + lines
    if tpl.get("needs_one_of") and not has_gear(world, plan, tpl):
        lines = [tpl["gear_line"]] + lines
    rng = random.Random(plan["id"])
    if plan["kind"] == "vehicle" and lines:              # tariffs, subsidies (systems/policies.py)
        from systems.policies import price_factor
        f = price_factor(world, {"category": "vehicle"}, var.get("template"))
        lines[0] = {**lines[0], **{k: v * f for k, v in lines[0].items() if isinstance(v, (int, float))}}
    return [(ln["what"], round(_price(ln, q, det) * rng.uniform(0.85, 1.15), -1)) for ln in lines]


def has_gear(world, plan, tpl):
    """Camping needs a tent, a hammock, an RV or a trailer: carried by someone, at home, or owned as a vehicle."""
    need = set(tpl.get("needs_one_of") or [])
    chars = world.get("characters") or {}
    hid = None
    for m in plan["details"].get("people") or []:
        c = chars.get(m)
        if not c:
            continue
        hid = hid or c.get("household_id")
        if any(i.get("template_id") in need for i in c.get("inventory") or [] if isinstance(i, dict)):
            return True
    h = (world.get("households") or {}).get(hid) or {}
    homes = set(h.get("building_ids") or []) | ({h["home_id"]} if h.get("home_id") else set())
    for p in world.get("props") or []:
        if p.get("template") in need and (p.get("building_id") in homes or p.get("owner_household_id") == hid):
            return True
    return False


def research_done(c, world, act):
    """A research session is over: more of the estimate found."""
    hb = _hb()
    h = hb.household_of(world, c)
    plan = plans(h or {}).get((act.get("state") or {}).get("plan_id")) if h else None
    if not plan:
        return None
    r = plan["research"]
    r["done"] = min(r["needed"], r["done"] + 1)
    _estimate(world, plan, by=c, confidence=0.3 + 0.6 * r["done"] / max(1, r["needed"]), upto=r["done"] / r["needed"])
    est = plan["estimate"]
    if r["done"] >= r["needed"]:
        finish_estimate(world, h, plan, c)
    else:
        _tell(c, f"You've made a start on {plan['title']}: roughly ${est['total']:.0f} so far "
                 f"({r['done']} of {r['needed']} sessions).")
        _book_research(world, c, plan)
    return plan


def _estimate(world, plan, by, confidence, upto=1.0, source="research"):
    lines = lines_for(world, plan)
    n = max(1, int(round(len(lines) * min(1.0, upto)))) if upto < 1 else len(lines)
    found = lines[:n]
    spread = round((1 - confidence) * 0.5, 2)
    total = sum(a for _, a in lines)                     # unseen lines are guessed at the average
    plan["estimate"] = {"total": round(total, -1), "low": round(total * (1 - spread), -1),
                        "high": round(total * (1 + spread), -1), "confidence": round(confidence, 2),
                        "lines": [{"what": w, "amount": a} for w, a in found], "by": by["id"],
                        "tick": world.get("tick", 0), "source": source}


def finish_estimate(world, h, plan, c):
    hb = _hb()
    est = plan["estimate"]
    set_stage(world, plan, "estimated", f"about ${est['total']:.0f}")
    main = ", ".join(f"{l['what']} ${l['amount']:.0f}" for l in est["lines"][:4])
    _tell(c, f"You've worked out {plan['title']}: about ${est['total']:.0f} ({main}). Tell the others, and put it "
             f"to the household (formal_suggestion | the household | how to pay for {plan['title']}).")
    from brain.intentions import add_intention, remove_intention
    remove_intention(c, "research_plan")
    add_intention(c, {"type": "suggest_plan_vote", "category": "social", "priority": 45, "source": "life_plans",
                      "reason": f"{plan['title']} would cost about ${est['total']:.0f}: put to the household how to "
                                f"pay for it."})
    from systems.conversation_motivation import raise_intention
    for a in hb.adults(world, h):
        if a is not c:
            raise_intention(c, world, "share_excitement", a["id"], 0.55, f"you've worked out what {plan['title']} costs",
                            subject=f"{plan['title']}: about ${est['total']:.0f}")
            _tell(a, f"{c.get('name')} has worked out what {plan['title']} would cost: about ${est['total']:.0f}.")
    if len(hb.adults(world, h)) <= 1:
        from systems.formal_suggestions import raise_suggestion
        raise_suggestion(c, world, subject={"kind": "life_plan", "id": plan["id"]})


# ── the advisor ──────────────────────────────────────────────────────────────────────────────────────────────────────

def book_advisor(c, world, text=""):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h:
        return False
    if not _device(c, world):
        _tell(c, "You need a phone or a computer to talk to the advisor.")
        return False
    from systems.personal_items import pay_from_wallet
    if not pay_from_wallet(c, world, ADVISOR_FEE):
        _tell(c, f"You can't afford the financial advisor (${ADVISOR_FEE}).")
        return False
    plan = None if "budget" in str(text).lower() else find(world, h, text)
    from systems.action_router import _scaffold, _occupy
    from systems.substances import _ticks
    act = _scaffold(c, world, "advisor_call", interaction="talk", duration=_ticks(ADVISOR_MIN))
    act.setdefault("state", {}).update(plan_id=plan["id"] if plan else None, about=str(text)[:120])
    c["activity"] = _occupy(c, world, act)
    _tell(c, f"You're on a call with the financial advisor about {plan['title'] if plan else 'the household budget'} "
             f"(${ADVISOR_FEE}).")
    return True


def advisor_done(c, world, act):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h:
        return None
    st = act.get("state") or {}
    plan = plans(h).get(st.get("plan_id"))
    b = hb.budget(world, h)
    loans = ", ".join(f"${l['balance']:.0f} at {l['rate'] * 100:.0f}%" for l in (h.get("loans") or {}).values()
                      if l.get("balance", 0) > 0) or "none"
    stocks = sum(hb._portfolio_value(world, a) for a in hb.adults(world, h))
    if plan:
        _estimate(world, plan, by=c, confidence=0.85, source="advisor")
        if plan["stage"] in ("idea", "researching"):
            plan["research"]["done"] = plan["research"]["needed"]
    req = {"family": h.get("family_name") or h.get("name") or "", "income": b["income_monthly"],
           "fixed": sum(b["fixed_monthly"].values()), "saving": b["savings"]["monthly"],
           "savings": hb.savings_balance(world, h), "loans": loans, "stocks": stocks,
           "about": plan["title"] if plan else "their household budget",
           "plan_line": f"The plan is estimated at ${plan['estimate']['total']:.0f}." if plan else ""}
    try:
        from llm.household_decisions import advisor_note
        from llm.llm_gate import run_llm_call
        note = run_llm_call(advisor_note(req)) or {}
    except Exception:                                     # noqa: BLE001
        note = {}
    advice = str(note.get("advice") or "Save steadily, keep an emergency buffer, and only borrow for what lasts.")
    rec = {"tick": world.get("tick", 0), "by": c["id"], "advice": advice,
           "monthly": note.get("recommended_monthly_saving")}
    (plan if plan else b)["advice"] = rec
    from brain.memory import store_memory
    store_memory(c, f"The financial advisor said: {advice}", importance=0.45, tags=["advice", "money"],
                 tick=world.get("tick", 0), source="internal")
    _tell(c, f"The advisor: {advice}")
    if plan and plan["stage"] in ("idea", "researching"):
        finish_estimate(world, h, plan, c)
    return rec


# ── decided, funded, carried out ─────────────────────────────────────────────────────────────────────────────────────

def on_decided(world, h, plan, alt, suggestion=None):
    hb = _hb()
    eff = alt.get("effects") or {}
    if eff.get("plan_stage") == "idea":
        set_stage(world, plan, "idea", "voted: not now")
        return ["not now"]
    done = hb.apply_effects(world, h, eff, suggestion)
    plan["funding"]["monthly"] = (eff.get("plan_funding") or {}).get("monthly", 0)
    set_stage(world, plan, "funding", alt["label"])
    check_funding(world, h)
    return done


def saved_for(world, h, plan):
    return _hb().buckets(world, h).get(plan["id"], 0.0)


def check_funding(world, h):
    for plan in list(plans(h).values()):
        if plan["stage"] != "funding" or not plan.get("estimate"):
            continue
        if saved_for(world, h, plan) + 1 >= plan["estimate"]["total"]:
            set_stage(world, plan, "ready", "the money is there")
            book_start(world, h, plan)


def _participants(world, h, plan):
    chars = world.get("characters") or {}
    if plan["kind"] in ("vacation",):
        return [chars[m] for m in plan["details"].get("people") or [] if m in chars]
    owner = chars.get(plan["owner_id"])
    return [owner] if owner else []


def book_start(world, h, plan):
    from systems import dated_plans as DP
    from datetime import timedelta
    people = _participants(world, h, plan)
    if not people:
        return None
    t = DP.today(world)
    start = DP.minutes_of(START_AT)
    age_days = int((world.get("tick", 0) - plan.get("tick", world.get("tick", 0))) // 86400)
    lead = max(READY_LEAD_DAYS, PLAN_DAYS - age_days)
    for i in range(lead, lead + 21):
        date = (t + timedelta(days=i)).isoformat()
        if all(DP.is_free(p, world, date, start, start + 60) for p in people):
            for p in people:
                DP.add(p, world, {"date": date, "start": START_AT, "end": DP.hhmm(start + 60),
                                  "activity": "life_plan_start", "label": f"{plan['title']} starts",
                                  "source": "life_plans", "plan_id": plan["id"]})
                _tell(p, f"{plan['title']} is all paid for -- it starts {date} at {START_AT}.")
            plan["start_date"] = date
            return date
    return None


def on_start(c, world, block):
    """systems/scheduling.py: a life_plan_start block. Carried out once, by the first participant to reach it."""
    hb = _hb()
    h = hb.household_of(world, c)
    plan = plans(h or {}).get(block.get("plan_id")) if h else None
    if not plan:
        return None
    if plan["stage"] != "ready":
        if plan["kind"] == "vacation" and plan["stage"] == "underway":
            _go_away(c, world, h, plan)                # the rest of the family follows the one who paid
        return plan
    cost = plan["estimate"]["total"]
    paid = hb.spend_from_bucket(world, h, plan["id"], cost)
    if paid + 1 < cost * 0.9:
        _tell(c, f"There isn't enough saved for {plan['title']} after all (${paid:.0f} of ${cost:.0f}).")
        if paid:
            hb.deposit_to_bucket(world, h, plan["id"], paid)
        set_stage(world, plan, "funding", "short of money at the start")
        return plan
    plan["spent"] = paid
    set_stage(world, plan, "underway", f"${paid:.0f} spent")
    fn = {"vehicle": _buy_vehicle, "business": _open_business, "renovation": _start_works,
          "extension": _start_works, "education": _enrol, "move": _move}.get(plan["kind"])
    if fn:
        fn(c, world, h, plan)
    elif plan["kind"] == "vacation":
        plan["back_tick"] = world.get("tick", 0) + _nights_ticks(plan)
        _go_away(c, world, h, plan)
    return plan


def _nights_ticks(plan):
    from systems.substances import _ticks
    return _ticks(max(1, int(plan["details"].get("nights") or 1)) * 24 * 60)


def _go_away(c, world, h, plan):
    from systems.offgrid import send_offgrid
    minutes = max(1, int(plan["details"].get("nights") or 1)) * 24 * 60
    reason = "vacation"
    if send_offgrid(c, world, reason, minutes):
        c["off_grid_detail"] = plan["title"]
        _tell(c, f"Off on {plan['title']}!")


def _buy_vehicle(c, world, h, plan):
    from systems.vehicles import spawn_vehicle
    tpl = templates(world).get(plan["template"]) or {}
    var = (tpl.get("variants") or {}).get(plan["details"].get("variant", "car")) or {}
    template = var.get("template") or "car_sedan_a"
    building = next((b for b in world.get("buildings") or [] if b.get("id") == h.get("home_id")
                     or b.get("id") in (h.get("building_ids") or [])), None)
    try:
        spawn_vehicle(world, h, building, template_id=template, owner_id=c["id"])
    except Exception as exc:                              # noqa: BLE001
        print(f"[life_plans] vehicle: {exc!r}")
    _finish(world, h, plan, f"The new {var.get('line', {}).get('what', 'vehicle').replace('the ', '')} is at home.")


def _open_business(c, world, h, plan):
    from systems import venues as V
    lot = next((v for v in V.venues(world).values() if v.get("kind") == "lot" and not v.get("tenant")), None)
    if not lot:
        _tell(c, "There's no empty lot to rent right now -- the business waits for one.")
        set_stage(world, plan, "ready", "waiting for an empty lot")
        _hb().deposit_to_bucket(world, h, plan["id"], plan.get("spent", 0))
        return
    rng = random.Random(plan["id"])
    cands = (V.templates(world).get(lot["template"]) or {}).get("lease_candidates") or ["cafe"]
    what = str(plan["details"].get("what") or "").lower()
    key = next((k for k in cands if k.replace("_", " ") in what or k in what), rng.choice(cands))
    tenant = V._tenant_from_company(world, key, rng)
    if tenant:
        fam = h.get("family_name") or (c.get("name", "").split()[-1] if c.get("name") else "Family")
        tenant["name"] = f"{fam}'s {tenant['name'].split(chr(39) + 's ', 1)[-1]}"
        tenant.update(owner_household=h["id"], owner_id=c["id"], since_tick=world.get("tick", 0))
        lot["tenant"], lot["available_for_rent"] = tenant, False
        V.sync_object(world, lot)
        V.apply_map(world, world.get("sim_id", "default"))
        plan["details"]["venue_id"] = lot["id"]
        c["owns_business"] = lot["id"]
    _finish(world, h, plan, f"{tenant['name'] if tenant else 'The business'} is open on Market Row.")


def _start_works(c, world, h, plan):
    from systems.substances import _ticks
    days = int((templates(world).get(plan["template"]) or {}).get("build_days") or 3)
    plan["works_until"] = world.get("tick", 0) + _ticks(days * 24 * 60)
    for a in _hb().members(world, h):
        _tell(a, f"Work on {plan['title']} has started at home -- {days} days of builders.")


def _finish_works(world, h, plan):
    from systems.housing import get_household_home
    home = get_household_home(h, world)
    if home:
        home["quality"] = round(min(1.0, (home.get("quality") or 0.5) + (0.1 if plan["kind"] == "renovation" else 0.05)), 2)
        home["value"] = round((home.get("value") or 0) + plan.get("spent", 0) * (0.8 if plan["kind"] == "renovation" else 0.9))
        if plan["kind"] == "extension":
            home.setdefault("extensions", []).append({"what": plan["title"], "tick": world.get("tick", 0)})
    _finish(world, h, plan, f"{plan['title']} is finished.")


def _enrol(c, world, h, plan):
    chars = world.get("characters") or {}
    kid = chars.get(plan["details"].get("for_id")) or c
    kid["education_plan"] = {"college": plan["details"].get("what") or plan["title"],
                             "enrolled_tick": world.get("tick", 0), "paid_years": 1}
    _tell(kid, f"You're enrolled: {kid['education_plan']['college']}. The first year is paid for.")
    _finish(world, h, plan, f"{kid.get('name')} is enrolled.")


def _move(c, world, h, plan):
    from systems.housing import home_to_move_to
    from systems.household_manager import move_home
    to = home_to_move_to(world, h)
    if not to:
        _tell(c, "There's no home free to move into right now -- the move waits until one comes up.")
        set_stage(world, plan, "ready", "waiting for a home on the market")
        plan["waiting_for_home"] = True                   # looked at every day (daily)
        _hb().deposit_to_bucket(world, h, plan["id"], plan.get("spent", 0))
        return
    move_home(world, h, to)
    h["home_since_tick"] = world.get("tick", 0)
    h["housing_stress"] = float(h.get("housing_stress") or 0) * 0.5
    _finish(world, h, plan, f"We've moved: our home is {to.get('address') or 'the new house'} now.")


def _finish(world, h, plan, line):
    set_stage(world, plan, "done", line)
    from brain.memory import store_memory
    for a in _hb().members(world, h):
        _tell(a, line)
        store_memory(a, f"{plan['title']}: {line}", importance=0.55, tags=["life_plan", "achievement"],
                     tick=world.get("tick", 0), source="internal")


# ── the clock ────────────────────────────────────────────────────────────────────────────────────────────────────────

def day(h, world, rng=None):
    """One household's plans, once a day at a time of its own (core/spread.py)."""
    rng = rng or random.Random()
    cal, tick = world.get("calendar") or {}, world.get("tick", 0)
    for plan in list(plans(h).values()):
        if plan["stage"] == "underway":
            if plan.get("works_until") and tick >= plan["works_until"]:
                _finish_works(world, h, plan)
            elif plan["kind"] == "vacation" and tick >= (plan.get("back_tick") or 0):
                _finish(world, h, plan, f"{plan['title']} is over -- home again.")
        elif plan["stage"] == "ready" and plan.get("waiting_for_home"):
            from systems.housing import home_to_move_to
            if home_to_move_to(world, h) and book_start(world, h, plan):
                plan.pop("waiting_for_home", None)
    check_funding(world, h)
    if str(cal.get("weekday", "")).lower() == "monday":
        _business_week(world, h)
        want = max([x[0] for x in wishes(world, h)] or [0])
        if not active(h) and (want >= 0.7 or builds(h, "an_idea", want / 4)):
            _seed_idea(world, h, rng)


def daily(world, entry=None, rng=None):
    rng = rng or random.Random()
    for h in (world.get("households") or {}).values():
        day(h, world, rng)


def _business_week(world, h):
    """A household business: the week's takings to the owner, the lot's rent out."""
    from systems import venues as V
    from systems.banking import deposit, withdraw
    chars = world.get("characters") or {}
    for v in V.venues(world).values():
        t = v.get("tenant") or {}
        if t.get("owner_household") != h.get("id"):
            continue
        owner = chars.get(t.get("owner_id"))
        acct = _hb().bank_account(owner) if owner else None
        takings = round(v.get("takings") or 0, 2)
        rent = float(v.get("rent_per_week") or 0)
        v["takings"] = 0.0
        if acct:
            if takings:
                deposit(world, acct[0], acct[1], takings)
            if rent:
                withdraw(world, acct[0], acct[1], rent)
        t.setdefault("weeks", []).append({"tick": world.get("tick", 0), "takings": takings, "rent": rent})
        del t["weeks"][:-12]
        if owner:
            _tell(owner, f"{t.get('name')} this week: ${takings:.0f} taken, ${rent:.0f} rent.")


def _seed_idea(world, h, rng):
    """Now and then a household without plans gets an idea from one of its adults, fitting their situation."""
    got = wishes(world, h)
    if not got:
        return None
    _, c, args, kw = max(got, key=lambda x: x[0])
    return raise_plan(c, world, *args, **kw)


def wishes(world, h):
    """[(how much, who, ...)] what the grown-ups of a household have reason to want: beds and room, a child who is of age, getting
    to work, what they miss, what they dream of."""
    from systems.housing import home_to_move_to
    hb = _hb()
    ads, out = hb.adults(world, h), []
    if not ads:
        return out
    miss = lambda c, *ks: max([float(((c.get("lt_needs") or {}).get(k) or {}).get("frustration") or 0) for k in ks])      # noqa: E731
    worn = lambda c: float(c.get("stress") or 0) / 100                                                                  # noqa: E731
    grown = [t for t in hb.teens(world, h) if hb._age(t) >= 16]
    if grown:
        t = max(grown, key=hb._age)
        out.append((1.0, max(ads, key=hb._age), (f"college for {t.get('name')}",), dict(key="education", details={"for_id": t["id"]}, title=f"College for {t.get('name', '').split()[0]}")))
    short = 1.0 if h.get("beds_short") else float(h.get("housing_stress") or 0)
    if short > 0.6 and home_to_move_to(world, h):
        out.append((short, max(ads, key=worn), ("move to a new house",), dict(key="move", title="Move house")))
    vehicles = [p for p in world.get("props") or [] if (p.get("vehicle") or p.get("category") == "vehicle") and p.get("owner_household_id") == h.get("id")]
    working = [c for c in ads if c.get("employed")]
    if working and len(vehicles) < len(working):
        out.append((0.45 + 0.15 * (len(working) - len(vehicles)), working[-1], ("a second car",), dict(key="vehicle", details={"variant": _car_or_electric(working[-1], world)}, title="A second car")))
    for c in ads:
        traits = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
        out.append((0.5 * worn(c) + 0.5 * miss(c, "play", "solitude"), c, ("a week's vacation",), dict(key="vacation", title="A week's vacation")))
        if traits & {"adventurous", "outdoorsy", "active"}:
            out.append((0.25 + 0.6 * miss(c, "nature", "adventure"), c, ("a camping trip",), dict(key="camping", title="A camping trip")))
        if traits & {"ambitious", "entrepreneurial", "career_ambitious"}:
            out.append((0.3 + 0.3 * miss(c, "purpose", "learning") + (0.2 if not c.get("employed") else 0), c, ("open a small business",), dict(key="business", title="Open a small business")))
    return out


# ── the prompt ───────────────────────────────────────────────────────────────────────────────────────────────────────

STAGE_WORDS = {"idea": "just an idea", "researching": "being looked into", "estimated": "costed, not decided",
               "proposed": "up for a vote", "funding": "saving for it", "ready": "paid for, date set",
               "underway": "happening now"}


def prompt_lines(c, world):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h or hb._age(c) < 13:
        return []
    chars = world.get("characters") or {}
    items = []
    for p in active(h):
        bits = [STAGE_WORDS.get(p["stage"], p["stage"])]
        if p.get("estimate") and hb._age(c) >= 18:
            if p["stage"] == "funding":
                bits.append(f"${saved_for(world, h, p):.0f} of ${p['estimate']['total']:.0f}")
            else:
                bits.append(f"about ${p['estimate']['total']:.0f}")
        owner = (chars.get(p["owner_id"]) or {}).get("name", "someone")
        bits.append("you're in charge" if p["owner_id"] == c["id"] else f"{owner} is in charge")
        if p.get("start_date"):
            bits.append(f"starts {p['start_date']}")
        items.append(f"{p['title']} ({', '.join(bits)})")
    return [f"Household plans: {'; '.join(items)}."] if items else []


from core import spread as _spread                         # everyone at a time of their own
_scheduler.register_daily(OWNER, _spread.daily(OWNER, day, who=_spread.households), at=0)


def update_plan(c, world, text):
    """ACTION update_life_plan: drop a plan, or change what it is (quality, nights, variant) -- the estimate is redone."""
    hb = _hb()
    h = hb.household_of(world, c)
    plan = find(world, h, text) if h else None
    if not plan:
        _tell(c, "Which plan?")
        return None
    low = str(text).lower()
    if any(w in low for w in ("drop", "cancel", "give up", "forget", "scrap")):
        if plan["stage"] in ("funding", "ready"):
            saved = saved_for(world, h, plan)
            if saved:
                hb.spend_from_bucket(world, h, plan["id"], saved)
                hb.deposit_to_bucket(world, h, hb.EMERGENCY, saved)
        set_stage(world, plan, "dropped", f"dropped by {c.get('name')}")
        for a in hb.adults(world, h):
            _tell(a, f"{c.get('name')} dropped {plan['title']}.")
        return plan
    det = plan["details"]
    for q in ("budget", "luxury", "standard"):
        if q in low or {"budget": "cheaper", "luxury": "fancier"}.get(q, "@@") in low:
            det["quality"] = q
    import re
    m = re.search(r"(\d+)\s*(night|day)", low)
    if m:
        det["nights"] = int(m.group(1))
    for v in ("rv", "trailer", "motorcycle", "car"):
        if plan["kind"] == "vehicle" and v in low:
            det["variant"] = v
            break
    if plan.get("estimate"):
        _estimate(world, plan, by=c, confidence=plan["estimate"]["confidence"])
    _tell(c, f"Updated {plan['title']}" + (f": now about ${plan['estimate']['total']:.0f}." if plan.get("estimate") else "."))
    return plan
