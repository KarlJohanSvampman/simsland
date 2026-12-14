"""
systems/stis.py -- sexually transmitted infections (the "Romantic relationships" spec, STIs; the user, 2026-12-11).

The conditions already exist (definitions.json physical_health_templates std_chlamydia / std_gonorrhea / std_herpes /
std_syphilis, curable with antibiotics, treated through the ordinary doctor's visit) and so does the transmission
roll (systems/contagion.py) -- nothing ever called it for sex. This is the part around it:

  carrying     c["sti"][key] = {since, from, symptoms_at, silent, known}: someone can carry one without knowing.
               It isn't on their health list (so no doctor's visit is asked for) until symptoms show, after some
               days; some never show any (silent), and are only found by a test.
  passing on   after each time (systems/encounters.py), unprotected: a fair chance per infection; a condom cuts it to
               a small one; the pill does nothing for it.
  finding out  symptoms show -> it goes on their health list -> the doctor's visit names it (systems/offgrid.py and a
               venue's medical service call diagnosed()) and treats it (the condition's own medicine). Then: who did
               it come from? Their partner is told and should get tested. A partner who's been faithful and gets it
               knows it came from outside: an affair can come out this way.
  to start     a few sexually adventurous adults carry one already (seed, once).
"""

import random

KEYS = {   # chance it passes on, per time, unprotected; days to symptoms; chance it never shows symptoms
    "std_chlamydia": (0.30, (7, 21), 0.6),
    "std_gonorrhea": (0.35, (2, 14), 0.4),
    "std_herpes":    (0.10, (2, 12), 0.5),
    "std_syphilis":  (0.20, (10, 40), 0.3),
}
CONDOM_FACTOR = 0.1
DAY = 86400
SWEEP_S = 1800


def _chars(world):
    return world.get("characters") or {}


def _tick(world):
    return int(world.get("tick", 0) or 0)


def _first(world, cid):
    return str((_chars(world).get(cid) or {}).get("name") or "someone").split(" ")[0]


def _name(key):
    return {"std_chlamydia": "chlamydia", "std_gonorrhea": "gonorrhea", "std_herpes": "herpes",
            "std_syphilis": "syphilis"}.get(key, key.replace("std_", ""))


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _remember(world, c, text, importance=0.7, people=None):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=importance, tags=["health", "sti"], tick=_tick(world),
                     people=list(people or []), source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def carried(c):
    return c.get("sti") or {}


def infect(world, c, key, src_id=None, quiet=True):
    """c now carries `key` (from src_id). Unknown to them; symptoms (if any) in a few days."""
    if key in carried(c) or key in (c.get("physical_health") or []):
        return False
    rate, (lo, hi), silent = KEYS[key]
    c.setdefault("sti", {})[key] = {"since": _tick(world), "from": src_id, "silent": random.random() < silent,
                                    "symptoms_at": _tick(world) + random.randint(lo, hi) * DAY, "known": False}
    return True


def _shows(world, c, key):
    """Symptoms: on the health list, so it hurts and a doctor's visit is asked for."""
    ph = c.setdefault("physical_health", [])
    if key not in ph:
        ph.append(key)
    try:
        from systems.contagion import update_contagious_state
        update_contagious_state(c, _tick(world))
    except Exception:                                     # noqa: BLE001
        pass
    hs = c.setdefault("health_state", {})
    hs["doctor_visits_needed"] = max(1, int(hs.get("doctor_visits_needed") or 0))
    _tell(c, "Something's wrong down there: it itches and burns. You should see a doctor.")
    _remember(world, c, "Something's wrong down there. It itches and burns -- I need to see a doctor.", 0.6)


def after_sex(world, a, b, protection):
    """One time between a and b: what either carries may pass to the other."""
    for src, dst in ((a, b), (b, a)):
        for key, st in list(carried(src).items()):
            rate = KEYS.get(key, (0.2,))[0]
            if protection == "condom":
                rate *= CONDOM_FACTOR
            if random.random() < rate:
                infect(world, dst, key, src["id"])


# ── finding out ──────────────────────────────────────────────────────────────────────────────────────────────────────

def diagnosed(world, c, tested=False):
    """A doctor's visit: what they carry is named (a test finds the silent ones too when they asked for one, or a
    partner told them to). Returns the keys newly known."""
    new = []
    for key, st in carried(c).items():
        if st.get("known"):
            continue
        if not (tested or c.get("_sti_test") or key in (c.get("physical_health") or [])):
            continue
        st["known"] = True
        st["known_tick"] = _tick(world)
        if key not in (c.get("physical_health") or []):
            c.setdefault("physical_health", []).append(key)   # now it's treated like any condition
        new.append(key)
    c.pop("_sti_test", None)
    for key in new:
        _tell(c, f"The doctor says you have {_name(key)}. It's treatable, but whoever you've slept with needs to know.")
        _remember(world, c, f"The doctor told me I have {_name(key)}.", 0.85)
        _consequences(world, c, key)
    return new


