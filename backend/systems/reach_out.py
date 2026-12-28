"""
systems/reach_out.py -- wanting to talk to someone who isn't here: call or text them.

The user, 2026-12-15: "still not a single character with anything in comms under messages and calls". Live: in 420
recent decisions the model chose a phone action once (a text with no words, so nothing was sent). Rachel's "call_person
-> Pamela" intention sat "waiting around" for hours: no ActionPlan carries out a call, and the prompt's far-intention
hint (systems/conversation_acts.py::_far_lines) wasn't enough for the model to pick one.

So, like idle pass-time (systems/idle_filler.py), this is done by the sim itself: every few minutes, someone who
  - is free (no activity, or only killing time), awake, not already talking,
  - has a usable phone (or one lying at home they can go and get -- action_router._require_phone),
  - and wants to talk to someone NOT where they are (another building, out, away): a call_person / check_in_on / ...
    intention, or a strong conversation intention (c["social_intentions"], strength >= STRONG),
gets in touch: a CALL normally; a TEXT when the other one is at work or school, asleep, or it's late (or by chance,
~40%). The talk itself is the scripted call/text (systems/talk_scripts.py::initiate): it may not be picked up (a missed
call), or be declined. Both show in the inspector's Comms tab.

At most one reach-out an hour each, and not the same person again within PAIR_COOLDOWN_S.
"""

import random

from core import scheduler as _scheduler
from systems.build_up import builds

OWNER = "reach_out"
SWEEP_S = 5 * 60
CHANCE = 0.35                     # per sweep, once someone has a reason -- they don't ring the minute they think of it
STRONG = 0.6                      # a conversation intention this strong is worth a call
TEXT_SHARE = 0.4                  # otherwise a text this often
SELF_COOLDOWN_S = 3600
PAIR_COOLDOWN_S = 6 * 3600
QUIET_FROM, QUIET_TO = 22, 7      # late: text, not call; very strong (>= URGENT) still calls
URGENT = 0.85

# active_intentions that are about reaching a person
REACH_INTENTIONS = {"call_person", "check_in_on", "invite_out_concerned", "apologize_to", "invite_over", "make_plans_with",
                    "reconnect_with", "ask_for_help", "share_news"}
FREE_ACTIVITIES = {"wait", "idle", "watch_tv", "watch_movie", "browse_phone", "phone_check", "computer_social_media", "computer_news",
                   "computer_videos", "sit", "lean_against_wall"}


def _hour(world):
    from core.clock import seconds_into_day
    return seconds_into_day(world) // 3600


def _asleep(c):
    a = c.get("activity") or {}
    return a.get("type") in ("sleep", "nap") or c.get("posture") == "sleeping"


def _free(c):
    if c.get("off_grid") or c.get("alive") is False or _asleep(c):
        return False
    if c.get("current_speech") and c["current_speech"].get("conversation_id"):
        return False
    a = c.get("activity")
    return not a or a.get("filler") or a.get("type") in FREE_ACTIVITIES


def apart(c, o):
    """Not somewhere they could just go over and talk."""
    if o.get("off_grid") or c.get("off_grid"):
        return True
    cb, ob = c.get("building_id"), o.get("building_id")
    if cb or ob:
        return cb != ob
    return abs((c.get("x") or 0) - (o.get("x") or 0)) + abs((c.get("y") or 0) - (o.get("y") or 0)) > 30


def reasons(c, world):
    """[(target_id, strength, why, intention_or_None)], strongest first: people they want to talk to."""
    out = {}
    for i in c.get("active_intentions") or []:
        t = i.get("target_id")
        if t and i.get("type") in REACH_INTENTIONS:
            s = min(1.0, 0.5 + float(i.get("priority") or 40) / 200)
            if s > out.get(t, (0,))[0]:
                out[t] = (s, i.get("reason") or str(i["type"]).replace("_", " "), i)
    for si in c.get("social_intentions") or []:
        t, s = si.get("target_id"), float(si.get("strength") or 0)
        if t and s >= STRONG and s > out.get(t, (0,))[0]:
            out[t] = (s, si.get("reason") or str(si.get("intention", "")).replace("_", " "), None)
    return sorted(((t, *v) for t, v in out.items()), key=lambda r: -r[1])


