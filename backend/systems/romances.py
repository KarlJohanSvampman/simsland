"""
systems/romances.py -- romantic relationships: one lasting record per couple, kept like a small company. The spec:
the "Romantic relationships" doc (claude.ai artifact 1bf771a4), agreed with the user 2026-12-11.

  world["romances"][id]   partners, stage, status (what the world sees), arrangement, the story (dated milestones),
                          intimacy (each time they have sex, as an occasion), children, per-partner private sides
                          (contentment by aspect, sexual fulfilment score, jealousy, secrets, what they call it,
                          commitment wish), expectations, issues, ideas, links to projects, the log.
  c["romance_ids"]        the romances a character is part of.

  stages      exploratory -> dating -> committed -> engaged -> married -> separated -> divorced; ended; widowed.
              Never deleted: getting back together restarts an ended/divorced one at dating, on the same record.
  affairs     every affair, booty call and one-night stand is a romance of its own ("cheats_on" the partners' romances),
              kept secret; each side records who knows.

Phase 1 (this module): the record and its stages, kept in step with the relationship labels (partner, spouse,
affair, ex) and the intimacy ladder; the story, written from events (first meeting, kiss, first time, together,
moved in, children, big fights, breakups, deaths) with a one-off backstory for couples who start married; each time
they have sex as an occasion (each one's reason, the kind, the place, both satisfactions) and from those the sexual
fulfilment score; contentment by aspect; affairs as their own records with who knows; the actions; prompt lines.
Later phases: the weekly review and honest talk, the model-written encounter, jealousy triggers, protection, STIs.
"""

from systems.states import mind
import random
import re
import uuid

from core import scheduler as _scheduler

OWNER = "romances"
SWEEP_S = 30
DAY = 86400
WEEK = 7 * DAY

STAGES = ("exploratory", "dating", "committed", "engaged", "married", "separated", "ended", "divorced", "widowed")
LIVE = ("exploratory", "dating", "committed", "engaged", "married", "separated")
STATUS = {"exploratory": "seeing each other", "dating": "dating", "committed": "partner", "engaged": "fiancé(e)",
          "married": "spouse", "separated": "spouse, separated", "ended": "ex", "divorced": "ex-spouse",
          "widowed": "widow(er)"}
ASPECTS = ("affection", "sex", "trust", "communication", "fairness", "fun", "commitment", "future")
REASONS = ("release", "closeness", "to_please", "making_up", "celebration", "thrill", "lapse", "duty")
WISHES = ("casual", "dating", "committed", "married", "married_with_children")
LOG_KEPT = 120
OCCASIONS_KEPT = 60
STORY_KEPT = 80
ADULT = 18
PARTNER = {"partner", "girlfriend", "boyfriend"}
SPOUSE = {"spouse", "married", "husband", "wife"}


# ── basics ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def all_romances(world):
    return world.setdefault("romances", {})


def get(world, rid):
    return all_romances(world).get(rid)


def _chars(world):
    return world.get("characters") or {}


def _tick(world):
    return world.get("tick", 0)


def _today(world):
    try:
        from systems import dated_plans as DP
        return DP.today_key(world)
    except Exception:                                     # noqa: BLE001
        return None


def _first(world, cid):
    c = _chars(world).get(cid) or {}
    return (c.get("name") or "someone").split(" ")[0]


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def _adult(c):
    return _age(c) >= ADULT


def _rel(c, oid):
    return (c.get("relationships") or {}).get(oid) or {}


def _labels(c, oid):
    return set(_rel(c, oid).get("labels") or [])


def _clamp(v, lo=0.0, hi=10.0):
    return max(lo, min(hi, v))


def other(r, cid):
    a, b = r["partners"]
    return b if cid == a else a


def log(world, r, text, by=None):
    r.setdefault("log", []).append({"tick": _tick(world), "date": _today(world), "by": by, "text": str(text)[:300]})
    del r["log"][:-LOG_KEPT]


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _remember(world, c, text, importance=0.5, people=None, tags=("romance",)):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=importance, tags=list(tags), people=people or [], tick=_tick(world),
                     source="internal")
    except Exception:                                     # noqa: BLE001
        pass


# ── the record ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _side(world, c, o):
    """One partner's private side, seeded from what they already feel."""
    rel = _rel(c, o["id"]) if o else {}
    traits = set((c.get("traits") or []) + (c.get("personality_traits") or []))
    warmth = float(rel.get("warmth", 50) or 50) / 10.0
    trust = float(rel.get("trust", 30) or 30)
    jealousy = 0.3 + (0.35 if "jealous" in traits else 0) + (0.25 if "possessive" in traits else 0) \
        - (0.15 if "secure" in traits or "easygoing" in traits else 0)
    wish = "married_with_children" if "family_oriented" in traits else \
        "casual" if "promiscuous" in traits or "commitment_phobic" in traits else "committed"
    return {
        "contentment": {a: 6.0 for a in ASPECTS} | {"affection": _clamp(warmth), "trust": _clamp(3 + trust / 15.0)},
        "fulfilment": 6.0, "fulfilment_parts": {}, "rating": {}, "jealousy": round(_clamp(jealousy, 0, 1), 2),
        "triggers": [], "secrets": [], "suspects": [], "calls_it": None, "wish": wish, "asked_for": [],
        "satisfaction_recent": [],
    }


def find(world, a_id, b_id, live_only=False):
    """Their romance (the latest one if they've had several)."""
    best = None
    for rid in (_chars(world).get(a_id) or {}).get("romance_ids") or []:
        r = get(world, rid)
        if r and set(r["partners"]) == {a_id, b_id} and (not live_only or r["stage"] in LIVE):
            if best is None or r.get("created_tick", 0) > best.get("created_tick", 0):
                best = r
    return best


KIN = {"parent", "child", "son", "daughter", "mother", "father", "sibling", "brother", "sister", "grandparent",
       "grandchild", "grandmother", "grandfather", "aunt", "uncle", "niece", "nephew", "cousin", "family"}


def _kin(a, b):
    for x, y in ((a, b), (b, a)):
        rel = _rel(x, y["id"])
        if set(rel.get("labels") or []) & KIN or (rel.get("kinship") and rel.get("kinship") not in ("spouse", "partner")):
            return True
    return b["id"] in (a.get("parent_ids") or []) or a["id"] in (b.get("parent_ids") or [])


def ensure(world, a, b, stage="exploratory", why=None, secret=False):
    """The romance between a and b, created if there's none (adults only, never kin)."""
    if not a or not b or a["id"] == b["id"] or not (_adult(a) and _adult(b)) or _kin(a, b):
        return None
    r = find(world, a["id"], b["id"])
    if r:
        return r
    rid = f"rom_{uuid.uuid4().hex[:8]}"
    r = {"id": rid, "partners": sorted([a["id"], b["id"]]), "names": {a["id"]: a.get("name"), b["id"]: b.get("name")},
         "stage": stage, "stage_since": _tick(world), "created_tick": _tick(world), "arrangement": "undefined",
         "secret": bool(secret), "cheats_on": [], "story": [], "occasions": [], "children": [], "issues": [],
         "expectations": [], "ideas": [], "projects": [], "reviews": [], "log": [], "proposal": None,
         "sides": {a["id"]: _side(world, a, b), b["id"]: _side(world, b, a)}}
    all_romances(world)[rid] = r
    for c in (a, b):
        ids = c.setdefault("romance_ids", [])
        if rid not in ids:
            ids.append(rid)
    log(world, r, f"the romance begins ({stage})" + (f": {why}" if why else ""))
    _first_met(world, r, a, b)
    _link_affair(world, r)
    return r


