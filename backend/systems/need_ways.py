"""
systems/need_ways.py -- the ways a need can be met, and which of them the director has ruled out for someone (the
inspector's Review tab: an intention, "what shouldn't count as a way to meet it?").

The user (2026-12-27): rather than forbidding an activity or the intention, leave the need be and exclude certain
activities from it. So the need, the wish it raises and the activity itself all stay: they can still dance, it just
isn't how THEY get their creative outlet.

  a long-term need (systems/lt_needs.py): the activities in WAYS. One that's out doesn't satisfy the need, and the wish
      says so, with what's left ("not by: dancing; what would do: ...").
  a need with action plans (behaviour.json: hunger, getting clean, tiredness...): its plans. One that's out isn't
      chosen (brain/actionplans/runner.py::_choose). A need of the body is met some way all the same: when nothing else
      worked, the ones that are out are tried after all.

Kept with the other blocks (systems/mind_review.py): {kind: "way", need, way, circumstances}, theirs or everyone's.
"""

WAYS = {
    "creative": ("listen_to_music", "play_instrument", "dance", "sing_karaoke", "paint", "write", "make_drawing"),
    "exercise": ("jog", "sit_ups", "chin_ups", "lift_weights"),
    "play": ("mimic_adult", "play_alone", "jump_on_bed"),
}
NAMES = {"listen_to_music": "listening to music", "play_instrument": "playing an instrument", "dance": "dancing",
         "sing_karaoke": "karaoke", "paint": "painting", "write": "writing", "make_drawing": "drawing",
         "jog": "jogging", "sit_ups": "sit-ups", "chin_ups": "chin-ups", "lift_weights": "lifting weights",
         "mimic_adult": "copying a grown-up", "play_alone": "playing alone", "jump_on_bed": "jumping on the bed"}


def _behaviour(world):
    try:
        from brain.actionplans.runner import _data
        return _data(world) or {}
    except Exception:                                     # noqa: BLE001
        return {}


def _matches(itype, pattern):
    return itype == pattern or (pattern.endswith("*") and itype.startswith(pattern[:-1]))


def need_of(itype, world, c=None):
    """The need an intention is about, when it can be met in more ways than one: {id, name, ways: [{id, label}]}."""
    from systems.lt_needs import _LT_NEED_INTENTION_CONFIG
    itype = str(itype or "")
    for nid, cfg in _LT_NEED_INTENTION_CONFIG.items():
        if cfg["type"] == itype:
            ways = [{"id": w, "label": NAMES[w]} for w in WAYS.get(nid) or ()]
            if c is not None:                             # their hobbies first (systems/hobby_time.py)
                from systems.hobby_time import hobbies_for, name_of
                ways = [{"id": f"hobby:{h}", "label": f"{name_of(world, h)} (hobby)"} for h in hobbies_for(c, world, nid)] + ways
            return {"id": nid, "name": cfg["label"], "ways": ways} if len(ways) > 1 else None
    data = _behaviour(world)
    plans = {p["id"]: p for p in data.get("plans") or []}
    for i in data.get("intentions") or []:
        if i["id"] == "relieve_sexual_tension" and c is not None and (c.get("age") or 0) < 18:
            continue
        if len(i.get("plans") or []) > 1 and any(_matches(itype, str(r)) for r in i.get("replaces") or []):
            return {"id": i["id"], "name": str(i.get("name") or i["id"]).lower(),
                    "ways": [{"id": p, "label": (plans.get(p) or {}).get("name") or p.replace("_", " ")}
                             for p in i["plans"] if (plans.get(p) or {}).get("status") != "planned"]}
    return None


def is_out(c, world, need, way):
    """Has the director ruled this way out for them, as things are now?"""
    from systems import mind_review as MR
    if not (c.get("mind_blocks") or (world.get("mind_shared") or {}).get("mind_blocks")):
        return False
    MR.use_world(world)
    return any(b.get("need") == need and b.get("way") == way for b in MR._blocks(c, "way", world.get("tick", 0)))


def say(c, world, need):
    """What the wish for a long-term need adds when something is out: "" or " Not by dancing. ..."."""
    ways = WAYS.get(need) or ()
    out = [NAMES[w] for w in ways if is_out(c, world, need, w)]
    if not out:
        return ""
    left = [NAMES[w] for w in ways if NAMES[w] not in out]
    return f" Not by {' or '.join(out)}: that doesn't do it for you." + (f" What would: {', '.join(left)}." if left else "")
