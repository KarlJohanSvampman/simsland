"""
systems/relationship_strain.py -- an unmet need for romance and intimacy turns into conflict with the partner, rows about
anything turn into rows about that, and someone starved of it long enough may look elsewhere.

Live (2026-12-08): Margaret and Patrick Moore argued about money while her romance and intimacy went unmet for weeks --
and nothing connected the two.

STRAIN (0-1): the worse of their romance / intimacy frustration (systems/lt_needs.py), for someone with a partner.

GRIEVANCES -- every few hours, while the strain is real (>= STRAIN_AT), at most once a day:
  - the one going without holds it against the partner as AVOIDANCE: "never making time for us" (grievance
    partner_avoidance -> an issue between them, social/issues.py) and wants to have it out (a resolve_tension
    conversation intention);
  - the partner, if they're not missing it themselves or are stressed, takes the pressure as SELFISHNESS: "it's always
    about what they want" (partner_selfish).

THE REAL ARGUMENT -- a row between them about anything (money, chores) is primed to escalate (escalation_score, in
  social/confrontations.py), and once it does, it turns: the one going without is told it was never really about the
  money -- it's about this.

AN AFFAIR -- strained, resentful (a standing grievance against the partner) and someone else they're drawn to (an adult,
  not family, with some attraction already): a small chance each day that it becomes a forbidden attraction (they
  find excuses to see that person -- a flirt conversation intention); if it's returned (their romantic interest back),
  an affair: both labelled "affair", which the existing machinery keeps secret from the partner (secret_keeping.py,
  excuses.py, offgrid.py's secret meetings, absence_suspicion.py / detective_work.py when the partner starts
  wondering).
"""

import random

from core import scheduler as _scheduler
from systems.build_up import builds

OWNER = "relationship_strain"
STRAIN_AT = 0.4
GRIEVANCE_EVERY_S = 20 * 3600
AFFAIR_STRAIN = 0.6
AFFAIR_RATE = 0.2                 # x strain x temptability, once a day
ATTRACTION_FLOOR = 25             # some attraction to the other person already
RETURNED_AT = 35                  # their romantic interest back, for it to become an affair
PARTNER_LABELS = ("partner", "spouse", "married", "husband", "wife")
FAMILY_LABELS = ("parent", "child", "sibling", "family", "grandparent", "grandchild", "cousin", "aunt", "uncle",
                 "mother", "father", "son", "daughter", "brother", "sister")
TEMPTED = {"low_self_control", "impulsive", "flirtatious", "thrill_seeker", "adventurous", "hedonistic", "romantic",
           "lonely", "reckless"}
FAITHFUL = {"loyal", "faithful", "devout", "religious", "honest", "principled", "conformist", "committed"}

AVOIDANCE = "never making time for romance or intimacy"
SELFISH = "always pushing for what they want"


def partner_of(c, world):
    chars = world.get("characters") or {}
    for pid in (c.get("partner_id"), c.get("spouse_id")):
        if pid and pid in chars:
            return chars[pid]
    for oid, rel in (c.get("relationships") or {}).items():
        if oid in chars and any(l in (rel.get("labels") or []) for l in PARTNER_LABELS):
            return chars[oid]
    return None


def strain(c):
    lt = c.get("lt_needs") or {}
    return max(float((lt.get(k) or {}).get("frustration", 0) or 0) for k in ("romance", "intimacy", "sex"))


def _first(c):
    return str((c or {}).get("first_name") or (c or {}).get("name") or "them").split(" ")[0]


def _missing(c):
    lt = c.get("lt_needs") or {}
    r = float((lt.get("romance") or {}).get("frustration", 0) or 0)
    i = max(float((lt.get(k) or {}).get("frustration", 0) or 0) for k in ("intimacy", "sex"))
    if r >= STRAIN_AT and i >= STRAIN_AT:
        return "romance and intimacy"
    return "romance" if r >= i else "intimacy"


