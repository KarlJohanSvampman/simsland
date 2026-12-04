"""
systems/family_roles.py -- kids act like kids, and the grown-ups at home are in charge (the user, 2026-12-03).

Live: Alexander, 6, kept telling his mother to help him clean the house, was miserable about being the only one who
cleaned, and his mother answered by suggesting a vacation -- the child running the household, the parent the child.
"You don't tell your boss what to do, unless you need to do what you're supposed to do."

So, for a child (and less so a teen) and the grown-ups in charge of them (their parents; any grown-up relative they
live with):

  - the household is the grown-ups' business: a child doesn't notice the mess as theirs to deal with, doesn't start
    cleaning on their own, doesn't hold it against a parent that the house isn't clean or a chore wasn't done;
  - the only times they're cross with a parent for not parenting are when it lands on them: no dinner, nobody picking
    them up, a promise to them broken;
  - chores the grown-ups give them are theirs to resist: they're reminded, they drag their feet;
  - the script writer is told who's in charge (role_line).

    in_charge_of(world, adult, kid)     -> bool
    kid_may_hold(world, c, target_id, event_type, details) -> bool   (systems/grievances.py::add_grievance)
    household_matter(event_type, details), parenting_matter(event_type, details)
    role_line(world, a, b)              -> str | None                  (llm/talk_script.py)
"""

import re

_HOUSEHOLD = re.compile(r"\b(clean\w*|tid(y|ying)|mess\w*|dish(es)?|laundry|trash|garbage|vacuum\w*|dust\w*|wipe|"
                        r"chores?|kitchen|living room|bathroom|bedroom|rooms?|house ?work|yard|lawn|plants?|groceries|"
                        r"bills?|rent)\b", re.I)
# a parent not doing their part, landing on the child -- always counts
_PARENTING = re.compile(r"\b(pick(ing|s)? (me|him|her|them|us) up|pick.?up|ride|drive (me|him|her|them|us)|driving "
                        r"(me|him|her|them|us)|lift|cook (dinner|lunch|breakfast|for)|make (dinner|lunch|breakfast)|"
                        r"no (dinner|lunch|breakfast|food)|hungry|bedtime|tuck|promised (me|him|her))\b", re.I)
# meals count only when it isn't about cleaning up after them ("clean up after dinner" is a chore)
_MEALS = re.compile(r"\b(dinner|lunch|breakfast|food|meals?)\b", re.I)
HOUSEHOLD_TYPES = {"left_mess", "neglected_plants"}
PARENTING_TYPES = {"family_dinner_skipped", "promised_errand_broken"}


def age_of(c):
    try:
        return int((c or {}).get("age") or 0)
    except (TypeError, ValueError):
        return 0


def is_child(c):
    return (c or {}).get("age_group") == "child" or 0 < age_of(c) < 13


def is_minor(c):
    return is_child(c) or (c or {}).get("age_group") == "teen" or 0 < age_of(c) < 18


def in_charge_of(world, adult, kid):
    """adult is one of the grown-ups in charge of kid: a parent (systems/family_address.py), or a grown-up relative
    they live with (Pamela lives with her mother and her grandfather)."""
    if not adult or not kid or not is_minor(kid) or is_minor(adult) or adult.get("id") == kid.get("id"):
        return False
    try:
        from systems.family_address import parents
        if any(pid == adult.get("id") for pid, _t, _k in parents(kid, world)):
            return True
    except Exception:                                     # noqa: BLE001
        pass
    if kid.get("household_id") and kid.get("household_id") == adult.get("household_id"):
        return True
    rel = ((kid.get("relationships") or {}).get(adult.get("id")) or {}).get("kinship")
    return rel in ("child", "grandchild", "ward", "step_child", "adoptive_child")


def _text(details):
    if not isinstance(details, dict):
        return str(details or "")
    return " ".join(str(details.get(k) or "") for k in ("obligation", "commitment", "what", "evidence", "reason",
                                                         "zone_key", "label", "summary"))


def parenting_matter(event_type, details=None):
    """Something a parent didn't do that lands on the child: no dinner, no ride, a promise to them."""
    t = _text(details)
    return event_type in PARENTING_TYPES or bool(_PARENTING.search(t)) or (bool(_MEALS.search(t))
                                                                          and not _HOUSEHOLD.search(t))


def household_matter(event_type, details=None):
    """The house, the chores, the bills: the grown-ups' business."""
    if parenting_matter(event_type, details):
        return False
    if event_type in HOUSEHOLD_TYPES:
        return True
    if event_type in ("contract_violated", "broke_promise", "unmet_expectation"):
        return bool(_HOUSEHOLD.search(_text(details)))
    return False


def kid_may_hold(world, c, target_id, event_type, details=None):
    """May c hold this against target? Not a child against the grown-ups in charge of them over the household."""
    target = (world.get("characters") or {}).get(target_id) if world else None
    if not target or not is_minor(c) or not in_charge_of(world, target, c):
        return True
    return not household_matter(event_type, details)


def _word(c, kid_word=False):
    sex = (c or {}).get("sex")
    if kid_word:
        return {"female": "daughter", "male": "son"}.get(sex, "child")
    return {"female": "mother", "male": "father"}.get(sex, "parent")


def role_line(world, a, b):
    """Who's in charge, for the script writer -- or None when neither is a minor in the other's charge."""
    for adult, kid in ((a, b), (b, a)):
        if not in_charge_of(world, adult, kid):
            continue
        an, kn, age = str(adult.get("name") or "").split(" ")[0], str(kid.get("name") or "").split(" ")[0], age_of(kid)
        try:
            from systems.family_address import parents
            is_parent = any(pid == adult.get("id") for pid, _t, _k in parents(kid, world))
        except Exception:                                 # noqa: BLE001
            is_parent = False
        who = f"{kn}'s {_word(adult)}" if is_parent else f"the grown-up {kn} lives with"
        if is_child(kid):
            return (f"{an} is {who} and in charge: sets the rules and the chores, reminds {kn} of them, has the last "
                    f"word. {kn} is {age or 'a child'} and acts it: doesn't run the house or tell {an} what to do -- "
                    f"cleaning and the household are the grown-ups' business. Asked to help, {kn} drags their feet, "
                    f"bargains or resists. {kn} is only cross with {an} for not looking after them when it lands on "
                    f"them (no dinner, nobody picking them up, a promise to them broken), and may come in upset about "
                    f"something else -- school, a friend -- without quite knowing why.")
        return (f"{an} is {who} and in charge: the house, its rules and the chores are {an}'s call. {kn} is "
                f"{age or 'a teenager'}: may argue back, sulk or negotiate, but doesn't manage the household or tell "
                f"{an} how to run it; chores given to {kn} are what {kn} pushes back on.")
    return None


def own_line(world, c, other):
    """The same, in c's own prompt (systems/conversation_acts.py::prompt_lines)."""
    of = str((other or {}).get("name") or "").split(" ")[0]
    if in_charge_of(world, other, c):
        if is_child(c):
            return (f"{of} is in charge at home: the house and the chores are the grown-ups' business, not yours to "
                    f"tell {of} about. If {of} asks you to help, you'd rather not. Only be cross with {of} for not "
                    f"looking after you when it really lands on you (no dinner, nobody coming to pick you up).")
        return (f"{of} is in charge at home: you can argue or sulk, but how the house is run is {of}'s call.")
    if in_charge_of(world, c, other):
        k = f"{of} is {age_of(other)}" if age_of(other) else f"{of} is a kid"
        return (f"You're in charge of {of}: you set the chores and the rules and remind {of} of them. {k} -- expect "
                f"{of} to act their age.")
    return None
