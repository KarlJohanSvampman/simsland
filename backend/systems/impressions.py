"""
systems/impressions.py -- how anything and everything is perceived.

The user (2026-12-28): "a new data object type namely impressions ... whenever evaluating another sim's behavior (perceive them
performing activity or overhearing conversations, especially that which concerns the subject's persona, how they treat others,
possible patterns up ahead) but not least including conversations between the subject sim and another one, I want to run a function
that will ask the AI to evaluate what is perceived, and/or what is heard (in case of conversations, have it judge the whole
conversation), and the result being that the AI must choose one or more impressions from available impression templates".

    definitions.json impression_templates[id]   name, description (what the AI goes by); meters: what it does to someone it is
                                                aimed at; meters_witnessed: to someone who only saw or overheard it (without
                                                it, nothing); adult: never by or about anyone under 18; for_ai: false for the
                                                ones only life events give; for_trips: true for those that also fit a trip
    definitions.json event_templates[event]     {"impressions": {id: percent}}: what happens to them with nobody to judge (a promotion, a
                                                death), and the tags of their memories -- no AI needed (systems/meters.py)
    definitions.json belief_templates[b]["impressions"]    what a belief makes likelier, about whom and in what (systems/belief_bias.py)
    definitions.json activity_templates[a]["noteworthy"]   false: seeing someone do it is nothing to have an impression of

    c["impressions"][other id] = {"log": [{"tick", "how", "ids", "why", "of"}]}    each on its own: nothing is counted and nothing is
                                                expected of them because of it (the user, 2026-12-31: "what is this thing that
                                                counts manipulative, can we remove that stuff"). A tally put to the AI made it find
                                                the same again in "Hello? Elena?"
    c["_to_judge"]             what they have seen and overheard and not thought about yet, by whom
    c["_judging"]              what the AI has been asked (kept, so a restart asks again)

  talked       a conversation is over: each of them judges the whole of it, and so does whoever overheard enough of it
  saw          someone doing something (brain/perception.py): once a day per person and activity, a few at a time
  been_away    back from an off-grid trip: the summary of it, judged for how it was for them (no one in particular)
  evaluate     the question to the AI (llm/impressions.py), from what they know, who they are, how they feel and what they believe
  lived_up     someone did, or didn't, do what was expected of them or what they had agreed to: no AI needed, the definitions say what
               that leaves with them and with the others (expectation_templates[x]["impressions"], expectation_outcomes)
  apply        what they were left with: on the meters, in the log about that person, and with the memory of it
"""

HOUR = 3600
DAY = 24 * HOUR
LOG_KEPT = 30
WAIT_S = 20 * 60                 # what was seen is judged together, this long after the first of it
TOGETHER = 5                     # ... or as soon as there is this much
CLEAR_ENOUGH = 0.45              # overheard this clearly (0-1), it counts
OVERHEARD_LINES = 3              # this much of a conversation, to have an impression of it
A_DAY = 25                       # judged per person and day, besides their own conversations
TRIES = 2
MIN_AGE = 5
CALLS = {"call_out", "summon", "announce"}      # a name called through the house, "Dinner's ready!": nothing to judge anyone by
VERBS = {"conversation": "has just talked with {o}", "about_me": "has overheard {o}", "aimed": "has just had this from {o}", "witnessed": "has seen or overheard {o}"}


