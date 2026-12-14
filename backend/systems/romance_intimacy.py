"""
systems/romance_intimacy.py -- the parts of the "Romantic relationships" spec (Intimacy; Sex drive and having sex) that
sit around the record in systems/romances.py:

  kink range     each person's immersion threshold and ceiling (0-5). Below the threshold they can't get into it
                 (satisfaction capped: going through the motions); above the ceiling, or a helper they never agreed
                 to, they're uncomfortable and it's an issue. From their kinks and sexual traits, widening slowly
                 with good times.
  the agreement  r["intimacy_agreement"]: what they're both up for, the helpers they've agreed on (toys, lingerie,
                 roleplay, watching something together), set times. Filled from what the honest talk agrees. An agreed
                 helper lifts a time past one partner's threshold.
  mismatch       one wants it clearly more often than the other, or one keeps being turned down: an issue, and the
                 "sex" contentment of the one wanting more drops.
  low score      a fulfilment score under 5 leads somewhere, by who they are: release alone (more often, more
                 secretly), raising it (the confident ones early and plainly), or looking elsewhere (temptation).
  the drive      the build-up of sexual tension (systems/libido.py) shaped by mood and the romance: stress, sadness
                 and tiredness slow it; a good mood speeds it; resentment and an unmet score turn it toward release,
                 affection and trust toward closeness.
"""

import random

DAY = 86400
WEEK = 7 * DAY
HELPERS = {
    "toys": ("vibrator", "dildo", "toy", "toys", "fleshlight", "strapon"),
    "lingerie": ("lingerie", "dress up", "outfit"),
    "roleplay": ("roleplay", "role play", "role-play", "fantasy", "fantasies"),
    "watching something": ("watch something", "watching something", "a film together", "porn together"),
}
TIMES = ("every", "night", "weekly", "each week", "saturday", "sunday", "friday", "date night", "mornings")


def _chars(world):
    return world.get("characters") or {}


def _tick(world):
    return int(world.get("tick", 0) or 0)


def _traits(c):
    return set((c.get("traits") or []) + (c.get("personality_traits") or []))


def _clamp(v, lo=0.0, hi=10.0):
    return max(lo, min(hi, v))


# ── kink range ───────────────────────────────────────────────────────────────────────────────────────────────────────

def kink_range(c):
    """(threshold, ceiling) on the 0-5 kinkiness scale, kept on c["sexual_preferences"]["kink_range"]."""
    prefs = c.setdefault("sexual_preferences", {})
    kr = prefs.get("kink_range")
    if isinstance(kr, list) and len(kr) == 2:
        return float(kr[0]), float(kr[1])
    kinks = len(prefs.get("kinks") or [])
    t = _traits(c)
    lo = min(3.0, 0.6 * kinks) if kinks >= 3 else 0.0
    hi = 1.0 + 0.8 * kinks + (1.0 if t & {"sexually_confident", "adventurous", "thrill_seeker", "kinky"} else 0) \
        - (1.0 if t & {"sexually_repressed", "sex_negative", "prudish", "shy"} else 0)
    hi = _clamp(hi, 0.5, 5.0)
    lo = min(lo, hi - 0.5)
    prefs["kink_range"] = [round(max(0.0, lo), 1), round(hi, 1)]
    return prefs["kink_range"][0], prefs["kink_range"][1]


def agreement(r):
    return r.setdefault("intimacy_agreement", {"up_for": [], "helpers": [], "set_times": [], "notes": []})


def note_agreed(world, r, words):
    """The honest talk (or a request) agreed something about their sex life: helpers and set times go on the
    intimacy agreement."""
    w = str(words or "").lower()
    ag = agreement(r)
    hit = False
    for helper, keys in HELPERS.items():
        if any(k in w for k in keys) and helper not in ag["helpers"]:
            ag["helpers"].append(helper)
            hit = True
    if any(k in w for k in TIMES) and any(k in w for k in ("sex", "intimate", "us time", "for us", "just us", "the two of us", "bed", "date")):
        ag["set_times"].append(str(words)[:100])
        del ag["set_times"][:-4]
        hit = True
    if hit:
        ag["notes"].append({"tick": _tick(world), "what": str(words)[:140]})
        del ag["notes"][:-10]
    return hit


