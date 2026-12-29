"""
systems/unguarded.py -- things left lying around (the user, 2026-12-15: "any unguarded items lying around should also be
potential targets of theft depending on the persons character traits and relation/standing to the owner or the
household, a phone should also prompt the sim if they want to snoop ... the higher the value the more attractive to
thieves").

  value(item, world)       an item's approximate value: its price (base_price on the item or its template) times the
                           quantity, by its quality, plus any cash in it (a wallet)
  sweep                    every SWEEP_S, for each awake person indoors: a placed item within REACH tiles that isn't
                           theirs, whose owner isn't in the room -- at most one look per item per LOOK_AGAIN_S:
                             a phone: a prompt that they could snoop through it (if they're the snooping kind, or have
                               reason to: a partner they're jealous of, someone they distrust)
                             any item: a chance they pocket it -- traits, how they stand with the owner (and their
                               household), its value, and whether anyone's watching
  snoop(world, c, owner)   go through owner's phone lying here (or taken): needs the code (systems/intel.py) -- or a
                           lucky guess; what's on it goes into a "snoop" protocol, and their secrets may come out
"""

import random

from core import scheduler
from systems.build_up import builds

OWNER = "unguarded"
SWEEP_S = 20
REACH = 1.5                  # tiles
LOOK_AGAIN_S = 3600          # one look per item per person per hour
BASE_TAKE = 0.03             # per look, before traits / relationship / value
SNOOP_PROMPT_EVERY_S = 3600
NOT_TAKEN = ("door", "door_locked", "litter")

THIEVING = {"dishonest", "deceitful", "deceptive", "greedy", "materialistic", "selfish", "entitled", "envious",
            "impulsive", "low_self_control", "reckless", "ruthless", "manipulative", "spiteful", "vindictive",
            "irresponsible", "inconsiderate"}
SCRUPULOUS = {"honest", "trustworthy", "fair", "loyal", "responsible", "respectful", "compassionate", "empathetic",
              "selfless", "high_self_control", "polite", "deeply_religious", "reliable", "generous"}
SNOOPY = {"curious", "suspicious", "jealous", "possessive", "controlling", "controlling_partner", "paranoid",
          "distrustful", "manipulative", "secretive", "observant"}


def _traits(c):
    return {str(t).lower() for t in list(c.get("traits") or []) + list(c.get("personality_traits") or [])}


def _template(world, item):
    defs = (world.get("definitions") or {}).get("item_templates") or {}
    return defs.get(item.get("template_id")) or {}


def value(item, world):
    """Approximate value in dollars (0 for litter and nothing-worth things)."""
    if not item or str(item.get("object_type") or "").startswith("litter"):
        return 0.0
    tpl = _template(world, item)
    price = item.get("base_price") or item.get("price") or tpl.get("base_price") or tpl.get("price") or 0
    try:
        v = float(price) * max(1, int(item.get("quantity") or 1))
    except (TypeError, ValueError):
        v = 0.0
    q = item.get("quality", tpl.get("quality"))
    if isinstance(q, (int, float)) and 0 < q <= 1:
        v *= 0.6 + 0.8 * q
    cond = (item.get("states") or {}).get("condition")
    if isinstance(cond, (int, float)):
        v *= max(0.1, min(1.0, cond / 100 if cond > 1 else cond))
    cash = item.get("cash") or (item.get("states") or {}).get("cash")
    if isinstance(cash, (int, float)):
        v += cash
    return round(v, 2)


def owner_of(item):
    return item.get("owner_id") or item.get("placed_by") or item.get("left_by")


def _room(world, c):
    from systems.spying import _room as room
    return room(world, c)


def _awake(o):
    return not o.get("off_grid") and (o.get("activity") or {}).get("type") not in ("sleep", "nap") and o.get("alive") is not False


def _watchers(world, c, room):
    return [o for o in (world.get("characters") or {}).values()
            if o.get("id") != c.get("id") and _awake(o) and o.get("building_id") == c.get("building_id")
            and _room(world, o) == room and not o.get("is_workplace_npc")]


def _guarded(world, item, owner_id, room):
    owner = (world.get("characters") or {}).get(owner_id)
    return bool(owner and _awake(owner) and owner.get("building_id") == item.get("building_id", owner.get("building_id"))
                and _room(world, owner) == room)


def _relation_factor(world, c, owner_id):
    """How they stand with the owner, and with the owner's household: resentment / hostility make it likelier, trust and
    closeness less; their own household's things much less."""
    chars = world.get("characters") or {}
    owner = chars.get(owner_id) or {}
    rel = (c.get("relationships") or {}).get(owner_id) or {}
    bad = float(rel.get("hostility", 0) or 0) + float(rel.get("resentment", 0) or 0)
    good = float(rel.get("trust", 0) or 0) + float(rel.get("closeness", rel.get("affection", 0)) or 0)
    hh = owner.get("household_id")
    if hh:
        others = [m for m in chars.values() if m.get("household_id") == hh and m.get("id") != owner_id]
        for m in others:
            r = (c.get("relationships") or {}).get(m["id"]) or {}
            bad += 0.3 * (float(r.get("hostility", 0) or 0) + float(r.get("resentment", 0) or 0))
    f = (1 + bad / 80) * max(0.15, 1 - good / 160)
    if hh and hh == c.get("household_id"):
        f *= 0.3 if bad < 40 else 0.7
    return f


