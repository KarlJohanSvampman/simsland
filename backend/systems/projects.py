"""
systems/projects.py -- projects: the one place for anything a sim, or a group of sims, means to do that recurs or
needs following up (a film two kids are making, a weekly game night, a band, a school assignment, a product at work).
The spec: the Projects doc (claude.ai artifact d522504e), agreed with the user 2026-12-10/11.

  world["projects"][id]   title, description, kind (private | school | work), class (on_demand | recurring |
                          one_time_deadline), state, goal + deadline, leader, members {id: their record}, invitees,
                          intention, shared responsibilities, tasks, rhythm + meetings, agenda, votes, blockers,
                          on_hold, ledger, company_id (work), approvals (a parent's OK), log

  lifecycle   concept (the idea, recruiting) -> planning (brief: agree the plan) -> ongoing (doing it, a hobby)
              <-> inactive (on hold, blocked, or 14 days idle) -> concluded (goal met, deadline, vote, leader ends it;
              a concept nobody joins in 14 days is dropped). A lone sim may go solo: like a join.
  members     role, involvement (0-1: up with meetings, tasks, money, talk; decays when idle; adds to contentment),
              own goals, responsibilities (each an expectation), blockers, contributions, view; at most 5 active
              projects each -- a 6th pauses the one they care least about.
  meetings    a recurring project's standing meeting, or one someone calls, in every member's calendar
              (activity "project_meeting"); the leader runs it (one model call, llm/projects.meeting).
  tasks       set by the leader, or proposed by a member and voted on; assigned or on the open list.
  money       contributions, costs, earnings; a work project's go on its company's books too.
  children    a child member's step that costs money or means going somewhere waits for a parent's OK.
  household   the people a member lives with see the project's meetings and tasks.

Replaces systems/social_projects.py as what sims start and run (its sim-made projects are moved here once); that
module stays underneath only for sports fixtures, hobby sessions and world events.
"""

from systems.states import strain
import random
import re
import uuid

from core import scheduler as _scheduler

OWNER = "projects"
SWEEP_S = 60
DAY = 86400
STATES = ("concept", "planning", "ongoing", "inactive", "concluded")
ACTIVE = ("concept", "planning", "ongoing")
MAX_ACTIVE = 5
CONCEPT_DROP_S = 14 * DAY
IDLE_S = 14 * DAY
PLANNING_S = DAY                  # Planning resolves within a day: a plan is written from what's known
VOTE_S = DAY
MEETING_HOLD_AFTER_MIN = 15       # the meeting is held this long after it starts, with whoever is there
SPEND_VOTE_OVER = 20              # spending the shared money above this needs a vote
CHILD_AGE = 13
LOG_KEPT = 80


# ── basics ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def all_projects(world):
    return world.setdefault("projects", {})


def get(world, pid):
    return all_projects(world).get(pid)


def _chars(world):
    return world.get("characters") or {}


def _first(world, cid):
    c = _chars(world).get(cid) or {}
    return (c.get("name") or "someone").split(" ")[0]


def _tick(world):
    return world.get("tick", 0)


def _today(world):
    from systems import dated_plans as DP
    return DP.today_key(world)


def _age(c):
    try:
        return float(c.get("age") or 30)
    except (TypeError, ValueError):
        return 30.0


def is_child(c):
    return _age(c) < CHILD_AGE


def _tell(c, text):
    c.setdefault("cognition", {}).setdefault("staged_knowledge", []).append(text)


def _remember(world, c, text, importance=0.4, people=None):
    try:
        from brain.memory import store_memory
        store_memory(c, text, importance=importance, tags=["project"], people=people or [], tick=_tick(world),
                     source="internal")
    except Exception:                                     # noqa: BLE001
        pass


def log(world, p, text, by=None):
    p.setdefault("log", []).append({"tick": _tick(world), "date": _today(world), "by": by, "text": str(text)[:300]})
    del p["log"][:-LOG_KEPT]
    p["last_activity_tick"] = _tick(world)


def members(p, active_only=True):
    return [m for m, r in (p.get("members") or {}).items() if not (active_only and r.get("paused"))]


def projects_of(world, cid, states=ACTIVE + ("inactive",)):
    return [p for p in all_projects(world).values() if cid in (p.get("members") or {}) and p["state"] in states]


def invitations_for(world, cid):
    return [p for p in all_projects(world).values() if p["state"] in ACTIVE + ("inactive",)
            and any(i.get("id") == cid and i.get("status") == "invited" for i in p.get("invitees") or [])]


def _member_record(world, role="member"):
    return {"role": role, "involvement": 0.5 if role == "leader" else 0.35, "goals": [], "responsibilities": [],
            "blockers": [], "contributed": 0.0, "tasks_done": 0, "meetings": 0, "view": "", "paused": False,
            "joined_tick": _tick(world), "last_touch_tick": _tick(world)}


def _touch(world, p, cid, amount):
    r = (p.get("members") or {}).get(cid)
    if not r:
        return
    r["involvement"] = round(max(0.0, min(1.0, r.get("involvement", 0.3) + amount)), 3)
    r["last_touch_tick"] = _tick(world)
    if r.get("paused") and amount > 0:                # taking it up again
        r["paused"] = False
        _enforce_cap(world, _chars(world).get(cid))
    p["last_activity_tick"] = _tick(world)


def _set_state(world, p, state, why=""):
    if p["state"] == state:
        return
    before = p["state"]
    p["state"] = state
    p["state_since"] = _tick(world)
    log(world, p, f"{before} -> {state}" + (f": {why}" if why else ""))
    if state == "concluded":
        for cid in list(p.get("members") or {}):
            _drop_expectations(world, p, cid)
            c = _chars(world).get(cid)
            if c:
                _remember(world, c, f"The project \"{p['title']}\" came to an end ({why or 'it is over'}).", 0.5)
                if any(w in str(why).lower() for w in ("done", "finish", "complete", "reached", "success")):
                    from systems.meters import happened
                    happened(c, world, "project_done", f"finished: {p['title']}")
    _sync_hobbies(world, p)


# ── the hobby (or obligation) it is while it's going ────────────────────────────────────────────────────────────────

def _sync_hobbies(world, p):
    for cid in list(p.get("members") or {}):
        c = _chars(world).get(cid)
        if not c:
            continue
        hob = c.setdefault("project_hobbies", [])
        on = p["state"] == "ongoing" and not p["members"][cid].get("paused")
        if on and p["id"] not in hob:
            hob.append(p["id"])
        elif not on and p["id"] in hob:
            hob.remove(p["id"])


# ── starting one ────────────────────────────────────────────────────────────────────────────────────────────────────

_RECURRING = re.compile(r"\b(every|each|weekly|daily|on (mon|tue|wed|thu|fri|sat|sun)\w*s|(mon|tue|wed|thu|fri|sat|sun)\w*days)\b", re.I)
_DEADLINE = re.compile(r"\b(by|before|until|deadline|due)\b", re.I)
_SCHOOL = re.compile(r"\b(school|homework|assignment|class|teacher|science fair|essay|report)\b", re.I)
_WORK = re.compile(r"\b(work|client|business|company|product|launch|customers?|office)\b", re.I)


def _guess(words):
    w = str(words or "")
    kind = "school" if _SCHOOL.search(w) else "work" if _WORK.search(w) else "private"
    cls = "recurring" if _RECURRING.search(w) else "one_time_deadline" if _DEADLINE.search(w) else "on_demand"
    title = re.split(r"[.!?;\n]", w.strip())[0][:60] or "A project"
    return kind, cls, title


_CHORE = re.compile(r"\b(clean(ing)?|tidy(ing)?|tidi|dishes|laundry|vacuum(ing)?|mop(ping)?|dust(ing)?|chores?|housework|"
                    r"declutter(ing)?|organi[sz](e|ing) (the|my|our|his|her) (room|house|closet|stuff))\b", re.I)
_NOT_CHORE = re.compile(r"\b(beach|park|river|community|neighbou?rhood|street|charity|business|campaign|volunteer)\b", re.I)


def is_chore(text):
    """Cleaning the house, tidying a room, the dishes: the household's chores and agreements already cover these, they
    aren't projects (live 2026-12-14: "Cleaning the house" became a project between Pamela and Alexander). A clean-up
    of somewhere public (the beach, the park) still is one."""
    t = str(text or "")
    return bool(_CHORE.search(t)) and not _NOT_CHORE.search(t)


def _household(c):
    return c.get("household_id")


def may_be_in(world, p, c):
    """Who can be in a project together: a child (under CHILD_AGE) only with their own household or children near
    their age; nobody outside the household in a project a child leads, bar children near the leader's age (live
    2026-12-14: Alexander, 6, led a school project with four adults, two of them neighbours; Pamela, 15, and
    Alexander from another house had a project)."""
    others = [_chars(world).get(m) for m in p.get("members") or {} if m != c["id"]]
    others = [o for o in others if o]
    leader = _chars(world).get(p.get("leader")) or c
    near = lambda a, b: abs(_age(a) - _age(b)) <= 4

    def ok(a, b):
        if not (is_child(a) or is_child(b)):
            return True
        if _household(a) and _household(a) == _household(b):
            return True
        if is_child(a) and is_child(b):
            return near(a, b)
        kid, adult = (a, b) if is_child(a) else (b, a)
        if is_child(leader) and _household(adult) == _household(leader) and near(kid, leader):
            return True                                   # a parent helping their child's project, a friend in it
        return False                                      # not with other grown-ups, even if a parent is in it too
    return all(ok(c, o) for o in others)


