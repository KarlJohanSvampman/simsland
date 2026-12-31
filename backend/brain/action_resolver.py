"""
brain/action_resolver.py

Resolves a free-text target description ("the woman in the red dress",
"the fridge") against the real candidate ids build_available_actions()
already computed — deterministic fuzzy string matching, not an LLM call.

Why fuzzy strings and not a real vector search: this codebase's old
similarity module (deleted — it was a SHA-256 hash tiled into floats, not
real semantic vectors, so similarity between two paraphrases of the same
concept was close to random noise) confirmed that route is a dead end
without standing up real vectors, which would mean a new Ollama call per
resolution — a direct violation of this overhaul's
single-LLM-call-per-decision constraint. Fuzzy string matching is a good
fit here anyway: candidate pools are always small (≤8 nearby people, ≤15
known contacts, a handful of props), and target_description is drawn from
vocabulary the prompt itself just handed the model (names, tags,
descriptions already in brain/context_builder.py's output), so token
overlap against those same source strings is close to an oracle — this
isn't the open-vocabulary retrieval problem a real vector search would
solve.

Currently a no-op hook: agent_loop.py::process_decision() only calls
resolve_target() when action.get("target_description") is set and
action.get("target") is not — the pre-Round-7 envelope never sets
target_description, so this round ships fully inert on the live schema
until Round 7 flips the response format. Round 6's own verification
confirms that inertness directly (see plan).
"""

import difflib
import re

ACCEPT_THRESHOLD = 0.55
AMBIGUITY_MARGIN = 0.12

_STOPWORDS = {
    "the", "a", "an", "with", "in", "on", "at", "of", "and", "who", "that",
    "is", "wearing", "standing", "near", "your", "you", "to", "it",
}


def _normalize(text):
    if isinstance(text, (list, tuple, set)):          # e.g. a relationship given as its list of labels
        text = " ".join(str(t) for t in text)
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    tokens = [t for t in text.split() if t and t not in _STOPWORDS]
    return " ".join(tokens)


def _token_set_f1(a_tokens, b_tokens):
    a, b = set(a_tokens), set(b_tokens)
    if not a or not b:
        return 0.0
    overlap = len(a & b)
    if overlap == 0:
        return 0.0
    precision = overlap / len(a)
    recall = overlap / len(b)
    return 2 * precision * recall / (precision + recall)


def _score(desc, bag_strings):
    """Score a free-text description against a candidate's text bag
    (list of strings — name, tags, description, etc.). Returns 0..1.
    Exported for reuse: Round 8's describe action aspect matching, Round
    9's recall memory-text matching, interact's `detail` matching against
    a prop's own interactions list.
    """
    norm_desc = _normalize(desc)
    if not norm_desc:
        return 0.0
    desc_tokens = norm_desc.split()

    best = 0.0
    for raw in bag_strings:
        if not raw:
            continue
        norm_bag = _normalize(raw)
        if not norm_bag:
            continue

        # Exact-id match handled by the caller (ids aren't normalized text).
        if norm_desc == norm_bag:
            best = max(best, 0.95)
            continue

        # name as a whole word in the description
        if norm_bag and re.search(rf"\b{re.escape(norm_bag)}\b", norm_desc):
            best = max(best, 0.90)
            continue

        # description as a whole phrase in the bag string
        if norm_desc and re.search(rf"\b{re.escape(norm_desc)}\b", norm_bag):
            best = max(best, 0.85)
            continue

        bag_tokens = norm_bag.split()
        f1 = _token_set_f1(desc_tokens, bag_tokens)
        ratio = difflib.SequenceMatcher(None, norm_desc, norm_bag).ratio()
        combined = min(0.80, 0.6 * f1 + 0.4 * ratio)
        best = max(best, combined)

    return best


def _character_bag(entry):
    bag = [entry.get("name")]
    if entry.get("description"):
        bag.append(entry["description"])
    if entry.get("relationship"):
        bag.append(entry["relationship"])
    if entry.get("activity"):
        bag.append(entry["activity"])
    return [b for b in bag if b]


def _prop_bag(entry):
    bag = [entry.get("template"), entry.get("name")]
    bag.extend(entry.get("tags") or [])
    bag.extend(entry.get("interactions") or [])
    return [b for b in bag if b]


