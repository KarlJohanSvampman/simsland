"""systems/encounters.py: a scene played out from one written account -- duration, moans, the end recorded on the
romance; walked in on: stopped, frustration; heard from another room: privacy."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.bg_llm as bg                                 # noqa: E402
import systems.encounters as E                              # noqa: E402
import systems.intercourse_session as IS                    # noqa: E402
import systems.romances as R                                # noqa: E402

FAILED = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILED.append(name)


ANSWERS = {}
bg.submit = lambda key, fn, req: ANSWERS.setdefault(key, None)
bg.take = lambda key: (True, ANSWERS.get(key))
R._ask_backstory = lambda world, r: R._plain_backstory(world, r)


def person(cid, name, sex, age=30, room="h:bedroom_1"):
    return {"id": cid, "name": name, "sex": sex, "age": age, "household_id": "h", "building_id": "h",
            "room_id": room, "x": 5, "y": 5, "relationships": {}, "active_intentions": [], "cognition": {},
            "traits": [], "conversation_log": [], "activity": {"type": "idle"}}


def setup():
    w = {"tick": 100000, "calendar": {"year": 2026, "month": 12, "day": 13, "hour": 22, "minute": 0},
         "characters": {}, "props": [{"id": "bed1", "template": "double_bed", "x": 5, "y": 5, "building_id": "h",
                                      "room_id": "h:bedroom_1"}], "households": {}}
    a, b = person("a", "Ann Lee", "female"), person("b", "Ben Lee", "male")
    for x, y in ((a, b), (b, a)):
        x["relationships"][y["id"]] = {"labels": ["spouse"]}
    w["characters"].update(a=a, b=b)
    return w, a, b


# a whole encounter, with a written account
w, a, b = setup()
sess = IS._get_or_create_session(a, b, w)
check("the scene is an encounter, at the bed, lying", sess.get("mode") == "encounter" and sess["place"] == "bed"
      and a.get("intimate_pose") == "lying")
check("each has a reason; protection decided", set(sess["reasons"]) == {"a", "b"} and sess.get("protection"))
ANSWERS[E._key(sess)] = {"minutes": 20, "accounts": {"a": "It was slow and close.", "b": "Felt like old times."},
                         "satisfaction": {"a": 8.5, "b": 9.0}, "finished": {"a": True, "b": True}, "cuddle": True,
                         "after": {"a": "Love you.", "b": None}}
r = IS.handle_act_execution(a, b, "kissing", {"phase": "foreplay"}, w)
check("acts don't step it any more", r["session_id"] == sess["id"])
moans = []
import systems.incidental_speech as INC                    # noqa: E402
INC.fire_incidental = lambda c, kind, text, world, target_id=None: moans.append((c["id"], kind, text))
for _ in range(25):
    w["tick"] += 60
    IS.tick_intercourse_sessions(w)
check("the written duration (20 min) governs: ended", sess.get("ended") and sess["ends_tick"] == sess["started_tick"] + 1200)
check("they moaned along the way, and cried out at the end", any(k == "moan" for _, k, _t in moans)
      and any(t == "cries out" for _, _k, t in moans))
rom = R.find(w, "a", "b")
occ = rom["occasions"][-1]
check("the occasion: the account's satisfaction, place, accounts", occ["satisfaction"]["b"] == 9.0
      and occ["place"] == "bed" and occ["accounts"]["a"].startswith("It was slow"))
check("both released", not a.get("active_intercourse_session_id") and not b.get("active_intercourse_session_id"))

# walked in on: stopped at once, frustration, embarrassment
w, a, b = setup()
kid = person("k", "Kit Lee", "male", age=12, room="h:hall_1")
w["characters"]["k"] = kid
a["libido_state"] = {"tension": 0.6, "unmet_days": 1}
sess = IS._get_or_create_session(a, b, w)
w["tick"] += 60
IS.tick_intercourse_sessions(w)
check("heard from the hall: no privacy intention for a 12-year-old", not any(
    i["type"].startswith("privacy_") for i in kid["active_intentions"]))
kid["room_id"] = "h:bedroom_1"
w["tick"] += 60
IS.tick_intercourse_sessions(w)
check("walked in on: it stops at once", sess.get("ended") and sess.get("interrupted_by") == "k")
check("more frustrated than before", a["libido_state"]["tension"] > 0.6 and a["libido_state"]["unmet_days"] == 2)
rom = R.find(w, "a", "b")
check("a milestone, an interrupted occasion", any(s["kind"] == "walked_in_on" for s in rom["story"])
      and rom["occasions"][-1].get("interrupted_by") == "k" and rom["occasions"][-1]["aborted"])
check("the intruder is told to back out", any("back out" in t for t in kid["cognition"]["staged_knowledge"]))

# heard by an adult elsewhere in the house: privacy
w, a, b = setup()
gran = person("g", "Gran Lee", "female", age=70, room="h:kitchen_1")
w["characters"]["g"] = gran
sess = IS._get_or_create_session(a, b, w)
w["tick"] += 60
IS.tick_intercourse_sessions(w)
check("an adult who hears it gives them privacy", any(i["type"].startswith("privacy_") for i in gran["active_intentions"]))

# the place: a sofa in the living room (no bed there)
w, a, b = setup()
for c in (a, b):
    c["room_id"] = "h:living_room_1"
w["props"] = [{"id": "s1", "template": "sofa_3seat", "x": 5, "y": 6, "building_id": "h", "room_id": "h:living_room_1"}]
sess = IS._get_or_create_session(a, b, w)
check("no bed needed: the sofa", sess["place"] == "sofa")

# the bed is in another room: they walk there first, and the time starts when they arrive
w, a, b = setup()
w["props"] = [{"id": "bed1", "template": "double_bed", "x": 15, "y": 5, "building_id": "h", "room_id": "h:bedroom_1"},
              {"id": "c1", "template": "kitchen_counter", "x": 6, "y": 5, "building_id": "h", "room_id": "h:kitchen_1"}]
import systems.navigation as NAV                            # noqa: E402
import systems.movement as MOV                              # noqa: E402
NAV.plan_character_route = lambda world, c, x, y: (c.update(route=[(x, y)], _to=(x, y)) or True)
MOV.start_moving = lambda c, world: c.update(is_moving=True)
for c in (a, b):
    c["activity"] = {"type": "idle"}
_real_reason = R._reason
R._reason = lambda *a_, **k_: "closeness"                     # not in a hurry (a quickie or a thrill takes what's at hand)
import random as _random                                      # noqa: E402
_random.seed(3)
sess = IS._get_or_create_session(a, b, w)
R._reason = _real_reason
check("a bed further off is still preferred to the counter", sess["place"] == "bed")
check("they walk there first", sess.get("walking_since") is not None and a.get("is_moving") and a.get("intimacy_walking"))
ends = sess["ends_tick"]
w["tick"] += 90
for c in (a, b):
    c.update(is_moving=False, x=15, y=5)
E.tick(w, sess, a, b)
check("arrived: lying down, the time starts now", sess.get("walking_since") is None and a.get("posture") == "lying"
      and not a.get("intimacy_walking") and sess["ends_tick"] == ends + 90)

# in a hurry: the counter right there
w, a, b = setup()
w["props"] = [{"id": "bed1", "template": "double_bed", "x": 15, "y": 5, "building_id": "h", "room_id": "h:bedroom_1"},
              {"id": "c1", "template": "kitchen_counter", "x": 6, "y": 5, "building_id": "h", "room_id": "h:kitchen_1"}]
check("in a hurry, whatever's at hand", E._place(w, a, b, hasty=True)[0] == "kitchen counter")

print("ALL PASSED" if not FAILED else f"FAILED: {len(FAILED)}")
