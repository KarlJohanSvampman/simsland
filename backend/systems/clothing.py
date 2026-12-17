"""
Clothing system.

c["worn"] = {
    "head":       item_dict | None,
    "hair":       item_dict | None,
    "neck":       item_dict | None,
    "outerwear":  item_dict | None,
    "torso":      item_dict | None,
    "undershirt": item_dict | None,
    "legs":       item_dict | None,
    "underwear":  item_dict | None,
    "socks":      item_dict | None,
    "feet":       item_dict | None,
    "hands":      item_dict | None,
    "wrist_l":    item_dict | None,
    "wrist_r":    item_dict | None,
    "accessory":  item_dict | None,
}

Stacking: clothing items in inventory with the same template_id AND same
dirty state can be combined into a single item with quantity > 1.
When worn items come off they are always quantity=1.
"""

from data.item_templates import ITEM_TEMPLATES, get_template

# =========================================================
# SLOT REGISTRY
# slot_id → bone name (Three.js SkinnedMesh attachment)
# =========================================================

CLOTHING_SLOTS = {
    "head":       {"bone": "Head",         "label": "Head"},
    "hair":       {"bone": "Head",         "label": "Hair"},
    "neck":       {"bone": "Neck",         "label": "Neck"},
    "outerwear":  {"bone": "Spine2",       "label": "Jacket / Coat"},
    "torso":      {"bone": "Spine1",       "label": "Top / Shirt"},
    "undershirt": {"bone": "Spine1",       "label": "Undershirt"},
    "legs":       {"bone": "Hips",         "label": "Pants / Skirt"},
    "underwear":  {"bone": "Hips",         "label": "Underwear"},
    "socks":      {"bone": "LeftFoot",     "label": "Socks",   "bilateral": True},
    "feet":       {"bone": "LeftFoot",     "label": "Shoes",   "bilateral": True},
    "hands":      {"bone": "LeftHand",     "label": "Gloves",  "bilateral": True},
    "wrist_l":    {"bone": "LeftForeArm",  "label": "Wrist L"},
    "wrist_r":    {"bone": "RightForeArm", "label": "Wrist R"},
    "accessory":  {"bone": "Spine2",       "label": "Accessory"},
}

ALL_SLOTS = list(CLOTHING_SLOTS.keys())

# =========================================================
# BODY MODEL COMPATIBILITY
# A rigged/shared_skeleton clothing mesh (see main.js::attachClothing's
# shared_skeleton path) is fit and weight-painted against ONE specific
# body rig's proportions -- it does not transfer to a differently-
# proportioned skeleton even when bone names match (bind-pose bone
# lengths differ per rig). item_templates therefore optionally tag which
# single body this exact asset was rigged for; absent/None means
# universal (today's rigid-bone-attachment-only clothing, which has no
# model asset and no fitting concern, or a genuinely one-size item).
# =========================================================

BODY_MODELS = [
    "child_male", "child_female",
    "teen_male", "teen_female",
    "adult_male", "adult_female",
    "elder_male", "elder_female",
]


def is_body_compatible(item_template, model):
    """True if item_template can be worn/sold to a character whose own
    body model is `model`. An item with no body_model tag is universal."""
    required = item_template.get("body_model")
    return not required or required == model


# =========================================================
# WORN STATE INIT
# =========================================================

def ensure_worn(c):
    worn = c.setdefault("worn", {})
    for slot in ALL_SLOTS:
        worn.setdefault(slot, None)
    recompute_nudity_state(c)


def recompute_nudity_state(c):
    """
    Recompute c["is_nude"] and c["exposed_chest"] from current worn slots.
    Called after any put_on / take_off / undress_all.

      is_nude       — True when both 'legs' and 'underwear' are empty
      exposed_chest — True for female characters when 'torso', 'undershirt',
                      and 'outerwear' are all empty (topless)
    """
    worn = c.get("worn", {})
    lower_covered = worn.get("legs") or worn.get("underwear")
    c["is_nude"] = not bool(lower_covered)

    sex = c.get("sex", "male")
    if sex in ("female", "intersex"):
        upper_covered = worn.get("torso") or worn.get("undershirt") or worn.get("outerwear")
        c["exposed_chest"] = not bool(upper_covered)
    else:
        c["exposed_chest"] = False
    return worn


