"""
systems/item_fetch.py -- getting what an activity needs, and what becomes of it afterwards (the user, 2026-12-15: "when they
want to do a certain activity that requires items they need to find them first and get them as part of setting up for
this activity ... unless someone puts the items back or in storage elsewhere after finishing the activity they will be
left lying around").

The old design for this (hobby_planner.plan_hobby -> the activity queue's search_room / retrieve_item / return_item tasks)
was never wired in -- plan_hobby is called nowhere -- and its two executors (activities.py::_execute_search_room,
_execute_retrieve_or_return) were never written: dispatching either would have crashed. This makes them real, on real
items in real storage (systems/home_stock.py):

  NEEDS[activity] -- what it takes: a list of "one of these" groups ("toothbrush"; "markers" or "pencil" or "paint_set").
  prepare(c, world, activity) at start_activity:
    "ok"        everything's on them already (in a pocket or a hand)
    "fetching"  some of it is at home: a queue of fetches (walk to the cabinet / where it's lying, take it out -- it's in
                their hand, drawn there), then the activity itself (task "begin_activity")
    "missing"   not to be had: not theirs, not the household's, nowhere at home -- it goes on their shopping list
                (systems/wants.py), they're told once, and it is left at that until there is one
    Only their own things or the household's common things are taken -- not someone else's toothbrush.
  after the activity (event activity_finished): whatever was fetched for it is put back where it came from (a return
    trip, queued) by the tidy -- or left where they are, lying out (systems/litter.py's leave_chance), theirs or the
    household's, until someone puts it away.
"""

import random
from systems.build_up import builds

NEEDS = {
    "brush_teeth":  [("toothbrush",)],
    "apply_makeup": [("makeup_kit",)],
    "shave":        [("razor", "electric_razor")],
    "read_book":    [("book", "reference_books", "school_books")],
    "make_drawing": [("markers", "pencil", "paint_set")],
    "paint":        [("paint_set",), ("canvas",), ("brush",)],
    "water_plants": [("watering_can",)],
    "clean_floors": [("vacuum_cleaner",)],     # carried there (both hands); the mop and bucket stay abstract
}
DAILY = {"toothbrush", "razor", "electric_razor", "school_books"}      # needed, not just nice to have (systems/wants.py "essential")
HOUSEHOLD_THINGS = {"vacuum_cleaner", "watering_can"}     # for everyone in the house, whoever paid (live 2026-12-31: Sofia had bought the
                                                          # vacuum cleaner, so Leo and Viktor found "none at home")
REACH = 1.6
FETCH_GIVE_UP_S = 5 * 60
FETCH_STALE_S = 30 * 60       # a fetch (and what it was for) not got to by now is dropped: they'd decide on it again
SWEEP_S = 10


def _mine_or_ours(c, item):
    oid = item.get("owner_id")
    if item.get("template_id") in HOUSEHOLD_THINGS:
        return True                                        # only looked for in their own home
    return oid in (None, c.get("id")) and (item.get("shared") or oid == c.get("id") or
                                          item.get("household_id") in (None, c.get("household_id")))


def _on_them(c, templates):
    for it in list(c.get("inventory") or []) + list(c.get("held_stack") or []):
        if it.get("template_id") in templates:
            return it
    return None


def _find_at_home(c, world, templates):
    """(item, source): source {"container_id"} for storage, {"placed": True} for one lying about. Their own first, then
    the household's common ones; nearest storage first."""
    hh = (world.get("households") or {}).get(c.get("household_id")) or {}
    from systems.home_stock import storage_in_home, home_buildings
    homes = home_buildings(hh)
    cands = []
    from systems.prop_locks import may_open
    for prop, _room in storage_in_home(world, hh):
        if prop.get("lock") and not may_open(c, world, prop, tell=False):
            continue                                       # locked and they can't get in (systems/prop_locks.py)
        for it in prop.get("items") or []:
            if it.get("template_id") in templates and _mine_or_ours(c, it):
                cands.append((it, {"container_id": prop["id"]}, prop.get("x", 0), prop.get("y", 0)))
    for it in (world.get("placed_items") or {}).values():
        if isinstance(it, dict) and it.get("template_id") in templates and it.get("building_id") in homes \
                and _mine_or_ours(c, it):                 # lying out, or kept loose where it belongs
            cands.append((it, {"placed": True}, it.get("x", 0), it.get("y", 0)))
    if not cands:
        return None, None
    cx, cy = c.get("x", 0), c.get("y", 0)
    it, src, _, _ = min(cands, key=lambda t: (t[0].get("owner_id") != c.get("id"), abs(t[2] - cx) + abs(t[3] - cy)))
    return it, src