def underlying(c, other, world):
    """What c's rows with `other` are really about, if anything: the subject, or None."""
    p = partner_of(c, world)
    if not p or p is not other or strain(c) < STRAIN_AT:
        return None
    return f"how {_first(other)} keeps avoiding {_missing(c)} with you"


# ── grievances ──────────────────────────────────────────────────────────────────────────────────────────────────────

def press(c, world):
    """The one going without holds it against the partner; the partner may take it as selfishness."""
    p = partner_of(c, world)
    s = strain(c)
    if not p or s < STRAIN_AT:
        return None
    last = (c.get("_strain_grieved") or {}).get(p["id"], -10 ** 9)
    if world.get("tick", 0) - last < GRIEVANCE_EVERY_S:
        return None
    c.setdefault("_strain_grieved", {})[p["id"]] = world.get("tick", 0)
    from systems.grievances import add_grievance
    add_grievance(c, p["id"], "partner_avoidance", world, severity=3 + 7 * s,
                  details={"what": AVOIDANCE, "missing": _missing(c)})
    try:
        from systems.conversation_motivation import raise_intention
        raise_intention(c, world, "resolve_tension", p["id"], min(1.0, 0.3 + s * 0.6),
                        f"You've been going without {_missing(c)} for too long, and {_first(p)} keeps avoiding it.",
                        subject=f"{_missing(c)} between you")
    except Exception:                                    # noqa: BLE001
        pass
    if strain(p) < 0.3 or float(p.get("stress") or 0) >= 60:
        add_grievance(p, c["id"], "partner_selfish", world, severity=2 + 4 * s,
                      details={"what": SELFISH, "about": _missing(c)})
    return p


# ── the real argument ───────────────────────────────────────────────────────────────────────────────────────────────

def escalation_bonus(world, conf, cid):
    """social/confrontations.py::escalation_score: a row with the partner while starved of this is primed to blow up."""
    c = (world.get("characters") or {}).get(cid)
    other_id = next((p for p in conf.get("parties") or [] if p != cid), None)
    other = (world.get("characters") or {}).get(other_id)
    if not c or not other or not underlying(c, other, world):
        return 0.0
    return round(0.25 * strain(c), 3)


def surface(world, conf):
    """social/confrontations.py, when a row between partners escalates: whatever it started about, the one going
    without realises -- and says -- what it's really about. Once per row."""
    chars = world.get("characters") or {}
    done = conf.setdefault("_surfaced", [])
    for cid in conf.get("parties") or []:
        if cid in done:
            continue
        c = chars.get(cid)
        other = chars.get(next((p for p in conf["parties"] if p != cid), None))
        real = underlying(c, other, world) if c and other else None
        if not real:
            continue
        done.append(cid)
        topic = str(conf.get("topic") or conf.get("problem_statement") or "this")
        c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"This was never really about {topic}. What's eating at you is {real} -- and it's coming out now: "
            f"say it, tell {_first(other)} they're always avoiding it.")
        try:
            from social import issues as I
            issue, _ = I.find_or_open(world, [cid, other["id"]], f"{_missing(c)} between {_first(c)} and {_first(other)}",
                                      "relationship_problem", created_by=cid)
            I.event(world, issue, "surfaced", f"a row about {topic} turned into this", ref=conf.get("id"))
        except Exception:                                # noqa: BLE001
            pass
        other.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
            f"{_first(c)} has turned the argument about {topic} into one about {_missing(c)} -- "
            f"it feels like it's always about what they want.")


# ── an affair ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _temptability(c):
    t = {str(x).lower() for x in c.get("traits") or []}
    return max(0.05, min(1.0, 0.5 + 0.15 * len(t & TEMPTED) - 0.2 * len(t & FAITHFUL)))


def _resents(c, pid):
    return sum(float(g.get("weight", 0) or 0) for g in c.get("grievances") or [] if g.get("caused_by") == pid) >= 10