def start(world, c, words, title=None, kind=None, cls=None, description=None, invite_ids=(), invite_names=(),
          company_id=None, source="action", members_now=()):
    """A new project (Concept), c its leader. Returns it -- or None for a household chore, which isn't one."""
    if is_chore(f"{title or ''} {description or ''} {words or ''}"):
        if source == "action":
            _tell(c, "That's a household chore, not a project: agree it with your household instead.")
        return None
    g_kind, g_cls, g_title = _guess(words)
    pid = f"prj_{uuid.uuid4().hex[:8]}"
    p = {"id": pid, "title": (title or g_title).strip()[:60], "description": (description or str(words or ""))[:300],
         "kind": kind or g_kind, "class": cls or g_cls, "state": "concept", "state_since": _tick(world),
         "goal": None, "deadline": None, "leader": c["id"], "created_by": c["id"], "created_tick": _tick(world),
         "members": {c["id"]: _member_record(world, "leader")}, "invitees": [], "intention": "recruit someone to join",
         "shared": [], "tasks": [], "rhythm": None, "where": _home_of(world, c), "meetings": [], "next_meeting": None,
         "agenda": [], "votes": [], "blockers": [], "on_hold": None, "ledger": [], "company_id": None,
         "approvals": [], "log": [], "source": source, "last_activity_tick": _tick(world)}
    all_projects(world)[pid] = p
    log(world, p, f"{_first(world, c['id'])} started it: {p['description']}", by=c["id"])
    if p["kind"] == "work" and (not _can_work(c, source) or "school" in (p["title"] + p["description"]).lower()):
        p["kind"] = "school" if _age(c) < 19 or "school" in (p["title"] + p["description"]).lower() else "private"
    if p["kind"] == "work":
        _attach_company(world, p, c, company_id)
    for oid in members_now:
        if oid != c["id"] and oid in _chars(world):
            _join(world, p, _chars(world)[oid], quiet=True)
    for oid in invite_ids:
        invite(world, p, c, oid)
    for nm in invite_names:
        _invite_by_name(world, p, c, nm)
    _enforce_cap(world, c)
    _remember(world, c, f"I started a project: {p['title']} -- {p['description']}", 0.5)
    _recruit_intention(world, p)
    if source == "action" and words:
        _submit(world, ("structure", pid), _structure_req(world, p, c, words))
    if len(members(p)) >= 2:
        _set_state(world, p, "planning", "they're in it together")
        _begin_planning(world, p)
    return p


def _can_work(c, source="action"):
    """A work project needs an adult; one picked up from a conversation also needs someone who already has a job
    (live 2026-12-13: a school greenhouse from a chat between Patrick and 6-year-old Alexander was filed as work, a
    company was founded, and Alexander ended up leading it). Starting one on purpose may found a company."""
    if _age(c) < 18:
        return False
    return source != "conversation" or bool((c.get("employment_contract") or {}).get("company_id") or c.get("job"))


def _home_of(world, c):
    return ((world.get("households") or {}).get(c.get("household_id")) or {}).get("home_id") or c.get("building_id")


def _attach_company(world, p, c, company_id=None):
    """A work project belongs to a company: theirs (their employer), the one named, or one they start for it."""
    cos = world.setdefault("companies", {})
    cid = company_id or ((c.get("employment_contract") or {}).get("company_id"))
    if not cid:
        cid = f"co_{uuid.uuid4().hex[:6]}"
        cos[cid] = {"id": cid, "name": f"{p['title']} Co.", "founded_by": c["id"], "owner_id": c["id"],
                    "founded_tick": _tick(world), "kind": "sim_company", "employees": [c["id"]]}
        log(world, p, f"{_first(world, c['id'])} started a company for it: {cos[cid]['name']}", by=c["id"])
    co = cos.setdefault(cid, {"id": cid})
    co.setdefault("projects", [])
    if p["id"] not in co["projects"]:
        co["projects"].append(p["id"])
    co.setdefault("ledger", [])
    p["company_id"] = cid


def _recruit_intention(world, p):
    leader = _chars(world).get(p["leader"])
    if not leader or p["state"] != "concept":
        return
    who = [i.get("name") for i in p.get("invitees") or [] if i.get("status") in ("invited", "to_ask")]
    from brain.intentions import add_intention
    add_intention(leader, {"type": f"recruit_{p['id']}", "category": "social", "priority": 40, "source": OWNER,
                           "reason": f"find someone to join your project \"{p['title']}\""
                                     + (f" (you wanted to ask {', '.join(who)})" if who else "")
                                     + " -- invite_to_project, or go_solo if you'll do it alone"})


# ── who's in ────────────────────────────────────────────────────────────────────────────────────────────────────────

def invite(world, p, by, oid, quiet=False):
    o = _chars(world).get(oid)
    if not o or oid in (p.get("members") or {}) or not may_be_in(world, p, o):
        return False
    for i in p["invitees"]:
        if i.get("id") == oid:
            if i["status"] == "declined":
                return False
            i["status"] = "invited"
            break
    else:
        p["invitees"].append({"id": oid, "name": o.get("name"), "status": "invited", "by": by["id"], "tick": _tick(world)})
    log(world, p, f"{_first(world, by['id'])} invited {_first(world, oid)}", by=by["id"])
    if not quiet:
        _tell(o, f"{by.get('name', 'Someone')} asked you to join their project \"{p['title']}\": {p['description']} "
                 f"(join_project to say yes, decline_project to say no).")
        from brain.intentions import add_intention
        add_intention(o, {"type": f"answer_project_{p['id']}", "category": "social", "priority": 35, "source": OWNER,
                          "reason": f"{_first(world, by['id'])} asked you to join \"{p['title']}\" -- say yes or no"})
    return True


def _invite_by_name(world, p, by, name):
    """Someone they want to ask: on the grid -> invited; otherwise kept by name from their social circle."""
    nm = str(name or "").strip()
    if not nm:
        return
    oid = _id_by_name(world, nm, by)
    if oid:
        invite(world, p, by, oid)
    elif not any(i.get("name", "").lower() == nm.lower() for i in p["invitees"]):
        p["invitees"].append({"id": None, "name": nm[:60], "status": "to_ask", "by": by["id"], "tick": _tick(world)})


def _id_by_name(world, name, near=None):
    nm = str(name or "").strip().lower()
    if not nm:
        return None
    best = None
    for cid, c in _chars(world).items():
        full = str(c.get("name") or "").lower()
        if nm == full or nm == full.split(" ")[0]:
            if near and c.get("household_id") == near.get("household_id"):
                return cid
            best = best or cid
    return best


def _join(world, p, c, quiet=False):
    if p.get("kind") == "work" and _age(c) < 18:
        return False                                      # children aren't part of work projects
    if c["id"] not in p["members"] and not may_be_in(world, p, c):
        return False
    if c["id"] in p["members"]:
        p["members"][c["id"]]["paused"] = False
        return False
    p["members"][c["id"]] = _member_record(world)
    for i in p["invitees"]:
        if i.get("id") == c["id"]:
            i["status"] = "joined"
    from brain.intentions import remove_intention
    remove_intention(c, f"answer_project_{p['id']}")
    log(world, p, f"{_first(world, c['id'])} joined", by=c["id"])
    if p.get("company_id"):
        emp = world.setdefault("companies", {}).setdefault(p["company_id"], {}).setdefault("employees", [])
        if c["id"] not in emp:
            emp.append(c["id"])
    _enforce_cap(world, c)
    if not quiet:
        leader = _chars(world).get(p["leader"])
        if leader and leader["id"] != c["id"]:
            _tell(leader, f"{c.get('name')} joined your project \"{p['title']}\".")
        _remember(world, c, f"I joined the project \"{p['title']}\" ({p['description']}).", 0.45, [p["leader"]])
    if p["state"] == "concept" and len(members(p)) >= 2:
        _set_state(world, p, "planning", f"{_first(world, c['id'])} joined")
        _begin_planning(world, p)
    elif p["state"] in ("ongoing", "planning"):
        _put_in_calendar(world, p, c)
    _sync_hobbies(world, p)
    return True


def join(world, p, c):
    invited = any(i.get("id") == c["id"] and i.get("status") in ("invited", "to_ask") for i in p["invitees"])
    open_to = invited or c.get("household_id") == (_chars(world).get(p["leader"]) or {}).get("household_id") \
        or c["id"] in ((_chars(world).get(p["leader"]) or {}).get("relationships") or {})
    if not open_to:
        return False
    return _join(world, p, c)


def decline(world, p, c):
    for i in p["invitees"]:
        if i.get("id") == c["id"] and i["status"] == "invited":
            i["status"] = "declined"
            log(world, p, f"{_first(world, c['id'])} said no", by=c["id"])
            leader = _chars(world).get(p["leader"])
            if leader:
                _tell(leader, f"{c.get('name')} doesn't want to join \"{p['title']}\".")
    from brain.intentions import remove_intention
    remove_intention(c, f"answer_project_{p['id']}")


def leave(world, p, c, why=""):
    r = (p.get("members") or {}).pop(c["id"], None)
    if r is None:
        return False
    _drop_expectations(world, p, c["id"], r)
    for t in p["tasks"]:
        if t.get("assignee") == c["id"] and t["status"] in ("open", "taken"):
            t["assignee"], t["status"] = None, "open"
    hob = c.get("project_hobbies") or []
    if p["id"] in hob:
        hob.remove(p["id"])
    log(world, p, f"{_first(world, c['id'])} left" + (f" ({why})" if why else ""), by=c["id"])
    for oid in members(p):
        o = _chars(world).get(oid)
        if o:
            _tell(o, f"{c.get('name')} left the project \"{p['title']}\".")
            _setback(world, o, p, f"{_first(world, c['id'])} left \"{p['title']}\"")
    if not p["members"]:
        _set_state(world, p, "concluded", "everyone left")
    elif p["state"] == "planning" and len(members(p)) < 2 and not p.get("solo"):
        _set_state(world, p, "concept", "only one left -- looking for people again")
        p["intention"] = "recruit someone to join"
        _recruit_intention(world, p)
    elif p["leader"] == c["id"]:
        nxt = max(p["members"], key=lambda m: (_age(_chars(world).get(m) or {}) >= 18,
                                               p["members"][m].get("involvement", 0)))
        p["leader"] = nxt
        p["members"][nxt]["role"] = "leader"
        log(world, p, f"{_first(world, nxt)} leads it now")
    return True


def go_solo(world, p, c):
    """A sim with a personal idea decides to do it alone: like a join, it moves on to Planning."""
    if p["state"] != "concept" or p["leader"] != c["id"]:
        return False
    log(world, p, f"{_first(world, c['id'])} decided to do it on their own", by=c["id"])
    p["solo"] = True
    _set_state(world, p, "planning", "going solo")
    _begin_planning(world, p)
    return True


def _enforce_cap(world, c):
    """At most MAX_ACTIVE active projects each: beyond that, the one they're least involved in pauses for them."""
    if not c:
        return
    mine = [p for p in all_projects(world).values() if p["state"] in ACTIVE and c["id"] in p["members"]
            and not p["members"][c["id"]].get("paused")]
    while len(mine) > MAX_ACTIVE:
        least = min(mine, key=lambda p: p["members"][c["id"]].get("involvement", 0))
        least["members"][c["id"]]["paused"] = True
        log(world, least, f"{_first(world, c['id'])} has too much on and put it aside for now", by=c["id"])
        _tell(c, f"You've got too much going on: you put \"{least['title']}\" aside for now.")
        _sync_hobbies(world, least)
        mine.remove(least)


