"""
systems/wardrobe.py -- clothes to wear, to change into, and to wash.

Live (2026-11-24): every character was nude, all the time. Clothes only existed for characters made in the Character
Creator with an outfit; generated ones started with a pair of socks, and getting dressed (systems/dressing.py) needs a
wardrobe prop -- none of the houses has one. Now:

  - Everyone owns a starter wardrobe: underwear, socks, three tops, two bottoms, shoes, a jacket, pyjamas, and a smart
    set for working adults -- real items (definitions.json item_templates), picked to suit their body model, kept in
    c["closet"] (their part of the house's storage -- there are no wardrobe props yet). Items with no 3D model are
    simply invisible but still worn; adult men get "boot_jeans", which has one.
  - They dress: in pyjamas for sleep, in day clothes when they get up and after a shower or bath, and whenever they are
    found nude while awake (not in an intimate moment, and not shortly after taking their clothes off on purpose).
  - Worn clothes get dirty over time (systems/clothing.py::tick_clothing_dirty). Dirty clothes go back into the closet
    as laundry. When a household's pile reaches LAUNDRY_PILE, or someone has run out of clean clothes in a slot, an
    adult at home gets a "do_laundry" chore -> the washing machine (do_laundry_fill, systems/task_process.py's laundry
    process), which washes what's in everyone's closet too.

c["closet"] = [item, ...]   clean and dirty ("dirty": True) clothes not being worn
"""

import random

OWNER = "wardrobe"

# slot -> template choices
_TOPS = ["tshirt_white", "tshirt_black", "shirt_flannel"]
_TOPS_YOUNG_F = ["top_crop"]
_BOTTOMS = ["jeans_blue", "jeans_black", "sweatpants", "shorts_casual"]
_SHOES = ["sneakers_white", "shoes_casual"]
_OUTER = ["jacket_hoodie", "jacket_denim"]
_DAY_SLOTS = ("underwear", "socks", "torso", "legs", "feet")
_SLEEP_TAG = "sleep"

LAUNDRY_PILE = 8
CLOSET_VERSION = 2                # 2: sportswear, something to go out in, swimwear for some (systems/outfits.py)
# days of wear before a piece needs washing (worn at all that day counts as a day)
DIRTY_AFTER = {"underwear": 1, "socks": 1, "undershirt": 1, "torso": 2, "legs": 4, "outerwear": 10, "neck": 10,
               "head": 14, "hands": 14}
WEAR_PER_DAY = 0.004              # condition lost per day worn (1.0 new; below 0.3 it looks worn out)
WEAR_PER_WASH = 0.008
CHECK_EVERY = 600                 # sim seconds between sweeps (nude while awake, laundry pile)
UNDRESSED_ON_PURPOSE_TICKS = 1800
_ASLEEP = {"sleep", "nap", "take_nap"}
_BARE = {"take_shower", "take_bath", "shower", "bath", "swim", "masturbate_in_bed", "intercourse", "sex", "skinny_dip"}


def _templates(world):
    return (world.get("definitions") or {}).get("item_templates") or {}


def _fits(world, c, tid):
    from systems.clothing import is_body_compatible
    tpl = _templates(world).get(tid)
    return bool(tpl) and is_body_compatible(tpl, c.get("model"))


def _make(world, c, tid):
    from systems.personal_items import make_item
    try:
        return make_item(tid, world=world, owner_id=c.get("id"))
    except ValueError:
        return None


def starter_kit(world, c):
    """The template ids of a starter wardrobe for c (seeded by id, so the same each time)."""
    rng = random.Random(f"wardrobe:{c.get('id')}")
    age, sex = c.get("age") or 30, c.get("sex") or "male"
    male = sex == "male"
    kit = ["underwear_basic"] * 2 + (["boxer_shorts"] if male else ["underwear_basic"])
    kit += ["socks_white", "socks_white", "socks_ankle"]
    tops = list(_TOPS) + (_TOPS_YOUNG_F if (not male and 14 <= age <= 35) else [])
    kit += rng.sample(tops, 3)
    if male and age >= 18 and _fits(world, c, "boot_jeans"):
        kit += ["boot_jeans", rng.choice(["jeans_black", "sweatpants"])]
    else:
        bottoms = list(_BOTTOMS) + (["dress_casual"] if not male and age >= 12 else [])
        kit += rng.sample(bottoms, 2)
    kit += [rng.choice(_SHOES), rng.choice(_OUTER), "pyjama_bottoms"]
    if 22 <= age < 65 and c.get("occupation") not in (None, "", "none"):
        kit += ["shirt_dress", "suit_trousers" if male else rng.choice(["suit_trousers", "dress_casual"]), "shoes_dress"]
    kit += extra_kit(world, c)
    return [t for t in kit if _fits(world, c, t)]


