"""
social/issues.py -- the problems people have with each other (design sections 6, 9, 11).

An issue is a perceived problem, not an established fact, and it persists: an argument about the dishes doesn't vanish
when the conversation ends -- frustration keeps building on it, and a talk days later picks the same issue back up.

    world["social_issues"][id] = {
        "id", "subject", "description", "category" (CATEGORIES),
        "involved_parties", "affected_parties", "created_by",
        "originating_event_id", "related_contract_id",
        "evidence": [{id, tick, kind, text, by, ref}],      what is known that bears on it
        "positions": {character id: IssuePosition},         each one's own reading of it
        "influences": {character id: [OpinionInfluence]},   who has been shaping that reading
        "status": open | dormant | resolved | reopened,
        "created_at", "resolved_at", "resolution",
        "conversation_ids", "confrontation_ids", "fight_ids",
        "events": [{tick, what, detail, ref}],
    }

    IssuePosition = {"character_id", "position" (their interpretation, in their words), "stance"
                     (favourable | opposed | neutral | uncertain), "confidence" 0..1, "emotional_investment" 0..1,
                     "evidence_ids", "source_ids", "last_updated", "basis" (observed | told | concluded)}

What actually happened (the world's records), what someone observed, what they believe, what they were told and what
they concluded stay apart: a position carries its basis and sources; evidence carries who supplied it.

Each involved character keeps a copy of their issues in c["issue_log"] (the Inspector's Issues tab).
"""

import copy
import uuid

from social.core import clamp, emit, now, chars, name

CATEGORIES = ("unmet_expectation", "broken_promise", "unfair_treatment", "disrespect", "personal_habit",
              "household_responsibility", "relationship_problem", "financial_dispute", "social_norm_violation",
              "ideological_disagreement", "interpersonal_boundary", "abuse_of_authority", "competition",
              "misunderstanding", "betrayal", "public_reputation", "dishonesty", "other")
STANCES = ("favourable", "opposed", "neutral", "uncertain")
LOG_CAP = 40
EVIDENCE_CAP = 40
EVENTS_CAP = 80
DORMANT_AFTER = 14 * 86400          # (kept for older callers) -- see QUIET_AFTER
QUIET_AFTER = 5 * 86400             # not talked about for this long and not still eating at them: it goes quiet
STILL_FRUSTRATED = 25               # frustration over it (social/frustration.py) that keeps an untalked issue open
MAX_OPEN = 6                        # open issues a person carries at once; past that the least pressing go quiet
TALKED = ("conversation", "position", "confrontation", "fight", "opened", "reopened")   # events that count as it being
                                                                                       # dealt with, not just added to
# how much a kind of problem weighs, for keeping the pressing ones (the user, 2026-12-14: "prioritize so less important
# things fall out to make place for more relevant issues")
_CATEGORY_WEIGHT = {"betrayal": 16, "interpersonal_boundary": 12, "abuse_of_authority": 12, "dishonesty": 10,
                    "relationship_problem": 8, "broken_promise": 8, "financial_dispute": 7, "disrespect": 6,
                    "unfair_treatment": 5, "public_reputation": 5, "household_responsibility": 4,
                    "unmet_expectation": 4, "ideological_disagreement": 3, "misunderstanding": 3,
                    "social_norm_violation": 3, "personal_habit": 2, "competition": 2, "other": 1}

# grievance event types (systems/grievances.py) -> the kind of problem they are
_GRIEVANCE_CATEGORY = {
    "partner_avoidance": "relationship_problem", "partner_selfish": "relationship_problem",
    "misunderstood_remark": "relationship_problem",
    "insulted": "disrespect", "disrespected": "disrespect", "ignored_me": "disrespect", "excluded": "disrespect",
    "threatened": "interpersonal_boundary", "sexual_harassment": "interpersonal_boundary",
    "verbal_harassment": "interpersonal_boundary", "partner_harassed": "interpersonal_boundary",
    "ignored_rejection": "interpersonal_boundary", "restricted_freedom": "abuse_of_authority",
    "betrayed": "betrayal", "flirting_with_partner": "betrayal", "contract_violated": "broken_promise",
    "broke_promise": "broken_promise", "promised_errand_broken": "broken_promise",
    "ate_my_food": "personal_habit", "loud_at_night": "personal_habit", "left_mess": "household_responsibility",
    "neglected_plants": "household_responsibility", "family_dinner_skipped": "unmet_expectation",
    "stole": "financial_dispute", "favor_unreciprocated": "unfair_treatment", "resource_conflict": "competition",
    "lied": "dishonesty", "absence_lie_caught": "dishonesty", "absence_unresolved": "relationship_problem",
    "value_clash": "ideological_disagreement", "identity_shame": "social_norm_violation",
    "life_envy": "competition", "status_envy": "competition", "career_envy": "competition",
    "social_envy": "competition", "opportunity_envy": "competition", "romantic_envy": "competition",
    "romantic_rivalry": "competition", "team_rivalry": "competition", "partner_jealousy": "relationship_problem",
    "fight_loss_humiliation": "public_reputation", "witnessed_transgression": "social_norm_violation",
}


