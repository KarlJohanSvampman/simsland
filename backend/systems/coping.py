"""
systems/coping.py -- someone who's miserable for long enough may start smoking, drinking or using.

Everything needed to drink, smoke or take something existed -- the items, the shops and the dealer selling them
(systems/venues.py), the consume action (systems/substances.py), intoxication and addiction (body.py, addictions.py) --
but nothing ever made a character WANT to. Live (2026-12-08): Margaret Moore, depressed, sexually frustrated, starved of
romance, time outdoors and anything to think about, had never so much as bought a pack of cigarettes.

DISTRESS (0-1): the worst of how bad a mental condition is (systems/work_attendance.py::mental_severity), how frustrated
  their long-term needs are (systems/lt_needs.py: romance, intimacy, nature, learning...), and stress.
SUSCEPTIBILITY (0.05-1): traits that make it likelier (impulsive, reckless, anxious...) or less likely (disciplined,
  health-conscious, devout...), already using something, someone at home who does.

PICKING UP A HABIT -- it builds up hour by hour (systems/states.py, systems/build_up.py), faster with both: they start. Cigarettes or drink first (legal --
  18+ / 21+); the dealer's cannabis only when it's bad; cocaine or pills only when it's very bad and they already use.
  It becomes something they want (an intention naming where to get it: "visit_place convenience store | Pack of
  Cigarettes") and a want for shopping trips (systems/wants.py).

USING -- carrying something of a habit (or anything they're addicted to) while low or craving, and not too recently:
  an intention to have one ("ACTION: consume | the cigarettes"). The rest -- intoxication, cravings, addiction, and
  through those the mental and physical toll (systems/work_attendance.py::escalate, addictions.py) -- follows.
"""

import random

from core import scheduler as _scheduler
from systems.build_up import builds, pick, taste

OWNER = "coping"
# A habit picked up here goes on the one addictions list (systems/addictions.py::pick_up), with picked_up_tick; it was
# c["substance_habits"] until 2026-12-15 (moved over by addictions.migrate). c["habits"] is the activity-habit learner's.
SWEEP_S = 2 * 3600
START_AT = 0.4                    # distress below this: no new habit
START_RATE = 0.45                 # a day, x how far past START_AT (0-1) x susceptibility: at the worst, about five days
USE_AT = 0.45                     # distress (or craving) at which carrying it becomes "I could use one"

# key -> how it's got and used
HABITS = {
    "cigarettes": {"item": "cigarette_pack", "min_age": 18, "gate": 0.0, "every_h": 3, "weight": 1.0,
                   "say": "a cigarette", "intent": "have_a_smoke"},
    "alcohol":    {"item": "wine_bottle_red", "alt_items": ["bottle_of_beer", "wine_bottle_white", "spirits_bottle"],
                   "min_age": 21, "gate": 0.0, "every_h": 8, "weight": 1.0, "say": "a drink", "intent": "have_a_drink"},
    "cannabis":   {"item": "cannabis_joint", "min_age": 18, "gate": 0.6, "every_h": 12, "weight": 0.5,
                   "say": "a joint", "intent": "smoke_a_joint"},
    "cocaine":    {"item": "bag_of_cocaine", "min_age": 18, "gate": 0.8, "needs_habit": True, "every_h": 24,
                   "weight": 0.25, "say": "a line", "intent": "take_something"},
    "amphetamines": {"item": "amphetamine_pills", "min_age": 18, "gate": 0.8, "needs_habit": True, "every_h": 24,
                     "weight": 0.25, "say": "a pill", "intent": "take_something"},
}

MORE_LIKELY = {"impulsive", "reckless", "rebellious", "anxious", "neurotic", "thrill_seeker", "adventurous", "hedonistic",
               "insecure", "party_animal", "lonely", "low_self_control"}
LESS_LIKELY = {"disciplined", "health_conscious", "health-conscious", "devout", "religious", "cautious", "responsible",
               "athletic", "fitness_enthusiast", "straight_edge", "conscientious"}


def _age(c):
    return c.get("age") if isinstance(c.get("age"), (int, float)) else 30


