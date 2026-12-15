"""
systems/encounters.py -- having sex, played out from one model-written account (the "Romantic relationships" spec:
"Playing it out", "Being seen, being heard"). Sits on top of systems/intercourse_session.py:

  begin()   the scene starts: each partner's reason, the kind of sex, the place (the prop they're at: a bed is
            preferred, never required), the protection -- and one model call (llm/romances.encounter) for how long it
            lasts, each side's account (how they'd remember it, no explicit detail), both satisfactions, who finished,
            and the cuddle after. Until it answers, an estimate from the kind of sex stands.
  tick()    while it lasts: no beat-by-beat acts -- both are blurred (frontend, by active_intercourse_session_id) and
            moan now and then, building towards the end; someone walking into the room stops it at once (embarrassment
            for everyone, more frustration for the couple than before); people elsewhere in the house who hear it give
            them privacy (turn the TV up, go to their room, go out for a walk).
  finish()  at the planned end: who finished, both satisfactions and both accounts go to the romance's occasion
            (systems/romances.py::record_occasion) and into each one's memory.
"""

import random

TICKS_PER_MINUTE = 60
MOAN_EVERY = (40, 110)                  # seconds between sounds, early on; it speeds up towards the end
MIN_MINUTES, MAX_MINUTES = 3, 120
PACE_MINUTES = {"quickie": (5, 10), "ordinary": (15, 30), "slow": (35, 75)}
HEARING_AGE = 13

# where it happens: a bed is preferred, never required (the user, 2026-12-11)
PLACE_PROPS = (
    ("bed", "lying"), ("sofa", "lying"), ("couch", "lying"), ("rug", "lying"),
    ("kitchen_counter", "sitting"), ("counter", "sitting"), ("dining_table", "sitting"), ("table", "sitting"),
    ("washing_machine", "sitting"), ("washer", "sitting"), ("shower", "standing"), ("bath", "lying"),
    ("car", "sitting"), ("bench", "sitting"), ("desk", "sitting"),
)


def _chars(world):
    return world.get("characters") or {}


def _tick(world):
    return world.get("tick", 0)


def _first(c):
    return (c.get("name") or "someone").split(" ")[0]


HASTY = ("quickie", "thrill", "lapse")
WALK_LIMIT_S = 4 * 60                   # whoever isn't there after this long just starts where they are
POSTURE = {"lying": "lying", "sitting": "sitting_seat", "standing": "standing"}


def _place(world, a, b=None, hasty=False):
    """Where it happens: the bed is preferred (theirs, free), never required; somewhere else nearby is likelier when it's
    hasty (a quickie, a thrill, a lapse). Anywhere in the building they're in. (place name, pose, prop id)."""
    best, best_score = None, 9e9
    ids = {a["id"], (b or {}).get("id")}
    for p in world.get("props") or []:
        if p.get("building_id") != a.get("building_id"):
            continue
        t = str(p.get("template") or p.get("type") or "").lower()
        hit = next(((k, pose) for k, pose in PLACE_PROPS if k in t), None)
        if not hit:
            continue
        occ = p.get("occupied_by")
        if occ and occ not in ids:
            continue
        d = abs((p.get("x") or 0) - (a.get("x") or 0)) + abs((p.get("y") or 0) - (a.get("y") or 0))
        if d > 30:
            continue
        score = d
        if hit[0] != "bed":
            score += 1.5 if hasty else 15.0               # a bed is worth a walk; in a hurry, whatever's at hand
        elif p.get("owner_id") and p.get("owner_id") not in ids:
            score += 12.0                                 # someone else's bed: only if nothing else will do
        if score < best_score:
            best, best_score = (hit[0].replace("_", " "), hit[1], p.get("id")), score
    if best:
        return best
    try:
        from systems.privacy import room_kind
        rk = room_kind(a.get("room_id") or "") or ("the garden" if not a.get("building_id") else "somewhere")
    except Exception:                                     # noqa: BLE001
        rk = "somewhere"
    return (rk.replace("_", " ") + (" floor" if a.get("building_id") else ""), "lying", None)


def _go_to(world, sess, a, b):
    """Both walk to the place, if it isn't where they are; the time itself starts when they're there."""
    p = next((x for x in world.get("props") or [] if x.get("id") == sess.get("place_prop")), None)
    if not p:
        return False
    try:
        from systems.action_router import _walk_target_for
        from systems.navigation import plan_character_route
        from systems.movement import start_moving
    except Exception:                                     # noqa: BLE001
        return False
    wx, wy = _walk_target_for(p, "sleep" if "bed" in str(sess.get("place")) else "sit")
    moving = False
    for c in (a, b):
        if abs((c.get("x") or 0) - wx) + abs((c.get("y") or 0) - wy) <= 1:
            continue
        if plan_character_route(world, c, wx, wy):
            c["animation_state"] = "walk"
            start_moving(c, world)
            c["intimacy_walking"] = True
            moving = True
    if moving:
        sess["walking_since"] = _tick(world)
    return moving


