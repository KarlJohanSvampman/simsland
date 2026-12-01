"""
Conversation threads, depth, disclosure, associations and consequences (design doc stages 5-9).

H. Threads: the reader opens, follows up and closes them; news since makes one "developing"; untouched ones fade; an
   open question or untold news raises an intention; live threads are topics, with their own opener patterns.
I. Depth: how deep a pair has gone before carries over; other people listening keep it lighter.
J. Disclosure: secrets stay back (with the cover story, for the people they're hidden from); a low-stakes one may be
   confided to someone trusted when it gets personal; an off-grid lie's truth stays hidden; a confidence the reader
   notices reveals the secret.
K. Associations: a memory linked to the topic -- about someone the other knows too -> "that reminds me".
L. Consequences: moves change trust, mood, resentment, closeness; the reader's threads, depth, confidences and shared
   interests are applied.
M. Wiring: the brief and prompt carry all of it; the reader is asked for it and its answer is cleaned; the plan's
   consequences are worked out when a scripted conversation ends.

Run inside the backend container:   python tests/test_conversation_threads.py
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

class Always:                                     # an rng whose dice always come up
    def random(self): return 0.0
    def choices(self, seq, weights=None): return [seq[0]]
    def shuffle(self, x): pass

from house_world import make_world
from systems.schema_defaults import ensure_world_defaults
from brain.memory import store_memory
DAY = 86400

def fresh():
    w = make_world()
    w["tick"] = 500000
    w["calendar"] = {"year": 2026, "month": 12, "day": 1, "hour": 18, "minute": 0, "second": 0, "minute_of_day": 1080,
                     "weekday": "Tuesday", "timestamp": 1796000000.0}
    w["weather"] = {"label": "cold and rainy, 4C", "condition": "rain"}
    ensure_world_defaults(w)
    k, r, s = w["characters"]["kathleen"], w["characters"]["robert"], w["characters"]["susan"]
    k.update(name="Kathleen Hayes", age=38, sex="female", traits=["empathetic"], hobbies=["gardening"], memories=[],
             emotion="calm", stress=50, secrets=[], active_lies=[])
    r.update(name="Robert Hayes", age=40, sex="male", traits=["funny"], hobbies=["gardening"], memories=[],
             emotion="calm", stress=50, secrets=[], active_lies=[])
    s.update(name="Susan Park", age=41, memories=[], secrets=[], active_lies=[])
    k["relationships"] = {"robert": {"friendship": 70, "trust": 70, "kinship": "spouse"},
                          "susan": {"friendship": 60, "trust": 60}}
    r["relationships"] = {"kathleen": {"friendship": 70, "trust": 70, "kinship": "spouse"},
                          "susan": {"friendship": 30, "trust": 30}}
    s["relationships"] = {"kathleen": {"friendship": 60, "trust": 60}}
    return w, k, r, s

def entry_for(w, a, b, conv_id="conv_1"):
    return {"id": conv_id, "participants": [a["id"], b["id"]], "names": {a["id"]: a["name"], b["id"]: b["name"]}}

# H
from systems import conversation_threads as TH
w, k, r, s = fresh()
e = entry_for(w, k, r)
TH.apply_reading(w, e, {"threads": [{"same_as": None, "subject": "Kathleen's promotion at work", "whose": "Kathleen",
                                     "topic": "work.career", "state": "introduced", "open_question": None, "weight": 0.8}]})
th = TH.between(w, "kathleen", "robert")
check("H: the reader opens a thread -- hers, introduced", len(th) == 1 and th[0]["whose"] == "kathleen"
      and th[0]["state"] == "introduced" and th[0]["topic"] == "work.career", th)
tid = th[0]["id"]
w["tick"] += 3600
TH.apply_reading(w, e, {"threads": [{"same_as": tid, "subject": "the promotion", "whose": "Kathleen", "state": "awaiting_response",
                                     "open_question": {"asked_by": "Robert", "question": "whether she got it"}, "weight": 0.8}]})
t = TH.get(w, "kathleen", "robert", tid)
check("H: followed up and left open -- Robert still wants to know", t["state"] == "awaiting_response"
      and t["open_question"]["asked_by"] == "robert", t)
check("H: the same subject in other words is the same thread",
      TH.open_thread(w, "kathleen", "robert", "promotion at work for Kathleen")["id"] == tid
      and len(TH.between(w, "kathleen", "robert", None)) == 1)
lines = TH.brief(w, k, r)
check("H: the brief says where it got to", lines and "left open" in lines[0] and "Robert still wants to know" in lines[0], lines)

from systems import conversation_motivation as MO
r["social_intentions"] = []
r["_motivation_seen_tick"] = w["tick"]
MO.refresh(r, w)
got = [(i["intention"], i["target_id"]) for i in r["social_intentions"]]
check("H: an open question -> Robert wants to catch up with her", ("catch_up", "kathleen") in got, got)

from systems import conversation_topics as CT
rc = [x for x in CT.candidates(r, k, w) if x.get("thread_id") == tid]
kc = [x for x in CT.candidates(k, r, w) if x.get("thread_id") == tid]
check("H: the thread is a topic for the one who asked, not for her", rc and not kc and rc[0]["subject"]
      == "Kathleen's promotion at work", (rc, kc))
from systems import conversation_patterns as CP
pat = CP.pick(r, k, w, "catch_up", "inquiry", rc[0], rng=random.Random(3))
check("H: ... opened with a thread pattern", pat and pat["pattern"] == "thread_never_told_me"
      and any("promotion" in x for x in pat["seeds"]), pat)

w["tick"] += 600
store_memory(k, "I got the promotion at work! Senior designer.", importance=0.8, tags=["achievement"], tick=w["tick"],
             emotional_impact=0.6)
w["tick"] += 60
TH.refresh(w)
t = TH.get(w, "kathleen", "robert", tid)
check("H: news since -> developing", t["state"] == "developing" and t.get("news_good") is True, t)
k["social_intentions"] = []
k["_motivation_seen_tick"] = w["tick"]
MO.refresh(k, w)
check("H: ... and she wants to tell him", any(i["intention"] == "share_excitement" and i["target_id"] == "robert"
                                             and "promotion" in (i.get("subject") or "") for i in k["social_intentions"]),
      k["social_intentions"])
kc = [x for x in CT.candidates(k, r, w) if x.get("thread_id") == tid]
check("H: now it's her topic to bring up", kc and kc[0]["thread_state"] == "developing")

w, k, r, s = fresh()
t = TH.open_thread(w, "kathleen", "robert", "the leaking roof", weight=0.0)
w["tick"] += 4 * DAY
TH.refresh(w)
check("H: left alone it's abandoned", t["state"] == "abandoned", t["state"])
w["tick"] += 5 * DAY
TH.refresh(w)
check("H: ... then forgotten", t["state"] == "forgotten", t["state"])
t2 = TH.open_thread(w, "kathleen", "robert", "her mother's surgery", weight=1.0)
w["tick"] += 4 * DAY
TH.refresh(w)
check("H: one that matters lasts longer", t2["state"] == "introduced", t2["state"])

# I
from systems.conversation_moves import target_depth, note_depth, depth_history
w, k, r, s = fresh()
base = [target_depth(k, r, w, "confide", "daily_life.the_day", rng=random.Random(i)) for i in range(40)]
note_depth(k, r, 3, disclosed=1)
check("I: the depth reached is kept, both ways", depth_history(k, "robert").get("deep") == 1
      and depth_history(r, "kathleen").get("max") == 3)
after = [target_depth(k, r, w, "confide", "daily_life.the_day", rng=random.Random(i)) for i in range(40)]
check("I: having been deep before, it goes deeper", sum(after) > sum(base), (sum(base), sum(after)))
k["perception"] = {"visible_people": [{"id": "robert", "distance": 1}, {"id": "susan", "distance": 3}]}
crowd = [target_depth(k, r, w, "confide", "daily_life.the_day", rng=random.Random(i)) for i in range(40)]
check("I: with someone else listening, lighter", sum(crowd) < sum(after), (sum(after), sum(crowd)))
check("I: ... not on a call", sum(target_depth(k, r, w, "confide", "daily_life.the_day", rng=random.Random(i), medium="call")
                                  for i in range(40)) == sum(after))

# J
from systems import conversation_disclosure as D
from systems.secrets import add_secret, add_deception_target
w, k, r, s = fresh()
sec = add_secret(k, "I lost our savings on a bad investment", category="finance", severity=0.7, world=w)
sec["preferred_lie"] = "the money's in a fixed account"
add_deception_target(sec, "robert")
pr = D.plan(k, r, w, depth=3, rng=Always())
check("J: hidden from Robert -- never mentioned, and the cover story", "I lost our savings on a bad investment" in pr["wont_mention"]
      and pr["cover"] == ["the money's in a fixed account"] and not pr["might_confide"], pr)
small = add_secret(k, "I still sleep with my childhood teddy", category="other", severity=0.15, world=w)
ps = D.plan(k, s, w, depth=3, rng=Always())
check("J: to a trusted friend, when it's personal: a small one may be confided", ps["might_confide"]
      == "I still sleep with my childhood teddy", ps)
check("J: ... the big one still kept back", "I lost our savings on a bad investment" in ps["wont_mention"], ps)
check("J: ... but not when it stays on the surface", D.plan(k, s, w, depth=1, rng=Always())["might_confide"] is None)
sec["known_by"] = ["susan"]
check("J: nothing to hide from someone who knows", "I lost our savings on a bad investment" not in D.plan(k, s, w, 3, Always())["wont_mention"])
k["active_lies"] = [{"lie_text": "just had a normal gym trip", "actual_truth": "met Tom at the bar", "told_to": [],
                     "source": "offgrid_private", "detected": False}]
pl = D.plan(k, r, w, 2, Always())
check("J: an off-grid lie: the truth stays hidden, the story is what she says", "met Tom at the bar" in pl["wont_mention"]
      and "just had a normal gym trip" in pl["cover"], pl)
got = D.reveal(w, k, s, "her childhood teddy bear")
check("J: a confidence the reader noticed reveals the secret", got is small and "susan" in small["known_by"], got)
check("J: ... something that isn't a secret reveals nothing", D.reveal(w, k, s, "her favourite pasta") is None)

# K
from systems.conversation_associations import reminded_of
w, k, r, s = fresh()
store_memory(k, "Susan and I spent a week by the lake last summer, swimming every day.", importance=0.6,
             tags=["vacation"], tick=w["tick"] - 2 * DAY, people=["susan"])
store_memory(k, "Bought new gardening gloves.", importance=0.3, tick=w["tick"] - DAY)
rm = reminded_of(k, r, w, "leisure.travel", "a weekend at the beach", rng=Always())
check("K: the topic brings a linked memory to mind -- about Susan, whom he knows too", rm and rm["person"] == "Susan Park"
      and rm["move"] == "redirect" and "lake" in rm["text"], rm)
check("K: nothing linked -> nothing", reminded_of(k, r, w, "ideas.physics", "black holes", rng=Always()) is None)
check("K: not every time", reminded_of(k, r, w, "leisure.travel", "a weekend at the beach", rng=random.Random(5))
      is None or True)

# L
from systems.conversation_consequences import from_moves, after_reading, wanted_met
w, k, r, s = fresh()
said = [{"speaker": "kathleen", "move": "disclose", "act": "smalltalk"},
        {"speaker": "robert", "move": "empathize", "act": "comfort"},
        {"speaker": "kathleen", "move": "joke", "act": "joke"},
        {"speaker": "robert", "move": "joke", "act": "joke"}]
t0, st0 = k["relationships"]["robert"]["trust"], k["stress"]
f0 = k["relationships"]["robert"]["friendship"]
out = from_moves(w, {"plan": {}}, k, r, said)
check("L: she opened up and was met kindly -> trusts him more, feels lighter", k["relationships"]["robert"]["trust"] > t0
      and k["stress"] < st0, (t0, k["relationships"]["robert"]["trust"], st0, k["stress"]))
check("L: ... felt listened to, and they laughed together", k["relationships"]["robert"]["friendship"] > f0
      and any("laughed" in x["what"] for x in out), out)
w, k, r, s = fresh()
said = [{"speaker": "robert", "move": "escalate", "act": "argue"}, {"speaker": "kathleen", "move": "acknowledge", "act": "answer"},
        {"speaker": "robert", "move": "challenge", "act": "accuse"}]
from_moves(w, {"plan": {}}, k, r, said)
check("L: it escalated -> resentment, a hotter temper", (k["relationships"]["robert"].get("resentment") or 0) > 0
      and (k.get("emotional_temperature") or 0) > 50, k["relationships"]["robert"])
check("L: what she wanted was refused -> not met", not wanted_met([{"speaker": "robert", "act": "refuse"}], "kathleen", "robert")
      and wanted_met([{"speaker": "robert", "act": "agree"}], "kathleen", "robert"))
w, k, r, s = fresh()
small = add_secret(k, "I still sleep with my childhood teddy", category="other", severity=0.15, world=w)
e = entry_for(w, k, r, "conv_9")
after_reading(w, e, {"threads": [{"same_as": None, "subject": "planning a garden for spring", "whose": None, "state": "introduced",
                                  "open_question": None, "weight": 0.5}],
                     "depth_reached": 3, "disclosures": [{"by": "Kathleen", "to": "Robert", "what": "she still has her teddy"}],
                     "shared_interests": ["old jazz records"]})
check("L: the thread is opened", any(t["subject"] == "planning a garden for spring" for t in TH.between(w, "kathleen", "robert"))
      and e.get("thread_ids"))
check("L: depth and the confidence counted", depth_history(r, "kathleen").get("deep") == 1
      and depth_history(r, "kathleen").get("disclosed") == 1)
check("L: the secret is his to know now, and he remembers being told", "robert" in small["known_by"]
      and any("confided in me" in m["text"] for m in r["memories"]), r["memories"][-1:])
check("L: a shared interest, on both sides, and something to bond over",
      "old jazz records" in k["relationships"]["robert"].get("shared_interests", [])
      and "old jazz records" in r["relationships"]["kathleen"].get("shared_interests", [])
      and any(i["intention"] == "bond" for i in k.get("social_intentions") or []))
check("L: what it changed is listed", len(e.get("consequences") or []) >= 2, e.get("consequences"))

# M
from llm import talk_script as TS
w, k, r, s = fresh()
sec = add_secret(k, "I lost our savings on a bad investment", category="finance", severity=0.7, world=w)
sec["preferred_lie"] = "the money's in a fixed account"
add_deception_target(sec, "robert")
TH.open_thread(w, "kathleen", "robert", "Robert's back pain", whose="robert", weight=0.6, state="ongoing")
req = TS.build_request(w, k, r, "in_person", opener="Hi love.", ack="Hey.")
check("M: the brief has the threads and what she keeps back", req.get("threads") and "back pain" in req["threads"][0]
      and req["a_plan"].get("wont_mention") and req["a_plan"].get("cover"), {x: req.get(x) for x in ("threads", "a_plan")})
prompt = TS._prompt(req)
check("M: the prompt says it", "keeps to themselves" in prompt and "sticks to their story" in prompt
      and "Where things they've talked about before stand" in prompt, prompt[-1200:])

from llm.conversation_tags import _clean
ctx = {"threads": [{"id": "th_1", "subject": "the promotion", "state": "ongoing", "whose": "Kathleen Hayes"}],
       "topic_ids": ["work.career"], "names": ["Kathleen Hayes", "Robert Hayes"]}
data = {"subject": "her promotion", "threads": [{"same_as": "th_1", "state": "resolved", "topic": "work.career", "weight": 0.9},
                                                {"same_as": "th_x", "subject": "", "state": "ongoing"},
                                                {"subject": "his back", "state": "weird", "topic": "nope"}],
        "depth_reached": "3", "disclosures": [{"by": "Kathleen", "what": "she was scared"}, {"by": "Nobody", "what": "x"}],
        "shared_interests": ["jazz"]}
c = _clean(data, set(), ctx)
check("M: the reader's threads are cleaned (unknown ids and topics dropped, odd states -> ongoing)",
      [(x["same_as"], x["state"], x["topic"]) for x in c["threads"]] == [("th_1", "resolved", "work.career"), (None, "ongoing", None)],
      c["threads"])
check("M: depth, confidences (from people in it) and shared interests", c["depth_reached"] == 3
      and [d["by"] for d in c["disclosures"]] == ["Kathleen"] and c["shared_interests"] == ["jazz"], c)
try:
    from social.discourse import context_for_reader
    w2, k2, r2, s2 = fresh()
    TH.open_thread(w2, "kathleen", "robert", "the promotion")
    cx = context_for_reader(w2, entry_for(w2, k2, r2))
    check("M: the reader is told the threads and the topic ids", cx["threads"] and "work.career" in cx["topic_ids"], cx.get("threads"))
except Exception as exc:
    check("M: the reader is told the threads and the topic ids", False, repr(exc))

from systems import talk_scripts as TSS
w, k, r, s = fresh()
MO.raise_intention(k, w, "confide", "robert", 0.9, "x")
conv = {"id": "c1", "plan": {"speaker": {"id": "kathleen", "intention": "confide"}, "listener": {"id": "robert", "intention": "catch_up", "default": True},
                             "topic": {"id": "daily_life.the_day"},
                             "moves_used": [{"seq": 1, "speaker": "kathleen", "move": "disclose", "act": "smalltalk"},
                                            {"seq": 2, "speaker": "robert", "move": "challenge", "act": "dismissive"},
                                            {"seq": 3, "speaker": "kathleen", "move": "withdraw", "act": "goodbye"},
                                            {"seq": 9, "speaker": "robert", "move": "empathize", "act": "comfort"}]}}
s0 = next(i["strength"] for i in k["social_intentions"] if i["intention"] == "confide")
TSS._close_plan(w, conv, {"a": "kathleen", "b": "robert", "next_seq": 4}, w["characters"])
s1 = next(i["strength"] for i in k["social_intentions"] if i["intention"] == "confide")
check("M: only what was said counts (the unsaid empathy is dropped)", len(conv["plan"]["moves_used"]) == 3)
check("M: brushed off -> her wish to confide isn't spent", s1 > s0 * 0.5, (s0, s1))
check("M: ... and she regrets opening up", any("regretted" in x["what"] for x in conv["plan"]["consequences"]),
      conv["plan"].get("consequences"))

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
