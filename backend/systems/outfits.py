"""
systems/outfits.py -- dressing for the occasion, style, and what others make of it (the user, 2026-12-17).

  Occasion   work (smart or casual, by the job), school, sport, swim, formal, going out, outdoors, home. Known ahead:
             a shift or a plan within the hour (sweep); at the door: whatever they're leaving for (on_departure);
             at home: exercise.
  Does it fit?  fits(c, occasion): nothing dirty, nothing that's wrong for it (pyjamas to work, a suit to the gym), the
             right kind of clothes (tags), and -- the more they care about style -- smart enough.
  Choosing   when it doesn't fit and there's time, they're given up to three outfits from their own closet, put
             together for the occasion (options()), to pick with change_outfit; with no time (at the door, or nobody
             picked) the best one for them is put on (auto_dress). Someone with no eye for style just grabs something.
  Changing   change_outfit walks them to their room (their closet is there) and takes a few minutes. What came off goes
             back in the closet -- or, for a messy one, on the floor, where it stays until it's picked up or the
             laundry's done (systems/wardrobe.py collects it).
  Style      c["style_sense"] 0-1 (seeded per character), "fashion_conscious" for the keenest; c["self_confidence"]
             (already there) for how much a remark gets to them.
  Others     a stylish or new outfit can earn a compliment, the same thing day after day (or worn-out, dirty clothes) a
             tease -- conversation topics appearance.outfit_compliment / appearance.outfit_tease
             (systems/conversation_topics.py), and the note on the person in view (social/context.py). Said, it
             lands: confidence up or down, a memory, and for a tease about never having anything new, a wish to buy
             some clothes.

c["outfit_log"] = [{"day", "sig", "names", "style"}]   what they wore, day by day (14 days)
c["_outfit_choice"] = {"occasion", "label", "options", "due_tick", "made_tick"}   a pending choice
"""

import random
import re
import zlib
from systems.build_up import builds

OWNER = "outfits"
CORE = ("torso", "legs", "feet")
TOPS = ("torso", "undershirt")
LOG_DAYS = 14
CHOICE_AHEAD_S = 60 * 60            # a shift or a plan this close: time to think about what to wear
CHANGE_MINUTES = 4

OCCASIONS = {
    "work_smart":  {"label": "work",               "want": {"formal", "work"},    "avoid": {"sleep", "sport", "swim", "summer"}, "style": 0.6},
    "work_casual": {"label": "work",               "want": {"casual", "work"},    "avoid": {"sleep", "swim"},                     "style": 0.0},
    "school":      {"label": "school",             "want": {"casual", "school"},  "avoid": {"sleep", "swim", "formal"},           "style": 0.0},
    "sport":       {"label": "exercise",           "want": {"sport", "athletic"}, "avoid": {"formal", "sleep"},                   "style": 0.0},
    "swim":        {"label": "swimming",           "want": {"swim"},               "avoid": {"formal"},                            "style": 0.0},
    "formal":      {"label": "a formal occasion",  "want": {"formal", "special_event"}, "avoid": {"sport", "sleep", "swim", "summer"}, "style": 0.65},
    "going_out":   {"label": "going out",          "want": {"casual", "formal"},  "avoid": {"sleep", "sport", "swim"},            "style": 0.5},
    "outdoor":     {"label": "being outdoors",     "want": {"outdoor", "casual"}, "avoid": {"formal", "sleep"},                   "style": 0.0},
    "errand":      {"label": "going out",          "want": {"casual"},             "avoid": {"sleep", "swim"},                     "style": 0.0},
    "home":        {"label": "being at home",      "want": {"casual", "home"},    "avoid": set(),                                  "style": 0.0},
}

_SMART_INDUSTRIES = {"finance", "legal", "law", "banking", "insurance", "real estate", "government", "administration",
                     "administrative", "business", "consulting", "marketing", "media", "education", "politics"}
_KEYWORDS = [
    ("formal", r"wedding|funeral|gala|interview|church|mass|ceremony|graduation|court|award|opera|ball\b|memorial"),
    ("swim", r"swim|pool|beach|water polo|diving"),
    ("sport", r"gym|workout|work out|training|practice|match|game|football|soccer|basketball|tennis|run|jog|yoga|"
              r"fitness|martial|boxing|climb|dance class|volleyball|hockey|bowling|cycling|exercise|sport"),
    ("outdoor", r"hike|hiking|camp|fishing|hunting|garden|picnic|outdoor|walk in the"),
    ("going_out", r"party|dinner|date|bar\b|club|restaurant|concert|cinema|movie|theat|show|drinks|birthday|"
                  r"celebration|visit|gig|reception|night out|cafe|coffee"),
]
_ERRANDS = {"shopping", "errand", "bank", "pharmacy", "doctor", "dentist", "mall", "post_office", "grocery"}