def medium_for(c, o, world, strength, rng=random):
    if (o.get("off_grid") and o.get("off_grid_reason") in ("work", "school")) or _asleep(o):
        return "text"
    h = _hour(world)
    if (h >= QUIET_FROM or h < QUIET_TO) and strength < URGENT:
        return "text"
    return "text" if builds(c, "texts", TEXT_SHARE) else "call"


def reach_out(c, o, world, medium, why=""):
    """Start the call / text (systems/talk_scripts.py). Returns True when it went out (picked up or not)."""
    from systems import action_router as R
    from systems import talk_scripts as T
    if not T.enabled(world) or T.active_between(world, c["id"], o["id"]) or T.active_for(world, c["id"]):
        return False
    phone = R._require_phone(c, world)
    if not phone:
        return False
    from systems.phone_numbers import knows
    if not knows(c, o["id"], world):                      # no number for them: they'd have to go over, or ask for it
        return False
    if c.get("activity"):
        from systems.occupancy import interrupt_activity
        interrupt_activity(c, world, reason=f"to {'call' if medium == 'call' else 'text'} {o.get('name', 'someone')}")
    phone["location"] = "held"
    if medium == "call":
        R._route_phone_call(c, world, {"type": "phone_call", "target": o["id"]})   # scripted: initiate() inside
    else:
        T.initiate(world, c, o, "text")
        c["activity"] = R._occupy(c, world, R._scaffold(c, world, "phone_send_text", interaction="phone_send_text"))
        R._set_phone_animation(c, "phone_send_text")
    log = c.setdefault("_reached_out", {})
    log[o["id"]] = log["_last"] = world.get("tick", 0)
    try:
        from brain.memory import store_memory
        store_memory(c, f"I {'called' if medium == 'call' else 'texted'} {o.get('name', 'them')}"
                        + (f" -- {why}" if why else "") + ".", importance=0.25, tags=["phone", medium],
                     tick=world.get("tick", 0), source="internal", people=[o["id"]])
    except Exception:                                    # noqa: BLE001
        pass
    return True


def maybe_reach_out(c, world, rng=random):
    if c.get("is_workplace_npc") or c.get("is_service_worker") or not _free(c):
        return None
    tick = world.get("tick", 0)
    log = c.get("_reached_out") or {}
    if tick - log.get("_last", -10 ** 9) < SELF_COOLDOWN_S:
        return None
    chars = world.get("characters") or {}
    for tid, strength, why, intention in reasons(c, world):
        o = chars.get(tid)
        if not o or o is c or o.get("alive") is False:
            continue
        from systems.house_search import should_search, start as _search
        if should_search(c, world, tid):                  # last seen here at home: look round the house first
            if builds(c, f"reaches:{tid}", CHANCE) and _search(c, world, tid, why):
                return (tid, "search")
            return None
        if not apart(c, o):
            continue
        if tick - log.get(tid, -10 ** 9) < PAIR_COOLDOWN_S:
            continue
        if not builds(c, f"reaches:{tid}", CHANCE * (0.6 + 0.8 * float(strength or 0))):
            return None
        medium = medium_for(c, o, world, strength, rng)
        if not reach_out(c, o, world, medium, why):
            return None
        if intention is not None and intention.get("type") == "call_person":
            try:
                c["active_intentions"].remove(intention)
                from brain.intention_history import mark
                mark(c, world, "call_person", "done", f"{medium}ed {o.get('name', '')}")
            except Exception:                            # noqa: BLE001
                pass
        return (tid, medium)
    return None


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        try:
            maybe_reach_out(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[reach_out] {c.get('id')}: {exc!r}")


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, 17)