def _first_met(world, r, a, b):
    """When they first met: their first conversation on record -- unless they were already a couple when their record
    was made (live 2026-12-13: the Carters' "first met" was their first conversation in the sim, and no backstory
    was written), in which case it's part of their backstory, before the sim began."""
    if r["stage"] in ("committed", "engaged", "married", "separated") or \
            _labels(a, b["id"]) & (SPOUSE | PARTNER | {"fiance", "fiancee", "engaged"}):
        r["needs_backstory"] = True
        return
    first = None
    for e in a.get("conversation_log") or []:
        if b["id"] in (e.get("participants") or []) or b["id"] == e.get("with"):
            t = e.get("started_tick") or e.get("ended_tick")
            if t is not None and (first is None or t < first):
                first = t
    if first is not None:
        story(world, r, "first_met", "They first met and talked.", tick=first)


def set_stage(world, r, stage, why="", by=None, quiet=False):
    if r["stage"] == stage or stage not in STAGES:
        return False
    before = r["stage"]
    r["stage"], r["stage_since"] = stage, _tick(world)
    log(world, r, f"{before} -> {stage}" + (f": {why}" if why else ""), by=by)
    names = {"dating": "together_dating", "committed": "together", "engaged": "engaged", "married": "married",
             "separated": "separated", "ended": "broke_up", "divorced": "divorced", "widowed": "widowed"}
    if stage in names and not quiet:
        story(world, r, names[stage], why or stage)
    if stage in ("ended", "divorced", "widowed") and r.get("secret"):
        r["secret"] = False if stage == "widowed" else r["secret"]
    return True


def status_of(r):
    return STATUS.get(r["stage"], r["stage"])


# ── the story ───────────────────────────────────────────────────────────────────────────────────────────────────────

MILESTONE_WORDS = {
    "first_met": "first met", "first_noticed": "first noticed each other", "first_date": "first date",
    "first_kiss": "first kiss", "first_time": "first time together", "together": "became a couple",
    "together_dating": "started dating", "moved_in": "moved in together", "engaged": "got engaged",
    "married": "got married", "child": "had a child", "big_fight": "a big fight", "broke_up": "broke up",
    "back_together": "got back together", "separated": "separated", "divorced": "divorced",
    "widowed": "death parted them", "affair_found": "an affair came out", "walked_in_on": "were walked in on",
    "memorable": "a night to remember", "before_sim": "before the sim began",
}
ENDED = {"broke_up", "separated", "divorced"}
HAPPY = {"first_date", "first_kiss", "first_time", "together", "together_dating", "moved_in", "engaged", "married",
         "back_together", "memorable"}
ONCE = {"first_met", "first_noticed", "first_date", "first_kiss", "first_time", "moved_in", "engaged", "married"}


def story(world, r, kind, text, tick=None, feelings=None, once=None):
    if (kind in ONCE if once is None else once) and any(s["kind"] == kind for s in r["story"]):
        return None
    s = {"kind": kind, "tick": _tick(world) if tick is None else tick, "date": _today(world) if tick is None else None,
         "text": str(text)[:240]}
    if feelings:
        s["feelings"] = feelings
    r["story"].append(s)
    r["story"].sort(key=lambda x: x.get("tick") or 0)
    del r["story"][:-STORY_KEPT]
    if kind not in ("first_met",):
        for cid in r["partners"]:
            c = _chars(world).get(cid)
            if c and tick is None:
                _remember(world, c, f"With {_first(world, other(r, cid))}: {MILESTONE_WORDS.get(kind, kind)} -- {text}",
                          0.6 if kind in ONCE else 0.5, [other(r, cid)])
                from systems.meters import happened
                happened(c, world, "breakup" if kind in ENDED else "romance_milestone" if kind in HAPPY else kind,
                       MILESTONE_WORDS.get(kind, kind))
    return s


def story_lines(r, n=5):
    out = []
    for s in r["story"][-n:]:
        when = s.get("date") or ("before the sim began" if s.get("kind") == "before_sim" else "")
        out.append(f"{MILESTONE_WORDS.get(s['kind'], s['kind'])}{' (' + when + ')' if when else ''}: {s['text']}")
    return out


# ── keeping in step with the relationship labels ────────────────────────────────────────────────────────────────────

def _stage_from_labels(a, b):
    la, lb = _labels(a, b["id"]), _labels(b, a["id"])
    both = la | lb
    if both & SPOUSE:
        return "married"
    if "fiance" in both or "fiancee" in both or "engaged" in both:
        return "engaged"
    if both & PARTNER:
        return "committed"
    if "affair" in both:
        return "dating"
    return None


def sync(world):
    """Every pair the labels or the intimacy ladder say is romantic has a record at the right stage."""
    chars = _chars(world)
    seen = set()
    for a in chars.values():
        if not _adult(a) or a.get("is_workplace_npc"):
            continue
        for oid, rel in (a.get("relationships") or {}).items():
            b = chars.get(oid)
            if not b or (oid, a["id"]) in seen or not _adult(b) or b.get("is_workplace_npc"):
                continue
            seen.add((a["id"], oid))
            labels = set(rel.get("labels") or []) | _labels(b, a["id"])
            stage = _stage_from_labels(a, b)
            intimate = max(int(rel.get("intimacy_stage", 0) or 0), int(_rel(b, a["id"]).get("intimacy_stage", 0) or 0))
            r = find(world, a["id"], oid)
            if stage is None and intimate < 2 and not (r and r["stage"] in LIVE) and "ex" not in labels:
                continue
            if r is None:
                if stage is None and "ex" in labels:
                    r = ensure(world, a, b, "ended", "they're exes")
                else:
                    r = ensure(world, a, b, stage or "exploratory", secret="affair" in labels)
                if r is None:
                    continue
            if r["stage"] in ("ended", "divorced", "widowed"):
                if stage in ("committed", "married") and r["stage"] != "widowed":
                    set_stage(world, r, stage, "back together")
                    story(world, r, "back_together", "They got back together.")
                continue
            if stage and STAGES.index(stage) > STAGES.index(r["stage"]) and r["stage"] in LIVE[:5]:
                set_stage(world, r, stage, "as everyone knows them now")
            if "affair" in labels:
                r["secret"] = True
            if stage is None and "ex" in labels and r["stage"] in LIVE:
                set_stage(world, r, "divorced" if r["stage"] in ("married", "separated") else "ended", "they split up")
            _sync_household(world, r, a, b)
    for r in all_romances(world).values():
        if r["stage"] in LIVE:
            for cid in r["partners"]:
                c = chars.get(cid)
                if c is not None and c.get("alive") is False:
                    set_stage(world, r, "widowed", f"{_first(world, cid)} died")
                    break


def _sync_household(world, r, a, b):
    same = a.get("household_id") and a.get("household_id") == b.get("household_id")
    if same and not any(s["kind"] == "moved_in" for s in r["story"]) and not r.get("needs_backstory") \
            and not r.get("_backstory_asked"):
        story(world, r, "moved_in", "They moved in together.")
    if r["stage"] == "married" and not same and any(s["kind"] == "moved_in" for s in r["story"]):
        set_stage(world, r, "separated", "they don't live together any more")
    if r["stage"] == "separated" and same:
        set_stage(world, r, "married", "back under one roof")
    # children of both
    for k in _chars(world).values():
        ps = set(k.get("parent_ids") or [])
        if set(r["partners"]) <= ps and k["id"] not in r["children"]:
            r["children"].append(k["id"])
            if not r.get("needs_backstory") and _age(k) < 1:
                story(world, r, "child", f"{k.get('name', 'A baby')} was born.", once=False)


def _link_affair(world, r):
    """An affair: which committed romances it cheats on; the cheater's secret on the betrayed side."""
    chars = _chars(world)
    for cid in r["partners"]:
        c = chars.get(cid) or {}
        for rid in c.get("romance_ids") or []:
            o = get(world, rid)
            if not o or o["id"] == r["id"] or o["stage"] not in ("committed", "engaged", "married", "separated"):
                continue
            if o.get("arrangement") == "open":
                continue
            if o["id"] not in r["cheats_on"]:
                r["cheats_on"].append(o["id"])
                r["secret"] = True
                sec = {"romance_id": r["id"], "with": other(r, cid), "since_tick": _tick(world), "partner_knows": "no"}
                side = o["sides"].get(cid)
                if side is not None and not any(s.get("romance_id") == r["id"] for s in side["secrets"]):
                    side["secrets"].append(sec)


