"""
systems/topic_facts.py -- what someone really has to say on a topic, from their own life (systems/topic_lists.py).

    facts(names, c, other, world)      short lines, at most MOST: the AI makes up the subject of the conversation from these

The names are the `facts` of a topic in definitions.json, conversation_categories. A topic with `needs_facts` isn't offered while
there are none (nobody talks about a trip they haven't been on).
"""

import re

MOST = 3


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _pretty(s):
    return re.sub(r"\s+", " ", str(s or "").replace("_", " ")).strip()


def _short(s, n=140):
    s = _pretty(s)
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "..."


def _home(c, world):
    return (world.get("households") or {}).get(c.get("household_id")) or {}


NOT_WORTH_SAYING = {"work", "work_shift", "school", "homework", "sleep", "performance_review", "chores"}


def _events(who, world):
    from systems import dated_plans as DP
    today, now = DP.today_key(world), DP.now_minutes(world)
    out = []
    for p in sorted(who.get("dated_plans") or [], key=lambda p: (p.get("date", ""), p.get("start", ""))):
        if p.get("source") in ("work", "school") or p.get("activity") in NOT_WORTH_SAYING:
            continue
        if p.get("date") > today or (p.get("date") == today and (DP.minutes_of(p.get("start")) or 0) >= now):
            day = "today" if p["date"] == today else f"{DP.weekday_of(p['date']).capitalize()} {p['date']}"
            out.append(f"{_first(who)}: {_short(p.get('label') or p.get('activity'), 70)}, {day} at {p.get('start')}")
    return out[:2]


def _hobbies(who):
    return [_pretty(h) for h in who.get("hobbies") or []]


def _worries(c, other, world):
    out = []
    for w in (c.get("worry_cases") or {}).values():
        if w.get("status") == "active":
            out.append((-(w.get("severity") or 0), _pretty((w.get("subject") or {}).get("label"))))
    return [f"worried about {t}" for _, t in sorted(out) if t]


def _grievances(c, world, keep):
    chars, out = world.get("characters") or {}, []
    for g in sorted(c.get("grievances") or [], key=lambda g: -float(g.get("weight") or 0)):
        oid = g.get("caused_by")
        if oid in chars and keep(oid) and not g.get("resolved"):
            from systems.grievances import what_happened
            what = what_happened(world, g.get("details") if isinstance(g.get("details"), dict) else None)
            out.append(f"{_first(chars[oid])}: {_pretty(g.get('event_type'))}" + (f" ({what})" if what else ""))
    return out


def _view_of_them(c, other, world):
    from systems.impressions import says
    out = [f"{_first(other)} {says(c, other, world)}"] if says(c, other, world) else []
    for rec in reversed((((c.get("impressions") or {}).get(other.get("id"))) or {}).get("log") or []):
        if rec.get("why") and rec.get("ids") != ["ordinary"]:
            out.append(_short(rec["why"]))
    return out


def _agreements(c, other, world):
    return [f"{_first(c) if a.get('mine') else _first(other)}: {_short(a.get('obligation'), 90)}"
            for a in c.get("agreements") or [] if other.get("id") in (a.get("with") or []) and a.get("status") != "lapsed"]


def _expectations(c, world, missed=False):
    from systems.meters import section
    T, out = section(world, "expectation_templates"), []
    for k, e in (c.get("expectations") or {}).items():
        if not isinstance(e, dict) or e.get("not_applicable") or (missed and not e.get("missed_count")):
            continue
        name = (T.get(e.get("template_id") or k) or {}).get("label") or e.get("label")
        if name:
            out.append(f"{name}" + (f" (missed {e['missed_count']} times)" if missed else ""))
    return out


def _projects(c, world):
    from systems.projects import projects_of
    return [f"{p.get('title')} ({_pretty(p.get('state'))})" for p in projects_of(world, c["id"])]


def _money(c, world):
    h, out = _home(c, world), []
    if h.get("bills_due"):
        out.append("there are bills to pay")
    if (h.get("housing_stress") or 0) > 0.5:
        out.append("the home costs more than you can really afford")
    if h.get("loans"):
        out.append("the household has loans")
    return out


