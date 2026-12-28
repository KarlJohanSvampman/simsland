"""
systems/hobby_time.py -- hobbies are how the weekly needs (systems/lt_needs.py) are met first.

The user (2026-12-27): a hobby and a need "should share a category": painting falls under creativity, so it's the
preferred activity to settle that need -- not always, but "more than 50%". Until now hobbies gave conversation topics,
things in common and club memberships, nobody ever sat down to one, and nothing they did counted for a need: live, all
nine had their creative need at 0.93 or more.

  needs_of(hobby)   which needs it meets: by its category (hobby_templates), or OVERRIDE; the main one first.
  choose(...)       when a need has become a wish: with PREFER (for "creative" it follows their inspiration, 0.55-0.85;
                    systems/inspiration.py) it's one of their hobbies for the next CHOICE_S, and the wish says which.
                    Otherwise they find a way themselves, as before.
  sweep(...)        once a minute: someone with nothing on, whose wish is for a hobby, goes and does it.
                      at home     the "do_hobby" activity (SESSION_MIN minutes), if the home has the prop it needs. The
                                  small things (a camera, yarn) are taken to be theirs.
                      out         a "leisure" trip, for those of TRIP_AGE and up; at most one a day.
                    Ones that take a team (more than two) are for their club: systems/leisure.py.
  done              counts for its needs. So do club sessions (CLUB_NEEDS) and a trip to the gym.

A hobby the director excluded as a way of meeting the need (systems/need_ways.py: "hobby:<id>") isn't chosen for it and
doesn't count for it.
"""

import random

from core import scheduler as _scheduler
from core.event_bus import subscribe
from systems.build_up import builds, taste

OWNER = "hobby_time"
SWEEP_S = 60
PREFER = 0.65
CHOICE_S = 6 * 3600
SESSION_MIN = (40, 90)
TRIP_MIN = (90, 180)
TRIP_AGE = 16
TRIP_EVERY_S = 20 * 3600
HOME_HOURS = (8, 22)
TRIP_HOURS = (9, 19)
TIRED = 75

CATEGORY_NEEDS = {
    "art": ("creative",), "music": ("creative",), "performing_arts": ("creative",), "film_media": ("creative",),
    "literary": ("creative",), "culinary": ("creative",), "sports": ("exercise",), "exercise": ("exercise",),
    "nature": ("nature",), "history": ("learning",), "games": ("play",), "gambling": ("play",), "collections": ("play",),
}
OVERRIDE = {
    "art_museums": ("creative", "learning"), "music_festivals": ("creative", "adventure"), "singing_karaoke": ("creative", "play"),
    "movies": ("play",), "reading": ("learning",), "book_club": ("learning", "socialize"), "books": ("learning",),
    "hiking": ("nature", "exercise"), "camping": ("nature", "adventure"), "gardening": ("nature", "creative"),
    "wildlife_photography": ("nature", "creative"), "astronomy": ("nature", "learning"),
    "mountain_climbing": ("adventure", "nature", "exercise"), "snowboarding": ("exercise", "adventure"),
    "surfing": ("exercise", "adventure"), "horseback_riding": ("exercise", "nature"), "yoga": ("exercise", "spirituality"),
    "dance_fitness": ("exercise", "creative"), "historical_writing": ("learning", "creative"),
    "historical_reenactment": ("learning", "play"), "archaeology": ("learning", "adventure"),
    "model_trains": ("creative", "play"), "shooting_sports": ("play",),
    "football_supporter": ("play",), "basketball_supporter": ("play",), "hockey_supporter": ("play",), "soccer_supporter": ("play",),
}
ADULT_HOBBIES = {"hunting", "shooting_sports"}            # and everything in the "gambling" category
CLUB_NEEDS = {"music": "creative", "performing_arts": "creative", "sport": "exercise", "learning": "learning", "games": "play"}


def _hobbies(world):
    return (world.get("definitions") or {}).get("hobby_templates") or {}


def _ids(c):
    return [h.get("id") if isinstance(h, dict) else h for h in c.get("hobbies") or []]


def _fits_age(c, hid, h):
    return (c.get("age") or 0) >= 18 or not (hid in ADULT_HOBBIES or h.get("category") == "gambling")