def judge(world, r, occ, enc):
    """After a time: each one's satisfaction held against their own range and the agreement. Mutates occ."""
    from systems.romances import add_issue, _first
    ag = agreement(r)
    kink = occ.get("kinkiness", 0) or 0
    used = [h for h in (enc.get("helpers") or []) if h]
    unagreed = [h for h in used if h not in ag["helpers"]]
    occ["helpers"] = used
    for cid in list(occ["satisfaction"]):
        c = _chars(world).get(cid) or {}
        lo, hi = kink_range(c)
        felt = kink + (1.0 if any(h in ag["helpers"] for h in used) else 0.0)
        s = occ["satisfaction"][cid]
        if felt < lo:
            s = min(s, 6.0)                               # couldn't really get into it
            occ.setdefault("notes", []).append(f"{_first(world, cid)} couldn't really get into it")
        elif kink > hi or unagreed:
            s = max(0.0, s - 2.5)
            what = f"pushing past what {_first(world, cid)} is comfortable with" + \
                (f" ({', '.join(unagreed)}, never agreed)" if unagreed else "")
            add_issue(world, r, cid, what)
            occ.setdefault("notes", []).append(what)
        elif s >= 7 and kink >= hi - 0.5 and random.random() < 0.3:
            prefs = c.setdefault("sexual_preferences", {})
            prefs["kink_range"] = [lo, round(min(5.0, hi + 0.2), 1)]    # a good time near the edge widens it a little
        occ["satisfaction"][cid] = round(_clamp(s), 1)


# ── mismatch and a low score (daily) ─────────────────────────────────────────────────────────────────────────────────

def _desired(c):
    from systems.romances import _desired_per_week
    return _desired_per_week(c)


def daily(world, r):
    from systems.romances import add_issue, other, _first, log
    if r.get("stage") not in ("dating", "committed", "engaged", "married", "separated"):
        return
    ids = [i for i in r["partners"] if i in _chars(world)]
    if len(ids) != 2:
        return
    a, b = (_chars(world)[i] for i in ids)
    da, db = _desired(a), _desired(b)
    hi_c, lo_c = (a, b) if da >= db else (b, a)
    now = _tick(world)
    refused = {}
    for x in r.get("refusals") or []:
        if now - x["tick"] < 2 * WEEK:
            refused[x["by"]] = refused.get(x["by"], 0) + 1
    if max(da, db) >= 2.0 * min(da, db) or any(n >= 3 for n in refused.values()):
        side = r["sides"][hi_c["id"]]
        if add_issue(world, r, hi_c["id"], f"{_first(world, hi_c['id'])} wants it more often than "
                                           f"{_first(world, lo_c['id'])}"):
            side["contentment"]["sex"] = _clamp(side["contentment"]["sex"] - 1.0)
    for c in (a, b):
        side = r["sides"][c["id"]]
        f = float(side.get("fulfilment", 6) or 6)
        side.pop("solo_bias", None)
        if f >= 5:
            continue
        low = (5 - f) / 5.0
        t = _traits(c)
        o = _chars(world).get(other(r, c["id"])) or {}
        choice = _low_score_choice(t, random)
        side["low_score_choice"] = choice
        if choice == "alone":
            side["solo_bias"] = round(min(0.9, 0.3 + low), 2)
        elif choice == "raise":
            try:
                from systems.conversation_motivation import raise_intention
                raise_intention(c, world, "relationship_talk", target_id=o.get("id"), strength=0.5 + 0.4 * low,
                                reason="your sex life isn't working for you and you want to say so",
                                subject="our sex life")
            except Exception as exc:                      # noqa: BLE001
                print(f"[romance_intimacy] raise: {exc!r}")
        elif choice == "elsewhere":
            tempted = _look_elsewhere(world, c, o, low)
            if tempted:
                log(world, r, f"{_first(world, c['id'])} is drawn to someone else", by=c["id"])


