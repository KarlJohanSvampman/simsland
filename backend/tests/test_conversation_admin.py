"""
api/conversation_admin.py: the registries load and check clean; saving, renaming (with every reference) and deleting
(refused while in use) one object; a draft is checked without saving; the live view and "try a pair" work on a
snapshot without changing it.

Run:   python tests/test_conversation_admin.py
"""
import copy, json, os, shutil, sys, tempfile
from pathlib import Path
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from fastapi import FastAPI
from fastapi.testclient import TestClient
import api.conversation_admin as CA
from core.definitions import BASE as REAL

tmp = Path(tempfile.mkdtemp())
(tmp / "default").mkdir()
for f in ("conversation_topics.json", "conversation_intentions.json", "conversation_patterns.json"):
    shutil.copy(REAL / "default" / f, tmp / "default" / f)
CA.BASE = tmp

from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
W = make_world()
W["tick"] = 500000
W["calendar"] = {"year": 2026, "month": 12, "day": 1, "hour": 18, "minute": 0, "second": 0, "minute_of_day": 1080,
                 "weekday": "Tuesday", "timestamp": 1796000000.0}
ensure_world_defaults(W)
for cid, c in W["characters"].items():
    c.setdefault("memories", [])
W["characters"]["kathleen"]["social_intentions"] = [{"intention": "confide", "target_id": "robert", "strength": 0.8,
                                                     "priority": 1, "reason": "test"}]
W["threads"] = {"kathleen|robert": [{"id": "th_1", "subject": "the promotion", "state": "ongoing", "whose": "kathleen",
                                     "weight": 0.6, "updated_tick": 499000}]}
# an archive like a real one: lots of old conversations from before plans existed, a newer one with a plan
W["conversation_archive"] = {f"old{n}": {"id": f"old{n}", "names": {"a": "A", "b": "B"}, "ended_tick": 1000 + n}
                             for n in range(60)}
W["conversation_archive"]["new1"] = {"id": "new1", "names": {"kathleen": "Kathleen", "robert": "Robert"},
                                     "ended_tick": 499900, "plan": {"topic": {"id": "work.career"}, "depth": 2},
                                     "consequences": [{"who": "kathleen", "what": "felt listened to"}]}
snapshot = copy.deepcopy(W)
CA._world = lambda sim_id: W

app = FastAPI(); app.include_router(CA.router)
cl = TestClient(app)

r = cl.get("/admin/conversations").json()
d = r["data"]
check("everything loads", (len(d["topics"]), len(d["intentions"]), len(d["moves"]), len(d["patterns"])) == (49, 17, 12, 106))
errs = [p for p in r["problems"] if p["level"] == "error"]
check("the shipped registries have no errors", not errs, errs[:3])
check("catalogue: acts, resolvers, conditions, variables", {"share", "smalltalk"} <= {a["id"] for a in r["catalogue"]["acts"]}
      and "between_us" in r["catalogue"]["resolvers"] and "has_thread" in r["catalogue"]["when_keys"]
      and "thread" in r["catalogue"]["variables"])
check("usage: patterns per intention", r["usage"]["patterns_per_intention"]["catch_up"] >= 1)

# save a new pattern
pat = {"intention": "catch_up", "act": "inquiry", "topics": ["daily_life.weather"], "tones": ["casual"],
       "examples": ["Some {weather} today, {first}."]}
x = cl.put("/admin/conversations/patterns/weather_moan", json=pat)
check("a new pattern is saved", x.status_code == 200 and x.json()["created"], x.text)
check("... in the file", any(p["id"] == "weather_moan" for p in json.load(open(tmp / "default" / "conversation_patterns.json"))["patterns"]))
x = cl.put("/admin/conversations/patterns/broken", json={**pat, "examples": ["Hi {nonsense}"], "intention": "nope"})
check("a pattern with errors is refused, and says why", x.status_code == 409
      and any("nope" in p["text"] for p in x.json()["detail"]["problems"]), x.text)

# rename a topic: references follow
old = json.load(open(tmp / "default" / "conversation_topics.json"))["topics"]["daily_life.weather"]
x = cl.put("/admin/conversations/topics/daily_life.the_weather?rename_from=daily_life.weather", json=old)
d = cl.get("/admin/conversations").json()["data"]
check("renamed, and every pattern and intention that used it follows", x.status_code == 200
      and "daily_life.weather" not in d["topics"] and "daily_life.the_weather" in d["topics"]
      and any("daily_life.the_weather" in p["topics"] for p in d["patterns"] if p["id"] == "weather_moan")
      and not any("daily_life.weather" in (p.get("topics") or []) for p in d["patterns"]), x.text)

# delete
x = cl.delete("/admin/conversations/moves/disclose")
check("a move still in use can't be deleted", x.status_code == 409, x.text)
x = cl.delete("/admin/conversations/patterns/weather_moan")
check("a pattern can", x.status_code == 200)
x = cl.put("/admin/conversations/moves/tease", json={"description": "Playfully poke fun"})
check("a move is saved", x.status_code == 200 and json.load(open(tmp / "default" / "conversation_intentions.json"))["moves"]["tease"] == "Playfully poke fun")
x = cl.put("/admin/conversations/intentions/bond", json={**d["intentions"]["bond"], "acts": {"yodel": 2}})
check("an intention with an act that doesn't exist is refused", x.status_code == 409)

c = cl.post("/admin/conversations/check", json={"topics": {}, "intentions": {}, "moves": {}, "patterns": [pat]}).json()
check("a draft is checked without saving", any("doesn't exist" in p["text"] for p in c["problems"]))

lv = cl.get("/admin/conversations/live").json()
k = next(ch for ch in lv["characters"] if ch["id"] == "kathleen")
check("live: what she wants, from whom", k["intentions"][0]["intention"] == "confide" and k["intentions"][0]["target_name"])
check("live: the threads, with names", lv["threads"] and lv["threads"][0]["subject"] == "the promotion"
      and len(lv["threads"][0]["pair"]) == 2)
check("live: the planned conversation is found among the old ones", [c["id"] for c in lv["conversations"]] == ["new1"]
      and lv["conversations"][0]["tick"] == 499900, lv["conversations"][:2])
t = cl.post("/admin/conversations/try", json={"a": "kathleen", "b": "robert"})
tj = t.json()
check("try: her intention, topics, the opener and the brief", t.status_code == 200 and tj["a_wants"]["intention"] == "confide"
      and tj.get("topics") and tj.get("act") and tj.get("brief", {}).get("a_plan"), {k2: tj.get(k2) for k2 in ("a_wants", "act_error", "brief_error", "topics_error")})
check("try: nothing in the world changed", json.dumps(W, sort_keys=True, default=str) == json.dumps(snapshot, sort_keys=True, default=str))
check("try: two different people", cl.post("/admin/conversations/try", json={"a": "kathleen", "b": "kathleen"}).status_code == 400)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
