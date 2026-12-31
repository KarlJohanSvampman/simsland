"""
systems/outburst.py -- when someone's patience runs out, the AI decides what they do.

The user (2026-12-31), about outbursts that the game itself turned into a shove or a threat: "if AI is not involved it should be".
Anger still decides THAT it boils over (systems/impulse.py: the anger meter against their self-control; systems/pestering.py: the same
person at them again and again). WHAT they do about it, to whom, and in what words, is the AI's answer (llm/outburst.py) -- from who they
are, what made them angry and who is there. No answer: nothing happens, and it is asked again later if they are still that angry.

  ask(c, world, now, anger, about)   now: what is going on, in a sentence. anger: it boiled over, so getting physical is among the options;
                                     else (pestered) words only. about: the id of who it is about, if anyone
  service(world)                     hand the questions over, carry out the answers

A child under 13 is only ever answered with words by someone older; among children it stops at a shove.
What it leaves with the one it is aimed at: their own impression of it (systems/impressions.py), and for a threat, a shove or a blow a
grievance by its own name -- none of which makes them furious by itself (systems/states.py GRAVE).
"""

HOUR = 3600
TRIES = 2
AGAIN_S = 15 * 60                     # no answer, or they kept it in: not asked again before this
NEAR_MOST = 5
OPTIONS = {
    "keep_it_in": "swallow it, nobody notices",
    "walk_away": "leave the room to cool off",
    "say_it": "tell them plainly what is wrong, without shouting",
    "shout": "raise their voice",
    "insult": "say something hurtful",
    "threaten": "threaten them",
    "take_it_out_on_something": "slam a door, throw something: at no one",
    "shove": "shove them",
    "hit": "hit them",
}
WORDS = ("keep_it_in", "walk_away", "say_it", "shout", "insult")
AT_SOMEONE = {"say_it", "shout", "insult", "threaten", "shove", "hit"}
LEFT = {"keep_it_in": 0.75, "walk_away": 0.6, "say_it": 0.5, "shout": 0.5}      # of their anger; anything else 0.45
GRIEVANCE = {"insult": ("insulted", 8.0), "threaten": ("threat", 12.0), "shove": ("shoved", 16.0)}
SAID = {"say_it": ("statement", "medium"), "shout": ("yell", "high"), "insult": ("insult", "high"), "threaten": ("threaten", "high")}


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _age(c):
    a = (c or {}).get("age")
    return a if isinstance(a, (int, float)) else 30


def _only_words(c, other):
    return _age(other) < 13 <= _age(c)


def ask(c, world, now, anger=False, about=None):
    """Put it to the AI, one question at a time. Returns the question, or None."""
    if c.get("_boiling") or c.get("alive") is False or c.get("is_workplace_npc") or c.get("off_grid") \
            or (c.get("activity") or {}).get("type") == "sleep":
        return None
    q = c["_boiling"] = {"tick": world.get("tick", 0), "now": str(now)[:300], "anger": bool(anger), "about": about, "tries": 0}
    from systems import bg_work
    bg_work.note(world, "outburst", c["id"])
    return q


def _near(c, world, about):
    from systems.impulse import within_reach
    from systems.grievances import get_grievance_score
    out = [o for oid, o in (world.get("characters") or {}).items() if oid != c["id"] and o.get("alive") is not False
           and (o.get("activity") or {}).get("type") != "sleep" and within_reach(c, o, world)]
    return sorted(out, key=lambda o: (o["id"] != about, -get_grievance_score(c, o["id"])))[:NEAR_MOST]


def _did(c, other):
    from systems.fights import ISSUE_PHRASES
    g = [g for g in c.get("grievances") or [] if g.get("caused_by") == other["id"] and not g.get("resolved")]
    g.sort(key=lambda g: -float(g.get("weight") or 0))
    return ", ".join(dict.fromkeys(ISSUE_PHRASES.get(x.get("event_type")) or str(x.get("event_type")).replace("_", " ") for x in g[:3]))


def question(c, world, q):
    from systems.impressions import _about, _relation
    from systems.states import now as traits_now
    from systems.voice import describe
    people = _near(c, world, q.get("about"))
    near = [{"id": o["id"], "name": _first(o), "about": f"{_about(o)}, their {_relation(c, o)[0]}", "did": _did(c, o),
             "only_words": _only_words(c, o)} for o in people]
    logs = ((c.get("meters") or {}).get("why") or {}).get("anger") or []
    since = world.get("tick", 0) - 12 * HOUR
    why = list(dict.fromkeys(str(e.get("why")) for e in reversed(logs) if e.get("why") and e.get("tick", 0) >= since))[:5]
    options = {k: v for k, v in OPTIONS.items() if q["anger"] or k in WORDS}
    if not people:
        options = {k: v for k, v in options.items() if k not in AT_SOMEONE}
    if _age(c) < 13 or all(n["only_words"] for n in near):
        options.pop("hit", None)
    if all(n["only_words"] for n in near):
        for k in ("insult", "threaten", "shove"):
            options.pop(k, None)
    act = c.get("activity") or {}
    traits = ", ".join(sorted(t.replace("_", " ") for t in traits_now(c)))[:300] or "nothing special"
    return {"name": _first(c), "about": f"{_about(c)}; {traits}", "mood": str((c.get("mood") or {}).get("name") or "neutral").lower(),
            "doing": str(act.get("label") or act.get("type") or "not doing anything in particular").replace("_", " "),
            "voice": describe(c, world).replace("How you talk", f"How {_first(c)} talks", 1), "now": q["now"], "why": why, "near": near,
            "options": options}