def _arrived(world, sess, a, b):
    """They're there (or it's taken too long): take the pose, and the time starts now."""
    now = _tick(world)
    if any(c.get("is_moving") for c in (a, b)) and now - sess.get("walking_since", now) < WALK_LIMIT_S:
        return False
    sess.pop("walking_since", None)
    shift = now - sess["play_from"]
    sess["play_from"] = now
    sess["ends_tick"] += shift
    sess["next_moan"] = {a["id"]: now + 20, b["id"]: now + 35}
    _take_pose(world, sess, a, b)
    return True


def _take_pose(world, sess, a, b):
    try:
        from systems.posture import set_posture
    except Exception:                                     # noqa: BLE001
        set_posture = None
    for c in (a, b):
        c.pop("intimacy_walking", None)
        c["is_moving"] = False
        c["route"] = []
        if set_posture:
            want = POSTURE.get(sess.get("pose") or "lying", "lying")
            if c.get("posture") != want:
                set_posture(c, world, want)


def _prefs(c):
    p = c.get("sexual_preferences") or {}
    return {"likes": list((p.get("positions_liked") or []))[:5] + list((p.get("kinks") or []))[:5],
            "hard_nos": list(p.get("hard_nos") or p.get("limits") or [])[:5]}


def begin(world, sess, a, b):
    """The scene has started (intercourse_session._get_or_create_session)."""
    try:
        from systems.romances import find, _reason
        r = find(world, a["id"], b["id"])
    except Exception:                                     # noqa: BLE001
        r = None
    reasons = {}
    for c, o in ((a, b), (b, a)):
        try:
            reasons[c["id"]] = _reason(world, r, c, o, sess.get("initiator") or a["id"], place) if r else "release"
        except Exception:                                 # noqa: BLE001
            reasons[c["id"]] = "release"
    pace = "quickie" if "release" in reasons.values() and random.random() < 0.5 or "lapse" in reasons.values() \
        else "slow" if "closeness" in reasons.values() and random.random() < 0.5 else "ordinary"
    lo, hi = PACE_MINUTES[pace]
    est = random.randint(lo, hi)
    now = _tick(world)
    place, pose, prop_id = _place(world, a, b, hasty=pace == "quickie" or bool(set(reasons.values()) & set(HASTY)))
    sess.update(mode="encounter", place=place, pose=pose, place_prop=prop_id, pace=pace, reasons=reasons,
                ends_tick=now + est * TICKS_PER_MINUTE, next_moan={a["id"]: now + 20, b["id"]: now + 35},
                heard_by=[], encounter=None, play_from=now)
    for c in (a, b):
        c["intimate_pose"] = pose
    if not _go_to(world, sess, a, b):
        _take_pose(world, sess, a, b)
    req = {"a": _person(world, a, r), "b": _person(world, b, r), "reasons": reasons, "place": place, "pace": pace,
           "protection": sess.get("protection") or "none", "stage": (r or {}).get("stage"),
           "story": _story(r), "initiator": _first(a if sess.get("initiator", a["id"]) == a["id"] else b)}
    try:
        from systems import romance_intimacy as RI
        req["kink_range"] = {c["id"]: list(RI.kink_range(c)) for c in (a, b)}
        ag = RI.agreement(r) if r else {}
        req["agreed"] = {"helpers": list(ag.get("helpers") or []), "set_times": list(ag.get("set_times") or [])[-2:]}
        req["helpers_at_hand"] = sorted({h for c in (a, b) for h in _helpers_at_hand(c)})
    except Exception as exc:                              # noqa: BLE001
        print(f"[encounters] intimacy: {exc!r}")
    try:
        from systems import bg_llm
        from llm.romances import encounter
        bg_llm.submit(_key(sess), encounter, req)
        sess["_asked"] = True
    except Exception as exc:                              # noqa: BLE001
        print(f"[encounters] submit: {exc!r}")


def _helpers_at_hand(c):
    """Toys they own (systems/sexual_release.py's aids) as helper kinds; lingerie, roleplay and watching something
    need nothing."""
    out = {"lingerie", "roleplay", "watching something"}
    if any(str(i.get("template_id") or "") in ("vibrator", "fleshlight", "strapon") or str(i.get("template_id") or "").startswith("dildo")
           for i in c.get("inventory") or []):
        out.add("toys")
    return out


def _key(sess):
    return f"encounter:{sess['id']}"


def _person(world, c, r):
    side = ((r or {}).get("sides") or {}).get(c["id"]) or {}
    return {"id": c["id"], "name": c.get("name"), "age": int(float(c.get("age") or 30)), "sex": c.get("sex"),
            "traits": sorted(set((c.get("traits") or []) + (c.get("personality_traits") or [])))[:10],
            "prefs": _prefs(c), "fulfilment": side.get("fulfilment"),
            "affection": (side.get("contentment") or {}).get("affection")}


