"""
systems/pending_decisions.py -- decisions that can wait (the user, 2026-12-15: "always keep a certain probability of them
not buying anything, or else checking with someone else on their opinion first ... I want as an option for most
decisions that aren't crucial that they are made right away, so we should be able to pause and resume decisions too").

A non-urgent decision (DEFERRABLE: buying, ordering, signing up for or cancelling a service, selling, stocks, applying for
a job, redecorating, ...) isn't always carried straight out. When one is chosen (systems/action_router.py::route_action):

  go       it happens
  skip     they think better of it (SKIP -- more for careful people, less for impulsive ones)
  hold     they want someone's opinion first (CONSULT): their partner, or another adult at home. The decision is PAUSED:
           c["pending_decisions"] = [{"id", "key", "label", "action", "with", "tick", "status": "waiting", ...}] and a
           reason to talk to that person is raised. It RESUMES on its own (the sweep) once they've talked -- or, after
           WAIT_S without that, they decide by themselves -- and is carried out as first chosen (unless they now
           think better of it). Left too long (EXPIRE_S) it lapses.

The same check stands behind an insurer's sales call (systems/insurance_market.py): "let me talk it over".
"""

import random
import uuid

from core import scheduler
from systems.build_up import builds
from systems.states import mind

OWNER = "pending_decisions"
SWEEP_S = 60
SKIP = 0.15
CONSULT = 0.3
WAIT_S = 6 * 3600
EXPIRE_S = 2 * 86400
RESUME_SKIP = 0.2                 # deciding alone after waiting: some still drop it

DEFERRABLE = {"computer_order_item", "computer_order_service", "buy_prop_item_second_hand", "sell_prop_item_second_hand",
              "computer_buy_stock", "computer_sell_stock", "subscribe_service", "cancel_subscription", "insure_vehicle",
              "computer_apply_for_job", "apply_job", "redecorate_room", "remove_wall", "join_project", "book_advisor",
              "want_to_buy"}
CAREFUL = {"frugal", "cautious", "practical", "rational", "indecisive", "nervous", "patient", "responsible"}
RASH = {"impulsive", "reckless", "materialistic", "low_self_control", "impatient", "decisive"}


def _traits(c):
    from systems.states import now
    return now(c)


def advisor(world, c):
    """Whose opinion they'd ask: their partner, else another adult in the household."""
    chars = world.get("characters") or {}
    for rid, rel in (c.get("relationships") or {}).items():
        o = chars.get(rid)
        if o and o.get("alive") is not False and (rel.get("is_partner") or rel.get("romantic_status") in
                                                 ("dating", "partner", "married", "engaged")):
            return o
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    for m in hh.get("members") or []:
        o = chars.get(m)
        if o and m != c.get("id") and float(o.get("age") or 0) >= 18 and o.get("alive") is not False:
            return o
    return None


def label_of(world, action):
    t = action.get("type", "")
    what = action.get("service_id") or action.get("template_id") or action.get("item_id") or action.get("detail") \
        or action.get("target") or action.get("target_id") or ""
    cat = ((world.get("market") or {}).get("catalog") or {}).get(what) or {}
    svc = ((world.get("definitions") or {}).get("service_templates") or {}).get(what) or {}
    name = cat.get("name") or svc.get("name") or str(what).replace("_", " ")
    verb = {"subscribe_service": "signing up for", "cancel_subscription": "cancelling", "computer_apply_for_job":
            "applying for", "apply_job": "applying for", "redecorate_room": "redecorating", "remove_wall": "knocking down",
            "join_project": "joining", "sell_prop_item_second_hand": "selling", "computer_sell_stock": "selling",
            "book_advisor": "booking"}.get(t, "getting")
    return f"{verb} {name}".strip() if name else t.replace("_", " ")


def _key(action):
    return f"{action.get('type')}:{action.get('service_id') or action.get('template_id') or action.get('item_id') or action.get('target_id') or action.get('target') or ''}"


