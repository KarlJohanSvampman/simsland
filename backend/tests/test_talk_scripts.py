"""
Whole conversations, written at once and said line by line (systems/talk_scripts.py, llm/talk_script.py,
systems/speech_queue.py; the user, 2026-11-28).

A. The writer's request: both people (who they are, how they feel, what they're into, how they talk), what they are to
   each other both ways, why it was started, what's already been said; its reply is read line by line with each line's act.
B. In person: the first answer comes at once ("Yeah?"), then the script; every line goes on its speaker's queue and is
   said in order, each after a delay, through the conversation; after the last one it ends ("finished"); both stood
   talking meanwhile.
C. Walking off mid-way: a line due while they're out of earshot waits a little, then the rest is dropped ("left").
D. A call: it rings, "Hello?" when picked up, then the caller's words; the ringing stops; a call drops when one falls asleep.
E. Texts: the answer comes after a random wait (until they look at their phone, plus typing); it waits unread until then;
   a couple in a row from the same person come quickly; nobody answers in their sleep.
F. No script (three tries): it carries on line by line -- the next person is woken to answer.
G. While one runs: the old turn-taking leaves it alone (floor, CPL, idle timer); the two can't talk over it on their own.
H. Phone alerts: added, seen when they check their phone (except a message whose answer is coming), expire.
I. The phone / computer log keeps what came of it: the job ads found, what was learned, what was applied for.

Run inside the backend container:   python tests/test_talk_scripts.py
"""
import os, sys
os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

import random
random.seed(7)

import brain.cognition_scheduler as cs
cs.wake_character = lambda *a, **k: None
import core.event_bus as bus
emitted = []
_real_emit = bus.emit
def _emit(name, data=None, *a, **k):
    emitted.append((name, data))
bus.emit = _emit

delivered = []
import cpl.adapters.events as ev
ev.deliver = lambda world, d: delivered.append((d["speaker"]["id"], d["listener"]["id"], d["utterance"], d["speech_act"]))

import systems.conversation_reach as reach
HEARD = {"ok": True}
reach.check_pair = lambda world, a, b, volume=None: {"heard": HEARD["ok"], "ok": HEARD["ok"], "issues": [], "distance": 1}

from systems import bg_llm
SCRIPTS = {}
bg_llm.submit = lambda key, fn, *args: None
def _take(key):
    conv_id = key.split(":")[1]
    if conv_id in SCRIPTS:
        return True, SCRIPTS[conv_id]
    return False, None
bg_llm.take = _take

import systems.conversation_outcome as CO
ended = []
def _end(world, conv, reason):
    ended.append((conv["id"], reason))
    conv["active"] = False
CO.end = _end

from systems import talk_scripts as T, speech_queue as Q
import llm.talk_script as LT


def person(cid, name, **kw):
    c = {"id": cid, "name": name, "age": 34, "age_group": "adult", "x": 5, "y": 5, "relationships": {},
         "traits": ["warm", "stubborn"], "mood": {"id": "content"}, "stress": 20,
         "hobbies": ["gardening", "cooking"], "activity": None, "memories": []}
    c.update(kw)
    return c


def mk_world():
    a = person("a", "Rebecca Carter")
    b = person("b", "Christopher Carter", age=9, age_group="child", hobbies=["video_games"])
    a["relationships"]["b"] = {"kinship": "parent", "friendship": 60, "trust": 50, "respect": 40}
    b["relationships"]["a"] = {"kinship": "child", "friendship": 55, "trust": 60, "respect": 50}
    w = {"tick": 1000, "characters": {"a": a, "b": b}, "conversations": {}, "definitions": {},
         "calendar": {"year": 2026, "month": 11, "day": 28, "weekday": "saturday", "hour": 17, "minute": 0}}
    return w, a, b


def mk_conv(w, medium="in_person"):
    from brain.conversations import get_or_create_conversation
    return get_or_create_conversation(w, ["a", "b"], topic="general", medium=medium)


def run(w, ticks):
    for _ in range(ticks):
        w["tick"] += 1
        T.tick(w)


def said(conv):
    return [(h["speaker"], h["utterance"]) for h in conv["history"]]