def _story(r):
    try:
        from systems.romances import story_lines
        return story_lines(r, 3) if r else []
    except Exception:                                     # noqa: BLE001
        return []


def _take(world, sess):
    if not sess.get("_asked") or sess.get("encounter") is not None:
        return
    try:
        from systems import bg_llm
        ready, res = bg_llm.take(_key(sess))
        if not ready and bg_llm.lost(_key(sess)):
            ready, res = True, None                       # asked before a restart: the estimate stands
    except Exception:                                     # noqa: BLE001
        ready, res = True, None
    if not ready:
        return
    sess["encounter"] = res or {}
    if res and res.get("minutes"):
        m = max(MIN_MINUTES, min(MAX_MINUTES, int(res["minutes"])))
        sess["ends_tick"] = max(_tick(world) + 60, (sess.get("play_from") or sess["started_tick"]) + m * TICKS_PER_MINUTE)


def tick(world, sess, a, b):
    """Every scene tick while it lasts (intercourse_session.tick_intercourse_sessions)."""
    _take(world, sess)
    now = _tick(world)
    if sess.get("walking_since") is not None and not _arrived(world, sess, a, b):
        return                                            # still on their way there
    intruder = _walked_in(world, a, b)
    if intruder:
        interrupt(world, sess, a, b, intruder)
        return
    _heard(world, sess, a, b)
    start = sess.get("play_from") or sess["started_tick"]
    total = max(1, sess["ends_tick"] - start)
    done = (now - start) / total
    for c in (a, b):
        if now >= (sess.get("next_moan") or {}).get(c["id"], 0):
            tier = 1 if done < 0.5 else 2 if done < 0.85 else 3
            _moan(world, c, tier)
            lo, hi = MOAN_EVERY
            gap = random.randint(lo, hi) * (1.0 - 0.6 * done)
            sess["next_moan"][c["id"]] = now + max(8, int(gap))
            c["moan_intensity"] = round(min(1.0, 0.2 + done), 2)
            c["orgasm_meter"] = round(min(99.0, 100 * done), 1)
    if now >= sess["ends_tick"]:
        finish(world, sess, a, b)


def _moan(world, c, tier):
    try:
        from systems.intercourse_session import _MOAN_LINES
        from systems.incidental_speech import fire_incidental
        fire_incidental(c, "moan", _MOAN_LINES[tier], world)
    except Exception:                                     # noqa: BLE001
        pass


def finish(world, sess, a, b):
    enc = sess.get("encounter") or {}
    fin = enc.get("finished") or {}
    sess["climaxed"] = {}
    for c in (a, b):
        f = fin.get(c["id"])
        if f is None:
            f = random.random() < (0.85 if sess["reasons"].get(c["id"]) == "release" else 0.6)
        sess["climaxed"][c["id"]] = bool(f)
        sess["orgasm"][c["id"]] = 100.0 if f else 70.0
        if f:
            _moan(world, c, 3)
    _maybe_conceive(world, a, b, sess)
    if sess.get("protection") == "condom":
        from systems import condoms
        condoms.leave_used(world, sess, a, b, _chars(world).get(sess.get("condom_owner")))
    try:
        from systems import stis
        stis.after_sex(world, a, b, sess.get("protection") or "none")
    except Exception as exc:                              # noqa: BLE001
        print(f"[encounters] stis: {exc!r}")
    from systems.intercourse_session import _end_session
    _end_session(sess, world)
    for c in (a, b):
        c.pop("intimate_pose", None)
        c.pop("intimacy_walking", None)
        side = (enc.get("accounts") or {}).get(c["id"])
        if side:
            try:
                from brain.memory import store_memory
                o = b if c is a else a
                store_memory(c, f"With {o.get('name')}: {side}", importance=0.6, tags=["intimacy", "sex"],
                             tick=_tick(world), people=[o["id"]], source="internal")
            except Exception:                                 # noqa: BLE001
                pass
        after = (enc.get("after") or {}).get(c["id"])
        if after:
            try:
                from systems.incidental_speech import fire_incidental
                fire_incidental(c, "say", after, world, target_id=(b if c is a else a)["id"])
            except Exception:                                 # noqa: BLE001
                pass