def distress(c, world):
    """0-1: how bad things feel -- the worst of mental illness, unmet long-term needs, stress and self-pity."""
    from systems.work_attendance import mental_severity
    ms = max([mental_severity(c, cond, world) for cond in c.get("mental_health") or []] or [0.0])
    fr = sorted((float((n or {}).get("frustration", 0) or 0) for n in (c.get("lt_needs") or {}).values()), reverse=True)
    unmet = sum(fr[:3]) / 3 if fr else 0.0
    stress = float(c.get("stress") or 0) / 100.0
    from systems.self_pity import distress as pity_distress
    pity = pity_distress(c)
    return round(min(1.0, max(ms, 0.6 * unmet + 0.4 * stress, 0.8 * stress, pity)), 3)


def _traits(c):
    from systems.states import now
    return {t.replace(" ", "_") for t in now(c)}


def uses(c):
    """Substances they already use: a habit picked up here, or any usage on record."""
    out = set()
    for k, a in (c.get("addictions") or {}).items():
        if k in HABITS and ((a or {}).get("usages", 0) or (a or {}).get("picked_up_tick") is not None):
            out.add(k)
    return out


def susceptibility(c, world):
    t = _traits(c)
    s = 0.5 + 0.15 * len(t & MORE_LIKELY) - 0.2 * len(t & LESS_LIKELY)
    from systems.states import lean
    s *= lean(c, "substances", world)                     # self-destructive for as long as they're low (systems/states.py)
    if uses(c):
        s += 0.2
    chars = world.get("characters") or {}
    for m in ((world.get("households") or {}).get(c.get("household_id")) or {}).get("members", []):
        o = chars.get(m)
        if o and o is not c and uses(o):
            s += 0.1
            break
    return max(0.05, min(1.0, s))


def _eligible(c, d):
    have = uses(c)
    out = []
    for key, h in HABITS.items():
        if key in have or _age(c) < h["min_age"] or d < h["gate"]:
            continue
        if h.get("needs_habit") and not have:
            continue
        out.append(key)
    return out


def where_to_get(c, world, key):
    """(place name, product name, price) -- the nearest venue selling it, or None."""
    from systems import venues as V
    h = HABITS[key]
    items = [h["item"]] + list(h.get("alt_items") or [])
    best = None
    for v in V.venues(world).values():
        s = V.spec(world, v)
        if not V.allowed(c, s):
            continue
        for kind, entry, label, price in V.offerings(world, v, c):
            if kind == "product" and entry.get("item_template") in items:
                x, y = V._where(v)
                dist = abs((c.get("x") or 0) - x) + abs((c.get("y") or 0) - y)
                if best is None or dist < best[0]:
                    best = (dist, v.get("name") or s.get("name") or v.get("id"), label, price)
    return best[1:] if best else None


def _feeling(c, world):
    """A few words for why, in their terms."""
    bits = []
    for cond in c.get("mental_health") or []:
        bits.append(f"your {str(cond).replace('_', ' ')}")
        break
    fr = sorted(((k, float((n or {}).get("frustration", 0) or 0)) for k, n in (c.get("lt_needs") or {}).items()),
                key=lambda kv: -kv[1])
    bits += [str(k).replace("_", " ") for k, f in fr[:2] if f >= 0.4]
    if float(c.get("stress") or 0) >= 60:
        bits.append("the stress")
    return ", ".join(bits) or "how things are"


def start_habit(c, world, key, rng=random):
    """They're going to try it: a habit, an intention to go and get it, a want for the shops."""
    h = HABITS[key]
    from systems.addictions import pick_up
    entry = pick_up(c, key, world)
    entry["asked"] = world.get("tick", 0)
    entry["source"] = OWNER
    why = _feeling(c, world)
    got = where_to_get(c, world, key)
    if got:
        place, product, price = got
        how = f"The {place} sells {product} (${price:.0f}) -- ACTION: visit_place | {place} | {product}."
    else:
        product, how = h["say"], "Pick some up next time you're out."
    reason = (f"Everything's been weighing on you lately ({why}). You keep thinking {h['say']} would take the edge off. "
              f"{how}")
    from brain.intentions import add_intention
    add_intention(c, {"type": f"get_{key}", "category": "private", "priority": 50, "source": OWNER, "reason": reason})
    try:
        from systems.wants import add_want
        add_want(c, world, product, f"to take the edge off ({why})", source=f"habit:{key}")
    except Exception:                                    # noqa: BLE001
        pass
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"Lately you've caught yourself wanting {h['say']} -- something to take the edge off {why}.")
    try:
        from brain.memory import store_memory
        store_memory(c, f"I've been so low lately that I keep thinking about {h['say']}.", importance=0.45,
                     tags=["coping", key], tick=world.get("tick", 0), source="internal")
    except Exception:                                    # noqa: BLE001
        pass
    return reason