def affairs_of(world, r, cid):
    """The secrets on cid's side of r: their affairs, with who knows."""
    return list((r["sides"].get(cid) or {}).get("secrets") or [])


def found_out(world, r, cheater_id, how="found out"):
    """The betrayed partner learns of an affair: a milestone, a big trust drop, an issue."""
    side = r["sides"].get(cheater_id) or {}
    victim = other(r, cheater_id)
    vs = r["sides"].get(victim) or {}
    hit = False
    for s in side.get("secrets") or []:
        if s.get("partner_knows") in ("no", "suspects"):
            s["partner_knows"] = "told" if how == "told" else "found_out"
            hit = True
            with_name = _first(world, s.get("with"))
            story(world, r, "affair_found", f"{_first(world, victim)} learned about {_first(world, cheater_id)} and "
                                            f"{with_name} ({how}).", once=False)
            vs.setdefault("contentment", {})["trust"] = _clamp(vs["contentment"].get("trust", 5) - (3 if how == "told" else 4.5))
            add_issue(world, r, victim, f"{_first(world, cheater_id)}'s affair with {with_name}")
            aff = get(world, s.get("romance_id"))
            if aff:
                aff["secret"] = False
                aff.setdefault("known_by", []).append(victim)
    return hit


# ── issues, expectations ────────────────────────────────────────────────────────────────────────────────────────────

def add_issue(world, r, by, what):
    if any(i["what"] == what and not i.get("resolved") for i in r["issues"]):
        return None
    i = {"what": str(what)[:160], "by": by, "tick": _tick(world), "talked_through": False, "resolved": False}
    r["issues"].append(i)
    del r["issues"][:-20]
    log(world, r, f"issue: {i['what']}", by=by)
    return i


def add_expectation(world, r, of, by, what):
    e = {"of": of, "by": by, "what": str(what)[:160], "tick": _tick(world), "kept": 0, "broken": 0}
    r["expectations"].append(e)
    del r["expectations"][:-20]
    log(world, r, f"{_first(world, by)} expects of {_first(world, of)}: {e['what']}", by=by)
    return e


# ── touch, sex: the hooks ───────────────────────────────────────────────────────────────────────────────────────────

ROMANTIC_TOUCH = {"kiss_peck": 2, "kiss_deep": 3, "cuddle": 3, "hug_long": 2, "make_out": 3}


def on_touch(world, a, b, template_id):
    """systems/intimacy.py::_execute_touch: a kiss or a cuddle."""
    level = ROMANTIC_TOUCH.get(template_id)
    if not level or not (_adult(a) and _adult(b)):
        return
    r = ensure(world, a, b, "exploratory", "a kiss")
    if not r:
        return
    if template_id.startswith("kiss"):
        story(world, r, "first_kiss", f"{_first(world, a['id'])} kissed {_first(world, b['id'])}.")
    for x, y in ((a, b), (b, a)):
        _seen_with_someone_else(world, x, y, template_id)
    for cid in r["partners"]:
        side = r["sides"][cid]
        side["contentment"]["affection"] = _clamp(side["contentment"]["affection"] + 0.15)


def _seen_with_someone_else(world, x, y, what):
    """x kissed / cuddled y; a partner of x's who's in the room sees it: jealousy, a trigger learned, trust down, an
    issue -- and, unless the arrangement is open, the affair is out."""
    for rid in x.get("romance_ids") or []:
        rr = get(world, rid)
        if not rr or rr["stage"] not in ("committed", "engaged", "married", "separated") or y["id"] in rr["partners"]:
            continue
        pid = other(rr, x["id"])
        p = _chars(world).get(pid)
        if not p or not p.get("room_id") or p.get("room_id") != x.get("room_id") or p.get("off_grid"):
            continue
        side = rr["sides"][pid]
        side["jealousy_now"] = round(min(1.0, side.get("jealousy_now", 0) + 0.3 + 0.5 * side.get("jealousy", 0.3)), 2)
        trig = f"{_first(world, y['id'])}"
        if trig not in side["triggers"]:
            side["triggers"].append(trig)
            del side["triggers"][:-8]
        if rr.get("arrangement") == "open":
            log(world, rr, f"{_first(world, pid)} saw {_first(world, x['id'])} with {_first(world, y['id'])} (they're open)")
            continue
        side["contentment"]["trust"] = _clamp(side["contentment"]["trust"] - 2.5)
        add_issue(world, rr, pid, f"saw {_first(world, x['id'])} {what.replace('_', ' ')} {_first(world, y['id'])}")
        found_out(world, rr, x["id"], how="saw it")
        _tell(p, f"You just saw {x.get('name')} {what.replace('_', ' ')} {y.get('name')}.")
        try:
            from brain.cognition_scheduler import wake_character
            wake_character(p, world, "heard_notable",
                           {"line": f"You just saw {x.get('name')} {what.replace('_', ' ')} {y.get('name')} -- your {status_of(rr)}."})
        except Exception:                                 # noqa: BLE001
            pass


def _reason(world, r, c, o, initiator, place):
    """Why c is doing this, this time."""
    try:
        from systems.libido import tension, release_share
        t, share = tension(c), release_share(c)
    except Exception:                                     # noqa: BLE001
        t, share = 0.5, 0.3
    side = r["sides"].get(c["id"]) or {}
    aff = (side.get("contentment") or {}).get("affection", 6)
    recent_fight = any(s["kind"] == "big_fight" and _tick(world) - (s.get("tick") or 0) < 12 * 3600 for s in r["story"])
    if r.get("cheats_on") or (r["stage"] == "exploratory" and _tick(world) - r["created_tick"] < DAY and
                              (c.get("intoxication", 0) or 0) > 0.4):
        return "lapse" if (c.get("intoxication", 0) or 0) > 0.3 or r.get("cheats_on") and random.random() < 0.3 else "thrill"
    if place and place not in ("bedroom", "bed", "somewhere", "master_bedroom", "guest_bedroom"):
        if random.random() < 0.6:                         # the kitchen counter, the garden...
            return "thrill"
    if recent_fight:
        return "making_up"
    if c["id"] != initiator and t < 0.35:
        return "duty" if (side.get("contentment") or {}).get("affection", 6) < 4 else "to_please"
    if share >= 0.5 or t >= 0.8:
        return "release"
    if aff >= 6:
        return "closeness"
    return "release"


def _place(world, c):
    try:
        from systems.privacy import room_kind
        return room_kind(c.get("room_id") or "") or "somewhere"
    except Exception:                                     # noqa: BLE001
        return "somewhere"


def on_sex_started(world, a, b, sess=None):
    """systems/intercourse_session.py: a scene between a and b has begun."""
    if not (_adult(a) and _adult(b)):
        return None
    r = ensure(world, a, b, "exploratory", "they slept together")
    if not r:
        return None
    story(world, r, "first_time", f"{_first(world, a['id'])} and {_first(world, b['id'])} slept together for the first "
                                  f"time ({_place(world, a).replace('_', ' ')}).")
    if sess is None:
        sess = (world.get("intercourse_sessions") or {}).get(a.get("active_intercourse_session_id")) or {}
    sess["protection"] = protection_for(world, r, a, b)
    if sess["protection"] == "condom":                    # a real one, if there's one at hand (systems/condoms.py)
        from systems import condoms
        owner = condoms.take_one(world, a, b)
        if owner:
            sess["condom_owner"] = owner["id"]
        else:
            sess["protection"] = "none"
            sess["no_condom"] = True
            condoms.note_out(world, a, b)
            log(world, r, "they'd have used a condom, but there wasn't one")
    return r