# A
w, a, b = mk_world()
req = LT.build_request(w, a, b, "in_person", opener="Chris, can you come here a sec?", ack="Yeah, Mom?")
prompt = LT._prompt(req)
check("A: both people in the request", "Rebecca Carter" in prompt and "Christopher Carter" in prompt)
check("A: how they feel and what they're into", "feeling content" in prompt and "gardening" in prompt and "video games" in prompt, prompt[:600])
check("A: what they are to each other, both ways", "Rebecca about Christopher" in prompt and "Christopher about Rebecca" in prompt)
check("A: what's already been said, and to go on from there", "Already said:" in prompt and "Yeah, Mom?" in prompt and "Write ALL the rest" in prompt)
check("A: the kid talks like a kid / calls her Mom", "Mom" in prompt, prompt)
# family worked out through a parent (live: Pamela called her grandfather "Dad")
g = person("g", "Daniel Martinez", age=68, age_group="elderly", sex="male")
m = person("m", "Rachel Martinez")
p = person("p", "Pamela Martinez", age=15, age_group="teen", sex="female",
           traits=["organized", "cognition_logical", "exercise_consistent", "cognition_balanced"])
g["relationships"]["m"] = {"kinship": "parent"}
p["relationships"]["m"] = {"kinship": "child"}
wf = {"tick": 1, "characters": {"g": g, "m": m, "p": p}, "conversations": {}, "definitions": {}, "social_issues": {}}
check("A: a grandparent nobody wrote down is worked out", LT.kin(wf, p, g) == "grandchild" and LT.kin(wf, g, p) == "grandparent")
pr = LT._prompt(LT.build_request(wf, p, g, "in_person", opener="Hey.", ack="Hm?"))
check("A: ...and said, with what she calls him", "Pamela is Daniel's grandchild" in pr and "'Grandpa'" in pr, pr[:900])
check("A: internal trait tags aren't personality", "cognition" not in pr and "organized" in pr)
req1 = dict(req, attempt=0)
LT.run_llm_call = lambda coro, priority=None: (coro.close(), "Rebecca [request]: Clean your room.")[1]
check("A: a one-line answer is retried...", LT.write(req1) is None)
check("A: ...and taken on the last try", len(LT.write(dict(req, attempt=2)) or []) == 1)
lines = LT.parse(req, "Rebecca [request]: Your room. Clean it before dinner.\nChristopher [refuse]: But I'm playing!\nRebecca: Fine, ten minutes.")
check("A: read back with acts (guessed when missing)", [l["act"] for l in lines] == ["request", "refuse", "smalltalk"], lines)

# B
w, a, b = mk_world()
conv = mk_conv(w)
conv["history"].append({"speaker": "a", "utterance": "Chris, can you come here a sec?", "tick": w["tick"], "speech_act": "request"})
e = T.start(w, conv, a, b, "in_person", opener="Chris, can you come here a sec?", engagement="engage_fully")
check("B: no ready-made first answer: his own words come with the script", not Q.items(w, "b") and e["ack"] is None, Q.items(w, "b"))
check("B: the writer is told he speaks first", "The first of these lines is Christopher's" in LT._prompt(e["req"]))
check("B: ...but if she goes on first, that line stays: the next one answers it",
      [x["line"] for x in LT.parse(e["req"], "Rebecca: We could play some games.\nChristopher: What games?\nRebecca: Tag!")] == ["We could play some games.", "What games?", "Tag!"])
check("B: they stand and talk", (a.get("activity") or {}).get("type") == "socialize" and (b.get("activity") or {}).get("type") == "socialize")
check("B: the conversation is held by the script", T.holds(conv, w) and conv.get("scripted"))
run(w, 4)
check("B: nothing said while it is written", len(said(conv)) == 1, said(conv))
SCRIPTS[conv["id"]] = [{"speaker": "b", "line": "Coming, just saving my game!", "act": "answer"},
                      {"speaker": "a", "line": "Your room is a disaster. Clean it before dinner, please.", "act": "request"},
                      {"speaker": "b", "line": "But I'm in the middle of my game!", "act": "refuse"},
                      {"speaker": "a", "line": "Ten more minutes, then clean. Deal?", "act": "suggest"},
                      {"speaker": "b", "line": "Deal. Thanks, Mom.", "act": "agree"}]
w["tick"] += 1
T.tick(w)
check("B: each line on its speaker's queue", len(Q.items(w, "a", conv["id"])) == 2 and len(Q.items(w, "b", conv["id"])) == 3,
      (Q.items(w, "a"), Q.items(w, "b")))
ticks_seen = []
for _ in range(80):
    n = len(conv["history"])
    w["tick"] += 1
    T.tick(w)
    if len(conv["history"]) > n:
        ticks_seen.append(w["tick"])
    if not conv["active"]:
        break