def _tname(world, tid):
    return ((((world.get("definitions") or {}).get("item_templates") or {}).get(tid) or {}).get("name")
            or str(tid).replace("_", " ")).lower()


# ── one fetch at a time, carried through ─────────────────────────────────────────────────────────────────────────────
# Live 2026-12-26: nothing ever took the queue further. They fetched the toothbrush and the "begin_activity" after it
# waited until they next decided to brush their teeth -- which queued the whole thing once more. Rachel had 80 of them,
# every one of the nine had some, and planned tasks add to the stress of waiting (systems/backlog.py).

def is_fetch_task(t):
    p = t.get("params") or {}
    return t.get("type") in ("begin_activity", "return_item") or (t.get("type") == "retrieve_item" and bool(p.get("for")))


def _what_for(t):
    p = t.get("params") or {}
    return p.get("activity") if t.get("type") == "begin_activity" else p.get("for")


def tidy_queue(c, world):
    """Drop the fetches that are over: finished, given up, cut short by something else, waiting on one that failed, or
    left for too long (and those from before tasks were dated). Other tasks in the queue aren't touched."""
    q = c.get("activity_queue") or []
    if not any(is_fetch_task(t) for t in q):
        return 0
    tick = world.get("tick", 0)
    running = (c.get("activity") or {}).get("_queue_task_id")
    for t in q:
        if not is_fetch_task(t) or t["status"] not in ("pending", "active"):
            continue
        if t.get("tick") is None or tick - t["tick"] > FETCH_STALE_S:
            t["status"] = "failed"
        elif t["status"] == "active" and t["id"] != running:
            t["status"] = "failed"                        # something else came up in the middle of it
    status = {t["id"]: t["status"] for t in q}
    for t in q:                                           # in order: a task comes after what it depends on
        if is_fetch_task(t) and t["status"] == "pending" \
                and any(status.get(d, "failed") in ("failed", "skipped") for d in t.get("depends_on") or []):
            t["status"] = status[t["id"]] = "failed"
    needed = {d for t in q if t["status"] in ("pending", "active") for d in t.get("depends_on") or []}
    keep = [t for t in q if not is_fetch_task(t) or t["status"] in ("pending", "active") or t["id"] in needed]
    c["activity_queue"] = keep
    return len(q) - len(keep)


def _drop_fetch_for(c, activity):
    c["activity_queue"] = [t for t in c.get("activity_queue") or [] if not (is_fetch_task(t) and _what_for(t) == activity)]


def _fetching_now(c, activity):
    running = (c.get("activity") or {}).get("_queue_task_id")
    return bool(running) and any(t["id"] == running and _what_for(t) == activity for t in c.get("activity_queue") or [])


def carry_on(c, world):
    """The next step of a fetch: the next thing, the activity it was for, or putting one back."""
    if c.get("activity"):
        return False
    tidy_queue(c, world)
    if not any(is_fetch_task(t) for t in c.get("activity_queue") or []):
        return False
    from systems.activity_queue import process_activity_queue
    return process_activity_queue(c, world, only=is_fetch_task)


def sweep(world, entry=None):
    from systems.idle_filler import _talking
    for c in (world.get("characters") or {}).values():
        if not c.get("activity_queue"):
            continue
        tidy_queue(c, world)
        if c.get("activity") or c.get("alive") is False or c.get("off_grid") or c.get("travel_state") \
                or c.get("is_moving") or not c.get("building_id"):
            continue
        if any(is_fetch_task(t) for t in c["activity_queue"]) and not _talking(c, world):
            try:
                carry_on(c, world)
            except Exception as exc:                      # noqa: BLE001
                print(f"[item_fetch] {c.get('id')}: {exc!r}")


def _on_its_way(c, world, group):
    return any(d.get("catalog_id") in group and d.get("household_id") == c.get("household_id") and d.get("status") == "in_transit"
               for d in world.get("deliveries") or [])


def _to_list(c, world, activity, group):
    """On the shopping list. False when it already was (theirs, or a housemate's for a thing the whole house uses), or is ordered."""
    from systems.wants import add_want, listed
    if any(listed(c, t) for t in group) or _on_its_way(c, world, group):
        return False
    if group[0] in HOUSEHOLD_THINGS:
        chars = world.get("characters") or {}
        hh = (world.get("households") or {}).get(c.get("household_id")) or {}
        if any(listed(chars.get(m) or {}, group[0]) for m in hh.get("members") or []):
            return False
    add_want(c, world, _tname(world, group[0]), f"to {activity.replace('_', ' ')}", source=f"missing:{group[0]}",
             essential=group[0] in DAILY, item=group[0])
    return True