CAUTIOUS = {"responsible", "cautious", "careful", "conscientious", "anxious"}
CARELESS = {"impulsive", "reckless", "low_self_control", "hedonistic", "thrill_seeker"}


def _traits(c):
    return set((c.get("traits") or []) + (c.get("personality_traits") or []))


def protection_for(world, r, a, b):
    """This time: "pill" (on the record once they use it), "condom", or "none" -- from how cautious they are, how well
    they know each other, whether they're trying for a child, and the heat of the moment. Replaces pregnancy.py's
    stand-in (anyone "responsible" always used something)."""
    if r.get("trying_for_child"):
        return "none"
    if "pill" in (r.get("protection_methods") or []):
        return "pill"
    cautious = bool((_traits(a) | _traits(b)) & CAUTIOUS)
    careless = bool((_traits(a) | _traits(b)) & CARELESS)
    new = r["stage"] in ("exploratory", "dating") or r.get("cheats_on")
    p = (0.75 if new else 0.35) + (0.2 if cautious else 0) - (0.25 if careless else 0)
    drunk = max(float((a.get("intoxication_state") or {}).get("alcohol_level", 0) or 0),
                float((b.get("intoxication_state") or {}).get("alcohol_level", 0) or 0))
    p -= 0.4 * drunk
    if r["stage"] in ("committed", "engaged", "married") and cautious and random.random() < 0.5:
        r.setdefault("protection_methods", []).append("pill")      # a steady couple settles on the pill
        log(world, r, "they use the pill now")
        return "pill"
    return "condom" if random.random() < max(0.05, min(0.95, p)) else "none"


def current_protection(world, x, y):
    """pregnancy.py: the protection of the scene x and y are in now (None when they aren't in one)."""
    sid = x.get("active_intercourse_session_id")
    sess = (world.get("intercourse_sessions") or {}).get(sid) or {}
    if set(sess.get("participants") or []) == {x.get("id"), y.get("id")}:
        return sess.get("protection") or "none"
    return None


def record_occasion(world, sess, aborted=False):
    """systems/intercourse_session.py::_end_session: one time they had sex, as an occasion on the record."""
    chars = _chars(world)
    ids = list(sess.get("participants") or [])
    if len(ids) != 2 or not all(i in chars for i in ids):
        return None
    a, b = chars[ids[0]], chars[ids[1]]
    r = ensure(world, a, b, "exploratory", "they slept together")
    if not r:
        return None
    initiator = sess.get("initiator") or ids[0]
    place = _place(world, a)
    minutes = max(1, int((_tick(world) - (sess.get("play_from") or sess.get("started_tick") or _tick(world))) / 60))
    acts = [x for v in (sess.get("acts_performed_on") or {}).values() for x in v]
    defs = (world.get("definitions") or {}).get("sexual_acts") or {}
    kinky = sum(1 for x in acts if (defs.get(x) or {}).get("kinky") or "spank" in x or x in ("bondage", "roleplay"))
    pace = "quickie" if minutes <= 12 else "slow" if minutes >= 40 or sess.get("round", 1) > 1 else "ordinary"
    fq = float(sess.get("foreplay_quality", 0.5) or 0.5)
    tenderness = round(_clamp(3 + 5 * fq + (2 if not aborted else 0), 0, 10), 1)
    occ = {"tick": _tick(world), "date": _today(world), "minutes": minutes, "initiator": initiator, "place": place,
           "pace": pace, "tenderness": tenderness, "kinkiness": min(5, kinky), "rounds": sess.get("round", 1),
           "aborted": bool(aborted), "reasons": {}, "finished": {}, "satisfaction": {},
           "protection": sess.get("protection") or "none"}
    enc = sess.get("encounter") or {}
    if sess.get("mode") == "encounter":
        occ["place"] = sess.get("place") or place
        occ["pace"] = occ["pace"] if enc.get("minutes") else (sess.get("pace") or occ["pace"])
        if sess.get("interrupted_by"):
            occ["interrupted_by"] = sess["interrupted_by"]
        if enc.get("accounts"):
            occ["accounts"] = enc["accounts"]
    for c, o in ((a, b), (b, a)):
        occ["reasons"][c["id"]] = (sess.get("reasons") or {}).get(c["id"]) or _reason(world, r, c, o, initiator, place)
        occ["finished"][c["id"]] = bool((sess.get("climaxed") or {}).get(c["id"])) or \
            float((sess.get("orgasm") or {}).get(c["id"], 0) or 0) >= 100
    for c, o in ((a, b), (b, a)):
        occ["satisfaction"][c["id"]] = _satisfaction(occ, c["id"], o["id"])
    for c in (a, b):                                      # the written account's own satisfaction, when it gave one
        v = (enc.get("satisfaction") or {}).get(c["id"])
        if v is not None and not aborted:
            occ["satisfaction"][c["id"]] = round(_clamp(float(v)), 1)
    if enc.get("kinkiness") is not None:
        occ["kinkiness"] = int(enc["kinkiness"])
    if not aborted:
        try:
            from systems import romance_intimacy as RI
            RI.judge(world, r, occ, enc)
        except Exception as exc:                          # noqa: BLE001
            print(f"[romances] judge: {exc!r}")
    given = set((enc.get("satisfaction") or {}).keys()) if not aborted else set()
    for c, o in ((a, b), (b, a)):                         # "to please": pleased if the other was (unless written)
        if occ["reasons"][c["id"]] == "to_please" and c["id"] not in given:
            occ["satisfaction"][c["id"]] = round(_clamp(occ["satisfaction"][o["id"]]), 1)
    r["occasions"].append(occ)
    del r["occasions"][:-OCCASIONS_KEPT]
    for cid in ids:
        side = r["sides"][cid]
        side["satisfaction_recent"] = (side.get("satisfaction_recent") or [])[-9:] + [occ["satisfaction"][cid]]
        _fulfilment(world, r, cid)
        side["contentment"]["sex"] = round(_clamp(0.7 * side["contentment"]["sex"] + 0.3 * side["fulfilment"]), 2)
        if occ["tenderness"] >= 7:
            side["contentment"]["affection"] = _clamp(side["contentment"]["affection"] + 0.2)
    if not aborted and min(occ["satisfaction"].values()) >= 8.5 and random.random() < 0.3:
        story(world, r, "memorable", f"A night to remember ({place.replace('_', ' ')}).", once=False)
    log(world, r, f"slept together: {pace}, {minutes} min, {place}; "
                  + "; ".join(f"{_first(world, x)} {occ['reasons'][x]} {occ['satisfaction'][x]:.0f}/10" for x in ids))
    return occ


def _satisfaction(occ, cid, oid):
    reason = occ["reasons"][cid]
    fin = occ["finished"][cid]
    if occ["aborted"]:
        return 2.0
    base = {"release": 8.5 if fin else 3.0,
            "closeness": 4 + 0.5 * occ["tenderness"] + (1 if fin else 0),
            "to_please": 6.0, "making_up": 5 + 0.3 * occ["tenderness"] + (1 if fin else 0),
            "celebration": 6 + (2 if fin else 0), "thrill": 6 + min(2, occ["kinkiness"]) + (1 if fin else 0),
            "lapse": 4 + (2 if fin else 0), "duty": 3.0}.get(reason, 5.0)
    return round(_clamp(base + random.uniform(-0.8, 0.8)), 1)


def note_refusal(world, asker, refuser):
    """sexual_release.py / intimacy.py: one turned the other down."""
    r = find(world, asker["id"], refuser["id"], live_only=True)
    if not r:
        return
    r.setdefault("refusals", []).append({"tick": _tick(world), "by": refuser["id"]})
    del r["refusals"][:-30]
    _fulfilment(world, r, asker["id"])


