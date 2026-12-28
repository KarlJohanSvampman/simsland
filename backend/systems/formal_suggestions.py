"""
systems/formal_suggestions.py -- a household question put to a scheduled vote.

ACTION formal_suggestion | the household | the problem or suggestion, in words. It becomes a problem statement and 2-4
alternatives: standard ones with their consequences in numbers for a plan or the budget (systems/household_budget.py
budget_alternatives / plan_alternatives), otherwise written from the sim's words (llm/household_decisions.py).

  voters      the household's adults; teenagers are heard (advisory) but don't count -- on a plan about them (their
              college) what they said is put first in what the voters hear. A one-adult household decides at once.
  meeting     the first time all voters are free in the next three days (evenings first), in each voter's calendar
              (systems/dated_plans.py, activity "household_meeting"); everyone is told what it's about.
  the vote    at the meeting each voter at home casts a vote (one bg_llm call each, hearing what the ones before said);
              a voter can also cast it themselves (ACTION cast_vote). Majority wins; a tie goes to the cautious
              choice (not now / keep, else the cheapest). Fewer than half there: put off once, then dropped.
  outcome     the winner's effects are applied (the budget, a plan's funding, a loan, a stock sale -- or, for any
              other question, the decision is kept as a household decision in everyone's prompt); everyone
              remembers the result and how each voted, and one who lost on something they cared about is sore.
"""

from systems.states import mind
import random

from core import scheduler as _scheduler

OWNER = "formal_suggestions"
SWEEP_S = 60
MEETING_MIN = 30
SLOT_DAYS = 3
EVENING = (18 * 60, 21 * 60 + 30)
DAYTIME = (9 * 60, 22 * 60)
VOTE_AFTER_MIN = 10              # votes are cast this long into the meeting
CAUTIOUS = ("none", "keep")


def _hb():
    from systems import household_budget
    return household_budget


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def suggestions(world):
    return world.setdefault("formal_suggestions", {})


def open_for(world, h):
    return [s for s in suggestions(world).values() if s["household_id"] == h.get("id")
            and s["status"] in ("scheduled", "meeting")]


# ── raising one ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _alternatives_from_words(world, c, h, text):
    hb = _hb()
    req = {"id": c["id"], "name": c.get("name"), "text": str(text)[:400],
           "voters": [a.get("name") for a in hb.adults(world, h)],
           "income": hb.budget(world, h)["income_monthly"], "savings": hb.savings_balance(world, h)}
    from llm.household_decisions import structure_suggestion
    from llm.llm_gate import run_llm_call
    out = run_llm_call(structure_suggestion(req)) or {}
    alts = [str(a).strip()[:140] for a in out.get("alternatives") or [] if str(a).strip()][:4]
    if len(alts) < 2:
        alts = [str(text)[:140], "Leave things as they are"]
    return (str(out.get("statement") or text)[:300],
            [{"id": chr(97 + i), "label": a, "effects": {}} for i, a in enumerate(alts)])


def _subject_from_words(world, h, text):
    """A plan the words name, or the budget."""
    t = str(text or "").lower()
    from systems import life_plans
    for p in life_plans.plans(h).values():
        if p["stage"] in ("estimated", "researching", "idea") and life_plans.matches(p, t):
            return {"kind": "life_plan", "id": p["id"]}
    if any(w in t for w in ("budget", "saving", "savings", "spend", "money")):
        return {"kind": "budget"}
    return None