def name_of(world, hid):
    return str((_hobbies(world).get(hid) or {}).get("name") or str(hid).replace("_", " ")).lower()


def needs_of(world, hid):
    return OVERRIDE.get(hid) or CATEGORY_NEEDS.get((_hobbies(world).get(hid) or {}).get("category")) or ()


def hobbies_for(c, world, need):
    """Their hobbies that meet this need."""
    hs = _hobbies(world)
    return [h for h in _ids(c) if h in hs and need in needs_of(world, h) and _fits_age(c, h, hs[h])]


def _home_has(c, world, tags):
    if not tags:
        return True
    for p in world.get("props") or []:
        if p.get("building_id") != c.get("building_id"):
            continue
        have = {p.get("template"), p.get("type"), *(p.get("tags") or [])}
        if have & set(tags):
            return True
    return False


def where(c, world, hid):
    """"home", "out", or None when it can't be done on their own accord."""
    h = _hobbies(world).get(hid) or {}
    if h.get("off_grid"):
        return "out" if (h.get("min_participants") or 1) <= 2 and (c.get("age") or 0) >= TRIP_AGE else None
    if not _home_has(c, world, h.get("required_props")):
        return None
    return "home"


def _enough_people(c, world, hid):
    n = (_hobbies(world).get(hid) or {}).get("min_participants") or 1
    if n <= 1:
        return True
    around = [o for o in (world.get("characters") or {}).values() if o is not c and o.get("alive", True) and not o.get("off_grid")
              and o.get("building_id") == c.get("building_id") and (o.get("activity") or {}).get("type") != "sleep"]
    return len(around) >= n - 1


def chance(c, need):
    if need != "creative":
        return PREFER
    from systems.inspiration import level
    return 0.55 + 0.30 * level(c) / 100


def choose(c, world, need, rng=random):
    """The hobby this wish is for, or None. Decided once per CHOICE_S."""
    from systems.need_ways import is_out
    tick = world.get("tick", 0)
    picks = c.setdefault("_hobby_choice", {})
    was = picks.get(need)
    can = [h for h in hobbies_for(c, world, need) if where(c, world, h) and not is_out(c, world, need, f"hobby:{h}")]
    if was and 0 <= tick - was["tick"] < CHOICE_S and (was["hobby"] is None or was["hobby"] in can):
        return was["hobby"]
    if not can:
        picks.pop(need, None)
        return None
    main = [h for h in can if needs_of(world, h)[0] == need] or can
    last = c.setdefault("_hobby_last", {})
    hid = min(main, key=lambda h: (last.get(h, -1), h != taste(c, need, main))) if builds(c, f"hobby:{need}", chance(c, need)) else None    # the one longest ago
    if hid:
        last[hid] = tick
    picks[need] = {"tick": tick, "hobby": hid}
    return hid


def say(c, world, need):
    """What the wish adds: " Painting would do it."."""
    hid = ((c.get("_hobby_choice") or {}).get(need) or {}).get("hobby")
    return f" You feel like {name_of(world, hid)}, your hobby." if hid else ""


# ── doing it ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _killing_time(act):
    """Nothing to do, or only passing the time (not waiting for something)."""
    return not act or bool(act.get("filler")) or (act.get("type") == "wait" and not (act.get("state") or {}).get("waiting_for"))


def _free(c, world):
    if c.get("alive") is False or c.get("is_workplace_npc") or c.get("off_grid") or c.get("travel_state") or not _killing_time(c.get("activity")) \
            or c.get("is_moving") or c.get("in_vehicle") or not c.get("building_id"):
        return False
    if (c.get("legal") or {}).get("status") == "jailed" or (c.get("body") or {}).get("fatigue", 0) >= TIRED:
        return False
    if any(i.get("category") == "survival" and (i.get("priority") or 0) >= 65 for i in c.get("active_intentions") or []):
        return False                                      # hungry, bursting, exhausted: that first
    from systems.bedtime import wants_bed
    from systems.idle_filler import _talking
    from systems.offgrid import _work_block_active_or_imminent, school_run_pending
    return not (_talking(c, world) or wants_bed(c, world) or _work_block_active_or_imminent(c, world) or school_run_pending(c, world))