def _desired_per_week(c):
    try:
        lib = float(((c.get("libido_state") or {}).get("baseline")) or (c.get("attraction_profile") or {}).get("libido") or 0.5)
    except (TypeError, ValueError):
        lib = 0.5
    return 1.0 + 4.0 * lib


def _fulfilment(world, r, cid):
    """How well the other meets cid's expectations as a sexual partner (0-10), from five parts."""
    c = _chars(world).get(cid) or {}
    oid = other(r, cid)
    side = r["sides"][cid]
    now = _tick(world)
    recent = [o for o in r["occasions"] if now - o["tick"] < 2 * WEEK and not o.get("aborted")]
    weeks = min(2.0, (now - r.get("created_tick", now)) / WEEK)
    want = _desired_per_week(c) * weeks
    # only the time on record counts: a couple whose record is a day old hasn't "never" had sex (live 2026-12-13:
    # everyone started at 3.9/10)
    how_often = 6.0 if want < 1.0 and not recent else _clamp(10 * min(1.0, len(recent) / max(0.5, want)))
    started_by_other = sum(1 for o in recent if o["initiator"] == oid)
    refused_me = sum(1 for x in r.get("refusals") or [] if x["by"] == oid and now - x["tick"] < 2 * WEEK)
    who_starts = _clamp(5 + 2 * started_by_other - 1.5 * refused_me)
    sats = side.get("satisfaction_recent") or []
    satisfaction = sum(sats[-5:]) / len(sats[-5:]) if sats else 6.0
    prefs = c.get("sexual_preferences") or {}
    liked = set(prefs.get("positions_liked") or []) | set(prefs.get("kinks") or [])
    ex = ((prefs.get("partner_experience") or {}).get(oid) or {})
    tried = set(ex.get("tried") or []) if isinstance(ex, dict) else set()
    what_they_do = _clamp(4 + 6 * (len(liked & tried) / len(liked)) if liked else 6)
    closeness = (side.get("contentment") or {}).get("affection", 6)
    traits = set((c.get("traits") or []) + (c.get("personality_traits") or []))
    w = {"how_often": 1.0, "who_starts": 0.6, "what_they_do": 0.6, "satisfaction": 1.2,
         "closeness": 1.4 if traits & {"romantic", "demisexual"} else 0.7}
    parts = {"how_often": how_often, "who_starts": who_starts, "what_they_do": what_they_do,
             "satisfaction": satisfaction, "closeness": closeness}
    side["fulfilment_parts"] = {k: round(v, 1) for k, v in parts.items()}
    side["fulfilment"] = round(sum(parts[k] * w[k] for k in w) / sum(w.values()), 2)
    return side["fulfilment"]


def contentment(r, cid):
    side = r["sides"].get(cid) or {}
    cs = side.get("contentment") or {}
    return round(sum(cs.get(a, 5) for a in ASPECTS) / len(ASPECTS), 2)


# ── fights, births, deaths ──────────────────────────────────────────────────────────────────────────────────────────

BIG_FIGHT_STAGES = ("hostile_confrontation", "threatening_behaviour", "physical_intimidation", "physical_aggression",
                    "physical_fight")


def on_conflict_escalated(data, world):
    data = data or {}
    if data.get("stage") not in BIG_FIGHT_STAGES:
        return
    ps = [p for p in data.get("parties") or [] if p in _chars(world)]
    if len(ps) != 2:
        return
    r = find(world, ps[0], ps[1], live_only=True)
    if not r:
        return
    if any(s["kind"] == "big_fight" and _tick(world) - (s.get("tick") or 0) < 6 * 3600 for s in r["story"]):
        return
    story(world, r, "big_fight", f"A big fight ({data['stage'].replace('_', ' ')}).", once=False)
    for cid in ps:
        cs = r["sides"][cid]["contentment"]
        cs["communication"] = _clamp(cs["communication"] - 0.8)
        cs["affection"] = _clamp(cs["affection"] - 0.5)


def day(r, world):
    """Fulfilment drifts with time; a little affection for couples who live together and get on. Once a day, each romance at a
    time of its own (core/spread.py): it can end in "we need to talk"."""
    from systems import romance_intimacy as RI
    if r["stage"] not in LIVE:
        return
    for cid in r["partners"]:
        if cid in _chars(world):
            _fulfilment(world, r, cid)
    try:
        RI.daily(world, r)
    except Exception as exc:                              # noqa: BLE001
        print(f"[romances] intimacy daily: {exc!r}")
    for cid in r["partners"]:                             # the romance's pull on release vs closeness (libido.py)
        c = _chars(world).get(cid)
        if c and isinstance(c.get("libido_state"), dict):
            c["libido_state"]["romance_tilt"] = RI.release_tilt(c, world)


def daily(world, entry=None):
    for r in list(all_romances(world).values()):
        day(r, world)


def sweep(world, entry=None):
    _repair(world)
    try:
        sync(world)
    except Exception as exc:                              # noqa: BLE001
        print(f"[romances] sync: {exc!r}")
    for r in list(all_romances(world).values()):
        if r.get("needs_backstory") and not r.get("_backstory_asked"):
            _ask_backstory(world, r)
        _take_backstory(world, r)
        if r["stage"] in LIVE:
            if _review_due(world, r):
                _start_review(world, r)
            _take_review(world, r)
            _check_talk(world, r)
            for cid in r["partners"]:                     # fresh jealousy cools over a few hours
                side = r["sides"].get(cid) or {}
                if side.get("jealousy_now"):
                    side["jealousy_now"] = round(max(0.0, side["jealousy_now"] - 0.002 * SWEEP_S / 30), 3)


def _repair(world):
    """Records made before the 2026-12-13 fix: a couple already together then gets its backstory after all, in place
    of the "first met" / "moved in" lines dated in the sim."""
    if world.get("_romances_repaired"):
        return
    world["_romances_repaired"] = True
    for r in all_romances(world).values():
        if r["stage"] in ("committed", "engaged", "married", "separated") and not r.get("_backstory_asked") \
                and not any(s["kind"] == "before_sim" for s in r["story"]) and r["created_tick"] >= _tick(world) - 3 * DAY:
            r["story"] = [s for s in r["story"] if s["kind"] not in ("first_met", "moved_in")]
            r["needs_backstory"] = True
        for cid in r["partners"]:
            if cid in _chars(world):
                _fulfilment(world, r, cid)


# ── the weekly review and the honest talk ───────────────────────────────────────────────────────────────────────────

REVIEW_EVERY = WEEK
FIRST_REVIEW_AFTER = 3 * DAY
TALK_WINDOW = 3 * DAY
REVIEW_STAGES = ("dating", "committed", "engaged", "married", "separated")


def _rkey(r, cid):
    return f"romance:review:{r['id']}:{cid}"


def _review_due(world, r):
    if r["stage"] not in REVIEW_STAGES or r.get("_review_pending"):
        return False
    last = r.get("last_review_tick")
    due = (last + REVIEW_EVERY) if last else (r["created_tick"] + FIRST_REVIEW_AFTER)
    return _tick(world) >= due and all(cid in _chars(world) and _chars(world)[cid].get("alive") is not False
                                       for cid in r["partners"])