# ── traits ───────────────────────────────────────────────────────────────────────────────────────────────────────

def style_sense(c):
    """0-1: how much they care about (and have an eye for) what they wear. Seeded once per character."""
    if c.get("style_sense") is None:
        rng = random.Random(f"style:{c.get('id')}")
        s = rng.betavariate(2.2, 2.6)
        tr = set(c.get("traits") or []) | set(c.get("personality_traits") or [])
        if tr & {"vain", "fashionable", "flamboyant", "artistic", "creative", "trendy"}:
            s = min(1.0, s + 0.25)
        if tr & {"lazy", "slob", "messy", "frugal", "absent_minded"}:
            s = max(0.0, s - 0.15)
        age = c.get("age") or 30
        if age < 10:
            s *= 0.5
        c["style_sense"] = round(s, 2)
        if s >= 0.72 and "fashion_conscious" not in (c.get("traits") or []):
            c.setdefault("traits", []).append("fashion_conscious")
    return float(c["style_sense"])


def confidence(c):
    try:
        return float(c.get("self_confidence") if c.get("self_confidence") is not None else 0.5)
    except (TypeError, ValueError):
        return 0.5


# ── items ────────────────────────────────────────────────────────────────────────────────────────────────────────

def tags(item):
    return set((item or {}).get("tags") or [])


def effective_style(item, wearer=None):
    """An item's style, as worn: dirt and wear take it down, and so does a bad fit on the wearer."""
    base = item.get("style")
    try:
        base = float(base) if base is not None else 0.5
    except (TypeError, ValueError):
        base = 0.5
    cond = item.get("condition")
    cond = 1.0 if cond is None else max(0.0, min(1.0, float(cond)))
    s = base * (0.55 + 0.45 * cond)
    if wearer is not None:
        from systems.clothing_size import style_factor
        s *= style_factor(wearer, item)
    return s * 0.5 if item.get("dirty") else s


def _name(item):
    return (item.get("name") or str(item.get("template_id") or "something").replace("_", " ")).lower()


def worn_core(c):
    worn = c.get("worn") or {}
    return {s: worn.get(s) for s in ("torso", "undershirt", "legs", "feet", "outerwear") if worn.get(s)}


def outfit_style(items, wearer=None):
    items = [i for i in items if i]
    return sum(effective_style(i, wearer) for i in items) / len(items) if items else 0.0


def signature(c):
    """What makes an outfit recognisable: the top and the bottom."""
    w = worn_core(c)
    top = w.get("torso") or w.get("undershirt")
    return "|".join(str((i or {}).get("template_id") or "-") for i in (top, w.get("legs")))


def describe(items):
    order = {"outerwear": 0, "torso": 1, "undershirt": 2, "legs": 3, "feet": 4}
    items = sorted([i for i in items if i], key=lambda i: order.get(i.get("slot"), 9))
    return ", ".join(_name(i) for i in items) or "nothing much"


# ── the occasion ─────────────────────────────────────────────────────────────────────────────────────────────────

def work_occasion(c):
    job = c.get("job") if isinstance(c.get("job"), dict) else {}
    ind = str(job.get("industry") or "").lower()
    phys = job.get("physical_demand") or 0
    soc = job.get("social_demand") or 0
    title = str(job.get("title") or "").lower()
    if phys >= 50:
        return "work_casual"
    if ind in _SMART_INDUSTRIES or soc >= 60 or re.search(r"manager|director|clerk|agent|officer|host|lawyer|"
                                                           r"accountant|consultant|teacher|executive|analyst", title):
        return "work_smart"
    return "work_casual"


def occasion_of_text(text):
    t = str(text or "").lower().replace("_", " ")
    for occ, rx in _KEYWORDS:
        if re.search(rx, t):
            return occ
    return None


