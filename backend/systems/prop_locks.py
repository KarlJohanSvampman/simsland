"""
systems/prop_locks.py -- personal storage: a wardrobe of one's own, locks with keys or a combination, and who may open
what (the user, 2026-12-17).

  personal storage   prop["personal"] = {"owner_id", "kind": "wardrobe" | "safe" | "chest"}. Everyone has a wardrobe in
                     their bedroom (a chest of drawers for a small child): their closet (c["closet"], systems/wardrobe.py)
                     IS what's in it -- the prop's contents are the same list, linked again whenever a process loads
                     the world (link_all). Each household has a safe, in the bedroom of its eldest grown-up.
  a lock             prop["lock"] = {"type": "key" | "combination", "locked": bool, "owner_id", "access": [char ids]}
                     (+ "code": four digits for a combination). Any personal storage can have a key lock fitted
                     (fit_lock). The owner decides who else gets in: give_access hands over a key (key) or tells the
                     code (combination); revoke_access takes the key back -- or changes the code and tells only those
                     still allowed. A code can also be learnt by watching someone open it (systems/spying.py) -- the
                     same as a phone's passcode -- and is kept with what they've found out (systems/intel.py,
                     kind "safe_code").
  opening            may_open(c, prop): unlocked -- anyone; locked -- the owner, those with a key, those who know the
                     current code. Taking out or putting in anything goes through it (systems/storage_use.py,
                     systems/containers.py::collect_item, put_in_container, fetching for an activity). They unlock,
                     take what they came for, and lock it again behind them.
"""

import random
import re

CODE_DIGITS = 4
OPEN_SEEN_S = 20                  # how long "they just opened the safe" stays visible to a watcher


def lock_of(prop):
    return (prop or {}).get("lock") or None


def is_locked(prop):
    lk = lock_of(prop)
    return bool(lk and lk.get("locked"))


def owner_of(prop):
    return ((prop or {}).get("personal") or {}).get("owner_id") or (lock_of(prop) or {}).get("owner_id")


def label(world, prop, for_c=None):
    """'Rebecca's wardrobe', 'your safe', 'the safe'."""
    what = str((prop or {}).get("template") or "storage").replace("_", " ")
    owner = owner_of(prop)
    if owner and for_c is not None and owner == for_c.get("id"):
        return f"your {what}"
    if owner:
        o = (world.get("characters") or {}).get(owner) or {}
        return f"{str(o.get('name') or 'someone').split(' ')[0]}'s {what}"
    return f"the {what}"


def knows_code(c, prop):
    lk = lock_of(prop)
    if not lk or lk.get("type") != "combination":
        return False
    if c.get("id") == lk.get("owner_id"):
        return True
    for s in (c.get("intel") or {}).get("secrets") or []:
        if s.get("kind") == "safe_code" and s.get("prop_id") == prop.get("id") and s.get("value") == lk.get("code"):
            return True
    return False


def has_key(c, prop):
    lk = lock_of(prop)
    return bool(lk and lk.get("type") == "key" and (c.get("id") == lk.get("owner_id") or c.get("id") in (lk.get("access") or [])))


def can_unlock(c, prop):
    lk = lock_of(prop)
    if not lk:
        return True
    return has_key(c, prop) if lk.get("type") == "key" else knows_code(c, prop)


def may_open(c, world, prop, tell=True):
    """Can c get into it now? (unlocking and locking again behind them if they can)"""
    if not is_locked(prop):
        return True
    if can_unlock(c, prop):
        if lock_of(prop).get("type") == "combination":
            c["_opened_lock"] = {"prop_id": prop.get("id"), "tick": world.get("tick", 0)}   # someone watching may catch it
        return True
    if tell:
        lk = lock_of(prop)
        how = "you don't have a key" if lk.get("type") == "key" else "you don't know the combination"
        _tell(c, f"{label(world, prop, c)[0].upper()}{label(world, prop, c)[1:]} is locked -- {how}.")
    return False


def _tell(c, line):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)


def new_code(rng=random):
    return f"{rng.randint(0, 10 ** CODE_DIGITS - 1):0{CODE_DIGITS}d}"


def fit(prop, owner_id, kind="key", rng=random, locked=True):
    """A lock on prop: a key lock, or a combination with a fresh code."""
    prop["lock"] = {"type": kind, "locked": locked, "owner_id": owner_id, "access": []}
    if kind == "combination":
        prop["lock"]["code"] = new_code(rng)
    return prop["lock"]


def tell_code(world, c, prop, how):
    """c now knows the combination (told it, or caught it)."""
    lk = lock_of(prop)
    if not lk or lk.get("type") != "combination":
        return None
    from systems import intel
    return intel.learn(world, c, "safe_code", lk.get("owner_id"), lk.get("code"), how,
                       label=f"{label(world, prop)} combination", prop_id=prop.get("id"))