def extra_kit(world, c):
    """Version 2 of the starter wardrobe (systems/outfits.py's occasions): something to exercise in, something to go out
    in, swimwear for some; a little more for the ones who care how they look."""
    rng = random.Random(f"wardrobe2:{c.get('id')}")
    age, male = c.get("age") or 30, (c.get("sex") or "male") == "male"
    kit = ["sweatpants", rng.choice(["running_shoes", "gym_shoes"])]
    kit += ["compression_shirt" if male else "sports_bra", "tank_top"]
    if rng.random() < 0.6:
        kit.append("swimwear")
    if age >= 14:
        kit += [rng.choice(["jacket_denim", "shirt_flannel"]) if male else rng.choice(["dress_casual", "top_crop", "jacket_denim"])]
    try:
        from systems.outfits import style_sense
        keen = style_sense(c) >= 0.6
    except Exception:                                    # noqa: BLE001
        keen = False
    if keen and age >= 14:
        kit += [rng.choice(["fedora", "necklace_chain", "sunglasses"] if male else ["necklace_chain", "purse", "sunglasses"]),
                rng.choice(["jeans_black", "sneakers_white", "jacket_denim"])]
    if age >= 18 and male and rng.random() < 0.5:
        kit.append("necktie")
    return kit


def ensure_closet(world, c):
    """Stock c's closet once (existing characters too: lazily, the first time anyone looks); topped up to the current
    CLOSET_VERSION once."""
    closet = c.setdefault("closet", [])
    if not c.get("_closet_stocked"):
        for tid in starter_kit(world, c):
            item = _make(world, c, tid)
            if item:
                item["dirty"] = False
                item["acquired_day"] = ""                # had it all along -- not "new"
                _stamp_size(item, c)
                closet.append(item)
        c["_closet_stocked"] = True
        c["_closet_version"] = CLOSET_VERSION
    elif (c.get("_closet_version") or 1) < CLOSET_VERSION:
        have = {i.get("template_id") for i in closet} | {i.get("template_id") for i in (c.get("worn") or {}).values() if i}
        for tid in extra_kit(world, c):
            if tid in have or not _fits(world, c, tid):
                continue
            item = _make(world, c, tid)
            if item:
                item["dirty"] = False
                item["acquired_day"] = ""
                _stamp_size(item, c)
                closet.append(item)
                have.add(tid)
        c["_closet_version"] = CLOSET_VERSION
    return closet


# ── dressing ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _stamp_size(item, c):
    from systems.clothing_size import stamp
    stamp(item, c)


def _wearable(c, item):
    if c is None:
        return True
    from systems.clothing_size import wearable
    return wearable(c, item)


def _is_sleepwear(item):
    return _SLEEP_TAG in (item.get("tags") or []) or item.get("template_id") == "pyjama_bottoms"


def _pick(closet, slot, sleep, rng, c=None):
    items = [i for i in closet if i.get("slot") == slot and _wearable(c, i)]     # not what they've grown out of
    if sleep:
        pref = [i for i in items if _is_sleepwear(i) and not i.get("dirty")] or [i for i in items if _is_sleepwear(i)]
    else:
        pref = [i for i in items if not _is_sleepwear(i) and not i.get("dirty")]
        work = [i for i in pref if "formal" not in (i.get("tags") or [])]
        pref = work or pref
        if not pref:                                         # nothing clean: a worn-once item will have to do
            pref = [i for i in items if not _is_sleepwear(i)]
    return rng.choice(pref) if pref else None