def raise_suggestion(c, world, text="", subject=None, statement=None, alternatives=None):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h:
        _tell(c, "You don't have a household to put that to.")
        return None
    subject = subject or _subject_from_words(world, h, text)
    for s in open_for(world, h):
        if subject and s.get("subject") == subject:
            _tell(c, f"That's already on the table -- {s['statement']}")
            return s
    if alternatives is None:
        if subject and subject["kind"] == "budget":
            alternatives = hb.budget_alternatives(world, h)
            statement = statement or (str(text).strip() or "What should our household budget be?")
        elif subject and subject["kind"] == "life_plan":
            from systems import life_plans
            plan = life_plans.plans(h).get(subject["id"])
            alternatives = hb.plan_alternatives(world, h, plan)
            est = (plan.get("estimate") or {}).get("total") or 0
            statement = statement or f"How do we pay for {plan['title']} (about ${est:.0f})?"
            life_plans.set_stage(world, plan, "proposed", f"put to a vote by {c.get('name')}")
        else:
            statement, alternatives = _alternatives_from_words(world, c, h, text)
    voters = [a["id"] for a in hb.adults(world, h)]
    s = {"id": f"fs_{random.randrange(16 ** 6):06x}", "household_id": h["id"], "raised_by": c["id"],
         "statement": statement, "subject": subject, "alternatives": alternatives,
         "voters": voters, "advisory": [t["id"] for t in hb.teens(world, h)],
         "meeting": None, "status": "scheduled", "votes": {}, "heard": [], "result": None,
         "tick": world.get("tick", 0), "rescheduled": 0}
    suggestions(world)[s["id"]] = s
    if len(voters) <= 1:                                   # one adult: decide now
        s["meeting"] = {"date": None, "start": None, "now": True}
        _tell(c, f"It's your call: {statement} -- " + "; ".join(a["label"] for a in alternatives) + ".")
        return s
    if not schedule(world, s):
        _tell(c, "You couldn't find a time when everyone's free to talk it over in the next few days.")
        s["status"] = "dropped"
        return s
    return s


def schedule(world, s):
    from systems import dated_plans as DP
    from datetime import timedelta
    chars = world.get("characters") or {}
    voters = [chars[v] for v in s["voters"] if v in chars]
    now = DP.now_minutes(world) + 30
    t = DP.today(world)
    for window in (EVENING, DAYTIME):
        for i in range(SLOT_DAYS):
            date = (t + timedelta(days=i)).isoformat()
            lo, hi = window
            start = max(lo, now) if i == 0 else lo
            while start + MEETING_MIN <= hi:
                start = DP.free_slot(voters[0], world, date, start, hi, MEETING_MIN)
                if start is None:
                    break
                if all(DP.is_free(v, world, date, start, start + MEETING_MIN) for v in voters[1:]):
                    _book(world, s, voters, date, start)
                    return True
                start += DP.STEP_MIN
    return False


def _book(world, s, voters, date, start):
    from systems import dated_plans as DP
    chars = world.get("characters") or {}
    s["meeting"] = {"date": date, "start": DP.hhmm(start), "end": DP.hhmm(start + MEETING_MIN)}
    who = (chars.get(s["raised_by"]) or {}).get("name", "Someone")
    choices = "; ".join(a["label"] for a in s["alternatives"])
    for v in voters:
        DP.add(v, world, {"date": date, "start": s["meeting"]["start"], "end": s["meeting"]["end"],
                          "activity": "household_meeting", "label": f"Household meeting: {s['statement']}",
                          "source": "formal_suggestion", "suggestion_id": s["id"]})
        _tell(v, f"{who} wants the household to decide: {s['statement']} Meeting {date} at {s['meeting']['start']}. "
                 f"The choices: {choices}.")
    for tid in s["advisory"]:
        if tid in chars:
            _tell(chars[tid], f"{who} wants the household to decide: {s['statement']} ({date} at "
                              f"{s['meeting']['start']}). You can say what you think, but the grown-ups vote.")


# ── the meeting and the vote ─────────────────────────────────────────────────────────────────────────────────────────

def on_meeting(c, world, block):
    """systems/scheduling.py: c's household_meeting block has started."""
    s = suggestions(world).get(block.get("suggestion_id"))
    if not s or s["status"] not in ("scheduled", "meeting"):
        return None
    s["status"] = "meeting"
    from brain.intentions import add_intention
    add_intention(c, {"type": "attend_meeting", "category": "social", "priority": 60, "source": "formal_suggestion",
                      "reason": f"The household meeting is now: {s['statement']} Be at home and say what you think."})
    return s


def _present(world, s, c):
    hb = _hb()
    h = (world.get("households") or {}).get(s["household_id"]) or {}
    if c.get("off_grid") or c.get("inside_venue") or c.get("travel_state"):
        return False
    homes = set(h.get("building_ids") or []) | ({h["home_id"]} if h.get("home_id") else set())
    return bool(c.get("building_id")) and (not homes or c.get("building_id") in homes) and hb is not None


def _money(world, s):
    hb = _hb()
    h = (world.get("households") or {}).get(s["household_id"]) or {}
    b = hb.budget(world, h)
    return {"income": b["income_monthly"], "savings": hb.savings_balance(world, h)}


def _vote_req(world, s, c):
    req = {"id": c["id"], "name": c.get("name"), "traits": list(c.get("traits") or []), "emotion": mind(c),
           "statement": s["statement"], "alternatives": [{"id": a["id"], "label": a["label"]}
                                                       for a in s["alternatives"]],
           "heard": list(s["heard"]), **_money(world, s)}
    return req