def _mark(world, prop):
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, prop_ids={prop["id"]})
    except Exception:                                     # noqa: BLE001
        pass


# ── the actions ──────────────────────────────────────────────────────────────────────────────────────────────────

def set_locked(c, world, prop, locked):
    """lock_storage / unlock_storage."""
    lk = lock_of(prop)
    if not lk:
        _tell(c, f"{label(world, prop, c).capitalize()} has no lock" + (" -- you could fit one (fit_lock)."
                                                                       if owner_of(prop) == c.get("id") else "."))
        return False
    if not can_unlock(c, prop):
        return may_open(c, world, prop)
    lk["locked"] = bool(locked)
    if lk.get("type") == "combination" and not locked:
        c["_opened_lock"] = {"prop_id": prop.get("id"), "tick": world.get("tick", 0)}
    _tell(c, f"You {'locked' if locked else 'unlocked'} {label(world, prop, c)}.")
    _mark(world, prop)
    return True


def fit_lock(c, world, prop, kind="key"):
    """Their own storage gets a lock (a key lock, or a combination)."""
    if owner_of(prop) != c.get("id"):
        _tell(c, f"{label(world, prop, c).capitalize()} isn't yours to put a lock on.")
        return False
    if lock_of(prop):
        _tell(c, f"{label(world, prop, c).capitalize()} already has a lock.")
        return False
    fit(prop, c["id"], kind)
    _tell(c, f"You fitted a {'combination ' if kind == 'combination' else ''}lock to {label(world, prop, c)}"
             + (f" -- the code is {prop['lock']['code']}." if kind == "combination" else ". You have the only key."))
    _mark(world, prop)
    return True


def give_access(c, world, prop, other):
    """The owner lets someone in: a key, or the code."""
    lk = lock_of(prop)
    if not lk or owner_of(prop) != c.get("id"):
        _tell(c, f"That's not yours to give access to." if lk else f"{label(world, prop, c).capitalize()} isn't locked.")
        return False
    if other["id"] not in lk.setdefault("access", []):
        lk["access"].append(other["id"])
    first = str(other.get("name") or "them").split(" ")[0]
    if lk.get("type") == "combination":
        tell_code(world, other, prop, f"{str(c.get('name') or '').split(' ')[0]} told me")
        _tell(c, f"You told {first} the combination to {label(world, prop, c)}.")
        _tell(other, f"{str(c.get('name') or '').split(' ')[0]} told you the combination to "
                     f"{label(world, prop, other)}: {lk['code']}.")
    else:
        _tell(c, f"You gave {first} a key to {label(world, prop, c)}.")
        _tell(other, f"{str(c.get('name') or '').split(' ')[0]} gave you a key to {label(world, prop, other)}.")
    _remember(world, other, f"{str(c.get('name') or '').split(' ')[0]} let me into {label(world, prop)}.")
    _mark(world, prop)
    return True


def revoke_access(c, world, prop, other):
    """The owner takes it back: the key, or -- a combination -- a new code, told only to those still allowed."""
    lk = lock_of(prop)
    if not lk or owner_of(prop) != c.get("id"):
        return False
    first = str(other.get("name") or "them").split(" ")[0]
    if other["id"] in (lk.get("access") or []):
        lk["access"].remove(other["id"])
    if lk.get("type") == "combination":
        change_code(c, world, prop, quiet=True)
        _tell(c, f"You changed the combination to {label(world, prop, c)} ({lk['code']}) -- {first} won't get in now.")
    else:
        _tell(c, f"You took your key back from {first}.")
    if (other.get("off_grid") is False or other.get("off_grid") is None):
        _tell(other, f"{str(c.get('name') or '').split(' ')[0]} took away your access to {label(world, prop, other)}.")
    _remember(world, other, f"{str(c.get('name') or '').split(' ')[0]} took away my access to {label(world, prop)}.")
    _mark(world, prop)
    return True


def change_code(c, world, prop, quiet=False):
    """A new combination: whoever's still on the list is told it; everyone else's knowledge is stale."""
    lk = lock_of(prop)
    if not lk or lk.get("type") != "combination" or owner_of(prop) != c.get("id"):
        return False
    lk["code"] = new_code()
    chars = world.get("characters") or {}
    for oid in lk.get("access") or []:
        if chars.get(oid):
            tell_code(world, chars[oid], prop, f"{str(c.get('name') or '').split(' ')[0]} told me the new one")
    if not quiet:
        _tell(c, f"You changed the combination to {label(world, prop, c)}: {lk['code']}.")
    _mark(world, prop)
    return True