def _talked_since(c, other_id, tick):
    for e in reversed(c.get("conversation_log") or []):
        t = e.get("ended_tick") or e.get("started_tick") or e.get("tick") or 0
        if t < tick:
            break
        if other_id in (e.get("participants") or []):
            return True
    return False


def _note(world, c, text):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=0.25, tags=["decision"], tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def pending(c):
    return [d for d in c.get("pending_decisions") or [] if d.get("status") == "waiting"]


def decide(world, c, action, rng=random, label=None):
    """"go" | "skip" | "hold" for a decision just made. A held one waits in c["pending_decisions"]."""
    key = _key(action)
    label = label or label_of(world, action)
    if any(d["key"] == key for d in pending(c)):
        return "hold"                                     # already waiting on someone's opinion about this
    t = _traits(c)
    skip = SKIP * (1.5 ** len(t & CAREFUL)) * (0.6 ** len(t & RASH))
    if builds(c, "second_thoughts", min(0.6, skip * (1.6 if mind(c) in ("sad", "depressed", "anxious") else 0.8))):
        _note(world, c, f"I was about to go ahead with {label}, but decided against it.")
        return "skip"
    o = advisor(world, c)
    if o and builds(c, "asks_first", CONSULT * (1.3 if t & CAREFUL else 1.0) * (0.6 if t & RASH else 1.0)):
        hold(world, c, action, o, label)
        return "hold"
    return "go"


def hold(world, c, action, o, label):
    now = world.get("tick", 0)
    d = {"id": f"dec_{uuid.uuid4().hex[:6]}", "key": _key(action), "label": label,
         "action": {k: v for k, v in action.items() if not str(k).startswith("_")}, "with": o["id"],
         "with_name": o.get("name"), "tick": now, "status": "waiting"}
    c.setdefault("pending_decisions", []).append(d)
    del c["pending_decisions"][:-30]
    _note(world, c, f"Before {label}, I want to ask {o.get('name')} what they think.")
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"On hold: {label} -- you want {o.get('first_name') or o.get('name')}'s opinion first. Bring it up with them.")
    try:
        from systems.conversation_motivation import raise_intention
        raise_intention(c, world, "ask_for_help", o["id"], 0.5,
                        f"Ask {o.get('first_name') or o.get('name')} what they think about {label}", subject=label)
    except Exception:                                     # noqa: BLE001
        pass
    return d


def resume(world, c, d, why, rng=random):
    """Carry out a paused decision (or drop it)."""
    d["resumed_tick"] = world.get("tick", 0)
    if why == "alone" and builds(c, "lets_it_go", RESUME_SKIP):
        d["status"] = "dropped"
        _note(world, c, f"I never got to ask about {d['label']} -- in the end I let it go.")
        return False
    d["status"] = "done"
    _note(world, c, f"{'After talking it over with ' + d.get('with_name', 'them') if why == 'talked' else 'In the end'}, "
                    f"I went ahead with {d['label']}.")
    try:
        from systems.action_router import route_action
        route_action(c, world, dict(d["action"], _resumed=True), None)
    except Exception as exc:                              # noqa: BLE001
        print(f"[pending_decisions] resume {d['key']}: {exc!r}")
    return True


def sweep(world, entry=None):
    now = world.get("tick", 0)
    for c in list((world.get("characters") or {}).values()):
        for d in pending(c):
            if now - d["tick"] >= EXPIRE_S:
                d["status"] = "lapsed"
            elif c.get("off_grid") or (c.get("activity") or {}).get("type") in ("sleep", "nap"):
                continue
            elif _talked_since(c, d["with"], d["tick"]):
                resume(world, c, d, "talked")
            elif now - d["tick"] >= WAIT_S:
                resume(world, c, d, "alone")


scheduler.register_recurring(OWNER, sweep, SWEEP_S, 23)
