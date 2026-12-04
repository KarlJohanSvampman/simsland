"""
systems/traces.py -- what using a thing leaves behind on it, for whoever looks at it closely later.

Every dispatched action (systems/action_router.py::route_action) that uses a device or a prop leaves a trace on it:
who, what they did, with whom, and when -- the phone in their pocket for phone actions, the computer they're at for
computer actions, the prop itself for an interaction. examine (action_router.py::_route_examine) reads them back:
someone looking closely at Rachel's phone or the family laptop can see who used it last and what for, and anything
learned that way about another person is thought over (systems/learned_about.py).
"""

TRACES_KEPT = 3
COMPUTER_WORDS = ("computer", "laptop", "pc", "desktop")
NEAR_TILES = 3
QUIET = {"examine", "inspect", "focus", "look_around", "move", "jog_to", "sneak_to", "speak", "socialize", "wait",
         "idle", "list_available_actions", "describe", "recall", "think"}


def _is_computer(p):
    t = str(p.get("template") or p.get("object_type") or p.get("name") or "").lower()
    return any(w in t for w in COMPUTER_WORDS)


def _computer_near(c, world, target_id=None):
    from systems.props import get_prop_by_id
    p = get_prop_by_id(world, target_id) if target_id else None
    if p and _is_computer(p):
        return p
    for item in (world.get("placed_items") or {}).values():
        if _is_computer(item) and _close(c, item):
            return item
    for p in world.get("props") or []:
        if _is_computer(p) and p.get("building_id") == c.get("building_id") and _close(c, p):
            return p
    return None


def _close(c, thing):
    if thing.get("x") is None or c.get("x") is None:
        return False
    return abs(thing["x"] - c["x"]) + abs(thing["y"] - c["y"]) <= NEAR_TILES


def device_for(c, world, action):
    """The thing this action is done on/with, or None."""
    from systems.action_registry import ACTION_SPECS
    t = action.get("type") or ""
    if t in QUIET:
        return None
    group = (ACTION_SPECS.get(t) or {}).get("group")
    target = action.get("target_id") or action.get("target")
    if group == "phone":
        from systems.personal_items import get_phone
        return get_phone(c)
    if group == "computer":
        return _computer_near(c, world, target)
    if t == "interact" and target:
        from systems.props import get_prop_by_id
        return get_prop_by_id(world, target)
    return None


def leave_trace(c, world, action):
    try:
        thing = device_for(c, world, action)
    except Exception:
        return None
    if not thing:
        return None
    target = action.get("target_id") or action.get("target")
    person = target if target in (world.get("characters") or {}) else None
    detail = action.get("message") or action.get("detail") or action.get("reason") or action.get("interaction")
    trace = {"by": c.get("id"), "action": action.get("type"), "with": person,
             "detail": str(detail)[:140] if detail else None, "tick": world.get("tick", 0)}
    log = thing.setdefault("traces", [])
    log.append(trace)
    del log[:-TRACES_KEPT]
    return trace


def _ago(world, tick):
    s = max(0, world.get("tick", 0) - (tick or 0))
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{s // 60} minutes ago"
    if s < 86400:
        return f"{s // 3600} hours ago"
    return f"{s // 86400} days ago"


def describe_trace(world, trace, thing_name, viewer_id=None):
    """'Rachel used it 20 minutes ago -- texted Pamela: "..."' (in words), or None."""
    chars = world.get("characters") or {}
    who = chars.get(trace.get("by")) or {}
    if not who:
        return None
    by = "You" if trace.get("by") == viewer_id else who.get("name", "someone")
    what = str(trace.get("action") or "used it").replace("_", " ")
    for pre in ("phone ", "computer "):
        if what.startswith(pre):
            what = what[len(pre):]
    other = (chars.get(trace.get("with")) or {}).get("name")
    line = f"{by} last used the {thing_name} {_ago(world, trace.get('tick'))} -- {what}"
    if other:
        line += f" with {other}" if trace.get("action") not in ("phone_send_text", "computer_send_email") else f" to {other}"
    if trace.get("detail") and trace.get("detail") != trace.get("action"):
        line += f': "{trace["detail"]}"'
    return line