def category_for(event_type):
    return _GRIEVANCE_CATEGORY.get(str(event_type), "other")


def store(world):
    return world.setdefault("social_issues", {})


def get(world, iid):
    return (world.get("social_issues") or {}).get(iid)


# =========================================================
# LIFECYCLE
# =========================================================

def open_issue(world, subject, category, involved, created_by=None, affected=None, description=None,
               origin=None, contract_id=None, tick=None):
    iid = f"issue_{uuid.uuid4().hex[:8]}"
    issue = {
        "id": iid, "subject": str(subject or "something")[:90], "description": str(description or "")[:400],
        "category": category if category in CATEGORIES else "other",
        "involved_parties": sorted({p for p in involved if p}), "affected_parties": sorted({p for p in (affected or []) if p}),
        "created_by": created_by, "originating_event_id": origin, "related_contract_id": contract_id,
        "evidence": [], "positions": {}, "influences": {}, "status": "open",
        "created_at": tick if tick is not None else now(world), "resolved_at": None, "resolution": None,
        "last_activity": now(world), "conversation_ids": [], "confrontation_ids": [], "fight_ids": [], "events": [],
    }
    store(world)[iid] = issue
    event(world, issue, "opened", f"{issue['subject']} ({issue['category'].replace('_', ' ')})")
    emit("SocialIssueCreated", {"issue_id": iid, "parties": issue["involved_parties"], "category": issue["category"]})
    return issue


def between(world, a, b, status=("open", "reopened")):
    return [i for i in store(world).values() if a in i["involved_parties"] and b in i["involved_parties"]
            and (status is None or i["status"] in status)]


