"""
systems/family_roles.py (the user, 2026-12-03): kids act like kids, the grown-ups in charge are the boss.

Live: Alexander, 6, told his mother to help him clean the house and was miserable being the only one cleaning; she
suggested a vacation.

  - a child doesn't react to mess: no blaming anyone, no cleaning the house on their own; a teen doesn't blame parents
  - a child holds nothing against a parent over the household (a mess, a chore not done) -- but does when it lands on
    them (no dinner, nobody picking them up); a parent still holds it against a child who didn't do their chore
  - old household grievances a child holds against a parent are dropped
  - a child doesn't ask a parent to help with the chores, doesn't bring up the housework, isn't told the parents' chores
  - the script writer and each one's own prompt are told who's in charge

Run:   python tests/test_kids_are_kids.py
"""
import os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
from systems import family_roles as FR
from systems.grievances import add_grievance

def fresh():
    w = make_world()
    w["tick"] = 500000
    w["calendar"] = {"year": 2026, "month": 12, "day": 3, "hour": 18, "minute": 0, "second": 0, "minute_of_day": 1080,
                     "weekday": "Thursday", "timestamp": 1796000000.0}
    ensure_world_defaults(w)
    ids = list(w["characters"])
    mom, kid, teen = (w["characters"][i] for i in ids[:3])
    mom.update(name="Rebecca Carter", age=34, age_group="adult", sex="female", household_id="hh", memories=[], grievances=[])
    kid.update(name="Alexander Carter", age=6, age_group="child", sex="male", household_id="hh", memories=[], grievances=[],
               cleanliness_threshold=95, traits=["organized"])
    teen.update(name="Pamela Carter", age=15, age_group="teen", sex="female", household_id="hh", memories=[], grievances=[])
    mom["relationships"] = {kid["id"]: {"kinship": "parent", "friendship": 70, "trust": 70},
                            teen["id"]: {"kinship": "parent", "friendship": 60, "trust": 60}}
    kid["relationships"] = {mom["id"]: {"kinship": "child", "friendship": 70, "trust": 70}}
    teen["relationships"] = {mom["id"]: {"kinship": "child", "friendship": 60, "trust": 60}}
    w["households"] = {"hh": {"members": [mom["id"], kid["id"], teen["id"]], "home_id": kid.get("building_id")}}
    return w, mom, kid, teen

w, mom, kid, teen = fresh()
check("who's in charge: Mom of both kids, not the other way round", FR.in_charge_of(w, mom, kid) and FR.in_charge_of(w, mom, teen)
      and not FR.in_charge_of(w, kid, mom) and not FR.in_charge_of(w, teen, kid))

add_grievance(kid, mom["id"], "left_mess", w)
add_grievance(kid, mom["id"], "contract_violated", w, details={"commitment": "help with cleaning the living room"})
add_grievance(kid, mom["id"], "contract_violated", w, details={"commitment": "clean up after dinner"})
check("a child holds nothing against Mom over the housework", not kid["grievances"], kid["grievances"])
add_grievance(kid, mom["id"], "contract_violated", w, details={"commitment": "pick me up from soccer practice"})
add_grievance(kid, mom["id"], "family_dinner_skipped", w)
check("... but does when it lands on him: no ride, no dinner", len(kid["grievances"]) == 2, kid["grievances"])
add_grievance(mom, kid["id"], "contract_violated", w, details={"commitment": "tidy your room"})
check("Mom still holds it against him when he didn't do his chore", mom["grievances"], mom["grievances"])
add_grievance(kid, teen["id"], "left_mess", w)
check("between siblings it's as before", any(g["caused_by"] == teen["id"] for g in kid["grievances"]))
add_grievance(teen, mom["id"], "left_mess", w)
check("a teen doesn't hold the household against Mom either", not teen["grievances"])

# the mess
from systems import chores as CH
w, mom, kid, teen = fresh()
zone = CH.zone_key_for_character(kid) or kid.get("building_id")
w["room_cleanliness"] = {zone: 5.0}
kid["active_intentions"] = []
CH.maybe_react_to_mess(kid, w)
check("a child sees the mess and does nothing about it: no blame, no cleaning", not kid["grievances"]
      and not any(i.get("type") == "clean_zone" for i in kid.get("active_intentions") or []), kid.get("active_intentions"))
blamed = {getattr(CH._find_someone_to_blame(w, teen), "get", lambda k: None)("id") for _ in range(30)}
check("a teen blaming someone for the mess never picks Mom", mom["id"] not in blamed, blamed)

# conversation
from systems import conversation_motivation as MO, conversation_topics as CT
w, mom, kid, teen = fresh()
kid["grievances"] = [{"id": "g1", "caused_by": mom["id"], "event_type": "contract_violated", "weight": 25,
                      "details": {"commitment": "help clean the house"}},
                     {"id": "g2", "caused_by": mom["id"], "event_type": "contract_violated", "weight": 12,
                      "details": {"commitment": "pick me up from school"}}]
kid["social_intentions"] = []
kid["active_intentions"] = [{"type": "clean_zone", "category": "chores", "target_id": mom["id"], "reason": "mess"}]
MO.refresh(kid, w)
check("an old household grievance against Mom is dropped; the missed pickup stays", [g["id"] for g in kid["grievances"]] == ["g2"],
      kid["grievances"])
check("he doesn't want to ask Mom for help with the chores", not any(i["intention"] == "ask_for_help" and i["target_id"] == mom["id"]
                                                                   for i in kid["social_intentions"]), kid["social_intentions"])
topics = [x["topic"] for x in CT.candidates(kid, mom, w)]
check("he doesn't bring up the housework with Mom", not any(t.startswith("household.") for t in topics), topics)
_resolve = CT.resolve
CT.resolve = lambda c, o, w_, tid: {"subject": "the chores"}       # every topic has something to say, both ways
mt = [x["topic"] for x in CT.candidates(mom, kid, w)]
kt = [x["topic"] for x in CT.candidates(kid, mom, w)]
CT.resolve = _resolve
check("... she still can with him (same topics on offer both ways)", any(t.startswith("household.") for t in mt)
      and not any(t.startswith("household.") for t in kt), (mt, kt))

from systems.agreements import prompt_lines
kid["agreements"] = [{"kind": "task", "mine": False, "responsible": mom["id"], "with": [mom["id"]], "obligation": "clean the living room", "status": "missed"},
                     {"kind": "task", "mine": False, "responsible": mom["id"], "with": [mom["id"]], "obligation": "drive me to dance class", "status": "pending"}]
pl = " ".join(prompt_lines(kid, w))
check("he isn't told Mom's chores, but is told her promise to drive him", "living room" not in pl and "dance class" in pl, pl)

from llm import talk_script as TS
req = TS.build_request(w, kid, mom, "in_person", opener="Mom?", ack="Yes, sweetie?")
pr = TS._prompt(req)
check("the script writer is told who's in charge, and that he's six and acts it", "Who's in charge:" in pr and "is 6 and acts it"
      in pr and "Rebecca is Alexander's mother" in pr, pr[-1500:])
r = FR.own_line(w, kid, mom)
check("his own prompt: Mom's in charge, the house isn't his business", r and "in charge" in r and "not yours" in r, r)
r = FR.own_line(w, mom, kid)
check("hers: she's in charge of him", r and r.startswith("You're in charge of Alexander"), r)
check("no role line between two grown-ups", FR.role_line(w, mom, {"id": "x", "name": "Bob", "age": 40}) is None)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