def without(c, world, activity):
    """They can't do it for now: what it takes is on the shopping list, or on its way (systems/body_intentions.py leaves it then)."""
    from systems.wants import listed
    return any(not _on_them(c, g) and (any(listed(c, t) for t in g) or _on_its_way(c, world, g)) and _find_at_home(c, world, g)[0] is None
               for g in NEEDS.get(activity) or [])


def prepare(c, world, activity, resume_action=None):
    """resume_action: an action to route once the things are in hand (an "interact" with the sink), instead of
    start_activity(activity)."""
    if c.get("_items_ready_for") == activity:
        c.pop("_items_ready_for", None)
        return "ok"
    needs = NEEDS.get(activity)
    if not needs or c.get("is_workplace_npc"):
        return "ok"
    tidy_queue(c, world)
    if _fetching_now(c, activity):
        return "fetching"                                  # already on their way to get it
    _drop_fetch_for(c, activity)                           # decided on it anew: that replaces an unfinished one
    fetch, missing = [], []
    found_now = [t for g in needs for t in g if _on_them(c, [t]) or _find_at_home(c, world, [t])[0] is not None]
    if found_now:
        resolve_missing(c, world, found_now)               # it turned up: the old "there's none" stops steering them
    for group in needs:
        if _on_them(c, group):
            continue
        it, src = _find_at_home(c, world, group)
        if it is None:
            missing.append(group)
        else:
            fetch.append((it, src))
    if missing:
        new = [g for g in missing if _to_list(c, world, activity, g)]
        if new:                                            # once: after that it's on the list, and no use trying
            what = " and ".join(" or ".join(_tname(world, t) for t in g) for g in new)
            doing = activity.replace("_", " ")
            c["active_intentions"] = [i for i in c.get("active_intentions") or [] if i.get("type") != activity]
            from brain.memory import store_memory
            store_memory(c, f"I wanted to {doing} but there's no {what} at home, so I put it on my shopping list.",
                         importance=0.35, tags=["missing_item"], tick=world.get("tick", 0), source="internal")
            from brain.cognition_scheduler import wake_character
            wake_character(c, world, "cant_talk", {"line": f"You can't {doing}: there's no {what} at home. It's on your shopping list now -- "
                                                           f"leave it until it's been bought, and do something else."})
        return "missing"
    if not fetch:
        return "ok"
    from systems.activity_queue import queue_task, process_activity_queue
    last = None
    for it, src in fetch:
        last = queue_task(c, "retrieve_item", {"item_id": it["id"], "template_id": it.get("template_id"),
                                               "container_id": src.get("container_id"), "placed": bool(src.get("placed")),
                                               "for": activity}, depends_on=[last] if last else None,
                          tick=world.get("tick", 0))
    queue_task(c, "begin_activity", {"activity": activity, "action": resume_action}, depends_on=[last],
               tick=world.get("tick", 0))
    process_activity_queue(c, world, only=lambda t: is_fetch_task(t) and _what_for(t) == activity)
    return "fetching"


# ── the fetch / put-back step (activities.py::_execute_retrieve_or_return) ───────────────────────────────────────────

def _target_point(world, act):
    from systems.containers import resolve_container
    if act.get("spot"):                                   # back to where it's kept loose
        return (act["spot"].get("x", 0), act["spot"].get("y", 0)), None
    if act.get("container_id") or (act.get("target_id") and not act.get("placed")):
        prop = resolve_container(None, world, act.get("container_id") or act.get("target_id"))
        if prop is not None and "x" in prop:
            try:
                from systems.action_router import _walk_target_for
                return _walk_target_for(prop, "grab_item", world), prop
            except Exception:                             # noqa: BLE001
                return (prop.get("x", 0), prop.get("y", 0)), prop
    it = (world.get("placed_items") or {}).get(act.get("item_id"))
    if it:
        return (it.get("x", 0), it.get("y", 0)), None
    return None, None


def _done(c, world, task_type, ok, why):
    from systems.activity_queue import mark_queue_task_done
    from systems.occupancy import interrupt_activity
    mark_queue_task_done(c, task_type, success=ok, task_id=(c.get("activity") or {}).get("_queue_task_id"))
    interrupt_activity(c, world, reason=why, outcome="completed" if ok else "interrupted")
    carry_on(c, world)                                    # and on to what it was for
    return False


