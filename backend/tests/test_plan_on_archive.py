"""
A conversation that ends some other way than its script running out (someone walks off, loses interest) is archived
before talk_scripts closes its plan: the archive must still get what it changed, and the plan isn't closed twice.

Run:   python tests/test_plan_on_archive.py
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
from systems.conversation_archive import archive
from systems import talk_scripts as TS

w = make_world()
w["tick"] = 500000
ensure_world_defaults(w)
k, r = w["characters"]["kathleen"], w["characters"]["robert"]
for c in (k, r):
    c.setdefault("memories", [])
k["relationships"] = {"robert": {"friendship": 50, "trust": 50}}
r["relationships"] = {"kathleen": {"friendship": 50, "trust": 50}}
k["stress"] = 60
conv = {"id": "conv_x", "participants": ["kathleen", "robert"], "active": False, "started_tick": 499000,
        "history": [{"tick": 499001, "speaker": "kathleen", "utterance": "I've been so worried."},
                    {"tick": 499002, "speaker": "robert", "utterance": "Oh love, I'm here."}],
        "plan": {"speaker": {"id": "kathleen", "intention": "confide"}, "listener": {"id": "robert", "intention": "catch_up", "default": True},
                 "topic": {"id": "daily_life.the_day"}, "depth": {"target": 2},
                 "moves_used": [{"seq": 1, "speaker": "kathleen", "move": "disclose", "act": "smalltalk"},
                                {"seq": 2, "speaker": "robert", "move": "empathize", "act": "comfort"},
                                {"seq": 7, "speaker": "kathleen", "move": "joke", "act": "joke"}]}}
w.setdefault("conversations", {})["conv_x"] = conv
w.setdefault("talk_scripts", {})["conv_x"] = {"conv_id": "conv_x", "a": "kathleen", "b": "robert", "next_seq": 3,
                                              "participants": ["kathleen", "robert"], "medium": "in_person"}
t0 = k["relationships"]["robert"]["trust"]
archive(w, conv)
entry = w["conversation_archive"]["conv_x"]
check("archived before the script finished: what it changed is there", entry.get("consequences")
      and any("met kindly" in x["what"] for x in entry["consequences"]), entry.get("consequences"))
check("... from what was actually said (the unsaid line dropped)", len(entry["plan"]["moves_used"]) == 2, entry["plan"]["moves_used"])
check("... and it took effect", k["relationships"]["robert"]["trust"] > t0)
t1 = k["relationships"]["robert"]["trust"]
TS._close_plan(w, conv, w["talk_scripts"]["conv_x"], w["characters"])
check("closing it again later changes nothing", k["relationships"]["robert"]["trust"] == t1)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
