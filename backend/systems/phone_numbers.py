"""
systems/phone_numbers.py -- whose number is in whose phone (the user, 2026-12-15: "does everyone have everyone's
number of their contact lists by default so to speak?" -- they did: any sim could call or text any other).

c["phone_numbers"] = {other_id: {"how", "from", "tick"}}.

  SEEDED once per character (SEED_VERSION): their household, their relatives (kinship), a partner or anyone they're
    dating, friends (designation/state friend, or friendship >= FRIEND_AT), coworkers at the same company, and anyone
    already in their message store (they called or texted before).
  LEARNED
    caller ID -- a call, text or voicemail from someone puts their number in your phone (inbox.record);
    asked for it -- ask_for_number (action_router): "can I have your number?" or "do you have X's number?" goes to
      the asked one as a request (systems/proposals.py), and they decide; accepted, the asker has it. Asking for a
      number they don't have gets "I don't have it" straight away. A dealer ("someone who sells") works the same way
      through systems/drug_contacts.py: only someone who has one can pass it on.
  CHECKED  a call or text to someone whose number they don't have doesn't go: they're told so, and how to get it.
"""

SEED_VERSION = 2
FRIEND_AT = 40.0
KID_UNTIL = 12          # a young child has the family's numbers, not the neighbours'
SEEDED_HOW = {"family at home", "family", "partner", "friend", "coworker"}
FAMILY_STATES = {"partner", "spouse", "dating", "married", "engaged", "girlfriend", "boyfriend", "lover", "ex"}
FRIEND_WORDS = {"friend", "close_friend", "best_friend"}
DEALER_WORDS = ("dealer", "sells", "seller", "drugs", "weed", "coke", "plug", "supplier", "connect")


def book(c):
    return c.setdefault("phone_numbers", {})


def knows(c, other_id, world=None):
    if not other_id or other_id == c.get("id"):
        return True
    seed(c, world)
    return other_id in book(c)


def learn(c, other_id, how, giver_id=None, world=None):
    """Puts the number in their phone. True if new."""
    if not c or not other_id or other_id == c.get("id") or other_id in book(c):
        return False
    book(c)[other_id] = {"how": how, "from": giver_id, "tick": (world or {}).get("tick", 0)}
    return True


def _company(c):
    return (c.get("job") or {}).get("company_id") or c.get("company_id")


def seed(c, world):
    """The numbers they'd have anyway. Once (by SEED_VERSION); world may be None for a check that can't seed yet."""
    if c.get("_numbers_v") == SEED_VERSION or world is None:
        return
    chars = world.get("characters") or {}
    hh = c.get("household_id")
    co = _company(c)
    # v1 used the relationship's designation, which live (2026-12-16) is "friend"/"close_friend" for nearly everyone:
    # every sim had every number, a 6-year-old the neighbours'. Re-seed: drop what seeding gave, keep what was learned
    for oid in [o for o, e in book(c).items() if (e or {}).get("how") in SEEDED_HOW]:
        del book(c)[oid]
    try:
        kid = float(c.get("age") or 30) < KID_UNTIL
    except (TypeError, ValueError):
        kid = False
    for oid, other in chars.items():
        if oid == c.get("id"):
            continue
        rel = (c.get("relationships") or {}).get(oid) or {}
        how = None
        if hh and other.get("household_id") == hh:
            how = "family at home"
        elif rel.get("kinship"):
            how = "family"
        elif kid:
            pass
        elif str(rel.get("state") or "") in FAMILY_STATES:
            how = "partner"
        elif str(rel.get("state") or "") in FRIEND_WORDS and float(rel.get("friendship") or 0) >= FRIEND_AT:
            how = "friend"
        elif co and _company(other) == co:
            how = "coworker"
        if how:
            learn(c, oid, how, world=world)
    try:                                                  # anyone they've called or texted, or who called them
        from systems.inbox import entries
        for e in entries(c, world, 500):
            oid = e.get("with")
            if oid in chars:
                learn(c, oid, "called or texted before", world=world)
    except Exception:                                     # noqa: BLE001
        pass
    c["_numbers_v"] = SEED_VERSION


def seed_all(world):
    for c in (world.get("characters") or {}).values():
        if c.get("_numbers_v") != SEED_VERSION:
            seed(c, world)
            try:
                from core import world_view as WV
                WV.touch("characters", c.get("id"))
            except Exception:                             # noqa: BLE001
                pass


def on_message(world, c, kind, direction, other_id):
    """systems/inbox.py::record: caller ID -- whoever called or texted you is in your phone now."""
    if direction == "in" and kind in ("call", "text", "voicemail", "missed_call") and other_id in (world.get("characters") or {}):
        learn(c, other_id, "they called or texted you", world=world)
    elif direction == "out" and other_id in (world.get("characters") or {}):
        learn(c, other_id, "you've been in touch", world=world)


def no_number_line(c, world, other_id):
    other = (world.get("characters") or {}).get(other_id) or {}
    first = (other.get("name") or "").split(" ")[0]
    if not first:
        return "You don't have their number. Ask them for it in person, or ask someone who'd have it (ask_for_number)."
    return (f"You don't have {first}'s number. Ask {first} for it in person, or ask someone who'd have it "
            f"(ask_for_number).")