def _review_req(world, r, cid):
    c = _chars(world)[cid]
    oid = other(r, cid)
    side = r["sides"][cid]
    since = r.get("last_review_tick") or r["created_tick"]
    week = [e["text"] for e in r["log"] if e["tick"] >= since][-20:]
    occ = [o for o in r["occasions"] if o["tick"] >= since]
    asked = [q for q in (r.get("questions") or {}).get(oid, [])][-2:]
    return {"name": c.get("name"), "age": int(_age(c)), "partner": (r.get("names") or {}).get(oid) or _first(world, oid),
            "stage": r["stage"], "arrangement": r.get("arrangement"), "traits": sorted(_traits(c))[:12],
            "week": week, "sex": _occasion_summary(world, r, cid) if occ or r["occasions"] else "No sex recorded.",
            "fulfilment": side.get("fulfilment"), "fulfilment_parts": side.get("fulfilment_parts"),
            "contentment": side.get("contentment"), "issues": [i["what"] for i in r["issues"] if not i.get("resolved")][:6],
            "secrets": [f"seeing {_first(world, s['with'])}" for s in side.get("secrets") or []
                        if s.get("partner_knows") in ("no", "suspects")],
            "jealous_of": side.get("triggers")[-3:], "asked_by_partner": asked, "story": story_lines(r, 4)}


def _start_review(world, r):
    r["_review_pending"] = True
    r["_review_started"] = _tick(world)
    try:
        from systems import bg_llm
        from llm.romances import review
        for cid in r["partners"]:
            bg_llm.submit(_rkey(r, cid), review, _review_req(world, r, cid))
    except Exception as exc:                              # noqa: BLE001
        print(f"[romances] review: {exc!r}")
        _finish_review(world, r, {})


def _take_review(world, r):
    if not r.get("_review_pending"):
        return
    got = r.setdefault("_review_got", {})
    try:
        from systems import bg_llm
        for cid in r["partners"]:
            if cid in got:
                continue
            ready, res = bg_llm.take(_rkey(r, cid))
            if ready or bg_llm.lost(_rkey(r, cid)):       # lost in a restart: that side reviews from the numbers
                got[cid] = res or {}
    except Exception:                                     # noqa: BLE001
        got = {cid: got.get(cid, {}) for cid in r["partners"]}
    if len(got) == 2 or _tick(world) - r.get("_review_started", 0) > DAY:
        _finish_review(world, r, got)


def _plain_review(world, r, cid):
    """Without the model: the numbers from events, and the lowest aspect raised if it's low."""
    side = r["sides"][cid]
    cs = side["contentment"]
    worst = min(ASPECTS, key=lambda a: cs.get(a, 6))
    return {"ratings": {}, "raise": [f"I'm not happy about our {worst}"] if cs.get(worst, 6) < 4 else [],
            "keep_quiet": [], "question": None, "willing": cs.get(worst, 6) < 5, "feeling": None}


def _finish_review(world, r, got):
    r.pop("_review_pending", None)
    r.pop("_review_got", None)
    r["last_review_tick"] = _tick(world)
    entry = {"tick": _tick(world), "date": _today(world), "by": {}}
    for cid in r["partners"]:
        res = got.get(cid) or _plain_review(world, r, cid)
        side = r["sides"][cid]
        for a, (score, why) in (res.get("ratings") or {}).items():
            if a in ASPECTS:
                side["contentment"][a] = round(_clamp(0.5 * side["contentment"].get(a, 6) + 0.5 * float(score)), 2)
                side.setdefault("why", {})[a] = why
        if res.get("rating_of_them"):
            side["rating"] = res["rating_of_them"]
        for x in res.get("raise") or []:
            add_issue(world, r, cid, x)
        if res.get("question"):
            r.setdefault("questions", {}).setdefault(cid, []).append(res["question"])
            r["questions"][cid] = r["questions"][cid][-4:]
        entry["by"][cid] = {"overall": contentment(r, cid), "feeling": res.get("feeling"), "raise": res.get("raise") or [],
                            "keep_quiet": res.get("keep_quiet") or [], "question": res.get("question"),
                            "willing": bool(res.get("willing"))}
        c = _chars(world).get(cid)
        if c and res.get("feeling"):
            _remember(world, c, f"Thinking about me and {_first(world, other(r, cid))} this week: {res['feeling']}", 0.45,
                      [other(r, cid)])
    r["reviews"].append(entry)
    del r["reviews"][:-12]
    log(world, r, "weekly review: " + "; ".join(f"{_first(world, x)} {v['overall']:.1f}/10" for x, v in entry["by"].items()))
    # the honest talk: when both are willing and neither is too angry to talk
    willing = [cid for cid, v in entry["by"].items() if v["willing"]]
    angry = any(mind(_chars(world).get(cid) or {}) == "furious" for cid in r["partners"])
    if len(willing) == 2 and not angry:
        r["talk"] = {"since": _tick(world), "done": False}
        for cid in r["partners"]:
            v = entry["by"][cid]
            oid = other(r, cid)
            bits = v["raise"][:3]
            q = (r.get("questions") or {}).get(oid, [])[-1:] if (r.get("questions") or {}).get(oid) else []
            reason = ("an honest talk about how things are between you"
                      + (f": you want to bring up {'; '.join(bits)}" if bits else "")
                      + (f"; and ask: {v['question']}" if v.get("question") else "")
                      + (f". They want to know: {q[0]}" if q else ""))
            try:
                from systems.conversation_motivation import raise_intention
                raise_intention(_chars(world)[cid], world, "relationship_talk", oid, 0.75, reason,
                                subject="how we're doing")
            except Exception as exc:                      # noqa: BLE001
                print(f"[romances] talk intention: {exc!r}")
    elif len(willing) == 1:
        cid = willing[0]
        add_issue(world, r, cid, f"wants to talk about us; {_first(world, other(r, cid))} doesn't")


_AGREE = re.compile(r"\b(let'?s|we (could|should|can)|how about|agreed?|deal|okay|ok|promise|from now on)\b", re.I)


def _agreed_in_talk(world, r, conv):
    """What they agreed about their sex life in the talk: helpers and set times onto the intimacy agreement
    (systems/romance_intimacy.py), and as an expectation of both."""
    from systems import romance_intimacy as RI
    lines = conv.get("lines") or []
    for i, ln in enumerate(lines):
        text = str(ln.get("text") if isinstance(ln, dict) else ln)
        nxt = str((lines[i + 1].get("text") if isinstance(lines[i + 1], dict) else lines[i + 1]) if i + 1 < len(lines) else "")
        if _AGREE.search(text) and (re.search(r"\b(yes|yeah|ok|okay|sure|deal|agreed|let's)\b", nxt, re.I) or _AGREE.search(nxt)):
            if RI.note_agreed(world, r, text):
                for cid in r["partners"]:
                    add_expectation(world, r, cid, other(r, cid), text[:140])


def _check_talk(world, r):
    """Did they have the honest talk (a real conversation, in person, after the review)? Issues raised get marked talked
    through, communication goes up; three days without it, it counts against them."""
    t = r.get("talk")
    if not t or t.get("done"):
        return
    a = _chars(world).get(r["partners"][0]) or {}
    oid = r["partners"][1]
    for e in reversed(a.get("conversation_log") or []):
        if (e.get("ended_tick") or 0) < t["since"]:
            break
        if oid in (e.get("participants") or []) and (e.get("medium") or "in_person") == "in_person" \
                and len(e.get("lines") or []) >= 6:
            t["done"] = True
            t["conv_id"] = e.get("id")
            for i in r["issues"]:
                if not i.get("resolved") and i["tick"] >= t["since"] - 60:
                    i["talked_through"] = True
            for cid in r["partners"]:
                cs = r["sides"][cid]["contentment"]
                cs["communication"] = _clamp(cs["communication"] + 0.8)
            log(world, r, "they had their honest talk")
            _agreed_in_talk(world, r, e)
            return
    if _tick(world) - t["since"] > TALK_WINDOW:
        t["done"] = True
        t["missed"] = True
        for cid in r["partners"]:
            cs = r["sides"][cid]["contentment"]
            cs["communication"] = _clamp(cs["communication"] - 0.5)
        log(world, r, "the honest talk never happened")


# ── the backstory of a couple who started out together ─────────────────────────────────────────────────────────────

def _bkey(r):
    return f"romance:backstory:{r['id']}"