def _same_subject(x, y):
    x, y = str(x or "").lower(), str(y or "").lower()
    if not x or not y:
        return False
    if x == y or x in y or y in x:
        return True
    wx, wy = set(w for w in x.split() if len(w) > 3), set(w for w in y.split() if len(w) > 3)
    return bool(wx and wy and len(wx & wy) >= max(1, min(len(wx), len(wy)) // 2))


def find(world, a, b, subject=None, category=None, include_closed=False):
    pool = between(world, a, b, status=None if include_closed else ("open", "reopened", "dormant"))
    for i in sorted(pool, key=lambda i: -(i.get("last_activity") or 0)):
        if subject and _same_subject(i["subject"], subject):
            return i
    if category and category != "other":
        for i in sorted(pool, key=lambda i: -(i.get("last_activity") or 0)):
            if i["category"] == category and i["status"] != "resolved":
                return i
    return None


def _find_own(world, a, subject):
    """An issue only `a` is party to (about someone who isn't in it, say) with much the same subject."""
    pool = [i for i in store(world).values() if i["involved_parties"] == [a] and i["status"] != "resolved"]
    return next((i for i in sorted(pool, key=lambda i: -(i.get("last_activity") or 0))
                 if _same_subject(i["subject"], subject)), None)


def find_or_open(world, involved, subject, category, created_by=None, **kw):
    a, b = (list(involved) + [None, None])[:2]
    issue = find(world, a, b, subject, category) if a and b else (_find_own(world, a, subject) if a else None)
    if issue:
        if issue["status"] in ("dormant", "resolved"):
            reopen(world, issue, f"it came up again: {subject}")
        return issue, False
    issue = open_issue(world, subject, category, involved, created_by=created_by, **kw)
    for cid in issue["involved_parties"]:
        enforce_cap(world, cid, keep=issue["id"])
    return issue, True


def event(world, issue, what, detail=None, ref=None):
    issue["events"].append({"tick": now(world), "what": what, "detail": str(detail or "")[:200], "ref": ref})
    del issue["events"][:-EVENTS_CAP]
    issue["last_activity"] = now(world)
    if what in TALKED:
        issue["last_talked"] = now(world)
    sync(world, issue)


def resolve(world, issue, how, by=None):
    if issue["status"] == "resolved":
        return
    issue["status"] = "resolved"
    issue["resolved_at"] = now(world)
    issue["resolution"] = str(how)[:160]
    event(world, issue, "resolved", how, ref=by)
    from social import frustration
    for a in issue["involved_parties"]:
        c = chars(world).get(a)
        for b in issue["involved_parties"]:
            if c and b != a:
                frustration.calm(c, b, world, 0, issue_id=issue["id"], kind="resolved",
                                 cause=f"settled: {issue['subject']}")
    emit("SocialIssueUpdated", {"issue_id": issue["id"], "status": "resolved", "how": how})


def reopen(world, issue, why):
    issue["status"] = "reopened"
    issue["resolved_at"] = None
    event(world, issue, "reopened", why)
    emit("SocialIssueUpdated", {"issue_id": issue["id"], "status": "reopened", "why": why})
    for cid in issue["involved_parties"]:
        enforce_cap(world, cid, keep=issue["id"])


# =========================================================
# WHAT MATTERS MOST (the cap)
# =========================================================

def _frustration(world, issue, cid):
    from social import frustration
    c = chars(world).get(cid)
    if not c:
        return 0.0
    return max([frustration.value(c, o, world, issue["id"]).get("score", 0.0)
                for o in issue["involved_parties"] if o != cid] or [0.0])


def priority(world, issue, cid):
    """How pressing this issue is for cid: how much they care, how frustrated it has them, how recently it was actually
    talked about, how much bears on it, what kind of problem it is, and a confrontation going on about it."""
    import math
    t = now(world)
    pos = position(issue, cid) or {}
    talked = issue.get("last_talked") or issue.get("created_at") or t
    score = 40 * float(pos.get("emotional_investment", 0.3) or 0.3)
    score += 0.5 * _frustration(world, issue, cid)
    score += 30 * math.exp(-max(0, t - talked) / (4 * 86400))
    score += min(12, len(issue.get("evidence") or []))
    score += _CATEGORY_WEIGHT.get(issue.get("category"), 1)
    try:
        from social import confrontations as X
        if any(issue["id"] == x.get("issue_id") for x in X.active(world)):
            score += 25
    except Exception:                                     # noqa: BLE001
        pass
    return round(score, 1)


def open_for(world, cid):
    return [i for i in store(world).values() if cid in i["involved_parties"] and i["status"] in ("open", "reopened")]


def enforce_cap(world, cid, keep=None):
    """More than MAX_OPEN open at once for cid: the least pressing go quiet (not resolved -- they can come back)."""
    mine = open_for(world, cid)
    if len(mine) <= MAX_OPEN:
        return []
    mine.sort(key=lambda i: (i["id"] == keep, priority(world, i, cid)), reverse=True)
    quiet = []
    for issue in mine[MAX_OPEN:]:
        issue["status"] = "dormant"
        event(world, issue, "set aside", f"{name(world, cid).split(' ')[0]} has more pressing things on their mind")
        quiet.append(issue["id"])
    return quiet


def ranked_between(world, a, b, status=("open", "reopened", "dormant")):
    """The issues between a and b, the most pressing for a first (their prompt)."""
    return sorted(between(world, a, b, status=status), key=lambda i: (i["status"] == "dormant", -priority(world, i, a)))


def resolve_between(world, a, b, how):
    for issue in between(world, a, b):
        resolve(world, issue, how)


def tick_dormancy(world):
    """An open issue nobody has talked about in a while, and that isn't still eating at anyone, goes quiet (it isn't
    resolved; it can come back). Grievances piling onto it no longer keep it open (live 2026-12-14: none of 212
    issues had ever gone quiet -- every small irritation counted as activity -- and 199 were open)."""
    _tidy_once(world)
    t = now(world)
    for issue in store(world).values():
        if issue["status"] not in ("open", "reopened"):
            continue
        talked = issue.get("last_talked") or issue.get("created_at") or t
        if t - talked <= QUIET_AFTER:
            continue
        if any(_frustration(world, issue, cid) >= STILL_FRUSTRATED for cid in issue["involved_parties"]):
            continue
        issue["status"] = "dormant"
        event(world, issue, "went quiet", "nobody has brought it up in days")


def _tidy_once(world):
    """Once, for issues from before the cap: the same subject between the same people merged into the older one, then
    each person's open ones capped."""
    if world.get("_issues_tidied"):
        return
    world["_issues_tidied"] = True
    live = [i for i in store(world).values() if i["status"] != "resolved"]
    live.sort(key=lambda i: i.get("created_at") or 0)
    for n, a in enumerate(live):
        if a["status"] == "resolved":
            continue
        for b in live[n + 1:]:
            if b["status"] == "resolved" or b["involved_parties"] != a["involved_parties"]:
                continue
            if not _same_subject(a["subject"], b["subject"]):
                continue
            for k in ("conversation_ids", "confrontation_ids", "fight_ids"):
                a[k] = list(dict.fromkeys((a.get(k) or []) + (b.get(k) or [])))
            have = {e.get("ref") for e in a["evidence"] if e.get("ref")}
            a["evidence"] = (a["evidence"] + [e for e in b["evidence"] if not e.get("ref") or e["ref"] not in have])[-EVIDENCE_CAP:]
            for cid, pos in (b.get("positions") or {}).items():
                if cid not in a["positions"] or (pos.get("last_updated") or 0) > (a["positions"][cid].get("last_updated") or 0):
                    a["positions"][cid] = pos
            a["last_talked"] = max(a.get("last_talked") or 0, b.get("last_talked") or 0, b.get("created_at") or 0)
            if b["status"] in ("open", "reopened") and a["status"] == "dormant":
                a["status"] = "open"
            b["status"] = "resolved"
            b["resolution"] = f"the same as \"{a['subject']}\""
            b["resolved_at"] = now(world)
            event(world, b, "merged", a["subject"], ref=a["id"])
            event(world, a, "merged in", b["subject"], ref=b["id"])
    for cid in list(chars(world)):
        enforce_cap(world, cid)


# =========================================================
# EVIDENCE AND POSITIONS
# =========================================================

def add_evidence(world, issue, kind, text, by=None, ref=None):
    """Something known that bears on the issue (an incident seen, a grievance, a violation, what someone said)."""
    if ref and any(e.get("ref") == ref for e in issue["evidence"]):
        return None
    ev = {"id": f"ev_{uuid.uuid4().hex[:6]}", "tick": now(world), "kind": kind, "text": str(text)[:200],
          "by": by, "ref": ref}
    issue["evidence"].append(ev)
    del issue["evidence"][:-EVIDENCE_CAP]
    event(world, issue, "evidence", f"{kind.replace('_', ' ')}: {text}", ref=ref)
    return ev


def position(issue, cid):
    return (issue.get("positions") or {}).get(cid)


def set_position(world, issue, cid, text=None, stance=None, confidence=None, investment=None, evidence_ids=None,
                 source_id=None, basis=None, said_to=None):
    """cid's own reading of the issue (in their words), revised -- not replaced by what anyone else thinks."""
    p = issue["positions"].get(cid) or {"character_id": cid, "position": "", "stance": "uncertain", "confidence": 0.4,
                                         "emotional_investment": 0.4, "evidence_ids": [], "source_ids": [],
                                         "last_updated": None, "basis": basis or "concluded", "history": []}
    changed = False
    if text and str(text).strip() and str(text).strip() != p["position"]:
        if p["position"]:
            p["history"].append({"tick": p["last_updated"], "position": p["position"], "stance": p["stance"]})
            del p["history"][:-10]
        p["position"] = str(text).strip()[:240]
        changed = True
    if stance in STANCES and stance != p["stance"]:
        p["stance"] = stance
        changed = True
    if confidence is not None:
        p["confidence"] = round(clamp(float(confidence), 0, 1), 2)
    if investment is not None:
        p["emotional_investment"] = round(clamp(float(investment), 0, 1), 2)
    for e in evidence_ids or []:
        if e not in p["evidence_ids"]:
            p["evidence_ids"].append(e)
    if source_id and source_id not in p["source_ids"]:
        p["source_ids"].append(source_id)
    if basis:
        p["basis"] = basis
    for heard in said_to or []:                      # who has heard them say it (and so knows their side)
        if heard != cid and heard not in p.setdefault("said_to", []):
            p["said_to"].append(heard)
    p["last_updated"] = now(world)
    issue["positions"][cid] = p
    if changed:
        event(world, issue, "position", f"{name(world, cid)}: {p['position']} ({p['stance']})")
    if cid not in issue["involved_parties"] and cid not in issue["affected_parties"]:
        issue.setdefault("bystanders", [])
        if cid not in issue["bystanders"]:
            issue["bystanders"].append(cid)
    sync(world, issue)
    return p


def record_influence(world, issue, observer_id, source_id, source_position, strength):
    """source told observer how they see the issue (design 11.1): kept per issue, and on the influence graph."""
    if not observer_id or not source_id or observer_id == source_id:
        return None
    observer = chars(world).get(observer_id)
    source = chars(world).get(source_id)
    if not observer or not source:
        return None
    trust = ((observer.get("relationships") or {}).get(source_id) or {}).get("trust") or 0
    entry = {"observer_id": observer_id, "source_id": source_id, "issue_id": issue["id"],
             "influence_strength": round(clamp(strength, 0, 1), 2), "source_position": str(source_position)[:200],
             "trust": trust, "evidence_ids": [], "last_influenced": now(world)}
    lst = issue["influences"].setdefault(observer_id, [])
    lst[:] = [x for x in lst if x["source_id"] != source_id] + [entry]
    try:
        from systems.influence import record_influence as graph
        graph(source, observer, round(strength, 2), world)
    except Exception:
        pass
    emit("OpinionInfluenced", {"observer_id": observer_id, "source_id": source_id, "issue_id": issue["id"],
                               "strength": entry["influence_strength"]})
    sync(world, issue)
    return entry


# =========================================================
# FILING
# =========================================================

def file_conversation(world, issue, conv_entry):
    if conv_entry["id"] not in issue["conversation_ids"]:
        issue["conversation_ids"].append(conv_entry["id"])
        event(world, issue, "conversation", (conv_entry.get("tags") or {}).get("subject"), ref=conv_entry["id"])
    ids = conv_entry.setdefault("issue_ids", [])
    if issue["id"] not in ids:
        ids.append(issue["id"])
    if issue["status"] == "dormant":
        issue["status"] = "open"
        for cid in issue["involved_parties"]:
            enforce_cap(world, cid, keep=issue["id"])


def file_fight(world, fight):
    """A fight between two people goes on the issue between them it was about (else their most recent open one,
    else a new one about what the fight was over)."""
    parties = [p for p in fight.get("parties") or [] if p in chars(world)]
    if len(parties) < 2:
        return None
    a, b = parties[:2]
    issue = find(world, a, b, fight.get("topic")) or \
        max(between(world, a, b), key=lambda i: i.get("last_activity") or 0, default=None)
    if issue is None:
        issue = open_issue(world, fight.get("topic") or "a fight", "relationship_problem", parties,
                           created_by=fight.get("aggressor"), tick=fight.get("tick"))
    if fight.get("id") not in issue["fight_ids"]:
        issue["fight_ids"].append(fight.get("id"))
        event(world, issue, "fight", f"{fight.get('topic')}: {str(fight.get('outcome', '')).replace('_', ' ')}"
              + (f", peaked at {fight['peak'].replace('_', ' ')}" if fight.get("peak") else ""), ref=fight.get("id"))
    return issue


def sync(world, issue):
    """Each character involved (or holding a position on it) keeps a copy for the Inspector."""
    who = set(issue["involved_parties"]) | set(issue["affected_parties"]) | set(issue.get("positions") or {})
    for cid in who:
        c = chars(world).get(cid)
        if not c:
            continue
        log = [i for i in c.get("issue_log") or [] if i["id"] != issue["id"]]
        log.append(copy.deepcopy(issue))
        log.sort(key=lambda i: i.get("created_at") or 0)
        c["issue_log"] = log[-LOG_CAP:]


def summary(world, issue, me=None):
    """One line for a character's prompt."""
    others = [name(world, p) for p in issue["involved_parties"] if p != me]
    mine = position(issue, me) if me else None
    line = f"{issue['subject']} ({issue['category'].replace('_', ' ')}, with {', '.join(others) or 'nobody'}, {issue['status']})"
    if mine and mine.get("position"):
        line += f" -- you think: {mine['position']}"
    for pid, p in (issue.get("positions") or {}).items():
        if pid != me and p.get("position") and me in (p.get("said_to") or []):
            line += f"; {name(world, pid).split(' ')[0]} has said: {p['position']}"
    return line