def undress_to_closet(world, c):
    from systems.clothing import ensure_worn, recompute_nudity_state
    ensure_worn(c)
    closet = ensure_closet(world, c)
    for slot, item in list(c["worn"].items()):
        if item and slot not in ("hair",):
            closet.append(item)
            c["worn"][slot] = None
    recompute_nudity_state(c)


def dress(world, c, sleep=False):
    """Put on clothes from the closet: pyjamas (sleep=True) or a day outfit. Returns the names of what they put on."""
    from systems.clothing import ensure_worn, recompute_nudity_state
    ensure_worn(c)
    closet = ensure_closet(world, c)
    rng = random.Random(f"{c.get('id')}:{world.get('tick', 0)}")
    slots = ("underwear", "torso", "legs") if sleep else _DAY_SLOTS
    if not sleep and _outdoor_weather_cold(world):
        slots = slots + ("outerwear",)
    put_on = []
    pick_keen = None
    if not sleep:
        try:                                               # the ones who care pick what goes together, for the day ahead
            from systems.outfits import options, style_sense, _pick_for
            if style_sense(c) >= 0.5:
                opts = options(c, world, "errand", n=2)
                pick_keen = {iid for iid in (_pick_for(c, opts, rng) or {}).get("items") or []}
        except Exception:                                  # noqa: BLE001
            pick_keen = None
    for slot in slots:
        if c["worn"].get(slot):
            continue
        item = next((i for i in closet if i.get("id") in (pick_keen or ()) and i.get("slot") == slot), None) \
            or _pick(closet, slot, sleep, rng, c)
        if not item and sleep and slot in ("torso", "underwear"):
            item = _pick(closet, slot, False, rng, c)        # an old t-shirt, ordinary underwear, to sleep in
        if item:
            closet.remove(item)
            c["worn"][slot] = item
            put_on.append(item.get("name") or item.get("template_id"))
    recompute_nudity_state(c)
    if not sleep and put_on:
        try:
            from systems.outfits import log_today
            log_today(c, world)
        except Exception:                                  # noqa: BLE001
            pass
    return put_on


def change(world, c, sleep=False):
    undress_to_closet(world, c)
    return dress(world, c, sleep=sleep)


def _outdoor_weather_cold(world):
    temp = (world.get("weather") or {}).get("temperature_c")
    return isinstance(temp, (int, float)) and temp < 12


def _wearing_sleepwear(c):
    legs = (c.get("worn") or {}).get("legs")
    return bool(legs) and _is_sleepwear(legs)


def _exempt(world, c):
    if c.get("off_grid") or c.get("alive") is False or c.get("active_intercourse_session_id"):
        return True
    act = ((c.get("activity") or {}).get("type") or "")
    if act in _BARE:
        return True
    return world.get("tick", 0) < (c.get("_undressed_on_purpose_until") or 0)


def check(world, c):
    """Dressed for what they're doing: pyjamas asleep, clothes awake."""
    if _exempt(world, c):
        return
    asleep = ((c.get("activity") or {}).get("type") or "") in _ASLEEP
    if not asleep and any(i and not _wearable(c, i) for s, i in (c.get("worn") or {}).items() if s in ("torso", "legs")):
        change(world, c, sleep=False)                   # can't keep wearing what they've grown out of
        return
    if asleep and not _wearing_sleepwear(c):
        change(world, c, sleep=True)
    elif not asleep and (c.get("is_nude") or _wearing_sleepwear(c)):
        change(world, c, sleep=False)


# ── laundry ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _members(world, household):
    chars = world.get("characters") or {}
    return [chars[m] for m in household.get("members") or [] if m in chars]


def dirty_count(world, household):
    return sum(1 for m in _members(world, household) for i in (m.get("closet") or []) if i.get("dirty"))


def _out_of_clean(c):
    closet = c.get("closet") or []
    for slot in ("underwear", "torso", "legs"):
        if not any(i.get("slot") == slot and not i.get("dirty") and not _is_sleepwear(i) for i in closet):
            return True
    return False


def needs_laundry(world, household):
    return dirty_count(world, household) >= LAUNDRY_PILE or any(_out_of_clean(m) for m in _members(world, household)
                                                                 if m.get("_closet_stocked"))