def _ask_backstory(world, r):
    r["_backstory_asked"] = True
    a, b = (_chars(world).get(x) or {} for x in r["partners"])
    kids = [((_chars(world).get(k) or {}).get("name"), int(_age(_chars(world).get(k) or {}))) for k in r["children"]]
    req = {"a": {"name": a.get("name"), "age": int(_age(a)), "job": (a.get("job") or {}).get("title") if isinstance(a.get("job"), dict) else a.get("job")},
           "b": {"name": b.get("name"), "age": int(_age(b)), "job": (b.get("job") or {}).get("title") if isinstance(b.get("job"), dict) else b.get("job")},
           "stage": r["stage"], "children": kids, "today": _today(world)}
    try:
        from systems import bg_llm
        from llm.romances import backstory
        bg_llm.submit(_bkey(r), backstory, req)
    except Exception as exc:                              # noqa: BLE001
        print(f"[romances] backstory: {exc!r}")
        _plain_backstory(world, r)


def _take_backstory(world, r):
    if not r.get("_backstory_asked") or not r.get("needs_backstory"):
        return
    try:
        from systems import bg_llm
        ready, res = bg_llm.take(_bkey(r))
        if not ready and bg_llm.lost(_bkey(r)):
            # asked before a restart: the answer will never come (live 2026-12-15: both married couples' backstories
            # pending for 31 sim hours) -- ask again, once; then the plain one
            if not r.get("_backstory_retried"):
                r["_backstory_retried"] = True
                r.pop("_backstory_asked", None)
                return
            ready, res = True, None
    except Exception:                                     # noqa: BLE001
        ready, res = True, None
    if not ready:
        return
    r["needs_backstory"] = False
    if not res:
        _plain_backstory(world, r)
        return
    for m in res.get("milestones") or []:
        story(world, r, m["kind"], m["text"], tick=r["created_tick"] - 1, once=True)
        r["story"][-1]["date"] = m.get("when")
    for cid in r["partners"]:
        c = _chars(world).get(cid)
        if c and res.get("summary"):
            _remember(world, c, f"How {_first(world, other(r, cid))} and I got together: {res['summary']}", 0.6,
                      [other(r, cid)])
    _lived_together_before(world, r)
    log(world, r, "their story before the sim began: " + (res.get("summary") or ""))


def _plain_backstory(world, r):
    r["needs_backstory"] = False
    story(world, r, "before_sim", "They were together before the sim began.", tick=r["created_tick"] - 1)
    _lived_together_before(world, r)


def _lived_together_before(world, r):
    a, b = (_chars(world).get(x) or {} for x in r["partners"])
    if a.get("household_id") and a.get("household_id") == b.get("household_id") \
            and not any(s["kind"] == "moved_in" for s in r["story"]):
        story(world, r, "moved_in", "They already lived together when the sim began.", tick=r["created_tick"] - 1)


# ── actions ─────────────────────────────────────────────────────────────────────────────────────────────────────────

ACTIONS = ("ask_out", "answer_romance", "define_relationship", "propose_marriage", "ask_for_commitment",
           "confess_affair", "file_for_divorce", "get_back_together", "end_fling")


def _pending(world, r, kind, by, what):
    r["pending"] = {"kind": kind, "by": by, "what": str(what)[:200], "tick": _tick(world)}
    o = _chars(world).get(other(r, by))
    if o:
        _tell(o, f"{_first(world, by)} {what} (answer_romance yes or no).")
        from brain.intentions import add_intention
        add_intention(o, {"type": f"answer_{r['id']}", "category": "social", "priority": 55, "source": OWNER,
                          "reason": f"{_first(world, by)} {what} -- give them an answer"})


def answer(world, c, r, yes, words=""):
    p = r.get("pending")
    if not p or p["by"] == c["id"]:
        return None
    r["pending"] = None
    from brain.intentions import remove_intention
    remove_intention(c, f"answer_{r['id']}")
    asker = _chars(world).get(p["by"]) or {}
    log(world, r, f"{_first(world, c['id'])} said {'yes' if yes else 'no'} to: {p['what']}", by=c["id"])
    _tell(asker, f"{c.get('name')} said {'yes' if yes else 'no'}" + (f": \"{words}\"" if words else "") + ".")
    if p["kind"] == "ask_out":
        if yes:
            if r["stage"] in ("exploratory", "ended", "divorced"):
                set_stage(world, r, "dating", "a first date")
            story(world, r, "first_date", f"{_first(world, p['by'])} asked {_first(world, c['id'])} out.")
    elif p["kind"] == "propose":
        if yes:
            set_stage(world, r, "engaged", f"{_first(world, p['by'])} proposed")
            try:                                          # the wedding: a project with a date
                from systems.projects import start as start_project
                start_project(world, asker, f"our wedding -- {asker.get('name')} and {c.get('name')}",
                              title="Our wedding", kind="private", cls="one_time_deadline", members_now=[c["id"]],
                              source="romance")
            except Exception as exc:                      # noqa: BLE001
                print(f"[romances] wedding project: {exc!r}")
        else:
            add_issue(world, r, p["by"], f"{_first(world, c['id'])} said no to marrying")
            r["sides"][p["by"]]["contentment"]["commitment"] = _clamp(r["sides"][p["by"]]["contentment"]["commitment"] - 2)
    elif p["kind"] == "back_together":
        if yes:
            set_stage(world, r, "dating", "back together")
            story(world, r, "back_together", "They got back together.", once=False)
    elif p["kind"] == "commitment":
        if yes:
            add_expectation(world, r, c["id"], p["by"], p["what"].split(": ", 1)[-1])
            from systems import romance_intimacy as _RI
            _RI.note_agreed(world, r, p["what"])
            r["sides"][p["by"]]["contentment"]["commitment"] = _clamp(r["sides"][p["by"]]["contentment"]["commitment"] + 1)
        else:
            add_issue(world, r, p["by"], f"wants more commitment from {_first(world, c['id'])}")
    elif p["kind"] == "define":
        if yes and p.get("what"):
            r["arrangement"] = "open" if "open" in p["what"] else "exclusive" if "exclusive" in p["what"] else r["arrangement"]
            if r["arrangement"] == "exclusive" and r["stage"] in ("exploratory", "dating"):
                set_stage(world, r, "committed", "they agreed to be exclusive")
    return True


def _pick(world, c, words, target=None, live=True):
    rs = [get(world, x) for x in c.get("romance_ids") or []]
    rs = [r for r in rs if r and (not live or r["stage"] in LIVE)]
    if target:
        rs2 = [r for r in rs if target in r["partners"]]
        if rs2:
            return rs2[-1]
    ws = str(words or "").lower()
    for r in rs:
        if _first(world, other(r, c["id"])).lower() in ws:
            return r
    rs.sort(key=lambda r: STAGES.index(r["stage"]) if r["stage"] in LIVE else -1, reverse=True)
    return rs[0] if rs else None