def occasion_for_reason(c, world, reason):
    """What a trip out is, dress-wise."""
    r = str(reason or "")
    base = r.split(":")[0]
    if base == "work":
        return work_occasion(c)
    if base == "school":
        return "school"
    if base == "interview":
        return "formal"
    if base in ("gym", "sport", "practice"):
        return "sport"
    if base == "event":
        ev = ((world.get("social_projects") or {}).get(r.split(":", 1)[-1]) or {})
        return occasion_of_text(f"{ev.get('title', '')} {ev.get('type', '')} {ev.get('kind', '')}") or "going_out"
    if base in ("leisure", "watch"):
        trip = c.get("_leisure_trip") or {}
        occ = occasion_of_text(f"{r} {trip.get('label', '')} {trip.get('activity', '')}")
        if base == "watch" and occ == "sport":
            return "going_out"                            # watching a match, not playing in it
        return occ or "going_out"
    if base in _ERRANDS or base in ("hospital", "jail", "cps_care"):
        return "errand"
    return occasion_of_text(r) or "errand"


def upcoming(c, world):
    """(occasion, label, start_tick) for what's coming up within the hour, or None."""
    cal = world.get("calendar") or {}
    now = cal.get("minute_of_day")
    if now is None:
        return None
    tick = world.get("tick", 0)
    try:
        from systems.offgrid import _todays_schedule_blocks
        blocks = _todays_schedule_blocks(c, world)
    except Exception:                                     # noqa: BLE001
        blocks = []
    best = None
    home = c.get("home_id") or ((world.get("households") or {}).get(c.get("household_id")) or {}).get("home_id")
    for b in blocks:
        try:
            h, m = (int(x) for x in str(b.get("start") or "").split(":")[:2])
        except ValueError:
            continue
        start = h * 60 + m
        if not (now < start <= now + CHOICE_AHEAD_S // 60):
            continue
        act = str(b.get("activity") or "")
        if act == "work":
            if not c.get("employed"):
                continue
            occ, label = work_occasion(c), "work"
        elif act == "school":
            occ, label = "school", "school"
        elif b.get("date") and (b.get("target_building") not in (None, home) or b.get("source") in ("leisure", "event")):
            label = b.get("label") or act.replace("_", " ")
            occ = occasion_of_text(f"{label} {act}") or "going_out"
        else:
            continue
        if best is None or start < best[2]:
            best = (occ, label, start)
    if not best:
        return None
    return best[0], best[1], tick + (best[2] - now) * 60


# ── does it fit ──────────────────────────────────────────────────────────────────────────────────────────────────

def fits(c, occasion):
    """(True, None) or (False, why)."""
    spec = OCCASIONS.get(occasion) or OCCASIONS["errand"]
    w = worn_core(c)
    top = w.get("torso") or w.get("undershirt")
    if not top or not w.get("legs"):
        return False, "you're not dressed"
    from systems.clothing_size import wearable
    small = [i for i in w.values() if not wearable(c, i)]
    if small:
        return False, f"your {_name(small[0])} doesn't fit you any more"
    if occasion != "home":
        dirty = [i for i in w.values() if i.get("dirty") and i.get("slot") != "feet"]
        if dirty:
            return False, f"your {_name(dirty[0])} is dirty"
        if not w.get("feet") and occasion not in ("swim",):
            return False, "you've no shoes on"
    for i in w.values():
        if tags(i) & spec["avoid"] and not (tags(i) & spec["want"]):
            return False, f"{_name(i)} isn't right for {spec['label']}"
    if spec["want"] and occasion not in ("home", "errand", "going_out"):
        if not (tags(w["legs"]) & spec["want"]) and not (tags(top) & spec["want"]):
            return False, f"what you have on isn't for {spec['label']}"
    need = spec["style"] * (0.5 + 0.6 * style_sense(c))
    if need and outfit_style(list(w.values()), c) < need:
        return False, f"what you have on isn't smart enough for {spec['label']}"
    return True, None


# ── putting outfits together ─────────────────────────────────────────────────────────────────────────────────────

def _score(c, item, occasion, recent):
    spec = OCCASIONS.get(occasion) or OCCASIONS["errand"]
    t = tags(item)
    s = 2.0 * len(t & spec["want"]) - 6.0 * (bool(t & spec["avoid"]) and not (t & spec["want"]))
    if "sleep" in t and occasion != "home" and not (t & (spec["want"] - {"casual"})):
        s -= 8                                             # sweatpants: for the gym, not for going out
    s += (1 + 3 * style_sense(c)) * effective_style(item, c)
    if item.get("dirty"):
        s -= 6 if occasion != "home" else 1
    if item.get("template_id") in recent:
        s -= 1.5 * style_sense(c)                          # wore it lately: the stylish want something else
    return s


def _recent_templates(c, days=2):
    out = set()
    for e in (c.get("outfit_log") or [])[-days:]:
        out |= set(str(e.get("sig") or "").split("|"))
    return out


def options(c, world, occasion, n=3):
    """Up to n distinct outfits from their closet for the occasion: [{"id": "A", "items": [...], "label", "style"}]."""
    from systems.wardrobe import ensure_closet
    closet = [i for i in ensure_closet(world, c) if isinstance(i, dict) and i.get("slot")]
    recent = _recent_templates(c)
    worn = c.get("worn") or {}
    by = {}
    for slot in ("top", "legs", "feet", "outerwear"):
        from systems.clothing_size import wearable
        # a top is a shirt (torso); a vest or a sports top (undershirt) only for sport or swimming -- live 2026-12-17
        # the boys went to school in a tank top and a compression shirt
        top_slots = TOPS if occasion in ("sport", "swim") else ("torso",)
        pool = [i for i in closet if (i.get("slot") in top_slots if slot == "top" else i.get("slot") == slot)
                and wearable(c, i)]
        if slot == "top" and not pool:
            pool = [i for i in closet if i.get("slot") in TOPS and wearable(c, i)]
        cur = worn.get(slot) if slot != "top" else (worn.get("torso") or (worn.get("undershirt") if top_slots == TOPS else None))
        if cur and wearable(c, cur):
            pool.append(cur)                              # what they have on can stay part of it
        pool.sort(key=lambda i: _score(c, i, occasion, recent), reverse=True)
        by[slot] = pool
    if not by["top"] or not by["legs"]:
        return []
    cold = _cold(world)
    outs, seen = [], set()
    combos = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 1), (2, 0, 0), (0, 2, 1)]
    for ti, li, fi in combos:
        if len(outs) >= n:
            break
        top = by["top"][min(ti, len(by["top"]) - 1)]
        legs = by["legs"][min(li, len(by["legs"]) - 1)]
        feet = by["feet"][min(fi, len(by["feet"]) - 1)] if by["feet"] and occasion != "swim" else None
        outer = None
        if by["outerwear"] and (cold or (occasion in ("formal", "work_smart") and style_sense(c) > 0.5)):
            cand = by["outerwear"][0]
            if not (tags(cand) & OCCASIONS[occasion]["avoid"]):
                outer = cand
        key = (top.get("id"), legs.get("id"), (feet or {}).get("id"))
        if key in seen:
            continue
        seen.add(key)
        items = [x for x in (top, legs, feet, outer) if x]
        outs.append({"id": "ABC"[len(outs)], "items": [x["id"] for x in items], "label": describe(items),
                     "style": round(outfit_style(items, c), 2)})
    return outs


