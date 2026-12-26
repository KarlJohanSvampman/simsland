from systems.occupancy import occupy as _occupy  # one activity at a time (systems/occupancy.py)
# =========================================================
# ACTIVITY QUEUE
# An ordered list of tasks a character will execute in
# sequence. Tasks can declare dependencies on earlier tasks
# so the queue idles until those complete.
#
# Task schema:
#   id          — short UUID fragment
#   type        — "search_room" | "retrieve_item" | "setup_prop"
#                 "examine_prop" | "examine_item" | "hobby_session"
#                 "go_shopping" | "return_item" | "order_online"
#   params      — type-specific dict
#   depends_on  — list of task ids that must be "done"/"skipped"
#   status      — "pending" | "active" | "done" | "skipped" | "failed"
#
# Suspended sessions:
# When a more urgent activity interrupts a queued hobby, the
# remaining tasks are serialised into suspended_hobby_sessions
# and reloaded (with validation) when the character is free again.
# =========================================================

import uuid

from systems.persistent_desires import add_desire


# =========================================================
# ENSURE DEFAULTS
# =========================================================

def ensure_queue(c):
    c.setdefault("activity_queue",          [])
    c.setdefault("suspended_hobby_sessions", [])


# =========================================================
# ADD TASK
# =========================================================

def queue_task(c, task_type, params=None, depends_on=None, tick=None):
    """Append a task and return its id."""
    ensure_queue(c)
    task = {
        "id":         str(uuid.uuid4())[:8],
        "type":       task_type,
        "params":     params or {},
        "depends_on": depends_on or [],
        "status":     "pending",
    }
    if tick is not None:
        task["tick"] = tick
    c["activity_queue"].append(task)
    return task["id"]


# =========================================================
# DEPENDENCY CHECK
# =========================================================

def _deps_satisfied(task, queue):
    done_ids = {t["id"] for t in queue if t["status"] in ("done", "skipped")}
    return all(dep in done_ids for dep in task.get("depends_on", []))


# =========================================================
# PROCESS QUEUE  (call when character has no active activity)
# =========================================================

def process_activity_queue(c, world, only=None):
    """
    only: a test on a task -- just the ones it passes are started (systems/item_fetch.py carries on with its own).
    Dispatch the next ready task from the queue.
    Returns True if a task was started, False otherwise.
    When queue is empty, checks for a suspended session to resume.
    """
    ensure_queue(c)
    queue = c["activity_queue"]

    if not queue:
        _maybe_resume_suspended(c, world)
        return False

    for task in queue:
        if task["status"] != "pending" or (only and not only(task)):
            continue
        if not _deps_satisfied(task, queue):
            continue

        task["status"] = "active"
        started        = _dispatch_task(c, world, task)

        if not started:
            task["status"] = "skipped"
            continue
        act = c.get("activity")
        if task["status"] == "active" and act and act.get("type") == task["type"]:
            act["_queue_task_id"] = task["id"]           # which task this activity is: marked by it when it ends

        return True

    # All tasks terminal — clear queue
    if all(t["status"] in ("done", "skipped", "failed") for t in queue):
        c["activity_queue"] = []

    return False


# =========================================================
# MARK TASK DONE  (call from complete_activity / finish_activity)
# =========================================================

def mark_queue_task_done(c, task_type=None, success=True, task_id=None):
    """
    task_id: exactly this task (the first active one of a type may be one that was dropped long ago).
    Mark the currently-active queue task as done or failed.
    Optionally filter by task_type to avoid mis-matching.
    Returns the completed task dict or None.
    """
    ensure_queue(c)
    for task in c["activity_queue"]:
        if task["status"] == "active":
            if task_id is not None and task["id"] != task_id:
                continue
            if task_type is None or task["type"] == task_type:
                task["status"] = "done" if success else "failed"
                return task
    return None


# =========================================================
# SUSPEND QUEUE  (call when urgent interruption occurs)
# =========================================================