def _n(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _first(c):
    return str((c or {}).get("name") or "someone").split(" ")[0]


def _able(c):
    return bool(c) and c.get("alive") is not False and not c.get("is_workplace_npc") and not c.get("is_service_worker") \
        and _n(c.get("age") or 30) >= MIN_AGE


def templates(world=None):
    from systems.meters import section
    return section(world, "impression_templates")


def choices(world, me, them):
    """{id: description} the AI may choose from: nothing of an adult nature with anyone under 18, or relatives."""
    age, partners = min(_n(me.get("age") or 30), _n(them.get("age") or 30)), them["id"] in (me.get("partner_id"), me.get("spouse_id"))
    kin = ((me.get("relationships") or {}).get(them["id"]) or {}).get("kinship")
    young = age < 18 or (kin and not partners)
    return {i: t.get("description") or t.get("name") or i for i, t in templates(world).items()
            if t.get("for_ai", True) and not (young and t.get("adult"))}


# ── what they already make of them ────────────────────────────────────────────────────────────────────────────────────

def of(c, other_id):
    return c.setdefault("impressions", {}).setdefault(other_id, {"log": []})


def _relation(me, them):
    rel = (me.get("relationships") or {}).get(them["id"]) or {}
    labels = [str(x).replace("_", " ") for x in rel.get("labels") or []][:3]
    from systems.belief_bias import kin_of
    kin = kin_of(me, them)
    if kin:
        labels.insert(0, str(kin).replace("_", " "))
    if them["id"] in (me.get("partner_id"), me.get("spouse_id")) and "partner" not in labels:
        labels.insert(0, "partner")
    f = _n(rel.get("friendship"))
    feel = "close" if f >= 60 else "friendly" if f >= 25 else "on bad terms" if f <= -15 or _n(rel.get("hostility")) >= 40 else \
        "barely know each other" if _n(rel.get("familiarity")) < 15 else "neutral"
    return ", ".join(dict.fromkeys(labels)) or "acquaintance", feel


def _about(c):
    age = c.get("age")
    return ", ".join(x for x in (f"{int(age)}" if isinstance(age, (int, float)) else "", str(c.get("sex") or "")) if x) or "a person"


def _known(world, me, them):
    kin, feel = _relation(me, them)
    out = [f"{_first(them)} is their {kin}; they are {feel}" if feel in ("close", "friendly", "on bad terms", "neutral")
           else f"they barely know each other ({kin})"]
    seen = me.get("_learned_seen") or {}                  # systems/learned_about.py: "<who>|<fact>": tick
    out += [f"found out: {k.split('|', 1)[1]}" for k in sorted(seen, key=seen.get, reverse=True) if k.startswith(them["id"] + "|")][:3]
    for p in sorted((me.get("behavior_patterns") or {}).get(them["id"]) or [], key=lambda p: -p.get("count", 0))[:2]:
        if p.get("count", 0) >= 3:
            out.append(f"often seen: {str(p['activity']).replace('_', ' ')}")
    return out


# ── asking ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def evaluate(c, other, world, how, what, of_=None, conv_id=None, tags=(), talk=None):
    """Ask the AI what impression `what` (plain text: a conversation, or what was seen and overheard) leaves on c about `other`.
    how: "conversation" | "about_me" | "aimed" (said or done to them) | "witnessed". The answer comes later (service)."""
    if not _able(c) or not other or other is c or not str(what or "").strip():
        return None
    ask = {"id": f"{c['id']}:{other['id']}:{world.get('tick', 0)}:{how}", "other": other["id"], "how": how, "what": str(what)[:3500],
           "of": str(of_ or how)[:80], "tick": world.get("tick", 0), "tries": 0, "tags": [str(t)[:40] for t in dict.fromkeys(tags or ()) if t][:24],
           **({"conv": conv_id} if conv_id else {}), **({"talk": {k: talk.get(k) for k in ("category", "topic")}} if talk else {})}
    q = c.setdefault("_judging", [])
    if conv_id:                                           # carried on after it had ended: the longer one counts
        q[:] = [a for a in q if a.get("conv") != conv_id]
    if any(a["id"] == ask["id"] for a in q):
        return None
    q.append(ask)
    del q[:-20]
    from systems import bg_work
    bg_work.note(world, "impressions", c["id"])
    return ask


def question(c, other, world, ask):
    from systems.states import now
    from systems.belief_bias import leanings, lines
    mood, can = (c.get("mood") or {}).get("name") or "Neutral", choices(world, c, other) if other else trip_choices(world, c)
    traits = ", ".join(sorted(t.replace("_", " ") for t in now(c)))[:300] or "nothing special"
    from systems import politics_personal as PP
    talk = ask.get("talk") or {}                          # a conversation about something else: was there a political point in it?
    political = {"areas": {k: v.get("description", "") for k, v in PP.areas(world).items()}, "category": talk.get("category"), "topic": talk.get("topic")} \
        if ask["how"] == "conversation" and talk.get("category") != "politics" and PP.able(c, world) and PP.able(other, world) else None
    return {**({"political": political} if political and political["areas"] else {}), "me": {"name": _first(c), "about": f"{_about(c)}; {traits}", "mood": f"in this state of mind: {mood.lower()}"},
            "them": {"name": _first(other), "about": _about(other)} if other else None, "known": _known(world, c, other) if other else [],
            "how": ask["how"], "verb": VERBS[ask["how"]].format(o=_first(other)) if other else f"is back ({ask['of']})", "what": ask["what"], "choices": can,
            "harsh": [i for i, t in templates(world).items() if _n((t.get("meters") or {}).get("anger")) > 0] if other else [],
            "leans": lines(leanings(c, other, world, ask.get("tags"), can))}


def service(world):
    """systems/calendar_handlers.py background services: hand the questions over, take the answers."""
    from llm.impressions import judge
    from systems import bg_llm, bg_work
    chars = world.get("characters") or {}
    for cid in bg_work.targets(world, "impressions"):
        c = chars.get(cid)
        for ask in list((c or {}).get("_judging") or []):
            other, key = chars.get(ask["other"]), f"impr:{ask['id']}"
            if not other and ask["how"] != "away":
                c["_judging"].remove(ask)
                continue
            ready, got = bg_llm.take(key)
            if ready:
                if got:
                    c["_judging"].remove(ask)
                    (apply(c, other, world, got, ask) if other else _apply_trip(c, world, got, ask))
                    continue
                ask["tries"] += 1
                if ask["tries"] >= TRIES:
                    c["_judging"].remove(ask)
                    if ask.get("otherwise"):
                        from systems.meters import felt
                        felt(c, world, *ask["otherwise"])
                    continue
            if not bg_llm.is_pending(key):
                bg_llm.submit(key, judge, question(c, other, world, ask), c["id"])
        if not (c or {}).get("_judging"):
            if c:
                c.pop("_judging", None)
            bg_work.done(world, "impressions", cid)


def been_away(c, world, reason, label, summary, tags=(), story_id=None, summary_id=None, otherwise=None):
    """Back from somewhere (systems/offgrid.py): what the summary of it says it was like for them. otherwise: (event, share) for
    when the AI has no answer."""
    if not _able(c) or not str(summary or "").strip():
        return None
    ask = {"id": f"{c['id']}:away:{summary_id or world.get('tick', 0)}", "other": None, "how": "away", "what": str(summary)[:3500],
           "of": str(label or reason or "a trip")[:80], "tick": world.get("tick", 0), "tries": 0,
           "tags": [str(t)[:40] for t in dict.fromkeys([reason, *(tags or ())]) if t][:24], "story": story_id, "summary": summary_id,
           "otherwise": list(otherwise) if otherwise else None}
    q = c.setdefault("_judging", [])
    q.append(ask)
    del q[:-20]
    from systems import bg_work
    bg_work.note(world, "impressions", c["id"])
    return ask


def trip_choices(world, c):
    young = _n(c.get("age") or 30) < 18
    return {i: t.get("description") or t.get("name") or i for i, t in templates(world).items()
            if (t.get("for_ai", True) or t.get("for_trips")) and not (young and t.get("adult"))}


def _apply_trip(c, world, got, ask):
    """What it was like, on their meters, with the memory of the trip and on its summary (the Off-Grid tab)."""
    allowed = trip_choices(world, c)
    ids = [i for i in got.get("impressions") or [] if i in allowed]
    if not ids:
        return []
    from systems.belief_bias import leanings
    from systems.meters import impressed
    from systems.conviction import impressed as sure
    found = leanings(c, None, world, ask.get("tags"), allowed)
    beliefs = [o["name"] for o in found if any(o["impressions"].get(i, 0) > 0 for i in ids)]
    sure(c, world, found, ids, ask["of"])
    names, why = " and ".join(_name(world, i) for i in ids), got.get("why")
    impressed(c, world, ids, f"{ask['of']}: {why or names}")
    rec = {"about": None, "ids": ids, "why": why, **({"beliefs": beliefs} if beliefs else {})}
    for s in c.get("offgrid_summaries") or []:
        if ask.get("summary") and s.get("id") == ask["summary"]:
            s["impressions"] = {**rec, "names": names}
    m = next((m for m in reversed(c.get("memories") or []) if ask.get("story") and (m.get("story") or {}).get("id") == ask["story"]), None)
    if m is not None:
        m["impressions"] = [rec]
        if ids != ["ordinary"]:
            from systems.dialogue_memory import render
            m["impression_text"] = f"It was {names}" + (f": {str(why).strip()}" if why else ".")
            render(m, base=f"{m.get('base_text') or m.get('text')} {m['impression_text']}")
    return ids


def outcome(world, nd):
    """What living up to it, or not, leaves behind: the expectation's own template, else what goes for any agreement or any
    expectation (definitions.json expectation_outcomes)."""
    from systems.meters import section
    every = section(world, "expectation_outcomes")
    own = (section(world, "expectation_templates").get(nd.get("template_id")) or {}).get("impressions")
    return own or nd.get("impressions") or every.get("agreement" if nd.get("agreement") else "expectation") or {}


SAME_OUTCOME_S = 12 * HOUR


def lived_up(c, world, nd, met, others=(), importance=None, blamed=()):
    """c did (met) or didn't do what was expected of them (systems/expectations.py), or what they had agreed to
    (social/contracts.py). How they see themselves for it, and how those it was owed to see them. blamed: whose doing it was that
    c's own expectation wasn't met -- c is let down by them, and doesn't blame themselves."""
    try:
        now, how, spec = world.get("tick", 0), "met" if met else "failed", outcome(world, nd)
        what = str(nd.get("label") or str(nd.get("template_id") or "it").replace("_", " ")).strip().rstrip(".")
        ref = (nd.get("agreement") or {}).get("contract_id") or nd.get("template_id") or what
        seen, key = c.setdefault("_outcomes_seen", {}), f"{ref}:{how}"
        if now - seen.get(key, -DAY) < SAME_OUTCOME_S:    # one miss, told in two ways (the expectation, and the agreement)
            return
        for k in [k for k, t in seen.items() if now - t >= DAY]:
            del seen[k]
        seen[key] = now
        weight, chars = _n(importance or 3) / 3, world.get("characters") or {}

        def scaled(which):
            return {i: _n(p) * weight for i, p in (spec.get(which) or {}).items()}
        from systems.meters import impressed
        if not blamed and _able(c):
            ids = scaled(f"self_{how}")
            impressed(c, world, ids, f"{'did' if met else 'did not do'} it: {what}")
            if ids and not met:
                from brain.memory import store_memory
                names = " and ".join(_name(world, i) for i in ids)
                store_memory(c, f"I didn't live up to it: {what}. It left me feeling {names}.", importance=0.35, tags=["impression"], tick=now,
                             source="internal", impressions=[{"about": c["id"], "ids": list(ids), "why": what}])
        pairs = [(c, chars[b]) for b in blamed if b in chars] or [(chars[o], c) for o in others if o in chars and o != c["id"]]
        for observer, subject in pairs:
            if _able(observer):
                leave(observer, subject, world, scaled(f"others_{how}"),
                      f"{'did what they were supposed to' if met else 'let me down'}: {what}", what, remember=not met)
    except Exception as exc:                              # noqa: BLE001
        print(f"[impressions] lived up {c.get('id')}: {exc!r}")


def _name(world, i):
    return str((templates(world).get(i) or {}).get("name") or i).lower()


def leave(c, other, world, strengths, why, of_, remember=True):
    """An impression that needs no judging: {impression: percent} on c, about other."""
    from systems.meters import impressed
    t, young = templates(world), min(_n(c.get("age") or 30), _n(other.get("age") or 30)) < 18
    strengths = {i: p for i, p in strengths.items() if i in t and not (young and t[i].get("adult"))}
    if not strengths:
        return
    r, ids = of(c, other["id"]), list(strengths)
    r["log"] = (r["log"] + [{"tick": world.get("tick", 0), "how": "expected", "ids": ids, "why": why, "of": of_}])[-LOG_KEPT:]
    impressed(c, world, strengths, f"{_first(other)} {why}")
    if remember:
        _with_the_memory(c, other, world, ids, why, {"how": "expected", "what": "", "of": f"counted on {_first(other)} for this: {of_}"}, [])


def apply(c, other, world, got, ask):
    """The impressions they were left with: remembered about that person, and what each does to their meters."""
    allowed = choices(world, c, other)
    ids = [i for i in got.get("impressions") or [] if i in allowed]
    if not ids:
        return []
    from systems.belief_bias import leanings
    from systems.conviction import impressed as sure
    found = leanings(c, other, world, ask.get("tags"), allowed)
    beliefs = [o["name"] for o in found if any(o["impressions"].get(i, 0) > 0 for i in ids)]
    sure(c, world, found, ids, _first(other))             # it bears them out, or it doesn't
    r = of(c, other["id"])
    r["log"] = (r["log"] + [{"tick": ask["tick"], "how": ask["how"], "ids": ids, "why": got.get("why"), "of": ask["of"],
                          **({"beliefs": beliefs} if beliefs else {})}])[-LOG_KEPT:]
    if got.get("political"):
        try:
            from systems.politics_personal import made_a_point
            made_a_point(c, other, world, got, ask.get("conv"), ask["what"], ask.get("talk"))
        except Exception as exc:                          # noqa: BLE001
            print(f"[impressions] politics: {exc!r}")
    from systems.meters import impressed
    impressed(c, world, ids, f"{_first(other)}: {got.get('why') or ask['of']}", witnessed=ask["how"] == "witnessed")
    _with_the_memory(c, other, world, ids, got.get("why"), ask, beliefs)
    return ids


def _with_the_memory(c, other, world, ids, why, ask, beliefs):
    """Kept with the memory of what it was about: the one of that conversation, else one of its own."""
    t = templates(world)
    names = " and ".join(str((t.get(i) or {}).get("name") or i).lower() for i in ids)
    said = f"{_first(other)} came across as {names}" + (f": {str(why).strip()}" if why else ".")
    rec = {"about": other["id"], "ids": ids, "why": why, **({"beliefs": beliefs} if beliefs else {})}
    m = next((m for m in reversed(c.get("memories") or []) if ask.get("conv") and m.get("conv_id") == ask["conv"]), None)
    if m is not None:
        old = m.get("impression_text")
        base = str(m.get("base_text") or m.get("text") or "")
        if old:
            base = base.replace(" " + old, "")
        m["impressions"] = [x for x in m.get("impressions") or [] if x["about"] != other["id"]] + [rec]
        if ids != ["ordinary"]:
            from systems.dialogue_memory import render
            m["impression_text"] = said
            render(m, base=f"{base} {said}")
            m["importance"] = max(_n(m.get("importance")), 0.4)
    elif ids != ["ordinary"]:
        from brain.memory import store_memory
        seen = ask["what"].splitlines()[-1].lstrip("- ") if ask["how"] == "witnessed" and not ask["of"].startswith("overheard") else ask["of"]
        if seen.startswith(_first(c) + " "):
            seen = seen[len(_first(c)) + 1:]
        store_memory(c, f"I {seen[:160].rstrip('.')}. {said}", importance=0.35, tags=["impression"], people=[other["id"]],
                     tick=world.get("tick", 0), source="internal", impressions=[rec])


# ── conversations ─────────────────────────────────────────────────────────────────────────────────────────────────────

def take_overheard(world, conv_id, participants):
    """A conversation is over: what others caught of it, {character id: what}."""
    out = {}
    for c in (world.get("characters") or {}).values():
        box = c.get("_overheard")
        if box:
            got = box.pop(conv_id, None)
            if got and c.get("id") not in participants:
                out[c["id"]] = got
            if not box:
                del c["_overheard"]
    return out


def give_back(world, conv_id, overheard):
    """It wasn't over after all."""
    for cid, got in (overheard or {}).items():
        c = (world.get("characters") or {}).get(cid)
        if c:
            c.setdefault("_overheard", {}).setdefault(conv_id, got)


def tags_of(entry, tags):
    """What a conversation was about and how it went, as the reader has it: what beliefs go by."""
    t = tags or {}
    return [*(t.get("tags") or []), *(t.get("interaction_tags") or []), t.get("opening"), t.get("tone"), t.get("subject"),
            entry.get("topic") if isinstance(entry.get("topic"), str) else None]


def talked(world, conv, lines, participants, tags=(), overheard=None):
    """A conversation has been read (systems/conversation_archive.py): the whole of it, judged by each who was in it. With more
    than two, of whoever else spoke most. tags: what it was about."""
    chars = world.get("characters") or {}
    if len({l.get("speaker") for l in lines}) < 2:
        return
    text = "\n".join(f"{_first(chars.get(l.get('speaker')))}: {l.get('utterance')}" for l in lines[-40:])
    for pid in participants:
        n = {}
        for l in lines:
            if l.get("speaker") != pid and l.get("speaker") in chars:
                n[l["speaker"]] = n.get(l["speaker"], 0) + 1
        if n and pid in chars:
            who = max(n, key=n.get)
            evaluate(chars[pid], chars[who], world, "conversation", text, f"talking with {_first(chars[who])}", conv.get("id"), tags, conv.get("talk"))
    for cid, got in (overheard or {}).items():
        if cid in chars:
            _judge_overheard(chars[cid], world, got, participants, tags)


def heard(c, world, speaker, speech, clarity):
    """brain/perception.py: a line that wasn't said to them, heard this clearly."""
    line = str(speech.get("utterance") or "").strip()
    if speech.get("speech_act") in CALLS:
        return
    last, at = c.setdefault("_heard_line", {}), [speech.get("tick") or speech.get("expires_at_tick"), line[:40]]
    if last.get(speaker["id"]) == at:                     # the same words, still in the air
        return
    if not line or clarity < CLEAR_ENOUGH or speech.get("target") == c["id"] or not _able(c) or (c.get("activity") or {}).get("type") == "sleep":
        return
    last[speaker["id"]] = at
    from systems.meters import talking
    conv = talking(speaker, world)
    if conv:
        conv_id = conv["id"]
        if c["id"] in conv.get("participants") or []:
            return
        box = c.setdefault("_overheard", {})
        if conv_id not in box:                            # it puts the topic on their mind
            from systems.topic_lists import overheard
            overheard(c, world, conv)
        got = box.setdefault(conv_id, {"tick": world.get("tick", 0), "lines": []})
        if not any(l[2] == line and l[0] == speaker["id"] for l in got["lines"][-6:]):
            got["lines"].append([speaker["id"], _first(speaker), line[:240]])
            del got["lines"][:-30]
        for k in list(box)[:-4]:
            del box[k]
    else:
        _notice(c, world, speaker, "heard", f'heard {_first(speaker)} say: "{line[:240]}"', line)


def _judge_overheard(c, world, got, participants, tags=()):
    lines, me = got["lines"], _first(c).lower()
    if len(lines) < OVERHEARD_LINES or not _room_today(c, world):
        return
    chars = world.get("characters") or {}
    about_me = [l for l in lines if me in str(l[2]).lower().replace("'s", " ").replace(",", " ").replace(".", " ").split()]
    who = [l[0] for l in (about_me or lines) if l[0] in chars]
    if not who:
        return
    pid = max(set(who), key=who.count)
    rest = " and ".join(_first(chars.get(p)) for p in participants if p != pid) or "someone"
    evaluate(c, chars[pid], world, "about_me" if about_me else "witnessed",
             f"{_first(chars[pid])} talking with {rest} (parts of it):\n" + "\n".join(f"{n}: {t}" for _, n, t in lines),
             f"overheard {_first(chars[pid])} and {rest}", tags=tags)


# ── what they see others do ───────────────────────────────────────────────────────────────────────────────────────────

def saw(c, world, other):
    """brain/perception.py, for everyone in view: what they are doing, once a day per person and activity."""
    act = other.get("activity") or {}
    what = act.get("type")
    if not what or other is c or act.get("phase") == "walking" or not _able(c) or (c.get("activity") or {}).get("type") == "sleep":
        return
    from systems.meters import activity
    spec = activity(what, world, act)
    if not spec or spec.get("category") in ("sexual", "private"):
        return
    from systems.belief_bias import matters
    tags = [what, act.get("hobby"), spec.get("category"), *(spec.get("tags") or [])]
    if spec.get("noteworthy", True) is False and not matters(c, other, world, tags):
        return
    now, seen = world.get("tick", 0), c.setdefault("_judged_seen", {})
    key = f"{other['id']}|{act.get('hobby') or what}"
    if now - seen.get(key, -DAY) < DAY:
        return
    seen[key] = now
    for k in [k for k, t in seen.items() if now - t >= DAY]:
        del seen[k]
    label = str(act.get("label") or spec.get("name") or what).replace("_", " ").lower()
    with_ = [(world.get("characters") or {}).get(p) for p in act.get("participants") or [] if p != other["id"]]
    together = " with " + " and ".join(_first(p) for p in with_ if p) if any(with_) else ""
    _notice(c, world, other, "saw", f"saw {_first(other)}: {label}{together}", tags=tags)


def _notice(c, world, other, how, text, line=None, tags=()):
    now, box = world.get("tick", 0), c.setdefault("_to_judge", {})
    q = box.setdefault(other["id"], [])
    if any(x["text"] == text for x in q):
        return
    me = _first(c).lower()
    q.append({"tick": now, "how": how, "text": text, "tags": [t for t in tags if t], **({"me": True} if line and me in line.lower().split() else {})})
    del q[:-12]
    if len(q) >= TOGETHER:
        _think(c, world, other["id"])


def _room_today(c, world):
    day, d = world.get("tick", 0) // DAY, c.setdefault("_judged_today", {"day": -1, "n": 0})
    if d["day"] != day:
        d.update(day=day, n=0)
    if d["n"] >= A_DAY:
        return False
    d["n"] += 1
    return True


def _think(c, world, other_id):
    q = (c.get("_to_judge") or {}).pop(other_id, None)
    other = (world.get("characters") or {}).get(other_id)
    if q and other and _room_today(c, world):
        evaluate(c, other, world, "about_me" if any(x.get("me") for x in q) else "witnessed", "\n".join(f"- {_first(c)} {x['text']}" for x in q),
                 q[-1]["text"], tags=[t for x in q for t in x.get("tags") or []])


def think_over(c, world):
    """systems/meters.py, with the rest of their minute: what has waited long enough is judged."""
    now = world.get("tick", 0)
    for oid, q in list((c.get("_to_judge") or {}).items()):
        if q and now - q[0]["tick"] >= WAIT_S:
            _think(c, world, oid)
    if "_to_judge" in c and not c["_to_judge"]:
        del c["_to_judge"]


def view(c, world):
    """For the Persona tab: the latest, and about whom."""
    chars, t = world.get("characters") or {}, templates(world)
    out = []
    for oid, r in (c.get("impressions") or {}).items():
        if r.get("log") and oid in chars:
            out.append({"id": oid, "name": chars[oid].get("name"),
                        "log": [{"tick": e["tick"], "of": e["of"], "why": e.get("why"), "how": e["how"], "beliefs": e.get("beliefs") or [],
                                 "names": [(t.get(i) or {}).get("name", i) for i in e["ids"]]} for e in reversed(r["log"][-6:])]})
    return sorted(out, key=lambda x: -x["log"][0]["tick"])


# ── once, for a world from before 2026-12-31 ──────────────────────────────────────────────────────────────────────────

def _keep_aside(dropped):
    """What tidy() took out, in a file beside the code, so it can be put back."""
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tidied_impressions.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dropped, f, ensure_ascii=False, indent=1, default=str)