def _cold(world):
    temp = (world.get("weather") or {}).get("temperature_c")
    return isinstance(temp, (int, float)) and temp < 12


def _pick_for(c, opts, rng=random):
    """Without a choice made: the keen take the best; the rest grab one of the first two."""
    if not opts:
        return None
    if style_sense(c) >= 0.5 or len(opts) == 1:
        return opts[0]
    return rng.choice(opts[:2])


# ── changing ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _take_from_closet_or_worn(c, item_id):
    closet = c.get("closet") or []
    for i in closet:
        if i.get("id") == item_id:
            closet.remove(i)
            return i
    for slot, i in (c.get("worn") or {}).items():
        if i and i.get("id") == item_id:
            return i                                       # already on
    return None


def _leaves_it_out(c, rng=random):
    try:
        from systems.litter import leave_chance
        return builds(c, "leaves_clothes", leave_chance(c))
    except Exception:                                     # noqa: BLE001
        return False


def _drop_on_floor(c, world, item):
    """A messy one leaves what came off lying in their room (systems/wardrobe.py's laundry picks it up)."""
    item.update(location="placed", x=c.get("x", 0), y=c.get("y", 0), building_id=c.get("building_id"),
                room_id=c.get("room_id"), placed_by=c.get("id"), left_by=c.get("id"), owner_id=item.get("owner_id") or c.get("id"),
                placed_at_tick=world.get("tick", 0), dirty=True)
    world.setdefault("placed_items", {})[item["id"]] = item
    try:
        from sim_loop import _mark_dirty
        _mark_dirty(world, placed_item_ids={item["id"]})
    except Exception:                                     # noqa: BLE001
        pass