def suspend_activity_queue(c, world, reason="interruption"):
    """
    Serialise the remaining queue into a suspended session so the
    character can pick it up later. The active task is reset to
    pending so it restarts cleanly on resumption.

    The session stores which items were already retrieved so that
    validate_and_trim_queue can skip those steps on reload.
    """
    ensure_queue(c)
    queue = c["activity_queue"]
    if not queue:
        return

    completed  = [t for t in queue if t["status"] in ("done", "skipped")]
    remaining  = []

    for t in queue:
        if t["status"] == "active":
            # Reset interrupted task back to pending
            t_copy           = dict(t)
            t_copy["status"] = "pending"
            remaining.append(t_copy)
        elif t["status"] == "pending":
            remaining.append(dict(t))

    if not remaining:
        c["activity_queue"] = []
        return

    # Identify items successfully retrieved during completed tasks
    retrieved_items = [
        t["params"].get("item_type")
        for t in completed
        if t["type"] in ("retrieve_item", "carry_item")
        and t["params"].get("item_type")
    ]

    hobby_task = next(
        (t for t in queue if t["type"] == "hobby_session"), None
    )

    session = {
        "id":               str(uuid.uuid4())[:8],
        "hobby":            hobby_task["params"].get("hobby")    if hobby_task else None,
        "main_prop_id":     hobby_task["params"].get("target_id") if hobby_task else None,
        "remaining_queue":  remaining,
        "completed_types":  [t["type"] for t in completed],
        "retrieved_items":  retrieved_items,
        "suspended_at_tick": world.get("tick", 0),
        "reason":           reason,
        "importance":       0.6,
    }

    c["suspended_hobby_sessions"].append(session)
    c["suspended_hobby_sessions"] = c["suspended_hobby_sessions"][-5:]
    from systems.pause_log import note as _pnote
    _pnote(c, world, session["hobby"] or "a hobby session", "paused", reason)

    # Register a persistent desire so frustration builds if left too long
    if session["hobby"]:
        add_desire(
            c,
            f"resume_{session['hobby']}",
            target=session["id"],
            importance=0.6,
        )

    c["activity_queue"] = []
    c["activity"]       = None

    # The character is now free (its activity gate cleared) and has a real
    # reason to think right away — see brain/cognition_scheduler.py.
    from core.event_bus import emit
    from brain.cognition_scheduler import wake_character
    emit("activity_aborted", {"character_id": c["id"], "reason": reason})
    wake_character(c, world, "activity_aborted")


# =========================================================
# RESUME SUSPENDED SESSION
# =========================================================

def _maybe_resume_suspended(c, world):
    """
    Auto-resume the most important suspended session once importance
    crosses 0.70 (grows slowly over time so they always come back).
    """
    sessions = c.get("suspended_hobby_sessions", [])
    if not sessions:
        return

    tick = world.get("tick", 0)

    # Age up importance on all sessions
    for s in sessions:
        age   = tick - s.get("suspended_at_tick", tick)
        s["importance"] = min(0.95, s["importance"] + age * 0.000002)

    best = max(sessions, key=lambda s: s.get("importance", 0))

    if best["importance"] < 0.70:
        return

    _reload_suspended_session(c, world, best)
    c["suspended_hobby_sessions"].remove(best)
    from systems.pause_log import note as _pnote
    _pnote(c, world, best.get("hobby") or "a hobby session", "resumed", best.get("reason"))


def _reload_suspended_session(c, world, session):
    """Re-validate the remaining queue and push it back as the active queue."""
    from systems.hobby_planner import validate_and_trim_queue
    remaining = session.get("remaining_queue", [])
    if not remaining:
        return
    trimmed = validate_and_trim_queue(c, world, remaining, session)
    if trimmed:
        c["activity_queue"] = trimmed


# =========================================================
# TASK DISPATCH
# =========================================================