def _maybe_conceive(world, a, b, sess):
    """Acts no longer step an encounter, so conception (checked per explicit act before) is checked once, at the end,
    when the man finished; the protection they used this time scales it (systems/pregnancy.py)."""
    female = next((c for c in (a, b) if c.get("sex") in ("female", "intersex")), None)
    male = next((c for c in (a, b) if c is not female and c.get("sex") in ("male", "intersex")), None)
    if not female or not male or not (sess.get("climaxed") or {}).get(male["id"]):
        return
    try:
        from systems.pregnancy import maybe_conceive
        maybe_conceive(female, male, world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[encounters] conception: {exc!r}")


# ── walking in, hearing it ──────────────────────────────────────────────────────────────────────────────────────────

def _walked_in(world, a, b):
    room = a.get("room_id")
    if not room:
        return None
    for o in _chars(world).values():
        if o["id"] in (a["id"], b["id"]) or o.get("off_grid") or o.get("alive") is False:
            continue
        if float(o.get("age") or 30) < 3:
            continue                                      # a baby in the room isn't walking in on anyone
        if o.get("room_id") == room and (o.get("activity") or {}).get("type") != "sleep":
            return o
    return None


def interrupt(world, sess, a, b, intruder):
    """Someone walked in: it stops at once. Shock and embarrassment all round; the couple are left more frustrated
    than before they started."""
    sess["interrupted_by"] = intruder["id"]
    enc = sess.setdefault("encounter", {}) or {}
    enc["finished"] = {a["id"]: False, b["id"]: False}
    sess["climaxed"] = {}
    from systems.intercourse_session import _end_session
    _end_session(sess, world, aborted=True)
    try:
        from systems.romances import find, story
        r = find(world, a["id"], b["id"])
        if r:
            story(r=r, world=world, kind="walked_in_on", text=f"{_first(intruder)} walked in on them.", once=False)
    except Exception as exc:                              # noqa: BLE001
        print(f"[encounters] story: {exc!r}")
    try:
        from systems.libido import ensure_libido_state, note_denied
        for c in (a, b):
            st = ensure_libido_state(c)
            st["tension"] = round(min(1.0, float(st.get("tension") or 0) + 0.15), 3)
            st["unmet_days"] = int(st.get("unmet_days") or 0) + 1
            note_denied(c, world)
            c["emotional_temperature"] = min(100, float(c.get("emotional_temperature", 40) or 40) + 10)
    except Exception as exc:                              # noqa: BLE001
        print(f"[encounters] frustration: {exc!r}")
    for c in (a, b):
        c.pop("intimate_pose", None)
        c.pop("intimacy_walking", None)
        _tell(c, f"{intruder.get('name')} just walked in on you and {(b if c is a else a).get('name')}.")
        _remember(world, c, f"{intruder.get('name')} walked in on me and {(b if c is a else a).get('name')}. "
                            f"So embarrassing -- and we had to stop.", [intruder["id"], (b if c is a else a)["id"]])
    _tell(intruder, f"You walked in on {a.get('name')} and {b.get('name')} having sex. You back out at once.")
    _remember(world, intruder, f"I walked in on {a.get('name')} and {b.get('name')} having sex.", [a["id"], b["id"]], 0.7)
    intruder["emotional_temperature"] = min(100, float(intruder.get("emotional_temperature", 40) or 40) + 12)
    try:
        from brain.cognition_scheduler import wake_character
        wake_character(intruder, world, "heard_notable",
                       {"line": f"You just walked in on {a.get('name')} and {b.get('name')} having sex. Back out."})
    except Exception:                                     # noqa: BLE001
        pass


def _heard(world, sess, a, b):
    """People elsewhere in the house hear it (once each): teens and adults give them privacy."""
    bid = a.get("building_id")
    if not bid:
        return
    for o in _chars(world).values():
        if o["id"] in (a["id"], b["id"]) or o["id"] in sess["heard_by"] or o.get("off_grid"):
            continue
        if o.get("building_id") != bid or o.get("room_id") == a.get("room_id"):
            continue
        if (o.get("activity") or {}).get("type") == "sleep":
            continue
        sess["heard_by"].append(o["id"])
        if float(o.get("age") or 30) < HEARING_AGE:
            continue
        what = f"You can hear {a.get('name')} and {b.get('name')} having sex."
        _tell(o, what + " Give them some privacy: turn the TV up, put headphones on, go to your room, or go out "
                        "for a walk for a while.")
        _remember(world, o, f"I could hear {a.get('name')} and {b.get('name')} having sex.", [a["id"], b["id"]], 0.4)
        try:
            from brain.intentions import add_intention
            add_intention(o, {"type": f"privacy_{sess['id']}", "category": "social", "priority": 45,
                              "source": "encounters", "expires_tick": sess["ends_tick"] + 600,
                              "reason": f"give {_first(a)} and {_first(b)} some privacy -- they're having sex: go "
                                        f"out for a walk, go to your room, or turn the TV up"})
        except Exception:                                 # noqa: BLE001
            pass


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _remember(world, c, text, people, importance=0.55):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=importance, tags=["intimacy"], people=people, tick=_tick(world),
                     source="internal")
    except Exception:                                     # noqa: BLE001
        pass