def wear(c, world, option, occasion=None, rng=random, at_home=True):
    """Put the option on: what's in the way comes off (into the closet, or on the floor), dirty underwear/socks too."""
    from systems.clothing import ensure_worn, recompute_nudity_state
    from systems.wardrobe import ensure_closet, _pick
    ensure_worn(c)
    closet = ensure_closet(world, c)
    want = []
    for iid in option.get("items") or []:
        it = _take_from_closet_or_worn(c, iid)
        if it:
            want.append(it)
    if not want:
        return []
    new_ids = {i["id"] for i in want}
    slots = {i.get("slot") for i in want}
    if slots & set(TOPS):
        slots |= set(TOPS)
    for s in ("underwear", "socks"):
        cur = c["worn"].get(s)
        if cur and cur.get("dirty"):
            slots.add(s)
    messy = at_home and _leaves_it_out(c, rng)
    left = []
    for s in list(slots):
        cur = c["worn"].get(s)
        if cur and cur.get("id") not in new_ids:
            c["worn"][s] = None
            if messy and cur.get("slot") in ("torso", "legs", "undershirt", "socks", "underwear"):
                _drop_on_floor(c, world, cur)
                left.append(_name(cur))
            else:
                closet.append(cur)
    for it in want:
        c["worn"][it.get("slot")] = it
        it["location"] = "worn"
    for s in ("underwear", "socks"):                       # fresh ones where they took the old off
        if not c["worn"].get(s):
            fresh = _pick(closet, s, False, rng, c)
            if fresh:
                closet.remove(fresh)
                c["worn"][s] = fresh
    recompute_nudity_state(c)
    log_today(c, world)
    c.pop("_outfit_choice", None)
    if left:
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"You left your {', '.join(left)} on the floor.")
    return want


def auto_dress(c, world, occasion, why="", rng=random, at_home=False):
    """No time to think about it (at the door), or no choice made: the best fit for them goes on. True if they changed."""
    ok, _ = fits(c, occasion)
    if ok:
        return False
    pending = c.get("_outfit_choice") or {}
    opts = pending.get("options") if pending.get("occasion") == occasion else None
    opts = opts or options(c, world, occasion)
    pick = _pick_for(c, opts, rng)
    if not pick:
        return False
    put = wear(c, world, pick, occasion, rng=rng, at_home=at_home)
    if put:
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"You changed into {pick['label']}{' ' + why if why else ''}.")
    return bool(put)


# ── the choice ───────────────────────────────────────────────────────────────────────────────────────────────────

def offer(c, world, occasion, label, due_tick):
    """Their own call, with time to make it: up to three outfits for the occasion, picked with change_outfit."""
    opts = options(c, world, occasion)
    if not opts:
        return None
    ok, why = fits(c, occasion)
    c["_outfit_choice"] = {"occasion": occasion, "label": label, "options": opts, "due_tick": due_tick,
                           "made_tick": world.get("tick", 0), "why": why}
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(c, world, "outfit_choice", {"line": choice_line(c, world)})
    except Exception:                                     # noqa: BLE001
        pass
    return c["_outfit_choice"]


def choice_line(c, world):
    ch = c.get("_outfit_choice")
    if not ch:
        return None
    left = max(0, int((ch.get("due_tick", 0) - world.get("tick", 0)) / 60))
    opts = "; ".join(f"{o['id']}) {o['label']}" for o in ch.get("options") or [])
    return (f"You've got {ch.get('label')} in about {left} minutes and {ch.get('why') or 'you might want to change'}. "
            f"What will you wear? {opts}. (change_outfit with A, B or C -- or say what you'd rather wear.)")


def match_option(c, world, words):
    """'A' / 'the second one' / 'something smart' -> an option (offered or made up on the spot), or None."""
    ch = c.get("_outfit_choice") or {}
    opts = ch.get("options") or []
    w = str(words or "").strip().lower()
    m = re.match(r"^\(?([abc])\)?\b", w) or re.search(r"\boption\s*([abc])\b", w)
    if m:
        return next((o for o in opts if o["id"].lower() == m.group(1)), None), ch.get("occasion")
    for idx, word in enumerate(("first", "second", "third")):
        if word in w and idx < len(opts):
            return opts[idx], ch.get("occasion")
    for o in opts:
        if w and any(part.strip() and part.strip() in w for part in o["label"].split(",")):
            return o, ch.get("occasion")
    occ = (occasion_of_text(w) or ("formal" if re.search(r"smart|suit|dress up|nice", w) else None)
           or ("home" if re.search(r"comfy|comfortable|lounge|relax", w) else None)
           or ch.get("occasion") or "going_out")
    opts = options(c, world, occ, n=1)
    return (opts[0] if opts else None), occ


