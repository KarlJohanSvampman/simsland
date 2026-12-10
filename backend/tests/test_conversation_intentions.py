"""
Conversation intentions, topics, patterns and moves (design doc "Conversation intentions, threads and moves", stages 1-4).

A. The registries load and agree with each other (49 topics, 17 intentions, 12 moves, 100 patterns).
B. Memories get topic tags when written; {recall} finds them by keyword, or by tag when no keywords are given.
C. Intentions: at most 5, each with its own priority; they fade; life raises them (a grievance, something to vent
   about -- told to someone else --, good news).
D. Topics come with a real subject from the world; sensitive ones need closeness; a pair cools down on a topic.
E. Patterns: seeds filled from the world, never with a {variable} left; a pattern that can't be filled is skipped.
F. Moves and depth: a shortlist that follows the intention and the moment; depth 1-3.
G. Wiring: the intention weighs the acts and shows in the prompt with seeds; the script writer's brief carries both
   plans, the topic and the depth; lines come back labelled with their move.

Run inside the backend container:   python tests/test_conversation_intentions.py
"""
import os, sys, random
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from systems import conversation_registry as REG
from systems.conversation_acts import ACTS

# A
T, I, M, P = REG.topics(), REG.intentions(), REG.moves(), REG.patterns()
check("A: 49 topics, 17 intentions, 12 moves, 106 patterns", (len(T), len(I), len(M), len(P)) == (49, 17, 12, 106),
      (len(T), len(I), len(M), len(P)))
check("A: pattern ids unique", len({p["id"] for p in P}) == len(P))
check("A: every pattern serves a known intention with a known act",
      all(p["intention"] in I and p["act"] in ACTS for p in P), [p["id"] for p in P if p["intention"] not in I or p["act"] not in ACTS])
check("A: every pattern's topics exist", all(t == "*" or t in T for p in P for t in p["topics"]))
check("A: every topic's types are acts", all(REG.act_of(k) in ACTS for t in T.values() for k in t["types"]),
      sorted({k for t in T.values() for k in t["types"] if REG.act_of(k) not in ACTS}))
check("A: every intention's acts, moves and topics exist",
      all(a in ACTS for i in I.values() for a in i["acts"]) and all(m in M for i in I.values() for m in i["moves"])
      and all(t in T for i in I.values() for t in i["topics"]))
check("A: chores is a household topic", "household.chores" in T)

# a household: Kathleen and Robert
from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
def fresh():
    w = make_world()
    w["tick"] = 500000
    w["calendar"] = {"year": 2026, "month": 12, "day": 1, "hour": 18, "minute": 0, "second": 0, "minute_of_day": 1080,
                     "weekday": "Tuesday", "timestamp": 1796000000.0}
    w["weather"] = {"label": "cold and rainy, 4C", "condition": "rain"}
    ensure_world_defaults(w)
    k, r = w["characters"]["kathleen"], w["characters"]["robert"]
    k.update(age=38, sex="female", traits=["empathetic"], hobbies=["gardening", "reading"], memories=[], emotion="calm")
    r.update(age=40, sex="male", traits=["funny"], hobbies=["gardening"], memories=[], emotion="calm")
    k.setdefault("relationships", {})["robert"] = {"friendship": 70, "trust": 70, "kinship": "spouse"}
    r.setdefault("relationships", {})["kathleen"] = {"friendship": 70, "trust": 70, "kinship": "spouse"}
    return w, k, r

# B
from brain.memory import store_memory
from systems import conversation_topics as CT
w, k, r = fresh()
m = store_memory(k, "My boss gave my project to a colleague again.", importance=0.6, tick=w["tick"])
check("B: a memory is tagged with the topics it touches", "work.colleagues" in (m.get("topics") or []), m.get("topics"))
check("B: recall by keyword", (CT.recall(k, w, keywords=["project"]) or "").startswith("my boss gave"), CT.recall(k, w, keywords=["project"]))
check("B: recall by the topic tag", CT.recall(k, w, topic="work.colleagues") is not None)
check("B: nothing about an unrelated topic", CT.recall(k, w, topic="ideas.physics") is None)

# C
from systems import conversation_motivation as MO
w, k, r = fresh()
for n, (intent, s) in enumerate([("catch_up", .3), ("bond", .4), ("gossip", .5), ("flirt", .6), ("confide", .7)]):
    MO.raise_intention(k, w, intent, "robert", s, "test")
pr = sorted(i["priority"] for i in k["social_intentions"])
check("C: five intentions, priorities 1-5, no two alike", pr == [1, 2, 3, 4, 5], pr)
check("C: a sixth weaker than all five doesn't get in", MO.raise_intention(k, w, "reconnect", "robert", 0.1, "x") is None
      and len(k["social_intentions"]) == 5)
MO.raise_intention(k, w, "make_amends", "robert", 0.9, "x")
check("C: a stronger one pushes the weakest out", len(k["social_intentions"]) == 5
      and "catch_up" not in [i["intention"] for i in k["social_intentions"]]
      and k["social_intentions"][0]["intention"] == "make_amends" and k["social_intentions"][0]["priority"] == 1)
s0 = next(i["strength"] for i in k["social_intentions"] if i["intention"] == "confide")
w["tick"] += int(I["confide"]["half_life_hours"] * 3600)
MO.decay(k, w)
s1 = next(i["strength"] for i in k["social_intentions"] if i["intention"] == "confide")
check("C: it halves over its half-life", abs(s1 - s0 / 2) < 0.01, (s0, s1))