def _resolver(name):
    def get(c, other, world):
        from systems.conversation_topics import RESOLVERS
        hit = RESOLVERS[name](c, other, world, {})
        return [hit["subject"]] if hit and hit.get("subject") else []
    return get


def _mutual(c, other, world):
    chars = world.get("characters") or {}
    know = lambda x: {i for i, r in (x.get("relationships") or {}).items() if i in chars and (r.get("familiarity") or r.get("friendship"))}
    both = [i for i in know(c) & know(other) if i not in (c["id"], other["id"]) and not chars[i].get("is_workplace_npc")]
    out = []
    from systems.impressions import says
    for i in sorted(both, key=lambda i: -len((((c.get("impressions") or {}).get(i)) or {}).get("log") or [])):
        s = says(c, chars[i], world)
        out.append(f"{_first(chars[i])}" + (f", who {s}" if s else ""))
    return out


def _secret(c, other, world):
    oid = other.get("id")
    for s in c.get("secrets") or []:
        if isinstance(s, dict) and s.get("status") != "revealed" and oid not in (s.get("known_by") or []) \
                and oid not in (s.get("subject_ids") or []) and oid not in (s.get("deception_targets") or {}):
            from systems.conversation_disclosure import _what
            return [str(_what(s))]
    return []


def _love(c, other, world):
    chars, out = world.get("characters") or {}, []
    crush = (c.get("_crush") or {}).get("target_id")
    for oid, r in (c.get("relationships") or {}).items():
        if oid in chars and oid != other.get("id") and not r.get("kinship") and (oid == crush or max(
                float(r.get("attraction") or 0), float(r.get("romantic_interest") or 0)) >= 40):
            out.append(f"drawn to {_first(chars[oid])}")
    pid = c.get("partner_id") or c.get("spouse_id")
    if pid in chars and pid != other.get("id"):
        out.append(f"together with {_first(chars[pid])}")
    return out


TRIP_AGE_S = 4 * 86400


def _trip(who, world):
    out = []
    for s in reversed(who.get("offgrid_summaries") or []):
        if world.get("tick", 0) - (s.get("end_tick") or 0) > TRIP_AGE_S:
            break
        if s.get("reason") in ("work", "school") and out:
            continue
        ev = s.get("key_events")
        told = [str(e.get("text") or e.get("summary") or k) for k, e in ev.items() if isinstance(e, dict)] if isinstance(ev, dict) else []
        out.append(f"{_pretty(s.get('label') or s.get('reason'))}: {_short(s.get('summary') or s.get('description'), 200)}"
                   + (f" ({_short('; '.join(told), 120)})" if told else ""))
    return out


def _news(c, other, world):
    from systems.news_habit import seen
    feed = seen(c, world)
    return [_short(n.get("headline"), 110) for n in feed[-3:] if isinstance(n, dict) and n.get("headline")]


def _taste(c, other, world):
    f, out = c.get("fandom") or {}, []
    for kind, v in f.items():
        if isinstance(v, dict):
            liked = [_pretty(x) for x in (v.get("shows") or v.get("artists") or v.get("genres") or []) if isinstance(x, str)]
            if liked:
                out.append(f"{_first(c)} likes {', '.join(liked[:3])} ({_pretty(kind)})")
    return out


def _politics(c, other, world):
    out = []                                              # (where they stand: systems/politics_personal.py)
    for topic, hist in (c.get("opinions") or {}).items():
        last = hist[-1] if isinstance(hist, list) and hist else None
        if isinstance(last, dict) and abs(float(last.get("stance") or 0)) >= 0.25:
            out.append((-abs(last["stance"]), f"{'for' if last['stance'] > 0 else 'against'} {_pretty(topic)}"))
    return [t for _, t in sorted(out)]