def _room_spot(c, world):
    """Where their closet is: their wardrobe (systems/prop_locks.py), else their bedroom, in their home."""
    try:
        from systems.prop_locks import wardrobe_of
        wr = wardrobe_of(world, c)
        if wr:
            return {"x": wr.get("x", 0), "y": wr.get("y", 0), "building_id": wr.get("building_id"), "room_id": wr.get("room_id")}
    except Exception:                                     # noqa: BLE001
        pass
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    if not c.get("bedroom_id") or not hh.get("home_id"):
        return None
    try:
        from systems.room_targets import _building_and_rooms, _world_point
        building, rooms = _building_and_rooms(world, hh.get("home_id"))
        room = next((r for r in rooms or [] if r.get("id") == c["bedroom_id"]), None)
        if not building or not room:
            return None
        x, y = _world_point(building, room)
        return {"x": x, "y": y, "building_id": hh.get("home_id"), "room_id": f"{hh.get('home_id')}:{room.get('id')}"}
    except Exception:                                     # noqa: BLE001
        return None


def start_change(c, world, option, occasion):
    """change_outfit: to their room, a few minutes, then it's on. Away from home: they can't."""
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    homes = set(hh.get("building_ids") or []) | ({hh.get("home_id")} if hh.get("home_id") else set())
    if c.get("off_grid") or c.get("building_id") not in homes:
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            "Your clothes are at home -- you can't change here.")
        return False
    from systems.action_router import _scaffold, _occupy
    act = _scaffold(c, world, "change_outfit", interaction="change_clothes", duration=CHANGE_MINUTES * 60)
    act["option"] = option
    act["occasion"] = occasion
    act["spot"] = _room_spot(c, world)
    c["activity"] = _occupy(c, world, act)
    return True


def execute(c, world, act):
    """The change_outfit activity: walk to their room, change, done. False when over."""
    spot = act.get("spot")
    if spot and act.get("phase") in (None, "walking", "start") and not act.get("_arrived"):
        if abs(c.get("x", 0) - spot["x"]) + abs(c.get("y", 0) - spot["y"]) > 1.6 and not act.get("_route_failed"):
            if c.get("is_moving"):
                return True
            from systems.navigation import plan_character_route
            c["move_target"] = {"x": spot["x"], "y": spot["y"], "target_type": "room"}
            if plan_character_route(world, c, spot["x"], spot["y"]):
                from systems.movement import start_moving
                c["animation_state"] = "walk"
                start_moving(c, world)
                return True
            act["_route_failed"] = True
        act["_arrived"] = True
        act["_change_started"] = world.get("tick", 0)
        c["animation_state"] = "change_clothes"
        return True
    started = act.get("_change_started")
    if started is None:
        act["_change_started"] = world.get("tick", 0)
        return True
    if world.get("tick", 0) - started < CHANGE_MINUTES * 60:
        return True
    put = wear(c, world, act.get("option") or {}, act.get("occasion"), at_home=True)
    from systems.occupancy import interrupt_activity
    interrupt_activity(c, world, reason=f"changed into {(act.get('option') or {}).get('label', 'something else')}"
                       if put else "nothing to change into", outcome="completed" if put else "interrupted")
    return False


# ── the log ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _today(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"


def log_today(c, world):
    """What they're wearing today (the last thing put on for the day out wins)."""
    sig = signature(c)
    if sig == "-|-":
        return
    w = worn_core(c)
    if any("sleep" in tags(i) for i in w.values()):
        return
    log = c.setdefault("outfit_log", [])
    entry = {"day": _today(world), "sig": sig, "names": describe(w.values()), "style": round(outfit_style(w.values()), 2)}
    if log and log[-1].get("day") == entry["day"]:
        log[-1] = entry
    else:
        log.append(entry)
    del log[:-LOG_DAYS]


def repeat_days(c):
    """Of their last few days, on how many did they wear today's top and bottom (or near enough)?"""
    log = c.get("outfit_log") or []
    if len(log) < 3:
        return 0
    sig = log[-1].get("sig") or ""
    top, legs = (sig.split("|") + ["", ""])[:2]
    n = 0
    for e in log[-5:]:
        t2, l2 = (str(e.get("sig") or "").split("|") + ["", ""])[:2]
        n += int(_similar(top, t2) and _similar(legs, l2))
    return n


def _similar(a, b):
    return a == b or (a.split("_")[0] == b.split("_")[0] and a.split("_")[0] in ("tshirt", "jeans", "shirt"))


def variety(c):
    """How many different outfits in the last week."""
    return len({e.get("sig") for e in (c.get("outfit_log") or [])[-7:]})


# ── what others make of it ───────────────────────────────────────────────────────────────────────────────────────