def take_chance(world, c, item, owner_id, watchers):
    t = _traits(c)
    p = BASE_TAKE * (1.8 ** len(t & THIEVING)) * (0.4 ** len(t & SCRUPULOUS)) * _relation_factor(world, c, owner_id)
    v = value(item, world)
    p *= 0.3 if v < 5 else 0.7 if v < 30 else 1.0 if v < 150 else 1.6 if v < 600 else 2.2
    if watchers:
        p *= 0.25
    if float(c.get("age") or 30) < 13:
        p *= 0.5
    return max(0.0, min(0.6, p))


def _steal(world, c, item, owner_id, watchers):
    from systems.personal_items import add_item
    placed = world.get("placed_items") or {}
    placed.pop(item["id"], None)
    item["location"] = "pocket"
    for k in ("x", "y", "placed_by", "placed_at_tick", "on_prop"):
        item.pop(k, None)
    item["stolen_from"] = owner_id
    item["stolen_tick"] = world.get("tick", 0)
    item.setdefault("owner_id", owner_id)
    add_item(c, item)
    chars = world.get("characters") or {}
    oname = (chars.get(owner_id) or {}).get("name") or "someone"
    name = item.get("name") or str(item.get("template_id") or "something").replace("_", " ")
    tick = world.get("tick", 0)
    try:
        from brain.memory import store_memory
        store_memory(c, f"I took {oname}'s {name} -- it was just lying there and nobody was looking.", importance=0.55,
                     tags=["theft"], people=[owner_id], tick=tick, source="internal")
        for w in watchers:
            store_memory(w, f"I saw {c.get('name')} take {oname}'s {name}.", importance=0.6, tags=["theft", "witness"],
                         people=[c["id"], owner_id], tick=tick, source="perception")
            from brain.relationships import ensure_relationship
            r = ensure_relationship(w, c["id"])
            r["trust"] = max(-100, (r.get("trust") or 0) - 10)
    except Exception:                                     # noqa: BLE001
        pass
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, char_ids={c["id"]}, placed_item_ids={item["id"]})
    except Exception:                                     # noqa: BLE001
        pass
    return item


def _snoop_prompt(world, c, item, owner_id):
    """A phone lying here, its owner not around: they could look through it -- if they're that kind, or have reason."""
    t = _traits(c)
    rel = (c.get("relationships") or {}).get(owner_id) or {}
    reason = len(t & SNOOPY) + (1 if float(rel.get("jealousy", 0) or 0) > 30 else 0) \
        + (1 if float(rel.get("trust", 0) or 0) < -20 else 0)
    if reason <= 0 and not builds(c, "peeks", 0.15 * float(c.get("curiosity", 50)) / 50):
        return False
    seen = c.setdefault("_snoop_prompted", {})
    now = world.get("tick", 0)
    if now - seen.get(item["id"], -10 ** 9) < SNOOP_PROMPT_EVERY_S:
        return False
    seen[item["id"]] = now
    oname = ((world.get("characters") or {}).get(owner_id) or {}).get("name") or "Someone"
    from systems import intel
    code = intel.knows_code(c, owner_id, item)
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "noticed_commotion", {"summary": (
            f"{oname}'s phone is lying here, and they're not around. You could look through it (action snoop_phone, "
            f"target {owner_id}) -- " + ("you know their code." if code else "it's locked and you don't know the code.")
            + " Or leave it alone.")})
    except Exception:                                     # noqa: BLE001
        return False
    return True