def _deeds(c, other, world):
    out = []
    for m in reversed(c.get("memories") or []):
        text = str(m.get("text") or "") if isinstance(m, dict) else ""
        if text.startswith(("I ", "I'")) and (m.get("importance") or 0) >= 0.35 and world.get("tick", 0) - (m.get("tick") or 0) < 7 * 86400 \
                and not {"rejected", "phone", "impression", "conversation"} & set(m.get("tags") or []):
            out.append(_short(text))
        if len(out) >= MOST:
            break
    return out


def _choices(c, other, world):
    out = []                                              # the larger decisions they're weighing up (systems/pending_choices.py)
    for x in c.get("pending_choices") or []:
        last = (x.get("lists") or [{}])[-1]
        out.append(f"whether to {x['what']}" + (f" (for: {last['pros'][0]}; against: {last['cons'][0]})" if last.get("pros") and last.get("cons") else ""))
    from systems.life_plans import active
    p = active(_home(c, world)) if c.get("household_id") else None
    ps = p if isinstance(p, list) else [p] if p else []
    return out + [f"the household is thinking of {x['title']}" for x in ps if x.get("title")]


def belief(c, other, world):
    """(the belief c is surest of, whether other holds it too) or (None, False)."""
    from systems.conviction import of
    held = list(c.get("held_beliefs") or [])
    if not held:
        return None, False
    b = max(held, key=lambda x: of(c, x, world))
    return b, b in (other.get("held_beliefs") or [])


def _belief(shared):
    def get(c, other, world):
        from systems.meters import section
        b, both = belief(c, other, world)
        t = section(world, "belief_templates").get(b) or {}
        return [f"{t.get('name', b)}: {_short((t.get('descriptions') or {}).get('balanced'), 160)}"] if b and both == shared else []
    return get


def _mood(c, other, world):
    from systems.states import mind, why
    return [f"feeling {mind(c)}" + (f": {why(c)}" if why(c) else "")] if mind(c) else []


def _plans(c, other, world):
    from systems.life_plans import active
    p = active(_home(c, world)) if c.get("household_id") else None
    return [f"{x['title']} ({_pretty(x.get('stage'))})" for x in (p if isinstance(p, list) else [p] if p else []) if x.get("title")]


FACTS = {
    "my_events": lambda c, o, w: _events(c, w), "their_events": lambda c, o, w: _events(o, w),
    "my_hobbies": lambda c, o, w: _hobbies(c), "their_hobbies": lambda c, o, w: _hobbies(o),
    "shared_hobbies": lambda c, o, w: [h for h in _hobbies(c) if h in _hobbies(o)], "my_team": _resolver("sports"),
    "my_worries": _worries, "my_conflicts": lambda c, o, w: _grievances(c, w, lambda i: i != o["id"]),
    "between_us": lambda c, o, w: _grievances(c, w, lambda i: i == o["id"]), "my_mood": _mood, "my_view_of_them": _view_of_them,
    "our_agreements": _agreements, "my_expectations": lambda c, o, w: _expectations(c, w),
    "missed_expectations": lambda c, o, w: _expectations(c, w, True), "my_projects": lambda c, o, w: _projects(c, w), "household_plans": _plans,
    "household_money": lambda c, o, w: _money(c, w), "the_mess": _resolver("chores"),
    "my_wants": lambda c, o, w: [_pretty(x.get("what")) for x in c.get("wants") or [] if isinstance(x, dict) and x.get("what")],
    "rumour": _resolver("rumor"), "mutual_people": _mutual, "my_secret": _secret, "my_love_life": _love,
    "my_trip": lambda c, o, w: _trip(c, w), "their_trip": lambda c, o, w: [t.split(":")[0] for t in _trip(o, w)], "news": _news,
    "politics": _resolver("politics"), "trends": _resolver("trends"), "my_taste": _taste, "my_politics": _politics, "my_deeds": _deeds,
    "my_choices": _choices, "belief_they_lack": _belief(False), "belief_shared": _belief(True),
}


def facts(names, c, other, world):
    out = []
    for n in names or []:
        try:
            out += [str(x) for x in FACTS[n](c, other, world) if x]
        except Exception as exc:                          # noqa: BLE001
            print(f"[topic_facts] {n}: {exc!r}")
    return list(dict.fromkeys(out))[:MOST]