def cast(world, s, c, choice, why=""):
    ids = {a["id"] for a in s["alternatives"]}
    if choice not in ids:
        labels = {a["label"].lower(): a["id"] for a in s["alternatives"]}
        low = str(choice or "").lower()
        choice = next((i for lbl, i in labels.items() if low and (low in lbl or lbl in low)), None)
    if choice is None:
        return False
    s["votes"][c["id"]] = {"choice": choice, "why": str(why or "")[:160]}
    label = next(a["label"] for a in s["alternatives"] if a["id"] == choice)
    s["heard"].append(f"{c.get('name')}: {label}" + (f" -- \"{why}\"" if why else ""))
    return True


def cast_vote_action(c, world, words):
    """ACTION cast_vote: the voter's own choice, at (or before) the meeting."""
    hb = _hb()
    h = hb.household_of(world, c)
    s = next((s for s in open_for(world, h or {}) if c["id"] in s["voters"]), None) if h else None
    if not s:
        _tell(c, "There's no household vote open.")
        return False
    if not cast(world, s, c, words, ""):
        _tell(c, "Pick one of the choices: " + "; ".join(a["label"] for a in s["alternatives"]) + ".")
        return False
    _tell(c, "You've cast your vote.")
    return True


def _teen_views(world, s):
    """Teenagers say their piece first; on a plan about them it carries weight."""
    chars = world.get("characters") or {}
    about = None
    if (s.get("subject") or {}).get("kind") == "life_plan":
        from systems import life_plans
        h = (world.get("households") or {}).get(s["household_id"]) or {}
        plan = life_plans.plans(h).get(s["subject"]["id"]) or {}
        about = (plan.get("details") or {}).get("for_id")
    for tid in s["advisory"]:
        t = chars.get(tid)
        if t and _present(world, s, t) and not any(x.startswith(t.get("name", "?")) for x in s["heard"]):
            pref = next((a for a in s["alternatives"] if a["id"] not in CAUTIOUS), s["alternatives"][0])
            weight = " (it's about them -- listen)" if tid == about else ""
            s["heard"].insert(0, f"{t.get('name')} (not voting){weight}: would like \"{pref['label']}\"")


def _tally(s):
    counts = {}
    for v in s["votes"].values():
        counts[v["choice"]] = counts.get(v["choice"], 0) + 1
    if not counts:
        return None
    best = max(counts.values())
    tied = [a["id"] for a in s["alternatives"] if counts.get(a["id"]) == best]
    if len(tied) == 1:
        return tied[0]
    for safe in CAUTIOUS:
        if safe in tied:
            return safe

    def cost(aid):
        a = next(x for x in s["alternatives"] if x["id"] == aid)
        e = a.get("effects") or {}
        return (e.get("loan") or {}).get("amount", 0) + e.get("savings_monthly", 0) + e.get("investing_monthly", 0)
    return min(tied, key=cost)


def decide(world, s):
    """Count, apply, tell everyone."""
    chars = world.get("characters") or {}
    hb = _hb()
    h = (world.get("households") or {}).get(s["household_id"]) or {}
    win = _tally(s)
    s["status"], s["result"] = "decided", win
    alt = next((a for a in s["alternatives"] if a["id"] == win), None)
    done = []
    subject = s.get("subject") or {}
    if alt:
        if subject.get("kind") == "life_plan":
            from systems import life_plans
            plan = life_plans.plans(h).get(subject["id"])
            if plan:
                done = life_plans.on_decided(world, h, plan, alt, s)
        else:
            done = hb.apply_effects(world, h, alt.get("effects") or {}, s)
        if not subject or subject.get("kind") not in ("life_plan", "budget"):
            h.setdefault("decisions", []).append({"tick": world.get("tick", 0), "question": s["statement"],
                                                  "decided": alt["label"]})
            del h["decisions"][:-10]
    how = ", ".join(f"{(chars.get(v) or {}).get('name', v)}: "
                    f"{next(a['label'] for a in s['alternatives'] if a['id'] == x['choice'])}"
                    for v, x in s["votes"].items())
    summary = f"The household decided -- {s['statement']} -> {alt['label'] if alt else 'nothing'}" + \
        (f" ({'; '.join(done)})" if done else "") + (f". Votes: {how}." if how else ".")
    from brain.memory import store_memory
    for mid in s["voters"] + s["advisory"]:
        m = chars.get(mid)
        if not m:
            continue
        mine = s["votes"].get(mid, {}).get("choice")
        lost = mine is not None and mine != win
        store_memory(m, summary, importance=0.5 if lost else 0.4, tags=["household_decision"] + (["lost_vote"] if lost else []),
                     tick=world.get("tick", 0), source="internal")
        _tell(m, summary + (" You were outvoted." if lost else ""))
        if lost and mine not in CAUTIOUS:
            from systems.meters import felt
            felt(m, world, "outvoted")
    return win