def _dispatch_task(c, world, task):
    """Convert a queue task into a running activity."""
    from systems.action_router import _scaffold
    from systems.props         import get_prop_by_id

    t = task["type"]
    p = task.get("params", {})

    if t == "hobby_session":
        return _dispatch_hobby(c, world, task)

    if t in ("examine_prop", "examine_item"):
        target_id = p.get("target_id") or p.get("main_prop_id")
        if not target_id:
            return False
        # Only what's in sight can be examined (not a chair in the next room, through the wall).
        from systems.action_router import _not_in_sight
        if _not_in_sight(c, world, target_id) is not None:
            return False
        c["activity"]        = _occupy(c, world, _scaffold(c, world, "examine",
                                         target_id=target_id,
                                         interaction="examine",
                                         duration=180))
        c["animation_state"] = "examine"
        c["_queue_task_id"]  = task["id"]
        return True

    if t in ("retrieve_item", "carry_item"):
        return _dispatch_retrieve(c, world, task)

    if t == "search_room":
        return _dispatch_search(c, world, task)

    if t == "setup_prop":
        target_id = p.get("target_id")
        prop      = get_prop_by_id(world, target_id)
        if prop:
            prop["state"] = "setup"
        c["activity"]       = _occupy(c, world, _scaffold(c, world, "interact",
                                         target_id=target_id,
                                         interaction="interact",
                                         duration=120))
        c["_queue_task_id"] = task["id"]
        return True

    if t == "return_item":
        return _dispatch_return(c, world, task)

    if t == "begin_activity":                               # what the fetching was for (systems/item_fetch.py)
        from systems.activities import start_activity
        c["_items_ready_for"] = p.get("activity")
        if p.get("action"):                                 # an interact (or other action) waiting on the things
            from systems.action_router import route_action
            route_action(c, world, p["action"], None, world.get("definitions") or {})
            ok = bool(c.get("activity"))
        else:
            ok = start_activity(c, world, p.get("activity"))
        c.pop("_items_ready_for", None)
        if ok:
            task["status"] = "done"
        return ok

    if t == "carry_seat":
        return _dispatch_carry_seat(c, world, task)

    if t == "use_seat":
        return _dispatch_use_seat(c, world, task)

    if t in ("go_shopping", "order_online"):
        from systems.activities import ACTIVITIES, start_activity
        act_type = "go_shopping" if t == "go_shopping" else "browse_phone"
        if act_type in ACTIVITIES:
            ok = start_activity(c, world, act_type)
        else:
            c["activity"] = _occupy(c, world, _scaffold(c, world, act_type, duration=5400))
            ok = True
        if ok:
            c["_queue_task_id"] = task["id"]
        return ok

    return False


def _dispatch_hobby(c, world, task):
    from systems.activities import ACTIVITIES, start_activity
    from systems.action_router import _scaffold

    p             = task.get("params", {})
    activity_type = p.get("activity", p.get("hobby", "paint"))
    target_id     = p.get("target_id")

    if activity_type in ACTIVITIES:
        ok = start_activity(c, world, activity_type)
    else:
        c["activity"] = _occupy(c, world, _scaffold(c, world, activity_type,
                                   target_id=target_id,
                                   duration=5400))
        ok = True

    if ok:
        c["_queue_task_id"]       = task["id"]
        c["_active_hobby_params"] = p   # stash for consume_uses on completion
    return ok


def _dispatch_retrieve(c, world, task):
    from systems.action_router import _scaffold

    p            = task.get("params", {})
    container_id = p.get("container_id")
    if not container_id and not (p.get("placed") and p.get("item_id")):
        return False

    act                = _scaffold(c, world, "retrieve_item",
                                    target_id=container_id,
                                    interaction="interact",
                                    duration=300)
    act["item_type"]   = p.get("item_type") or p.get("template_id")
    act["item_id"]     = p.get("item_id")
    act["container_id"]= container_id
    act["placed"]      = bool(p.get("placed"))
    act["for"]         = p.get("for")
    act["dest_prop_id"]= p.get("dest_prop_id")
    act["is_retrieve"] = True
    c["activity"]      = _occupy(c, world, act)
    c["_queue_task_id"]= task["id"]
    c["animation_state"] = "walk"
    return True