def maybe_start(c, world, rng=random):
    if _age(c) < 18 or c.get("is_workplace_npc") or c.get("is_service_worker"):
        return None
    d = distress(c, world)
    if d < START_AT:
        return None
    options = _eligible(c, d)
    if not options:
        return None
    if not builds(c, "needs_something", START_RATE / 24 * (d - START_AT) / (1 - START_AT) * susceptibility(c, world)):
        return None
    home = {k for m in ((world.get("households") or {}).get(c.get("household_id")) or {}).get("members", []) if m != c.get("id")
            for k in uses((world.get("characters") or {}).get(m) or {})}
    key = pick(options, [HABITS[k]["weight"] + (0.5 if k in home else 0) + (0.2 if k == taste(c, "habit", list(HABITS)) else 0) for k in options])   # what is at hand
    start_habit(c, world, key, rng)
    return key


def _carried(c, world, key):
    h = HABITS[key]
    items = {h["item"], *(h.get("alt_items") or [])}
    tpl = (world.get("definitions") or {}).get("item_templates") or {}
    for pool in (c.get("inventory") or [], c.get("held_stack") or []):
        for it in pool:
            t = it.get("template") or it.get("template_id")
            if t in items or (tpl.get(t) or {}).get("addiction_type") == key:
                return it
    return None


def maybe_use(c, world):
    """Carrying it, low or craving, not too soon since the last one: an intention to have one."""
    from brain.intentions import add_intention
    if any(str(i.get("type", "")) in {h["intent"] for h in HABITS.values()} for i in c.get("active_intentions") or []):
        return None
    d = distress(c, world)
    for key in uses(c):
        h = HABITS[key]
        if _age(c) < h["min_age"]:
            continue
        item = _carried(c, world, key)
        if not item:
            continue
        try:
            from systems.addictions import craving
            crave = craving(c, key, world)
        except Exception:                                # noqa: BLE001
            crave = 0.0
        if max(d, crave) < USE_AT:
            continue
        last = ((c.get("addictions") or {}).get(key) or {}).get("last_used_sim_time")
        if last is not None and world.get("sim_time", 0.0) - last < h["every_h"] * 3600:
            continue
        name = item.get("name") or str(item.get("template", key)).replace("_", " ")
        why = "you're craving one" if crave >= d else f"it's all getting to you ({_feeling(c, world)})"
        add_intention(c, {"type": h["intent"], "category": "private", "priority": 45 + int(30 * max(d, crave)),
                          "source": OWNER, "item_id": item.get("id"),
                          "reason": f"You could really use {h['say']} -- {why}. ACTION: consume | {name}."})
        return key
    return None


def restock(c, world):
    """Got some: the get_ intention is done. Out of it with the habit still there and things still bad: want more
    (at most once a day)."""
    from brain.intention_history import mark
    ints = c.get("active_intentions") or []
    d = distress(c, world)
    from systems.addictions import picked_up
    for key in picked_up(c):
        if key not in HABITS:
            continue
        mine = [i for i in ints if i.get("type") == f"get_{key}"]
        if _carried(c, world, key):
            for i in mine:
                ints.remove(i)
                mark(c, world, i["type"], "done", "got some")
            continue
        h = c["addictions"][key]
        if not mine and d >= START_AT and world.get("tick", 0) - h.get("asked", h.get("picked_up_tick", 0)) >= 86400:
            h["asked"] = world.get("tick", 0)
            start_habit(c, world, key)
            from systems.drug_contacts import ILLEGAL, maybe_find_contact
            if key in ILLEGAL:
                maybe_find_contact(c, world)


def _migrate(c, world):
    """#89 wrote substance habits into c["habits"] (the activity-habit weights), and they lived in c["substance_habits"]
    until 2026-12-15: all of it onto the one addictions list."""
    h = c.get("habits")
    if isinstance(h, dict):
        for k in [k for k, v in h.items() if k in HABITS and isinstance(v, dict)]:
            c.setdefault("substance_habits", {})[k] = h.pop(k)
    from systems.addictions import migrate
    migrate(c, world)


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False:
            continue
        try:
            _migrate(c, world)
            restock(c, world)
            maybe_use(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[coping] {c.get('id')}: {exc!r}")


def daily(world, entry=None):                             # everyone at once (tests); otherwise in the hourly look at their state of mind
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False:
            continue
        try:
            maybe_start(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[coping] {c.get('id')}: {exc!r}")


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=7)
