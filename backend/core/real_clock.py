"""
core/real_clock.py -- at 1x the simulation's clock is the real one, also after the laptop slept or a stretch of slow ticks.

It used to be set right only on the first tick after a start (main.py), and stayed behind from then on (live 2026-12-31: half an hour by the
evening). Now it catches up by itself: a little per tick, so no time of day is skipped; more than an hour behind is a jump, like after a
restart. Ahead, it runs at half speed until it is right: it never steps back, since everyone's next thought is scheduled on it.
"""

import time

CATCH_UP = 10           # seconds the clock may gain per tick while it is behind
BEHIND = 5              # it is behind when it is this many seconds after real time
JUMP = 3600
SLOW = 0.5


def keep_up(world):
    """Every tick. True when the clock jumped (main.py then wakes those who shouldn't be asleep at the new time)."""
    from systems.directors_cut import is_stopped
    if max(1, min(50, world.get("time_scale", 1))) != 1 or "sim_time" not in world or is_stopped(world):
        return False
    behind = time.time() + float(world.get("clock_offset_s") or 0.0) - world["sim_time"]
    if behind > JUMP:
        world["sim_time"] += behind
        return True
    if behind > BEHIND:
        world["sim_time"] += min(CATCH_UP, behind - 1)
    elif -JUMP < behind < -BEHIND:             # further ahead (the sim ran fast for a while): left alone until a restart
        world["sim_time"] -= SLOW               # the tick adds its second: half a second forward
    return False