def tidy(world):
    """What was held against people for calling a name or doing the dishes goes, with the tally's "expects": the impressions of merely
    seen or overheard things that move anger, and the memories made of them. What was said between two people stays. Returns how many."""
    if world.get("_impressions_tidied"):
        return 0
    t, n = templates(world), 0
    if not t:
        return 0
    harsh = {i for i, s in t.items() if _n((s.get("meters") or {}).get("anger")) > 0}

    def unfair(e):
        return (e.get("how") in ("witnessed", "about_me") and harsh & set(e.get("ids") or []) and not str(e.get("of") or "").startswith("overheard"))

    def made_of_it(m):
        return ("impression" in (m.get("tags") or []) and str(m.get("text") or "").startswith(("I heard ", "I saw "))
                and any(harsh & set(x.get("ids") or []) for x in m.get("impressions") or []))
    dropped = {cid: {"impressions": {o: dict(r, log=[e for e in r.get("log") or [] if unfair(e)]) for o, r in (c.get("impressions") or {}).items()},
                     "memories": [m for m in c.get("memories") or [] if made_of_it(m)]} for cid, c in (world.get("characters") or {}).items()}
    if any(d["memories"] or any(r["log"] or r.get("expects") for r in d["impressions"].values()) for d in dropped.values()):
        _keep_aside(dropped)
    for c in (world.get("characters") or {}).values():
        for r in (c.get("impressions") or {}).values():
            r.pop("expects", None)
            keep = [e for e in r.get("log") or [] if not unfair(e)]
            n += len(r.get("log") or []) - len(keep)
            r["log"] = keep
        if c.get("memories"):
            c["memories"] = [m for m in c["memories"] if not made_of_it(m)]
        for k in ("_to_judge", "_judging"):
            c.pop(k, None)
    world["_impressions_tidied"] = True
    print(f"[impressions] tidied: {n} of merely seen or heard things dropped")
    return n