def route(c, world, action):
    t = action.get("type")
    words = str(action.get("about") or action.get("detail") or action.get("reason") or "")
    target = action.get("target_id")
    o = _chars(world).get(target) if target else None
    if t == "ask_out":
        if not o:
            return None
        r = ensure(world, c, o, "exploratory", f"{_first(world, c['id'])} asked {_first(world, o['id'])} out")
        if r:
            _pending(world, r, "ask_out", c["id"], f"asked you out" + (f": {words}" if words else ""))
        return r
    if t == "answer_romance":
        r = next((get(world, x) for x in c.get("romance_ids") or [] if (get(world, x) or {}).get("pending")
                  and get(world, x)["pending"]["by"] != c["id"]), None)
        if not r:
            return None
        yes = not re.search(r"\b(no|not|nope|never|can't|cannot|won't)\b", words.lower())
        return answer(world, c, r, yes, words)
    if t == "get_back_together":
        r = _pick(world, c, words, target, live=False)
        if not r or r["stage"] not in ("ended", "divorced"):
            return None
        _pending(world, r, "back_together", c["id"], "wants to get back together" + (f": {words}" if words else ""))
        return r
    r = _pick(world, c, words, target)
    if not r:
        _tell(c, "You aren't in a relationship like that.")
        return None
    if t == "define_relationship":
        side = r["sides"][c["id"]]
        side["calls_it"] = words[:80] or side.get("calls_it")
        _pending(world, r, "define", c["id"], f"wants to talk about what you are: {words}")
        return r
    if t == "propose_marriage":
        if r["stage"] not in ("dating", "committed"):
            return None
        _pending(world, r, "propose", c["id"], "asked you to marry them" + (f": {words}" if words else ""))
        return r
    if t == "ask_for_commitment":
        r["sides"][c["id"]].setdefault("asked_for", []).append(words[:120])
        _pending(world, r, "commitment", c["id"], f"asks for more commitment: {words}")
        return r
    if t == "confess_affair":
        hit = found_out(world, r, c["id"], how="told")
        if hit:
            o = _chars(world).get(other(r, c["id"]))
            if o:
                _tell(o, f"{c.get('name')} confessed an affair to you: {words}")
        return hit
    if t == "file_for_divorce":
        if r["stage"] not in ("married", "separated"):
            return None
        set_stage(world, r, "divorced", words or f"{_first(world, c['id'])} filed for divorce", by=c["id"])
        try:
            from systems.romance import break_up
            o = _chars(world).get(other(r, c["id"]))
            if o:
                for rel in (_rel(c, o["id"]), _rel(o, c["id"])):
                    for l in ("spouse", "married", "husband", "wife"):
                        if l in (rel.get("labels") or []):
                            rel["labels"].remove(l)
                    if "ex" not in rel.setdefault("labels", []):
                        rel["labels"].append("ex")
                _tell(o, f"{c.get('name')} filed for divorce.")
        except Exception as exc:                          # noqa: BLE001
            print(f"[romances] divorce: {exc!r}")
        return r
    if t == "end_fling":
        if r["stage"] in ("exploratory", "dating"):
            set_stage(world, r, "ended", words or "it was just a fling", by=c["id"])
        return r
    return None


def offered_actions(c, world):
    if not _adult(c):
        return []
    acts = ["ask_out"]
    rs = [get(world, x) for x in c.get("romance_ids") or []]
    rs = [r for r in rs if r]
    if any(r.get("pending") and r["pending"]["by"] != c["id"] for r in rs):
        acts.append("answer_romance")
    live = [r for r in rs if r["stage"] in LIVE]
    if live:
        acts += ["define_relationship", "ask_for_commitment"]
        if any(r["stage"] in ("dating", "committed") for r in live):
            acts.append("propose_marriage")
        if any(r["stage"] in ("married", "separated") for r in live):
            acts.append("file_for_divorce")
        if any(r["stage"] in ("exploratory", "dating") for r in live):
            acts.append("end_fling")
        if any(s.get("partner_knows") in ("no", "suspects") for r in live for s in affairs_of(world, r, c["id"])):
            acts.append("confess_affair")
    if any(r["stage"] in ("ended", "divorced") for r in rs):
        acts.append("get_back_together")
    return acts


# ── what they see ───────────────────────────────────────────────────────────────────────────────────────────────────

def _occasion_summary(world, r, cid):
    now = _tick(world)
    recent = [o for o in r["occasions"] if now - o["tick"] < 4 * WEEK and not o.get("aborted")]
    if not recent:
        return "No sex in the last month."
    per_week = len(recent) / 4.0
    oid = other(r, cid)
    mine = sum(1 for o in recent if o["initiator"] == cid)
    refused = sum(1 for x in r.get("refusals") or [] if now - x["tick"] < 4 * WEEK and x["by"] == oid)
    places = {}
    for o in recent:
        places[o["place"]] = places.get(o["place"], 0) + 1
    usual = max(places, key=places.get).replace("_", " ")
    return (f"About {per_week:.1f} times a week, usually in the {usual}; you start it {mine} of {len(recent)} times"
            + (f"; {_first(world, oid)} has said no {refused} times" if refused else "") + ".")


def prompt_lines(c, world):
    out = []
    for rid in c.get("romance_ids") or []:
        r = get(world, rid)
        if not r or (r["stage"] not in LIVE and _tick(world) - r.get("stage_since", 0) > 30 * DAY):
            continue
        oid = other(r, c["id"])
        side = r["sides"].get(c["id"]) or {}
        head = (f"You and {(r.get('names') or {}).get(oid) or _first(world, oid)}: {r['stage']}"
                + (f" ({status_of(r)})" if r["stage"] in LIVE else "")
                + (", kept secret" if r.get("secret") else "")
                + (f", {r['arrangement']}" if r.get("arrangement") not in (None, "undefined") else "") + ".")
        bits = [head]
        sl = story_lines(r, 3)
        if sl:
            bits.append("Your story: " + " | ".join(sl) + ".")
        if r["stage"] in LIVE:
            bits.append(_occasion_summary(world, r, c["id"]))
            bits.append(f"How you feel about it: overall {contentment(r, c['id']):.0f}/10; "
                        f"as a lover they're a {side.get('fulfilment', 6):.0f}/10 for you.")
            low = [a for a in ASPECTS if (side.get("contentment") or {}).get(a, 6) < 4]
            if low:
                bits.append("Unhappy with: " + ", ".join(low) + ".")
            open_issues = [i["what"] for i in r["issues"] if not i.get("resolved")][:3]
            if open_issues:
                bits.append("Open issues: " + "; ".join(open_issues) + ".")
            mine = [e["what"] for e in r["expectations"] if e["of"] == c["id"]][:3]
            if mine:
                bits.append("They expect of you: " + "; ".join(mine) + ".")
            ag = r.get("intimacy_agreement") or {}
            if ag.get("helpers") or ag.get("set_times"):
                bits.append("In bed you've agreed on: " + "; ".join(
                    ([", ".join(ag["helpers"])] if ag.get("helpers") else []) + list(ag.get("set_times") or [])[-1:]) + ".")
            if side.get("suspects"):
                bits.append(f"You suspect {_first(world, side['suspects'][-1])} of seeing someone else.")
            if side.get("jealousy_now", 0) > 0.3:
                bits.append(f"You're jealous right now" + (f" (of {side['triggers'][-1]})" if side.get("triggers") else "") + ".")
            rev = (r.get("reviews") or [])[-1:]
            if rev and (rev[0]["by"].get(c["id"]) or {}).get("feeling"):
                bits.append(f"This week you've felt: {rev[0]['by'][c['id']]['feeling']}")
            secs = [s for s in side.get("secrets") or [] if s.get("partner_knows") in ("no", "suspects")]
            if secs:
                bits.append("Your secret: " + ", ".join(f"you're seeing {_first(world, s['with'])}" for s in secs)
                            + f" -- {_first(world, oid)} doesn't know.")
            if r.get("cheats_on"):
                bits.append("This is an affair: " + ", ".join(
                    f"behind {_first(world, other(get(world, x), c['id']))}'s back" for x in r["cheats_on"]
                    if get(world, x) and c["id"] in get(world, x)["partners"]) + ".")
            p = r.get("pending")
            if p and p["by"] != c["id"]:
                bits.append(f"{_first(world, p['by'])} {p['what']} -- answer_romance yes or no.")
        out.append(" ".join(b for b in bits if b))
    return out


# ── wiring ──────────────────────────────────────────────────────────────────────────────────────────────────────────

from core.event_bus import subscribe as _subscribe        # noqa: E402
_subscribe("conflict_escalated", on_conflict_escalated)
_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=11)
from core import spread as _spread                         # everyone at a time of their own
_scheduler.register_daily(OWNER + "_daily", _spread.daily(OWNER + "_daily", day, who=all_romances), at=0)