check("B: said in order", [s for s, _ in said(conv)] == ["a", "b", "a", "b", "a", "b"], said(conv))
gaps = [b2 - a2 for a2, b2 in zip(ticks_seen, ticks_seen[1:])]
check("B: each after a delay", all(g >= 2 for g in gaps), gaps)
check("B: through everything a line does", len(delivered) == 5, delivered)
check("B: after the last line it ends ('finished')", ended and ended[-1] == (conv["id"], "finished") and not Q.items(w, "a"), ended)
check("B: the queues are empty, the script gone", not w.get("speech_queue") and not w.get("talk_scripts"))
check("B: just after, not a new one yet", T.just_finished(w, "a", "b"))

# B-timing (2026-12-03): one bubble at a time, BUBBLE_S seconds each; the socialize lasts as long as the lines left
w, a, b = mk_world()
conv = mk_conv(w)
conv["history"].append({"speaker": "a", "utterance": "Got a sec?", "tick": w["tick"], "speech_act": "request"})
e = T.start(w, conv, a, b, "in_person", opener="Got a sec?", engagement="engage_fully")
check("timing: socialize starts at its usual 15 minutes while the script is written", a["activity"]["duration"] == 900)
run(w, 3)
SCRIPTS[conv["id"]] = [{"speaker": "b", "line": "Dinner at six?", "act": "question"},
                      {"speaker": "a", "line": "Sure.", "act": "agree"},
                      {"speaker": "a", "line": "Great, see you then.", "act": "goodbye"}]
w["tick"] += 1
T.tick(w)
left = Q.count(w, conv["id"])
end_a = a["activity"]["phase_started_tick"] + a["activity"]["duration"]
check("timing: once written, the socialize ends when the last line's bubble does", left == 3
      and end_a == e["next_due"] + 3 * T.BUBBLE_S, (left, end_a, e.get("next_due"), w["tick"]))
check("timing: ... for both of them", b["activity"]["phase_started_tick"] + b["activity"]["duration"] == end_a)
seen = []
for _ in range(60):
    n = len(conv["history"])
    w["tick"] += 1
    T.tick(w)
    if len(conv["history"]) > n:
        seen.append(w["tick"])
        sp = a if conv["history"][-1]["speaker"] == "a" else b
        check(f"timing: the bubble lasts {T.BUBBLE_S} s", sp["current_speech"]["expires_at_tick"] == w["tick"] + T.BUBBLE_S)
    if not conv["active"]:
        break
gaps = [y - x for x, y in zip(seen, seen[1:])]
check("timing: lines a bubble's time apart (the scheduler's 2-tick step aside)", gaps and all(T.BUBBLE_S <= g <= T.BUBBLE_S + 2 for g in gaps), gaps)
check("timing: when the last line's said, the socialize ends (not 15 minutes later)",
      all(not x.get("activity") or w["tick"] - x["activity"]["phase_started_tick"] >= x["activity"]["duration"] for x in (a, b)),
      [(x.get("activity") or {}).get("duration") for x in (a, b)])

# B2: their first answer answers what was said (not a stock "Yeah?")
w, a, b = mk_world()
conv = mk_conv(w)
conv["history"].append({"speaker": "a", "utterance": "Chris, your room is a mess -- clean it before dinner.", "tick": w["tick"]})
e = T.start(w, conv, a, b, "in_person", opener="Chris, your room is a mess -- clean it before dinner.",
            first_answer="REASON: Aw, Mom, can I finish this level first?")
run(w, 4)
check("B2: his first answer is his own answer to it", said(conv)[-1] == ("b", "Aw, Mom, can I finish this level first?"), said(conv))
check("B2: ...and the script is written to follow it", "can I finish this level first" in e["req"]["ack"])
w, a, b = mk_world()
conv = mk_conv(w, "text")
conv["history"].append({"speaker": "a", "utterance": "Can you pick up milk?", "tick": w["tick"]})
e = T.start(w, conv, a, b, "text", opener="Can you pick up milk?", first_answer="sure, which one?")
check("B2: a text's first answer waits until he looks", e["read_due"] and e["next_due"] > e["read_due"] and not conv["history"][1:], e)
SCRIPTS.pop(conv["id"], None)

# C
ended.clear()
w, a, b = mk_world()
conv = mk_conv(w)
conv["history"].append({"speaker": "a", "utterance": "Got a minute?", "tick": w["tick"]})
T.start(w, conv, a, b, "in_person", opener="Got a minute?")
SCRIPTS[conv["id"]] = [{"speaker": "a", "line": "I wanted to talk about the garage.", "act": "smalltalk"},
                      {"speaker": "b", "line": "Sure, what about it?", "act": "question"},
                      {"speaker": "a", "line": "It needs clearing out this weekend.", "act": "request"}]