# ── planning ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _begin_planning(world, p):
    leader = _chars(world).get(p["leader"])
    p["intention"] = "agree the plan"
    from brain.intentions import add_intention, remove_intention
    if leader:
        remove_intention(leader, f"recruit_{p['id']}")
        add_intention(leader, {"type": f"plan_{p['id']}", "category": "social", "priority": 55, "source": OWNER,
                               "reason": f"agree how \"{p['title']}\" will work with the others (plan_project): how "
                                         f"often or by when, who does what, the first things to do"})


def set_plan(world, p, by, words="", plan=None):
    """The plan (from the leader's words via the model, or the model's own from what's known): -> Ongoing."""
    plan = plan or {}
    if plan.get("class"):
        p["class"] = plan["class"]
    if plan.get("rhythm"):
        p["rhythm"] = plan["rhythm"]
    if plan.get("goal"):
        p["goal"] = plan["goal"]
    if plan.get("deadline"):
        p["deadline"] = plan["deadline"]
    if p["class"] == "recurring" and not p.get("rhythm"):
        p["rhythm"] = {"days": [5], "start": "14:00", "minutes": 60}     # Saturdays at two, until they say otherwise
    if plan.get("shared"):
        p["shared"] = plan["shared"]
    if plan.get("agenda"):
        p["agenda"] = plan["agenda"]
    if plan.get("intention"):
        p["intention"] = plan["intention"]
    elif p.get("intention") in (None, "agree the plan", "recruit someone to join"):
        p["intention"] = "get started"
    for nm, lines in (plan.get("responsibilities") or {}).items():
        mid = _member_by_name(world, p, nm)
        if mid:
            p["members"][mid]["responsibilities"] = list(lines)[:3]
    for t in plan.get("tasks") or []:
        add_task(world, p, by, t["title"], assignee=_member_by_name(world, p, t.get("assignee")), vote=False, quiet=True)
    if words:
        log(world, p, f"the plan: {words}", by=by["id"] if by else None)
    _set_state(world, p, "ongoing", "the plan is agreed")
    _sync_expectations(world, p)
    _book_next_standing(world, p)
    for mid in members(p):
        m = _chars(world).get(mid)
        if not m:
            continue
        _put_in_calendar(world, p, m)
        mine = p["members"][mid]["responsibilities"]
        _tell(m, f"The plan for \"{p['title']}\": " + _plan_line(p)
              + (f" Your part: {'; '.join(mine)}." if mine else ""))
    from brain.intentions import remove_intention
    leader = _chars(world).get(p["leader"])
    if leader:
        remove_intention(leader, f"plan_{p['id']}")
    return True


def _plan_line(p):
    bits = []
    if p.get("rhythm"):
        bits.append(rhythm_text(p["rhythm"]))
    if p.get("goal"):
        bits.append(f"goal: {p['goal']}")
    if p.get("deadline"):
        bits.append(f"by {p['deadline']}")
    if p.get("shared"):
        bits.append("everyone: " + "; ".join(p["shared"]))
    return (", ".join(bits) + ".") if bits else "whenever they get together."


_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def rhythm_text(r):
    days = r.get("days") or []
    d = "every day" if len(days) == 7 else ", ".join(_DAYS[i] + "s" for i in days)
    return f"{d} at {r.get('start')}"


def _member_by_name(world, p, name):
    nm = str(name or "").strip().lower()
    if not nm:
        return None
    for mid in p.get("members") or {}:
        full = str((_chars(world).get(mid) or {}).get("name") or "").lower()
        if nm in (full, full.split(" ")[0]):
            return mid
    return None


# ── responsibilities as expectations ────────────────────────────────────────────────────────────────────────────────

def _exp_id(p, n):
    return f"project:{p['id']}:{n}"


def _sync_expectations(world, p):
    from systems.expectations import synthesize_expectation
    cadence = "weekly"
    for mid, r in (p.get("members") or {}).items():
        c = _chars(world).get(mid)
        if not c:
            continue
        lines = list(p.get("shared") or []) + list(r.get("responsibilities") or [])
        exps = c.setdefault("expectations", {})
        for k in [k for k in exps if k.startswith(f"project:{p['id']}:")]:
            del exps[k]
        for n, line in enumerate(lines[:4]):
            e = synthesize_expectation(c, _exp_id(p, n), cadence, "social", True)
            e["label"] = f"{p['title']}: {line}"
            e["owed_to"] = [p["leader"]] if p["leader"] != mid else [m for m in members(p) if m != mid][:2]


def _drop_expectations(world, p, mid, r=None):
    c = _chars(world).get(mid)
    if c:
        exps = c.get("expectations") or {}
        for k in [k for k in exps if k.startswith(f"project:{p['id']}:")]:
            del exps[k]


def _kept(world, p, mid):
    """They did their part this week (a meeting, a task): their project expectations are met."""
    c = _chars(world).get(mid)
    if not c:
        return
    from systems.expectations import satisfy_expectation
    for k in [k for k in (c.get("expectations") or {}) if k.startswith(f"project:{p['id']}:")]:
        satisfy_expectation(c, k, world)


# ── tasks ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def add_task(world, p, by, title, assignee=None, vote=None, quiet=False):
    """The leader sets a task; anyone else's goes to a vote first. Returns the task (or the vote)."""
    title = str(title or "").strip()[:100]
    if not title:
        return None
    by_id = by["id"] if by else p["leader"]
    if vote is None:
        vote = by_id != p["leader"] and len(members(p)) > 1
    if vote:
        return open_vote(world, p, by, "task", title, {"title": title, "assignee": assignee})
    t = {"id": f"t{len(p['tasks']) + 1}", "title": title, "by": by_id, "assignee": assignee,
         "status": "taken" if assignee else "open", "created_tick": _tick(world)}
    p["tasks"].append(t)
    if not quiet:
        log(world, p, f"task: {title}" + (f" ({_first(world, assignee)})" if assignee else " (anyone)"), by=by_id)
        if assignee and assignee != by_id and assignee in _chars(world):
            _tell(_chars(world)[assignee], f"In \"{p['title']}\" you've got a task: {title}.")
    return t


def _find_task(p, words, statuses=("open", "taken")):
    w = set(re.findall(r"[a-z]{3,}", str(words or "").lower()))
    best, score = None, 0
    for t in p.get("tasks") or []:
        if t["status"] not in statuses:
            continue
        s = len(w & set(re.findall(r"[a-z]{3,}", t["title"].lower())))
        if s > score:
            best, score = t, s
    if best is None:
        cands = [t for t in p.get("tasks") or [] if t["status"] in statuses]
        if len(cands) == 1:
            return cands[0]
    return best


def take_task(world, p, c, words):
    t = _find_task(p, words, ("open",)) or _find_task(p, words)
    if not t:
        return None
    t["assignee"], t["status"] = c["id"], "taken"
    log(world, p, f"{_first(world, c['id'])} took: {t['title']}", by=c["id"])
    return t


def finish_task(world, p, c, words=None, task=None, how="said it's done"):
    t = task or _find_task(p, words)
    if not t:
        return None
    t["status"], t["done_by"], t["done_tick"] = "done", c["id"], _tick(world)
    t["assignee"] = t.get("assignee") or c["id"]
    r = p["members"].get(c["id"])
    if r:
        r["tasks_done"] = r.get("tasks_done", 0) + 1
    log(world, p, f"{_first(world, c['id'])} finished: {t['title']} ({how})", by=c["id"])
    _touch(world, p, c["id"], 0.08)
    _kept(world, p, c["id"])
    _fulfil(world, c, "purpose")
    if p["class"] == "one_time_deadline" and p["tasks"] and all(x["status"] in ("done", "dropped") for x in p["tasks"]) \
            and p.get("goal"):
        leader = _chars(world).get(p["leader"])
        if leader:
            _tell(leader, f"Every task for \"{p['title']}\" is done -- is the goal met? (set_project_state conclude)")
    return t


# The activities that count as doing a task, by the words in its title.
TASK_WORDS = (
    (r"film|shoot|record|video|camera", ("use_camera", "film", "record_video")),
    (r"edit|write|type|research|email|script|design|code|website|spreadsheet", ("use_computer", "write", "journal", "work_from_home", "study")),
    (r"practi[cs]e|rehears|play", ("practice_instrument", "play_guitar", "play_piano", "sing", "dance")),
    (r"paint|draw|sketch|poster", ("paint", "draw")),
    (r"build|fix|repair|make", ("build", "repair", "craft", "assemble")),
    (r"cook|bake", ("cook", "bake")),
    (r"study|homework|read|learn", ("do_homework", "study", "read_book")),
    (r"plant|garden|water|weed", ("garden", "water_plants")),
    (r"clean|tidy", ("clean", "clean_zone", "tidy")),
    (r"train|run|exercise|workout", ("exercise", "jog", "workout")),
)


def on_activity_finished(data, world):
    """A member finished an activity that does one of their tasks: it's done."""
    data = data or {}
    c = _chars(world).get(data.get("character_id"))
    t = str(data.get("activity_type") or "")
    if not c or not t:
        return
    for p in projects_of(world, c["id"], ("ongoing", "planning")):
        for task in p["tasks"]:
            if task["status"] not in ("open", "taken") or task.get("assignee") not in (None, c["id"]):
                continue
            if any(re.search(rx, task["title"], re.I) and t in acts for rx, acts in TASK_WORDS):
                finish_task(world, p, c, task=task, how=f"did it: {t.replace('_', ' ')}")
                return


# ── votes ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def open_vote(world, p, by, kind, what, payload=None):
    v = {"id": f"v{len(p['votes']) + 1}", "kind": kind, "what": str(what)[:160], "by": by["id"] if by else p["leader"],
         "payload": payload or {}, "votes": {}, "status": "open", "opened_tick": _tick(world)}
    if by:
        v["votes"][by["id"]] = "yes"
    p["votes"].append(v)
    log(world, p, f"vote opened ({kind}): {v['what']}", by=v["by"])
    for mid in members(p):
        if mid != v["by"] and mid in _chars(world):
            _tell(_chars(world)[mid], f"\"{p['title']}\": {_first(world, v['by'])} wants a vote -- {v['what']} "
                                      f"(project_vote yes or no).")
    _maybe_decide(world, p, v)
    return v