def _candidates(c, world, partner):
    chars = world.get("characters") or {}
    out = []
    for oid, rel in (c.get("relationships") or {}).items():
        o = chars.get(oid)
        if not o or o is partner or (o.get("age") or 0) < 18 or o.get("alive") is False:
            continue
        labels = rel.get("labels") or []
        if any(l in labels for l in FAMILY_LABELS + ("affair", "forbidden_attraction")):
            continue
        if o.get("household_id") and o.get("household_id") == c.get("household_id"):
            continue
        pull = max(float(rel.get("attraction", 0) or 0), float(rel.get("romantic_interest", 0) or 0))
        if pull >= ATTRACTION_FLOOR:
            out.append((pull, o))
    return [o for _p, o in sorted(out, key=lambda t: -t[0])]


def tempt(c, world, rng=random):
    """Strained and resentful, drawn to someone else: maybe a forbidden attraction. Returns the other person."""
    p = partner_of(c, world)
    s = strain(c)
    if not p or s < AFFAIR_STRAIN or (c.get("age") or 0) < 18 or not _resents(c, p["id"]):
        return None
    if any("forbidden_attraction" in (r.get("labels") or []) or "affair" in (r.get("labels") or [])
           for r in (c.get("relationships") or {}).values()):
        return None
    cands = _candidates(c, world, p)
    if not cands or not builds(c, "tempted", AFFAIR_RATE * s * _temptability(c)):
        return None
    o = cands[0]
    rel = c["relationships"][o["id"]]
    rel.setdefault("labels", []).append("forbidden_attraction")
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"You keep thinking about {o.get('name')}. With {_first(p)} the way things are, you find yourself wanting "
        f"to see them -- and knowing you shouldn't.")
    try:
        from systems.conversation_motivation import raise_intention
        raise_intention(c, world, "flirt", o["id"], 0.6, f"You're drawn to {_first(o)}, and {_first(p)} never makes "
                                                         f"time for you any more.")
    except Exception:                                    # noqa: BLE001
        pass
    return o


def progress(c, world):
    """A forbidden attraction that's returned becomes an affair (both sides), kept from the partner."""
    chars = world.get("characters") or {}
    p = partner_of(c, world)
    for oid, rel in (c.get("relationships") or {}).items():
        labels = rel.get("labels") or []
        if "forbidden_attraction" not in labels or oid not in chars:
            continue
        o = chars[oid]
        back = (o.get("relationships") or {}).get(c["id"]) or {}
        if max(float(back.get("romantic_interest", 0) or 0), float(back.get("attraction", 0) or 0)) < RETURNED_AT:
            continue
        labels.remove("forbidden_attraction")
        labels.append("affair")
        from brain.relationships import ensure_relationship
        ob = ensure_relationship(o, c["id"])
        if "affair" not in ob.setdefault("labels", []):
            ob["labels"].append("affair")
        for who, other in ((c, o), (o, c)):
            who.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
                f"Something has started between you and {other.get('name')} -- an affair"
                + (f", behind {_first(p)}'s back" if who is c and p else "") + ".")
            try:
                from brain.memory import store_memory
                store_memory(who, f"{other.get('name')} and I crossed a line -- we're having an affair.", importance=0.85,
                             tags=["romance", "affair", "secret"], people=[other["id"]], tick=world.get("tick", 0),
                             source="internal")
            except Exception:                            # noqa: BLE001
                pass
        return o
    return None


def day(c, world):
    if (c.get("age") or 0) >= 18:
        press(c, world)
        tempt(c, world)
        progress(c, world)


def sweep(world, entry=None):
    for c in list((world.get("characters") or {}).values()):
        if c.get("alive") is False:
            continue
        try:
            day(c, world)
        except Exception as exc:                         # noqa: BLE001
            print(f"[relationship_strain] {c.get('id')}: {exc!r}")


from core import spread as _spread                         # everyone at a time of their own
_scheduler.register_daily(OWNER, _spread.daily(OWNER, day), at=0)