def _hour_ok(world, hours):
    h = (world.get("calendar") or {}).get("hour")
    return h is None or hours[0] <= h < hours[1]


def start(c, world, hid, rng=random):
    """Go and do it. True when they have."""
    place = where(c, world, hid)
    if place == "home":
        from systems.privacy import at_home
        if not (_hour_ok(world, HOME_HOURS) and at_home(world, c) and _enough_people(c, world, hid)):
            return False
        from systems.activities import start_activity
        was, c["activity"] = c.get("activity"), None
        if not start_activity(c, world, "do_hobby") or (c.get("activity") or {}).get("type") != "do_hobby":
            c["activity"] = c.get("activity") or was
            return False
        c["activity"].update(hobby=hid, label=name_of(world, hid), duration=rng.randint(*SESSION_MIN) * 60)
        return True
    if place == "out":
        tick, last = world.get("tick", 0), c.get("_hobby_trip_tick")
        if not _hour_ok(world, TRIP_HOURS) or (last is not None and tick - last < TRIP_EVERY_S):
            return False
        from systems.offgrid import send_offgrid
        if not send_offgrid(c, world, "leisure", rng.randint(*TRIP_MIN)):
            return False
        c["_hobby_trip_tick"] = tick
        c["_hobby_trip"] = {"hobby": hid, "needs": list(needs_of(world, hid))}
        return True
    return False


def sweep(world, entry=None):
    from systems.lt_needs import _LT_NEED_INTENTION_CONFIG as WISH
    for c in list((world.get("characters") or {}).values()):
        picks = c.get("_hobby_choice")
        if not picks or not c.get("hobbies"):
            continue
        try:
            if not _free(c, world):
                continue
            wants = {i.get("type"): i.get("priority") or 0 for i in c.get("active_intentions") or []}
            due = sorted(((wants[WISH[n]["type"]], n, p["hobby"]) for n, p in picks.items()
                          if p.get("hobby") and n in WISH and WISH[n]["type"] in wants), key=lambda x: -x[0])
            for _, need, hid in due:
                if choose(c, world, need) == hid and start(c, world, hid):
                    break
        except Exception as exc:                          # noqa: BLE001
            print(f"[hobby_time] {c.get('id')}: {exc!r}")


def finished(c, world, hid, how):
    """It counts for each of its needs, and they remember it."""
    from systems.lt_needs import satisfy_lt_need
    from systems.need_ways import is_out
    for n in needs_of(world, hid):
        if n == "exercise":
            satisfy_lt_need(c, n, world, hobby_id=hid, via=f"hobby:{hid}")
        elif not is_out(c, world, n, f"hobby:{hid}"):
            satisfy_lt_need(c, n, world)
    for n in needs_of(world, hid):
        (c.get("_hobby_choice") or {}).pop(n, None)
    from systems.meters import did
    did(c, world, "do_hobby", name_of(world, hid), hobby=hid)
    from brain.memory import store_memory
    store_memory(c, f"Spent some time on my hobby, {name_of(world, hid)}{how}.", importance=0.4, tags=["hobby", hid],
                 tick=world.get("tick", 0), source="internal")


def activity_done(c, world, act):
    """systems/lt_needs.py::satisfy_from_activity: a session at home is over."""
    if act.get("hobby"):
        finished(c, world, act["hobby"], "")


def on_returned(data, world):
    c = (world.get("characters") or {}).get(data.get("character_id"))
    if not c:
        return
    trip, reason = c.pop("_hobby_trip", None), str(data.get("reason") or "")
    from systems.lt_needs import satisfy_lt_need
    if reason == "leisure" and trip:
        finished(c, world, trip["hobby"], " -- got out of the house for it")
    elif reason == "gym":
        satisfy_lt_need(c, "exercise", world, hobby_id="weightlifting", via="gym")
    elif reason.startswith("leisure:"):
        from systems.offgrid_roster import entry
        need = CLUB_NEEDS.get((entry(reason) or {}).get("category"))
        if need:
            satisfy_lt_need(c, need, world)


subscribe("character.returned", on_returned)
_scheduler.register_recurring(OWNER, sweep, SWEEP_S, 25)
