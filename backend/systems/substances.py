"""
systems/substances.py -- drinking, smoking and taking things a character carries.

There was no way to: beer, wine, cigarettes, joints, pills and cocaine existed as items (with alcohol_units / drug_id /
addiction_type, all of which body.py::on_consume_complete already applies -- intoxication, addiction) and could be
bought, but no action used them. ACTION consume | the item:

  alcohol      -> the drink_alcohol activity (a few minutes, the drink taken at the end: activities.py)
  anything else consumable that's a drink or a drug -> use_substance (smoke / take; finish_use() below). An item with
               several uses (a bag of cocaine) loses one use a time and stays in the pocket until it's empty.

Age: alcohol 21+, other drugs and cigarettes 18+.
"""

ALCOHOL_AGE = 21
DRUG_AGE = 18
MINUTES = {"cigarettes": 6, "cannabis": 12, "cocaine": 4, "amphetamines": 3, "ketamine": 5}
DEFAULT_MINUTES = 5
DRINK_MINUTES = 15


def _item(c, item_id):
    for pool in (c.get("inventory") or [], c.get("held_stack") or []):
        for it in pool:
            if it.get("id") == item_id:
                return it
    return None


def _template(world, item):
    tpl = ((world.get("definitions") or {}).get("item_templates") or {}).get(item.get("template_id")) or {}
    return {**tpl, **{k: v for k, v in item.items() if v is not None}}


def kind_of(world, item):
    """'alcohol', 'drug', 'drink', or None (not something you drink, smoke or take)."""
    t = _template(world, item)
    if t.get("alcohol_units"):
        return "alcohol"
    if t.get("drug_id") or t.get("category") == "drug":
        return "drug"
    if t.get("category") == "drink" and t.get("consumable", True):
        return "drink"
    return None


def too_young_for(c, kind):
    age = c.get("age") if isinstance(c.get("age"), (int, float)) else 30
    return (kind == "alcohol" and age < ALCOHOL_AGE) or (kind == "drug" and age < DRUG_AGE)


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _ticks(minutes):
    from core.tick_schedule import TICK_RATE_SECONDS
    return max(1, round(minutes * 60 / TICK_RATE_SECONDS))


def route_consume(c, world, action):
    item = _item(c, action.get("target"))
    if not item:
        _tell(c, "You aren't carrying that.")
        return False
    kind = kind_of(world, item)
    name = item.get("name") or str(item.get("template_id", "it")).replace("_", " ")
    if not kind:
        _tell(c, f"The {name} isn't something you drink, smoke or take.")
        return False
    if too_young_for(c, kind):
        _tell(c, f"You're too young for the {name}.")
        return False
    from systems.action_router import _scaffold, _occupy
    t = _template(world, item)
    if kind in ("alcohol", "drink"):
        act = _scaffold(c, world, "drink_alcohol" if kind == "alcohol" else "have_drink", target_id=item["id"],
                        interaction="drink", duration=_ticks(DRINK_MINUTES))
    else:
        act = _scaffold(c, world, "use_substance", target_id=item["id"], interaction="smoke",
                        duration=_ticks(MINUTES.get(t.get("drug_id"), DEFAULT_MINUTES)))
    act.setdefault("state", {})["item_name"] = name
    c["activity"] = _occupy(c, world, act)
    return True


def finish_use(c, world, act):
    """use_substance is over: one use of the item taken (intoxication, addiction: body.py::on_consume_complete)."""
    item = _item(c, act.get("target_id"))
    if not item:
        return None
    from systems.body import on_consume_complete
    uses = item.get("uses_left", _template(world, item).get("uses") or 1)
    if uses > 1:
        item["uses_left"] = uses - 1
    else:
        for pool in (c.get("inventory") or [], c.get("held_stack") or []):
            if item in pool:
                pool.remove(item)
                break
    on_consume_complete(c, world, _template(world, item))
    try:
        from brain.memory import store_memory
        store_memory(c, f"I had the {item.get('name') or 'stuff'}.", importance=0.3, tags=["substance"],
                     tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass
    return item