def _open_votes(p):
    return [v for v in p.get("votes") or [] if v["status"] == "open"]


def cast(world, p, c, choice, words=""):
    vs = _open_votes(p)
    if not vs:
        return None
    v = vs[0]
    if len(vs) > 1 and words:
        w = set(re.findall(r"[a-z]{3,}", words.lower()))
        v = max(vs, key=lambda x: len(w & set(re.findall(r"[a-z]{3,}", x["what"].lower()))))
    v["votes"][c["id"]] = "yes" if choice else "no"
    log(world, p, f"{_first(world, c['id'])} voted {'yes' if choice else 'no'} on: {v['what']}", by=c["id"])
    _maybe_decide(world, p, v)
    return v


def _maybe_decide(world, p, v, timeout=False):
    voters = members(p)
    yes = sum(1 for m in voters if v["votes"].get(m) == "yes")
    no = sum(1 for m in voters if v["votes"].get(m) == "no")
    need = len(voters) // 2 + 1
    if yes >= need:
        return _decide(world, p, v, True)
    if no >= need:
        return _decide(world, p, v, False)
    if timeout:
        if yes == no:
            lead = v["votes"].get(p["leader"])
            return _decide(world, p, v, lead == "yes" if lead else False)
        return _decide(world, p, v, yes > no)
    return None


def _decide(world, p, v, passed):
    v["status"] = "passed" if passed else "failed"
    v["decided_tick"] = _tick(world)
    log(world, p, f"vote {'passed' if passed else 'failed'}: {v['what']}")
    by = _chars(world).get(v["by"])
    if passed:
        pl = v.get("payload") or {}
        if v["kind"] == "task":
            add_task(world, p, by, pl.get("title") or v["what"], assignee=pl.get("assignee"), vote=False)
        elif v["kind"] == "conclude":
            _set_state(world, p, "concluded", "they voted to end it")
        elif v["kind"] == "intention":
            p["intention"] = v["what"]
        elif v["kind"] == "spend":
            _spend_now(world, p, by, pl.get("amount", 0), pl.get("what", v["what"]))
        elif v["kind"] == "plan" and by:
            _submit(world, ("plan", p["id"]), _plan_req(world, p, pl.get("words", v["what"])))
    if by and v["by"] != p["leader"]:
        _tell(by, f"The vote on \"{v['what']}\" in \"{p['title']}\" {'passed' if passed else 'failed'}.")
    return passed


# ── blockers, on hold ───────────────────────────────────────────────────────────────────────────────────────────────

def report_blocker(world, p, c, what, whole=False):
    b = {"by": c["id"], "what": str(what)[:160], "tick": _tick(world), "whole": bool(whole)}
    p["members"].get(c["id"], {}).setdefault("blockers", []).append(b)
    p["blockers"].append(b)
    log(world, p, f"{_first(world, c['id'])} is held up: {b['what']}", by=c["id"])
    leader = _chars(world).get(p["leader"])
    if leader and leader["id"] != c["id"]:
        _tell(leader, f"In \"{p['title']}\", {c.get('name')} is held up: {b['what']}.")
    if whole and p["state"] == "ongoing":
        p["on_hold"] = {"by": c["id"], "waiting_for": b["what"], "tick": _tick(world), "blocked": True}
        _set_state(world, p, "inactive", f"waiting for {b['what']}")
    return b


def clear_blocker(world, p, c, words=""):
    bs = [b for b in p["blockers"] if b["by"] == c["id"] or c["id"] == p["leader"]]
    if not bs:
        return None
    w = set(re.findall(r"[a-z]{3,}", str(words).lower()))
    b = max(bs, key=lambda x: len(w & set(re.findall(r"[a-z]{3,}", x["what"].lower())))) if w else bs[-1]
    p["blockers"].remove(b)
    r = p["members"].get(b["by"])
    if r and b in r.get("blockers", []):
        r["blockers"].remove(b)
    log(world, p, f"no longer held up: {b['what']}", by=c["id"])
    if p["state"] == "inactive" and (p.get("on_hold") or {}).get("blocked") and not any(x["whole"] for x in p["blockers"]):
        p["on_hold"] = None
        _set_state(world, p, "ongoing", "unblocked")
    return b


def set_state_action(world, p, c, words):
    """The leader: on hold (waiting for someone), resume, conclude; anyone else: a vote to end it."""
    w = str(words or "").lower()
    if re.search(r"\b(conclude|end|finish|done|over|stop|quit|drop)\b", w):
        if c["id"] != p["leader"] and len(members(p)) > 1:
            return open_vote(world, p, c, "conclude", f"end the project ({words})")
        _set_state(world, p, "concluded", words or f"{_first(world, c['id'])} ended it")
        return True
    if c["id"] != p["leader"]:
        return False
    if re.search(r"\b(resume|restart|continue|back on|again)\b", w):
        p["on_hold"] = None
        _set_state(world, p, "ongoing", "resumed")
        return True
    if re.search(r"\b(hold|pause|wait|later|break)\b", w):
        m = re.search(r"wait(?:ing)? (?:for|on) (.+)", w)
        p["on_hold"] = {"by": c["id"], "waiting_for": (m.group(1)[:100] if m else None), "tick": _tick(world)}
        _set_state(world, p, "inactive", "put on hold" + (f", waiting for {m.group(1)[:100]}" if m else ""))
        return True
    return False


# ── money ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def balance(p):
    return round(sum(e["amount"] for e in p.get("ledger") or [] if e["kind"] in ("contribution", "earning"))
                 - sum(e["amount"] for e in p.get("ledger") or [] if e["kind"] == "cost" and e.get("from") == "project"), 2)


def _amount(words):
    m = re.search(r"\$?\s*(\d+(?:[.,]\d{1,2})?)", str(words or ""))
    return float(m.group(1).replace(",", ".")) if m else 0.0


def _ledger(world, p, kind, amount, who, what, frm=None):
    e = {"kind": kind, "amount": round(float(amount), 2), "by": who, "what": str(what)[:120], "tick": _tick(world),
         "date": _today(world)}
    if frm:
        e["from"] = frm
    p["ledger"].append(e)
    if p.get("company_id") and kind in ("earning", "cost"):
        co = world.setdefault("companies", {}).setdefault(p["company_id"], {})
        co.setdefault("ledger", []).append(dict(e, project_id=p["id"]))
        co["revenue" if kind == "earning" else "costs"] = round(co.get("revenue" if kind == "earning" else "costs", 0)
                                                                + e["amount"], 2)
    return e


def contribute(world, p, c, words):
    amt = _amount(words)
    if amt <= 0:
        return None
    if is_child(c) and not _approved(world, p, c, "spend", amt, f"put ${amt:.0f} into \"{p['title']}\""):
        return "waiting"
    from systems.personal_items import pay_from_wallet
    if not pay_from_wallet(c, world, amt):
        _tell(c, f"You don't have ${amt:.0f} to put into \"{p['title']}\".")
        return None
    _ledger(world, p, "contribution", amt, c["id"], words or "put money in")
    r = p["members"].get(c["id"])
    if r:
        r["contributed"] = round(r.get("contributed", 0) + amt, 2)
    log(world, p, f"{_first(world, c['id'])} put in ${amt:.2f}", by=c["id"])
    _touch(world, p, c["id"], 0.05)
    return amt


def spend(world, p, c, words):
    amt = _amount(words)
    if amt <= 0:
        return None
    what = re.sub(r"\$?\s*\d+(?:[.,]\d{1,2})?", "", str(words)).strip(" ,.-") or "something for it"
    if is_child(c) and not _approved(world, p, c, "spend", amt, f"spend ${amt:.0f} on {what} for \"{p['title']}\""):
        return "waiting"
    if min(amt, balance(p)) > SPEND_VOTE_OVER and len(members(p)) > 1 and c["id"] != p["leader"]:
        return open_vote(world, p, c, "spend", f"spend ${amt:.0f} of the project's money on {what}",
                         {"amount": amt, "what": what})
    return _spend_now(world, p, c, amt, what)


def _spend_now(world, p, c, amt, what):
    from_project = min(amt, max(0.0, balance(p)))
    rest = round(amt - from_project, 2)
    if rest > 0 and c is not None:
        from systems.personal_items import pay_from_wallet
        if not pay_from_wallet(c, world, rest):
            _tell(c, f"There isn't enough money for {what} (${amt:.0f}).")
            return None
    if from_project:
        _ledger(world, p, "cost", from_project, c["id"] if c else None, what, frm="project")
    if rest:
        _ledger(world, p, "cost", rest, c["id"] if c else None, what, frm="own")
        r = p["members"].get(c["id"]) if c else None
        if r:
            r["contributed"] = round(r.get("contributed", 0) + rest, 2)
    log(world, p, f"spent ${amt:.2f} on {what}", by=c["id"] if c else None)
    if c:
        _touch(world, p, c["id"], 0.03)
    return amt


def earn(world, p, c, words):
    amt = _amount(words)
    if amt <= 0:
        return None
    what = re.sub(r"\$?\s*\d+(?:[.,]\d{1,2})?", "", str(words)).strip(" ,.-") or "earnings"
    _ledger(world, p, "earning", amt, c["id"], what)
    log(world, p, f"earned ${amt:.2f}: {what}", by=c["id"])
    for mid in members(p):
        _touch(world, p, mid, 0.04)
    return amt


# ── a parent's OK for a child ───────────────────────────────────────────────────────────────────────────────────────

def _parents(world, c):
    try:
        from systems.child_care import _find_parents_for_child
        return _find_parents_for_child(c, world)
    except Exception:                                     # noqa: BLE001
        return []