def _remember(world, c, text):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=0.35, tags=["access"], tick=world.get("tick", 0), source="social")
    except Exception:                                     # noqa: BLE001
        pass


# ── a watcher catches the code ───────────────────────────────────────────────────────────────────────────────────

def spy_on_code(world, spy, target, p, dist):
    """Watching someone open a combination lock: a chance at the code (systems/spying.py, like a phone's passcode)."""
    op = target.get("_opened_lock") or {}
    if not op or world.get("tick", 0) - (op.get("tick") or 0) > OPEN_SEEN_S or p.get("_lock_rolled") == op.get("tick"):
        return
    p["_lock_rolled"] = op.get("tick")
    from systems.props import get_prop_by_id
    prop = get_prop_by_id(world, op.get("prop_id"))
    if not prop or knows_code(spy, prop):
        return
    chance = 0.4 if dist <= 2 else 0.22 if dist <= 3 else 0.1
    t = {str(x).lower() for x in (spy.get("traits") or []) + (spy.get("physical_traits") or [])}
    chance += 0.12 * len(t & {"observant", "perceptive", "keen_eyesight"})
    from systems import intel
    who = target.get("first_name") or str(target.get("name") or "").split(" ")[0]
    if random.random() < max(0.03, min(0.8, chance)):
        tell_code(world, spy, prop, "watched them open it")
        intel.log(world, p, "saw", f"{who} opened {label(world, prop)} -- caught the combination: {lock_of(prop)['code']}")
    else:
        intel.log(world, p, "saw", f"{who} opened {label(world, prop)} -- couldn't make out the combination")


# ── finding the prop the words mean ──────────────────────────────────────────────────────────────────────────────

def find_prop(c, world, words):
    """'my safe', "Rebecca's wardrobe", 'the chest' -- a personal storage prop (or any lockable one) in their home."""
    from systems.props import get_prop_by_id
    if words and get_prop_by_id(world, words):
        return get_prop_by_id(world, words)
    low = str(words or "").lower()
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    homes = set(hh.get("building_ids") or []) | ({hh.get("home_id")} if hh.get("home_id") else set())
    homes.add(c.get("building_id"))
    chars = world.get("characters") or {}
    best, score = None, 0
    for p in world.get("props") or []:
        if p.get("building_id") not in homes or not (p.get("personal") or p.get("lock")):
            continue
        s = 0
        what = str(p.get("template") or "").replace("_", " ")
        if any(w in low for w in what.split()):
            s += 2
        owner = owner_of(p)
        if owner == c.get("id") and re.search(r"\b(my|mine)\b", low):
            s += 2
        o = chars.get(owner) or {}
        first = str(o.get("name") or "").split(" ")[0].lower()
        if first and first in low:
            s += 3
        if s > score:
            best, score = p, s
    return best


# ── everyone's own storage ───────────────────────────────────────────────────────────────────────────────────────

def _personal(world, owner_id, kind):
    return next((p for p in world.get("props") or [] if (p.get("personal") or {}).get("owner_id") == owner_id
                 and (p.get("personal") or {}).get("kind") == kind), None)


def wardrobe_of(world, c):
    return _personal(world, c.get("id"), "wardrobe")


def _partner_in(world, c, members):
    rels = c.get("relationships") or {}
    for m in members:
        if m.get("id") == c.get("id") or (m.get("age") or 0) < 18:
            continue
        r = rels.get(m["id"]) or {}
        tags = " ".join(str(x) for x in (r.get("labels") or r.get("tags") or [])) + " " + str(r.get("type") or "")
        if re.search(r"spouse|husband|wife|partner|married", tags, re.I) or m.get("id") in (c.get("spouse_id"), c.get("partner_id")):
            return m
    return None