def _contact_bag(entry):
    bag = [entry.get("name")]
    if entry.get("relationship"):
        bag.append(entry["relationship"])
    return [b for b in bag if b]


def _generic_bag(entry):
    bag = [entry.get("name"), entry.get("kind"), entry.get("slot"), entry.get("topic")]
    return [b for b in bag if b]


_POOL_KEYS = {
    "prop": ("interactable_props", _prop_bag),
    "character": ("nearby_characters", _character_bag),
    "contact": ("known_contacts", _contact_bag),
    "item": ("held_stack_names", _generic_bag),
    "device": ("snoopable_devices", _generic_bag),
    "proposal": ("open_proposals", _generic_bag),
    "wall": ("nearby_walls", _generic_bag),
    "venue": ("town_places", _generic_bag),
}


def _candidate_pool(kind, available_actions):
    """Return [(id, bag_strings)] for one target kind."""
    if kind == "prop_or_character":
        props = _candidate_pool("prop", available_actions)
        chars = _candidate_pool("character", available_actions)
        return props + chars
    if kind == "any":
        pool = []
        for k in ("character", "prop", "contact", "item", "device", "proposal"):
            pool.extend(_candidate_pool(k, available_actions))
        return pool

    spec = _POOL_KEYS.get(kind)
    if not spec:
        return []
    list_key, bag_fn = spec
    entries = available_actions.get(list_key) or []
    out = []
    for entry in entries:
        eid = entry.get("id") or entry.get("item_id") or entry.get("proposal_id") or entry.get("wall_id")
        if not eid:
            continue
        out.append((eid, bag_fn(entry)))
    return out


# Move-type actions may also target a room of the building the character is in.
_ROOM_MOVE_TYPES = {"move", "jog_to", "sneak_to",
                    "visit_place"}   # "visit_place | the dining room" is a walk to a room (systems/venues.py)


def _room_target(c, world, description):
    """A room of this building ("towards the kitchen"), else a household's home
    ("Susan Moreau's house", "the Moreaus") -- systems/room_targets.py."""
    try:
        from systems.room_targets import match_room, match_building
        return match_room(c, world, description) or match_building(c, world, description)
    except Exception as exc:                       # noqa: BLE001 -- a place fallback must never break resolution
        print(f"[action_resolver] place match failed for {c.get('id')}: {exc!r}")
        return None


def _person_named(c, world, description):
    """Someone they know (housemates first) named in the description, when that person isn't in view."""
    norm = f" {_normalize(description)} "
    chars, hh = world.get("characters") or {}, c.get("household_id")
    known = [o for i, o in chars.items() if i != c.get("id") and o.get("alive") is not False
             and ((hh and o.get("household_id") == hh) or i in (c.get("relationships") or {}))]
    hits = []
    for o in known:
        full = _normalize(o.get("name") or "")
        at = [norm.find(f" {n} ") for n in (full, full.split(" ")[0] if full else "") if n and f" {n} " in norm]
        if at:
            hits.append((min(at), o.get("household_id") != hh, o["id"]))
    return chars[min(hits)[2]] if hits else None


def go_to_person(c, world, description):
    """Walking to someone who isn't here: to where they live, which is the place to look for them. (target, None), or (None, what to
    know) when that is no use. Live 2026-12-31: Marcus, off the bus, wanted to go to Elena at home two dozen times and was told there was
    nothing here matching that."""
    who = _person_named(c, world, description)
    if not who:
        return None, None
    from systems.room_targets import BUILDING_TARGET_PREFIX
    first = str(who.get("name") or "They").split(" ")[0]
    hh = (world.get("households") or {}).get(who.get("household_id")) or {}
    home = hh.get("home_id") or next(iter(hh.get("building_ids") or []), None)
    if home and c.get("building_id") != home:
        return f"{BUILDING_TARGET_PREFIX}{home}", None
    if who.get("building_id") == c.get("building_id") and c.get("building_id") and not who.get("off_grid"):
        return who["id"], None                            # somewhere in this house: they look for them (systems/house_search.py)
    return None, f"{first} isn't here, and you don't know where they are right now. Call or text them, or wait until they're back."


