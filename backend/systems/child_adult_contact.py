"""Rules for contact between children and adults outside the family.

Children may know adults in the simulation, but that does not make an
ordinary neighbour an appropriate social target.  Keep this rule in one
place so menus, autonomous urges, speech, calls and texts agree.
"""


def _adult(c):
    return c and c.get("age_group") in ("adult", "elderly")


def _child(c):
    return c and c.get("age_group") == "child"


def allowed(a, b, world):
    """Whether an ordinary social contact between *a* and *b* is permitted."""
    if not a or not b or a.get("id") == b.get("id"):
        return False
    if not ((_child(a) and _adult(b)) or (_adult(a) and _child(b))):
        return True

    child, adult = (a, b) if _child(a) else (b, a)

    # A parent, guardian, or grown-up in the child's household.
    try:
        from systems.family_roles import in_charge_of
        if in_charge_of(world, adult, child):
            return True
    except Exception:
        pass

    # Explicit temporary caretaker (childcare_arrangement.py).
    temp = child.get("_temp_caretaker")
    if isinstance(temp, dict) and temp.get("host_id") == adult.get("id"):
        return True
    if temp and temp in (adult.get("id"), adult.get("name")):
        return True
    if child.get("temp_caretaker_id") == adult.get("id"):
        return True

    # Close adult relatives are suitable contacts even when they live elsewhere.
    kin = str(((child.get("relationships") or {}).get(adult.get("id")) or {}).get("kinship") or "").lower()
    if kin in {"parent", "guardian", "grandparent", "grandchild", "aunt", "uncle", "relative",
               "adoptive_parent", "step_parent"}:
        return True

    # The parent/caretaker of another child the child actually knows.
    for dependent_id in adult.get("dependents") or []:
        other = (world.get("characters") or {}).get(dependent_id)
        if not other or other.get("id") == child.get("id") or other.get("age_group") != "child":
            continue
        rel = (child.get("relationships") or {}).get(other.get("id")) or {}
        if rel.get("interaction_count", 0) > 0 or rel.get("familiarity", 0) >= 1:
            return True
    return False


def reject(c, other, world, medium="in_person"):
    """Return a short explanation when this contact is not appropriate."""
    if allowed(c, other, world):
        return None
    if ((_child(c) and _adult(other)) or (_adult(c) and _child(other))):
        return "Children only contact grown-ups in their family, as an authority, or as an approved caretaker."
    return None
