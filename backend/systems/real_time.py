"""
systems/real_time.py -- the game runs in real time, a second for a second (the user, 2026-12-28: "this is supposed to run realtime at
speed x1 ... so I dont want so short durations on anything").

Until then a number of things still took a tick for a minute or an hour: share prices moved every 20 seconds, a year of work
experience was two and a half hours, crises lasted three minutes. What each now takes is where it is done (core/flow.py for how often);
here, once for each world, what running too fast has left behind is put right.

    date_at(world, tick)     "Monday 28 December at 14:30", for whatever is told to the AI
"""

from core.event_bus import subscribe

VERSION = 1


def date_at(world, tick):
    from datetime import datetime, timedelta
    c = world.get("calendar") or {}
    try:
        now = datetime(c["year"], c["month"], c["day"], c.get("hour", 0), c.get("minute", 0))
        d = now + timedelta(seconds=float(tick) - world.get("tick", 0))
    except (KeyError, TypeError, ValueError, OverflowError):
        return "some time soon"
    return f"{d:%A} {d.day} {d:%B} at {d:%H:%M}"


def repair(world, entry=None):
    if world.get("_real_time_v") == VERSION:
        return
    world["_real_time_v"] = VERSION
    for step in (_careers, _job_market, _opinions, _shares, _crises, _tax_year):
        try:
            step(world)
        except Exception as exc:                          # noqa: BLE001
            print(f"[real_time] {step.__name__}: {exc!r}")
    print("[real_time] put right what ran too fast before")


def _careers(world):
    """Years of experience were 8,760 ticks each."""
    for c in (world.get("characters") or {}).values():
        if c.get("industry_experience"):
            c["industry_experience"] = {k: int(v * 3600) for k, v in c["industry_experience"].items()}
        if (c.get("current_job_start_tick") or 0) < 0:    # before the game began: made with the character
            c["current_job_start_tick"] *= 3600
        for h in c.get("work_history") or []:
            for k in ("start_tick", "end_tick"):
                if (h.get(k) or 0) < 0:
                    h[k] *= 3600


def _job_market(world):
    """Everybody had left every company by now: staff and ads as in a new world."""
    from systems.jobs import generate_job_listings
    if world.get("company_slots"):
        world["job_listings"] = []
        generate_job_listings(world)


def _opinions(world):
    """Drifted all the way to one end within hours: back to a clear opinion."""
    for c in (world.get("characters") or {}).values():
        for h in (c.get("opinions") or {}).values():
            last = h[-1] if isinstance(h, list) and h else None
            if isinstance(last, dict) and abs(last.get("stance") or 0) > 0.9:
                last["stance"] = 0.5 if last["stance"] > 0 else -0.5


def _shares(world):
    """A day's ups and downs every few minutes: those that ended up far from what the company is worth go back."""
    for s in (world.get("stocks") or {}).values():
        base = s.get("base_price") or 0
        if base and not 0.6 < (s.get("price") or 0) / base < 1.6:
            s["price"] = s["open_price"] = base
            s["change_pct"], s["history"] = 0.0, []


def _crises(world):
    world["active_crises"] = []


def _tax_year(world):
    """Due on a day of its own now (15 April): this year's isn't missed because the date moved."""
    for c in (world.get("characters") or {}).values():
        nd = (c.get("expectations") or {}).get("file_taxes")
        if nd:
            nd.update(current_period_key=None, satisfied_this_period=False, status="pending")


def _on_loaded(data, world):
    repair(world)


subscribe("world.loaded", _on_loaded)