def _approved(world, p, c, kind, amount, what):
    """A child's step that costs money or means going somewhere: already OK'd, or it waits for a parent (a blocker
    on the project, and the parent is asked)."""
    if kind == "go" and c["id"] in (p.get("parent_ok") or {}):
        return True
    for a in p.get("approvals") or []:
        if a["child"] == c["id"] and a["kind"] == kind and a["status"] == "yes" and not a.get("used") \
                and (kind == "go" or a.get("amount", 0) >= amount):
            if kind == "spend":
                a["used"] = True
            return True
        if a["child"] == c["id"] and a["kind"] == kind and a["status"] == "asked":
            return False                                  # already waiting
    parents = _parents(world, c)
    if not parents:
        return True                                       # nobody to ask
    a = {"id": f"a{len(p.setdefault('approvals', [])) + 1}", "child": c["id"], "kind": kind, "amount": amount,
         "what": what, "status": "asked", "tick": _tick(world)}
    p["approvals"].append(a)
    report_blocker(world, p, c, f"waiting for {('Mum' if parents[0].get('gender') == 'female' else 'Dad') if len(parents) == 1 else 'a parent'}'s OK to {what}")
    from brain.intentions import add_intention
    for par in parents:
        _tell(par, f"{c.get('name', 'Your child').split(' ')[0]} wants to {what}. Say if that's OK (approve_project yes or no).")
        add_intention(par, {"type": f"approve_{c['id']}", "category": "family", "priority": 50, "source": OWNER,
                            "reason": f"{_first(world, c['id'])} asks if they may {what}"})
    return False


def approve(world, parent, words):
    yes = not re.search(r"\b(no|not|don't|dont|nope|refuse|deny)\b", str(words).lower())
    for p in all_projects(world).values():
        for a in p.get("approvals") or []:
            if a["status"] != "asked":
                continue
            child = _chars(world).get(a["child"])
            if not child or parent["id"] not in {x["id"] for x in _parents(world, child)}:
                continue
            a["status"], a["by"] = ("yes" if yes else "no"), parent["id"]
            if a["kind"] == "go" and yes:
                p.setdefault("parent_ok", {})[child["id"]] = parent["id"]
            for b in list(p["blockers"]):
                if b["by"] == child["id"] and "OK to" in b["what"]:
                    clear_blocker(world, p, child, b["what"])
            log(world, p, f"{_first(world, parent['id'])} said {'yes' if yes else 'no'} to {_first(world, child['id'])}: {a['what']}",
                by=parent["id"])
            _tell(child, f"{parent.get('name', 'Your parent').split(' ')[0]} said {'yes' if yes else 'no'}: {a['what']}.")
            from brain.intentions import remove_intention
            remove_intention(parent, f"approve_{child['id']}")
            if yes and a["kind"] == "spend" and "spend" in a["what"]:
                m = re.search(r"on (.+?) for", a["what"])
                a["used"] = True
                _spend_now(world, p, child, a.get("amount", 0), m.group(1) if m else "it")
            return a
    return None


# ── meetings ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _put_in_calendar(world, p, c):
    """The next meeting into this member's calendar (when there is one)."""
    nm = p.get("next_meeting")
    if not nm or nm.get("held"):
        return
    from systems import dated_plans as DP
    if any(b.get("project_id") == p["id"] and b.get("date") == nm["date"] and b.get("start") == nm["start"]
           for b in c.get("dated_plans") or []):
        return
    DP.add(c, world, {"date": nm["date"], "start": nm["start"], "end": nm["end"], "activity": "project_meeting",
                      "label": f"{p['title']} meeting", "source": OWNER, "project_id": p["id"],
                      "target_building": nm.get("where")})
    if is_child(c) and nm.get("where") and nm["where"] != _home_of(world, c):
        _approved(world, p, c, "go", 0, f"go to the \"{p['title']}\" meetings at {_where_name(world, nm['where'])}")


def _where_name(world, bid):
    for b in world.get("buildings") or []:
        if b.get("id") == bid:
            return b.get("address") or b.get("name") or "their place"
    return "their place"


def book_meeting(world, p, date, start_min, minutes=60, where=None, called_by=None):
    from systems import dated_plans as DP
    p["next_meeting"] = {"date": date, "start": DP.hhmm(start_min), "end": DP.hhmm(start_min + minutes),
                         "where": where or p.get("where"), "held": False, "called_by": called_by}
    for mid in members(p):
        m = _chars(world).get(mid)
        if m and not m.get("off_grid"):
            _put_in_calendar(world, p, m)
            if called_by and mid != called_by:
                _tell(m, f"{_first(world, called_by)} called a meeting about \"{p['title']}\": {date} at "
                         f"{p['next_meeting']['start']} at {_where_name(world, p['next_meeting']['where'])}.")
    log(world, p, f"meeting booked: {date} {p['next_meeting']['start']}", by=called_by)
    return p["next_meeting"]


def _book_next_standing(world, p):
    """A recurring project's next standing meeting, in the coming week."""
    r = p.get("rhythm")
    if not r or p["state"] != "ongoing" or (p.get("next_meeting") and not p["next_meeting"].get("held")):
        return None
    from systems import dated_plans as DP
    from datetime import timedelta
    today = DP.today(world)
    now = DP.now_minutes(world)
    start = DP.minutes_of(r["start"])
    for i in range(0, 8):
        d = today + timedelta(days=i)
        if d.weekday() in r["days"] and (i > 0 or start > now + 10):
            return book_meeting(world, p, d.isoformat(), start, r.get("minutes", 60))
    return None


def call_meeting(world, p, c, words=""):
    """The first time all members are free in the next three days (evenings first)."""
    from systems import dated_plans as DP
    from datetime import timedelta
    ms = [_chars(world)[m] for m in members(p) if m in _chars(world)]
    now = DP.now_minutes(world) + 30
    t = DP.today(world)
    for lo, hi in ((17 * 60, 21 * 60), (9 * 60, 21 * 60)):
        for i in range(3):
            date = (t + timedelta(days=i)).isoformat()
            start = max(lo, now) if i == 0 else lo
            while start + 45 <= hi:
                start = DP.free_slot(ms[0], world, date, start, hi, 45)
                if start is None:
                    break
                if all(DP.is_free(m, world, date, start, start + 45) for m in ms[1:]):
                    if words:
                        p.setdefault("agenda_extra", []).append(str(words)[:120])
                    return book_meeting(world, p, date, start, 45, called_by=c["id"])
                start += DP.STEP_MIN
    _tell(c, f"There's no time in the next three days when everyone in \"{p['title']}\" is free.")
    return None


def on_meeting(c, world, block):
    """systems/scheduling.py: c's project_meeting block has started."""
    p = get(world, block.get("project_id"))
    if not p or p["state"] in ("concluded",):
        return None
    if is_child(c) and (p.get("next_meeting") or {}).get("where") not in (None, _home_of(world, c)) \
            and c["id"] not in (p.get("parent_ok") or {}):
        return None                                       # not allowed to go yet
    from brain.intentions import add_intention
    where = (p.get("next_meeting") or {}).get("where")
    add_intention(c, {"type": f"attend_{p['id']}", "category": "social", "priority": 62, "source": OWNER,
                      "target_building": where,
                      "reason": f"the \"{p['title']}\" meeting is now"
                                + (f" at {_where_name(world, where)}" if where and where != c.get("building_id") else "")
                                + (" -- you run it" if c["id"] == p["leader"] else "") + ": be there"})
    return p


def _meeting_due(world, p):
    nm = p.get("next_meeting")
    if not nm or nm.get("held") or nm.get("date") != _today(world):
        return False
    from systems import dated_plans as DP
    return DP.now_minutes(world) >= DP.minutes_of(nm["start"]) + MEETING_HOLD_AFTER_MIN


def _meeting_missed(world, p):
    nm = p.get("next_meeting")
    return bool(nm and not nm.get("held") and nm.get("date") and nm["date"] < _today(world))


def hold_meeting(world, p):
    nm = p["next_meeting"]
    nm["held"] = True
    where = nm.get("where")
    present = [m for m in members(p) if (_chars(world).get(m) or {}).get("building_id") == where
               and not (_chars(world).get(m) or {}).get("off_grid")]
    absent = [m for m in members(p) if m not in present]
    for m in members(p):
        from brain.intentions import remove_intention
        remove_intention(_chars(world).get(m) or {}, f"attend_{p['id']}")
    if not present or (len(members(p)) > 1 and len(present) < 2):
        log(world, p, "the meeting didn't happen: " + ("nobody came" if not present else f"only {_first(world, present[0])} came"))
        for m in present:
            _setback(world, _chars(world)[m], p, f"nobody turned up to the \"{p['title']}\" meeting")
        _book_next_standing(world, p)
        return None
    nm["present"] = present
    p.setdefault("meetings", []).append(nm)
    del p["meetings"][:-10]
    _submit(world, ("meeting", p["id"], nm["date"]), _meeting_req(world, p, present, absent))
    for m in present:
        r = p["members"][m]
        r["meetings"] = r.get("meetings", 0) + 1
        _touch(world, p, m, 0.1)
        _kept(world, p, m)
        c = _chars(world)[m]
        _fulfil(world, c, "socialize" if len(present) > 1 else "purpose")
    for m in absent:
        _touch(world, p, m, -0.03)
    return nm


def apply_minutes(world, p, minutes, present):
    """The model's account of a meeting (or a plain one): logged, and what was decided done."""
    leader = _chars(world).get(p["leader"])
    log(world, p, f"meeting: {minutes.get('summary')}")
    for d in minutes.get("decisions") or []:
        log(world, p, f"decided: {d}")
    for t in minutes.get("tasks") or []:
        add_task(world, p, leader, t["title"], assignee=_member_by_name(world, p, t.get("assignee")), vote=False)
    for title in minutes.get("done") or []:
        t = _find_task(p, title)
        if t:
            who = _chars(world).get(t.get("assignee")) or leader
            if who:
                finish_task(world, p, who, task=t, how="said so at the meeting")
    for vid, choice in (minutes.get("votes") or {}).items():
        v = next((x for x in _open_votes(p) if x["id"] == vid), None)
        if v:
            for m in present:
                v["votes"].setdefault(m, choice)
            _maybe_decide(world, p, v, timeout=True)
    for nm, view in (minutes.get("views") or {}).items():
        mid = _member_by_name(world, p, nm)
        if mid:
            p["members"][mid]["view"] = view
            log(world, p, f"{_first(world, mid)} thinks: {view}", by=mid)
    if minutes.get("intention"):
        p["intention"] = minutes["intention"]
    p.pop("agenda_extra", None)
    for m in present:
        c = _chars(world).get(m)
        if c:
            _remember(world, c, f"The \"{p['title']}\" meeting: {minutes.get('summary')}", 0.4,
                      [o for o in present if o != m])
    if minutes.get("conclude"):
        _set_state(world, p, "concluded", "they agreed it's done")
    _book_next_standing(world, p)