def execute(c, world, act):
    """One step of fetching (or putting back) a thing: walk there, then take it out (or put it in). False when over."""
    returning = bool(act.get("is_return")) or act.get("type") == "return_item"
    kind = "return_item" if returning else "retrieve_item"
    point, prop = _target_point(world, act)
    if point is None:
        return _done(c, world, kind, False, "it wasn't where it should be")
    x, y = point
    if abs(c.get("x", 0) - x) + abs(c.get("y", 0) - y) > REACH:
        if c.get("is_moving"):
            return True
        if world.get("tick", 0) - act.get("phase_started_tick", 0) > FETCH_GIVE_UP_S or act.get("_route_failed"):
            return _done(c, world, kind, False, "couldn't get to it")
        from systems.navigation import plan_character_route
        c["move_target"] = {"x": x, "y": y, "target_type": "item"}
        if plan_character_route(world, c, x, y):
            from systems.movement import start_moving
            c["animation_state"] = "walk"
            start_moving(c, world)
            return True
        act["_route_failed"] = True
        return True
    from systems.containers import remove_from_container, add_to_container
    if returning:
        it = next((i for i in c.get("inventory") or [] if i.get("id") == act.get("item_id")), None)
        if it and prop is not None:
            c["inventory"].remove(it)
            it["location"] = "stored"
            it.pop("_fetched", None)
            add_to_container(prop, it)
            return _done(c, world, kind, True, f"put the {it.get('name', 'thing')} back")
        if it and act.get("spot"):
            c["inventory"].remove(it)
            it.pop("_fetched", None)
            it.update(location="placed", x=act["spot"].get("x"), y=act["spot"].get("y"), building_id=c.get("building_id"),
                      room_id=act["spot"].get("room_id"), kept_here=True)
            world.setdefault("placed_items", {})[it["id"]] = it
            try:
                from sim_loop import _mark_dirty
                _mark_dirty(world, placed_item_ids={it["id"]})
            except Exception:                             # noqa: BLE001
                pass
            return _done(c, world, kind, True, f"put the {it.get('name', 'thing')} back where it's kept")
        return _done(c, world, kind, False, "nothing to put back")
    item_id = act.get("item_id")
    # Hands first (systems/hands.py): what they hold that isn't for this goes down here; still no room -> can't.
    look = (next((i for i in prop.get("items") or [] if i.get("id") == item_id), None) if prop is not None
            else (world.get("placed_items") or {}).get(item_id))
    if look:
        from systems.hands import make_room
        for_this = (act.get("_task_params") or {}).get("for") or act.get("for")
        keep = {i.get("id") for i in c.get("inventory") or [] if (i.get("_fetched") or {}).get("for") == for_this}
        if not make_room(c, world, look, keep=keep):
            from systems.hands import tell_full
            tell_full(c, look)
            return _done(c, world, kind, False, "hands full")
    if prop is not None:
        it = next((i for i in prop.get("items") or [] if i.get("id") == item_id
                   or (not item_id and i.get("template_id") == act.get("item_type"))), None)
        if it:
            remove_from_container(prop, it["id"])
    else:
        it = (world.get("placed_items") or {}).pop(item_id, None)
        if it:
            try:
                from sim_loop import _mark_dirty
                _mark_dirty(world, placed_item_ids={item_id})
            except Exception:                             # noqa: BLE001
                pass
    if not it:
        return _done(c, world, kind, False, "it wasn't there any more")
    origin = {"container_id": prop["id"]} if prop is not None else {"x": it.get("x"), "y": it.get("y"),
                                                                      "kept_here": bool(it.get("kept_here")),
                                                                      "room_id": it.get("room_id")}
    it.pop("kept_here", None)
    for k in ("x", "y", "placed_by", "placed_at_tick", "on_prop", "left_by"):
        it.pop(k, None)
    it["location"] = "held"                               # in their hand -- drawn there (frontend held items)
    it["_fetched"] = {"for": (act.get("_task_params") or {}).get("for") or act.get("for"), "from": origin}
    from systems.personal_items import add_item
    add_item(c, it)
    try:
        from systems.item_knowledge import record_item_location
        if prop is not None:
            from systems.privacy import prop_room
            record_item_location(c, it.get("template_id"), prop["id"], prop_room(world, prop), world.get("tick", 0))
    except Exception:                                     # noqa: BLE001
        pass
    return _done(c, world, kind, True, f"got the {it.get('name', 'thing')}")


# ── afterwards ───────────────────────────────────────────────────────────────────────────────────────────────────────

