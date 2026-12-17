"""
systems/clothing_size.py -- clothes come in sizes, and a body that changes (weight, a growing child) grows out of them
(the user, 2026-12-17).

  Sizes      K4 K6 K8 K10 K12 K14 (children, by age) then XS S M L XL XXL (by body fat, body_composition.py, and build).
  On a piece item["fit_size"]: the size it was bought in -- the wearer's, when it came to them (what anyone already had
             is stamped with their size now, the first time it's looked at). Shoes, socks and accessories aren't sized.
  Fit        fit(c, item): 0 fits; -1 tight; -2 or less too small to get into; +1 loose; +2 or more far too big.
             Too small can't be worn (systems/outfits.py leaves it out of what's offered, and they change out of it);
             tight and baggy look worse (outfits.effective_style).
  Outgrown   when most of someone's tops or bottoms no longer fit, they're told, and it goes on the shopping list
             (systems/wants.py) -- a child's on a parent's, bought in the child's size and put in the child's closet.

The weight model itself (body_composition.py) is also recalibrated here: it counted a meal as at most 60 units against a
daily burn of 100, so everyone lost weight every day -- live, all nine characters were at the floor (0.05, "underweight").
"""

import random

SIZES = ["K4", "K6", "K8", "K10", "K12", "K14", "XS", "S", "M", "L", "XL", "XXL"]
SIZED_SLOTS = {"torso", "undershirt", "legs", "outerwear", "underwear"}
_ADULT_FAT = [(0.12, "XS"), (0.25, "S"), (0.42, "M"), (0.58, "L"), (0.72, "XL")]
_KID_AGE = [(5, "K4"), (7, "K6"), (9, "K8"), (11, "K10"), (13, "K12"), (15, "K14")]
_BUILD = {"slim": -1, "petite": -1, "stocky": 1, "heavy": 1, "broad": 1}
FIT_WORDS = {-1: "tight", 1: "loose"}


def _idx(size):
    try:
        return SIZES.index(size)
    except ValueError:
        return None


def size_for(c):
    """The size that fits c now."""
    age = c.get("age") or 30
    try:
        age = float(age)
    except (TypeError, ValueError):
        age = 30.0
    fat = ((c.get("body_composition") or {}).get("body_fat_level"))
    fat = 0.35 if fat is None else float(fat)
    if age < 15:
        base = next((s for a, s in _KID_AGE if age < a), "K14")
        i = SIZES.index(base) + (1 if fat >= 0.6 else 0)
        return SIZES[min(i, SIZES.index("XS"))]
    i = SIZES.index(next((s for f, s in _ADULT_FAT if fat < f), "XXL"))
    i += _BUILD.get(str(c.get("build") or "").lower(), 0)
    return SIZES[max(SIZES.index("XS"), min(len(SIZES) - 1, i))]


def sized(item):
    return isinstance(item, dict) and item.get("slot") in SIZED_SLOTS


def stamp(item, c):
    """A piece with no size yet gets c's (it was theirs; it fitted when they got it)."""
    if sized(item) and not item.get("fit_size"):
        item["fit_size"] = size_for(c)
    return item


def fit(c, item):
    """0 fits; negative too small (-1 tight); positive too big (+1 loose). Unsized things always fit."""
    if not sized(item) or not item.get("fit_size"):
        return 0
    a, b = _idx(item.get("fit_size")), _idx(size_for(c))
    return 0 if a is None or b is None else a - b


def wearable(c, item):
    return fit(c, item) >= -1


def fit_word(c, item):
    f = fit(c, item)
    if f <= -2:
        return "too small"
    if f >= 2:
        return "far too big"
    return FIT_WORDS.get(f)


def style_factor(c, item):
    f = fit(c, item)
    return 1.0 if f == 0 else 0.85 if abs(f) == 1 else 0.6


# ── growing out of them ──────────────────────────────────────────────────────────────────────────────────────────

def outgrown(c):
    """{slot: [pieces that no longer go on]} for tops and bottoms in their closet and on them."""
    pieces = list(c.get("closet") or []) + [i for i in (c.get("worn") or {}).values() if i]
    out = {}
    for slot in ("torso", "legs"):
        mine = [i for i in pieces if i.get("slot") == slot and "sleep" not in (i.get("tags") or [])]
        bad = [i for i in mine if not wearable(c, i)]
        if mine and len(bad) * 2 >= len(mine):
            out[slot] = bad
    return out