def sweep(world, entry=None):
    placed = [it for it in (world.get("placed_items") or {}).values() if isinstance(it, dict)
              and str(it.get("object_type") or "") not in NOT_TAKEN and not str(it.get("object_type") or "").startswith("litter")
              and not it.get("fixture") and owner_of(it)]
    if not placed:
        return
    now = world.get("tick", 0)
    for c in list((world.get("characters") or {}).values()):
        if not _awake(c) or not c.get("building_id") or c.get("is_workplace_npc") or c.get("activity", {}) and \
                (c.get("activity") or {}).get("type") in ("spy", "eavesdrop"):
            continue
        if float(c.get("age") or 30) < 6:
            continue
        for it in placed:
            if it.get("building_id", c.get("building_id")) != c.get("building_id"):
                continue
            if abs((it.get("x") or 0) - (c.get("x") or 0)) + abs((it.get("y") or 0) - (c.get("y") or 0)) > REACH:
                continue
            owner_id = owner_of(it)
            if owner_id == c.get("id") or it["id"] not in (world.get("placed_items") or {}):
                continue
            looked = c.setdefault("_eyed_items", {})
            if now - looked.get(it["id"], -10 ** 9) < LOOK_AGAIN_S:
                continue
            looked[it["id"]] = now
            if len(looked) > 60:
                for k in sorted(looked, key=looked.get)[:20]:
                    looked.pop(k, None)
            room = _room(world, c)
            if _guarded(world, it, owner_id, room):
                continue
            watchers = _watchers(world, c, room)
            if it.get("object_type") == "phone" and _snoop_prompt(world, c, it, owner_id):
                continue
            if builds(c, f"takes:{it.get('id')}", take_chance(world, c, it, owner_id, watchers)):
                _steal(world, c, it, owner_id, watchers)
                return                                    # one thing at a time


# ── going through a phone ────────────────────────────────────────────────────────────────────────────────────────────

GUESS_CHANCE = 0.05
SECRET_FIND_CHANCE = 0.5
PHONE_SECRET_CATEGORIES = {"infidelity", "finance", "crime", "relationship", "identity", "health"}


def snoop(world, c, owner_id):
    """Go through owner_id's phone, lying here or taken. Returns (ok, why)."""
    from systems import intel
    chars = world.get("characters") or {}
    owner = chars.get(owner_id)
    if not owner:
        return False, "no such person"
    phone, where = intel.phone_of(world, owner_id)
    if not phone:
        return False, f"{owner.get('first_name') or owner.get('name')} has no phone you can get at"
    if where == "carried":
        return False, f"{owner.get('first_name') or owner.get('name')} has their phone on them"
    if where == "placed":
        if phone.get("building_id", c.get("building_id")) != c.get("building_id") or \
                abs((phone.get("x") or 0) - (c.get("x") or 0)) + abs((phone.get("y") or 0) - (c.get("y") or 0)) > REACH + 1:
            return False, "the phone isn't within reach"
        if _guarded(world, phone, owner_id, _room(world, c)):
            return False, f"{owner.get('first_name') or owner.get('name')} is right there"
    elif where != f"held by {c['id']}":
        return False, "someone else has that phone"
    code = intel.phone_code(phone)
    p = intel.start_protocol(world, c, owner, "snoop", where=None)
    name = owner.get("first_name") or owner.get("name")
    if not intel.knows_code(c, owner_id, phone):
        rel = (c.get("relationships") or {}).get(owner_id) or {}
        guess = GUESS_CHANCE + (0.2 if float(rel.get("closeness", rel.get("affection", 0)) or 0) > 60 else 0)
        if random.random() >= guess:
            intel.log(world, p, "found", f"{name}'s phone is locked -- couldn't get in")
            intel.end_protocol(world, c, p, "locked out")
            return False, "it's locked and you don't know the code"
        intel.learn(world, c, "phone_code", owner_id, code, "guessed it", label="phone code")
        intel.log(world, p, "found", f"guessed {name}'s code: {code}")
    for m in list(reversed(owner.get("inbox") or []))[:12]:
        d = m.get("dir", "in")
        other = m.get("from") if d == "in" else m.get("to")
        oname = (chars.get(other) or {}).get("name") or (m.get("metadata") or {}).get("from_name") or other or "someone"
        body = " ".join(str(m.get("body") or "").split())[:200]
        intel.log(world, p, "read", f"{m.get('kind', 'message')} {'from' if d == 'in' else 'to'} {oname}"
                                    + (f": \"{body}\"" if body else ""), with_ids=[other] if other in chars else None)
    for s in owner.get("secrets") or []:
        if s.get("category") in PHONE_SECRET_CATEGORIES and c["id"] not in (s.get("known_by") or []) \
                and builds(c, f"finds:{s.get('id') or s.get('category')}", SECRET_FIND_CHANCE):
            intel.learn(world, c, "secret", owner_id, s.get("content"), "found on their phone",
                        label=f"{s.get('category', 'secret')} secret", secret_id=s.get("id"), category=s.get("category"))
            intel.log(world, p, "found", f"a {s.get('category', '')} secret: {s.get('content')}")
            try:
                from systems.secrets import reveal_secret
                reveal_secret(s, c["id"], world, method="snooped")
            except Exception:                             # noqa: BLE001
                pass
    intel.end_protocol(world, c, p, "done")
    try:
        from systems.action_router import _scaffold, _occupy
        c["activity"] = _occupy(c, world, _scaffold(c, world, "phone_check", interaction="phone_check", duration=180))
        c["activity"]["reason"] = f"going through {name}'s phone"
    except Exception:                                     # noqa: BLE001
        pass
    return True, None


scheduler.register_recurring(OWNER, sweep, SWEEP_S, 7)