def _low_score_choice(t, rng):
    """What someone does about an unmet score: release alone, raise it, or look elsewhere -- by who they are."""
    w = {"alone": 1.0, "raise": 1.0, "elsewhere": 0.3}
    if t & {"sexually_confident", "assertive", "direct", "honest"}:
        w["raise"] += 2.0
    if t & {"sexually_insecure", "shy", "anxious", "conflict_avoidant"}:
        w["raise"] *= 0.3
        w["alone"] += 1.0
    if t & {"sex_negative", "ashamed", "sexually_repressed"}:
        w["raise"] = 0.05
        w["alone"] += 1.5
    if t & {"promiscuous", "flirtatious", "impulsive", "hedonistic"}:
        w["elsewhere"] += 2.0
    if t & {"loyal", "faithful", "devoted"}:
        w["elsewhere"] *= 0.1
    keys = list(w)
    return rng.choices(keys, weights=[w[k] for k in keys])[0]


def _look_elsewhere(world, c, partner, low):
    """Temptation toward someone they're drawn to (systems/relationship_strain.py's candidates)."""
    try:
        from systems.relationship_strain import _candidates, _temptability
    except Exception:                                     # noqa: BLE001
        return None
    if any("forbidden_attraction" in (x.get("labels") or []) or "affair" in (x.get("labels") or [])
           for x in (c.get("relationships") or {}).values()):
        return None
    cands = _candidates(c, world, partner)
    if not cands or random.random() >= 0.15 * low * _temptability(c):
        return None
    o = cands[0]
    rel = c["relationships"][o["id"]]
    rel.setdefault("labels", []).append("forbidden_attraction")
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(
        f"You keep thinking about {o.get('name')}. Things in bed at home haven't been what you want for a while.")
    try:
        from systems.conversation_motivation import raise_intention
        raise_intention(c, world, "flirt", o["id"], 0.5 + 0.3 * low, "you're drawn to them, and your sex life at home "
                                                                      "leaves you wanting")
    except Exception:                                     # noqa: BLE001
        pass
    return o


def prefers_alone(c, world):
    """systems/sexual_release.py: with a low score, they reach for release alone first (and more secretly)."""
    try:
        from systems.romances import get, LIVE
    except Exception:                                     # noqa: BLE001
        return False
    for rid in c.get("romance_ids") or []:
        r = get(world, rid)
        if r and r.get("stage") in LIVE and not r.get("cheats_on"):
            bias = float((r["sides"].get(c["id"]) or {}).get("solo_bias") or 0)
            if bias and random.random() < bias:
                return True
    return False


# ── the drive ────────────────────────────────────────────────────────────────────────────────────────────────────────

_RANK = ("married", "engaged", "committed", "dating", "separated", "exploratory")


def _main_romance(c, world):
    """Their main live romance (not an affair): the most committed one."""
    try:
        from systems.romances import get
    except Exception:                                     # noqa: BLE001
        return None
    rs = [get(world, rid) for rid in c.get("romance_ids") or []]
    rs = [r for r in rs if r and r.get("stage") in _RANK and not r.get("cheats_on")]
    return min(rs, key=lambda r: _RANK.index(r["stage"])) if rs else None


def drive_factor(c, world):
    """systems/libido.py: how fast tension builds, from mood. 0.5-1.4."""
    stress = float(c.get("stress", 0) or 0) / 100.0
    fatigue = float((c.get("body") or {}).get("fatigue", 0) or 0) / 100.0
    mood = str((c.get("mood") or {}).get("label") if isinstance(c.get("mood"), dict) else c.get("mood") or "").lower()
    f = 1.0 - 0.35 * stress - 0.25 * max(0.0, fatigue - 0.4)
    if any(x in mood for x in ("sad", "depress", "grief", "miserable", "down")):
        f -= 0.2
    if any(x in mood for x in ("happy", "content", "cheerful", "excited", "playful", "elated", "flirty")):
        f += 0.2
    return round(_clamp(f, 0.5, 1.4), 3)


def release_tilt(c, world):
    """systems/libido.py: -0.3..+0.3 on release vs closeness, from the romance."""
    r = _main_romance(c, world) if world else None
    if not r:
        return 0.0
    side = r["sides"].get(c["id"]) or {}
    cs = side.get("contentment") or {}
    f = float(side.get("fulfilment", 6) or 6)
    warmth = (cs.get("affection", 6) + cs.get("trust", 6)) / 2.0
    resent = sum(float(g.get("weight", 0) or 0) for g in c.get("grievances") or []
                 if g.get("caused_by") in r["partners"]) / 50.0
    tilt = 0.04 * (6 - warmth) + 0.04 * (6 - f) + min(0.15, resent)
    return round(_clamp(tilt, -0.3, 0.3), 3)