def _plain_minutes(world, p, present):
    names = ", ".join(_first(world, m) for m in present)
    open_t = [t["title"] for t in p["tasks"] if t["status"] in ("open", "taken")]
    return {"summary": f"{names} went over \"{p['title']}\"" + (f": still to do -- {', '.join(open_t[:3])}." if open_t else "."),
            "decisions": [], "tasks": [], "done": [], "votes": {}, "views": {}, "intention": None, "conclude": False}


# ── feelings: involvement, contentment, setbacks ────────────────────────────────────────────────────────────────────

def _fulfil(world, c, need):
    try:
        from systems.lt_needs import satisfy_lt_need
        if (c.get("lt_needs") or {}).get(need):
            satisfy_lt_need(c, need, world)
    except Exception:                                     # noqa: BLE001
        pass


def _setback(world, c, p, why):
    r = (p.get("members") or {}).get(c.get("id")) or {}
    inv = r.get("involvement", 0.3)
    if inv < 0.2:
        return
    strain(c, 1.5 + 3 * inv, world, "project_setback")


def daily(world, entry=None):
    """Involvement fades when nothing happens; a project going well is a small daily lift for those who care."""
    tick = _tick(world)
    for p in all_projects(world).values():
        if p["state"] == "concluded":
            continue
        recent = tick - p.get("last_activity_tick", 0) < 3 * DAY
        for mid, r in (p.get("members") or {}).items():
            c = _chars(world).get(mid)
            if not c:
                continue
            if tick - r.get("last_touch_tick", 0) > 3 * DAY:
                r["involvement"] = round(max(0.05, r.get("involvement", 0.3) - 0.02), 3)
            if p["state"] == "ongoing" and recent and not r.get("paused") and not p["blockers"]:
                inv = r.get("involvement", 0.3)
                from systems.meters import felt
                felt(c, world, "project_going_well", inv)
                if inv >= 0.4:
                    _fulfil(world, c, "purpose")


# ── the sweep ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _repair(world):
    """Projects made before the 2026-12-13 fixes: work without a working adult -> private/school; a child leading
    while an adult is a member -> the adult; planning with one member -> recruiting again."""
    if world.get("_projects_repaired"):
        return
    world["_projects_repaired"] = True
    for p in all_projects(world).values():
        if p["state"] == "concluded":
            continue
        ms = [_chars(world).get(m) or {} for m in members(p)]
        if p.get("kind") == "work" and (not any(_can_work(m, p.get("source", "action")) for m in ms)
                                        or "school" in (p["title"] + p["description"]).lower()):
            p["kind"] = "school" if "school" in (p["title"] + p["description"]).lower() else "private"
            co = (world.get("companies") or {}).get(p.get("company_id")) or {}
            if co.get("kind") == "sim_company" and co.get("projects") == [p["id"]]:
                world["companies"].pop(p["company_id"], None)
            p["company_id"] = None
            log(world, p, f"filed as {p['kind']}, not work")
        if p["state"] == "planning" and len(members(p)) < 2 and not p.get("solo"):
            _set_state(world, p, "concept", "only one left -- looking for people again")
            p["intention"] = "recruit someone to join"


def _repair2(world):
    """Once, for projects made before the 2026-12-14 rules: chores concluded; members who mayn't be in it together
    leave (the leader stays; a child leader with adults from their household hands over to one); the same idea twice
    (one person's "Community Garden" and another's "Community Garden Project") merged into the one with more people."""
    if world.get("_projects_repaired2"):
        return
    world["_projects_repaired2"] = True
    live = [p for p in all_projects(world).values() if p["state"] != "concluded"]
    for p in live:
        if is_chore(f"{p['title']} {p['description']}"):
            _set_state(world, p, "concluded", "a household chore, not a project")
            continue
        lead = _chars(world).get(p["leader"])
        if lead and is_child(lead):
            adults = [_chars(world)[m] for m in members(p) if m in _chars(world) and not is_child(_chars(world)[m])
                      and _household(_chars(world)[m]) == _household(lead)]
            for m in list(p["members"]):
                mc = _chars(world).get(m)
                if mc and m != lead["id"] and not is_child(mc) and _household(mc) != _household(lead):
                    p["members"].pop(m, None)
                    log(world, p, f"{_first(world, m)} left: it's {_first(world, lead['id'])}'s project")
            if adults and p.get("kind") != "school":
                p["leader"] = adults[0]["id"]
                p["members"][adults[0]["id"]]["role"] = "leader"
                p["members"][lead["id"]]["role"] = "member"
        for m in list(p["members"]):
            mc = _chars(world).get(m)
            if mc and m != p["leader"]:
                rest = dict(p, members={k: v for k, v in p["members"].items() if k != m})
                if not may_be_in(world, rest, mc):
                    p["members"].pop(m, None)
                    log(world, p, f"{_first(world, m)} left the project")
        if len(members(p)) < 2 and p["state"] == "planning" and not p.get("solo"):
            _set_state(world, p, "concept", "only one left -- looking for people again")
    live = [p for p in all_projects(world).values() if p["state"] != "concluded"]
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            if a["state"] == "concluded" or b["state"] == "concluded":
                continue
            wa, wb = _words(a["title"]), _words(b["title"])
            if not wa or not wb or len(wa & wb) / len(wa | wb) < 0.5:
                continue
            keep, drop = (a, b) if len(members(a)) >= len(members(b)) else (b, a)
            for m in members(drop):
                mc = _chars(world).get(m)
                if mc and m not in keep["members"] and may_be_in(world, keep, mc):
                    _join(world, keep, mc, quiet=True)
            _set_state(world, drop, "concluded", f"the same as \"{keep['title']}\" -- merged into it")
            log(world, keep, f"\"{drop['title']}\" merged into this one")


def _repair3(world):
    """Once, for the 2026-12-28 rule (no child in a project with grown-ups from another household): the children leave,
    or the grown-up when it's the child's project."""
    if world.get("_projects_repaired3"):
        return
    world["_projects_repaired3"] = True
    for p in all_projects(world).values():
        if p["state"] == "concluded":
            continue
        for m in sorted(p["members"], key=lambda m: _age(_chars(world).get(m) or {})):
            mc = _chars(world).get(m)
            rest = dict(p, members={k: v for k, v in p["members"].items() if k != m})
            if mc and m != p["leader"] and not may_be_in(world, rest, mc):
                p["members"].pop(m, None)
                log(world, p, f"{_first(world, m)} left the project")


def _drop_leftovers(world):
    """What someone still owed a project that is over, or that they aren't in: gone (live 2026-12-28: Christopher, 9, had
    "Communicate project updates to Margaret" on his list for a project that had ended)."""
    mine = {(pid, m) for pid, p in all_projects(world).items() if p["state"] != "concluded" for m in p.get("members") or {}}
    for cid, c in _chars(world).items():
        def over(key):
            return key.startswith("project:") and (key.split(":")[1], cid) not in mine
        exps = c.get("expectations") or {}
        for k in [k for k in exps if over(k)]:
            del exps[k]
        ints = c.get("active_intentions") or []
        if any(str(i.get("type", "")).startswith("expectation:") and over(str(i["type"])[12:]) for i in ints):
            c["active_intentions"] = [i for i in ints if not (str(i.get("type", "")).startswith("expectation:") and over(str(i["type"])[12:]))]


def sweep(world, entry=None):
    tick = _tick(world)
    _migrate(world)
    _repair(world)
    _repair2(world)
    _repair3(world)
    _drop_leftovers(world)
    for p in list(all_projects(world).values()):
        st = p["state"]
        if st == "concluded":
            continue
        _take_results(world, p)
        for v in _open_votes(p):
            if tick - v["opened_tick"] > VOTE_S:
                _maybe_decide(world, p, v, timeout=True)
        if st == "concept" and tick - p.get("created_tick", tick) > CONCEPT_DROP_S:
            _set_state(world, p, "concluded", "nobody joined -- dropped")
            continue
        if st == "planning" and tick - p.get("state_since", tick) > PLANNING_S:
            _submit(world, ("plan", p["id"]), _plan_req(world, p, ""))
            p["state_since"] = tick                       # one try a day; the fallback below if the model never answers
            p["_plan_tries"] = p.get("_plan_tries", 0) + 1
            if p["_plan_tries"] >= 3:
                set_plan(world, p, _chars(world).get(p["leader"]), plan={})
        if st == "planning":
            # a meeting booked while they're still agreeing how it'll work is held like any other, and settles the
            # plan (live 2026-12-14: meetings were only held once a project was ongoing; two booked in planning, at
            # 17:00 and 19:00, never happened)
            if _meeting_due(world, p):
                if hold_meeting(world, p):
                    _submit(world, ("plan", p["id"]), _plan_req(world, p, ""))
                    p["state_since"] = tick
            elif _meeting_missed(world, p):
                p["next_meeting"]["held"] = True
                log(world, p, "the meeting didn't happen")
        if st == "ongoing":
            if tick - p.get("last_activity_tick", tick) > IDLE_S:
                _set_state(world, p, "inactive", "nothing has happened for a while")
                continue
            if p.get("deadline") and p["deadline"] < _today(world):
                _set_state(world, p, "concluded", "the deadline passed")
                continue
            if _meeting_due(world, p):
                hold_meeting(world, p)
            elif _meeting_missed(world, p):
                p["next_meeting"]["held"] = True
                log(world, p, "the meeting didn't happen")
                _book_next_standing(world, p)
            elif p.get("rhythm") and not (p.get("next_meeting") and not p["next_meeting"].get("held")):
                _book_next_standing(world, p)
        if st == "inactive" and not p.get("on_hold") and tick - p.get("state_since", tick) > IDLE_S * 2:
            _set_state(world, p, "concluded", "it petered out")


# ── model calls ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _key(k):
    return "project:" + ":".join(str(x) for x in k)


def _submit(world, k, req):
    try:
        from systems import bg_llm
        from llm import projects as L
        fn = {"structure": L.structure, "plan": L.plan, "meeting": L.meeting}[k[0]]
        bg_llm.submit(_key(k), fn, req)
        p = get(world, k[1])
        if p is not None:
            p.setdefault("_pending", [])
            if list(k) not in p["_pending"]:
                p["_pending"].append(list(k))
    except Exception as exc:                              # noqa: BLE001
        print(f"[projects] submit {k}: {exc!r}")