def _buyer_for(c, world):
    """Who buys a child's clothes: a parent in the household."""
    if (c.get("age") or 99) >= 16:
        return c
    chars = world.get("characters") or {}
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    for m in hh.get("members") or []:
        p = chars.get(m)
        if p and c.get("id") in (p.get("dependents") or []) and (p.get("age") or 0) >= 18:
            return p
    return next((chars[m] for m in hh.get("members") or [] if m in chars and (chars[m].get("age") or 0) >= 18), None)


def check(c, world):
    """Once a day: what's been outgrown goes on the shopping list (theirs, or a parent's for a child)."""
    if not c.get("_closet_stocked"):
        return
    from systems.outfits import _today
    if c.get("_outgrown_checked") == _today(world):
        return
    c["_outgrown_checked"] = _today(world)
    gone = outgrown(c)
    if not gone:
        c.pop("_outgrown", None)
        return
    c["_outgrown"] = {"size": size_for(c), "slots": sorted(gone)}
    buyer = _buyer_for(c, world)
    if not buyer:
        return
    from systems.wants import add_want
    first = str(c.get("name") or "").split(" ")[0]
    for slot, pieces in gone.items():
        what = (pieces[0].get("name") or ("jeans" if slot == "legs" else "t-shirt")).lower()
        if buyer is c:
            w = add_want(c, world, what, f"mine don't fit any more -- I need a {size_for(c)}", source="clothes_size",
                         essential=True)
        else:
            w = add_want(buyer, world, f"{what} for {first}", f"{first} has grown out of theirs ({size_for(c)} now)",
                         source="clothes_size", essential=True)
        if w is not None:
            w["for_id"] = c["id"]
            w["fit_size"] = size_for(c)


def prompt_line(c, world):
    """For their own turn -- and a parent's about a child who has outgrown their clothes."""
    bits = []
    og = c.get("_outgrown")
    if og:
        what = " and ".join({"torso": "tops", "legs": "trousers"}[s] for s in og["slots"])
        bits.append(f"Most of your {what} don't fit any more -- you're a {og['size']} now.")
    worn = [i for i in (c.get("worn") or {}).values() if i and fit_word(c, i) in ("tight", "loose")]
    if worn:
        bits.append(f"Your {worn[0].get('name', 'clothes').lower()} is {fit_word(c, worn[0])} on you.")
    chars = world.get("characters") or {}
    for kid_id in c.get("dependents") or []:
        k = chars.get(kid_id)
        if k and k.get("_outgrown"):
            bits.append(f"{str(k.get('name') or '').split(' ')[0]} has grown out of their clothes "
                        f"(a {k['_outgrown']['size']} now).")
    return " ".join(bits) or None


# ── the weight model ─────────────────────────────────────────────────────────────────────────────────────────────

RESEED_VERSION = 1


def reseed_body_fat(world):
    """Once: everyone the old calibration starved to the floor gets a body back (seeded per character, by build)."""
    rng = random.Random
    for c in (world.get("characters") or {}).values():
        bc = c.get("body_composition")
        if not bc or bc.get("_reseeded") == RESEED_VERSION:
            continue
        bc["_reseeded"] = RESEED_VERSION
        if (bc.get("body_fat_level") or 0) > 0.06:
            continue
        r = rng(f"fat:{c.get('id')}")
        lvl = r.gauss(0.36, 0.11) + 0.08 * _BUILD.get(str(c.get("build") or "").lower(), 0)
        if (c.get("age") or 30) >= 45:
            lvl += 0.05
        bc["body_fat_level"] = round(max(0.12, min(0.8, lvl)), 3)
        traits = c.get("physical_traits") or []
        if "underweight" in traits and bc["body_fat_level"] > 0.15:
            traits.remove("underweight")


def stamp_all(world):
    """Once at start, after the reseed: what everyone already owns is their size now."""
    reseed_body_fat(world)
    for c in (world.get("characters") or {}).values():
        for i in list(c.get("closet") or []) + [v for v in (c.get("worn") or {}).values() if v]:
            stamp(i, c)