def _live_partners(world, c):
    try:
        from systems.romances import get, LIVE
    except Exception:                                     # noqa: BLE001
        return []
    out = []
    for rid in c.get("romance_ids") or []:
        r = get(world, rid)
        if r and r.get("stage") in LIVE:
            out.append(r)
    return out


def _slept_since(r, tick):
    return any(int(o.get("tick", 0)) >= tick for o in (r.get("occasions") or []))


def _consequences(world, c, key):
    """Who brought it in, and who needs telling."""
    from systems.romances import other, add_issue, story, log, found_out, affairs_of
    st = carried(c)[key]
    src = st.get("from")
    rs = _live_partners(world, c)
    for r in rs:
        o_id = other(r, c["id"])
        o = _chars(world).get(o_id)
        if not o or not _slept_since(r, st["since"] - 30 * DAY):
            continue
        side = r["sides"][c["id"]]
        # tell them: they should get tested
        o["_sti_test"] = True
        hs = o.setdefault("health_state", {})
        hs["doctor_visits_needed"] = max(1, int(hs.get("doctor_visits_needed") or 0))
        _tell(o, f"{_first(world, c['id'])} has {_name(key)}. You should get tested.")
        _remember(world, o, f"{_first(world, c['id'])} told me they have {_name(key)}. I need to get tested.", 0.8,
                  people=[c["id"]])
        story(world, r, "sti", f"{_first(world, c['id'])} found out they have {_name(key)}.")
        log(world, r, f"{_first(world, c['id'])} has {_name(key)}", by=c["id"])
        if r.get("cheats_on"):
            continue                                       # an affair partner: no question of faithfulness here
        if src == o_id:
            # it came from the partner: where did they get it? From an affair of theirs, it comes out.
            theirs = (carried(o).get(key) or {}).get("from")
            side["contentment"]["trust"] = max(0.0, side["contentment"]["trust"] - 1.5)
            add_issue(world, r, c["id"], f"where the {_name(key)} came from")
            _remember(world, c, f"I got {_name(key)} from {_first(world, o_id)}. Where did they get it?", 0.85,
                      people=[o_id])
            if theirs and theirs != c["id"]:
                if o_id not in side["suspects"]:
                    side["suspects"].append(o_id)
                if any(a.get("with") == theirs for a in affairs_of(world, r, o_id)):
                    found_out(world, r, o_id, how="an STI")
        elif src:
            # c got it from someone else: the partner, tested clean or not, knows it came from outside
            oside = r["sides"].get(o_id) or {}
            if c["id"] not in oside.get("suspects", []):
                oside.setdefault("suspects", []).append(c["id"])
            oside.setdefault("contentment", {})["trust"] = max(0.0, oside.get("contentment", {}).get("trust", 6) - 2.5)
            add_issue(world, r, o_id, f"{_first(world, c['id'])}'s {_name(key)} didn't come from me")
            if any(a.get("with") == src for a in affairs_of(world, r, c["id"])):
                found_out(world, r, c["id"], how="an STI")


def sweep(world, entry=None):
    seed(world)
    now = _tick(world)
    for c in _chars(world).values():
        sti = c.get("sti")
        if not sti:
            continue
        for key, st in list(sti.items()):
            if not st.get("silent") and not st.get("shown") and now >= st["symptoms_at"]:
                st["shown"] = True
                _shows(world, c, key)
            if st.get("known") and key not in (c.get("physical_health") or []):
                del sti[key]                               # treated and gone
                _tell(c, f"The {_name(key)} is gone.")
        if not sti:
            c.pop("sti", None)


def seed(world):
    """Once: a few sexually adventurous adults already carry one, unknowing."""
    if world.get("_stis_seeded"):
        return
    world["_stis_seeded"] = True
    for c in _chars(world).values():
        if float(c.get("age") or 30) < 18 or c.get("is_workplace_npc"):
            continue
        traits = set((c.get("traits") or []) + (c.get("personality_traits") or []))
        chance = 0.15 if traits & {"promiscuous", "hedonistic", "reckless"} else 0.02
        if random.random() < chance:
            key = random.choice(list(KEYS))
            infect(world, c, key)
            c["sti"][key]["symptoms_at"] = _tick(world) + random.randint(3, 30) * DAY


# ── wiring ───────────────────────────────────────────────────────────────────────────────────────────────────────────

from core import scheduler as _scheduler                  # noqa: E402
_scheduler.register_recurring("stis", sweep, SWEEP_S, offset=211)