def _submit_votes(world, s):
    from systems import bg_llm
    from llm.household_decisions import cast_vote
    chars = world.get("characters") or {}
    _teen_views(world, s)
    for vid in s["voters"]:
        c = chars.get(vid)
        if not c or vid in s["votes"] or (s["meeting"].get("now") is None and not _present(world, s, c)):
            continue
        bg_llm.submit(f"vote:{s['id']}:{vid}", cast_vote, _vote_req(world, s, c))


def _collect_votes(world, s):
    from systems import bg_llm
    chars = world.get("characters") or {}
    for vid in s["voters"]:
        if vid in s["votes"]:
            continue
        ready, data = bg_llm.take(f"vote:{s['id']}:{vid}")
        if ready and chars.get(vid):
            data = data or {}
            if not cast(world, s, chars[vid], data.get("choice"), data.get("why")):
                cast(world, s, chars[vid], s["alternatives"][0]["id"], "")


def sweep(world, entry=None):
    from systems import dated_plans as DP
    today, now = DP.today_key(world), DP.now_minutes(world)
    chars = world.get("characters") or {}
    for s in list(suggestions(world).values()):
        if s["status"] not in ("scheduled", "meeting"):
            continue
        m = s.get("meeting") or {}
        if m.get("now"):                                   # one adult: decide straight away
            if not s["votes"]:
                _submit_votes(world, s)
                _collect_votes(world, s)
            if s["votes"]:
                decide(world, s)
            continue
        start, end = DP.minutes_of(m.get("start")), DP.minutes_of(m.get("end"))
        due = m.get("date") < today or (m.get("date") == today and now >= start + VOTE_AFTER_MIN)
        over = m.get("date") < today or (m.get("date") == today and now >= end)
        if not due:
            continue
        s["status"] = "meeting"
        present = [v for v in s["voters"] if chars.get(v) and _present(world, s, chars[v])] + \
            [v for v in s["votes"] if v not in s["voters"]]
        if not over:
            _submit_votes(world, s)
            _collect_votes(world, s)
            if all(v in s["votes"] for v in s["voters"] if chars.get(v) and _present(world, s, chars[v])) \
                    and len(s["votes"]) * 2 >= len(s["voters"]):
                decide(world, s)
            continue
        _collect_votes(world, s)
        if len(s["votes"]) * 2 >= len(s["voters"]):
            decide(world, s)
        elif s["rescheduled"] < 1:
            s["rescheduled"] += 1
            s["status"], s["votes"], s["heard"] = "scheduled", {}, []
            if not schedule(world, s):
                s["status"] = "dropped"
        else:
            s["status"] = "dropped"
            for v in s["voters"]:
                if chars.get(v):
                    _tell(chars[v], f"Not enough of you turned up to decide: {s['statement']} It's dropped for now.")
        del present


# ── the prompt ───────────────────────────────────────────────────────────────────────────────────────────────────────

def prompt_lines(c, world):
    hb = _hb()
    h = hb.household_of(world, c)
    if not h:
        return []
    out = []
    for s in open_for(world, h):
        if c["id"] not in s["voters"] + s["advisory"]:
            continue
        m = s.get("meeting") or {}
        when = "now" if s["status"] == "meeting" or m.get("now") else f"{m.get('date')} at {m.get('start')}"
        voted = s["votes"].get(c["id"])
        line = f"Household vote ({when}): {s['statement']} Choices: " + \
            "; ".join(a["label"] for a in s["alternatives"]) + "."
        if voted:
            line += " You've voted."
        elif c["id"] in s["voters"] and s["status"] == "meeting":
            line += " Cast your vote (cast_vote | the household | your choice)."
        out.append(line)
    for d in (h.get("decisions") or [])[-3:]:
        out.append(f"The household decided: {d['question']} -> {d['decided']}.")
    return out


_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=11)