def is_dealer_ask(text):
    t = str(text or "").lower()
    return any(w in t for w in DEALER_WORDS)


def find_person(world, text, exclude=()):
    """A character named in free text ("Pamela", "Rachel Martinez"), or None."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    chars = world.get("characters") or {}
    if t in chars:
        return t
    best = None
    for oid, o in chars.items():
        if oid in exclude:
            continue
        name = str(o.get("name") or "").lower()
        if name and (name == t or name in t):
            return oid
        first = name.split(" ")[0] if name else ""
        if first and (first == t or f" {first}" in f" {t}"):
            best = best or oid
    return best


def ask(world, asker, asked, about=None):
    """ask_for_number. about: None / asked's own id = their own number; a person; or a dealer.
    Returns {"ok", "line", "proposal_id"?}."""
    chars = world.get("characters") or {}
    seed(asker, world)
    seed(asked, world)
    dealer = is_dealer_ask(about)
    owner_id = None if dealer else (find_person(world, about, exclude=(asker["id"],)) if about else asked["id"])
    if not dealer and not owner_id:
        return {"ok": False, "line": f"Whose number? Say who you want {asked.get('first_name') or 'them'} to give you."}
    if not dealer and owner_id == asked["id"]:
        topic, what = f"number_of:{asked['id']}", "their own phone number"
    elif dealer:
        from systems.drug_contacts import known as dealers_known
        mine = {k["id"] for k in dealers_known(asker)}
        theirs = [k for k in dealers_known(asked) if k["id"] not in mine]
        if not theirs:
            return {"ok": False, "line": f"{asked.get('first_name') or 'They'} doesn't know anyone who sells -- "
                                         f"or isn't saying.", "answered": "doesnt_know"}
        topic, what = f"dealer_number:{theirs[-1]['id']}", "the number of someone who sells drugs"
    else:
        if knows(asker, owner_id, world):
            return {"ok": False, "line": "You already have that number."}
        if not knows(asked, owner_id, world):
            first = (chars.get(owner_id, {}).get("name") or "them").split(" ")[0]
            return {"ok": False, "line": f"{asked.get('first_name') or 'They'} doesn't have {first}'s number.",
                    "answered": "doesnt_know"}
        topic, what = f"number_of:{owner_id}", f"{chars[owner_id].get('name')}'s phone number"
    from systems.proposals import propose
    text = f"Can I have {what}?" if "own" not in what else "Can I have your number?"
    proposal = propose(asker, [asked], "request", topic, {"text": text, "situation": f"asking for {what}",
                                                          "urgency": 40}, world)
    return {"ok": True, "proposal_id": proposal["id"], "line": f"You asked {asked.get('first_name')} for {what}."}


def on_request_resolved(proposal, world, accepted):
    """systems/proposals.py::_maybe_resolve for a number request."""
    topic = str(proposal.get("chore_id") or "")
    if not (topic.startswith("number_of:") or topic.startswith("dealer_number:")):
        return False
    chars = world.get("characters") or {}
    asker = chars.get(proposal.get("proposer_id"))
    giver = chars.get((proposal.get("recipients") or [None])[0])
    if not asker or not giver:
        return True
    ref = topic.split(":", 1)[1]
    gname = giver.get("first_name") or (giver.get("name") or "").split(" ")[0]
    line = None
    if not accepted:
        line = f"{gname} wouldn't give you the number."
    elif topic.startswith("dealer_number:"):
        from systems.drug_contacts import find, learn as learn_dealer
        d = find(world, ref)
        if d and learn_dealer(asker, world, d, f"{gname} passed on the number"):
            line = f"{gname} gave you a number for {d['name']}, who sells."
            _remember(giver, world, f"I gave {asker.get('name')} a dealer's number.", ["drugs", "secret"])
    else:
        how = "they gave it to you" if ref == giver["id"] else f"{gname} gave it to you"
        if learn(asker, ref, how, giver_id=giver["id"], world=world):
            owner = chars.get(ref) or {}
            line = f"You have {owner.get('name') or 'their'}'s number now ({how})."
            if ref == giver["id"]:
                learn(giver, asker["id"], "swapped numbers", world=world)
            else:
                _remember(giver, world, f"I gave {asker.get('name')} {owner.get('name')}'s number.", ["phone"])
    if line:
        asker.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(line)
    return True


def _remember(c, world, text, tags):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=0.35, tags=tags, tick=world.get("tick", 0), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def context_line(c, world):
    """For the prompt: whose numbers they have (so they know who they can call)."""
    seed(c, world)
    chars = world.get("characters") or {}
    names = [chars[o].get("name") for o in book(c) if o in chars]
    if not names:
        return "You have no numbers in your phone."
    shown = ", ".join(names[:14]) + (f" and {len(names) - 14} more" if len(names) > 14 else "")
    return (f"Numbers in your phone: {shown}. For anyone else, ask them for it, or ask someone who'd have it "
            f"(ask_for_number).")