def _dispatch_search(c, world, task):
    from systems.action_router import _scaffold

    p         = task.get("params", {})
    act             = _scaffold(c, world, "search_room",
                                interaction="search",
                                duration=900)
    act["item_type"]      = p.get("item_type")
    act["room_id"]        = p.get("room_id")
    act["dest_prop_id"]   = p.get("dest_prop_id")
    act["search_phase"]   = "starting"
    act["containers_left"]= []
    c["activity"]         = _occupy(c, world, act)
    c["_queue_task_id"]   = task["id"]
    c["animation_state"]  = "walk"
    return True


def _dispatch_return(c, world, task):
    from systems.action_router import _scaffold

    p            = task.get("params", {})
    container_id = p.get("container_id")
    if not container_id and not p.get("spot"):
        return False

    act               = _scaffold(c, world, "return_item",
                                   target_id=container_id,
                                   interaction="interact",
                                   duration=180)
    act["item_type"]  = p.get("item_type")
    act["item_id"]    = p.get("item_id")
    act["container_id"] = container_id
    act["spot"]       = p.get("spot")
    act["is_return"]  = True
    c["activity"]     = _occupy(c, world, act)
    c["_queue_task_id"]= task["id"]
    return True


def _dispatch_carry_seat(c, world, task):
    """
    Carry a seat prop to a position in front of the target prop.
    Reuses the existing carry activity phases (walking → picking_up →
    delivering → put_down).
    """
    from systems.action_router import _scaffold
    from systems.props         import get_prop_by_id

    p            = task.get("params", {})
    seat_prop_id = p.get("seat_prop_id")
    if not seat_prop_id:
        return False

    seat_prop = get_prop_by_id(world, seat_prop_id)
    if not seat_prop:
        return False

    act                  = _scaffold(c, world, "carry",
                                     target_id=seat_prop_id,
                                     interaction="carry",
                                     duration=0)
    act["phase"]         = "walking"
    act["destination"]   = {
        "x":             p.get("dest_x", seat_prop["x"]),
        "y":             p.get("dest_y", seat_prop["y"]),
        "target_prop_id": p.get("target_prop_id"),   # so put_down can orient the chair
    }
    act["phase_started_tick"] = world.get("tick", 0)
    act["is_seat_carry"] = True   # flag so put_down knows to leave it oriented toward target

    # Route character to the seat's current position
    c["move_target"]     = {"x": seat_prop["x"], "y": seat_prop["y"],
                             "target_id": seat_prop_id, "target_type": "prop"}
    from systems.movement import start_moving
    start_moving(c, world)
    c["activity"]        = _occupy(c, world, act)
    c["animation_state"] = "walk"
    c["_queue_task_id"]  = task["id"]
    return True


def _dispatch_use_seat(c, world, task):
    """
    Walk the character to the seat prop and sit down, setting
    seat_prop_id on the character so the frontend anchors them
    to the seat instead of the activity target.
    """
    from systems.action_router import _scaffold
    from systems.props         import get_prop_by_id
    from systems.occupancy     import find_free_anchor, reserve_anchor

    p            = task.get("params", {})
    seat_prop_id = p.get("seat_prop_id")
    if not seat_prop_id:
        return False

    seat_prop = get_prop_by_id(world, seat_prop_id)
    if not seat_prop:
        return False

    # Find and reserve the sit anchor on the chair
    anchor = find_free_anchor(seat_prop, "sit")
    if anchor:
        reserve_anchor(c, seat_prop, anchor)

    act                    = _scaffold(c, world, "use_seat",
                                       target_id=seat_prop_id,
                                       interaction="sit",
                                       duration=0)
    act["phase"]           = "walking"
    act["seat_prop_id"]    = seat_prop_id
    act["view_target_id"]  = p.get("target_prop_id")  # prop the character should face while seated
    act["phase_started_tick"] = world.get("tick", 0)

    c["move_target"]       = {"x": seat_prop["x"], "y": seat_prop["y"],
                               "target_id": seat_prop_id, "target_type": "prop"}
    from systems.movement import start_moving
    start_moving(c, world)
    c["activity"]          = _occupy(c, world, act)
    c["animation_state"]   = "walk"
    c["_queue_task_id"]    = task["id"]
    return True