for _ in range(40):
    run(w, 1)
    if len(conv["history"]) >= 3:
        break
HEARD["ok"] = False
run(w, 40)
HEARD["ok"] = True
check("C: out of earshot -> the rest dropped, ended 'left'", ended == [(conv["id"], "left")] and not w.get("speech_queue"), (ended, w.get("speech_queue")))
check("C: ...not everything got said", len(conv["history"]) < 5, said(conv))

# C2: the rest is never written (live 2026-12-29: "Can it wait a sec? ...Okay, go on." -- and not a word more)
for medium in ("in_person", "call"):
    ended.clear()
    w, a, b = mk_world()
    conv = mk_conv(w, medium)
    conv["history"].append({"speaker": "a", "utterance": "Hey, what's going on with you?", "tick": w["tick"]})
    T.start(w, conv, a, b, medium, opener="Hey, what's going on with you?")
    SCRIPTS[conv["id"]] = None
    run(w, 60)
    SCRIPTS.pop(conv["id"], None)
    who = [s for s, _ in said(conv)]
    check(f"C2 ({medium}): no made-up lines; it just ends", who[:1] == ["a"] and len(who) <= 2 and ended == [(conv["id"], "let_go")], (said(conv), ended))
    check(f"C2 ({medium}): nothing left behind", not w.get("talk_scripts") and not w.get("speech_queue"), w.get("speech_queue"))

# D
ended.clear()
w, a, b = mk_world()
conv = mk_conv(w, "call")
e = T.start(w, conv, a, b, "call", opener="Hey, it's Mom -- are you at Jake's?", opener_said=False)
check("D: it rings", (b.get("phone_ringing") or {}).get("from") == "a")
check("D: the caller is on the phone", (a.get("activity") or {}).get("type") == "phone_call")
run(w, 3)
check("D: nothing said while it rings", not conv["history"])
run(w, 30)
check("D: 'Hello?' when picked up, then the caller's words", [s for s, _ in said(conv)][:2] == ["b", "a"] and "Jake" in said(conv)[1][1], said(conv))
check("D: the ringing stops; he's on the phone", not b.get("phone_ringing") and (b.get("activity") or {}).get("type") == "phone_call")
SCRIPTS[conv["id"]] = [{"speaker": "b", "line": "Yeah, we're doing homework.", "act": "answer"},
                      {"speaker": "a", "line": "Okay, home by six.", "act": "request"},
                      {"speaker": "b", "line": "Okay, bye!", "act": "goodbye"}]
w["tick"] += 1
T.tick(w)
b["activity"] = {"type": "sleep"}
run(w, 30)
check("D: falls asleep -> the call drops", ended == [(conv["id"], "call_dropped")], ended)

# E
ended.clear()
w, a, b = mk_world()
conv = mk_conv(w, "text")
conv["history"].append({"speaker": "a", "utterance": "Can you pick up milk?", "tick": w["tick"]})
T.start(w, conv, a, b, "text", opener="Can you pick up milk?")
check("E: the text waits unread on his phone", [x["kind"] for x in b.get("phone_alerts") or []] == ["text"], b.get("phone_alerts"))
SCRIPTS[conv["id"]] = [{"speaker": "b", "line": "sure", "act": "agree"},
                      {"speaker": "b", "line": "the normal one?", "act": "question"},
                      {"speaker": "a", "line": "Yes thanks!", "act": "thank"}]
T.check_delay = lambda world, reader, medium: 900
w["tick"] += 1
T.tick(w)
e = w["talk_scripts"][conv["id"]]
check("E: his answer waits until he looks at his phone (+ typing)", e["read_due"] == w["tick"] + 900 and e["next_due"] > e["read_due"], e)
run(w, 600)
check("E: nothing yet, still unread", len(conv["history"]) == 1 and b.get("phone_alerts"))
run(w, 320)
check("E: read: the unread mark goes", not [x for x in b.get("phone_alerts") or [] if x.get("conv_id") == conv["id"]], b.get("phone_alerts"))
run(w, 200)
check("E: his texts arrive -- the second soon after the first", [s for s, _ in said(conv)][:3] == ["a", "b", "b"], said(conv))
check("E: ...in her inbox, and on her phone", any(m.get("body") == "sure" for m in a.get("inbox") or [])
      and any(x["kind"] == "text" for x in a.get("phone_alerts") or []))