def resolve_target(c, world, action_type, description, available_actions):
    """resolve_in_view(), then -- for a prop nothing in view matches -- the things the character knows are around but
    can't see right now (systems/spotted.py: their home, what they've noticed elsewhere), nearest first."""
    result = resolve_in_view(c, world, action_type, description, available_actions)
    if result["id"] is not None or result["ambiguous"] or not description:
        return result
    from systems.action_registry import ACTION_SPECS
    kind = ACTION_SPECS.get(action_type, {}).get("target", "any")
    remembered = (available_actions or {}).get("remembered_props") or []
    if kind not in ("prop", "prop_or_character", "any") or not remembered:
        return result
    best = None
    for entry in remembered:                       # already nearest first: the first of equal scores wins
        score = _score(description, _prop_bag(entry))
        if score >= ACCEPT_THRESHOLD and (best is None or score > best[1]):
            best = (entry["id"], score)
    if best is None:
        return result
    return {"id": best[0], "score": best[1], "kind": "prop", "ranked": [best], "ambiguous": False,
            "remembered": True}


def resolve_in_view(c, world, action_type, description, available_actions):
    """Resolve a free-text target description against the real candidate
    ids for this action type (via systems/action_registry.py's target
    spec). Returns:
        {"id": str|None, "score": float, "kind": str,
         "ranked": [(id, score), ...], "ambiguous": bool}
    id is None when nothing clears ACCEPT_THRESHOLD, or when the top two
    candidates are within AMBIGUITY_MARGIN of each other (ambiguous=True).
    """
    from systems.action_registry import ACTION_SPECS

    spec = ACTION_SPECS.get(action_type, {})
    kind = spec.get("target", "any")

    if kind == "none" or not description:
        return {"id": None, "score": 0.0, "kind": kind, "ranked": [], "ambiguous": False}

    pool = _candidate_pool(kind, available_actions)

    ranked = sorted(
        ((cid, _score(description, bag)) for cid, bag in pool),
        key=lambda pair: pair[1],
        reverse=True,
    )

    if not ranked:
        from brain.cognition_scheduler import record_resolver_outcome
        room = _room_target(c, world, description) if action_type in _ROOM_MOVE_TYPES else None
        if room:                                    # nothing nearby at all, but a room was named
            record_resolver_outcome("accept")
            return {"id": room, "score": ACCEPT_THRESHOLD, "kind": room.split(":", 1)[0],
                    "ranked": [(room, ACCEPT_THRESHOLD)], "ambiguous": False}
        record_resolver_outcome("fail")
        return {"id": None, "score": 0.0, "kind": kind, "ranked": [], "ambiguous": False}

    top_id, top_score = ranked[0]
    ambiguous = (
        len(ranked) > 1
        and top_score - ranked[1][1] < AMBIGUITY_MARGIN
        and top_score >= ACCEPT_THRESHOLD
    )

    from brain.cognition_scheduler import record_resolver_outcome

    # A walk to a ROOM ("towards the kitchen") or someone's HOUSE ("Susan's house") matches no
    # person or prop: before failing, see whether the description names one (systems/room_targets.py).
    if (top_score < ACCEPT_THRESHOLD or ambiguous) and action_type in _ROOM_MOVE_TYPES:
        room = _room_target(c, world, description)
        if room:
            record_resolver_outcome("accept")
            return {"id": room, "score": ACCEPT_THRESHOLD, "kind": room.split(":", 1)[0],
                    "ranked": [(room, ACCEPT_THRESHOLD)] + ranked[:4], "ambiguous": False}

    if ambiguous:                                  # the same kind of thing twice: the nearest one (a second ceiling light
        pick = _nearest_of_tied(ranked, available_actions)   # isn't a different choice -- live 2026-12-17, Margaret
        if pick:                                             # asked about "the ceiling light" three times running)
            record_resolver_outcome("accept")
            return {"id": pick, "score": top_score, "kind": kind, "ranked": ranked[:5], "ambiguous": False}

    if top_score < ACCEPT_THRESHOLD or ambiguous:
        record_resolver_outcome("ambiguous" if ambiguous else "fail")
        return {
            "id": None, "score": top_score, "kind": kind,
            "ranked": ranked[:5], "ambiguous": ambiguous,
        }

    record_resolver_outcome("accept")
    return {
        "id": top_id, "score": top_score, "kind": kind,
        "ranked": ranked[:5], "ambiguous": False,
    }


