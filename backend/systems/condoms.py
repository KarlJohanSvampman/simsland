"""
systems/condoms.py -- condoms as real things (the "Romantic relationships" spec, Protection and "a used or opened condom
found"; the user, 2026-12-11): bought, kept, used up, and a used one left behind that someone else can find.

  an item       template "condoms" (definitions.json item_templates): a pack, `uses` left, kept with someone's things
                (location "stored"). The corner store sells them; someone who ran out buys a pack on their next
                shopping trip or store visit (c["_needs_condoms"]).
  using one     romances.on_sex_started decides they'd use one (protection_for); with none at hand -- neither of
                them has a pack with them or at home -- it's "none" this time and whoever would have had one notes
                they're out. One is taken from the pack at the start.
  left behind   world["used_condoms"]: where (building, room, in the bin or not), whose (the two), when. In the bin
                most of the time; somewhere else after a quickie, a thrill or a lapse, or away from home.
  found         someone else in that building, taking out the bin or tidying, finds it: they guess whose it is (who
                lives there, who they've seen together) and act on it the way they would -- a parent asks questions,
                a sibling teases, a partner who didn't use one suspects an affair, a gossip passes it on. Goes with
                the toys and the browser history (systems/intimate_item_discovery.py).
"""

import random
from systems.build_up import builds, leans

TEMPLATE = "condoms"
PACK_USES = 12
PACK_PRICE = 12.0
FOUND_KEPT_S = 4 * 86400           # a used one in the bin is gone with the rubbish after a few days
FIND_CHANCE_BIN = 0.02             # per sweep (sweep every SWEEP_S), per person in the building
FIND_CHANCE_ELSEWHERE = 0.08
SWEEP_S = 600
USED_KEPT = 60


def _chars(world):
    return world.get("characters") or {}


def _tick(world):
    return int(world.get("tick", 0) or 0)


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _first(world, cid):
    c = _chars(world).get(cid) or {}
    return str(c.get("name") or "someone").split(" ")[0]


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _remember(world, c, text, importance=0.5, people=None):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=importance, tags=["intimacy", "condom"], tick=_tick(world),
                     people=list(people or []), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


# ── packs ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def packs(c):
    return [i for i in c.get("inventory") or [] if i.get("template_id") == TEMPLATE and int(i.get("uses", 0) or 0) > 0]


def left(c):
    return sum(int(i.get("uses", 0) or 0) for i in packs(c))


def give_pack(world, c, uses=PACK_USES):
    from systems.personal_items import make_item, add_item
    try:
        item = make_item(TEMPLATE, world=world, owner_id=c.get("id"))
    except Exception:                                     # noqa: BLE001
        item = {"id": f"item_{TEMPLATE}_{random.randrange(16 ** 6):06x}", "template_id": TEMPLATE, "name": "Condoms",
                "category": "adult", "states": {}, "owner_id": c.get("id")}
    item.update(uses=int(uses), location="stored", quantity=1)
    add_item(c, item)
    return item


def _at_home(world, c):
    hid = c.get("household_id")
    h = (world.get("households") or {}).get(hid) or {}
    home = h.get("home_id") or h.get("building_id")
    return bool(home) and c.get("building_id") == home


def at_hand(world, a, b):
    """Who has one now: a pack they carry, or one at home if this is their home. (owner, pack) or (None, None)."""
    for c in (a, b):
        for p in packs(c):
            if p.get("location") in ("pocket", "held") or _at_home(world, c):
                return c, p
    return None, None


def take_one(world, a, b):
    """One out of the pack for this time: the owner, or None when there's none at hand."""
    owner, p = at_hand(world, a, b)
    if not owner:
        return None
    p["uses"] = int(p.get("uses", 1)) - 1
    if p["uses"] <= 0:
        owner["inventory"] = [i for i in owner.get("inventory") or [] if i is not p]
        _tell(owner, "That was the last condom in the pack.")
        owner["_needs_condoms"] = True
    return owner


def note_out(world, a, b):
    """They'd have used one and there wasn't one: whoever usually would buys some next time they're out."""
    for c in (a, b):
        if _age(c) >= 16:
            c["_needs_condoms"] = True
            _tell(c, "You didn't have a condom when you wanted one. You could pick some up at the corner store.")


def restock(c, world):
    """A shopping trip or a store visit: a pack if they're out (systems/offgrid.py, systems/venues.py). The line for the
    trip's story, or None."""
    if not c.pop("_needs_condoms", None) or _age(c) < 16:
        return None
    from systems.personal_items import pay_from_wallet
    if not pay_from_wallet(c, world, PACK_PRICE):
        c["_needs_condoms"] = True
        return None
    give_pack(world, c)
    return "Picked up a pack of condoms."