def _take_results(world, p):
    for k in list(p.get("_pending") or []):
        try:
            from systems import bg_llm
            ready, result = bg_llm.take(_key(k))
            if not ready and bg_llm.lost(_key(k)):
                ready, result = True, None                # asked before a restart: never coming -- do without
        except Exception:                                 # noqa: BLE001
            ready, result = True, None
        if not ready:
            continue
        p["_pending"].remove(k)
        kind = k[0]
        if kind == "structure" and result:
            _apply_structure(world, p, result)
        elif kind == "plan" and p["state"] == "planning":
            set_plan(world, p, _chars(world).get(p["leader"]), plan=result or {})
        elif kind == "meeting":
            nm = next((m for m in reversed(p.get("meetings") or []) if m.get("date") == k[2]), None) or {}
            present = nm.get("present") or members(p)
            apply_minutes(world, p, result or _plain_minutes(world, p, present), present)


def _apply_structure(world, p, s):
    c = _chars(world).get(p["created_by"]) or {}
    p["title"] = s.get("title") or p["title"]
    p["description"] = s.get("description") or p["description"]
    if s.get("kind") and s["kind"] != p["kind"] and (s["kind"] != "work" or _can_work(c, p.get("source", "action"))):
        p["kind"] = s["kind"]
        if p["kind"] == "work" and not p.get("company_id") and c:
            _attach_company(world, p, c)
    p["class"] = s.get("class") or p["class"]
    p["goal"] = s.get("goal") or p.get("goal")
    p["deadline"] = s.get("deadline") or p.get("deadline")
    p["rhythm"] = s.get("rhythm") or p.get("rhythm")
    for nm in s.get("ask") or []:
        if c:
            _invite_by_name(world, p, c, nm)
    _recruit_intention(world, p)


def _structure_req(world, p, c, words):
    from systems import dated_plans as DP
    known = [((_chars(world).get(o) or {}).get("name")) for o in list((c.get("relationships") or {}))[:20]]
    emp = (world.get("companies") or {}).get((c.get("employment_contract") or {}).get("company_id")) or {}
    return {"name": c.get("name"), "age": int(_age(c)), "words": str(words)[:400], "today": DP.today_key(world),
            "weekday": _DAYS[DP.today(world).weekday()], "known": [k for k in known if k], "employer": emp.get("name")}


def _plan_req(world, p, words):
    from systems import dated_plans as DP
    return {"title": p["title"], "kind": p["kind"], "description": p["description"],
            "leader": (_chars(world).get(p["leader"]) or {}).get("name"),
            "members": [(_chars(world).get(m) or {}).get("name") or m for m in members(p)],
            "today": DP.today_key(world), "weekday": _DAYS[DP.today(world).weekday()], "words": str(words or "")[:400],
            "log": [e["text"] for e in (p.get("log") or [])[-10:]]}


def _meeting_req(world, p, present, absent):
    people = []
    for m in present:
        c = _chars(world).get(m) or {}
        r = p["members"].get(m) or {}
        people.append(f"{c.get('name')} ({int(_age(c))}): involvement {r.get('involvement', 0):.1f}"
                      + (f"; their part: {'; '.join(r['responsibilities'])}" if r.get("responsibilities") else "")
                      + (f"; thinks: {r['view']}" if r.get("view") else ""))
    return {"title": p["title"], "description": p["description"],
            "leader": (_chars(world).get(p["leader"]) or {}).get("name"),
            "present": [(_chars(world).get(m) or {}).get("name") for m in present],
            "absent": [(_chars(world).get(m) or {}).get("name") for m in absent],
            "goal": p.get("goal"), "intention": p.get("intention"),
            "agenda": list(p.get("agenda") or []) + list(p.get("agenda_extra") or []),
            "tasks": [f"{t['title']} ({_first(world, t['assignee']) if t.get('assignee') else 'anyone'})"
                      for t in p["tasks"] if t["status"] in ("open", "taken")][:8],
            "blockers": [f"{_first(world, b['by'])}: {b['what']}" for b in p["blockers"]][:5],
            "votes": [f"{v['id']}: {v['what']}" for v in _open_votes(p)][:4], "people": people}


# ── from a conversation ─────────────────────────────────────────────────────────────────────────────────────────────

def for_reader(world, participants):
    """Projects on record for these people (the conversation reader can refer to them by id)."""
    out = []
    for p in all_projects(world).values():
        if p["state"] != "concluded" and any(x in (p.get("members") or {}) or
                                             any(i.get("id") == x for i in p.get("invitees") or [])
                                             for x in participants):
            out.append({"id": p["id"], "title": p["title"], "state": p["state"]})
    return out[:6]


def from_conversation(world, entry, tag, pid_of):
    """The conversation reader found a shared undertaking that recurs or needs following up (llm/conversation_tags.py
    "project"): a new Concept (or Planning, when they all said they're in), or a note on the one it's about."""
    if not tag:
        return None
    ps = [x for x in entry.get("participants") or [] if x in _chars(world)]
    p = get(world, tag.get("same_as")) if tag.get("same_as") else None
    if p:
        if tag.get("update"):
            log(world, p, f"talked about it ({' & '.join(_first(world, x) for x in ps)}): {tag['update']}")
        for x in ps:
            _touch(world, p, x, 0.03)
        for nm, view in (tag.get("views") or {}).items():
            mid = pid_of(nm)
            if mid and mid in p["members"]:
                p["members"][mid]["view"] = view
                log(world, p, f"{_first(world, mid)} thinks: {view}", by=mid)
        for nm in tag.get("joined") or []:
            mid = pid_of(nm)
            if mid and mid not in p["members"]:
                _join(world, p, _chars(world)[mid])
        return p
    if not p:
        p = _similar(world, tag, ps)                      # the same idea, already on record for someone close
        if p:
            tag = dict(tag, same_as=p["id"])
            for x in ps:
                if x not in p["members"] and x in _chars(world) and not any(i.get("id") == x for i in p["invitees"]):
                    invite(world, p, _chars(world).get(p["leader"]) or _chars(world)[x], x, quiet=True)
            return from_conversation(world, entry, tag, pid_of)
    starter = pid_of(tag.get("started_by")) or entry.get("initiator")
    if starter not in _chars(world):
        return None
    c = _chars(world)[starter]
    if any(x["title"].lower() == str(tag.get("title") or "").lower() for x in projects_of(world, starter)):
        return None
    inn = [pid_of(n) for n in tag.get("joined") or []]
    inn = [x for x in inn if x and x != starter]
    others = [x for x in ps if x != starter and x not in inn]
    p = start(world, c, tag.get("description") or tag.get("title"), title=tag.get("title"),
              kind=tag.get("kind"), cls=tag.get("class"), description=tag.get("description"),
              invite_ids=others, members_now=inn, source="conversation")
    if not p:
        return None
    if tag.get("goal"):
        p["goal"] = tag["goal"]
    if tag.get("deadline"):
        p["deadline"] = tag["deadline"]
    log(world, p, f"came up in a conversation between {' and '.join(_first(world, x) for x in ps)}")
    return p


_STOP = {"the", "a", "an", "and", "of", "for", "our", "my", "project", "plan", "with", "to", "in", "on", "new"}


def _words(t):
    return {w for w in re.findall(r"[a-z]{3,}", str(t or "").lower()) if w not in _STOP}


def _similar(world, tag, participants):
    """An active project with much the same title, belonging to someone in these people's households or circles
    (live 2026-12-13: "Community Garden" and "Community Garden Project" came from two conversations)."""
    tw = _words(tag.get("title"))
    if not tw:
        return None
    close = set(participants)
    for x in participants:
        c = _chars(world).get(x) or {}
        close |= set((c.get("relationships") or {}).keys())
    best, score = None, 0.0
    for p in all_projects(world).values():
        if p["state"] == "concluded" or not (close & set(p.get("members") or {})):
            continue
        pw = _words(p["title"])
        j = len(tw & pw) / max(1, len(tw | pw))
        if j > score:
            best, score = p, j
    return best if score >= 0.5 else None


# ── migration from systems/social_projects.py ───────────────────────────────────────────────────────────────────────

_OLD_STATES = {"idea": "concept", "proposed": "concept", "planning": "planning", "scheduled": "planning",
               "active": "ongoing", "paused": "inactive"}
_ENGINE_TYPES = ("sports", "sport", "fixture", "hobby_session", "world_event")


def _migrate(world):
    """Sim-made projects of the old model, moved here once (sports fixtures, hobby sessions and world events stay)."""
    if world.get("_projects_migrated"):
        return
    world["_projects_migrated"] = True
    old = world.get("social_projects") or {}
    parts = world.get("project_participants") or {}
    tasks = world.get("project_tasks") or {}
    for op in old.values():
        org = op.get("organizer_id")
        if org not in _chars(world) or str(op.get("project_type") or "").lower() in _ENGINE_TYPES \
                or op.get("world_authored") or op.get("source") in ("sports", "hobbies", "world"):
            continue
        state = _OLD_STATES.get(op.get("status"), "concluded")
        if state == "concluded":
            continue
        p = start(world, _chars(world)[org], op.get("description") or op.get("title"), title=op.get("title"),
                  description=op.get("description"), source="migrated")
        p["state"] = state
        for pa in parts.values():
            if pa.get("project_id") == op.get("project_id") and pa.get("character_id") in _chars(world) \
                    and pa["character_id"] not in p["members"]:
                p["members"][pa["character_id"]] = _member_record(world)
        for tid in op.get("task_ids") or []:
            t = tasks.get(tid) or {}
            if t.get("title"):
                p["tasks"].append({"id": f"t{len(p['tasks']) + 1}", "title": t["title"], "by": org,
                                   "assignee": t.get("assignee_id"),
                                   "status": "done" if t.get("status") == "completed" else
                                             "dropped" if t.get("status") in ("failed", "cancelled") else
                                             "taken" if t.get("assignee_id") else "open",
                                   "created_tick": _tick(world)})
        log(world, p, "moved over from the old project list")
        _sync_hobbies(world, p)


# ── what sims see ───────────────────────────────────────────────────────────────────────────────────────────────────

