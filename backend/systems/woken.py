"""
systems/woken.py -- woken up by someone who wants something: do it (or say why not), THEN back to bed.

The user, 2026-12-15: "if they are awoken by a sim with a specific request and they accept and get up then ofc this
should be a one time agreement to do this activity and then they won't go back to bed until they finished, or else can't
perform the activity as we discussed, then they will tell why and then go back to bed".

  note(c, world, by_id, said)   systems/action_router.py::_speak_to_sleeper -- someone woke c ("Hey, wake up -- I'm
                                hungry"): c["_woken"] = {"by", "tick", "said"}
  commitments(c, world)         what c took on for that person since: an intention about them (target_id / child_id /
                                for_char_id, or a type naming them -- feed_child_<id>) or a one-off agreement with them
                                (systems/agreements.py), not yet done. Those are made pressing (>= COMMIT_PRIORITY, above a
                                night's sleep) so they come first.
  pending(c, world)             any left: the sleep plan holds off going back to bed (brain/actionplans/runner.py --
                                woken in the night is "back to sleep", but not before this)
  on_blocked                    one of them can't be done (its plan is blocked): they tell the person who woke them why --
                                "Sorry, I can't -- <why>. I'm going back to bed." -- drop it, and back to bed.

Nothing taken on (it was only talk): straight back to bed once the talk is over. All of it lapses after WOKEN_FOR_S.
"""

WOKEN_FOR_S = 2 * 3600
COMMIT_PRIORITY = 80


def note(c, world, by_id, said=""):
    c["_woken"] = {"by": by_id, "tick": world.get("tick", 0), "said": str(said or "")[:200]}


def _about(i, by):
    return by in (i.get("target_id"), i.get("child_id"), i.get("for_char_id")) or str(i.get("type") or "").endswith(by)


def commitments(c, world):
    w = c.get("_woken")
    if not w:
        return []
    tick = world.get("tick", 0)
    if tick - w["tick"] > WOKEN_FOR_S:
        c.pop("_woken", None)
        return []
    by, since = w["by"], w["tick"]
    out = []
    for i in c.get("active_intentions") or []:
        if _about(i, by) and (i.get("created_at") or 0) >= since:
            if (i.get("priority") or 0) < COMMIT_PRIORITY:
                i["priority"] = COMMIT_PRIORITY
            out.append(("intention", i))
    for a in c.get("agreements") or []:
        if (a.get("mine") and a.get("kind") == "once" and by in (a.get("with") or [])
                and (a.get("since_tick") or 0) >= since and a.get("status") not in ("done", "lapsed")):
            out.append(("agreement", a))
    return out


def pending(c, world):
    if commitments(c, world):
        return True
    c.pop("_woken", None)                                # nothing (left) to do for them: done being woken
    return False


def on_blocked(data, world):
    """intention.blocked (runner._finish): if it was something they took on for whoever woke them, they say why not."""
    c = (world.get("characters") or {}).get((data or {}).get("character_id"))
    if not c or not c.get("_woken"):
        return
    iid = (data or {}).get("intention")
    mine = [i for kind, i in commitments(c, world) if kind == "intention"]
    from brain.actionplans.runner import live_intention_for

    def plan_id(i):                                      # the plan's intention (reduce_hunger, ...) for this one
        li = live_intention_for(world, i.get("type"))
        return (li or {}).get("id")
    hit = next((i for i in mine if i.get("type") == iid or plan_id(i) == iid), None)
    if hit is None:
        return
    tell_cant(c, world, hit, data.get("why") or "it didn't work out")


def tell_cant(c, world, intention, why):
    w = c.get("_woken") or {}
    o = (world.get("characters") or {}).get(w.get("by"))
    try:
        c["active_intentions"].remove(intention)
    except (ValueError, KeyError, AttributeError):
        pass
    if not o:
        return
    name = o.get("first_name") or (o.get("name") or "").split(" ")[0]
    line = f"Sorry {name}, I can't -- {why}. I'm going back to bed."
    try:
        if o.get("building_id") == c.get("building_id") and not o.get("off_grid"):
            from systems.incidental_speech import fire_incidental
            fire_incidental(c, "statement", line, world, target_id=o["id"])
        else:
            from systems.conversation_motivation import raise_intention
            raise_intention(c, world, "exchange_information", o["id"], 0.6, f"you couldn't do it for them: {why}")
        from brain.memory import store_memory
        store_memory(o, f"{c.get('name')} couldn't do it for me ({why}) and went back to bed.", importance=0.35,
                     tags=["request", "declined"], tick=world.get("tick", 0), source="heard", people=[c["id"]])
    except Exception as exc:                             # noqa: BLE001
        print(f"[woken] tell: {exc!r}")


from core.event_bus import subscribe as _subscribe       # noqa: E402
_subscribe("intention.blocked", on_blocked)