# ── what's left behind ───────────────────────────────────────────────────────────────────────────────────────────────

def leave_used(world, sess, a, b, owner):
    """After a time with a condom: one used, in the bin -- or not."""
    place = str(sess.get("place") or "")
    hasty = sess.get("pace") == "quickie" or set((sess.get("reasons") or {}).values()) & {"thrill", "lapse"}
    away = not (_at_home(world, a) or _at_home(world, b))
    p_elsewhere = 0.1 + (0.25 if hasty else 0) + (0.3 if away else 0) + (0.15 if place not in ("bed", "") else 0)
    where = "elsewhere" if leans(p_elsewhere) else "bin"
    used = world.setdefault("used_condoms", [])
    used.append({"id": f"uc_{_tick(world)}_{random.randrange(16 ** 4):04x}", "building_id": a.get("building_id"),
                 "room_id": a.get("room_id"), "where": where, "by": [a["id"], b["id"]], "owner": (owner or a)["id"],
                 "tick": _tick(world), "found_by": []})
    del used[:-USED_KEPT]


# ── found ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def sweep(world, entry=None):
    used = world.get("used_condoms") or []
    if not used:
        return
    now = _tick(world)
    world["used_condoms"] = used = [u for u in used if now - u["tick"] < FOUND_KEPT_S]
    for u in used:
        if not u.get("building_id"):
            continue
        chance = FIND_CHANCE_BIN if u["where"] == "bin" else FIND_CHANCE_ELSEWHERE
        for f in list(_chars(world).values()):
            if f["id"] in u["by"] or f["id"] in u["found_by"] or f.get("off_grid") or f.get("alive") is False:
                continue
            if f.get("building_id") != u["building_id"] or _age(f) < 8:
                continue
            if (f.get("activity") or {}).get("type") == "sleep":
                continue
            if builds(f, "comes_across_condom", chance):
                found(world, f, u)


def _lives_there(world, c, bid):
    h = (world.get("households") or {}).get(c.get("household_id")) or {}
    return (h.get("home_id") or h.get("building_id")) == bid


def _together_known(world, f, x, y):
    """Does f think of x and y as a couple (or has f seen them together)?"""
    try:
        from systems.romances import find
        r = find(world, x, y, live_only=True)
    except Exception:                                     # noqa: BLE001
        r = None
    if r and not r.get("cheats_on") and r.get("stage") in ("dating", "committed", "engaged", "married"):
        return True
    seen = ((f.get("relationships") or {}).get(x) or {}).get("seen_with") or []
    return y in seen


def guess(world, f, u):
    """Whose f thinks it is: a list of one or two ids."""
    a, b = u["by"]
    if _together_known(world, f, a, b) and (_lives_there(world, _chars(world).get(a, {}), u["building_id"])
                                            or _lives_there(world, _chars(world).get(b, {}), u["building_id"])):
        return [a, b]
    pool = {}
    for c in _chars(world).values():
        if c["id"] == f["id"] or _age(c) < 13 or c.get("alive") is False:
            continue
        w = 0.0
        if _lives_there(world, c, u["building_id"]):
            w += 1.0
        if c["id"] in (a, b):
            w += 2.0                                       # they've been about the house lately, they came home late
        if w:
            pool[c["id"]] = w
    if not pool:
        return [a]
    ids = list(pool)
    return [random.choices(ids, weights=[pool[i] for i in ids])[0]]


def _is_parent(world, p, child):
    if p.get("id") in (child.get("parent_ids") or []):
        return True
    try:
        from systems.child_care import _find_parents_for_child
        return any(x.get("id") == p["id"] for x in _find_parents_for_child(child, world) or [])
    except Exception:                                     # noqa: BLE001
        return p["id"] in (child.get("parent_ids") or [])


def _is_sibling(world, x, y):
    px, py = set(x.get("parent_ids") or []), set(y.get("parent_ids") or [])
    if px & py:
        return True
    labels = set((((x.get("relationships") or {}).get(y["id"]) or {}).get("labels")) or [])
    return bool(labels & {"sibling", "brother", "sister"})


def _raise(world, c, intention, target_id, strength, reason, subject=None):
    try:
        from systems.conversation_motivation import raise_intention
        raise_intention(c, world, intention, target_id=target_id, strength=strength, reason=reason, subject=subject)
    except Exception as exc:                              # noqa: BLE001
        print(f"[condoms] intention: {exc!r}")