a["activity"] = {"type": "sleep"}
due_before = w["talk_scripts"][conv["id"]]["next_due"]
run(w, 2000)
check("E: nobody answers in their sleep", len(conv["history"]) == 3, said(conv))
a["activity"] = None
run(w, 1300)
check("E: awake: answered, and it ends", said(conv)[-1] == ("a", "Yes thanks!") and ended == [(conv["id"], "finished")], (said(conv), ended))

# F
emitted.clear()
w, a, b = mk_world()
conv = mk_conv(w, "text")
conv["history"].append({"speaker": "a", "utterance": "Hey.", "tick": w["tick"]})
e = T.start(w, conv, a, b, "text", opener="Hey.")
SCRIPTS[conv["id"]] = None
for _ in range(3):
    w["tick"] += 1
    T.tick(w)
check("F: no script for a text after three tries -> carried on line by line", not conv.get("scripted") and not w.get("talk_scripts"))
check("F: ...the next one is woken to answer", any(n == "heard_speech" for n, _ in emitted), emitted)

# G
import systems.conversation_floor as FL
w, a, b = mk_world()
conv = mk_conv(w)
conv["history"].append({"speaker": "a", "utterance": "Hey.", "tick": w["tick"]})
T.start(w, conv, a, b, "in_person", opener="Hey.")
check("G: the floor leaves it alone", not FL._managed(conv))
import cpl.shadow as SH
called = []
SH._on_line = lambda *a, **k: called.append(1)
SH.on_line(w, conv, "a", "Hey", "smalltalk")
check("G: CPL leaves it alone", not called)
import brain.conversations as BC
w["tick"] += 10000
BC._on_idle(w, {"key": conv["id"]})
check("G: the idle timer leaves it alone", conv["active"])
w["tick"] -= 10000
import systems.action_router as AR
n = len(conv["history"])
AR.apply_speech(a, w, {"target": "b", "utterance": "Also, where are your shoes?", "speech_act": "question"})
check("G: they can't talk over it on their own", len(conv["history"]) == n, said(conv))

# H
w, a, b = mk_world()
T.alert(w, b, "missed_call", "a")
T.alert(w, b, "notification", "a", "liked your post")
T.alert(w, b, "text", "a", "where are you", conv_id="live")
w["talk_scripts"] = {"live": {"participants": ["a", "b"]}}
T.seen_on_phone(w, b)
check("H: checking the phone clears what's been seen, not a message being answered", [x["kind"] for x in b["phone_alerts"]] == ["text"], b["phone_alerts"])
w["tick"] += T.ALERT_TTL_TICKS + 1
T.expire_alerts(w, b)
check("H: old alerts expire", not b["phone_alerts"])

# I
import systems.screen_activity as SA
w, a, b = mk_world()
w["job_listings"] = [{"id": "j1", "title": "Barista", "company_id": "bean_co", "hourly_wage": 16.5, "work_mode": "On-site"}]
a["activity"] = {"type": "computer_job_search", "job_listings": w["job_listings"]}
SA.after_route(a, w, {"type": "computer_job_search"})
r = a["screen_log"][-1].get("results") or {}
check("I: job ads found, with what they pay", r.get("summary") == "1 job ads" and "Barista" in r["items"][0] and "$16.50/h" in r["items"][0], r)
a["activity"] = {"type": "computer_wiki_research", "research_keyword": "Composting", "research_result": "Composting turns scraps into soil."}
SA.after_route(a, w, {"type": "computer_wiki_research", "keyword": "Composting"})
r = a["screen_log"][-1].get("results") or {}
check("I: what was learned", r.get("looked_up") == "Composting" and "scraps" in r.get("learned", ""), r)
a["activity"] = {"type": "computer_apply_for_job"}
a["job_application"] = {"job_id": "j1", "stages": ["phone_screen"]}
SA.after_route(a, w, {"type": "computer_apply_for_job", "job_id": "j1"})
r = a["screen_log"][-1].get("results") or {}
check("I: what was applied for, and how it went", "Barista" in r.get("applied_for", "") and "phone screen" in r.get("outcome", ""), r)
SA.on_activity_finished({"character_id": "a", "activity_type": "computer_apply_for_job"}, w)
check("I: when it ended", a["screen_log"][-1].get("ended_tick") == w["tick"])

bus.emit = _real_emit
print()
print("ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