def notable(viewer, wearer, world):
    """(kind, text) -- what about wearer's clothes stands out to viewer today, or None.
    kind: "compliment" (stylish, or something new) | "tease" (the same thing again, worn out, dirty)."""
    if not wearer or wearer.get("is_nude") or not worn_core(wearer):
        return None
    w = worn_core(wearer)
    if any("sleep" in tags(i) for i in w.values()):
        return None
    eye = style_sense(viewer)
    first = str(wearer.get("name") or "they").split(" ")[0]
    style = outfit_style(w.values(), wearer)
    today = _today(world)
    new = [i for i in w.values() if i.get("acquired_day") and i.get("acquired_day") >= _days_ago(world, 3)
           and (i.get("times_worn") or 0) <= 2]
    worn_out = [i for i in w.values() if (i.get("condition") if i.get("condition") is not None else 1) < 0.3]
    dirty = [i for i in w.values() if i.get("dirty") and i.get("slot") != "feet"]
    rep = repeat_days(wearer)
    if new and eye >= 0.3:
        return "compliment", f"{first} has something new on -- {_name(new[0])}."
    if style >= 0.68 and eye >= 0.35:
        return "compliment", f"{first} looks sharp today ({describe(w.values())})."
    if rep >= 4:
        return "tease", (f"{first} is in the same {describe([w.get('torso') or w.get('undershirt'), w.get('legs')])} "
                         f"again -- most days lately. Do they ever buy new clothes?")
    if worn_out:
        return "tease", f"{first}'s {_name(worn_out[0])} is looking worn out."
    from systems.clothing_size import fit_word
    snug = [i for i in w.values() if fit_word(wearer, i) in ("tight", "loose")]
    if snug and eye >= 0.5:
        return "tease", f"{first}'s {_name(snug[0])} looks a bit {fit_word(wearer, snug[0])} on them."
    if dirty and eye >= 0.4:
        return "tease", f"{first}'s {_name(dirty[0])} could do with a wash."
    return None


def _days_ago(world, n):
    cal = world.get("calendar") or {}
    try:
        import datetime
        d = datetime.date(int(cal.get("year")), int(cal.get("month")), int(cal.get("day"))) - datetime.timedelta(days=n)
        return f"{d.year}-{d.month}-{d.day}"
    except Exception:                                     # noqa: BLE001
        return ""


def would_say(viewer, wearer, kind, world):
    """Would viewer bring it up? Compliments from the warm and the stylish; teasing from the blunt, the close, kids."""
    tr = set(viewer.get("traits") or []) | set(viewer.get("personality_traits") or [])
    seed = zlib.crc32(f"{viewer.get('id')}|{wearer.get('id')}|{_today(world)}|{kind}".encode()) % 100 / 100.0
    if kind == "compliment":
        p = 0.25 + 0.4 * style_sense(viewer) + (0.2 if tr & {"kind", "friendly", "warm", "flirty", "charming",
                                                             "agreeable", "romantic"} else 0)
        return seed < p
    p = 0.12 + (0.35 if tr & {"blunt", "tactless", "mean", "rude", "sarcastic", "playful", "teasing", "bully",
                               "arrogant", "mischievous"} else 0)
    if (viewer.get("age") or 30) < 16:
        p += 0.2
    if tr & {"kind", "polite", "shy", "empathetic"}:
        p -= 0.1
    return seed < p


def observer_line(viewer, wearer, world):
    """For viewer's own turn, about the person in view."""
    got = notable(viewer, wearer, world)
    if not got:
        return None
    kind, text = got
    if kind == "compliment":
        return text + (" You could say so." if would_say(viewer, wearer, kind, world) else "")
    return text + (" You could rib them about it." if would_say(viewer, wearer, kind, world) else "")


_CLOTHES_WORDS = re.compile(r"\b(outfit|shirt|dress|jeans|trousers|pants|jacket|hoodie|clothes|wearing|wear|look(s|ing)? "
                            r"(great|good|nice|sharp|smart|amazing|lovely|stylish|fancy)|new (top|shoes|look)|"
                            r"same (clothes|thing|shirt|outfit)|buy (new|some) clothes|fashion|style|suit)\b", re.I)