# =========================================================
# QUERY HELPERS
# =========================================================

def worn_in_slot(c, slot):
    return c.get("worn", {}).get(slot)


def is_wearing(c, template_id):
    return any(
        item and item.get("template_id") == template_id
        for item in c.get("worn", {}).values()
    )


def worn_summary(c):
    """Return {slot: {template_id, name, dirty}} for occupied slots only."""
    result = {}
    for slot, item in c.get("worn", {}).items():
        if item:
            result[slot] = {
                "template_id": item.get("template_id"),
                "name":        item.get("name"),
                "dirty":       item.get("dirty", False),
                "model":       item.get("model"),
                "bone":        item.get("bone"),
            }
    return result


# =========================================================
# INVENTORY STACK HELPERS
# =========================================================

def _find_stack(inventory, template_id, dirty):
    """Find an existing stackable stack for this template+dirty combo."""
    for item in inventory:
        if (
            item.get("template_id") == template_id
            and item.get("dirty", False) == dirty
            and item.get("stackable", False)
            and item.get("quantity", 1) < item.get("max_stack", 99)
        ):
            return item
    return None


def _add_to_inventory(c, item):
    """
    Add item back to c["inventory"], merging into an existing stack if possible.
    """
    inv = c.setdefault("inventory", [])
    tid   = item.get("template_id")
    dirty = item.get("dirty", False)

    if item.get("stackable", False) and tid:
        stack = _find_stack(inv, tid, dirty)
        if stack:
            stack["quantity"] = stack.get("quantity", 1) + item.get("quantity", 1)
            return

    # Add as new item (ensure quantity field)
    if "quantity" not in item:
        item["quantity"] = 1
    inv.append(item)


def _take_one_from_inventory(c, item_id):
    """
    Remove and return one instance of an item from inventory.
    If quantity > 1, decrements and returns a single-quantity clone.
    """
    inv = c.get("inventory", [])
    for i, item in enumerate(inv):
        if item.get("id") == item_id:
            qty = item.get("quantity", 1)
            if qty > 1:
                item["quantity"] -= 1
                # Return a single-unit clone
                clone = {**item, "quantity": 1}
                import uuid
                clone["id"] = f"item_{item.get('template_id', 'x')}_{uuid.uuid4().hex[:6]}"
                return clone
            else:
                inv.pop(i)
                return item
    return None


# =========================================================
# PUT ON CLOTHING
# =========================================================

def put_on_clothing(c, world, item_id):
    """
    Equip an item from inventory to its clothing slot.

    - If slot is empty: wear it.
    - If slot is occupied: swap — old item goes back to inventory.

    Returns {"success": bool, "swapped_off": item | None, "reason": str}
    """
    ensure_worn(c)

    item = _take_one_from_inventory(c, item_id)
    if not item:
        return {"success": False, "swapped_off": None, "reason": "item_not_in_inventory"}

    slot = item.get("slot")
    if not slot or slot not in CLOTHING_SLOTS:
        # Not a wearable — put it back
        _add_to_inventory(c, item)
        return {"success": False, "swapped_off": None, "reason": "not_wearable"}

    worn = c["worn"]
    displaced = worn.get(slot)

    # Wear the new item
    worn[slot] = item
    recompute_nudity_state(c)

    # Return displaced item to inventory
    if displaced:
        _add_to_inventory(c, displaced)

    return {
        "success":     True,
        "slot":        slot,
        "worn":        item,
        "swapped_off": displaced,
        "reason":      "ok",
    }


# =========================================================
# TAKE OFF CLOTHING
# =========================================================

def take_off_clothing(c, world, slot):
    """
    Remove worn item from slot, return it to inventory.
    Returns the item that was removed, or None.
    """
    ensure_worn(c)
    worn = c["worn"]
    item = worn.get(slot)
    if not item:
        return None

    worn[slot] = None
    recompute_nudity_state(c)
    _add_to_inventory(c, item)
    return item


# =========================================================
# WORK UNIFORM
# Per the user's explicit ask: a job_template can optionally define
# "work_uniform" -- a {slot: item_template_id} map -- and a character
# holding that job wears it for the trip to/from work, restored back to
# whatever they had on before once they're home. A no-op for the vast
# majority of jobs, which define no work_uniform at all.
# =========================================================