def _line(world, p, c):
    r = p["members"].get(c["id"]) or {}
    others = [_first(world, m) for m in members(p) if m != c["id"]]
    head = f"Project \"{p['title']}\" ({p['kind']}, {p['state']}" + (f", with {', '.join(others)}" if others else ", on your own") \
        + (", you lead it" if p["leader"] == c["id"] else f", led by {_first(world, p['leader'])}") + "): " + p["description"]
    bits = [head]
    if p["state"] == "concept":
        who = [i["name"] for i in p["invitees"] if i["status"] in ("invited", "to_ask")]
        bits.append("Looking for people to join" + (f" (asked: {', '.join(who)})" if who else "") + ".")
    elif p["state"] == "planning":
        bits.append("Agreeing how it will work" + (" -- you write the plan (plan_project)." if p["leader"] == c["id"] else "."))
    if p.get("rhythm"):
        bits.append(rhythm_text(p["rhythm"]).capitalize() + ".")
    if p.get("goal"):
        bits.append(f"Goal: {p['goal']}" + (f" by {p['deadline']}" if p.get("deadline") else "") + ".")
    nm = p.get("next_meeting")
    if nm and not nm.get("held"):
        bits.append(f"Next meeting {nm['date']} {nm['start']} at {_where_name(world, nm.get('where'))}.")
    if p.get("intention"):
        bits.append(f"Next: {p['intention']}.")
    mine = list(p.get("shared") or []) + list(r.get("responsibilities") or [])
    if mine:
        bits.append(f"Your part: {'; '.join(mine)}.")
    my_t = [t["title"] for t in p["tasks"] if t["status"] == "taken" and t.get("assignee") == c["id"]]
    open_t = [t["title"] for t in p["tasks"] if t["status"] == "open"]
    if my_t:
        bits.append(f"Your tasks: {'; '.join(my_t[:3])}.")
    if open_t:
        bits.append(f"Open for anyone: {'; '.join(open_t[:3])}.")
    if p["blockers"]:
        bits.append("Held up: " + "; ".join(f"{_first(world, b['by'])} -- {b['what']}" for b in p["blockers"][:3]) + ".")
    if p.get("on_hold"):
        bits.append("On hold" + (f", waiting for {p['on_hold']['waiting_for']}" if p["on_hold"].get("waiting_for") else "") + ".")
    for v in _open_votes(p):
        if c["id"] not in v["votes"]:
            bits.append(f"Vote open: {v['what']} (project_vote yes or no).")
    if p["ledger"]:
        bits.append(f"Money: ${balance(p):.0f} in the pot.")
    if p["state"] == "ongoing" and not r.get("paused"):
        bits.append("It's one of your hobbies right now." if p["kind"] == "private" else "")
    return " ".join(b for b in bits if b)


def prompt_lines(c, world):
    """For the prompt (brain/context_builder.py's household plans section)."""
    out = []
    mine = [p for p in projects_of(world, c["id"]) if not p["members"][c["id"]].get("paused")]
    mine.sort(key=lambda p: -p["members"][c["id"]].get("involvement", 0))
    for p in mine[:MAX_ACTIVE]:
        out.append(_line(world, p, c))
    paused = [p["title"] for p in projects_of(world, c["id"]) if p["members"][c["id"]].get("paused")]
    if paused:
        out.append(f"Put aside for now: {', '.join(paused)}.")
    for p in invitations_for(world, c["id"]):
        inv = next(i for i in p["invitees"] if i.get("id") == c["id"])
        out.append(f"{_first(world, inv.get('by'))} asked you to join \"{p['title']}\": {p['description']} "
                   f"(join_project or decline_project).")
    if any(a["status"] == "asked" and c in _parents(world, _chars(world).get(a["child"]) or {})
           for p in all_projects(world).values() for a in p.get("approvals") or []):
        for p in all_projects(world).values():
            for a in p.get("approvals") or []:
                child = _chars(world).get(a["child"]) or {}
                if a["status"] == "asked" and c in _parents(world, child):
                    out.append(f"{_first(world, a['child'])} asks if they may {a['what']} (approve_project yes or no).")
    # the household: what the people they live with are doing
    hid = c.get("household_id")
    if hid:
        seen = {p["id"] for p in mine}
        for p in all_projects(world).values():
            if p["id"] in seen or p["state"] not in ("planning", "ongoing"):
                continue
            kin = [m for m in members(p) if (_chars(world).get(m) or {}).get("household_id") == hid and m != c["id"]]
            if not kin:
                continue
            nm = p.get("next_meeting")
            ts = [f"{t['title']} ({_first(world, t['assignee'])})" for t in p["tasks"]
                  if t["status"] == "taken" and t.get("assignee") in kin][:2]
            out.append(f"{', '.join(_first(world, k) for k in kin)}'s project \"{p['title']}\": {p['description']}"
                       + (f" Next meeting {nm['date']} {nm['start']} at {_where_name(world, nm.get('where'))}." if nm and not nm.get("held") else "")
                       + (f" Their tasks: {'; '.join(ts)}." if ts else ""))
    return out


def offered_actions(c, world):
    """Which project actions to offer (brain/context_builder.py)."""
    acts = ["start_project"]
    mine = projects_of(world, c["id"])
    if invitations_for(world, c["id"]):
        acts += ["join_project", "decline_project"]
    if mine:
        acts += ["leave_project", "add_project_task", "take_project_task", "finish_project_task", "report_blocker",
                 "call_project_meeting", "put_money_in_project", "spend_project_money", "set_project_state",
                 "project_earnings"]
        if any(p["state"] in ("concept", "planning", "ongoing") for p in mine):
            acts.append("invite_to_project")
        if any(p["leader"] == c["id"] and p["state"] in ("planning", "concept") for p in mine):
            acts.append("plan_project")
        if any(p["leader"] == c["id"] and p["state"] == "concept" for p in mine):
            acts.append("go_solo")
        if any(p["blockers"] for p in mine):
            acts.append("clear_blocker")
        if any(c["id"] not in v["votes"] for p in mine for v in _open_votes(p)):
            acts.append("project_vote")
    if any(a["status"] == "asked" and c in _parents(world, _chars(world).get(a["child"]) or {})
           for p in all_projects(world).values() for a in p.get("approvals") or []):
        acts.append("approve_project")
    return acts


# ── the actions ─────────────────────────────────────────────────────────────────────────────────────────────────────

ACTIONS = ("start_project", "invite_to_project", "join_project", "decline_project", "leave_project", "go_solo",
           "plan_project", "add_project_task", "take_project_task", "finish_project_task", "project_vote",
           "report_blocker", "clear_blocker", "call_project_meeting", "put_money_in_project", "spend_project_money",
           "project_earnings", "set_project_state", "approve_project")


def which(world, c, words, pool=None):
    """The project they mean: by id, by the words in its title, or the only one they have."""
    pool = pool if pool is not None else projects_of(world, c["id"])
    w = str(words or "")
    m = re.search(r"prj_[0-9a-f]{8}", w)
    if m:
        p = get(world, m.group(0))
        if p and p in pool:
            return p
    ws = set(re.findall(r"[a-z]{3,}", w.lower()))
    best, score = None, 0
    for p in pool:
        s = len(ws & set(re.findall(r"[a-z]{3,}", (p["title"] + " " + p["description"]).lower())))
        if s > score:
            best, score = p, s
    if best:
        return best
    if pool:
        return max(pool, key=lambda p: p["members"].get(c["id"], {}).get("involvement", 0) if c["id"] in p["members"] else 0)
    return None


def route(c, world, action):
    """action_router.py: one of ACTIONS."""
    t = action.get("type")
    words = str(action.get("about") or action.get("detail") or action.get("reason") or action.get("say") or "")
    target = action.get("target_id")
    if t == "start_project":
        names = action.get("invite") or []
        return start(world, c, words, invite_ids=[target] if target in _chars(world) else [],
                     invite_names=names if isinstance(names, list) else [])
    if t == "approve_project":
        return approve(world, c, words)
    if t in ("join_project", "decline_project"):
        p = which(world, c, words, invitations_for(world, c["id"])) or \
            (which(world, c, words, [x for x in all_projects(world).values() if x["state"] in ACTIVE])
             if t == "join_project" else None)
        if not p:
            return None
        return join(world, p, c) if t == "join_project" else decline(world, p, c)
    p = which(world, c, words)
    if not p:
        _tell(c, "You're not part of a project like that.")
        return None
    _touch(world, p, c["id"], 0.01)
    if t == "invite_to_project":
        if target in _chars(world):
            return invite(world, p, c, target)
        m = re.search(r"\b(?:ask|invite)\s+([A-Z][a-z]+)", words)
        return _invite_by_name(world, p, c, m.group(1)) if m else None
    if t == "leave_project":
        return leave(world, p, c, words)
    if t == "go_solo":
        return go_solo(world, p, c)
    if t == "plan_project":
        if p["leader"] != c["id"]:
            return open_vote(world, p, c, "plan", f"change the plan: {words}", {"words": words})
        if p["state"] == "concept" and len(members(p)) < 2:
            go_solo(world, p, c)
        _submit(world, ("plan", p["id"]), _plan_req(world, p, words))
        log(world, p, f"{_first(world, c['id'])} proposed the plan: {words}", by=c["id"])
        return True
    if t == "add_project_task":
        tw = re.sub(r"(?i)^.*?(task|to do)[:\-]\s*", "", words) or words
        return add_task(world, p, c, tw, assignee=target if target in p["members"] else None)
    if t == "take_project_task":
        return take_task(world, p, c, words)
    if t == "finish_project_task":
        return finish_task(world, p, c, words)
    if t == "project_vote":
        return cast(world, p, c, not re.search(r"\b(no|against|nope|don't|dont)\b", words.lower()), words)
    if t == "report_blocker":
        whole = bool(re.search(r"\b(everyone|whole|all of us|can't go on|stuck)\b", words.lower()))
        return report_blocker(world, p, c, words, whole=whole and c["id"] == p["leader"])
    if t == "clear_blocker":
        return clear_blocker(world, p, c, words)
    if t == "call_project_meeting":
        return call_meeting(world, p, c, words)
    if t == "put_money_in_project":
        return contribute(world, p, c, words)
    if t == "spend_project_money":
        return spend(world, p, c, words)
    if t == "project_earnings":
        return earn(world, p, c, words)
    if t == "set_project_state":
        return set_state_action(world, p, c, words)
    return None


# ── wiring ──────────────────────────────────────────────────────────────────────────────────────────────────────────

from core.event_bus import subscribe as _subscribe        # noqa: E402
_subscribe("activity_finished", on_activity_finished)
_scheduler.register_recurring(OWNER, sweep, SWEEP_S, offset=17)
_scheduler.register_daily(OWNER + "_daily", daily, at=4 * 3600 + 600)