w, k, r = fresh()
k["grievances"] = [{"caused_by": "robert", "weight": 12.0, "details": {"commitment": "do the dishes after dinner"}}]
w["characters"]["susan"]["relationships"] = {}
k["relationships"]["susan"] = {"friendship": 60, "trust": 60}
k["_wants_to_vent"] = [{"about": "robert", "what": "the dishes piling up (unresolved)"}]
store_memory(k, "You got the part in the play!", importance=0.7, tags=["achievement"], tick=w["tick"] + 1, emotional_impact=0.5)
k["_motivation_seen_tick"] = w["tick"]
w["tick"] += 5
MO.refresh(k, w)
got = {(i["intention"], i["target_id"]) for i in k["social_intentions"]}
check("C: a grievance -> resolve the tension with him", ("resolve_tension", "robert") in got, got)
check("C: venting about him goes to someone else", ("seek_reassurance", "susan") in got
      and ("seek_reassurance", "robert") not in got, got)
check("C: good news -> share it with the person she'd tell first", any(x[0] == "share_excitement" for x in got), got)
want = MO.for_partner(k, r, w)
check("C: with Robert she acts on the one aimed at him", want["target_id"] == "robert" and want["intention"] in
      ("resolve_tension", "share_excitement"), want)

# D
w, k, r = fresh()
stranger = w["characters"]["susan"]
stranger.update(age=40, relationships={})
k["relationships"].pop("susan", None)
pol = [c["topic"] for c in CT.candidates(k, stranger, w)]
check("D: no politics with a stranger", "society.politics" not in pol)
check("D: the weather, with anyone", "daily_life.weather" in pol)
k["grievances"] = [{"caused_by": "robert", "weight": 1.0, "details": {"commitment": "clean up at the same time every day"}}]
hit = CT.resolve(k, r, w, "people.between_us")
check("D: what's between them has a real subject", hit and hit["subject"] == "clean up at the same time every day", hit)
CT.note_talked(k, "robert", "daily_life.weather", w)
check("D: a topic just talked about cools down", "daily_life.weather" not in [c["topic"] for c in CT.candidates(k, r, w)])
check("D: a shared hobby is the hobby topic's subject", (CT.resolve(k, r, w, "leisure.hobbies") or {}).get("subject") == "gardening")

# E
from systems import conversation_patterns as CP
w, k, r = fresh()
hit = {"topic": "people.between_us", "subject": "the dishes"}
pat = CP.pick(k, r, w, "resolve_tension", "inquiry", hit, rng=random.Random(1))
check("E: a pattern with filled seeds", pat and pat["seeds"] and all("{" not in s for s in pat["seeds"])
      and any("the dishes" in s for s in pat["seeds"]), pat)
pat2 = CP.pick(k, r, w, "ask_for_help", "request", {"topic": "events.matches_and_gigs"}, rng=random.Random(1))
check("E: a ride pattern needs an event -- without one it isn't used", not pat2 or pat2["pattern"] != "ask_for_ride", pat2)
pat3 = CP.pick(k, r, w, "seek_companionship", "smalltalk", {"topic": "daily_life.weather"}, rng=random.Random(2))
check("E: small talk about the weather uses the weather", pat3 and any("Raining" in s or "weather" in s for s in pat3["seeds"]), pat3)

# F
from systems.conversation_moves import move_plan, target_depth
w, k, r = fresh()
plan = move_plan(k, r, w, "make_amends")
check("F: the intention's moves lead", set(plan["moves"]) & set(I["make_amends"]["moves"]), plan)
r["emotion"] = "sad"
plan2 = move_plan(r, k, w, "bond")
k_sad = move_plan(k, r, w, "catch_up")
check("F: someone sad across from them -> empathize", "empathize" in k_sad["moves"], k_sad)
d = target_depth(k, r, w, "confide", "people.relationships")
check("F: depth 1-3", d in (1, 2, 3), d)

# G
from systems import conversation_acts as A
w, k, r = fresh()
MO.raise_intention(k, w, "share_excitement", "robert", 0.9, "you got the part in the play", subject="getting the part in the play")
p = A.pick(k, r, w)
check("G: the intention picks an act that serves it", p and p["act"] in I["share_excitement"]["acts"], p and p["act"])
check("G: ... with the intention and a subject", p and p.get("intention") == "share_excitement" and p.get("subject"), p)
check("G: ... and seeds for the opener", p and p.get("seeds") and all("{" not in s for s in p["seeds"]), p and p.get("seeds"))
k["perception"] = {"visible_people": [{"id": "robert", "distance": 1}]}
A._talking_range = lambda world, c, other: True
lines = A.prompt_lines(k, w)
check("G: the prompt says what she wants and how she might open",
      any(l.startswith("What you want from Robert") for l in lines) and any(l.startswith("You might open with") for l in lines), lines)

from llm import talk_script as TS
req = TS.build_request(w, k, r, "in_person", opener="Guess what!", ack="What?")
check("G: the brief carries both plans, the topic and the depth", req.get("a_plan", {}).get("intention") == "share_excitement"
      and req.get("b_plan", {}).get("moves") and req.get("depth") in (1, 2, 3) and "topic" in req, {k2: req.get(k2) for k2 in ("a_plan", "b_plan", "topic", "depth")})
prompt = TS._prompt(req)
check("G: the prompt asks for act|move labels and shows what she wants", "[act|move]" in prompt and ("What Kathleen wants" in prompt or "What else Kathleen wants" in prompt)
      and "leans toward" in prompt and "How deep it goes" in prompt, prompt[-900:])
out = TS.parse(req, "Kathleen [share|disclose]: I got the part!\nRobert [praise|empathize]: That's amazing, love.\nKathleen [smalltalk]: Thanks.")
check("G: lines come back with their move", [x.get("move") for x in out] == ["disclose", "empathize", None], out)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