def service(world):
    """systems/calendar_handlers.py background services."""
    from llm.outburst import decide
    from systems import bg_llm, bg_work
    for cid in bg_work.targets(world, "outburst"):
        c = (world.get("characters") or {}).get(cid)
        q = (c or {}).get("_boiling")
        if not q:
            bg_work.done(world, "outburst", cid)
            continue
        key = f"boil:{cid}:{q['tick']}:{q['tries']}"
        ready, got = bg_llm.take(key)
        if not ready:
            if not bg_llm.is_pending(key):
                bg_llm.submit(key, decide, question(c, world, q), cid)
            continue
        if not got:
            q["tries"] += 1
            if q["tries"] < TRIES:
                continue
        c.pop("_boiling", None)
        bg_work.done(world, "outburst", cid)
        if got:
            carry_out(c, world, got, q)
        else:
            _not_before(c, world, AGAIN_S)


def _not_before(c, world, seconds):
    from systems.impulse import OUTBURST_COOLDOWN
    c.setdefault("impulse_state", {})["last_outburst_tick"] = world.get("tick", 0) - OUTBURST_COOLDOWN + seconds


def carry_out(c, world, got, q):
    """What they decided, done. Returns what it came to."""
    from systems.impulse import OUTBURST_COOLDOWN, consequences, within_reach
    chars, does = world.get("characters") or {}, got["does"]
    if c.get("off_grid") or (c.get("activity") or {}).get("type") == "sleep":
        return None
    other = chars.get(got.get("who") or q.get("about")) if does in AT_SOMEONE else None
    if does in AT_SOMEONE and (not other or not within_reach(c, other, world)):
        does, other = "keep_it_in", None                  # they are gone by now
    if does in ("insult", "threaten") and not got.get("says"):      # it takes words
        does, other = "keep_it_in", None
    if other and _only_words(c, other) and does in ("insult", "threaten", "shove", "hit"):
        does = "shout"
    imp = c.setdefault("impulse_state", {})
    if q["anger"]:
        imp["anger_pressure"] = round(float(imp.get("anger_pressure") or 0) * LEFT.get(does, 0.45), 4)
    if q["anger"]:
        _not_before(c, world, AGAIN_S if does == "keep_it_in" else OUTBURST_COOLDOWN)
    says = got.get("says") if does != "keep_it_in" else None
    if says and (other or does not in AT_SOMEONE):
        act, volume = SAID.get(does, ("exclaim", "high"))
        from systems.expressions import express
        express(c, world, {"utterance": says, "speech_act": act, "volume": volume, "target": (other or {}).get("id"),
                           "intent": {"source": "outburst"}})
    done = {"take_it_out_on_something": "slams something down hard", "shove": f"shoves {_first(other)}", "hit": f"hits {_first(other)}",
            "walk_away": "walks away to cool off"}.get(does)
    if does in GRIEVANCE:
        from systems.grievances import add_grievance
        kind, severity = GRIEVANCE[does]
        add_grievance(other, c["id"], kind, world, severity=severity, details={"what": says or done})
    if does in ("threaten", "shove", "hit"):
        consequences(c, other, {"threaten": "threat", "hit": "assault"}.get(does, does), world)
    if other and (says or done):
        from systems.impressions import evaluate
        evaluate(other, c, world, "aimed", "\n".join(x for x in (f'{_first(c)}: {says}' if says else "", f"{_first(c)} {done}." if done and does in ("shove", "hit") else "") if x),
                 f"{_first(c)} lost their temper")
    if does == "walk_away":
        from brain.cognition_scheduler import wake_character
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            "You've had enough and want to be somewhere else for a while: go to another room, or outside, to cool off.")
        wake_character(c, world, "activity_finished", {"activity": "keeping your temper"})
    if does != "keep_it_in":
        from core.event_bus import emit
        emit("impulsive_outburst", {"actor_id": c["id"], "target_id": (other or {}).get("id"), "act_type": does, "what": done or says,
                                    "because_of": q.get("about"), "pressure": imp.get("anger_pressure"), "tick": world.get("tick", 0)})
    try:
        from systems.debug_log import log_debug_event
        log_debug_event(c, world, "anger", f"{q['now']} -> {does.replace('_', ' ')}{' (' + _first(other) + ')' if other else ''}: {got.get('why') or ''}")
    except Exception:                                     # noqa: BLE001
        pass
    return does