def _traits(c):
    return set((c.get("traits") or []) + (c.get("personality_traits") or []))


def found(world, f, u):
    """f found the used condom u: their guess, and what they do about it. Returns what they did."""
    u["found_by"].append(f["id"])
    where = "in the bin" if u["where"] == "bin" else "lying around"
    whose = guess(world, f, u)
    names = " and ".join(_first(world, x) for x in whose)
    f.setdefault("_found_condoms", []).append({"tick": _tick(world), "guess": whose, "true": u["by"]})
    del f["_found_condoms"][:-10]
    if _age(f) < 13:
        _remember(world, f, f"I found something weird {where}. A grown-up thing, I think.", 0.3)
        return "puzzled"
    _remember(world, f, f"I found a used condom {where}. I think it's {names}'s.", 0.55, people=whose)
    try:
        from systems.romances import find, get, _first as _rf
    except Exception:                                     # noqa: BLE001
        find = None
    # a partner who didn't use one: an affair?
    if find:
        for g in whose:
            r = find(world, f["id"], g, live_only=True)
            if not r or r.get("cheats_on"):
                continue
            mine = any(o.get("protection") == "condom" and _tick(world) - int(o.get("tick", 0)) < 4 * 86400
                       for o in (r.get("occasions") or [])[-6:])
            if mine:
                continue                                   # theirs, from the other night
            side = r["sides"][f["id"]]
            if g not in side["suspects"]:
                side["suspects"].append(g)
            side["contentment"]["trust"] = max(0.0, side["contentment"]["trust"] - 1.5)
            side["jealousy_now"] = round(min(1.0, side.get("jealousy_now", 0) + 0.5), 2)
            side.setdefault("triggers", []).append("a condom that wasn't ours")
            try:
                from systems.romances import add_issue, log
                add_issue(world, r, f["id"], "a used condom that wasn't from us")
                log(world, r, f"{_first(world, f['id'])} found a used condom that wasn't theirs", by=f["id"])
            except Exception:                              # noqa: BLE001
                pass
            _raise(world, f, "resolve_tension", g, 0.85, "you found a used condom that wasn't from the two of you",
                   subject="the condom")
            return "suspects"
    for g in whose:
        gc = _chars(world).get(g) or {}
        if _age(gc) < 18 and _is_parent(world, f, gc):
            _raise(world, f, "test_boundaries", g, 0.75, f"you found a used condom and think it's {_first(world, g)}'s: "
                   "find out who with, and whether they're being careful", subject="the condom")
            return "parent_asks"
    for g in whose:
        gc = _chars(world).get(g) or {}
        if _is_sibling(world, f, gc) and _age(f) < 30:
            _raise(world, f, "test_boundaries", g, 0.6, f"tease {_first(world, g)} about the used condom you found",
                   subject="the condom")
            return "sibling_teases"
    if _traits(f) & {"gossip", "gossipy", "nosy", "chatty"}:
        _raise(world, f, "gossip", None, 0.6, f"you found a used condom and think it's {names}'s", subject=names)
        return "gossips"
    try:
        from systems.intimate_item_discovery import apply_creeped_out
        for g in whose:
            if _is_parent(world, _chars(world).get(g) or {}, f):
                apply_creeped_out(f, g, world)             # their parent's: they'd rather not have known
    except Exception:                                     # noqa: BLE001
        pass
    return "noted"


# ── to start with ────────────────────────────────────────────────────────────────────────────────────────────────────

def seed(world):
    """Once: sexually active adults who'd use them already have a pack at home (or in their wallet)."""
    if world.get("_condoms_seeded"):
        return
    world["_condoms_seeded"] = True
    for c in _chars(world).values():
        if _age(c) < 18 or c.get("is_workplace_npc") or packs(c):
            continue
        live = [x for x in c.get("romance_ids") or [] if ((world.get("romances") or {}).get(x) or {}).get("stage")
                in ("exploratory", "dating", "committed", "engaged")]
        chance = 0.65 if live else 0.35 if _traits(c) & {"promiscuous", "flirtatious", "charming"} else 0.12
        if random.random() < chance:
            give_pack(world, c, uses=random.randint(2, PACK_USES))
            if random.random() < 0.3:
                packs(c)[0]["location"] = "pocket"


# ── wiring ───────────────────────────────────────────────────────────────────────────────────────────────────────────

from core import scheduler as _scheduler                  # noqa: E402
def _job(world, entry=None):
    seed(world)
    sweep(world)


_scheduler.register_recurring("condoms", _job, SWEEP_S, offset=137)