def on_speech(data, world):
    """A remark about the listener's clothes lands: confidence, a memory, maybe a wish to buy some."""
    chars = (world or {}).get("characters") or {}
    sp = chars.get((data or {}).get("character_id"))
    li = chars.get((data or {}).get("target_id"))
    text = str((data or {}).get("utterance") or "")
    if not sp or not li or not _CLOTHES_WORDS.search(text):
        return
    got = notable(sp, li, world)
    if not got:
        return
    kind = got[0]
    marks = li.setdefault("_outfit_remarks", {})
    key = f"{_today(world)}|{sp['id']}"
    if marks.get(key):
        return
    marks[key] = kind
    for k in [k for k in marks if not k.startswith(_today(world))]:
        del marks[k]
    care = 0.4 + 0.6 * style_sense(li)
    conf = confidence(li)
    first = str(sp.get("name") or "someone").split(" ")[0]
    tick = world.get("tick", 0)
    from brain.memory import store_memory
    if kind == "compliment":
        li["self_confidence"] = round(min(1.0, conf + 0.02 * care), 3)
        store_memory(li, f"{first} complimented my outfit.", importance=0.3 + 0.2 * care, tags=["clothes", "compliment"],
                     tick=tick, source="social")
    else:
        hurt = care * (1.2 - conf)
        li["self_confidence"] = round(max(0.0, conf - 0.02 * hurt), 3)
        store_memory(li, f"{first} teased me about my clothes.", importance=0.3 + 0.3 * hurt, tags=["clothes", "teased"],
                     tick=tick, source="social")
        if hurt > 0.4 and (li.get("age") or 0) >= 13:
            try:
                from systems.persistent_desires import add_desire
                add_desire(li, "buy_item", target="clothes", importance=min(0.8, 0.3 + hurt * 0.4))
            except Exception:                             # noqa: BLE001
                pass


# ── when to think about it ───────────────────────────────────────────────────────────────────────────────────────

def check(world, c):
    """Something coming up within the hour that what they have on doesn't suit: their call, with options."""
    if c.get("off_grid") or c.get("alive") is False or (c.get("age") or 0) < 6:
        return
    act = (c.get("activity") or {}).get("type") or ""
    if act in ("sleep", "nap", "take_nap", "change_outfit", "take_shower", "take_bath"):
        return
    ch = c.get("_outfit_choice")
    if ch and world.get("tick", 0) > (ch.get("due_tick") or 0) + 1800:
        c.pop("_outfit_choice", None)                      # it's past
        ch = None
    up = upcoming(c, world)
    if not up:
        return
    occ, label, due = up
    if ch and ch.get("occasion") == occ:
        return
    ok, _why = fits(c, occ)
    if ok:
        return
    if (c.get("age") or 0) < 10:                          # a young child is dressed, not asked
        auto_dress(c, world, occ, why=f"for {label}", at_home=True)
        return
    offer(c, world, occ, label, due)


def on_departure(c, world, reason):
    """At the door (systems/offgrid.py::send_offgrid): dressed for where they're going, or a quick change first."""
    try:
        occ = occasion_for_reason(c, world, reason)
        ok, why = fits(c, occ)
        if ok:
            c.pop("_outfit_choice", None)
            return
        if occ == "errand" and why and "not dressed" not in why and "dirty" not in why and "isn't right" not in why:
            return                                        # the shops don't care how smart you are
        auto_dress(c, world, occ, why="before heading out", at_home=True)
    except Exception as exc:                              # noqa: BLE001
        print(f"[outfits] departure {c.get('id')}: {exc!r}")


SPORT_ACTIVITIES = {"exercise", "jog", "workout", "yoga", "run", "lift_weights", "stretch"}


def _on_started(data, world):
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    if not c or c.get("off_grid"):
        return
    if (data or {}).get("activity_type") in SPORT_ACTIVITIES:
        if any(tags(i) & {"sport", "athletic"} for i in c.get("closet") or []):
            auto_dress(c, world, "sport", why="to work out", at_home=True)


def _on_finished(data, world):
    """A workout leaves the top, socks and underwear sweaty."""
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    if not c or (data or {}).get("activity_type") not in SPORT_ACTIVITIES:
        return
    for s in ("torso", "undershirt", "socks", "underwear"):
        it = (c.get("worn") or {}).get(s)
        if it:
            it["dirty"] = True


def sweep(world, entry=None):
    for c in (world.get("characters") or {}).values():
        if c.get("is_workplace_npc"):
            continue
        try:
            style_sense(c)
            check(world, c)
            if not c.get("off_grid") and ((c.get("activity") or {}).get("type") not in ("sleep", "nap")):
                log_today(c, world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[outfits] {c.get('id')}: {exc!r}")


from core import scheduler as _scheduler            # noqa: E402
from core.event_bus import subscribe as _subscribe  # noqa: E402

_scheduler.register_recurring(OWNER, sweep, 600, offset=300)
_subscribe("activity_started", _on_started)
_subscribe("activity_finished", _on_finished)
_subscribe("speech_spoken", on_speech)