def furnish_all(world):
    """Once at start: a wardrobe in everyone's bedroom (a chest of drawers for a small child), and a safe for each
    household, in its eldest grown-up's bedroom -- then each closet linked to its wardrobe."""
    from systems.home_stock import add_furniture
    chars = world.get("characters") or {}
    rng = random.Random(f"safes:{len(chars)}")
    for hh in (world.get("households") or {}).values():
        if not hh.get("home_id"):
            continue
        members = [chars[m] for m in hh.get("members") or [] if m in chars]
        for m in members:
            if not m.get("bedroom_id") or wardrobe_of(world, m):
                continue
            room = f"{hh['home_id']}:{m['bedroom_id']}"
            kinds = ("chest_of_drawers", "dresser") if (m.get("age") or 30) < 10 else ("wardrobe", "dresser", "chest_of_drawers")
            for tid in kinds:
                p = add_furniture(world, hh, tid, (room,))
                if p:
                    p["personal"] = {"owner_id": m["id"], "kind": "wardrobe"}
                    p["added_by"] = "personal_storage"
                    _mark(world, p)
                    break
        adults = sorted([m for m in members if (m.get("age") or 0) >= 18 and m.get("bedroom_id")],
                        key=lambda m: -(m.get("age") or 0))
        if adults and not any((p.get("personal") or {}).get("kind") == "safe" and p.get("household_id") == hh.get("id")
                              for p in world.get("props") or []):
            head = adults[0]
            p = add_furniture(world, hh, "safe", (f"{hh['home_id']}:{head['bedroom_id']}",))
            if p:
                p["personal"] = {"owner_id": head["id"], "kind": "safe"}
                p["added_by"] = "personal_storage"
                fit(p, head["id"], "combination", rng=rng, locked=True)
                partner = _partner_in(world, head, members)
                if partner:
                    p["lock"]["access"].append(partner["id"])
                    tell_code(world, partner, p, f"{str(head.get('name') or '').split(' ')[0]} told me")
                _mark(world, p)
    link_all(world)


def link_all(world):
    """Each wardrobe holds its owner's closet -- the same list (every process links it again on load)."""
    from systems.wardrobe import ensure_closet
    chars = world.get("characters") or {}
    for p in world.get("props") or []:
        per = p.get("personal") or {}
        if per.get("kind") != "wardrobe":
            continue
        c = chars.get(per.get("owner_id"))
        if not c:
            continue
        closet = ensure_closet(world, c)
        p["items"] = closet
        p["capacity"] = max(40, len(closet) + 10)
        p["accepted_categories"] = ["clothing"]


def route(c, world, action_type, action):
    """lock_storage | unlock_storage | fit_lock | give_access | revoke_access | change_combination."""
    from systems.props import get_prop_by_id
    target = action.get("target") or action.get("target_id") or ""
    words = f"{action.get('about') or action.get('detail') or ''} {action.get('target_description') or ''}"
    chars = world.get("characters") or {}
    if action_type in ("give_access", "revoke_access"):
        other = chars.get(target)
        if not other:
            from systems.conditional_demands import _person_named
            other = _person_named(world, f"{target} {words}", exclude={c.get("id")})
        prop = find_prop(c, world, words) or next((p for p in world.get("props") or []
                                                   if owner_of(p) == c.get("id") and p.get("lock")), None)
        if not other or not prop:
            _tell(c, "Who, and to what? (give_access | person | 'my safe' / 'my wardrobe')")
            return False
        return (give_access if action_type == "give_access" else revoke_access)(c, world, prop, other)
    prop = get_prop_by_id(world, target) if target else None
    prop = prop if prop and (prop.get("personal") or prop.get("lock") or action_type == "fit_lock") else find_prop(c, world, f"{target} {words}")
    if not prop:
        _tell(c, "There's nothing like that here to lock or unlock.")
        return False
    if action_type in ("lock_storage", "unlock_storage"):
        return set_locked(c, world, prop, action_type == "lock_storage")
    if action_type == "fit_lock":
        return fit_lock(c, world, prop, "combination" if re.search(r"combination|code|digit", words, re.I) else "key")
    if action_type == "change_combination":
        return change_code(c, world, prop)
    return False


def prop_label_for(c, world, prop):
    """How a personal or locked prop reads in their turn: "Rebecca's wardrobe (locked)", "your safe (locked -- you know
    the code)"."""
    if not (prop.get("personal") or prop.get("lock")):
        return None
    lab = label(world, prop, c)
    lk = lock_of(prop)
    if not lk:
        return lab
    if not lk.get("locked"):
        return f"{lab} (unlocked)"
    how = ("you have a key" if has_key(c, prop) else "no key") if lk.get("type") == "key" else \
        ("you know the code" if knows_code(c, prop) else "combination lock")
    return f"{lab} (locked -- {how})"


def owned_line(c, world):
    """Their own lockable storage, and who else can get in."""
    chars = world.get("characters") or {}
    bits = []
    for p in world.get("props") or []:
        if owner_of(p) != c.get("id") or not lock_of(p):
            continue
        lk = lock_of(p)
        who = [str((chars.get(o) or {}).get("name") or "?").split(" ")[0] for o in lk.get("access") or []]
        bits.append(f"{label(world, p, c)} -- {'locked' if lk.get('locked') else 'unlocked'}"
                    + (f", code {lk['code']}" if lk.get("type") == "combination" else "")
                    + (f"; {', '.join(who)} can get in too" if who else "; only you can get in"))
    return ("Your locks: " + "; ".join(bits) + ".") if bits else None
