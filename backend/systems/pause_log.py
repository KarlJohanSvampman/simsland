"""
systems/pause_log.py -- what was paused and picked up again: c["pause_log"].

The user, 2026-12-15: "Review how paused/resumed activities work and start logging that when it happens, and see if it
happens at all." Three ways something is paused and taken up again:
  a plan's step       brain/actionplans/runner.py -- interrupted (the toilet in the middle of cooking): paused, and the
                      step is started again once they're free; dropped if it's been too long
  a hobby session     systems/activity_queue.py -- a multi-step hobby put aside and reloaded later
  sleep               brain/agent_loop.py / systems/activities.py -- up for the toilet, back to bed after
Each is written here: {"tick", "what", "event": paused|resumed|dropped, "why"}, newest last, and to the debug log.
"""

KEPT = 40


def note(c, world, what, event, why=None):
    if not c:
        return
    e = {"tick": world.get("tick", 0), "what": str(what or "something"), "event": event}
    if why:
        e["why"] = str(why)[:120]
    log = c.setdefault("pause_log", [])
    log.append(e)
    del log[:-KEPT]
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "pause", f"{event}: {e['what']}" + (f" ({e['why']})" if why else ""))
    except Exception:                                     # noqa: BLE001
        pass