def _entries_by_id(available_actions):
    out = {}
    for key in ("interactable_props", "nearby_characters", "known_contacts", "held_stack_names", "snoopable_devices",
                "open_proposals", "nearby_walls", "town_places"):
        for e in (available_actions or {}).get(key) or []:
            if isinstance(e, dict):
                eid = e.get("id") or e.get("item_id") or e.get("proposal_id") or e.get("wall_id")
                if eid:
                    out[eid] = e
    return out


def _label(e):
    return str(e.get("name") or e.get("template") or e.get("kind") or "").replace("_", " ").strip().lower()


def _nearest_of_tied(ranked, available_actions):
    """Of the candidates tied at the top, all the same kind of thing (same template / name): the nearest. None when
    they're genuinely different things."""
    top = ranked[0][1]
    tied = [cid for cid, s in ranked if top - s < AMBIGUITY_MARGIN]
    entries = _entries_by_id(available_actions)
    labels = {cid: _label(entries.get(cid) or {}) for cid in tied}
    best_label = labels.get(ranked[0][0])
    same = [cid for cid in tied if labels.get(cid) and labels[cid] == best_label]
    if not best_label or len(same) < 1:
        return None
    others = [s for cid, s in ranked if cid in tied and cid not in same]
    if others and min(s for cid, s in ranked if cid in same) - max(others) < 0.02:
        return None                                       # something different scores as well: really ambiguous

    def dist(cid):
        d = (entries.get(cid) or {}).get("distance")
        return d if isinstance(d, (int, float)) else 1e9
    return min(same, key=dist)


def resolve_and_apply(c, world, action, available_actions):
    """Mutate action["target"] in place from action["target_description"]
    if present and target isn't already set. On failure, stage a
    corrective description and wake the character for one retry (shares
    Round 10's turn budget) instead of silently wasting the tick — a real
    improvement over the old silent-drop-on-unresolvable-target behavior.
    Returns True if a target was resolved or none was needed, False if the
    action should be treated as failed this tick (staged + rescheduled).
    """
    description = action.get("target_description")
    if not description or action.get("target"):
        return True

    # "ACTION: interact | Donna Moreau" -- the model "using" a person (the thought log read "I use Donna Moreau").
    # A person isn't a prop: if the target is someone they can see, it's talking to them.
    if action.get("type") == "interact":
        person = resolve_target(c, world, "socialize", description, available_actions)
        if person["id"] is not None and person["id"] in (world.get("characters") or {}):
            action["type"] = "socialize"
            action["target"] = person["id"]
            return True

    result = resolve_target(c, world, action.get("type", ""), description, available_actions)
    if result["id"] is not None:
        action["target"] = result["id"]
        return True

    if result["kind"] in ("none",):
        return True

    away = None
    if not result["ambiguous"] and action.get("type") in _ROOM_MOVE_TYPES:
        target, away = go_to_person(c, world, description)
        if target:
            action["target"] = target
            return True

    from brain.cognition_scheduler import wake_character
    if away:
        text = away
    elif result["ambiguous"]:
        entries = _entries_by_id(available_actions)    # the things by what they are, not their ids
        options = ", ".join(f'"{_label(entries.get(cid) or {}) or cid}"' for cid, _ in result["ranked"][:3])
        text = (
            f"You reach for \"{description}\" but there's more than one thing "
            f"that could match ({options}) — you'll need to be more specific."
        )
    elif action.get("type") in _ROOM_MOVE_TYPES and re.search(r"\bbus\b|\bbus stop|\btown\b|\bcity\b|\bstation\b",
                                                              str(description), re.I):
        # live 2026-12-17: "move | towards the bus stop | to catch the bus to town", three times running -- a stop isn't
        # a place to walk to; the trip is
        text = (f"\"{description}\" isn't somewhere you walk to here. To go into town, choose visit_place with where "
                f"you want to go -- you'll get there (by bus or car) on your own.")
    else:
        text = (
            f"You reach for \"{description}\" but there's nothing here matching "
            f"that."
        )
    cog = c.setdefault("cognition", {})
    cog.setdefault("staged_knowledge", []).append(text)
    wake_character(c, world, "resolution_failed")
    return False