def on_activity_finished(data, world, rng=random):
    """What was fetched for it: put back where it came from (the tidy), or left lying where they are."""
    c = ((world or {}).get("characters") or {}).get((data or {}).get("character_id"))
    act_type = (data or {}).get("activity_type")
    if not c or not act_type or act_type in ("retrieve_item", "return_item"):
        return
    used = [it for it in c.get("inventory") or [] if (it.get("_fetched") or {}).get("for") == act_type]
    if not used:
        return
    from systems.litter import leave_chance
    from systems.activity_queue import queue_task, process_activity_queue
    queued = False
    for it in used:
        src = (it.get("_fetched") or {}).get("from") or {}
        if any(t.get("type") == "return_item" and t.get("status") in ("pending", "active")
               and (t.get("params") or {}).get("item_id") == it["id"] for t in c.get("activity_queue") or []):
            continue                                       # putting it back already
        if (src.get("container_id") or src.get("kept_here")) and not builds(c, "leaves_out", leave_chance(c)):
            queue_task(c, "return_item", {"item_id": it["id"], "container_id": src.get("container_id"),
                                          "spot": None if src.get("container_id") else src},
                       tick=world.get("tick", 0))
            queued = True
            continue
        # left out where they are: on the table beside them, else the floor
        c["inventory"].remove(it)
        it.pop("_fetched", None)
        from systems.litter import _near_surface
        surf = _near_surface(c, world)
        it.update(location="placed", x=(surf or c).get("x", 0), y=(surf or c).get("y", 0),
                  building_id=c.get("building_id"), room_id=c.get("room_id"), left_by=c.get("id"),
                  placed_by=c.get("id"), placed_at_tick=world.get("tick", 0))
        if surf:
            it["on_prop"] = surf.get("id")
        world.setdefault("placed_items", {})[it["id"]] = it
        try:
            from sim_loop import _mark_dirty
            _mark_dirty(world, placed_item_ids={it["id"]}, char_ids={c["id"]})
        except Exception:                                 # noqa: BLE001
            pass
    if queued and not c.get("activity"):
        process_activity_queue(c, world, only=is_fetch_task)


from core import scheduler as _scheduler            # noqa: E402
_scheduler.register_recurring("item_fetch", sweep, SWEEP_S, 6)
from core.event_bus import subscribe as _subscribe   # noqa: E402
_subscribe("activity_finished", on_activity_finished)


def resolve_missing(c, world, template_ids):
    """There is one now (bought, found, the home stocked): forget "there's no toothbrush at home" and drop the want to
    buy one (live 2026-12-16: Rachel kept looking for a toothbrush in the kitchen after the home had been stocked)."""
    tids = set(template_ids or [])
    if not tids:
        return 0
    names = {_tname(world, t).lower() for t in tids} | {t.replace("_", " ") for t in tids}
    mems = c.get("memories")
    n = 0
    if isinstance(mems, list):
        keep = [m for m in mems if not ("missing_item" in (m.get("tags") or [])
                                        and any(nm in str(m.get("text") or m.get("content") or "").lower() for nm in names))]
        n = len(mems) - len(keep)
        if n:
            c["memories"] = keep
    des = c.get("persistent_desires")
    if isinstance(des, list):
        before = len(des)
        c["persistent_desires"] = [d for d in des if not (d.get("type") == "buy_item" and d.get("target") in tids)]
        n += before - len(c["persistent_desires"])
    from systems.wants import got
    return n + got(c, tids)


def resolve_all_missing(world):
    """After stocking: every member's "missing" memories about things the home now has."""
    for c in (world.get("characters") or {}).values():
        tids = set()
        for groups in NEEDS.values():
            for g in groups:
                for t in g:
                    if _on_them(c, [t]) or _find_at_home(c, world, [t])[0] is not None:
                        tids.add(t)
        resolve_missing(c, world, tids)
        _tidy_missing(c, world)


def _tidy_missing(c, world):
    """From before the shopping list: the wish to buy one goes on it, and "there's no toothbrush" is remembered once, not 127 times."""
    what_for = {g[0]: (a, g) for a, groups in NEEDS.items() for g in groups}
    keep = []
    for d in c.get("persistent_desires") or []:
        if d.get("type") == "buy_item" and d.get("target") in what_for:
            _to_list(c, world, *what_for[d["target"]])
        else:
            keep.append(d)
    if c.get("persistent_desires"):
        c["persistent_desires"] = keep
    seen, mems = set(), []
    for m in reversed(c.get("memories") or []):
        text = m.get("text") if isinstance(m, dict) and "missing_item" in (m.get("tags") or []) else None
        if text and text in seen:
            continue
        seen.add(text)
        mems.append(m)
    if len(mems) < len(c.get("memories") or []):
        c["memories"] = mems[::-1]