def _laundry_running(world, household):
    return any(p.get("type") == "laundry" and p.get("household_id") == household.get("id") and not p.get("completed")
               for p in world.get("household_processes") or [])


def raise_laundry(world, household):
    """An adult at home gets the chore (once)."""
    from brain.intentions import add_intention
    members = _members(world, household)
    if any(any(i.get("type") == "do_laundry" for i in m.get("active_intentions") or []) for m in members):
        return None
    home = household.get("home_id")
    adults = [m for m in members if (m.get("age") or 0) >= 14 and not m.get("off_grid")
              and m.get("building_id") == home and ((m.get("activity") or {}).get("type") not in _ASLEEP)]
    if not adults:
        return None
    who = min(adults, key=lambda m: len(m.get("active_intentions") or []))
    add_intention(who, {"type": "do_laundry", "category": "chores", "priority": 50,
                        "reason": f"the laundry's piling up ({dirty_count(world, household)} dirty things)"})
    return who


def launder_closets(world, household):
    """A load is done (systems/task_process.py::_laundry_on_complete): everyone's dirty clothes are clean again."""
    from systems.clothing import launder_item
    from brain.intentions import remove_intention
    members = _members(world, household)
    by_id = {m["id"]: m for m in members}
    homes = set(household.get("building_ids") or []) | ({household.get("home_id")} if household.get("home_id") else set())
    placed = world.get("placed_items") or {}
    for iid, item in list(placed.items()):          # what was left on the floor goes in the wash, then back in its closet
        owner = by_id.get(item.get("owner_id") or item.get("left_by"))
        if owner and item.get("slot") and item.get("building_id") in homes and not item.get("kept_here"):
            placed.pop(iid, None)
            item["location"] = "closet"
            for k in ("x", "y", "placed_by", "placed_at_tick", "left_by", "room_id"):
                item.pop(k, None)
            item["dirty"] = True
            owner.setdefault("closet", []).append(item)
            try:
                from sim_loop import _mark_dirty
                _mark_dirty(world, placed_item_ids={iid})
            except Exception:                              # noqa: BLE001
                pass
    for m in members:
        for item in m.get("closet") or []:
            if item.get("dirty"):
                launder_item(item)
        try:
            remove_intention(m, "do_laundry")
        except Exception:
            pass


def _today(world):
    cal = world.get("calendar") or {}
    return f"{cal.get('year')}-{cal.get('month')}-{cal.get('day')}"


def wear_day(world, c):
    """Once a day for each thing they have on: a day's wear (times_worn, days_since_wash, condition), and dirty once it's
    been worn as long as that kind of thing goes between washes (DIRTY_AFTER). Before (clothing.tick_clothing_dirty): a
    1% roll every slow tick -- most clothes were dirty within the hour, and nothing was counted."""
    today = _today(world)
    for slot, item in (c.get("worn") or {}).items():
        if not item or slot == "hair" or item.get("last_worn_day") == today:
            continue
        item["last_worn_day"] = today
        item["times_worn"] = int(item.get("times_worn") or 0) + 1
        item["days_since_wash"] = int(item.get("days_since_wash") or 0) + 1
        item["condition"] = round(max(0.0, float(item.get("condition") if item.get("condition") is not None else 1.0)
                                      - WEAR_PER_DAY), 4)
        if slot != "feet" and item["days_since_wash"] >= DIRTY_AFTER.get(slot, 7):
            item["dirty"] = True


def put_away_new(world, c):
    """Clothes they've bought (in their pockets or bags) go in the closet at home -- new ones marked as new."""
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    if c.get("off_grid") or c.get("building_id") not in (set(hh.get("building_ids") or []) | {hh.get("home_id")}):
        return
    inv = c.get("inventory") or []
    new = [i for i in inv if isinstance(i, dict) and i.get("slot") and i.get("slot") != "hair"
           and not ({"uniform", "disguise"} & set(i.get("tags") or [])) and i.get("location") in (None, "pocket", "held")]
    if not new:
        return
    closet = ensure_closet(world, c)
    chars = world.get("characters") or {}
    for i in new:
        inv.remove(i)
        i["location"] = "closet"
        i.setdefault("acquired_day", _today(world))
        i.setdefault("dirty", False)
        whose = chars.get(i.pop("for_id", None)) or c       # bought for a child: in the child's closet, in their size
        if whose is not c:
            i["owner_id"] = whose["id"]
            ensure_closet(world, whose)
        _stamp_size(i, whose)
        whose.setdefault("closet", []).append(i)


