"""
systems/pestering.py -- being pestered: the same person at you again and again, and it boils over fast.

The user, 2026-12-15: "Make frustrations escalate quicker with high risk of lashing out against the instigator, in case
of anyone causing looping behaviour to be a source of frustration that escalate quickly and lead to violence against
objects and raising voice or threatening and insults."

Live that night: two people calling for each other for ages, a boy waking the family one after another, the same
question asked over and over -- and nobody minded.

  note(world, by, to, kind)   one more go at `to` by `by`: a conversation started at them (talk_scripts.initiate), a
                              wake-up (action_router._speak_to_sleeper), their name called (house_search._yell), a
                              knock while they're in the bathroom (privacy.answer_knock), a call or a text
                              (reach_out.reach_out). to["_pestered"][by] = recent ticks (WINDOW_S kept).
  in WINDOW_S, the Nth time:
     3  raised voice -- "What?! Again?"
     4  an insult, and a grievance against them ("pestering"), anger up
     5  a threat ("Ask me one more time, I swear...")
     6+ they take it out on something nearby -- a door slammed, a chair kicked (impulsive_outburst, act
        "property_damage") -- and their anger jumps, so the outburst system (systems/impulse.py) may turn on whoever
        it is next
  Each step: a memory, a debug line, and staged knowledge for both ("Daniel's had enough of you calling for him").
  Children only shout and sulk; nobody lashes out at a small child (they're told off instead).
"""

import random

WINDOW_S = 10 * 60
KEPT_S = 30 * 60
EXEMPT_KINDS = ()

LINES = {
    3: ["What?! Again?", "What now?!", "You JUST asked me that!", "Oh my god, what?!", "Seriously -- again?!"],
    4: ["Leave me alone, you're driving me crazy!", "Will you give it a rest, you pest!", "God, you're exhausting!",
        "Can you not hear yourself? Stop it!", "You're unbelievable, you know that?"],
    5: ["Ask me one more time -- I swear to God...", "Do that again and you'll regret it.",
        "I'm warning you. One more time.", "Keep it up and see what happens."],
}
TAKE_IT_OUT = ["slams the door", "kicks a chair across the room", "throws something at the wall",
               "bangs a fist on the table", "knocks something off the shelf"]


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _asleep(c):
    act = c.get("activity") or {}
    return act.get("type") in ("sleep", "nap") or c.get("posture") == "sleeping"


def note(world, by, to, kind="contact", rng=random):
    """One more go at `to` by `by`. Returns the step reached (0 if it's not too much yet)."""
    if not by or not to or by is to or to.get("off_grid") or to.get("alive") is False:
        return 0
    if _asleep(to) and kind != "waking them":
        # Asleep, they never noticed: the call that rang out, the text, the knock, their name called, a word to the
        # sleeping body. Live (2026-12-16): Rebecca "pestered" Anthony 11 times in 20 minutes while he slept on --
        # each one counted, and a grievance and resentment would have piled up in his sleep. Only actually being woken
        # counts (systems/waking.py, after the interrupt).
        return 0
    tick = world.get("tick", 0)
    log = to.setdefault("_pestered", {})
    ticks = [t for t in log.get(by["id"], []) if tick - t < KEPT_S] + [tick]
    log[by["id"]] = ticks[-20:]
    for k in [k for k, v in log.items() if not v or tick - v[-1] > KEPT_S]:
        log.pop(k, None)
    n = sum(1 for t in ticks if tick - t < WINDOW_S)
    if n < 3:
        return 0
    step = min(n, 6)
    _react(world, by, to, step, kind, rng)
    return step


def _say(world, c, text, target_id):
    try:
        from systems.incidental_speech import fire_incidental
        fire_incidental(c, "statement", text, world, target_id=target_id)
        sp = c.get("current_speech")
        if isinstance(sp, dict):
            sp["volume"] = "high"
    except Exception:                                    # noqa: BLE001
        pass


def _react(world, by, to, step, kind, rng):
    from systems.impulse import add_anger_pressure
    tick = world.get("tick", 0)
    who = by.get("first_name") or (by.get("name") or "they").split(" ")[0]
    small_child = _age(by) < 10
    kid = _age(to) < 13
    add_anger_pressure(to, 0.08 * step, f"pestered by {who}", world)
    if step <= 5 or kid or small_child:
        line = rng.choice(LINES[min(step, 5) if not (kid or small_child) else min(step, 4)])
        _say(world, to, line, by["id"])
    if step >= 4:
        try:
            from systems.grievances import add_grievance
            add_grievance(to, by["id"], "pestering", world, severity=2.0 + step,
                          details={"how": kind, "times": step})
        except Exception:                                # noqa: BLE001
            pass
        rel = to.setdefault("relationships", {}).setdefault(by["id"], {})
        rel["resentment"] = min(100.0, float(rel.get("resentment", 0) or 0) + 3 * step)
    if step >= 6 and not kid and not small_child:
        what = rng.choice(TAKE_IT_OUT)
        _say(world, to, rng.choice(["That's IT!", "ENOUGH!", "I can't take this anymore!"]), by["id"])
        add_anger_pressure(to, 0.35, f"had it with {who}", world)
        try:
            from core.event_bus import emit
            emit("impulsive_outburst", {"actor_id": to["id"], "target_id": None, "act_type": "property_damage",
                                        "what": what, "because_of": by["id"], "pressure":
                                        (to.get("impulse_state") or {}).get("anger_pressure"), "tick": tick})
        except Exception:                                # noqa: BLE001
            pass
        _log(to, world, f"{what} -- had it with {who}")
    me = to.get("first_name") or (to.get("name") or "they").split(" ")[0]
    for c, text in ((to, f"{who} keeps at you ({kind}) -- {step} times in a few minutes. You've had enough."),
                    (by, f"{me} has had enough of you -- you've been at them {step} times in a few minutes. Back off.")):
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)
    try:
        from brain.memory import store_memory
        store_memory(to, f"{by.get('name')} kept pestering me ({kind}) and I lost my temper.", importance=0.3 + 0.05 * step,
                     tags=["pestering", "anger"], tick=tick, source="internal", people=[by["id"]])
    except Exception:                                    # noqa: BLE001
        pass
    _log(to, world, f"pestered by {who} ({kind}), {step}x in {WINDOW_S // 60} min")


def _log(c, world, text):
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "anger", text)
    except Exception:                                    # noqa: BLE001
        pass