def equip_work_uniform(c, world, job_template):
    uniform = (job_template or {}).get("work_uniform")
    if not uniform:
        return

    ensure_worn(c)
    from systems.personal_items import make_item, get_inventory, add_item

    displaced = {}
    for slot, template_id in uniform.items():
        current = c["worn"].get(slot)
        displaced[slot] = current["id"] if current else None

        # Find this character's own uniform piece if they've worn it
        # before (checks both loose inventory AND whatever's already
        # worn elsewhere -- a re-equip shouldn't silently mint a
        # duplicate garment just because the old one happens to be worn
        # in a slot get_inventory() alone wouldn't see); issue a real new
        # one, once, the first time they ever need it otherwise.
        item = next((i for i in get_inventory(c) if i.get("template_id") == template_id), None)
        if not item:
            worn_match = next((w for w in c["worn"].values() if w and w.get("template_id") == template_id), None)
            item = worn_match
        if not item:
            item = make_item(template_id, world=world)
            add_item(c, item)
        elif item.get("id") not in {i.get("id") for i in get_inventory(c)}:
            # It's currently worn in some OTHER slot (unusual, but
            # possible for an accessory-type template) -- nothing to do,
            # put_on_clothing below only needs it findable in inventory,
            # and a worn item isn't there; issue a fresh one instead of
            # fighting to relocate it.
            item = make_item(template_id, world=world)
            add_item(c, item)

        put_on_clothing(c, world, item["id"])

    c["_pre_work_outfit"] = displaced


def restore_pre_work_outfit(c, world):
    displaced = c.pop("_pre_work_outfit", None)
    if not displaced:
        return
    ensure_worn(c)
    for slot, item_id in displaced.items():
        if item_id:
            put_on_clothing(c, world, item_id)
        else:
            take_off_clothing(c, world, slot)


def undress_all(c, world):
    """Strip all worn clothing back into inventory."""
    ensure_worn(c)
    removed = []
    for slot in ALL_SLOTS:
        item = take_off_clothing(c, world, slot)
        if item:
            removed.append(item)
    return removed


# =========================================================
# DIRTY STATE
# =========================================================

def mark_item_dirty(item):
    """Mark any item (worn or in inventory) as dirty."""
    if item and "dirty" in item:
        item["dirty"] = True


def launder_item(item):
    """Clean an item: the days since it was washed start again; each wash wears it a little."""
    if item:
        was_dirty = item.get("dirty")
        item["dirty"] = False
        item["days_since_wash"] = 0
        if was_dirty and item.get("slot"):
            item["washes"] = int(item.get("washes") or 0) + 1
            item["condition"] = round(max(0.0, float(item.get("condition") if item.get("condition") is not None else 1.0)
                                          - 0.008), 4)


def launder_inventory(c, category=None):
    """Clean all items in inventory (optionally filtered by category)."""
    for item in c.get("inventory", []):
        if category and item.get("category") != category:
            continue
        if "dirty" in item:
            item["dirty"] = False


def launder_worn(c):
    """Clean all currently worn clothing."""
    for item in c.get("worn", {}).values():
        if item:
            launder_item(item)


def tick_clothing_dirty(c, world):
    """
    Called periodically: worn clothes accumulate dirt over time.
    Each worn item has a small chance of becoming dirty per tick.
    """
    # Was a 1% roll every slow tick: most clothes were dirty within the hour. Clothes now get dirty by days of wear
    # (systems/wardrobe.py::wear_day) and from a workout (systems/outfits.py).
    return


# =========================================================
# OUTFIT STYLE SCORE
# =========================================================

def outfit_style_score(c):
    """
    Average style score across all worn clothing pieces.
    Dirty items reduce the effective style.
    """
    worn_items = [v for v in c.get("worn", {}).values() if v]
    if not worn_items:
        return 0.0
    scores = []
    for item in worn_items:
        base  = item.get("style", 0.5)
        dirty = item.get("dirty", False)
        scores.append(base * 0.4 if dirty else base)
    return round(sum(scores) / len(scores), 3)