def sweep(world, entry=None):
    for c in (world.get("characters") or {}).values():
        try:
            if c.get("_closet_stocked"):
                ensure_closet(world, c)                     # the version top-up
                for i in list(c.get("closet") or []) + [v for v in (c.get("worn") or {}).values() if v]:
                    i.setdefault("acquired_day", "")      # what they had before anyone counted
            if not c.get("off_grid") and ((c.get("activity") or {}).get("type") not in _ASLEEP):
                wear_day(world, c)
            put_away_new(world, c)
            from systems.clothing_size import check as _size_check
            _size_check(c, world)
            check(world, c)
        except Exception as exc:                       # noqa: BLE001
            print(f"[wardrobe] {c.get('id')}: {exc!r}")
    for hh in (world.get("households") or {}).values():
        try:
            if needs_laundry(world, hh) and not _laundry_running(world, hh):
                raise_laundry(world, hh)
        except Exception as exc:                       # noqa: BLE001
            print(f"[wardrobe] laundry {hh.get('id')}: {exc!r}")


# ── events ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _on_started(data, world):
    c = (world.get("characters") or {}).get(data.get("character_id"))
    if not c or c.get("off_grid"):
        return
    t = data.get("activity_type")
    if t in _ASLEEP:
        change(world, c, sleep=True)
    elif t in ("take_shower", "take_bath", "shower", "bath"):
        undress_to_closet(world, c)


def _on_ended(data, world):
    c = (world.get("characters") or {}).get(data.get("character_id"))
    if not c or c.get("off_grid"):
        return
    t = data.get("activity_type") or data.get("type")
    if t in _ASLEEP or t in ("take_shower", "take_bath", "shower", "bath"):
        if t in ("take_shower", "take_bath", "shower", "bath"):
            for slot, item in (c.get("worn") or {}).items():     # fresh underwear and socks after a wash; the rest when due
                if item and (slot in ("underwear", "socks", "undershirt")
                             or int(item.get("days_since_wash") or 0) >= DIRTY_AFTER.get(slot, 7)):
                    item["dirty"] = True
        change(world, c, sleep=False)


def prompt_line(world, c):
    """What they're wearing, and whether their clean clothes are running out."""
    worn = [i.get("name") for s, i in (c.get("worn") or {}).items()
            if i and s in ("torso", "legs", "outerwear", "feet")]
    bits = []
    if worn:
        bits.append("You're wearing " + ", ".join(n.lower() for n in worn if n) + ".")
    if c.get("_closet_stocked") and _out_of_clean(c) and (c.get("age") or 0) >= 12:
        bits.append("You're out of clean clothes -- the laundry needs doing.")
    worn_out = [i.get("name") for i in (c.get("worn") or {}).values()
                if i and (i.get("condition") if i.get("condition") is not None else 1) < 0.3]
    if worn_out:
        bits.append(f"Your {worn_out[0].lower()} is worn out -- time for a new one.")
    try:
        from systems.outfits import repeat_days, choice_line, style_sense
        if repeat_days(c) >= 4 and style_sense(c) >= 0.35:
            bits.append("You've worn this most days lately.")
        line = choice_line(c, world)
        if line:
            bits.append(line)
        from systems.clothing_size import prompt_line as _size_line
        line = _size_line(c, world)
        if line:
            bits.append(line)
    except Exception:                                      # noqa: BLE001
        pass
    return " ".join(bits)


from core import scheduler as _scheduler        # noqa: E402
from core.event_bus import subscribe as _subscribe   # noqa: E402

_scheduler.register_recurring(OWNER, sweep, CHECK_EVERY, offset=120)
_subscribe("activity_started", _on_started)
_subscribe("activity_finished", _on_ended)
_subscribe("activity_interrupted", _on_ended)
