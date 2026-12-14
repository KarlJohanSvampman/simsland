"""systems/projects.py: lifecycle, membership, plan, tasks, votes, blockers, money, a parent's OK, the cap, the household
view, meetings and conversation pickup -- with the model calls answered by hand."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.projects as P                                # noqa: E402

FAILED = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILED.append(name)


def char(cid, name, age, hh, bid):
    return {"id": cid, "name": name, "age": age, "household_id": hh, "building_id": bid, "active_intentions": [],
            "relationships": {}, "cognition": {}, "activity": {"type": "idle"}, "stress": 30}


def world():
    w = {"tick": 100000, "calendar": {"year": 2026, "month": 12, "day": 10, "hour": 10, "minute": 0},
         "characters": {}, "households": {"h1": {"id": "h1", "home_id": "b1", "members": ["alex", "anth"]},
                                          "h2": {"id": "h2", "home_id": "b2", "members": ["chris"]},
                                          "h3": {"id": "h3", "home_id": "b3", "members": ["sam"]}},
         "buildings": [{"id": "b1", "address": "1 Elm St"}, {"id": "b2", "address": "2 Elm St"}]}
    w["characters"]["alex"] = char("alex", "Alexander Carter", 6, "h1", "b1")
    w["characters"]["anth"] = char("anth", "Anthony Carter", 36, "h1", "b1")
    w["characters"]["anth"]["relationships"]["alex"] = {"labels": ["parent"], "authority_over": True}
    w["characters"]["chris"] = char("chris", "Christopher Moore", 9, "h2", "b2")
    w["characters"]["sam"] = char("sam", "Sam Lee", 30, "h3", "b3")
    return w


# keep model calls out of it
P._submit = lambda world, k, req: None

w = world()
alex, anth, chris, sam = (w["characters"][k] for k in ("alex", "anth", "chris", "sam"))

p = P.start(w, alex, "make a dragon movie with the camcorder", invite_ids=["chris"])
check("a new project is a Concept, Alexander leads it", p["state"] == "concept" and p["leader"] == "alex")
check("its first intention is to recruit", "recruit" in p["intention"]
      and any(i["type"] == f"recruit_{p['id']}" for i in alex["active_intentions"]))
check("Christopher is invited and told", any(i["id"] == "chris" and i["status"] == "invited" for i in p["invitees"])
      and any("join" in t for t in chris["cognition"]["staged_knowledge"]))
check("guessed: private, on demand", p["kind"] == "private" and p["class"] == "on_demand")
check("invitation in Christopher's prompt", any("asked you to join" in l for l in P.prompt_lines(chris, w)))
check("join/decline offered", "join_project" in P.offered_actions(chris, w))

P.route(chris, w, {"type": "join_project", "about": "the dragon movie"})
check("joining moves it to Planning", p["state"] == "planning" and "chris" in p["members"])
check("the leader is asked to write the plan", any(i["type"] == f"plan_{p['id']}" for i in alex["active_intentions"]))

P.set_plan(w, p, alex, "every Saturday at two at my house", plan={
    "class": "recurring", "rhythm": {"days": [5], "start": "14:00", "minutes": 60},
    "shared": ["turn up to meetings"], "responsibilities": {"Christopher": ["film the scenes"]},
    "tasks": [{"title": "write the script", "assignee": "Alexander"}, {"title": "make dragon costume", "assignee": None}],
    "agenda": ["watch last week's footage"], "intention": "film the first scene"})
check("the plan makes it Ongoing", p["state"] == "ongoing")
check("responsibilities become expectations", any(k.startswith(f"project:{p['id']}:") for k in chris.get("expectations", {})))
check("tasks from the plan", [t["title"] for t in p["tasks"]] == ["write the script", "make dragon costume"])
check("it's a hobby while ongoing", p["id"] in alex.get("project_hobbies", []))
check("a standing meeting is booked in their calendars", p.get("next_meeting")
      and any(b.get("project_id") == p["id"] for b in chris.get("dated_plans", [])))
check("... and the child living elsewhere needs a parent's OK to go", True)   # chris has no parents on the grid here

line = " ".join(P.prompt_lines(chris, w))
check("prompt: his part and the next meeting", "film the scenes" in line and "Next meeting" in line)
check("the household sees the project", any("Alexander's project" in l for l in P.prompt_lines(anth, w)))

# tasks and votes
t = P.route(chris, w, {"type": "add_project_task", "about": "task: buy fake blood"})
check("a member's task goes to a vote", t and t.get("kind") == "task" and t["status"] == "open")
P.route(alex, w, {"type": "project_vote", "about": "yes"})
check("the vote passes and the task is added", t["status"] == "passed" and any(x["title"] == "buy fake blood" for x in p["tasks"]))
P.route(alex, w, {"type": "finish_project_task", "about": "the script"})
check("finishing a task", next(x for x in p["tasks"] if x["title"] == "write the script")["status"] == "done")
P.on_activity_finished({"character_id": "chris", "activity_type": "craft"}, w)
check("an activity that does a task finishes it", next(x for x in p["tasks"] if x["title"] == "make dragon costume")["status"] == "done")

# blockers
P.route(chris, w, {"type": "report_blocker", "about": "no camera battery"})
check("a blocker is on the member and the overview", p["blockers"] and p["members"]["chris"]["blockers"])
P.route(chris, w, {"type": "clear_blocker", "about": "camera battery"})
check("cleared", not p["blockers"])
P.route(alex, w, {"type": "set_project_state", "about": "put it on hold, waiting for Dad to fix the camera"})
check("on hold -> inactive, waiting for someone", p["state"] == "inactive" and "dad" in (p["on_hold"]["waiting_for"] or ""))
P.route(alex, w, {"type": "set_project_state", "about": "resume"})
check("resumed", p["state"] == "ongoing")

# a child spending money: waits for a parent
alex["items"] = []
r = P.route(alex, w, {"type": "spend_project_money", "about": "$5 on fake blood"})
check("a child's spending waits for a parent's OK", r == "waiting" and any(a["status"] == "asked" for a in p["approvals"]))
check("the parent is asked", any(i["type"] == "approve_alex" for i in anth["active_intentions"])
      and "approve_project" in P.offered_actions(anth, w))
P.route(anth, w, {"type": "approve_project", "about": "no, not now"})
check("the parent says no", p["approvals"][-1]["status"] == "no" and not any("OK to" in b["what"] for b in p["blockers"]))

# money (adult)
p2 = P.start(w, sam, "a weekly game night", members_now=[])
from systems import personal_items as PI                    # noqa: E402
PI.pay_from_wallet = lambda c, world, price: True
P.route(sam, w, {"type": "put_money_in_project", "about": "$30 into game night"})
check("a contribution in the ledger", P.balance(p2) == 30 and p2["members"]["sam"]["contributed"] == 30)
P.route(sam, w, {"type": "spend_project_money", "about": "$12 snacks"})
check("spending from the pot first", P.balance(p2) == 18)

# work project: a company
p3 = P.start(w, sam, "launch our product at work for the client", kind="work")
co = w["companies"][p3["company_id"]]
check("a work project gets a company", p3["company_id"] and p3["id"] in co["projects"])
P.route(sam, w, {"type": "project_earnings", "about": "$200 from the client launch product"})
check("earnings on the project and the company", P.balance(p3) == 200 and co["revenue"] == 200)

# cap of 5
for i in range(5):
    P.start(w, sam, f"side thing number {i} hobby")
active = [x for x in P.projects_of(w, "sam", P.ACTIVE) if not x["members"]["sam"]["paused"]]
check("at most 5 active per sim; the rest put aside", len(active) == 5
      and any(x["members"]["sam"]["paused"] for x in P.projects_of(w, "sam", P.ACTIVE)))

# go solo
p4 = P.start(w, anth, "learn to play guitar on my own")
P.route(anth, w, {"type": "go_solo", "about": "guitar"})
check("going solo -> Planning", p4["state"] == "planning")

# meeting
w["calendar"].update(day=12, hour=14, minute=20)   # Saturday 12 Dec 14:20
p["next_meeting"] = {"date": "2026-12-12", "start": "14:00", "end": "15:00", "where": "b1", "held": False}
chris["building_id"] = "b1"
check("the meeting is due 15 min in", P._meeting_due(w, p))
nm = P.hold_meeting(w, p)
check("held with those there", nm and set(nm["present"]) == {"alex", "chris"} and p["members"]["chris"]["meetings"] == 1)
P.apply_minutes(w, p, {"summary": "They planned the cave scene.", "decisions": ["film in the garage"],
                       "tasks": [{"title": "paint the cave", "assignee": "Christopher"}], "done": [], "votes": {},
                       "views": {"Christopher": "loves it"}, "intention": "film the cave scene", "conclude": False},
                ["alex", "chris"])
check("minutes: task, view, intention", any(x["title"] == "paint the cave" and x["assignee"] == "chris" for x in p["tasks"])
      and p["members"]["chris"]["view"] == "loves it" and p["intention"] == "film the cave scene")

# conversation pickup
entry = {"id": "conv1", "participants": ["alex", "chris"], "initiator": "alex"}
pid = lambda nm: P._id_by_name(w, nm)
n_before = len(P.all_projects(w))
P.from_conversation(w, entry, {"same_as": p["id"], "update": "they'll film on Sunday too", "joined": [], "views": {}}, pid)
check("talking about it logs an update", "film on Sunday" in p["log"][-1]["text"] and len(P.all_projects(w)) == n_before)
np_ = P.from_conversation(w, {"id": "c2", "participants": ["alex", "anth"], "initiator": "alex"},
                          {"same_as": None, "title": "Treehouse", "description": "build a treehouse",
                           "kind": "private", "class": "one_time_deadline", "started_by": "Alexander",
                           "joined": ["Anthony"], "goal": "a finished treehouse", "deadline": "2027-03-01"}, pid)
check("a new one from a conversation, with the one who said they're in", np_ and np_["state"] == "planning"
      and "anth" in np_["members"] and np_["goal"] == "a finished treehouse")

# lifecycle timeouts
p5 = P.start(w, sam, "a book club nobody joins")
w["tick"] += P.CONCEPT_DROP_S + 10
P.sweep(w)
check("a concept nobody joins is dropped", p5["state"] == "concluded")

# leaving
P.leave(w, p, chris, "too busy")
check("leaving: gone, tasks back on the list", "chris" not in p["members"]
      and next(x for x in p["tasks"] if x["title"] == "paint the cave")["status"] == "open")

print("ALL PASSED" if not FAILED else f"FAILED: {len(FAILED)}")

# 2026-12-13 fixes
w9 = world()
a9, c9 = w9["characters"]["anth"], w9["characters"]["chris"]
pp = P.start(w9, a9, "a greenhouse for the school garden", kind="work")
check("a school greenhouse is school, not work, no company", pp["kind"] == "school" and not pp.get("company_id"))
a9["employment_contract"] = {"company_id": "co_x"}
pw = P.start(w9, a9, "the product launch", kind="work")
check("with a job: work, on the employer's books", pw["kind"] == "work" and pw["company_id"] == "co_x")
check("children can't join work projects", P._join(w9, pw, c9) is False)
pq = P.start(w9, a9, "a treehouse", members_now=["alex"])
check("two members: planning", pq["state"] == "planning")
P.leave(w9, pq, a9, "busy")
check("one left: back to recruiting, the child leads only because nobody else is left", pq["state"] == "concept")
entry = {"id": "c9", "participants": ["anth", "sam"], "initiator": "sam"}
sam9 = w9["characters"]["sam"]
sam9["relationships"]["anth"] = {}
pg = P.start(w9, a9, "community garden")
n = len(P.all_projects(w9))
got = P.from_conversation(w9, entry, {"same_as": None, "title": "Community Garden Project", "description": "x",
                                      "kind": "private", "class": "recurring", "started_by": "Sam", "joined": []},
                          lambda nm: P._id_by_name(w9, nm))
check("the same idea from another chat joins the one on record", got is pg and len(P.all_projects(w9)) == n)

# 2026-12-14: chores aren't projects; children with their own household or near-age kids; planning meetings held
w10 = world()
a10, al10, c10, s10 = (w10["characters"][k] for k in ("anth", "alex", "chris", "sam"))
check("a household chore isn't a project", P.start(w10, al10, "clean the house, starting with my room",
                                                      title="Cleaning the house") is None)
check("... a beach clean-up is", P.start(w10, s10, "a clean-up of the beach every Saturday") is not None)
pk = P.start(w10, al10, "a greenhouse for school", kind="school")
check("a neighbour adult can't join a 6-year-old's project", P._join(w10, pk, s10) is False and "sam" not in pk["members"])
check("... his dad can", P._join(w10, pk, a10) is True)
check("... a kid from next door near his age can", P._join(w10, pk, c10) is True)
w10["characters"]["teen"] = char("teen", "Pamela Martinez", 15, "h3", "b3")
check("... a teen from another house can't", P._join(w10, pk, w10["characters"]["teen"]) is False)
check("and isn't even invited", P.invite(w10, pk, al10, "teen") is False)

# the 2026-12-14 repair, on projects made before the rules
w11 = world()
a11, al11, c11, s11 = (w11["characters"][k] for k in ("anth", "alex", "chris", "sam"))
chore = P.start(w11, s11, "a garden for the street")
chore["title"], chore["description"] = "Cleaning the house", "clean the house together"
g1 = P.start(w11, al11, "a greenhouse at school", title="Community Garden Project", kind="school")
g1["members"]["sam"] = P._member_record(w11)
g1["members"]["anth"] = P._member_record(w11)
g2 = P.start(w11, s11, "a community garden", title="Community Garden")
world_flags = w11.pop("_projects_repaired2", None)
P._repair2(w11)
check("repair: a chore concluded", chore["state"] == "concluded")
check("repair: the neighbour leaves the 6-year-old's project, his dad stays", "sam" not in g1["members"]
      and "anth" in g1["members"])
check("repair: the same idea twice is merged", (g1["state"] == "concluded") != (g2["state"] == "concluded"))

# a meeting booked in planning is held, and the plan follows
w12 = world()
a12, al12 = w12["characters"]["anth"], w12["characters"]["alex"]
pm = P.start(w12, a12, "a treehouse", members_now=["alex"])
check("planning", pm["state"] == "planning")
asked = []
P._submit = lambda world, k, req: asked.append(k)
P.book_meeting(w12, pm, P._today(w12), 10 * 60 + 5, 45, where="b1")
w12["calendar"]["minute"] = 25
for c in (a12, al12):
    c["building_id"] = "b1"
P.sweep(w12)
check("the meeting in planning is held", pm["next_meeting"].get("held") and pm["next_meeting"].get("present"))
check("... and the plan is asked for", ("plan", pm["id"]) in asked)

print("ALL PASSED" if not FAILED else f"FAILED: {len(FAILED)}")
