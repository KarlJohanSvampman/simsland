"""
systems/making_room.py -- when it is time for something planned: what they are doing gives way, or it waits.

The user (2026-12-28): "make sure other activities still run in the meantime, and have them abort less important stuff to resume
later".

    can_leave(c, world)     not asleep, working, washing, eating, on the toilet or talking: then the plan waits a little
    remember(c, world)      what they are dropping (systems/offgrid.py::send_offgrid), with the time that was left of it
    a timer                 looks every few minutes; once they are back and have nothing to do, they pick it up again
"""

from core import scheduler
from core.clock import HOUR, MINUTE

OWNER = "resume"
LOOK_S, WITHIN_S, LEAST_S = 5 * MINUTE, 5 * HOUR, 3 * MINUTE
MORE_IMPORTANT = {"sleep", "nap", "take_nap", "go_to_sleep", "work", "work_shift", "work_from_home", "work_video_call", "work_phone_call",
                  "use_toilet", "use_toilet_bowels", "take_shower", "take_bath", "wash_up", "eat_meal", "eat_breakfast", "family_dinner",
                  "cook_recipe", "do_homework", "study", "comfort_someone", "vomit", "phone_call", "socialize", "fight", "be_intimate"}
CAN_RESUME = {"do_hobby", "read_book", "watch_tv", "watch_movie", "play_computer_game", "play_video_game", "clean_house", "clean_floors",
              "dust_and_wipe", "wash_dishes", "do_laundry", "water_plants", "weed_plants", "harvest_plants", "paint", "write", "journal",
              "make_drawing", "practice_skill", "pay_bills", "fill_form", "sort_mail", "respond_to_mail", "look_for_job", "study",
              "do_homework", "redecorate_room", "listen_to_music", "exercise", "sit_and_relax", "meditate"}


def can_leave(c, world):
    from systems.meters import talking
    act = c.get("activity") or {}
    return act.get("type") not in MORE_IMPORTANT and not talking(c, world) and not c.get("off_grid") and not c.get("travel_state")


def remember(c, world):
    act, now = c.get("activity") or {}, world.get("tick", 0)
    t = act.get("type")
    if t not in CAN_RESUME:
        return
    began = act.get("phase_started_tick")
    done = now - began if act.get("phase") == "using" and began is not None else 0
    left = int((act.get("duration") or 0) - done)
    if left < LEAST_S:
        return
    c["_to_resume"] = {"type": t, "left": left, "tick": now, "label": act.get("label"), "hobby": act.get("hobby")}
    scheduler.schedule_in(world, f"{OWNER}:{c['id']}", "look", LOOK_S)


def _look(world, entry):
    c = (world.get("characters") or {}).get(entry["owner"].split(":", 1)[1])
    r = (c or {}).get("_to_resume")
    if not r or c.get("alive") is False:
        return
    if world.get("tick", 0) - r["tick"] > WITHIN_S:
        c.pop("_to_resume", None)
        return
    from systems.hobby_time import _free
    if not _free(c, world):
        scheduler.schedule_in(world, entry["owner"], "look", LOOK_S)
        return
    c.pop("_to_resume", None)
    from systems.activities import start_activity
    was, c["activity"] = c.get("activity"), None
    if start_activity(c, world, r["type"]) and (c.get("activity") or {}).get("type") == r["type"]:
        c["activity"].update({k: v for k, v in (("duration", r["left"]), ("label", r["label"]), ("hobby", r["hobby"])) if v})
    else:
        c["activity"] = c.get("activity") or was


scheduler.register(OWNER, _look)
